"""Forge and huginn_store must not overwrite changes made on disk between check and replace.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/code_save_race_test.py .
"""
import os
import stat
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

if os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
sys.path.insert(0, str(ROOT / "apps"))

ok = fail = 0


def check(what, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("FAIL", what, extra)


def _after_first_fsync(action):
    """Run `action()` right after the first os.fsync (the temp file's fsync, before os.replace)."""
    real_fsync = os.fsync
    fired = False

    def hooked(fd):
        nonlocal fired
        real_fsync(fd)
        if not fired:
            fired = True
            action()

    return patch("os.fsync", side_effect=hooked)


with TemporaryDirectory() as tmp:
    os.environ.update(HOME=tmp, XDG_DATA_HOME=tmp, XDG_CONFIG_HOME=tmp, XDG_CACHE_HOME=tmp)
    import huginn_code as code
    import huginn_store as store

    root = Path(tmp)

    # 1. Race: external write lands between Forge's early check and os.replace
    raced = root / "raced.py"
    raced.write_bytes(b"original = 1\n")
    doc = code.Doc(str(raced))
    doc.load()
    doc.text = "mine = 2\n"
    external = b"theirs = 99\n"

    def external_write():
        raced.write_bytes(external)
        st = raced.stat()
        os.utime(raced, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))

    with _after_first_fsync(external_write):
        res = doc.save(force=False)
    check("race between check and replace: Doc.save returns 'changed'", res == "changed", res)
    check("race between check and replace: external bytes stay on disk", raced.read_bytes() == external, raced.read_bytes())
    check("race between check and replace: doc stays dirty", doc.dirty and doc.saved == "original = 1\n")
    check("race between check and replace: no .saving temp file left", not list(root.glob(".*.saving")))

    # 2. Race: atomic replace with identical size and mtime_ns (only inode changes)
    ino_file = root / "inode.py"
    ino_file.write_bytes(b"aaaa\n")
    orig_st = ino_file.stat()
    doc_ino = code.Doc(str(ino_file))
    doc_ino.load()
    doc_ino.text = "mine\n"

    def external_replace_same_mtime():
        other = root / "other_tmp.py"
        other.write_bytes(b"bbbb\n")
        os.utime(other, ns=(orig_st.st_atime_ns, orig_st.st_mtime_ns))
        os.replace(other, ino_file)

    with _after_first_fsync(external_replace_same_mtime):
        res_ino = doc_ino.save(force=False)
    check("same-size same-mtime inode swap: Doc.save returns 'changed'", res_ino == "changed", res_ino)
    check("same-size same-mtime inode swap: other program's bytes stay on disk", ino_file.read_bytes() == b"bbbb\n")
    check("same-size same-mtime inode swap: no .saving temp file left", not list(root.glob(".*.saving")))

    # 3. File deleted underneath: during save race, and before save
    gone_race = root / "gone_race.py"
    gone_race.write_bytes(b"alive\n")
    doc_gone = code.Doc(str(gone_race))
    doc_gone.load()
    doc_gone.text = "updated\n"
    with _after_first_fsync(lambda: gone_race.unlink()):
        res_gone_race = doc_gone.save(force=False)
    check("deleted between check and replace: Doc.save returns 'changed'", res_gone_race == "changed", res_gone_race)
    check("deleted between check and replace: file is not recreated", not gone_race.exists())
    check("deleted between check and replace: no .saving temp file left", not list(root.glob(".*.saving")))

    gone_before = root / "gone_before.py"
    gone_before.write_bytes(b"was here\n")
    doc_gone2 = code.Doc(str(gone_before))
    doc_gone2.load()
    doc_gone2.text = "recreate?\n"
    gone_before.unlink()
    res_gone_before = doc_gone2.save(force=False)
    check("deleted before save: Doc.save returns 'changed'", res_gone_before == "changed", res_gone_before)
    check("deleted before save: file is not recreated without force", not gone_before.exists())
    res_gone_force = doc_gone2.save(force=True)
    check("deleted before save: force=True recreates file", res_gone_force == "" and gone_before.read_bytes() == b"recreate?\n")

    # 4. Normal save, consecutive saves, mode preservation, and symlink preservation
    normal = root / "normal.py"
    normal.write_bytes(b"v1\n")
    os.chmod(normal, 0o640)
    doc_n = code.Doc(str(normal))
    doc_n.load()
    doc_n.text = "v2\n"
    check("normal save succeeds", doc_n.save(force=False) == "" and normal.read_bytes() == b"v2\n" and not doc_n.dirty)
    check("normal save preserves 0o640 mode", stat.S_IMODE(os.stat(normal).st_mode) == 0o640)
    doc_n.text = "v3\n"
    check("second consecutive save succeeds using refreshed state", doc_n.save(force=False) == "" and normal.read_bytes() == b"v3\n")

    sym_real = root / "sym_real.py"
    sym_real.write_bytes(b"real v1\n")
    os.chmod(sym_real, 0o640)
    sym_link = root / "sym_link.py"
    os.symlink(sym_real, sym_link)
    doc_sym = code.Doc(str(sym_link))
    doc_sym.load()
    doc_sym.text = "real v2\n"
    check("symlink save updates target, keeps symlink and mode",
          doc_sym.save(force=False) == "" and sym_link.is_symlink()
          and sym_real.read_bytes() == b"real v2\n" and stat.S_IMODE(os.stat(sym_real).st_mode) == 0o640)
    doc_sym.text = "real v3\n"
    with _after_first_fsync(lambda: sym_real.write_bytes(b"external through real\n")):
        res_sym_race = doc_sym.save(force=False)
    check("symlink target race: Doc.save returns 'changed' and keeps external bytes",
          res_sym_race == "changed" and sym_link.is_symlink() and sym_real.read_bytes() == b"external through real\n")

    # 5. force=True overwrites even when another write lands in the race window
    forced = root / "forced.py"
    forced.write_bytes(b"init\n")
    doc_f = code.Doc(str(forced))
    doc_f.load()
    doc_f.text = "forced mine\n"
    with _after_first_fsync(lambda: forced.write_bytes(b"concurrent\n")):
        res_f = doc_f.save(force=True)
    check("force=True overwrites despite concurrent change", res_f == "" and forced.read_bytes() == b"forced mine\n")
    doc_f.text = "after force\n"
    check("save after force=True uses refreshed state", doc_f.save(force=False) == "" and forced.read_bytes() == b"after force\n")

    # 6. Recovery diverged marker (d.mtime = -1.0) still asks before overwriting
    rec = root / "recovered.py"
    rec.write_bytes(b"disk version\n")
    doc_rec = code.Doc(str(rec))
    doc_rec.load()
    doc_rec.text = "stashed version\n"
    doc_rec.mtime = -1.0
    check("recovery mtime=-1.0 returns 'changed'", doc_rec.save(force=False) == "changed" and rec.read_bytes() == b"disk version\n")
    check("recovery force=True saves", doc_rec.save(force=True) == "" and rec.read_bytes() == b"stashed version\n")

    # 7. In-place fallback path (read-only folder) also catches a change before opening the file
    ro_dir = root / "ro_folder"
    ro_dir.mkdir()
    ro_file = ro_dir / "edit.py"
    ro_file.write_bytes(b"in place v1\n")
    doc_ro = code.Doc(str(ro_file))
    doc_ro.load()
    doc_ro.text = "in place mine\n"
    real_write_bytes = store.write_bytes

    def fail_perm_and_mutate(path, *args, **kwargs):
        if Path(path) == ro_file:
            ro_file.write_bytes(b"in place theirs\n")
            raise PermissionError("read-only folder")
        return real_write_bytes(path, *args, **kwargs)

    with patch.object(store, "write_bytes", side_effect=fail_perm_and_mutate):
        res_ro = doc_ro.save(force=False)
    check("in-place fallback race before open: returns 'changed' and keeps external bytes",
          res_ro == "changed" and ro_file.read_bytes() == b"in place theirs\n", res_ro)

    # In-place fallback race while backup is being written
    ro_file.write_bytes(b"in place v2\n")
    doc_ro2 = code.Doc(str(ro_file))
    doc_ro2.load()
    doc_ro2.text = "in place mine 2\n"

    def fail_perm_then_mutate_during_backup(path, *args, **kwargs):
        if Path(path) == ro_file:
            raise PermissionError("read-only folder")
        real_write_bytes(path, *args, **kwargs)
        ro_file.write_bytes(b"changed during backup\n")
        st = ro_file.stat()
        os.utime(ro_file, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))

    with patch.object(store, "write_bytes", side_effect=fail_perm_then_mutate_during_backup):
        res_ro2 = doc_ro2.save(force=False)
    check("in-place fallback race during backup: returns 'changed', keeps external bytes, cleans backup",
          res_ro2 == "changed" and ro_file.read_bytes() == b"changed during backup\n" and not list(code.UNSAVED.glob("save-*")),
          res_ro2)

    # 8. huginn_store.write_bytes expect=None and explicit expect contract
    plain = root / "plain.bin"
    plain.write_bytes(b"before")
    with _after_first_fsync(lambda: plain.write_bytes(b"other")):
        store.write_bytes(plain, b"after")
    check("write_bytes with expect=None stays unchanged and overwrites",
          plain.read_bytes() == b"after" and not list(root.glob(".*.saving")))

    has_api = all(hasattr(store, name) for name in ("ChangedOnDisk", "FileState", "MISSING", "file_state"))
    check("huginn_store exposes ChangedOnDisk, FileState, MISSING, file_state", has_api)
    if has_api:
        check("ChangedOnDisk is a subclass of OSError", issubclass(store.ChangedOnDisk, OSError))

        # expect=MISSING succeeds when absent, fails if created before replace
        fresh = root / "fresh.bin"
        store.write_bytes(fresh, b"created", expect=store.MISSING)
        check("write_bytes expect=MISSING creates absent file", fresh.read_bytes() == b"created")

        fresh2 = root / "fresh2.bin"
        raised = None
        with _after_first_fsync(lambda: fresh2.write_bytes(b"raced creator")):
            try:
                store.write_bytes(fresh2, b"mine", expect=store.MISSING)
            except store.ChangedOnDisk as err:
                raised = err
        check("write_bytes expect=MISSING raises ChangedOnDisk if file appears",
              raised is not None and fresh2.read_bytes() == b"raced creator" and not list(root.glob(".*.saving")))

        # expect=file_state(path) with direct write_bytes
        st_fresh = store.file_state(fresh)
        store.write_bytes(fresh, b"updated", expect=st_fresh)
        check("write_bytes with matching FileState succeeds", fresh.read_bytes() == b"updated")

        raised = None
        try:
            store.write_bytes(fresh, b"stale", expect=st_fresh)
        except store.ChangedOnDisk as err:
            raised = err
        check("write_bytes with stale FileState raises ChangedOnDisk and leaves target untouched",
              raised is not None and fresh.read_bytes() == b"updated" and not list(root.glob(".*.saving")))

        # follow_symlink=False vs True with expect
        sl_target = root / "sl_target.bin"
        sl_target.write_bytes(b"t1")
        os.chmod(sl_target, 0o640)
        sl = root / "sl.bin"
        os.symlink(sl_target, sl)
        st_through = store.file_state(sl, follow_symlink=True)
        store.write_bytes(sl, b"t2", mode=None, preserve_mode=True, follow_symlink=True, expect=st_through)
        check("write_bytes follow_symlink=True with expect updates target, keeps symlink and mode",
              sl.is_symlink() and sl_target.read_bytes() == b"t2" and stat.S_IMODE(os.stat(sl_target).st_mode) == 0o640)

        st_link_itself = store.file_state(sl, follow_symlink=False)
        store.write_bytes(sl, b"replaced-link", follow_symlink=False, expect=st_link_itself)
        check("write_bytes follow_symlink=False with expect replaces symlink and keeps target untouched",
              not sl.is_symlink() and sl.read_bytes() == b"replaced-link" and sl_target.read_bytes() == b"t2")

        # invalid expect type rejected before touching disk
        bad_path = root / "bad_expect.bin"
        raised_type = None
        try:
            store.write_bytes(bad_path, b"x", expect="not-a-state")
        except TypeError as err:
            raised_type = err
        check("write_bytes rejects invalid expect type with TypeError without touching disk",
              raised_type is not None and not bad_path.exists() and not list(root.glob(".*.saving")))

print(f"{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
