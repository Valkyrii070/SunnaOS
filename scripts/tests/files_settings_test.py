"""Files and remembered drives share their settings safely."""

import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch


assert os.geteuid() != 0
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))

with TemporaryDirectory() as tmp:
    os.environ.update(HOME=tmp, XDG_DATA_HOME=tmp, XDG_CONFIG_HOME=tmp, XDG_CACHE_HOME=tmp)
    from PySide6.QtGui import QGuiApplication
    import huginn_app_files as files
    import huginn_drives as drives
    import huginn_store as store

    app = QGuiApplication([])
    root = Path(tmp)
    prefs = files.DATA_HOME / "files.json"
    store.write_json(prefs, {"future": {"value": 1}, "keepDrives": ["initial"], "pins": ["/initial"]})
    with patch.object(files.Files, "refreshDrives"):
        window = files.Files(root)
    errors = []
    window.failed.connect(errors.append)
    with store.locked(prefs):
        window._hidden = True
        window._keep()
        drives.keep(prefs, "another", True, later=window._prefs_later)
        latest = store.read_json(prefs, {})
        latest["future"]["value"] = 2
        store.write_json(prefs, latest)
    assert window._prefs_later.settle()
    assert store.read_json(prefs, {}) == {
        "future": {"value": 2}, "keepDrives": ["initial", "another"], "pins": ["/initial"], "hidden": True
    }
    drives.keep(prefs, "initial", False)
    assert drives.kept(prefs) == ["another"]
    assert store.read_json(prefs)["pins"] == ["/initial"]

    with patch.object(store, "write_json", side_effect=OSError("injected save failure")), \
         patch.object(window, "_drive", return_value={"uuid": "another", "mounted": True}), \
         patch.object(window, "eject") as eject:
        window.closeDrive("fake-drive")
        eject.assert_called_once_with("fake-drive")
    assert any("injected save failure" in err for err in errors)
    assert drives.kept(prefs) == ["another"]

    with patch.object(store, "write_json", side_effect=OSError("injected disk error")):
        window._hidden = False
        window._keep()
        assert not window._prefs_later.settle()
    app.processEvents()
    assert any("injected disk error" in err for err in errors)
    assert store.read_json(prefs)["hidden"]

    bad = b'{"keepDrives":'
    prefs.write_bytes(bad)
    try:
        drives.kept(prefs)
    except store.Damaged as err:
        assert Path(err.kept).read_bytes() == bad
    else:
        raise AssertionError("A damaged settings file was reported as readable")

    damaged_home = root / "damaged"
    damaged_home.mkdir()
    (damaged_home / "files.json").write_bytes(bad)
    with patch.object(files, "DATA_HOME", damaged_home), patch.object(files.Files, "refreshDrives"):
        damaged_window = files.Files(root)
    load_errors = []
    damaged_window.failed.connect(load_errors.append)
    app.processEvents()
    assert any("kept as" in err for err in load_errors)
    kept, = damaged_home.glob("files.json.damaged-*")
    assert kept.read_bytes() == bad
    print("Files and Drives retain shared settings and report damaged files and failed saves")
