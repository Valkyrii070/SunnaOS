"""Exercise Forge's Godot DAP session and the bridge shutdown race."""
import os
import sys
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
from PySide6.QtCore import QCoreApplication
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
