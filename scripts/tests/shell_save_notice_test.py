"""Failed layout saves and set-aside shell settings show a single notice."""
import errno
import os
import sys
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtGui import QGuiApplication

if os.geteuid() == 0:
    raise SystemExit("Run as an ordinary user")
root = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(root / "shell"), str(root / "apps")]

with TemporaryDirectory() as tmp:
    os.environ.update(HOME=tmp, XDG_CONFIG_HOME=tmp, XDG_STATE_HOME=tmp)
    from huginn_shell import Apps, DOCK
    from huginn_stacks import Stacks
    from huginn_system import System
    import huginn_store

    app = QGuiApplication([])
    system = System(True)
    system._demo = False
    launcher = Apps(True)
    launcher._demo = False
    calls = []
    notified = threading.Event()

    def notice(title, words):
        calls.append((title, words))
        notified.set()

    with patch.object(Stacks, "_notice", side_effect=notice):
        DOCK.parent.mkdir(parents=True)
        DOCK.write_text("bad JSON")
        layout = system._sets_file()
        layout.write_text("bad JSON")
        for _ in range(2):
            launcher._read_pins()
            system._read_sets()
        assert [title for title, _ in calls] == ["Dock pins could not be read", "Window layouts could not be read"]
        assert all("was kept as" in body for _, body in calls)
        notified.clear()

        with patch.object(huginn_store, "write_json", side_effect=OSError(errno.ENOSPC, "disk full")):
            system.saveWindowSet("Working")
            assert notified.wait(5)
        assert calls[2:] == [("Window layouts could not be saved", "There isn’t enough room.")]

print("3 of 3 shell notice checks passed")
