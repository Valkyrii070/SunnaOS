"""Exercise Forge's Godot DAP session and the bridge shutdown race."""
import os
import sys
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
import huginn_debug as hd

app = QCoreApplication([])
adapter = """
import json, sys, time
length = int(sys.stdin.buffer.readline().split(b':')[1])
sys.stdin.buffer.readline()
request = json.loads(sys.stdin.buffer.read(length))
time.sleep(.08)
reply = dict(type='response', request_seq=request['seq'],
             success=request['command']=='disconnect' and request['arguments']['terminateDebuggee']==(sys.argv[1]=='launch'))
data = json.dumps(reply).encode()
sys.stdout.buffer.write(b'Content-Length: %d\\r\\n\\r\\n' % len(data) + data)
"""
for mode in ("launch", "attach"):
    dbg = hd.Debugger()
    dbg._adapter, dbg._request, dbg._state = "Godot", mode, "stopped"
    dbg._client = hd.DapClient([sys.executable, "-c", adapter, mode], ".", dbg)
    dbg._client.event.connect(dbg._event)
    dbg._client.gone.connect(dbg._ended)
    dbg.stop()
    assert dbg.console[-1]["text"].startswith("Stopped" if mode == "launch" else "Detached"), dbg.console
print("Godot stop and detach waited for the editor's reply.")

dbg = hd.Debugger()
dbg._state = "running"
dbg._awaiting_game = True
dbg._event("exited", {"exitCode": 0})
dbg._event("terminated", {})
assert dbg.state == "running" and not dbg.console
dbg._event("process", {"startMethod": "launch"})
dbg._event("terminated", {})
assert dbg.state == "idle"
print("Only the new game's exit ends the session.")


class Launch:
    def request(self, command, args, then):
        assert command == "launch"
        self.ack = then


for announced in (False, True):
    dbg = hd.Debugger()
    launch = Launch()
    dbg._client = launch
    dbg._adapter, dbg._request, dbg._state = "Godot", "launch", "running"
    dbg._launch, dbg._after = ([], {}), []
    dbg._awaiting_game = True
    dbg._initialized({}, None)
    dbg._event("exited", {"exitCode": 1})
    dbg._event("terminated", {})
    assert not dbg._launch_timer.isActive()
    launch.ack({}, None)
    assert dbg._launch_timer.isActive() and dbg.state == "running"
    dbg._client = None  # No actual bridge to close in this replay.
    dbg._launch_timer.setInterval(20)
    if announced:
        dbg._event("process", {})
    loop = QEventLoop()
    QTimer.singleShot(100, loop.quit)
    loop.exec()
    if announced:
        assert dbg.state == "running" and not dbg.console
    else:
        assert dbg.state == "idle" and "Godot’s output" in dbg.console[-1]["text"]
print("An early exit ends a failed launch, but a late process announcement cancels the warning.")


class Objects:
    def request(self, command, args, then):
        assert command == "variables"
        values = {2: ("player", "Object", "<EncodedObjectAsID#-88>", 8),
                  8: ("Members", "Category", "1", 31), 31: ("health", "int", "7", 0)}
        name, kind, value, ref = values[args["variablesReference"]]
        then({"variables": [dict(name=name, type=kind, value=value, variablesReference=ref)]}, None)


dbg._client = Objects()
dbg._adapter = "Godot"
dbg._rows = [dict(ref=2, depth=0, scope=True)]
dbg.expand(2)
assert dbg.variables[1]["shown"] == "Object"
dbg.expand(8)
assert dbg.variables[-1]["name"] == "health" and dbg.variables[-1]["value"] == "7"
dbg.expand(8)
assert len(dbg.variables) == 2
print("Opening an object reveals the script fields.")

game = "Godot_v4.8-stable_linux.x86_64"
assert hd.godot_game(game, [game, "--editor-pid", "55", "--remote-debug", "tcp://127.0.0.1:6007"])
assert hd.godot_game("godot4", ["godot4", "--path", "."])
assert not hd.godot_game(game, [game, "--editor", "--path", "."])
assert not hd.godot_game("python", ["python", "godot.py"])
assert not hd.godot_game("godot", ["godot", "--headless", "--lsp-port", "6005"])
import tempfile

with tempfile.TemporaryDirectory() as folder:
    root = Path(folder)
    metadata = root / ".godot/editor/project_metadata.cfg"
    metadata.parent.mkdir(parents=True)
    metadata.write_text("[other]\nserver_keep_open=true\n")
    assert hd.godot_server_setting(root) == "off"
    metadata.write_text("[debug_options]\nserver_keep_open=true\n")
    assert hd.godot_server_setting(root) == "on"
print("Game discovery excludes editors and reads the saved server setting.")
