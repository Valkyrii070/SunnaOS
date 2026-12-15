"""Workspace breakpoints, watch state, launch, attach and off-loop debugger probes."""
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

import huginn_debug as hd
import huginn_remote as hr
from forge_core import debug_probes as probes
from forge_core.file_content import FileContent

root = Path(home.name)
path = root / "main.py"
path.write_text("x = 1\nprint(x)\n")
doc = FileContent(str(path))
doc.load()
w._root, w._roots, w._docs, w._at = root, [root], [doc], 0
w.toggleBreakpoint(0, 1)
w.editBreakpoint(0, 1, "x > 0", "", "")
assert w.breakpointsOf(0) == [1]
assert w.breakpointList()[0]["condition"] == "x > 0"
w._dbg.addWatch("x")
w.keepDebug()
saved = w.breakpoints(), w.debug_settings()
w.removeBreakpoint(str(path), 1)
assert not w.breakpointsOf(0)
w.restoreDebug.emit(*saved)
assert w.breakpointsOf(0) == [1] and w._dbg.watches[0]["expr"] == "x"
jumps = []
w.jump.connect(lambda *args: jumps.append(args))
w._dbg.landed.emit(str(path), 1)
assert jumps == [(0, 1, 0)]

started = []
w._dbg.start = lambda *args, **kwargs: started.append(args)
owner = threading.get_ident()
workers = []


def available(*args):
    workers.append(threading.get_ident())
    return True


def result(fn, *args, **kwargs):
    answers = []
    fn(loop, *args, **kwargs, callback=lambda value: answers.append((value, threading.get_ident())))
    assert loop.run_until(lambda: bool(answers), 5)
    value, delivered = answers[0]
    assert delivered == owner
    return value


with patch.object(hd, "has_debugpy", available):
    w.startDebug()
    assert started[-1][2] == "debugpy" and workers == [owner]
    assert result(probes.adapter_for_async, "Python", str(path), root) == started[-1][:3]
    assert result(probes.has_debugpy_async, "python3")
    assert result(probes.attach_for_async, "python", pid=123) == hd.attach_for("python", pid=123)
    assert all(thread != owner for thread in workers[1:-1])
with patch.object(hd, "gdb_has_dap", available):
    args = (str(path), root)
    assert result(probes.native_for_async, *args) == hd.native_for(*args)
    assert workers[-2] != owner and workers[-1] == owner
    engine = root / "Engine/Binaries/Linux/UnrealEditor"
    engine.parent.mkdir(parents=True)
    engine.touch()
    project = root / "game.uproject"
    assert result(probes.unreal_for_async, project, str(root)) == hd.unreal_for(project, str(root))

(root / "project.godot").write_text("config_version=5\n")
with patch.object(hd, "port_open", available):
    w.debugGame("godot")
    assert started[-1][4] == "launch"
    assert result(probes.godot_for_async, root, reachable=available) == started[-1][:3]
    w.attachGodot()
    assert started[-1][4] == started[-1][1]["request"] == "attach"
with patch.object(hr, "probe", return_value=(0, "/home/me")):
    assert result(probes.remote_home_async, {}) == hr.probe({}, "pwd")
    assert result(probes.remote_probe_async, hr, {}, "python3") == probes.remote_probe(hr, {}, "python3")
assert isinstance(result(probes.adapter_for_async, "Unknown", str(path), root), ValueError)
loop.close()
home.cleanup()
print("Breakpoints, Watch, source jumps, launch, attach and debugger probes passed without Qt.")
