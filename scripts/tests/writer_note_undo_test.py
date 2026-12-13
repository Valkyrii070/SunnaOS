"""Writer: deleting a comment or a footnote can be undone (and redone), words and all.
    python3 writer_note_undo_test.py <repo root>"""
import os
import sys
import tempfile
import zipfile

if hasattr(os, "geteuid") and os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")
ROOT = sys.argv[1] if len(sys.argv) > 1 else "."
home = tempfile.mkdtemp(prefix="writer-note-undo-")
os.environ.update(HOME=home, QT_QPA_PLATFORM="offscreen", XDG_DATA_HOME=home + "/.local/share", XDG_CACHE_HOME=home + "/.cache",
                  XDG_CONFIG_HOME=home + "/.config", XDG_STATE_HOME=home + "/.local/state")
docs = os.path.join(home, "Documents")
os.makedirs(docs)
sys.path[:0] = [ROOT + "/apps", ROOT + "/shell"]
from pathlib import Path  # noqa: E402  (after HOME is set: the modules read it as they load)

from PySide6.QtGui import QGuiApplication, QTextCursor, QTextDocument  # noqa: E402

app = QGuiApplication([])
import huginn_writer as hw  # noqa: E402

ok = fail = 0


def check(what, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("FAIL", what, extra)


class Quick:                                   # what the editor hands Writer: its document
    def __init__(self):
        self.d = QTextDocument()

    def textDocument(self):
        return self.d


_case = [0]


def fresh(text):
    _case[0] += 1
    p = Path(docs) / f"case{_case[0]}.txt"
    p.write_text(text, encoding="utf-8")
    w = hw.Writer()
    w.attach(Quick())
    w.open(str(p))
    settle()
    return w


def settle():
    for _ in range(3):
        app.processEvents()


def undo(w):
    w._doc.undo()
    settle()


def redo(w):
    w._doc.redo()
    settle()


def backspace(w, a, b):
    """Select a stretch and press Backspace, as in the editor."""
    c = QTextCursor(w._doc)
    c.setPosition(a)
    c.setPosition(b, QTextCursor.KeepAnchor)
    c.removeSelectedText()
    settle()


def note(w, ident):
    return next((n for n in w.notes if n["id"] == ident), None)


def live(w, ident):
    n = note(w, ident)
    return n is not None and not n["gone"]


def commented():
    w = fresh("The quick brown fox jumps over the lazy dog.")
    a = w.addNote(4, 9, "Is it quick, though?")
    w.replyNote(a, "Quick enough.")
    b = w.addNote(16, 19, "A fox, not a cat.")
    settle()
    return w, a, b


def footnoted():
    w = fresh("One two three four.")
    f1 = w.insertFootnote(3)
    w.setFootnote(f1, "First note.")
    f2 = w.insertFootnote(len(w._doc.toPlainText()) - 1)
    w.setFootnote(f2, "Second note.")
    settle()
    return w, f1, f2


# ------------------------------------------------------------------ a comment deleted by its own button
w, a, b = commented()
before = dict(note(w, a))
text = w._doc.toPlainText()
w.deleteNote(a)
settle()
check("deleting a comment takes it off the list", note(w, a) is None, w.notes)
undo(w)
back = note(w, a)
check("undo brings the deleted comment back", back is not None and not back["gone"], w.notes)
check("…with its words", back is not None and back["text"] == "Is it quick, though?", back)
check("…its author, time and replies", back is not None and (back["by"], back["when"], back["replies"]) == (before["by"], before["when"], before["replies"]),
      (back, before))
check("…on the same words", back is not None and (back["start"], back["end"]) == (before["start"], before["end"]), (back, before))
check("undo didn't change the text", w._doc.toPlainText() == text, w._doc.toPlainText())
redo(w)
check("redo deletes the comment again", note(w, a) is None, w.notes)
check("…and leaves the other comment alone", live(w, b), w.notes)
for i in range(3):                                         # round and round
    undo(w)
    check(f"undo #{i + 2} brings it back with its words", live(w, a) and note(w, a)["text"] == "Is it quick, though?", w.notes)
    redo(w)
    check(f"redo #{i + 2} deletes it again", note(w, a) is None, w.notes)
undo(w)
saved = w.html_text()
check("the comment brought back by undo is saved (Writer's own file)", "Is it quick, though?" in saved and "Quick enough." in saved)
out = w.export("docx")
with zipfile.ZipFile(out) as z:
    comments = z.read("word/comments.xml").decode("utf-8") if "word/comments.xml" in z.namelist() else ""
check("the comment brought back by undo is saved (Word file)", "Is it quick, though?" in comments, comments[:300])

# ------------------------------------------------------------------ two comments deleted, one after the other: undo both
w, a, b = commented()
w.deleteNote(a)
w.deleteNote(b)
settle()
check("both comments gone", note(w, a) is None and note(w, b) is None, w.notes)
undo(w)
check("the first undo brings back the last one deleted", live(w, b) and note(w, a) is None, w.notes)
undo(w)
check("the second undo brings back the other", live(w, a) and live(w, b) and note(w, a)["text"] == "Is it quick, though?", w.notes)
redo(w)
redo(w)
check("redoing both deletes both", note(w, a) is None and note(w, b) is None, w.notes)

# ------------------------------------------------------------------ comments whose words are deleted (select across, Backspace)
w, a, b = commented()
text = w._doc.toPlainText()
backspace(w, 2, 22)                                        # takes both comments' words
undo(w)
check("undoing a Backspace brings the text back", w._doc.toPlainText() == text, w._doc.toPlainText())
check("…and both comments, with their words", live(w, a) and live(w, b) and note(w, a)["text"] == "Is it quick, though?"
      and note(w, b)["text"] == "A fox, not a cat." and len(note(w, a)["replies"]) == 1, w.notes)
redo(w)
undo(w)
check("again after redo and undo", live(w, a) and live(w, b) and note(w, b)["text"] == "A fox, not a cat.", w.notes)

# ------------------------------------------------------------------ a comment deleted, then new typing: it stays back
w, a, b = commented()
w.deleteNote(a)
settle()
undo(w)
c = QTextCursor(w._doc)
c.movePosition(QTextCursor.End)
c.insertText(" More.")
settle()
check("a comment brought back stays after typing on", live(w, a) and note(w, a)["text"] == "Is it quick, though?", w.notes)
undo(w)
check("…and after undoing that typing", live(w, a), w.notes)

# ------------------------------------------------------------------ a footnote deleted by its own control
w, f1, f2 = footnoted()
text = w._doc.toPlainText()
w.removeFootnote(f1)
settle()
check("deleting a footnote takes its mark out", w.footnoteCount == 1 and w.footnoteAt(3) != f1, w._doc.toPlainText())
undo(w)
check("undo brings the footnote's mark back", w._doc.toPlainText() == text and w.footnoteCount == 2, w._doc.toPlainText())
check("…and its words", w.footnote(f1) == "First note.", repr(w.footnote(f1)))
check("…numbered first again", [n["n"] for n in w.notesFor(1) if n["id"] == f1] == [1], w.notesFor(1))
redo(w)
check("redo deletes the footnote again", w.footnoteCount == 1 and all(n["id"] != f1 for n in w.notesFor(1)), w.notesFor(1))
for i in range(3):
    undo(w)
    check(f"undo #{i + 2} brings the footnote back with its words", w.footnote(f1) == "First note." and w.footnoteCount == 2, w.notesFor(1))
    redo(w)
    check(f"redo #{i + 2} deletes it again", w.footnoteCount == 1, w.notesFor(1))
undo(w)
check("the footnote brought back by undo is saved (Writer's own file)", "First note." in w.html_text())
out = w.export("docx")
with zipfile.ZipFile(out) as z:
    feet = z.read("word/footnotes.xml").decode("utf-8") if "word/footnotes.xml" in z.namelist() else ""
check("the footnote brought back by undo is saved (Word file)", "First note." in feet and "Second note." in feet, feet[:300])

# ------------------------------------------------------------------ the only footnote, deleted and brought back
w = fresh("Just one.")
f = w.insertFootnote(4)
w.setFootnote(f, "Alone.")
settle()
w.removeFootnote(f)
settle()
undo(w)
check("the only footnote comes back with its words", w.footnoteCount == 1 and w.footnote(f) == "Alone." and w.footnoteAt(4) == f,
      (w.footnoteCount, w.footnote(f)))
redo(w)
check("…and goes again on redo", w.footnoteCount == 0, w._doc.toPlainText())

# ------------------------------------------------------------------ both footnotes deleted, one after the other
w, f1, f2 = footnoted()
w.removeFootnote(f1)
settle()
w.removeFootnote(f2)
settle()
check("both footnotes gone", w.footnoteCount == 0, w._doc.toPlainText())
undo(w)
undo(w)
check("two undos bring both back, words and all", w.footnoteCount == 2 and w.footnote(f1) == "First note." and w.footnote(f2) == "Second note.",
      (w.footnoteCount, w.footnote(f1), w.footnote(f2)))

# ------------------------------------------------------------------ footnotes whose marks are deleted (select across, Backspace)
w, f1, f2 = footnoted()
text = w._doc.toPlainText()
backspace(w, 0, len(text))
check("deleting all the text takes the footnotes with it", w.footnoteCount == 0, w._doc.toPlainText())
undo(w)
check("undo brings both footnotes back, words and all", w._doc.toPlainText() == text and w.footnoteCount == 2
      and w.footnote(f1) == "First note." and w.footnote(f2) == "Second note.", (w.footnoteCount, w.footnote(f1), w.footnote(f2)))
check("…and they're saved", "First note." in w.html_text() and "Second note." in w.html_text())

# ------------------------------------------------------------------ plain typing undo is unchanged
w = fresh("Hello")
c = QTextCursor(w._doc)
c.movePosition(QTextCursor.End)
c.insertText(" world")
settle()
undo(w)
check("undoing typing still takes it out", w._doc.toPlainText() == "Hello", w._doc.toPlainText())
redo(w)
check("redoing typing still puts it back", w._doc.toPlainText() == "Hello world", w._doc.toPlainText())

print(f"writer note undo: {ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
