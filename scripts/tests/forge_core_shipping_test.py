"""Shipping reads notes off-loop, preserves edits and requests only valid tasks."""
import os
import sys
import tempfile
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
apps = Path(sys.argv[1]).resolve() / "apps"
sys.path.insert(0, str(apps))
for name in ("PySide6", "shiboken6", "gi", "huginn_app", "forge_qml"):
    sys.modules[name] = None
home = tempfile.TemporaryDirectory()
os.environ.update(HOME=home.name, XDG_DATA_HOME=home.name, XDG_CONFIG_HOME=home.name)
from forge_core.loop_headless import HeadlessLoop
from forge_core.workspace import Workspace

loop = HeadlessLoop()
w = Workspace(loop)

import threading
from unittest.mock import patch
import huginn_ship as ship

w._root = Path(home.name)
panel = w.ship
tasks, reads = [], []
panel.wantsTask.connect(tasks.append)


def notes(root):
    reads.append(threading.get_ident())
    return "Release notes"


with patch.object(ship, "default_notes", notes), patch.object(ship, "find_butler", return_value=""):
    w.shipRefresh.emit()
    assert panel.notes == "Release notes" and reads == [threading.get_ident()]
    panel._notes = ""
    panel.refresh_async()
    assert loop.run_until(lambda: panel.notes == "Release notes", 5)
    assert reads[-1] != threading.get_ident()
    pending = []
    with patch("forge_core.shipping.background", side_effect=lambda loop, work, done: pending.append((done, work()))):
        panel.refresh_async()
    panel.setNext("1.0", "Written while Git was busy", True)
    deliver, earlier = pending.pop()
    deliver(earlier)
    assert panel.version == "1.0" and panel.notes == "Written while Git was busy"
    panel.ship("unknown")
    assert not tasks
    panel.ship("check")
    assert tasks == ["ship:check"] and ship.next_release(w._root)["version"] == "1.0"
    assert panel.notes == "Written while Git was busy"
loop.close()
home.cleanup()
print("Shipping reads notes off-loop, preserves edits and requests only valid tasks.")
