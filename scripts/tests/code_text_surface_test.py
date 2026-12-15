"""Check incremental edits, Qt undo, offsets and an in-flight edit on disk."""
import os
import random
import sys
import tempfile
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
home = tempfile.TemporaryDirectory()
os.environ.update(HOME=home.name, XDG_DATA_HOME=home.name, XDG_CONFIG_HOME=home.name, QT_QPA_PLATFORM="offscreen")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtGui import QGuiApplication, QTextCursor, QTextDocument
from forge_core.document import Document
from forge_core.editor_api import Editor
from forge_core.text_units import u16
from forge_qml.code import Code
from forge_qml.code_document import Doc
from forge_qml.qt_editor import QtTextSurface, raw_text
from surface_standin import StandIn

app = QGuiApplication([])
code = Code()
d = Doc("untitled:1")
d.text = "ab\nx\U0001f680yz\n"
code._docs.append(d)
q = QTextDocument()
code._track(d, q)
assert isinstance(d.editor.surface, QtTextSurface)
assert d.offset(0, 99) == 2 and code.posOf(0, 0, 99) == d.length16
assert code.posOf(0, 0, 4) == 4 and code.posOf(0, 1, -2) == 1
for at in range(-3, d.length16 + 4):
    block = q.findBlock(max(0, min(at, q.characterCount() - 1)))
    assert code.lineColOf(0, at) == [block.blockNumber(), at - block.position()]
    assert code.lineSpan(0, at) == [block.position(), block.position() + block.length() - 1]
    for line in range(-1, q.blockCount() + 2):
        block = q.findBlockByNumber(max(0, min(line, q.blockCount() - 1)))
        assert code.posOf(0, line, at) == min(q.characterCount() - 1, max(0, block.position() + at))

original = d.text
code.multiEdit(0, [[0, 1, "A"], [3, 4, "B"]])
code.multiEdit(0, [[1, 1, "!"]], True)
assert d.text == raw_text(q) == "A!b\nB\U0001f680yz\n"
q.undo()
assert d.text == raw_text(q) == original
q.redo()
assert d.text == raw_text(q) == "A!b\nB\U0001f680yz\n"
code._untrack(d)
QTextCursor(q).insertText("ignored")
assert not d.text.startswith("ignored")
code._track(d, q)
assert raw_text(q) == d.text and not q.isUndoAvailable()

other = Document(d.path)
other.text, other.version = d.text, d.version
stand = StandIn()
stand.editor = Editor(other, stand)
stand.editor.attach()
# Each batch includes a valid edit at the far end. Even that edit must be
# refused before the first cursor movement, without adding an Undo step.
for surface in (stand, d.editor.surface):
    version = surface.version
    last = d.length16
    for bad in ([(2, 1, "")], [(-1, 0, "")], [(0, last + 1, "")],
                [(3, 6, "a"), (1, 4, "b")], [(1, 5, "a"), (2, 2, "b")]):
        batch = [*bad, (last, last, "never")]
        assert not surface.apply_edits(surface.id, batch, version)
        assert surface.version == version == d.version == other.version
        assert raw_text(q) == d.text == stand.text == other.text and not q.isUndoAvailable()
for surface in (stand, d.editor.surface):
    assert surface.apply_edits(surface.id, [(0, 1, "C"), (1, 2, "D")], surface.version)
assert stand.text.startswith("CD")
assert d.text == other.text == stand.text == raw_text(q)
rng = random.Random(108)
alphabet = "ab\n\u00a0\u03c0\U0001f680\U0001f331"
for n in range(2000):
    old = stand.text
    start = rng.randrange(len(old) + 1)
    end = rng.randrange(start, len(old) + 1) if n % 3 else start
    insert = "" if n % 3 == 1 else "".join(rng.choices(alphabet, k=rng.randrange(1, 12)))
    if old[start:end] == insert:
        insert += "x"
    edits = [(u16(old, start), u16(old, end), insert)]
    assert stand.editor.apply(edits, other.version)
    assert d.editor.apply(edits, d.version)
    assert raw_text(q) == d.text == other.text == stand.text == old[:start] + insert + old[end:], n
    assert d.version == d.editor.surface.version == other.version == stand.version, n
    pos = rng.randrange(d.length16 + 1)
    block = q.findBlock(pos)
    assert d.line_col(pos) == (block.blockNumber(), pos - block.position())
    assert d.line_span(pos) == (block.position(), block.position() + block.length() - 1)
q.deleteLater()
QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
assert d.editor is None
code.leaving()

path = Path(home.name) / "sample.txt"
path.write_bytes(b"one\r\ntwo\r\n")
tab = Doc(str(path))
tab.load()
delayed = StandIn()
delayed.editor = Editor(tab, delayed)
delayed.editor.attach()
delayed.paused = True
delayed.type([(3, 3, "\U0001f680")])
assert not tab.dirty
saved = []
delayed.editor.flush(lambda version: saved.append((version, tab.save())))
assert saved == [(2, "")] and path.read_bytes() == "one\U0001f680\r\ntwo\r\n".encode()
print("2,000 Qt edits, undo, offset limits, detachment and a delayed CRLF write passed.")
