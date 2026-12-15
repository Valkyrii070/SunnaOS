"""Container discovery, terminal handoff and Stop work with a stand-in engine."""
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

from unittest.mock import patch
import huginn_container as hc

root = Path(home.name)
os.environ["XDG_CACHE_HOME"] = home.name
w._root = root
(root / ".devcontainer.json").write_text('{"image":"example.invalid/test:1","name":"Dev"}')
sent, results = [], []
w.terminal_sender = lambda: sent.append
with patch.object(hc, "engine", return_value="docker"), patch.object(hc, "state", return_value="running") as state:
    w._box_found()
    assert w._place()[0] is hc and w._get_container()["running"]
    w.containerShell()
    assert b"docker exec" in sent[-1]
    w.container_info_async(results.append)
    assert loop.run_until(lambda: results, 4) and results.pop()["running"]
    with patch.object(hc, "stop_command", return_value=[sys.executable, "-c", "pass"]):
        w.containerStop()
        assert loop.run_until(lambda: not w._stopping_boxes, 4)
        assert not w._box
        assert w.containerOpen() == "" and w._box
        w.containerStop_async()
        assert loop.run_until(lambda: not w._stopping_boxes, 4)
    state.return_value = "stopped"
    w.containerOpen_async(results.append)
    assert loop.run_until(lambda: results, 4) and results.pop() == ""
    assert w._box_poll.isActive() and b"docker start" in sent[-1]
    state.return_value = "running"
    w._box_status.write_text("0")
    w._box_check()
    assert loop.run_until(lambda: bool(w._box), 4)
    assert not w._box_poll.isActive()
loop.close()
home.cleanup()
print("Container discovery, terminal handoff and Stop work with a stand-in engine.")
