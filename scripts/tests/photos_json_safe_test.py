"""Photos: photos.json (favourites and edit history) safe save and damaged-file handling (item 72 / F20).

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/photos_json_safe_test.py .
"""
import errno
import json
import os
import shutil
import stat
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

if hasattr(os, "geteuid") and os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
home = Path(tempfile.mkdtemp(prefix="photos-json-safe-"))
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
data_dir = home / ".local/share/huginn"
data_dir.mkdir(parents=True)

sys.path[:0] = [str(ROOT / "apps"), str(ROOT / "shell")]

from PIL import Image  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

app = QGuiApplication([])

import huginn_app_photos as hap  # noqa: E402

ok = fail = 0


def check(what, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("FAIL", what, extra)


try:
    pic1 = pics / "fjord.png"
    pic2 = pics / "cabin.png"
    Image.new("RGB", (32, 24), (20, 90, 180)).save(pic1)
    Image.new("RGB", (32, 24), (180, 90, 20)).save(pic2)

    pfile = data_dir / "photos.json"

    # 1. Existing photos.json made by today's version loads identically
    legacy = {
        "favourites": [str(pic1)],
        "edits": {str(pic2): {"exposure": 0.25, "turns": 1, "filter": "warm"}},
    }
    pfile.write_text(json.dumps(legacy, indent=1), encoding="utf-8")
    ph = hap.Photos(target=pics)
    check("legacy photos.json loads favourites and edits identically",
          ph._favs == {str(pic1)} and ph._edits == legacy["edits"] and not ph.problem,
          (ph._favs, ph._edits, ph.problem))
    by_path = {it["path"]: it for it in ph.items}
    check("loaded items reflect legacy fav and edited flags",
          by_path[str(pic1)]["fav"] and not by_path[str(pic1)]["edited"]
          and by_path[str(pic2)]["edited"] and not by_path[str(pic2)]["fav"])

    # 2. Saving uses huginn_store (0600, fsync on file and parent folder, no temp leftovers)
    fsync_calls = []
    real_fsync = os.fsync
    with patch("os.fsync", side_effect=lambda fd: (fsync_calls.append(fd), real_fsync(fd))[1]):
        ph.toggleFavourite(str(pic2))
    saved = json.loads(pfile.read_text(encoding="utf-8"))
    check("toggleFavourite saves favourites and preserves edits through huginn_store",
          set(saved["favourites"]) == {str(pic1), str(pic2)} and saved["edits"] == legacy["edits"]
          and stat.S_IMODE(os.stat(pfile).st_mode) == 0o600 and len(fsync_calls) == 2
          and not list(data_dir.glob(".*photos.json*")),
          (saved, oct(os.stat(pfile).st_mode), len(fsync_calls)))

    # 3. Stop save at every step (full disk / fsync / replace): good copy stays intact, temp cleaned, error emitted
    good_bytes = pfile.read_bytes()
    for label, target_fn, exc in (
        ("full disk on fchmod", "os.fchmod", OSError(errno.ENOSPC, "No space left on device")),
        ("fsync failure", "os.fsync", OSError(errno.EIO, "Input/output error")),
        ("replace failure", "os.replace", OSError(errno.ENOSPC, "No space left on device")),
    ):
        said = []
        ph.failed.connect(said.append)
        with patch(target_fn, side_effect=exc):
            ph.toggleFavourite(str(pic1))
        ph.failed.disconnect(said.append)
        leftovers = list(data_dir.glob(".*photos.json*"))
        check(f"when {label} happens: good photos.json stays intact, temp cleaned, person told",
              pfile.read_bytes() == good_bytes and not leftovers and bool(said),
              (leftovers, said))

    # 4. Damaged photos.json: kept aside as .damaged-*, person told, never silently overwritten
    corrupt_bytes = b'{"favourites": ["/a.jpg"'
    pfile.write_bytes(corrupt_bytes)
    ph_bad = hap.Photos(target=pics)
    said_bad = []
    ph_bad.failed.connect(said_bad.append)
    app.processEvents()
    kept_files = sorted(data_dir.glob("photos.json.damaged-*"))
    check("damaged photos.json is moved aside with exact corrupt bytes preserved",
          len(kept_files) == 1 and kept_files[0].read_bytes() == corrupt_bytes and not pfile.exists(),
          kept_files)
    check("person is told via problem property and failed signal",
          "couldn't be read" in ph_bad.problem and kept_files[0].name in ph_bad.problem
          and any(kept_files[0].name in m for m in said_bad),
          (ph_bad.problem, said_bad))

    # Toggling a favourite now creates a new photos.json while keeping the damaged copy intact
    ph_bad.toggleFavourite(str(pic1))
    check("subsequent save creates fresh photos.json and keeps damaged copy untouched",
          pfile.is_file() and json.loads(pfile.read_text())["favourites"] == [str(pic1)]
          and kept_files[0].read_bytes() == corrupt_bytes)

    # 5. Non-dict JSON is also treated as damaged and quarantined
    for old in data_dir.glob("photos.json.damaged-*"):
        old.unlink()
    pfile.write_text("[1, 2, 3]", encoding="utf-8")
    ph_list = hap.Photos(target=pics)
    kept_list = sorted(data_dir.glob("photos.json.damaged-*"))
    check("non-dict photos.json is quarantined and reported",
          len(kept_list) == 1 and kept_list[0].read_text(encoding="utf-8") == "[1, 2, 3]" and bool(ph_list.problem),
          (kept_list, ph_list.problem))

    # 6. Transient read OSError (not moved aside): refuses to overwrite existing file
    for old in data_dir.glob("photos.json.damaged-*"):
        old.unlink()
    pfile.write_bytes(good_bytes)
    with patch("huginn_store.read_json", side_effect=OSError(errno.EACCES, "Permission denied")):
        ph_err = hap.Photos(target=pics)
    said_err = []
    ph_err.failed.connect(said_err.append)
    app.processEvents()
    ph_err.toggleFavourite(str(pic1))
    check("unreadable photos.json (OSError) is reported and never overwritten by later saves",
          pfile.read_bytes() == good_bytes and bool(ph_err.problem) and len(said_err) >= 1,
          (ph_err.problem, said_err))

    # 7. Unexpected inner types (favourites not list): refuses to overwrite existing file
    weird = b'{"favourites": "not-a-list", "edits": {}}'
    pfile.write_bytes(weird)
    ph_weird = hap.Photos(target=pics)
    ph_weird.toggleFavourite(str(pic1))
    check("photos.json with bad field types is reported and never overwritten",
          pfile.read_bytes() == weird and bool(ph_weird.problem), ph_weird.problem)
finally:
    shutil.rmtree(home, ignore_errors=True)

print(f"{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
