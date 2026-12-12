"""Photos editing: safe original copy, verified marks, per-photo locking and unconfirmed-original protection (item 73 / F21).

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/photoedit_safe_test.py .
"""
import errno
import json
import os
import shutil
import stat
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

if hasattr(os, "geteuid") and os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
home = Path(tempfile.mkdtemp(prefix="photoedit-safe-"))
os.environ.update(
    HOME=str(home),
    QT_QPA_PLATFORM="offscreen",
    XDG_DATA_HOME=str(home / ".local/share"),
    XDG_CONFIG_HOME=str(home / ".config"),
    XDG_CACHE_HOME=str(home / ".cache"),
    XDG_STATE_HOME=str(home / ".local/state"),
)
pics = home / "Pictures"
pics.mkdir(parents=True)

sys.path[:0] = [str(ROOT / "apps"), str(ROOT / "shell")]

from PIL import Image  # noqa: E402

import huginn_photoedit as pe  # noqa: E402
import huginn_store as store  # noqa: E402

pe.ORIGINALS = home / ".local/share/huginn/photos/originals"

ok = fail = 0


def check(what, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("FAIL", what, extra)


def make_photo(name: str, size=(48, 32), colour=(40, 120, 210)) -> tuple:
    p = pics / name
    Image.new("RGB", size, colour).save(p, "PNG")
    return p, p.read_bytes()


def leftovers_in(folder: Path) -> list:
    if not folder.is_dir():
        return []
    return [x.name for x in folder.iterdir() if x.name.startswith(".") and ".saving" in x.name]


try:
    # 1. Basic safe edit, second edit, and revert
    pic, orig_bytes = make_photo("harbour.png")
    os.chmod(pic, 0o640)
    edit1 = pe.blank()
    edit1["turns"] = 1
    pe.save_edit(str(pic), edit1)
    keep = pe.original_of(str(pic))
    note = keep.with_name(keep.name + ".json")
    check("first edit keeps exact original, writes 0600 mark, preserves photo mode",
          keep.is_file() and keep.read_bytes() == orig_bytes
          and note.is_file() and stat.S_IMODE(os.stat(note).st_mode) == 0o600
          and stat.S_IMODE(os.stat(pic).st_mode) == 0o640
          and pe.original_state(str(pic)) == "ours"
          and not leftovers_in(pics) and not leftovers_in(pe.ORIGINALS))
    with Image.open(pic) as im:
        check("edited photo reflects edit", im.size == (32, 48), im.size)

    edit2 = dict(edit1, exposure=0.2)
    pe.save_edit(str(pic), edit2)
    check("second edit keeps original intact and stays ours",
          keep.read_bytes() == orig_bytes and pe.original_state(str(pic)) == "ours")

    check("revert restores exact original bytes and cleans up originals",
          pe.revert(str(pic)) and pic.read_bytes() == orig_bytes
          and not keep.exists() and not note.exists()
          and not leftovers_in(pics) and not leftovers_in(pe.ORIGINALS))

    # 2. Stop save_edit at every step (copy, flush, check, replace, mark)
    # 2a. Failure during original copy (full disk)
    p_step, b_step = make_photo("step_copy.png")
    with patch.object(store, "copy_file", side_effect=OSError(errno.ENOSPC, "No space left on device")):
        try:
            pe.save_edit(str(p_step), edit1)
            check("save_edit raises on ENOSPC during original copy", False)
        except OSError:
            check("ENOSPC during original copy leaves photo intact and no original/temp leftovers",
                  p_step.read_bytes() == b_step and not pe.original_of(str(p_step)).exists()
                  and not leftovers_in(pics) and not leftovers_in(pe.ORIGINALS))

    # 2b. Failure during flush (os.fsync)
    p_fsync, b_fsync = make_photo("step_fsync.png")
    with patch("os.fsync", side_effect=OSError(errno.EIO, "Input/output error")):
        try:
            pe.save_edit(str(p_fsync), edit1)
            check("save_edit raises when fsync fails", False)
        except OSError:
            check("fsync failure leaves photo intact and cleans up temp files",
                  p_fsync.read_bytes() == b_fsync and not pe.original_of(str(p_fsync)).exists()
                  and not leftovers_in(pics) and not leftovers_in(pe.ORIGINALS))

    # 2c. Failure during verify (_verify_copy)
    p_chk, b_chk = make_photo("step_check.png")
    with patch.object(store, "_verify_copy", side_effect=OSError(errno.EIO, "copied file failed integrity check")):
        try:
            pe.save_edit(str(p_chk), edit1)
            check("save_edit raises when original verification fails", False)
        except OSError:
            check("verify failure leaves photo intact and leaves no unverified original",
                  p_chk.read_bytes() == b_chk and not pe.original_of(str(p_chk)).exists()
                  and not leftovers_in(pics) and not leftovers_in(pe.ORIGINALS))

    # 2d. Failure during os.replace of edited photo (target folder full/error)
    p_rep, b_rep = make_photo("step_replace.png")
    real_replace = os.replace
    def _fail_target_replace(src, dst):
        if Path(dst) == p_rep:
            raise OSError(errno.ENOSPC, "No space left on device")
        return real_replace(src, dst)
    with patch("os.replace", side_effect=_fail_target_replace):
        try:
            pe.save_edit(str(p_rep), edit1)
            check("save_edit raises when target replace fails", False)
        except OSError:
            check("replace failure on first edit leaves original photo untouched and cleans up",
                  p_rep.read_bytes() == b_rep and not pe.original_of(str(p_rep)).exists()
                  and not leftovers_in(pics) and not leftovers_in(pe.ORIGINALS))

    # 2e. Failure during initial mark write (right after copy_file)
    p_m1, b_m1 = make_photo("step_mark1.png")
    with patch.object(store, "write_json", side_effect=OSError(errno.ENOSPC, "No space left on device")):
        try:
            pe.save_edit(str(p_m1), edit1)
            check("save_edit raises when initial mark write fails", False)
        except OSError:
            check("initial mark failure leaves photo untouched and cleans up fresh keep",
                  p_m1.read_bytes() == b_m1 and not pe.original_of(str(p_m1)).exists()
                  and not leftovers_in(pe.ORIGINALS))

    # 2f. Failure during final mark write (AFTER os.replace replaced target): pending mark keeps it revertible!
    p_m2, b_m2 = make_photo("step_mark2.png")
    real_write_json = store.write_json
    wj_calls = [0]
    def _fail_third_mark(*a, **kw):
        wj_calls[0] += 1
        if wj_calls[0] == 3:
            raise OSError(errno.ENOSPC, "No space left on device")
        return real_write_json(*a, **kw)
    with patch.object(store, "write_json", side_effect=_fail_third_mark):
        try:
            pe.save_edit(str(p_m2), edit1)
            check("save_edit raises when final mark write fails", False)
        except OSError:
            pass
    check("after crash between target replace and final mark: state is still ours and revert restores exact original",
          pe.original_state(str(p_m2)) == "ours" and pe.still_ours(str(p_m2))
          and pe.revert(str(p_m2)) and p_m2.read_bytes() == b_m2)

    # 3. Stop revert at every step (copy, flush, check, replace)
    p_rev, b_rev = make_photo("step_revert.png")
    pe.save_edit(str(p_rev), edit1)
    edited_bytes = p_rev.read_bytes()
    k_rev = pe.original_of(str(p_rev))
    for label, mod, attr, exc in (
        ("copy", store, "copy_file", OSError(errno.ENOSPC, "No space left on device")),
        ("flush", os, "fsync", OSError(errno.EIO, "I/O error")),
        ("check", store, "_verify_copy", OSError(errno.EIO, "verify failed")),
        ("replace", os, "replace", OSError(errno.ENOSPC, "No space left on device")),
    ):
        with patch.object(mod, attr, side_effect=exc):
            try:
                pe.revert(str(p_rev))
                check(f"revert raises when {label} fails", False)
            except OSError:
                check(f"when revert fails at {label}: edited photo and kept original stay intact, no leftovers",
                      p_rev.read_bytes() == edited_bytes and k_rev.is_file() and k_rev.read_bytes() == b_rev
                      and not leftovers_in(pics) and not leftovers_in(pe.ORIGINALS))
    check("revert still succeeds after earlier failures", pe.revert(str(p_rev)) and p_rev.read_bytes() == b_rev)

    # 4. Half-written kept original (missing mark) & unreadable mark & corrupted kept copy
    p_half, b_half = make_photo("half_orig.png")
    k_half = pe.original_of(str(p_half))
    k_half.parent.mkdir(parents=True, exist_ok=True)
    truncated = b_half[:24]
    k_half.write_bytes(truncated)  # simulates half-copied original with no mark
    check("half-written original with missing mark is unconfirmed, not trusted",
          pe.original_state(str(p_half)) == "unconfirmed" and not pe.still_ours(str(p_half)))
    try:
        pe.revert(str(p_half))
        check("revert refuses unconfirmed original", False)
    except ValueError:
        check("revert leaves good photo intact and does NOT delete unconfirmed keep",
              p_half.read_bytes() == b_half and k_half.is_file() and k_half.read_bytes() == truncated)
    try:
        pe.save_edit(str(p_half), edit1)
        check("in-place save_edit refuses unconfirmed original", False)
    except ValueError:
        check("in-place save_edit leaves good photo intact and does NOT delete unconfirmed keep",
              p_half.read_bytes() == b_half and k_half.is_file() and k_half.read_bytes() == truncated)
    # Save as Copy still works from the good photo (never from the half-written keep!)
    copy_out = pics / "half_orig edited.png"
    pe.save_edit(str(p_half), edit1, str(copy_out))
    with Image.open(copy_out) as cim:
        check("save_edit as_copy renders from good photo and leaves both good photo and keep untouched",
              cim.size == (32, 48) and p_half.read_bytes() == b_half and k_half.read_bytes() == truncated)
    # Session opens the good photo (not the truncated keep)
    sess = pe.Session(str(p_half))
    check("Session opens good photo rather than unconfirmed keep", sess.size == (48, 32), sess.size)

    # Unreadable/damaged mark (corrupt JSON)
    n_half = k_half.with_name(k_half.name + ".json")
    n_half.write_text("{corrupt", encoding="utf-8")
    check("kept original with corrupt mark is unconfirmed and never deleted",
          pe.original_state(str(p_half)) == "unconfirmed" and not pe.still_ours(str(p_half)))
    try:
        pe.revert(str(p_half))
        check("revert refuses corrupt mark", False)
    except ValueError:
        check("corrupt mark revert leaves photo and keep untouched",
              p_half.read_bytes() == b_half and k_half.read_bytes() == truncated)

    # 5. Photo edited with TODAY's version (legacy mark: only size + mtime, no orig_sha256)
    p_leg, b_leg = make_photo("legacy_edited.png", size=(60, 40), colour=(10, 200, 80))
    k_leg = pe.original_of(str(p_leg))
    k_leg.write_bytes(b_leg)
    # Write an edited version to p_leg and write a legacy-style mark
    Image.new("RGB", (40, 60), (200, 10, 80)).save(p_leg, "PNG")
    st_leg = os.stat(p_leg)
    n_leg = k_leg.with_name(k_leg.name + ".json")
    n_leg.write_text(json.dumps({"size": st_leg.st_size, "mtime": st_leg.st_mtime_ns}), encoding="utf-8")
    check("photo edited with today's version is recognised as ours",
          pe.original_state(str(p_leg)) == "ours" and pe.still_ours(str(p_leg)))
    check("photo edited with today's version still reverts to exact original",
          pe.revert(str(p_leg)) and p_leg.read_bytes() == b_leg and not k_leg.exists() and not n_leg.exists())

    # 6. Two concurrent edits of the same photo serialize without overlap or corruption
    p_conc, b_conc = make_photo("concurrent.png", size=(50, 30), colour=(120, 60, 180))
    active = [0]
    max_active = [0]
    active_lock = threading.Lock()
    real_render = pe.render
    def _tracked_render(img, edit, crop=True):
        with active_lock:
            active[0] += 1
            max_active[0] = max(max_active[0], active[0])
        try:
            time.sleep(0.08)
            return real_render(img, edit, crop)
        finally:
            with active_lock:
                active[0] -= 1

    errors = []
    def _worker(turns):
        try:
            ed = pe.blank()
            ed["turns"] = turns
            pe.save_edit(str(p_conc), ed)
        except Exception as err:                                    # noqa: BLE001
            errors.append(err)

    with patch.object(pe, "render", side_effect=_tracked_render):
        t1 = threading.Thread(target=_worker, args=(1,))
        t2 = threading.Thread(target=_worker, args=(2,))
        t1.start()
        t2.start()
        t1.join(timeout=10)
        t2.join(timeout=10)

    # stopped just after the original was copied, before its mark: the two files are the same, so it can be trusted
    p_gap, b_gap = make_photo("gap.png")
    k_gap = pe.original_of(str(p_gap))
    shutil.copy2(p_gap, k_gap)
    check("an unmarked original that's identical to the photo is confirmed", pe.original_state(str(p_gap)) == "ours")
    pe.save_edit(str(p_gap), {**pe.blank(), "turns": 1})
    check("so the photo can still be edited and reverted", pe.revert(str(p_gap)) and p_gap.read_bytes() == b_gap)

    # the original is read through once when editing starts, not at every move of a slider
    pe.save_edit(str(p_gap), {**pe.blank(), "turns": 1})
    from PySide6.QtCore import QCoreApplication
    app = QCoreApplication.instance() or QCoreApplication([])
    import huginn_app_photos
    photos = huginn_app_photos.Photos.__new__(huginn_app_photos.Photos)
    huginn_app_photos.QObject.__init__(photos)
    photos._pe, photos._version, photos._session = pe, 0, pe.Session(str(p_gap))
    with patch.object(pe, "_file_info", side_effect=AssertionError("read again")):
        photos.dragEdit("exposure", 0.2)
        check("moving a slider doesn't read the original again", photos.hasOriginal is True)

    check("two concurrent edits of one photo never overlap and neither fails",
          not errors and max_active[0] == 1 and pe.original_state(str(p_conc)) == "ours"
          and pe.original_of(str(p_conc)).read_bytes() == b_conc,
          (errors, max_active[0], pe.original_state(str(p_conc))))
    check("concurrently edited photo still reverts cleanly to exact original",
          pe.revert(str(p_conc)) and p_conc.read_bytes() == b_conc)
finally:
    shutil.rmtree(home, ignore_errors=True)

print(f"{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
