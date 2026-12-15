"""A Save through Code must wait for the last keystroke and remember what reached disk."""
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
home = tempfile.TemporaryDirectory()
os.environ.update(HOME=home.name, XDG_DATA_HOME=home.name, XDG_CONFIG_HOME=home.name,
                  XDG_CACHE_HOME=home.name, QT_QPA_PLATFORM="offscreen")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
from PySide6.QtGui import QGuiApplication, QTextCursor, QTextDocument
from forge_core.editor_api import Editor
from huginn_code import Code
from surface_standin import StandIn


class Deferred(StandIn):
    """Hold the acknowledgement too, just as a separate editor process could."""

    def __init__(self):
        super().__init__()
        self.paused = True
        self.replies = []

    def flush(self, doc_id, then):
        self.replies.append(then)

    def acknowledge(self):
        self.deliver()
        self.replies.pop(0)(self.version)


app = QGuiApplication([])
code = Code()
root = Path(home.name)
path = root / "one.txt"
path.write_bytes(b"one\r\ntwo\r\n")
code.openFile(str(path))
d = code._docs[0]
surface = Deferred()
surface.editor = Editor(d, surface)
surface.editor.attach()
surface.type([(3, 3, "\U0001f680")])
assert not d.dirty
assert code.save(0, False) == "pending"
assert path.read_bytes() == b"one\r\ntwo\r\n" and d.saved_version == 1
# A tab may move while waiting. Never write using its former index.
second = root / "two.txt"
second.write_text("untouched")
code.openFile(str(second))
code.move(0, 1)
surface.acknowledge()
assert path.read_bytes() == "one\U0001f680\r\ntwo\r\n".encode()
assert second.read_text() == "untouched"
assert not d.dirty and d.saved_version == surface.version == d.version == 2

surface.type([(0, 0, "!")])
assert code.saveAll() == 0 and len(surface.replies) == 1
surface.acknowledge()
assert path.read_text().startswith("!one") and d.saved_version == 3
surface.type([(0, 1, "?")])
messages = []
code.said.connect(lambda message, bad: messages.append(message))
assert code.save(1, False) == "pending"
path.write_text("from elsewhere")
os.utime(path, (d.mtime + 10, d.mtime + 10))
surface.acknowledge()
assert path.read_text() == "from elsewhere" and d.dirty and d.saved_version == 3
assert "changed on disk" in messages[-1]

# Tidying is itself an edit. Its report must arrive before the final write.
with patch.object(code, "_config", return_value={"insert_final_newline": "true", "trim_trailing_whitespace": "true"}):
    surface.type([(0, len(surface.text.encode("utf-16-le")) // 2, "fresh  ")])
    assert code.save(1, True) == "pending"
    surface.acknowledge()
    assert len(surface.replies) == 1 and path.read_text() == "from elsewhere"
    surface.acknowledge()
    assert path.read_bytes() == b"fresh\r\n"
    assert d.saved_version == d.version == surface.version and not d.dirty

surface.type([(0, 0, "later")])
assert not code._save_first()
code.close(1, True)
surface.acknowledge()
assert path.read_bytes() == b"fresh\r\n"
q = QTextDocument()
tab = code._docs[0]
code._track(tab, q)
QTextCursor(q).insertText("now ")
with patch("huginn_store.write_bytes", side_effect=OSError("disk full")):
    assert code.save(0, False) == "failed"
assert tab.saved_version == 1 and tab.dirty
assert code.save(0, False) == ""
assert second.read_text() == "now untouched\n" and tab.saved_version == tab.version == 3
assert code.saveAll() == 0 and code._save_first()
# The formatter also has an asynchronous callback. It must flush again before
# writing, without recursively asking the helper to format its own changes.
callbacks = []
client = SimpleNamespace(up=True, caps={"documentFormattingProvider": True}, notify=lambda *args: None)
with patch.object(code, "_client_for", return_value=client), patch.object(code, "_config", return_value={"format_on_save": "true"}), \
        patch.object(code, "format", side_effect=lambda index, then: callbacks.append(then)):
    QTextCursor(q).insertText("before ")
    assert code.save(0, False) == "pending"
    assert second.read_text() == "now untouched\n"
    QTextCursor(q).insertText("after ")
    callbacks.pop()()
    assert not callbacks and second.read_text() == "after before now untouched\n"
    assert tab.saved_version == tab.version and not tab.dirty
code.leaving()
print("Save waited for typing and tidy, preserved CRLF, detected a disk change and kept Qt synchronous.")
