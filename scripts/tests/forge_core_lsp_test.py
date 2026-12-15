"""Exercise the language protocol through real pipes without either frontend."""
import os
import sys
import tempfile
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
from forge_core import lsp
from forge_core.loop_headless import HeadlessLoop

TIMEOUT = 5
SERVER = r"""
import json
import sys
import time


def read():
    size = int(sys.stdin.buffer.readline().split(b":")[1])
    assert sys.stdin.buffer.readline() == b"\r\n"
    return json.loads(sys.stdin.buffer.read(size))


def send(msg):
    body = json.dumps(msg, ensure_ascii=False).encode()
    # A read can end in the middle of a header, a body or a UTF-8 character.
    frame = b"Content-Length: %d\r\n\r\n" % len(body) + body
    for part in (frame[:8], frame[8:24], frame[24:]):
        sys.stdout.buffer.write(part)
        sys.stdout.buffer.flush()


init = read()
assert init["method"] == "initialize"
send({"id": init["id"], "result": {"capabilities": {"hoverProvider": True}}})
assert read()["method"] == "initialized"
assert read()["method"] == "workspace/didChangeConfiguration"
while True:
    msg = read()
    method = msg.get("method")
    if method == "textDocument/didOpen":
        send({"method": "textDocument/publishDiagnostics",
              "params": {"uri": msg["params"]["uri"], "diagnostics": [{"message": "caf\u00e9", "range": {"start": {"line": 2}}}]}})
    elif method == "textDocument/hover":
        send({"id": 47, "method": "workspace/applyEdit", "params": {"edit": {"changes": {}}}})
        assert read()["result"]["applied"] is True
        send({"id": msg["id"], "result": "hovered"})
    elif method == "crash":
        sys.exit(7)
    elif method == "stall":
        time.sleep(60)
    elif method == "badHeader":
        sys.stdout.buffer.write(b"Content-Length: " + b"9" * 5000 + b"\r\n\r\n")
        sys.stdout.buffer.flush()
        time.sleep(60)
    elif method == "shutdown":
        assert read()["method"] == "exit"
        sys.exit(0)
"""


def exercise(root):
    server = root / "helper.py"
    server.write_text(SERVER)
    loop = HeadlessLoop()
    clients = []

    def start():
        client = lsp.LspClient(loop, [sys.executable, str(server)], root, "python")
        clients.append(client)
        return client

    try:
        c = start()
        events = []
        stopped = []
        c.ready.connect(lambda: events.append("ready"))
        c.diagnostics.connect(lambda uri, rows: events.append((uri, rows[0]["message"], rows[0]["line"])))
        c.stopped.connect(lambda: stopped.append(True))
        c.on_edit = lambda edit: edit == {"changes": {}}
        c.notify("textDocument/didOpen", {"uri": root.as_uri()})
        c.request("textDocument/hover", {}, lambda result, error: events.append((result, error)))
        assert loop.run_until(lambda: len(events) == 3, TIMEOUT)
        assert events == ["ready", (root.as_uri(), "caf\u00e9", 2), ("hovered", None)], events
        assert c.up and c.caps["hoverProvider"]
        c.stop()
        assert loop.run_until(lambda: not c.alive, TIMEOUT)
        assert c.proc.returncode == 0 and not stopped

        c = start()
        c.stopped.connect(lambda: stopped.append(True))
        errors = []
        c.request("crash", {}, lambda result, error: errors.append(error))
        assert loop.run_until(lambda: bool(stopped), TIMEOUT)
        assert c.proc.returncode == 7 and errors == [{"message": "the helper stopped"}]

        c = start()
        assert loop.run_until(lambda: c.up, TIMEOUT)
        lsp.LSP_WAIT_MS = 50
        c.request("stall", {}, lambda result, error: errors.append(error))
        assert loop.run_until(lambda: len(errors) == 2, TIMEOUT)
        assert "in time" in errors[-1]["message"]
        c.stop()
        assert loop.run_until(lambda: not c.alive, TIMEOUT)
        assert c.proc.returncode < 0 and len(errors) == 2

        c = start()
        c.notify("badHeader", {})
        assert loop.run_until(lambda: not c.alive, TIMEOUT)
        assert c.proc.returncode < 0

        missing = lsp.LspClient(loop, [str(root / "missing")], root, "python")
        failed = []
        missing.failed.connect(failed.append)
        assert loop.run_until(lambda: bool(failed), TIMEOUT)
        assert not missing.alive
    finally:
        for c in clients:
            c.proc.dispose()
        loop.close()


with tempfile.TemporaryDirectory() as folder:
    exercise(Path(folder))
print("Headless initialization, queued requests, edits, diagnostics, timeouts, shutdown and failures passed.")
