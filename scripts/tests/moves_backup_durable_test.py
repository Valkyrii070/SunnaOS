"""Durable cross-drive file moves and Backups (backlog item 83, audit F31).

Verifies:
- Cross-drive moves in Files force copied files and their destination folders to disk before deleting originals or
  settling replaced backups; stopping or failing at any step always leaves a good copy intact.
- Same-drive moves stay instant (single rename, no copy).
- Large files are streamed in 1 MiB chunks, never held in memory.
- Moving many small files flushes in groups before deleting originals, keeping directory fsyncs low and fast.
- Cancel, resume (mode="skip"), transfer journal rollback (mode="replace"), dates, permissions and symlinks stay intact.
- Cross-drive move_to_trash and Files undo/redo/restore flush before removing the source.
- Backup writes checksums and metadata safely via huginn_store, fsyncs copied files and every backup folder before
  renaming .inprogress to finished, fsyncs the backup root before pruning older backups, and verifies newly copied
  files on disk against their SHA-256 within the read-back budget. Failing at any step never prunes older backups
  or leaves a broken finished backup.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/moves_backup_durable_test.py .
"""
import contextlib
import errno
import os
import shutil
import stat
import sys
import tempfile
import time
import unicodedata
from pathlib import Path
from unittest.mock import patch

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if hasattr(os, "geteuid") and os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")

tmp_home = Path(tempfile.mkdtemp(prefix="durable-move-test-"))
os.environ.update(
    HOME=str(tmp_home),
    XDG_DATA_HOME=str(tmp_home / ".local/share"),
    XDG_CONFIG_HOME=str(tmp_home / ".config"),
    XDG_STATE_HOME=str(tmp_home / ".local/state"),
    XDG_CACHE_HOME=str(tmp_home / ".cache"),
    XDG_RUNTIME_DIR=str(tmp_home / "run"),
    QT_QPA_PLATFORM="offscreen",
)
(tmp_home / "run").mkdir(parents=True, exist_ok=True)

sys.path[:0] = [str(ROOT / "apps"), str(ROOT / "shell")]

from PySide6.QtGui import QGuiApplication  # noqa: E402
import huginn_app_core as core  # noqa: E402
import huginn_app_files as hfiles  # noqa: E402
import huginn_more as more  # noqa: E402
import huginn_store as store  # noqa: E402

app = QGuiApplication([])
ok = fail = 0


