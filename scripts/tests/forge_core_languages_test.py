"""The workspace opens documents over real LSP pipes with no window."""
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

from forge_core.file_content import FileContent
from forge_core.languages import LANGS

SERVER = r"""
import json
import sys

while True:
    header = sys.stdin.buffer.readline()
    if not header:
        break
    size = int(header.split(b":")[1])
    assert sys.stdin.buffer.readline() == b"\r\n"
    msg = json.loads(sys.stdin.buffer.read(size))
    method = msg["method"]
    if method == "exit":
        break
    if method == "textDocument/didOpen":
        uri = msg["params"]["textDocument"]["uri"]
        reply = {"method": "textDocument/publishDiagnostics", "params": {"uri": uri, "diagnostics": [{"message": "fixture", "range": {"start": {"line": 0}}}]}}
    elif "id" in msg:
        result = {
            "initialize": {"capabilities": {"hoverProvider": True, "definitionProvider": True}},
            "textDocument/completion": [{"label": "player_name"}],
            "textDocument/hover": {"contents": "Player name"},
            "textDocument/definition": {"uri": msg["params"].get("textDocument", {}).get("uri"), "range": {"start": {"line": 2, "character": 3}}},
        }
        reply = {"id": msg["id"], "result": result.get(method)}
    else:
        continue
    body = json.dumps(reply).encode()
    sys.stdout.buffer.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
    sys.stdout.buffer.flush()
"""
root = Path(home.name)
path = root / "example #1.py"
path.write_text("player_name = 5\n")
doc = FileContent(str(path))
doc.load()
w._root, w._roots, w._docs = root, [root], [doc]
questions, completions, hovers, opened = [], [], [], []
w.askTrust.connect(questions.append)
w.completions.connect(lambda i, rows: completions.extend(rows))
w.hoverText.connect(lambda i, text: hovers.append(text))
w.fileRequested.connect(lambda *args: opened.append(args))
original = LANGS["Python"]
LANGS["Python"] = (*original[:5], [[sys.executable, "-I", "-c", SERVER]])
w._lsp_open(doc)
assert not w._servers and loop.run_until(lambda: bool(questions), 5)
w.trustAnswer(True)
client = w._client_for(doc, start=False)
try:
    assert loop.run_until(lambda: bool(doc.problems), 8)
    assert doc.problems[0]["message"] == "fixture"
    w.complete(0, 0, 3)
    w.hover(0, 0, 2)
    w.definition(0, 0, 2)
    assert loop.run_until(lambda: bool(completions and hovers and opened), 8)
    assert any(row["label"] == "player_name" for row in completions)
    assert hovers == ["Player name"] and opened == [(str(path), True, 2, 3)]
    assert not w._workspace_edit({"changes": {(root.parent / "outside").as_uri(): [{"newText": "x"}]}})
finally:
    LANGS["Python"] = original
    w._close_servers()
    assert loop.run_until(lambda: not client.alive, 8)
found = []
w.fixesFound.connect(lambda i, fixes: found.append(fixes))
w.quickFixes_async(0, 0, 0)
assert loop.run_until(lambda: bool(found), 5)
w.references_async(0, 0, 2)
assert loop.run_until(lambda: bool(w._results), 5)
assert w._results[0]["path"] == path.name
doc.text = "# comment\n" * 25000 + "if :"
w._lint_python(doc)
assert loop.run_until(lambda: doc.lint_proc is None, 8)
assert doc.problems[0]["line"] == 25000
loop.close()
print("Workspace trust, completion, hover, definition, diagnostics, edit bounds and large-file lint passed.")
