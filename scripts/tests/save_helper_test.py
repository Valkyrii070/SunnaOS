"""Canonical safe-save helper (apps/huginn_store.py) and repo-wide check that no ad-hoc temp+rename writers remain.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/save_helper_test.py .
"""
import ast
import errno
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")

sys.path.insert(0, str(ROOT / "apps"))
import huginn_store as store  # noqa: E402

ok = fail = 0


def check(what, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("FAIL", what, extra)


tmp_root = Path(tempfile.mkdtemp(prefix="save-helper-test-"))
try:
    # ======================================================================================== write_bytes / write_text / write_json
    bpath = tmp_root / "raw.bin"
    store.write_bytes(bpath, b"\x00\x01hello\xff")
    check("write_bytes writes exact bytes", bpath.read_bytes() == b"\x00\x01hello\xff")
    check("write_bytes defaults to mode 0o600", stat.S_IMODE(os.stat(bpath).st_mode) == 0o600, oct(os.stat(bpath).st_mode))

    store.write_bytes(bpath, bytearray(b"arr"), mode=0o644)
    check("write_bytes accepts bytearray and applies mode 0o644",
          bpath.read_bytes() == b"arr" and stat.S_IMODE(os.stat(bpath).st_mode) == 0o644)

    store.write_bytes(bpath, memoryview(b"view"), mode=0o640)
    check("write_bytes accepts memoryview and applies mode 0o640",
          bpath.read_bytes() == b"view" and stat.S_IMODE(os.stat(bpath).st_mode) == 0o640)

    # write_bytes refuses str clearly without touching disk
    str_target = tmp_root / "must_not_exist.bin"
    raised = None
    try:
        store.write_bytes(str_target, "plain string")
    except TypeError as err:
        raised = err
    check("write_bytes refuses str with TypeError", raised is not None and "write_text" in str(raised), raised)
    check("…and touches nothing on disk", not str_target.exists() and not list(tmp_root.glob(".*must_not_exist*")))

    # write_text
    tpath = tmp_root / "note.txt"
    store.write_text(tpath, "Tromsø — æøå\n")
    check("write_text writes UTF-8 and defaults to 0o600",
          tpath.read_text(encoding="utf-8") == "Tromsø — æøå\n" and stat.S_IMODE(os.stat(tpath).st_mode) == 0o600)

    store.write_text(tmp_root / "ascii.txt", "42", mode=0o644, encoding="ascii")
    check("write_text respects encoding and mode", (tmp_root / "ascii.txt").read_bytes() == b"42"
          and stat.S_IMODE(os.stat(tmp_root / "ascii.txt").st_mode) == 0o644)

    raised = None
    try:
        store.write_text(tmp_root / "no_bytes.txt", b"bytes")
    except TypeError as err:
        raised = err
    check("write_text refuses bytes with TypeError", raised is not None and "write_bytes" in str(raised), raised)
    check("…and touches nothing on disk", not (tmp_root / "no_bytes.txt").exists())

    # write_json
    jpath = tmp_root / "state.json"
    store.write_json(jpath, {"b": "Tromsø", "a": 1}, mode=0o600, indent=1, sort_keys=True, trailing_newline=True)
    raw_j = jpath.read_text(encoding="utf-8")
    check("write_json writes valid UTF-8 JSON with kwargs and trailing newline",
          json.loads(raw_j) == {"a": 1, "b": "Tromsø"} and raw_j.endswith("\n") and raw_j.index('"a"') < raw_j.index('"b"'), raw_j)
    check("write_json applies mode 0o600", stat.S_IMODE(os.stat(jpath).st_mode) == 0o600)

    # unserializable JSON leaves existing file intact and creates no temp file
    try:
        store.write_json(jpath, {"bad": object()})
        check("write_json raises TypeError on unserializable object", False)
    except TypeError:
        check("write_json raises TypeError on unserializable object and keeps old file",
              json.loads(jpath.read_text(encoding="utf-8")) == {"a": 1, "b": "Tromsø"}
              and not list(tmp_root.glob(".*.saving")))

    # ======================================================================================== parent creation & mode=None / preserve_mode
    nested = tmp_root / "deep" / "sub" / "dir" / "file.json"
    store.write_json(nested, {"ok": True}, mode=0o644)
    check("parent directories are created automatically", nested.is_file() and json.loads(nested.read_text()) == {"ok": True})

    um = store._umask()
    um_file = tmp_root / "umask.txt"
    with patch("os.umask", side_effect=AssertionError("must not call os.umask")):
        store.write_text(um_file, "hi", mode=None)
    check("mode=None applies process umask without calling os.umask",
          stat.S_IMODE(os.stat(um_file).st_mode) == (0o666 & ~um), oct(os.stat(um_file).st_mode))

    keep = tmp_root / "keep_mode.txt"
    keep.write_text("v1")
    os.chmod(keep, 0o640)
    store.write_text(keep, "v2", mode=0o600, preserve_mode=True)
    check("preserve_mode keeps existing 0o640 permissions",
          keep.read_text() == "v2" and stat.S_IMODE(os.stat(keep).st_mode) == 0o640, oct(os.stat(keep).st_mode))

    ro = tmp_root / "readonly.txt"
    ro.write_text("r1")
    os.chmod(ro, 0o400)
    store.write_text(ro, "r2", mode=None, preserve_mode=True)
    check("preserve_mode works on a 0o400 file and keeps 0o400",
          ro.read_text() == "r2" and stat.S_IMODE(os.stat(ro).st_mode) == 0o400, oct(os.stat(ro).st_mode))
    os.chmod(ro, 0o600)

    # ======================================================================================== mid-write failures & fsync
    guarded = tmp_root / "guarded.txt"
    store.write_text(guarded, "original", mode=0o600)

    for label, target_fn, exc in (
        ("os.replace", "os.replace", OSError(28, "No space left on device")),
        ("os.fsync", "os.fsync", OSError(5, "Input/output error")),
        ("os.fchmod", "os.fchmod", OSError(1, "Operation not permitted")),
    ):
        with patch(target_fn, side_effect=exc):
            try:
                store.write_text(guarded, "corrupted")
                failed_as_expected = False
            except OSError:
                failed_as_expected = True
        leftovers = [p.name for p in tmp_root.glob(".*.saving")]
        check(f"when {label} fails: raises, old file stays intact, temp file removed",
              failed_as_expected and guarded.read_text() == "original" and not leftovers, (failed_as_expected, leftovers))

    # verify fsync is called on both file and parent directory
    fsync_fds = []
    real_fsync = os.fsync
    with patch("os.fsync", side_effect=lambda fd: (fsync_fds.append(fd), real_fsync(fd))[1]):
        store.write_text(guarded, "synced")
    check("fsync is called on both the file and its parent directory", len(fsync_fds) == 2 and guarded.read_text() == "synced", fsync_fds)

    # ======================================================================================== symlinks
    real_target = tmp_root / "target.txt"
    real_target.write_text("untouched")
    os.chmod(real_target, 0o640)
    dest_link = tmp_root / "dest_link.txt"
    os.symlink(real_target, dest_link)

    store.write_text(dest_link, "replaced", mode=0o600)
    check("default follow_symlink=False replaces symlink at destination without following it",
          not dest_link.is_symlink() and dest_link.read_text() == "replaced" and real_target.read_text() == "untouched",
          (dest_link.is_symlink(), real_target.read_text()))

    dest_link2 = tmp_root / "dest_link2.txt"
    os.symlink(real_target, dest_link2)
    store.write_text(dest_link2, "through-link", mode=None, preserve_mode=True, follow_symlink=True)
    check("follow_symlink=True writes through symlink, keeps link, preserves target mode",
          dest_link2.is_symlink() and real_target.read_text() == "through-link"
          and stat.S_IMODE(os.stat(real_target).st_mode) == 0o640,
          (dest_link2.is_symlink(), real_target.read_text(), oct(os.stat(real_target).st_mode)))

    # ======================================================================================== staged_write
    sw_path = tmp_root / "streamed.bin"
    with store.staged_write(sw_path, mode=None, suffix=".saving.bin") as tmp:
        check("staged_write yields a unique temp file inside target folder",
              tmp.parent == tmp_root and tmp.name.endswith(".saving.bin") and tmp != sw_path, tmp)
        with open(tmp, "wb") as fh:
            fh.write(b"chunk-1-")
            fh.write(b"chunk-2")
    check("staged_write replaces target and applies umask for mode=None",
          sw_path.read_bytes() == b"chunk-1-chunk-2" and stat.S_IMODE(os.stat(sw_path).st_mode) == (0o666 & ~um))
    check("staged_write leaves no temp files behind", not list(tmp_root.glob(".*streamed.bin*")))

    os.chmod(sw_path, 0o400)
    with store.staged_write(sw_path, mode=None, preserve_mode=True) as tmp:
        tmp.write_bytes(b"still-readonly")
    check("staged_write preserve_mode works on 0o400 and keeps 0o400",
          sw_path.read_bytes() == b"still-readonly" and stat.S_IMODE(os.stat(sw_path).st_mode) == 0o400)
    os.chmod(sw_path, 0o640)

    # staged_write symlink behaviour matches write_bytes
    sw_real = tmp_root / "sw_real.bin"
    sw_real.write_bytes(b"real-v1")
    os.chmod(sw_real, 0o640)
    sw_link = tmp_root / "sw_link.bin"
    os.symlink(sw_real, sw_link)
    with store.staged_write(sw_link, mode=None, follow_symlink=False) as tmp:
        tmp.write_bytes(b"replaced-link")
    check("staged_write follow_symlink=False replaces symlink and keeps target untouched",
          not sw_link.is_symlink() and sw_link.read_bytes() == b"replaced-link" and sw_real.read_bytes() == b"real-v1")

    sw_link2 = tmp_root / "sw_link2.bin"
    os.symlink(sw_real, sw_link2)
    with store.staged_write(sw_link2, mode=None, preserve_mode=True, follow_symlink=True) as tmp:
        tmp.write_bytes(b"through-staged-link")
    check("staged_write follow_symlink=True updates target, keeps symlink and mode",
          sw_link2.is_symlink() and sw_real.read_bytes() == b"through-staged-link"
          and stat.S_IMODE(os.stat(sw_real).st_mode) == 0o640)

    # staged_write fsyncs file and folder, and cleans up on failure at every step
    fsync_fds.clear()
    with patch("os.fsync", side_effect=lambda fd: (fsync_fds.append(fd), real_fsync(fd))[1]):
        with store.staged_write(sw_path, mode=None, preserve_mode=True) as tmp:
            tmp.write_bytes(b"synced-stage")
    check("staged_write fsyncs both file and parent folder", len(fsync_fds) == 2 and sw_path.read_bytes() == b"synced-stage", fsync_fds)

    try:
        with store.staged_write(sw_path, mode=None, preserve_mode=True) as tmp:
            tmp.write_bytes(b"half")
            raise OSError(errno.ENOSPC, "No space left on device")
        check("staged_write mid-write error raises", False)
    except OSError:
        check("staged_write mid-write error keeps old file and cleans up temp",
              sw_path.read_bytes() == b"synced-stage" and not list(tmp_root.glob(".*streamed.bin*")))

    for label, target_fn, exc in (
        ("fsync", "os.fsync", OSError(errno.EIO, "I/O error")),
        ("replace", "os.replace", OSError(errno.ENOSPC, "No space left on device")),
        ("fchmod", "os.fchmod", OSError(errno.EPERM, "Operation not permitted")),
    ):
        with patch(target_fn, side_effect=exc):
            try:
                with store.staged_write(sw_path, mode=None) as tmp:
                    tmp.write_bytes(b"broken")
                failed_as_expected = False
            except OSError:
                failed_as_expected = True
        leftovers = list(tmp_root.glob(".*streamed.bin*"))
        check(f"staged_write cleans up when {label} fails",
              failed_as_expected and sw_path.read_bytes() == b"synced-stage" and not leftovers, (failed_as_expected, leftovers))

    # a network share (gvfs) has no permissions to set: the save goes on, where a real refusal still stops it
    nochmod = tmp_root / "share.docx"
    nochmod.write_bytes(b"old")
    with patch("os.fchmod", side_effect=OSError(errno.ENOTSUP, "Operation not supported")):
        with store.staged_write(nochmod, mode=None, preserve_mode=True) as tmp:
            tmp.write_bytes(b"staged")
        staged = nochmod.read_bytes()
        store.write_bytes(nochmod, b"whole", mode=None)
        store.copy_file(nochmod, tmp_root / "share-copy.docx", preserve_mode=True, overwrite=False)
    check("a place that can't set permissions can still be saved to, and never more openly",
          staged == b"staged" and nochmod.read_bytes() == b"whole" and (tmp_root / "share-copy.docx").read_bytes() == b"whole"
          and stat.S_IMODE(os.stat(nochmod).st_mode) == 0o600)

    # ======================================================================================== commit_file
    cm_dst = tmp_root / "committed.bin"
    cm_dst.write_bytes(b"old-version")
    os.chmod(cm_dst, 0o640)
    cm_part = tmp_root / ".committed.bin.part"
    cm_part.write_bytes(b"new-version")
    cm_syncs = []
    real_fsync = os.fsync
    with patch("os.fsync", side_effect=lambda fd: (cm_syncs.append(fd), real_fsync(fd))[1]):
        store.commit_file(cm_part, cm_dst, mode=None, preserve_mode=True)
    check("commit_file preserves mode, fsyncs file and parent dir, and swaps into place",
          cm_dst.read_bytes() == b"new-version" and not cm_part.exists()
          and stat.S_IMODE(os.stat(cm_dst).st_mode) == 0o640 and len(cm_syncs) >= 2,
          (cm_dst.read_bytes(), stat.S_IMODE(os.stat(cm_dst).st_mode), len(cm_syncs)))

    cm_bad = tmp_root / ".committed.bin.fail"
    cm_bad.write_bytes(b"do-not-replace")
    try:
        with patch("os.replace", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            store.commit_file(cm_bad, cm_dst, mode=None, preserve_mode=True)
        check("commit_file propagates OSError on replace failure", False)
    except OSError:
        check("commit_file removes temp part and leaves target intact on failure",
              cm_dst.read_bytes() == b"new-version" and not cm_bad.exists())

    # ======================================================================================== copy_file
    cp_src = tmp_root / "src.bin"
    cp_payload = os.urandom(150_000)
    cp_src.write_bytes(cp_payload)
    os.chmod(cp_src, 0o640)
    old_ns = 1_700_000_000_123_456_000
    os.utime(cp_src, ns=(old_ns, old_ns))
    cp_dst = tmp_root / "dst.bin"
    sz, digest = store.copy_file(cp_src, cp_dst, preserve_mode=True, preserve_times=True, chunk_size=32768)
    check("copy_file streams in chunks, verifies SHA-256, preserves mode and mtime",
          sz == len(cp_payload) and digest == hashlib.sha256(cp_payload).hexdigest()
          and cp_dst.read_bytes() == cp_payload and stat.S_IMODE(os.stat(cp_dst).st_mode) == 0o640
          and abs(os.stat(cp_dst).st_mtime_ns - old_ns) < 10_000_000)

    # overwrite=False refuses existing file without altering it
    cp_dst.write_bytes(b"existing-backup")
    try:
        store.copy_file(cp_src, cp_dst, overwrite=False)
        check("copy_file overwrite=False raises FileExistsError on existing file", False)
    except FileExistsError:
        check("copy_file overwrite=False leaves existing file untouched",
              cp_dst.read_bytes() == b"existing-backup" and not list(tmp_root.glob(".*dst.bin*")))

    # overwrite=False on a filesystem without hard links uses exclusive create and never overwrites
    cp_no_link = tmp_root / "no_link.bin"
    with patch("os.link", side_effect=OSError(errno.EPERM, "Operation not permitted")):
        sz2, dig2 = store.copy_file(cp_src, cp_no_link, overwrite=False, preserve_mode=True, chunk_size=32768)
    check("copy_file overwrite=False fallback works when os.link is unsupported",
          cp_no_link.read_bytes() == cp_payload and sz2 == len(cp_payload) and dig2 == digest
          and not list(tmp_root.glob(".*no_link.bin*")))

    # simulate a concurrent creator winning right before os.link fails with EPERM
    cp_race = tmp_root / "race.bin"
    def _link_eperm_and_create(_a, b):
        Path(b).write_bytes(b"raced-winner")
        raise OSError(errno.EPERM, "Operation not permitted")
    with patch("os.link", side_effect=_link_eperm_and_create):
        try:
            store.copy_file(cp_src, cp_race, overwrite=False, chunk_size=32768)
            check("copy_file overwrite=False fallback refuses concurrent creator", False)
        except FileExistsError:
            check("copy_file overwrite=False fallback never overwrites concurrent file",
                  cp_race.read_bytes() == b"raced-winner" and not list(tmp_root.glob(".*race.bin*")))

    # fails safely if source changes while copying
    cp_mut = tmp_root / "mut_src.bin"
    cp_mut.write_bytes(b"A" * 65536)
    cp_mut_dst = tmp_root / "mut_dst.bin"
    real_verify = store._verify_copy
    def _mutate_during_verify(path, exp_sz, exp_h, cs):
        cp_mut.write_bytes(b"B" * 65536)
        return real_verify(path, exp_sz, exp_h, cs)
    with patch.object(store, "_verify_copy", side_effect=_mutate_during_verify):
        try:
            store.copy_file(cp_mut, cp_mut_dst, chunk_size=16384)
            check("copy_file fails when source changes during copy", False)
        except OSError:
            check("copy_file aborts cleanly when source changes during copy",
                  not cp_mut_dst.exists() and not list(tmp_root.glob(".*mut_dst.bin*")))

    # fails safely if copy is corrupted before verification
    cp_corrupt_dst = tmp_root / "corrupt_dst.bin"
    def _corrupt_before_verify(path, exp_sz, exp_h, cs):
        with open(path, "r+b") as cf:
            first = cf.read(1)[0]
            cf.seek(0)
            cf.write(bytes([first ^ 0xFF]))                       # (always another byte than the one that was there)
        return real_verify(path, exp_sz, exp_h, cs)
    with patch.object(store, "_verify_copy", side_effect=_corrupt_before_verify):
        try:
            store.copy_file(cp_src, cp_corrupt_dst, chunk_size=32768)
            check("copy_file detects corrupt temp copy during verification", False)
        except OSError:
            check("copy_file rejects corrupt temp copy and cleans up",
                  not cp_corrupt_dst.exists() and not list(tmp_root.glob(".*corrupt_dst.bin*")))

    # ======================================================================================== shell importability
    sys.path.insert(0, str(ROOT / "shell"))
    import huginn_system as hsys  # noqa: E402
    mod = hsys.apps_module("huginn_store")
    check("shell/huginn_system.apps_module loads huginn_store",
          mod is not None and all(hasattr(mod, fn) for fn in ("write_bytes", "write_text", "write_json")),
          getattr(mod, "__file__", None))

    # Simulate running from installed /usr/share/huginn-shell with apps/ not yet on sys.path
    import subprocess as _sp
    probe = (
        "import sys; from pathlib import Path; "
        f"sys.path = [p for p in sys.path if 'apps' not in p]; sys.path.insert(0, {str(ROOT / 'shell')!r}); "
        "import huginn_shell, huginn_system; "
        "m1 = huginn_shell._store(); m2 = huginn_system.apps_module('huginn_store'); "
        "assert m1 is m2 and hasattr(m1, 'write_bytes'); "
        "assert sys.path[0].endswith('shell'), sys.path[:2]"
    )
    pr = _sp.run([sys.executable, "-I", "-c", probe], capture_output=True, text=True)
    check("shell imports huginn_store cleanly with sys.path.append (without shadowing shell/)", pr.returncode == 0, pr.stderr)

    # ======================================================================================== repo-wide check: no duplicate safe-save writers
    # Explicit allow-list of os.replace / Path.replace sites in apps/ and shell/ that are NOT in-memory
    # bytes/text/JSON writes (streaming downloads, external tools/ffmpeg/zipfile/Qt/PIL/GLib/numpy/wave writers,
    # shutil.copyfile, privilege-dropped streaming copy, or non-write file moves/renames/quarantine/rotation).
    ALLOWED_REPLACE = {
        # Canonical helper + its damaged-file quarantine
        ("apps/huginn_store.py", "write_bytes"): "canonical safe-save helper",
        ("apps/huginn_store.py", "commit_file"): "canonical fsync+replace+dir-fsync helper (also backs staged_write)",
        ("apps/huginn_store.py", "copy_file"): "canonical verified safe file copy",
        ("apps/huginn_store.py", "read_json"): "quarantines unreadable JSON aside (move, not write)",
        ("apps/huginn_store.py", "set_aside"): "a damaged file that isn't JSON moved aside, as read_json does",
        # Streaming network / IPC downloads to .part
        ("apps/huginn_ai.py", "download_local"): "streaming multi-GB GGUF model download with resume and SHA-256",
        ("apps/huginn_dictate.py", "download"): "streaming Whisper model download",
        ("apps/huginn_extra.py", "Podcasts.keep"): "streaming podcast audio download",
        ("apps/huginn_gamemode.py", "install_decky"): "streaming PluginLoader binary download",
        ("apps/huginn_phoned.py", "Core.fetch"): "streaming TLS file transfer from phone",
        ("apps/huginn_ship.py", "get_butler"): "streaming butler download and unpack",
        ("apps/huginn_ship.py", "get_steamcmd"): "streaming steamcmd download and unpack",
        ("apps/huginn_updates.py", "install_huginn"): "streaming browser tarball download",
        # Streaming / external-tool / binary-format / copyfile writers
        ("apps/huginn_app_files.py", "Files.compress"): "streaming zipfile/tarfile archive creation",
        ("apps/huginn_app_files.py", "Files._transfer"): "chunked file copy with progress + file move",
        ("apps/huginn_bugcapture.py", "zip_folder"): "streaming zipfile creation",
        ("apps/huginn_clipboard.py", "_change"): "puts a damaged index back when the rebuilt one could not be written",
        ("apps/huginn_debug.py", "get_netcoredbg"): "unpacked tarball binary placement",
        ("apps/huginn_frametimes.py", "RunWriter.finish"): "streaming CSV frame-time recorder",
        ("apps/huginn_iamf.py", "render"): "ffmpeg/iamf audio renderer",
        ("apps/huginn_iamf.py", "make"): "iamf_encoder output",
        ("apps/huginn_iconwrap.py", "run"): "QImage.save wrapped icon PNG",
        ("apps/huginn_lhdc.py", "place"): "shutil.copyfile of compiled .so plugin",
        ("apps/huginn_looks.py", "save_live"): "shutil.copyfile of wallpaper image/video",
        ("apps/huginn_looks.py", "set_app_icon"): "QImage.save custom app icon PNG",
        ("apps/huginn_osupdate.py", "_put"): "shutil.copyfile branch for installing system files from kit",
        ("apps/huginn_recent.py", "note"): "GLib.BookmarkFile.to_file writer",
        ("apps/huginn_signind.py", "copy_as"): "forked privilege-dropped streaming file copy with chown",
        ("apps/huginn_tempo_engine.py", "_gm_samples"): "numpy savez_compressed cache writer",
        ("shell/huginn_greeter.py", "keep_last_pictures"): "QImage.save screen handover PNG",
        # Non-write file moves / swaps / rotations / quarantine
        ("apps/huginn_clips.py", "Clips._migrate"): "moves legacy project.json to .moved",
        ("apps/huginn_extensions.py", "install"): "swaps installed extension directory",
        ("apps/huginn_mail.py", "Mail.flushOutbox"): "renames .eml to .held on uncertain send",
        ("apps/huginn_mail.py", "Mail.sendAnyway"): "renames .held back to .eml",
        ("apps/huginn_messages.py", "Messages._set_old_store_aside"): "quarantines unsafe store directory",
        ("apps/huginn_more.py", "Vault._bring_old_across"): "moves legacy vault to .vault.moved",
        ("apps/huginn_more.py", "Vault.useSpare"): "moves damaged vault aside",
        ("apps/huginn_signind.py", "session_log"): "rotates session log to .1",
        ("apps/huginn_tempo.py", "Tempo.rename"): "renames project folder",
    }

    found_replace = set()
    removed_defs = []
    FORBIDDEN_DEF = re.compile(r"^\s*def\s+(write_whole|write_atomic|_save_json|private_write|write_private|_put_text|_whole|save_atomically)\b")
    ALLOWED_ALIASES = {("apps/huginn_clips.py", "write_atomic")}

    for sub in ("apps", "shell"):
        for py_file in sorted((ROOT / sub).glob("*.py")):
            rel = py_file.relative_to(ROOT).as_posix()
            text = py_file.read_text(encoding="utf-8")
            for ln_no, line in enumerate(text.splitlines(), 1):
                m = FORBIDDEN_DEF.match(line)
                if m and (rel, m.group(1)) not in ALLOWED_ALIASES:
                    removed_defs.append(f"{rel}:{ln_no} ({m.group(1)})")
            tree = ast.parse(text, filename=rel)

            def scan_fn(node, qual):
                for subnode in ast.walk(node):
                    if isinstance(subnode, ast.Call) and isinstance(subnode.func, ast.Attribute) and subnode.func.attr == "replace":
                        if isinstance(subnode.func.value, ast.Name) and subnode.func.value.id == "os":
                            found_replace.add((rel, qual))
                        elif len(subnode.args) == 1 and not subnode.keywords:
                            found_replace.add((rel, qual))

            for node in ast.iter_child_nodes(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    scan_fn(node, node.name)
                elif isinstance(node, ast.ClassDef):
                    for item in node.body:
                        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            scan_fn(item, f"{node.name}.{item.name}")

    unexpected = sorted(found_replace - set(ALLOWED_REPLACE))
    stale = sorted(set(ALLOWED_REPLACE) - found_replace)
    check("no removed safe-save helper definitions remain in apps/ or shell/", not removed_defs, removed_defs)
    check("no unallowlisted temp+rename writers remain in apps/ or shell/", not unexpected, unexpected)
    check("allow-list has no stale entries", not stale, stale)
finally:
    shutil.rmtree(tmp_root, ignore_errors=True)

print(f"{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
