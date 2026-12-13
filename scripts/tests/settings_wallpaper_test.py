"""Wallpaper copies run off the UI thread, with the latest choice winning."""
import os
import sys
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication

sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
import huginn_settings as settings
import huginn_store as store

if os.geteuid() == 0:
    raise SystemExit("Run as an ordinary user")

app = QCoreApplication([])


def wait_for(predicate):
    stop = time.monotonic() + 5
    while not predicate() and time.monotonic() < stop:
        app.processEvents()
        time.sleep(0.01)
    assert predicate()


with TemporaryDirectory() as tmp, patch.object(settings, "DATA", Path(tmp)):
    root = Path(tmp)
    folder = root / "huginn" / "wallpapers"
    folder.mkdir(parents=True)
    old = folder / "old.png"
    old.write_bytes(b"old")
    seen = []
    shell = SimpleNamespace(PICTURES=(".png",), _later=SimpleNamespace(settle=lambda: True),
                            set=lambda key, value: seen.append((key, Path(value).read_bytes())))
    system = settings.SystemSettings(False, shell)
    errors = []
    system.said.connect(lambda msg, bad: errors.append(msg) if bad else None)
    system.setWallpaper(str(root / "missing.png"))
    wait_for(lambda: errors)
    assert old.read_bytes() == b"old" and not seen

    first, last = root / "first.png", root / "last.png"
    first.write_bytes(b"first")
    last.write_bytes(b"last")
    release = threading.Event()
    copying = threading.Event()
    made_first = threading.Event()
    copy_file = store.copy_file

    def copy(source, target, **kwargs):
        assert threading.current_thread() is not threading.main_thread()
        if source == first:
            copying.set()
            if not release.wait(5):
                raise OSError("Test timed out")
        result = copy_file(source, target, **kwargs)
        if source == first:
            made_first.set()
        return result

    with patch.object(store, "copy_file", copy):
        system.setWallpaper(str(first))
        wait_for(copying.is_set)
        assert old.exists()
        try:
            system.setWallpaper(str(last))
            wait_for(lambda: seen == [("wallpaper", b"last")] and not old.exists())
        finally:
            release.set()
        wait_for(lambda: made_first.is_set() and len(list(folder.iterdir())) == 1)
        assert seen == [("wallpaper", b"last")]
        assert next(folder.iterdir()).stat().st_mode & 0o777 == 0o600

print("3 of 3 wallpaper checks passed")
