"""Real pipes with a stand-in debugger, including delayed Godot disconnect replies."""
import os
import sys
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
from forge_core.dap import DapClient
from forge_core.loop_headless import HeadlessLoop

ADAPTER = r"""
import json
import sys
import time


def read():
    header = sys.stdin.buffer.readline()
    size = int(header.split(b":")[1])
    assert sys.stdin.buffer.readline() == b"\r\n"
    return json.loads(sys.stdin.buffer.read(size))


def send(message):
    data = json.dumps(message).encode()
    header = b"Content-Length: %d\r\n\r\n" % len(data)
    for fragment in (header[:4], header[4:] + data[:3], data[3:]):
        sys.stdout.buffer.write(fragment)
        sys.stdout.buffer.flush()


def reply(request, body):
    send(dict(type="response", request_seq=request["seq"], command=request["command"], success=True, body=body))


request = read()
assert request["command"] == "initialize"
send([])
reply(request, {"supportsConfigurationDoneRequest": True})
send(dict(type="event", event="initialized"))
request = read()
assert request["command"] == "disconnect"
assert request["arguments"]["terminateDebuggee"] == (sys.argv[1] == "launch")
send(dict(type="event", event="terminated"))
time.sleep(0.05)
reply(request, {})
"""
loop = HeadlessLoop()
try:
    for mode in ("launch", "attach"):
        client = DapClient(loop, [sys.executable, "-c", ADAPTER, mode], ".")
        events = []
        client.event.connect(lambda name, body: events.append(name))
        client.gone.connect(lambda: events.append("gone"))
        try:
            client.request("initialize", {}, lambda body, err: events.append(body))
            assert loop.run_until(lambda: "initialized" in events, 5)
            loop.post(lambda: events.append("other callback"))
            assert client.disconnect_adapter(mode == "launch", godot=True)
            assert events == [{"supportsConfigurationDoneRequest": True}, "initialized"]
        finally:
            client.stop()
        assert loop.run_until(lambda: "other callback" in events, 1)
    print("Disconnect waits only for the matching reply and preserves launch versus attach.")
finally:
    loop.close()