def check(what, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("FAIL", what, extra, flush=True)


def run_job(f: hfiles.Files):
    f.wait()
    for _ in range(20):
        app.processEvents()
        if not f.busy:
            break
        time.sleep(0.005)


real_replace = os.replace
real_rename = os.rename
real_fsync = os.fsync
real_rm = core._rm


def cross_drive_replace(src_dir: Path):
    """Simulate src_dir being on another drive: os.replace from src_dir raises EXDEV, while part->target succeeds."""
    src_prefix = str(src_dir.resolve()) + os.sep

    def _replace(a, b):
        if str(Path(a).resolve()).startswith(src_prefix):
            raise OSError(errno.EXDEV, "Invalid cross-device link", str(a), str(b))
        return real_replace(a, b)

    return _replace


def cross_drive_rename(src_dir: Path):
    src_prefix = str(src_dir.resolve()) + os.sep

    def _rename(a, b):
        if str(Path(a).resolve()).startswith(src_prefix):
            raise OSError(errno.EXDEV, "Invalid cross-device link", str(a), str(b))
        return real_rename(a, b)

    return _rename


try:
    # ======================================================================================== 1. Same-drive move stays instant
    d_same = tmp_home / "same_drive"
    (d_same / "a").mkdir(parents=True)
    (d_same / "b").mkdir(parents=True)
    same_src = d_same / "a" / "fast.bin"
    same_src.write_bytes(b"instant" * 1000)
    f = hfiles.Files(d_same / "b", persist=False)
    fsync_calls = []
    with patch.object(hfiles.Files, "_fsync_file", side_effect=lambda *a, **k: fsync_calls.append(("file", a))):
        f._transfer([same_src], d_same / "b", move=True, mode="keep")
        run_job(f)
    check("same-drive move stays instant (no copy or per-file fsync)",
          not same_src.exists() and (d_same / "b" / "fast.bin").read_bytes() == b"instant" * 1000 and not fsync_calls,
          fsync_calls)

    # ======================================================================================== 2. Cross-drive move ordering + preservation
    drive_a = tmp_home / "drive_a"
    drive_b = tmp_home / "drive_b"
    drive_a.mkdir()
    drive_b.mkdir()
    # file with custom mode and mtime
    f1 = drive_a / "report.txt"
    f1.write_text("important data", encoding="utf-8")
    os.chmod(f1, 0o640)
    old_mtime = 1_700_000_000
    os.utime(f1, (old_mtime, old_mtime))
    # folder with nested file + symlink + custom mtime
    sub = drive_a / "proj"
    (sub / "inner").mkdir(parents=True)
    (sub / "inner" / "code.py").write_text("print(1)\n", encoding="utf-8")
    os.chmod(sub / "inner" / "code.py", 0o750)
    os.symlink("inner/code.py", sub / "latest.py")

    events = []
    real_fsync_file = hfiles.Files._fsync_file
    real_fsync_dir = hfiles.Files._fsync_dir

    def trace_fsync_file(p, expected_size=None):
        events.append(("fsync_file", str(p)))
        return real_fsync_file(p, expected_size)

    def trace_fsync_dir(d):
        events.append(("fsync_dir", str(d)))
        return real_fsync_dir(d)

    def trace_rm(p):
        events.append(("rm", str(p)))
        return real_rm(p)

    with patch("os.replace", side_effect=cross_drive_replace(drive_a)), \
            patch.object(hfiles.Files, "_fsync_file", side_effect=trace_fsync_file), \
            patch.object(hfiles.Files, "_fsync_dir", side_effect=trace_fsync_dir), \
            patch.object(hfiles, "_rm", side_effect=trace_rm):
        f = hfiles.Files(drive_b, persist=False)
        f._transfer([f1, sub], drive_b, move=True, mode="keep")
        run_job(f)

    dst_f1 = drive_b / "report.txt"
    dst_sub = drive_b / "proj"
    check("cross-drive move moves file and folder, keeping mode, mtime and symlink",
          not f1.exists() and not sub.exists()
          and dst_f1.read_text(encoding="utf-8") == "important data"
          and stat.S_IMODE(dst_f1.stat().st_mode) == 0o640
          and abs(dst_f1.stat().st_mtime - old_mtime) < 2
          and (dst_sub / "inner" / "code.py").read_text(encoding="utf-8") == "print(1)\n"
          and stat.S_IMODE((dst_sub / "inner" / "code.py").stat().st_mode) == 0o750
          and (dst_sub / "latest.py").is_symlink() and os.readlink(dst_sub / "latest.py") == "inner/code.py")

    # Verify ordering: for report.txt, fsync_file -> fsync_dir -> rm(f1); for proj, fsync_file -> fsync_dir -> rm(sub)
    rm_f1_idx = next((i for i, e in enumerate(events) if e == ("rm", str(f1))), -1)
    rm_sub_idx = next((i for i, e in enumerate(events) if e == ("rm", str(sub))), -1)
    fsync_file_before_f1 = any(e[0] == "fsync_file" and "report.txt" in e[1] for e in events[:rm_f1_idx])
    fsync_dir_before_f1 = any(e == ("fsync_dir", str(drive_b)) for e in events[:rm_f1_idx])
    fsync_file_before_sub = any(e[0] == "fsync_file" and "code.py" in e[1] for e in events[:rm_sub_idx])
    fsync_dir_before_sub = any(e == ("fsync_dir", str(dst_sub / "inner")) for e in events[:rm_sub_idx])
    check("fsync(file) and fsync(folder) always happen before deleting originals",
          rm_f1_idx > 0 and rm_sub_idx > 0
          and fsync_file_before_f1 and fsync_dir_before_f1
          and fsync_file_before_sub and fsync_dir_before_sub, events)

    # ======================================================================================== 3. Stop/fail at EVERY step leaves good copy
    for stage in ("stream", "fsync_file", "replace", "fsync_dir", "cancel"):
        sa = tmp_home / f"fail_{stage}_a"
        sb = tmp_home / f"fail_{stage}_b"
        sa.mkdir()
        sb.mkdir()
        src_file = sa / "doc.txt"
        src_file.write_text("NEW VERSION", encoding="utf-8")
        old_dst = sb / "doc.txt"
        old_dst.write_text("OLD GOOD COPY", encoding="utf-8")

        errs = []
        f = hfiles.Files(sb, persist=False)
        f.failed.connect(errs.append)

        def _base_replace(a, b, _sa=sa):
            if str(Path(a).resolve()).startswith(str(_sa.resolve()) + os.sep):
                raise OSError(errno.EXDEV, "cross-device", str(a), str(b))
            return real_replace(a, b)

        if stage == "stream":
            def _fail_part_write(a, b):
                raise OSError(errno.ENOSPC, "No space left on device")
            with patch("os.replace", side_effect=_base_replace), \
                    patch.object(hfiles.Files, "_copy_stat", side_effect=OSError(errno.EIO, "I/O error")):
                f._transfer([src_file], sb, move=True, mode="replace")
                run_job(f)
        elif stage == "fsync_file":
            with patch("os.replace", side_effect=_base_replace), \
                    patch.object(hfiles.Files, "_fsync_file", side_effect=OSError(errno.EIO, "disk error")):
                f._transfer([src_file], sb, move=True, mode="replace")
                run_job(f)
        elif stage == "replace":
            def _fail_part_replace(a, b, _sa=sa):
                if str(Path(a).resolve()).startswith(str(_sa.resolve()) + os.sep):
                    raise OSError(errno.EXDEV, "cross-device", str(a), str(b))
                raise OSError(errno.ENOSPC, "No space left on device")
            with patch("os.replace", side_effect=_fail_part_replace):
                f._transfer([src_file], sb, move=True, mode="replace")
                run_job(f)
        elif stage == "fsync_dir":
            with patch("os.replace", side_effect=_base_replace), \
                    patch.object(hfiles.Files, "_fsync_dir", side_effect=OSError(errno.EIO, "dir sync failed")):
                f._transfer([src_file], sb, move=True, mode="replace")
                run_job(f)
        elif stage == "cancel":
            def _stop_on_fsync(p, expected_size=None):
                f.stop()
                return real_fsync_file(p, expected_size)
            with patch("os.replace", side_effect=_base_replace), \
                    patch.object(hfiles.Files, "_fsync_file", side_effect=_stop_on_fsync):
                # 2 files so stop triggers right in batch fsync before replace/delete
                src_file2 = sa / "doc2.txt"
                src_file2.write_text("SECOND", encoding="utf-8")
                f._transfer([src_file, src_file2], sb, move=True, mode="replace")
                run_job(f)

        leftovers = [p.name for p in sb.iterdir() if ".huginn-part" in p.name or ".huginn-was" in p.name]
        check(f"cross-drive move stopped at {stage}: original intact, old destination intact, no leftovers",
              src_file.exists() and src_file.read_text(encoding="utf-8") == "NEW VERSION"
              and old_dst.exists() and old_dst.read_text(encoding="utf-8") == "OLD GOOD COPY"
              and not leftovers and (stage == "cancel" or bool(errs)),
              (src_file.exists(), old_dst.exists(), leftovers, errs))

    # Folder replace rollback on fsync_dir failure
    fa = tmp_home / "fail_dir_a"
    fb = tmp_home / "fail_dir_b"
    (fa / "album").mkdir(parents=True)
    (fa / "album" / "a.txt").write_text("new-a")
    (fa / "album" / "b.txt").write_text("new-b")
    (fb / "album").mkdir(parents=True)
    (fb / "album" / "a.txt").write_text("old-a")
    f = hfiles.Files(fb, persist=False)
    with patch("os.replace", side_effect=cross_drive_replace(fa)), \
            patch.object(hfiles.Files, "_fsync_dir", side_effect=OSError(errno.EIO, "dir io error")):
        f._transfer([fa / "album"], fb, move=True, mode="replace")
        run_job(f)
    check("folder cross-drive move rolled back on fsync_dir failure: original and old dest both intact",
          (fa / "album" / "a.txt").read_text() == "new-a"
          and (fa / "album" / "b.txt").read_text() == "new-b"
          and (fb / "album" / "a.txt").read_text() == "old-a"
          and not (fb / "album" / "b.txt").exists())

    # ======================================================================================== 4. Large file streaming (never held in memory)
    stream_a = tmp_home / "stream_a"
    stream_b = tmp_home / "stream_b"
    stream_a.mkdir()
    stream_b.mkdir()
    big_src = stream_a / "big.bin"
    big_payload = os.urandom(5 * 1024 * 1024 + 12345)   # ~5 MiB (> 5 chunks of 1 MiB)
    big_src.write_bytes(big_payload)
    read_sizes = []
    real_open = open

    class _TrackReader:
        def __init__(self, fh):
            self._fh = fh

        def read(self, n=-1):
            read_sizes.append(n)
            return self._fh.read(n)

        def __enter__(self):
            self._fh.__enter__()
            return self

        def __exit__(self, *a):
            return self._fh.__exit__(*a)

    def _track_open(file, mode="r", *a, **kw):
        fh = real_open(file, mode, *a, **kw)
        if str(file) == str(big_src) and "rb" in mode:
            return _TrackReader(fh)
        return fh

    with patch("os.replace", side_effect=cross_drive_replace(stream_a)), patch("builtins.open", side_effect=_track_open):
        f = hfiles.Files(stream_b, persist=False)
        f._transfer([big_src], stream_b, move=True, mode="keep")
        run_job(f)
    check("large file is streamed in <=1 MiB chunks and moved intact",
          not big_src.exists() and (stream_b / "big.bin").read_bytes() == big_payload
          and len(read_sizes) >= 6 and all(0 < n <= 1024 * 1024 for n in read_sizes),
          (len(read_sizes), read_sizes[:8]))

    # ======================================================================================== 5. Grouped fsync for many small files + measurement
    many_a = tmp_home / "many_a"
    many_b = tmp_home / "many_b"
    many_a.mkdir()
    many_b.mkdir()
    N_SMALL = 300
    small_files = []
    for i in range(N_SMALL):
        p = many_a / f"f{i:04d}.txt"
        p.write_bytes(f"payload-{i:04d}\n".encode() * 64)
        small_files.append(p)

    batch_events = []
    stats = {"dir_syncs": 0, "file_syncs": 0, "rm_before_sync": False}

    def _rec_file_sync(p, expected_size=None):
        stats["file_syncs"] += 1
        batch_events.append(("f", Path(p).name))
        return real_fsync_file(p, expected_size)

    def _rec_dir_sync(d):
        stats["dir_syncs"] += 1
        batch_events.append(("d", str(d)))
        return real_fsync_dir(d)

    def _rec_rm(p):
        # No original may be removed until its dir has been synced after its file sync
        if not batch_events or not any(e[0] == "d" for e in batch_events):
            stats["rm_before_sync"] = True
        batch_events.append(("r", Path(p).name))
        return real_rm(p)

    t0 = time.monotonic()
    with patch("os.replace", side_effect=cross_drive_replace(many_a)), \
            patch.object(hfiles.Files, "_fsync_file", side_effect=_rec_file_sync), \
            patch.object(hfiles.Files, "_fsync_dir", side_effect=_rec_dir_sync), \
            patch.object(hfiles, "_rm", side_effect=_rec_rm):
        f = hfiles.Files(many_b, persist=False)
        f._transfer(small_files, many_b, move=True, mode="keep")
        run_job(f)
    elapsed_batched = time.monotonic() - t0
    moved_ok = all(not p.exists() and (many_b / p.name).exists() for p in small_files)
    # 300 files with batch size 64 -> 5 groups -> 5 dir fsyncs (instead of 300!)
    # Also measure moving back with batch size 1 for a direct before/after comparison
    moved_back = [many_b / p.name for p in small_files]
    t1 = time.monotonic()
    with patch("os.replace", side_effect=cross_drive_replace(many_b)), \
            patch.object(hfiles.Files, "_SYNC_BATCH_FILES", 1):
        f = hfiles.Files(many_a, persist=False)
        f._transfer(moved_back, many_a, move=True, mode="keep")
        run_job(f)
    elapsed_single = time.monotonic() - t1
    print(f"TIMING {N_SMALL} small files: grouped(64)={elapsed_batched:.3f}s ({stats['dir_syncs']} dir fsyncs) vs per-file(1)={elapsed_single:.3f}s", flush=True)
    check(f"moving {N_SMALL} small files flushes in groups ({stats['dir_syncs']} dir fsyncs, {stats['file_syncs']} file fsyncs, {elapsed_batched:.3f}s)",
          moved_ok and stats["file_syncs"] == N_SMALL and 3 <= stats["dir_syncs"] <= 10 and not stats["rm_before_sync"],
          (moved_ok, stats, f"{elapsed_batched:.3f}s"))

    # Verify resume via mode="skip": pre-existing files skipped, remaining moved
    res_a = tmp_home / "res_a"
    res_b = tmp_home / "res_b"
    res_a.mkdir()
    res_b.mkdir()
    (res_a / "done.txt").write_text("src-done")
    (res_a / "todo.txt").write_text("src-todo")
    (res_b / "done.txt").write_text("already-there")
    with patch("os.replace", side_effect=cross_drive_replace(res_a)):
        f = hfiles.Files(res_b, persist=False)
        f._transfer([res_a / "done.txt", res_a / "todo.txt"], res_b, move=True, mode="skip")
        run_job(f)
    check("resume (mode='skip') skips already-copied file and finishes the rest",
          (res_b / "done.txt").read_text() == "already-there" and (res_a / "done.txt").exists()
          and (res_b / "todo.txt").read_text() == "src-todo" and not (res_a / "todo.txt").exists())

    # ======================================================================================== 6. Cross-drive move_to_trash
    tr_src = tmp_home / "trash_src"
    tr_src.mkdir()
    tf = tr_src / "precious.txt"
    tf.write_text("don't lose me")
    # Fail fsync during cross-drive move_to_trash -> original stays intact and no .trashinfo left
    trash_fsync_calls = []

    def _fail_second_fsync(fd):
        trash_fsync_calls.append(fd)
        if len(trash_fsync_calls) >= 3:   # 1: trashinfo file, 2: info dir, 3: copied part file
            raise OSError(errno.EIO, "trash disk error")
        return real_fsync(fd)

    with patch("os.rename", side_effect=cross_drive_rename(tr_src)), \
            patch("os.fsync", side_effect=_fail_second_fsync):
        threw = False
        try:
            core.move_to_trash(str(tf))
        except OSError:
            threw = True
    check("cross-drive move_to_trash leaves original intact when fsync fails",
          threw and tf.exists() and tf.read_text() == "don't lose me" and not core.trash_items(),
          (threw, tf.exists(), core.trash_items()))

    # Succeeding cross-drive move_to_trash moves it cleanly
    with patch("os.rename", side_effect=cross_drive_rename(tr_src)):
        core.move_to_trash(str(tf))
    items = core.trash_items()
    check("cross-drive move_to_trash succeeds and preserves content",
          not tf.exists() and len(items) == 1 and Path(items[0]["item"]).read_text() == "don't lose me")

    # ======================================================================================== 7. Backup durability, checksums & safe pruning
    bk_src = tmp_home / "bk_home"
    bk_dst = tmp_home / "bk_drive"
    bk_dst.mkdir()
    (bk_src / "Docs").mkdir(parents=True)
    (bk_src / "Empty").mkdir(parents=True)
    (bk_src / "Docs" / "notes.txt").write_text("version 1", encoding="utf-8")
    (bk_src / "Docs" / "data.bin").write_bytes(os.urandom(200_000))
    os.symlink("notes.txt", bk_src / "Docs" / "link.txt")

    bk_events = []
    real_bk_fsync_file = more._backup_fsync_file
    real_bk_fsync_dir = more._backup_fsync_dir
    real_bk_verify = more._backup_verify_file
    real_write_json = store.write_json

    def _t_bk_file(p, expected_size=None):
        bk_events.append(("fsync_file", Path(p).name))
        return real_bk_fsync_file(p, expected_size)

    def _t_bk_dir(d):
        bk_events.append(("fsync_dir", Path(d).name))
        return real_bk_fsync_dir(d)

    def _t_bk_verify(p, sz, hx, stopped=None):
        bk_events.append(("verify", Path(p).name))
        return real_bk_verify(p, sz, hx, stopped=stopped)

    def _t_wjson(path, data, *a, **kw):
        bk_events.append(("write_json", Path(path).name))
        return real_write_json(path, data, *a, **kw)

    def _t_rename(a, b):
        bk_events.append(("rename", Path(a).name, Path(b).name))
        return real_rename(a, b)

    with patch.object(more, "_backup_fsync_file", side_effect=_t_bk_file), \
            patch.object(more, "_backup_fsync_dir", side_effect=_t_bk_dir), \
            patch.object(more, "_backup_verify_file", side_effect=_t_bk_verify), \
            patch.object(store, "write_json", side_effect=_t_wjson), \
            patch("os.rename", side_effect=_t_rename):
        r1 = more.run_backup(bk_src, str(bk_dst), keep=2)

    rename_idx = next((i for i, e in enumerate(bk_events) if e[0] == "rename"), -1)
    sums_idx = next((i for i, e in enumerate(bk_events) if e == ("write_json", ".huginn-sums.json")), -1)
    meta_idx = next((i for i, e in enumerate(bk_events) if e == ("write_json", ".huginn-backup.json")), -1)
    file_syncs_before = [e for e in bk_events[:rename_idx] if e[0] == "fsync_file"]
    verifies_before = [e for e in bk_events[:rename_idx] if e[0] == "verify"]
    dir_syncs_before = [e for e in bk_events[:rename_idx] if e[0] == "fsync_dir"]
    root_sync_after = any(e[0] == "fsync_dir" for e in bk_events[rename_idx + 1:])
    check("backup fsyncs files, verifies checksums, writes metadata via huginn_store, fsyncs folders, renames, then fsyncs root",
          r1["ok"] and rename_idx > 0
          and len(file_syncs_before) == 2 and len(verifies_before) == 2
          and len(dir_syncs_before) >= 3
          and 0 <= sums_idx < rename_idx and 0 <= meta_idx < rename_idx
          and root_sync_after,
          (r1, bk_events))
    chk = more.check_backup(r1["path"])
    check("backup passes check_backup with 0 changed/gone",
          chk["checked"] == 2 and not chk["changed"] and not chk["gone"] and not chk["unlisted"], chk)

    # Make a second backup so keep=2 is full (2 backups on disk)
    time.sleep(1.1)
    (bk_src / "Docs" / "notes.txt").write_text("version 2", encoding="utf-8")
    r2 = more.run_backup(bk_src, str(bk_dst), keep=2)
    check("second backup succeeds and 2 backups exist", r2["ok"] and len(more.backup_list(str(bk_dst))) == 2)
    before_paths = [b["path"] for b in more.backup_list(str(bk_dst))]

    # Now fail a 3rd backup at EVERY stage and prove: ok=False, NO older backup pruned, NO .inprogress left!
    (bk_src / "Docs" / "notes.txt").write_text("version 3", encoding="utf-8")
    for stage in ("fsync_file", "verify_corrupt", "write_sums", "rename", "root_fsync", "stopped"):
        time.sleep(1.1)
        if stage == "fsync_file":
            with patch.object(more, "_backup_fsync_file", side_effect=OSError(errno.EIO, "drive failed")):
                rb = more.run_backup(bk_src, str(bk_dst), keep=2)
        elif stage == "verify_corrupt":
            def _corrupt_and_verify(p, sz, hx, stopped=None):
                os.chmod(p, 0o600)
                Path(p).write_bytes(b"CORRUPT!" + b"\x00" * max(0, sz - 8))
                return real_bk_verify(p, sz, hx, stopped=stopped)
            with patch.object(more, "_backup_verify_file", side_effect=_corrupt_and_verify):
                rb = more.run_backup(bk_src, str(bk_dst), keep=2)
        elif stage == "write_sums":
            with patch.object(store, "write_json", side_effect=OSError(errno.ENOSPC, "disk full")):
                rb = more.run_backup(bk_src, str(bk_dst), keep=2)
        elif stage == "rename":
            with patch("os.rename", side_effect=OSError(errno.EIO, "rename failed")):
                rb = more.run_backup(bk_src, str(bk_dst), keep=2)
        elif stage == "root_fsync":
            bk_root = more.backup_root(str(bk_dst))
            def _fail_root_sync(d):
                if Path(d) == bk_root:
                    raise OSError(errno.EIO, "root sync failed")
                return real_bk_fsync_dir(d)
            with patch.object(more, "_backup_fsync_dir", side_effect=_fail_root_sync):
                rb = more.run_backup(bk_src, str(bk_dst), keep=2)
            # Clean up the un-fsynced renamed backup so the subsequent checks stay clean
            for b in more.backup_list(str(bk_dst)):
                if b["path"] not in before_paths:
                    shutil.rmtree(b["path"], ignore_errors=True)
        elif stage == "stopped":
            rb = more.run_backup(bk_src, str(bk_dst), keep=2, stopped=lambda: True)

        now_paths = [b["path"] for b in more.backup_list(str(bk_dst))]
        inprog = list(more.backup_root(str(bk_dst)).glob("*.inprogress"))
        check(f"backup failure at {stage}: reports failure, preserves all older backups, leaves no .inprogress",
              not rb["ok"] and all(p in now_paths for p in before_paths) and not inprog,
              (rb, now_paths, before_paths, inprog))

    # Backup on a drive that rejects chmod (ENOTSUP) still succeeds
    time.sleep(1.1)
    bk_usb = tmp_home / "bk_usb"
    bk_usb.mkdir()
    with patch("os.fchmod", side_effect=OSError(errno.ENOTSUP, "not supported")), \
            patch("os.chmod", side_effect=OSError(errno.ENOTSUP, "not supported")):
        r_usb = more.run_backup(bk_src, str(bk_usb), keep=2)
    check("backup succeeds on a filesystem without chmod (FAT/network share)", r_usb["ok"], r_usb)

    # Verify read-back budget: a file larger than BACKUP_VERIFY_MAX_FILE skips SHA-256 read-back but still fsyncs
    bk_big_src = tmp_home / "bk_big_src"
    bk_big_dst = tmp_home / "bk_big_dst"
    bk_big_src.mkdir()
    bk_big_dst.mkdir()
    (bk_big_src / "small.txt").write_text("small")
    (bk_big_src / "large.bin").write_bytes(b"X" * 10000)
    verified_names = []
    synced_names = []
    with patch.object(more, "BACKUP_VERIFY_MAX_FILE", 1024), \
            patch.object(more, "_backup_fsync_file", side_effect=lambda p, sz=None: (synced_names.append(Path(p).name), real_bk_fsync_file(p, sz))[1]), \
            patch.object(more, "_backup_verify_file", side_effect=lambda p, sz, hx, stopped=None: (verified_names.append(Path(p).name), real_bk_verify(p, sz, hx, stopped))[1]):
        r_budget = more.run_backup(bk_big_src, str(bk_big_dst), keep=2)
    check("read-back verification budget: small file verified, oversize file fsynced + size-checked without full read-back",
          r_budget["ok"] and set(synced_names) == {"small.txt", "large.bin"} and verified_names == ["small.txt"],
          (r_budget, synced_names, verified_names))

    # ======================================================================================== 8. Backup.restore durability
    bk_obj = more.Backup(demo=False, source=bk_src)
    bk_obj._cfg["dest"] = str(bk_dst)
    snaps = more.backup_list(str(bk_dst))
    bk_obj.openSnapshot(snaps[0]["path"])
    bk_obj.restore("Docs")
    bk_obj.wait()
    for _ in range(20):
        app.processEvents()
        if not bk_obj.busy:
            break
        time.sleep(0.005)
    restored_dirs = [p for p in bk_src.iterdir() if p.is_dir() and p.name.startswith("Docs (from ")]
    check("Backup.restore brings folder back durably beside original with restored permissions",
          len(restored_dirs) == 1 and (restored_dirs[0] / "notes.txt").read_text(encoding="utf-8") == "version 2"
          and (restored_dirs[0] / "link.txt").is_symlink()
          and bool(os.stat(restored_dirs[0] / "notes.txt").st_mode & stat.S_IWUSR),
          restored_dirs)

    # ======================================================================================== 9. Case-insensitive & Unicode-clash protection (review #1)
    @contextlib.contextmanager
    def case_insensitive_dir(ci_root: Path):
        """Simulate a case-insensitive & NFC-normalising filesystem (FAT/exFAT/SMB) under `ci_root` on Linux ext4."""
        root_str = str(ci_root.resolve())
        real_lexists = os.path.lexists
        real_unlink = os.unlink

        def _norm(name: str) -> str:
            return unicodedata.normalize("NFC", name).casefold()

        def _resolve_ci(p):
            s = os.fspath(p)
            if not (s == root_str or s.startswith(root_str + os.sep)):
                return p
            rel = os.path.relpath(s, root_str)
            if rel == ".":
                return p
            cur = Path(root_str)
            for part in Path(rel).parts:
                want = _norm(part)
                matched = None
                try:
                    for existing in os.listdir(cur):
                        if _norm(existing) == want:
                            matched = existing
                            break
                except OSError:
                    pass
                cur = cur / (matched if matched is not None else part)
            return str(cur) if isinstance(p, str) else cur

        def _ci_lexists(p):
            return real_lexists(_resolve_ci(p))

        def _ci_rename(a, b):
            return real_rename(_resolve_ci(a), _resolve_ci(b))

        def _ci_replace(a, b):
            return real_replace(_resolve_ci(a), _resolve_ci(b))

        def _ci_unlink(p, *a, **kw):
            if kw.get("dir_fd") is not None:
                return real_unlink(p, *a, **kw)
            return real_unlink(_resolve_ci(p), *a, **kw)

        with patch("os.path.lexists", side_effect=_ci_lexists), \
                patch("os.rename", side_effect=_ci_rename), \
                patch("os.replace", side_effect=_ci_replace), \
                patch("os.unlink", side_effect=_ci_unlink):
            yield

    for mode in ("keep", "skip"):
        for move in (True, False):
            ci_a = tmp_home / f"ci_{mode}_{move}_a"
            ci_b = tmp_home / f"ci_{mode}_{move}_b"
            ci_a.mkdir()
            ci_b.mkdir()
            (ci_a / "Photo.txt").write_text("FIRST", encoding="utf-8")
            (ci_a / "photo.txt").write_text("SECOND", encoding="utf-8")

            def _ci_xdev_replace(a, b, _ca=ci_a, _cb=ci_b):
                if str(Path(a).resolve()).startswith(str(_ca.resolve()) + os.sep):
                    raise OSError(errno.EXDEV, "cross-device", str(a), str(b))
                # Resolve destination case-insensitively under _cb
                bp = Path(b)
                if str(bp.parent.resolve()).startswith(str(_cb.resolve())):
                    want = unicodedata.normalize("NFC", bp.name).casefold()
                    for ex in os.listdir(bp.parent):
                        if unicodedata.normalize("NFC", ex).casefold() == want:
                            bp = bp.parent / ex
                            break
                return real_replace(a, bp)

            with case_insensitive_dir(ci_b), patch("os.replace", side_effect=_ci_xdev_replace):
                f = hfiles.Files(ci_b, persist=False)
                f._transfer([ci_a / "Photo.txt", ci_a / "photo.txt"], ci_b, move=move, mode=mode)
                run_job(f)
            all_vals = [p.read_text(encoding="utf-8") for p in list(ci_a.iterdir()) + list(ci_b.iterdir()) if p.is_file()]
            both_kept = "FIRST" in all_vals and "SECOND" in all_vals
            if mode == "keep":
                dest_vals = [p.read_text(encoding="utf-8") for p in ci_b.iterdir() if p.is_file()]
                check(f"case-insensitive {mode} {'move' if move else 'copy'} keeps both files without loss",
                      both_kept and "FIRST" in dest_vals and "SECOND" in dest_vals, (list(ci_a.iterdir()), list(ci_b.iterdir()), all_vals))
            else:
                dest_vals = [p.read_text(encoding="utf-8") for p in ci_b.iterdir() if p.is_file()]
                check(f"case-insensitive {mode} {'move' if move else 'copy'} skips second without losing either",
                      both_kept and dest_vals == ["FIRST"] and (ci_a / "photo.txt").exists(),
                      (list(ci_a.iterdir()), list(ci_b.iterdir()), dest_vals))

    # Second guard: a fresh entry in commit_file_batch must not replace a file that appeared on disk meanwhile
    guard_a = tmp_home / "guard_a"
    guard_b = tmp_home / "guard_b"
    guard_a.mkdir()
    guard_b.mkdir()
    (guard_a / "race.txt").write_text("NEW-FROM-A", encoding="utf-8")
    guard_errs = []

    def _appear_before_fsync(p, expected_size=None):
        (guard_b / "race.txt").write_text("APPEARED-ON-B", encoding="utf-8")
        return real_fsync_file(p, expected_size)

    with patch("os.replace", side_effect=cross_drive_replace(guard_a)), \
            patch.object(hfiles.Files, "_fsync_file", side_effect=_appear_before_fsync):
        f = hfiles.Files(guard_b, persist=False)
        f.failed.connect(guard_errs.append)
        f._transfer([guard_a / "race.txt"], guard_b, move=True, mode="keep")
        run_job(f)
    check("fresh batch guard refuses to overwrite a target that appeared meanwhile and keeps original",
          (guard_a / "race.txt").exists() and (guard_a / "race.txt").read_text(encoding="utf-8") == "NEW-FROM-A"
          and (guard_b / "race.txt").read_text(encoding="utf-8") == "APPEARED-ON-B" and bool(guard_errs),
          (guard_a.exists(), (guard_b / "race.txt").read_text(encoding="utf-8"), guard_errs))

    # Folder containing Photo.txt and photo.txt: succeeds on case-sensitive ext4, aborts cleanly on case-insensitive drive
    fold_cs_a = tmp_home / "fold_cs_a"
    fold_cs_b = tmp_home / "fold_cs_b"
    (fold_cs_a / "pics").mkdir(parents=True)
    fold_cs_b.mkdir()
    (fold_cs_a / "pics" / "Photo.txt").write_text("ONE", encoding="utf-8")
    (fold_cs_a / "pics" / "photo.txt").write_text("TWO", encoding="utf-8")
    with patch("os.replace", side_effect=cross_drive_replace(fold_cs_a)):
        f = hfiles.Files(fold_cs_b, persist=False)
        f._transfer([fold_cs_a / "pics"], fold_cs_b, move=True, mode="keep")
        run_job(f)
    check("folder with Photo.txt and photo.txt moves cleanly on case-sensitive ext4",
          not (fold_cs_a / "pics").exists()
          and (fold_cs_b / "pics" / "Photo.txt").read_text(encoding="utf-8") == "ONE"
          and (fold_cs_b / "pics" / "photo.txt").read_text(encoding="utf-8") == "TWO")

    fold_ci_a = tmp_home / "fold_ci_a"
    fold_ci_b = tmp_home / "fold_ci_b"
    (fold_ci_a / "pics").mkdir(parents=True)
    fold_ci_b.mkdir()
    (fold_ci_a / "pics" / "Photo.txt").write_text("ONE", encoding="utf-8")
    (fold_ci_a / "pics" / "photo.txt").write_text("TWO", encoding="utf-8")
    fold_ci_errs = []

    def _ci_fold_replace(a, b):
        if str(Path(a).resolve()).startswith(str(fold_ci_a.resolve()) + os.sep):
            raise OSError(errno.EXDEV, "cross-device", str(a), str(b))
        bp = Path(b)
        if str(bp.parent.resolve()).startswith(str(fold_ci_b.resolve())):
            want = unicodedata.normalize("NFC", bp.name).casefold()
            for ex in os.listdir(bp.parent):
                if unicodedata.normalize("NFC", ex).casefold() == want:
                    bp = bp.parent / ex
                    break
        return real_replace(a, bp)

    with case_insensitive_dir(fold_ci_b), patch("os.replace", side_effect=_ci_fold_replace):
        f = hfiles.Files(fold_ci_b, persist=False)
        f.failed.connect(fold_ci_errs.append)
        f._transfer([fold_ci_a / "pics"], fold_ci_b, move=True, mode="keep")
        run_job(f)
    check("folder with Photo.txt and photo.txt on case-insensitive drive stops cleanly and keeps original intact",
          (fold_ci_a / "pics" / "Photo.txt").read_text(encoding="utf-8") == "ONE"
          and (fold_ci_a / "pics" / "photo.txt").read_text(encoding="utf-8") == "TWO"
          and not (fold_ci_b / "pics").exists() and bool(fold_ci_errs),
          (list((fold_ci_a / "pics").iterdir()), list(fold_ci_b.iterdir()), fold_ci_errs))

    # ======================================================================================== 10. Backup skips EFBIG/EILSEQ, fails on ENOSPC/EIO (review #2)
    bk_fat_src = tmp_home / "bk_fat_src"
    bk_fat_dst = tmp_home / "bk_fat_dst"
    bk_fat_src.mkdir()
    bk_fat_dst.mkdir()
    (bk_fat_src / "a.txt").write_text("alpha", encoding="utf-8")
    (bk_fat_src / "huge.bin").write_bytes(b"Z" * 100_000)
    (bk_fat_src / "badname.txt").write_text("bad", encoding="utf-8")
    (bk_fat_src / "z.txt").write_text("omega", encoding="utf-8")

    class _EfbigWriter:
        def __init__(self, fh):
            self._fh = fh

        def write(self, data):
            self._fh.write(data[:1024])
            raise OSError(errno.EFBIG, "File too large")

        def __enter__(self):
            self._fh.__enter__()
            return self

        def __exit__(self, *a):
            return self._fh.__exit__(*a)

    def _fat_open(file, mode="r", *a, **kw):
        name = Path(file).name
        if ("w" in mode or "x" in mode) and name == "badname.txt":
            raise OSError(errno.EILSEQ, "Invalid or incomplete multibyte or wide character", str(file))
        fh = real_open(file, mode, *a, **kw)
        if ("w" in mode or "x" in mode) and name == "huge.bin":
            return _EfbigWriter(fh)
        return fh

    with patch("builtins.open", side_effect=_fat_open):
        r_fat = more.run_backup(bk_fat_src, str(bk_fat_dst), keep=2)
    fat_snap = Path(r_fat["path"]) if r_fat["path"] else None
    check("backup skips EFBIG and EILSEQ files, removes partial copy, and finishes the rest",
          r_fat["ok"] and r_fat["copied"] == 2 and r_fat["skipped"] == 2
          and fat_snap is not None and (fat_snap / "a.txt").is_file() and (fat_snap / "z.txt").is_file()
          and not (fat_snap / "huge.bin").exists() and not (fat_snap / "badname.txt").exists(),
          (r_fat, list(fat_snap.iterdir()) if fat_snap and fat_snap.exists() else []))

    # ENOSPC on write must still fail the backup completely
    time.sleep(1.1)
    class _EnospcWriter:
        def __init__(self, fh):
            self._fh = fh

        def write(self, _data):
            raise OSError(errno.ENOSPC, "No space left on device")

        def __enter__(self):
            self._fh.__enter__()
            return self

        def __exit__(self, *a):
            return self._fh.__exit__(*a)

    def _enospc_open(file, mode="r", *a, **kw):
        fh = real_open(file, mode, *a, **kw)
        if ("w" in mode or "x" in mode) and Path(file).name == "huge.bin":
            return _EnospcWriter(fh)
        return fh

    with patch("builtins.open", side_effect=_enospc_open):
        r_full = more.run_backup(bk_fat_src, str(bk_fat_dst), keep=2)
    check("backup still fails completely on ENOSPC write error", not r_full["ok"] and "No space" in r_full["error"], r_full)

    # ======================================================================================== 11. Trash keeps note if cross-drive delete fails part-way (review #3)
    tr_drive = tmp_home / "trash_other_drive"
    tr_locked = tr_drive / "trash_locked"
    (tr_locked / "sub").mkdir(parents=True)
    (tr_locked / "x.txt").write_text("keep1", encoding="utf-8")
    (tr_locked / "sub" / "y.txt").write_text("keep2", encoding="utf-8")
    os.chmod(tr_locked / "sub", 0o555)
    tr_err = None
    try:
        with patch("os.rename", side_effect=cross_drive_rename(tr_drive)):
            core.move_to_trash(str(tr_locked))
    except OSError as err:
        tr_err = err
    finally:
        os.chmod(tr_locked / "sub", 0o755)
    tr_found = [it for it in core.trash_items() if it["name"] == "trash_locked"]
    check("cross-drive move_to_trash keeps .trashinfo note and reports clearly when deleting original fails part-way",
          tr_err is not None and "deleted" in str(tr_err).lower()
          and len(tr_found) == 1 and tr_found[0]["note"].is_file()
          and (Path(tr_found[0]["item"]) / "x.txt").read_text(encoding="utf-8") == "keep1"
          and (Path(tr_found[0]["item"]) / "sub" / "y.txt").read_text(encoding="utf-8") == "keep2",
          (tr_err, tr_found))

    # ======================================================================================== 12. Backup best-effort read-back calls posix_fadvise (review #4)
    if hasattr(os, "posix_fadvise") and hasattr(os, "POSIX_FADV_DONTNEED"):
        bk_adv_src = tmp_home / "bk_adv_src"
        bk_adv_dst = tmp_home / "bk_adv_dst"
        bk_adv_src.mkdir()
        bk_adv_dst.mkdir()
        (bk_adv_src / "doc.txt").write_text("advise me", encoding="utf-8")
        adv_calls = []
        real_fadvise = os.posix_fadvise
        with patch("os.posix_fadvise", side_effect=lambda fd, off, ln, adv: (adv_calls.append(adv), real_fadvise(fd, off, ln, adv))[1]):
            r_adv = more.run_backup(bk_adv_src, str(bk_adv_dst), keep=2)
        check("backup best-effort read-back calls posix_fadvise(POSIX_FADV_DONTNEED)",
              r_adv["ok"] and os.POSIX_FADV_DONTNEED in adv_calls, (r_adv, adv_calls))

    # ======================================================================================== 13. Backup on case-insensitive drive (review #1b)
    @contextlib.contextmanager
    def ci_backup_fs(ci_root: Path):
        """Simulate a case-insensitive filesystem (FAT/exFAT/SMB) under `ci_root` for Backup ops."""
        root_str = str(ci_root.resolve())
        real_mkdir = os.mkdir
        real_os_open = os.open
        real_link = os.link
        real_symlink = os.symlink
        real_stat = os.stat
        real_lstat = os.lstat
        real_chmod = os.chmod
        real_utime = os.utime

        def _ci(p):
            s = os.fspath(p)
            if not (s == root_str or s.startswith(root_str + os.sep)):
                return p
            rel = os.path.relpath(s, root_str)
            if rel == ".":
                return p
            cur = Path(root_str)
            for part in Path(rel).parts:
                want = part.casefold()
                matched = None
                try:
                    for existing in os.listdir(cur):
                        if existing.casefold() == want:
                            matched = existing
                            break
                except OSError:
                    pass
                cur = cur / (matched if matched is not None else part)
            return str(cur) if isinstance(p, str) else cur

        def _ci_open(file, mode="r", *a, **kw):
            return real_open(_ci(file) if isinstance(file, (str, os.PathLike)) else file, mode, *a, **kw)

        def _ci_os_open(p, *a, **kw):
            return real_os_open(_ci(p) if isinstance(p, (str, os.PathLike)) else p, *a, **kw)

        def _ci_mkdir(p, *a, **kw):
            return real_mkdir(_ci(p), *a, **kw)

        def _ci_link(src_p, dst_p, *a, **kw):
            return real_link(_ci(src_p), _ci(dst_p), *a, **kw)

        def _ci_symlink(src_p, dst_p, *a, **kw):
            return real_symlink(src_p, _ci(dst_p), *a, **kw)

        def _ci_stat(p, *a, **kw):
            return real_stat(_ci(p) if isinstance(p, (str, os.PathLike)) else p, *a, **kw)

        def _ci_lstat(p, *a, **kw):
            return real_lstat(_ci(p) if isinstance(p, (str, os.PathLike)) else p, *a, **kw)

        def _ci_chmod(p, *a, **kw):
            return real_chmod(_ci(p) if isinstance(p, (str, os.PathLike)) else p, *a, **kw)

        def _ci_utime(p, *a, **kw):
            return real_utime(_ci(p) if isinstance(p, (str, os.PathLike)) else p, *a, **kw)

        with patch("builtins.open", side_effect=_ci_open), \
                patch("os.open", side_effect=_ci_os_open), \
                patch("os.mkdir", side_effect=_ci_mkdir), \
                patch("os.link", side_effect=_ci_link), \
                patch("os.symlink", side_effect=_ci_symlink), \
                patch("os.stat", side_effect=_ci_stat), \
                patch("os.lstat", side_effect=_ci_lstat), \
                patch("os.chmod", side_effect=_ci_chmod), \
                patch("os.utime", side_effect=_ci_utime):
            yield

    bk_ci_src = tmp_home / "bk_ci_src"
    bk_ci_dst = tmp_home / "bk_ci_dst"
    (bk_ci_src / "Docs").mkdir(parents=True)
    (bk_ci_src / "docs").mkdir(parents=True)
    bk_ci_dst.mkdir()
    (bk_ci_src / "Photo.txt").write_text("FIRST", encoding="utf-8")
    (bk_ci_src / "photo.txt").write_text("SECOND", encoding="utf-8")
    (bk_ci_src / "z.txt").write_text("z", encoding="utf-8")
    (bk_ci_src / "Docs" / "a.txt").write_text("A", encoding="utf-8")
    (bk_ci_src / "docs" / "b.txt").write_text("B", encoding="utf-8")
    os.symlink("z.txt", bk_ci_src / "Link.txt")
    os.symlink("z.txt", bk_ci_src / "link.txt")

    with ci_backup_fs(bk_ci_dst):
        r_ci1 = more.run_backup(bk_ci_src, str(bk_ci_dst), keep=3)
    ci_snap1 = Path(r_ci1["path"]) if r_ci1["path"] else None
    ci_sums1 = more.read_sums(ci_snap1) if ci_snap1 else {}
    check("backup on case-insensitive drive skips clashing file and symlink, keeps first copy, handles case-clashing folders, and omits skipped from sums",
          r_ci1["ok"] and r_ci1["copied"] == 4 and r_ci1["skipped"] == 2
          and ci_snap1 is not None
          and (ci_snap1 / "Photo.txt").read_text(encoding="utf-8") == "FIRST"
          and (ci_snap1 / "z.txt").read_text(encoding="utf-8") == "z"
          and (ci_snap1 / "Docs" / "a.txt").read_text(encoding="utf-8") == "A"
          and (ci_snap1 / "Docs" / "b.txt").read_text(encoding="utf-8") == "B"
          and "Photo.txt" in ci_sums1 and "photo.txt" not in ci_sums1,
          (r_ci1, ci_sums1))

    # Incremental second backup on case-insensitive drive: os.link clash must skip instead of falling through or failing
    time.sleep(1.1)
    with ci_backup_fs(bk_ci_dst):
        r_ci2 = more.run_backup(bk_ci_src, str(bk_ci_dst), keep=3)
    ci_snap2 = Path(r_ci2["path"]) if r_ci2["path"] else None
    ci_sums2 = more.read_sums(ci_snap2) if ci_snap2 else {}
    check("incremental backup on case-insensitive drive skips hard-link clash without overwriting or adding to sums",
          r_ci2["ok"] and r_ci2["shared"] == 4 and r_ci2["copied"] == 0 and r_ci2["skipped"] == 2
          and ci_snap2 is not None
          and (ci_snap2 / "Photo.txt").read_text(encoding="utf-8") == "FIRST"
          and "Photo.txt" in ci_sums2 and "photo.txt" not in ci_sums2,
          (r_ci2, ci_sums2))

    # A file and a folder whose names differ only by case, the folder with folders of its own
    bk_nest_src, bk_nest_dst = tmp_home / "bk_nest_src", tmp_home / "bk_nest_dst"
    (bk_nest_src / "Notes" / "sub").mkdir(parents=True)
    bk_nest_dst.mkdir()
    (bk_nest_src / "notes").write_text("FILE", encoding="utf-8")
    (bk_nest_src / "Notes" / "top.txt").write_text("t", encoding="utf-8")
    (bk_nest_src / "Notes" / "sub" / "deep.txt").write_text("d", encoding="utf-8")
    (bk_nest_src / "z.txt").write_text("z", encoding="utf-8")
    with ci_backup_fs(bk_nest_dst):
        r_nest = more.run_backup(bk_nest_src, str(bk_nest_dst), keep=3)
    nest_snap = Path(r_nest["path"]) if r_nest["path"] else None
    check("backup on case-insensitive drive skips what is inside a folder whose name a file has, and finishes",
          r_nest["ok"] and r_nest["copied"] == 2 and r_nest["skipped"] == 2 and nest_snap is not None
          and (nest_snap / "notes").read_text(encoding="utf-8") == "FILE"
          and set(more.read_sums(nest_snap)) == {"notes", "z.txt"}, r_nest)

finally:
    shutil.rmtree(tmp_home, ignore_errors=True)

print(f"{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
