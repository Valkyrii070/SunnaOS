"""Exercise a full debug session without loading a window toolkit."""
import os
import sys
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
from forge_core.dap import Debugger
from forge_core.loop_headless import HeadlessLoop

SERVER = r"""
import json
import sys


def send(**message):
    data = json.dumps(message).encode()
    sys.stdout.buffer.write(b"Content-Length: %d\r\n\r\n" % len(data) + data)
    sys.stdout.buffer.flush()


line = 12
while True:
    header = sys.stdin.buffer.readline()
    if not header:
        break
    size = int(header.split(b":")[1])
    assert sys.stdin.buffer.readline() == b"\r\n"
    request = json.loads(sys.stdin.buffer.read(size))
    command = request["command"]
    body = {}
    if command == "stackTrace":
        body["stackFrames"] = [dict(id=4, line=line, name="tick", source={"path": "/sample.gd"})]
    elif command == "threads":
        body["threads"] = [dict(id=1, name="Main")]
    elif command == "scopes":
        body["scopes"] = [dict(name="Locals", variablesReference=1)]
    elif command == "variables":
        body["variables"] = [dict(name="count", value="7", type="int")]
    elif command == "evaluate":
        assert request["arguments"]["expression"] == "count + 1"
        body["result"] = "8"
    elif command == "next":
        line += 1
    send(type="response", request_seq=request["seq"], success=True, command=command, body=body)
    if command == "launch":
        send(type="event", event="initialized")
    elif command in ("configurationDone", "next"):
        send(type="event", event="stopped", body=dict(threadId=1, reason="step"))
    elif command == "disconnect":
        break
"""

loop = HeadlessLoop()
debugger = Debugger(loop)
try:
    launches = []
    debugger.build_first([sys.executable, "-c", "exit(1)"], ".", "test", lambda: launches.append(False))
    assert loop.run_until(lambda: debugger.state == "idle", 5)
    assert not launches and "failed" in debugger.console[-1]["text"]
    debugger.build_first([sys.executable, "-c", "import time; time.sleep(60)"], ".", "test", lambda: launches.append(False))
    debugger.stop()
    assert debugger.state == "idle"

    def launch():
        launches.append(True)
        debugger.start([sys.executable, "-c", SERVER], {}, "test", ".")

    debugger.addWatch("count + 1")
    debugger.build_first([sys.executable, "-c", "print('built')"], ".", "test", launch)
    assert loop.run_until(lambda: len(debugger.variables) == 2 and debugger.watches[0]["value"] == "8", 5)
    assert launches == [True] and any(row["text"] == "built" for row in debugger.console)
    assert debugger.variables[1]["value"] == "7"
    assert debugger.state == "stopped" and debugger.whereLine == 11
    debugger.stepOver()
    assert loop.run_until(lambda: debugger.state == "stopped" and debugger.whereLine == 12, 5)
    debugger.stop()
    assert debugger.state == "idle" and debugger.console[-1]["text"] == "Stopped."
    print("Build failure, cancellation, launch, stack, locals, Watch, step and Stop passed.")
finally:
    debugger.stop(quiet=True)
    loop.close()
