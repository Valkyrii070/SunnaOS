"""Writer: a table keeps its column widths when a row or column is added or taken away, cells are merged or split, or the
header is shaded. Before, every table action reset the columns to equal widths (backlog Office item 20, 2026-12-08).
    python3 writer_table_widths_test.py <repo root>"""
import os
import shutil
import sys
import tempfile

if hasattr(os, "geteuid") and os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")
ROOT = sys.argv[1] if len(sys.argv) > 1 else "."
home = tempfile.mkdtemp(prefix="writer-widths-")
os.environ.update(HOME=home, QT_QPA_PLATFORM="offscreen", XDG_DATA_HOME=home + "/.local/share", XDG_CACHE_HOME=home + "/.cache",
                  XDG_CONFIG_HOME=home + "/.config", XDG_STATE_HOME=home + "/.local/state")
sys.path[:0] = [ROOT + "/apps", ROOT + "/shell"]
from PySide6.QtGui import QGuiApplication, QTextCursor, QTextDocument, QTextLength  # noqa: E402  (after HOME is set: the modules read it as they load)

app = QGuiApplication([])
import huginn_writer as hw  # noqa: E402

ok = fail = 0
P, F, V = QTextLength.PercentageLength, QTextLength.FixedLength, QTextLength.VariableLength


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


def table(widths, kind=P, rows=3):
    """A fresh Writer with one table whose columns are `widths` (of `kind`; None: no widths at all)."""
    w = hw.Writer()
    w.attach(Quick())
    n = len(widths) if widths else 3
    w.insertTable(0, rows, n)
    t = tbl(w)
    tf = t.format()
    tf.setColumnWidthConstraints([QTextLength(kind, x) for x in widths] if widths else [])
    t.setFormat(tf)
    return w


def tbl(w):
    return QTextCursor(w._doc).currentFrame().childFrames()[0]


def cellpos(w, row, col):
    return tbl(w).cellAt(row, col).firstCursorPosition().position()


def widths(w):
    return [(x.type(), round(x.rawValue(), 3)) for x in tbl(w).format().columnWidthConstraints()]


def pct(*xs):
    return [(P, round(x, 3)) for x in xs]


def act(w, action, row=1, col=1, to=None):
    p = cellpos(w, row, col)
    q = cellpos(w, *to) if to else p
    return w.tableDo(p, q, action)


def undo_back(w, name, before):
    w._doc.undo()
    check(f"{name}: one undo brings the widths back", widths(w) == before, widths(w))


# ------------------------------------------------------------------ rows, merge, split and header leave widths alone
for action in ("rowAbove", "rowBelow", "delRow", "header"):
    w = table([50, 30, 20])
    act(w, action)
    check(f"{action}: widths stay 50/30/20", widths(w) == pct(50, 30, 20), widths(w))
    if action != "delRow":
        check(f"{action}: the rows changed as asked", tbl(w).rows() == (4 if action.startswith("row") else 3), tbl(w).rows())

w = table([50, 30, 20])
act(w, "merge", 1, 0, (1, 1))
check("merge: widths stay 50/30/20", widths(w) == pct(50, 30, 20), widths(w))
check("merge: the cells are one", tbl(w).cellAt(1, 0).columnSpan() == 2)
act(w, "split", 1, 0)
check("split: widths stay 50/30/20", widths(w) == pct(50, 30, 20), widths(w))
check("split: the cells are two again", tbl(w).cellAt(1, 0).columnSpan() == 1)

w = table([50, 30, 20])
act(w, "rowBelow")
undo_back(w, "rowBelow", pct(50, 30, 20))
check("rowBelow: one undo takes the row away", tbl(w).rows() == 3, tbl(w).rows())

# ------------------------------------------------------------------ columns: the others keep their proportions, total 100
w = table([50, 30, 20])
act(w, "colRight", 1, 0)                       # after the first column: the new one gets a quarter, the rest share 75
check("colRight: new column gets an even share, others keep proportions", widths(w) == pct(37.5, 25, 22.5, 15), widths(w))
check("colRight: still totals 100", abs(sum(x for _, x in widths(w)) - 100) < 0.01)
undo_back(w, "colRight", pct(50, 30, 20))
check("colRight: one undo takes the column away", tbl(w).columns() == 3)

w = table([50, 30, 20])
act(w, "colLeft", 1, 0)
check("colLeft: the new column goes first", widths(w) == pct(25, 37.5, 22.5, 15), widths(w))
undo_back(w, "colLeft", pct(50, 30, 20))

w = table([50, 30, 20])
act(w, "delCol", 1, 1)                         # 50 and 20 left: 5:2
check("delCol: the rest keep proportions, total 100", widths(w) == pct(71.429, 28.571), widths(w))
undo_back(w, "delCol", pct(50, 30, 20))
check("delCol: one undo brings the column back", tbl(w).columns() == 3)

# ------------------------------------------------------------------ fixed widths, no widths, mixed
w = table([200, 100, 60], F)
act(w, "colRight", 1, 2)
check("fixed widths: others kept, new one the average", widths(w) == [(F, 200), (F, 100), (F, 60), (F, 120)], widths(w))
act(w, "delCol", 1, 0)
check("fixed widths: delete keeps the rest as they are", widths(w) == [(F, 100), (F, 60), (F, 120)], widths(w))
act(w, "rowAbove")
check("fixed widths: a row keeps them", widths(w) == [(F, 100), (F, 60), (F, 120)], widths(w))

w = table(None)
for action in ("rowBelow", "colRight", "delCol", "header"):
    act(w, action, 1, 0)
    check(f"no widths: {action} adds none", widths(w) == [], widths(w))

w = hw.Writer()
w.attach(Quick())
w.insertTable(0, 2, 3)
t = tbl(w)
tf = t.format()
tf.setColumnWidthConstraints([QTextLength(P, 40), QTextLength(F, 100), QTextLength()])
t.setFormat(tf)
act(w, "colRight", 1, 0)
check("mixed widths: others kept, new one variable", widths(w) == [(P, 40), (V, 0), (F, 100), (V, 0)], widths(w))

# ------------------------------------------------------------------ the table Writer makes stays even
w = hw.Writer()
w.attach(Quick())
w.insertTable(0, 2, 2)
act(w, "colRight", 0, 1)
check("an even table stays even when a column is added", widths(w) == pct(33.333, 33.333, 33.333), widths(w))

print(f"{ok} passed, {fail} failed")
shutil.rmtree(home, ignore_errors=True)
sys.exit(1 if fail else 0)
