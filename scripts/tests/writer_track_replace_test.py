"""Writer: Replace with Track Changes on keeps the replaced text as a tracked deletion, so rejecting brings it back.
    python3 writer_track_replace_test.py <repo root>"""
import os
import shutil
import sys
import tempfile

if hasattr(os, "geteuid") and os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")
ROOT = sys.argv[1] if len(sys.argv) > 1 else "."
home = tempfile.mkdtemp(prefix="writer-track-replace-")
os.environ.update(HOME=home, QT_QPA_PLATFORM="offscreen", XDG_DATA_HOME=home + "/.local/share", XDG_CACHE_HOME=home + "/.cache",
                  XDG_CONFIG_HOME=home + "/.config", XDG_STATE_HOME=home + "/.local/state")
docs = os.path.join(home, "Documents")
os.makedirs(docs)
sys.path[:0] = [ROOT + "/apps", ROOT + "/shell"]
from pathlib import Path  # noqa: E402  (after HOME is set: the modules read it as they load)

from PySide6.QtGui import QGuiApplication, QTextDocument  # noqa: E402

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


def writer():
    w = hw.Writer()
    w.attach(Quick())
    return w


def fresh(text):
    _case[0] += 1
    p = Path(docs) / f"case{_case[0]}.txt"
    p.write_text(text, encoding="utf-8")
    w = writer()
    w.open(str(p))
    app.processEvents()
    return w


def plain(w):
    app.processEvents()
    return w._doc.toPlainText()


def tracked(text):
    w = fresh(text)
    w.setTracking(True)
    app.processEvents()
    return w


# ------------------------------------------------------------------ single Replace, then reject: the original comes back
w = tracked("hello world")
w.replaceAt(6, 11, "there")
check("tracked replaceAt keeps both texts in the document", "world" in plain(w) and "there" in plain(w), plain(w))
check("tracked replaceAt records a deletion and an insertion", {c["kind"] for c in w.changes} == {"ins", "del"}, w.changes)
w.settleAll(False)
check("rejecting a tracked replaceAt brings back the original exactly", plain(w) == "hello world", plain(w))

# ------------------------------------------------------------------ single Replace, then accept: the new text stays
w = tracked("hello world")
w.replaceAt(6, 11, "there")
w.settleAll(True)
check("accepting a tracked replaceAt keeps the new text", plain(w) == "hello there", plain(w))

# ------------------------------------------------------------------ Replace All, then reject all: the original comes back
w = tracked("cat and cat and cat")
n = w.replaceAll("cat", "dog", False, False)
check("tracked replaceAll says how many it replaced", n == 3, n)
check("tracked replaceAll keeps every original in the document", plain(w).count("cat") == 3 and plain(w).count("dog") == 3, plain(w))
w.settleAll(False)
check("rejecting a tracked replaceAll brings back the original exactly", plain(w) == "cat and cat and cat", plain(w))

# ------------------------------------------------------------------ Replace All, then accept all: the new text stays
w = tracked("cat and cat and cat")
n = w.replaceAll("cat", "dog", False, False)
check("tracked replaceAll (accept) says how many", n == 3, n)
w.settleAll(True)
check("accepting a tracked replaceAll keeps the new text", plain(w) == "dog and dog and dog", plain(w))

# ------------------------------------------------------------------ Track Changes off: a plain replace, as before
w = fresh("hello world")
check("tracking starts off", not w.tracking)
w.replaceAt(6, 11, "there")
check("untracked replaceAt replaces at once", plain(w) == "hello there", plain(w))
check("untracked replaceAt records no changes", w.changes == [], w.changes)
w = fresh("cat and cat")
n = w.replaceAll("cat", "dog", False, False)
check("untracked replaceAll replaces at once", n == 2 and plain(w) == "dog and dog", (n, plain(w)))
check("untracked replaceAll records no changes", w.changes == [], w.changes)

# ------------------------------------------------------------------ undo and redo of a tracked replace
w = tracked("hello world")
w.replaceAt(6, 11, "there")
after = plain(w)
w._doc.undo()
check("undoing a tracked replace brings back the original", plain(w) == "hello world", plain(w))
w._doc.redo()
check("redoing a tracked replace does it again", plain(w) == after, (plain(w), after))
w.settleAll(False)
check("rejecting after redo still brings back the original", plain(w) == "hello world", plain(w))

print(f"{ok} passed, {fail} failed")
shutil.rmtree(home, ignore_errors=True)
sys.exit(1 if fail else 0)
