"""Type, undo, refuse stale edits, drain writes and recover from drift."""
import os
import sys
from pathlib import Path

if not os.geteuid():
    sys.exit("Run as a regular user.")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))

for package in ("PySide6", "shiboken6", "gi", "huginn_app", "forge_qml"):
    sys.modules[package] = None
from forge_core.document import Document
from forge_core.loop_headless import HeadlessLoop
from forge_core.editor_api import Editor, CHANGED
from surface_standin import StandIn

loop = HeadlessLoop()
doc = Document("game.gd")
doc.text = "x\U0001f680y"
surface = StandIn()
editor = surface.editor = Editor(doc, surface)
editor.attach()
errors = []
editor.said.connect(lambda msg, bad: errors.append(msg))
loop.post(lambda: surface.type([(1, 1, "a"), (4, 5, "z")]))
assert loop.run_until(lambda: doc.version == 2, 2)
assert doc.text == surface.text == "xa\U0001f680z"
surface.type([(4, 5, "y"), (1, 2, "")])
assert doc.text == "x\U0001f680y" and doc.version == 3
surface.paused = True
surface.type([(0, 0, "b")])
attempts = []


def recompute(version):
    attempts.append(version)
    assert doc.text == "bx\U0001f680y"
    assert editor.apply([(1, 2, "X")], version)


assert not editor.apply([(0, 1, "X")], 3, retry=recompute)
assert attempts == [4] and surface.text == "bX\U0001f680y"
versions = []
editor.flush(versions.append)
assert versions == [5] and doc.text == surface.text
surface.type([(1, 1, "c")])


def raced_again(version):
    surface.type([(2, 2, "d")])
    assert not editor.apply([(2, 3, "bad")], version)


assert not editor.apply([(1, 2, "bad")], 5, retry=raced_again)
editor.flush(versions.append)
assert errors == [CHANGED] and doc.text == "bcdX\U0001f680y"
surface.text, surface.version = "snapshot", 11
editor.surface_changed(editor.id, 10, [(0, 1, "wrong")])
assert (doc.text, doc.version) == ("snapshot", 11)
surface.text, surface.version = "another", 12
editor.surface_changed(editor.id, 11, [(0, 0, "!")], length16=7)
assert (doc.text, doc.version) == ("another", 12)
assert [row for row in surface.calls if row[0] == "snapshot"] == [("snapshot", 11), ("snapshot", 12)]
doc.cut = True
editor.surface_changed(editor.id, 12, [(0, 1, "bad")])
assert not editor.apply([(0, 1, "bad")], 12) and doc.text == "another"
editor.detach()
assert surface.calls[-1][0] == "detach"
loop.close()
print("Editing, undo, refusal, flush, drift and cut lines passed without Qt.")
