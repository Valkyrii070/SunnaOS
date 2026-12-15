"""Rename, format and Replace All respect newer typing."""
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

from forge_core.document import Document
from forge_core.editor_api import CHANGED, Editor
from surface_standin import StandIn


class Helper:
    up = True
    caps = {"renameProvider": True, "documentFormattingProvider": True}

    def __init__(self):
        self.requests = []

    def request(self, method, params, callback):
        self.requests.append((method, callback))


helper = Helper()
w._client_for = lambda doc, start: helper
w._push_changes = lambda: None
path = Path(home.name) / "one.txt"
path.write_text("cat")
doc = Document(str(path))
doc.load()
w._docs = [doc]
surface = StandIn()
surface.editor = Editor(doc, surface)
surface.editor.attach()
messages = []
w.said.connect(lambda message, bad: messages.append(message))
change = {"range": {"start": {"line": 0, "character": 0}, "end": {"line": 0, "character": 3}}, "newText": "dog"}

# A helper reply for an earlier copy is discarded even if the edits look valid.
w.renameSymbol(0, 0, 1, "dog")
surface.paused = True
surface.type([(3, 3, "!")])
method, reply = helper.requests.pop()
assert method == "textDocument/rename"
reply({"changes": {doc.uri: [change]}}, None)
assert doc.text == surface.text == "cat!" and len(helper.requests) == 1
surface.paused = False
helper.requests.pop()[1]({"changes": {doc.uri: [change]}}, None)
assert doc.text == surface.text == "dog!"

w.format(0)
for _ in range(2):
    surface.type([(0, 0, "x")])
    method, reply = helper.requests.pop()
    assert method == "textDocument/formatting"
    reply([change], None)
assert not helper.requests and messages[-1] == CHANGED
assert doc.text == "xxdog!"

# A change that had not reached the preview shifts every match by one.
reports = []
w.replaceDone.connect(reports.append)
item = dict(name="one.txt", path=str(path), doc=doc, text=doc.text, edits=[[2, 5, "cat"]], places=1)


def edits_of(text):
    start = text.index("dog")
    return [[start, start + 3, "cat"]]


w._rep_plan = ([item], [], edits_of, ("dog", True, False, False), w._root)
surface.paused = True
surface.type([(0, 0, "y")])
assert w.replaceAll() == ""
assert loop.run_until(lambda: bool(reports), 3)
surface.deliver()
assert doc.text == surface.text == "yxxcat!"
assert path.read_text() == "cat"
# The surface may receive another keystroke between the flush and the edit.
original = surface.apply_edits


def type_first(*args):
    surface.apply_edits = original
    surface.type([(0, 0, "!")])
    return original(*args)


surface.apply_edits = type_first
w.format(0)
helper.requests.pop()[1]([change], None)
assert len(helper.requests) == 1 and doc.text == surface.text == "!yxxcat!"
helper.requests.pop()[1]([], None)
assert not helper.requests
loop.close()
home.cleanup()
print("Rename, format and Replace All respect newer typing.")
