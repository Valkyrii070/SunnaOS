"""Sheets: cutting and pasting cells moves formula references as one undoable edit.
    python3 sheets_cut_paste_test.py <kit root>"""
import os
import sys
import tempfile

ROOT = sys.argv[1] if len(sys.argv) > 1 else "."
if os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")
sys.path[:0] = [ROOT + "/apps", ROOT + "/shell"]
from PySide6.QtGui import QGuiApplication
from huginn_sheet_engine import quote_sheet
from huginn_sheets import Sheets

ok = fail = 0


def check(what, actual, expected):
    global ok, fail
    if actual == expected:
        ok += 1
    else:
        fail += 1
        print("FAIL", what, repr(actual), "!=", repr(expected))


with tempfile.TemporaryDirectory(prefix="sheets-cut-") as home:
    os.environ.update(HOME=home, QT_QPA_PLATFORM="offscreen")
    app = QGuiApplication([])
    s = Sheets(False)
    s.create()
    s.put(0, 0, "2")
    s.put(1, 0, "=A1+B1")
    s.put(2, 0, "3")
    s.put(0, 1, "5")
    s.put(0, 2, "=A1*2")
    s.put(1, 2, "=SUM($A$1:A3)")
    s.put(2, 2, "=SUM(A1:A4)")
    s.put(3, 2, "=E5")
    s.put(4, 4, "99")
    source = quote_sheet(s.sh["name"])
    s.addSheet()
    s.put(0, 0, f"={source}!$A$1")
    s.selectSheet(0)
    text = s.copy(0, 0, 2, 0, True)
    check("cut leaves cells in place until paste", s.raw(0, 0), "2")
    check("cut moves just one block", s.paste(4, 4, 9, 4, text), [4, 4, 6, 4])
    check("source cleared", s.raw(0, 0), "")
    check("reference follows source", s.raw(0, 2), "=E5*2")
    check("formula still calculates", s.shown(0, 2), "4")
    check("whole range and absolute markers follow", s.raw(1, 2), "=SUM($E$5:E7)")
    check("partial range stays", s.raw(2, 2), "=SUM(A1:A4)")
    check("overwritten destination reference", s.raw(3, 2), "=#REF!")
    check("overwritten destination displays an error", s.shown(3, 2), "#REF!")
    check("moved formula follows internal reference and keeps external reference", s.raw(5, 4), "=E5+B1")
    check("other sheet reference follows", s.book.sheets[1]["raw"][(0, 0)], f"={source}!$E$5")
    s.undo()
    check("undo source, destination and dependent", (s.raw(1, 0), s.raw(4, 4), s.raw(3, 2)), ("=A1+B1", "99", "=E5"))
    check("undo restores other sheet", s.book.sheets[1]["raw"][(0, 0)], f"={source}!$A$1")
    s.redo()
    check("redo reapplies move", (s.raw(5, 4), s.raw(3, 2)), ("=E5+B1", "=#REF!"))
    s.undo()
    text = s.copy(0, 0, 2, 0, False)
    s.paste(4, 4, 9, 4, text)
    check("copy still repeats and shifts relative references", (s.raw(5, 4), s.raw(8, 4)), ("=E5+F5", "=E8+F8"))
    check("copy preserves source and dependent formulas", (s.raw(0, 0), s.raw(0, 2), s.raw(3, 2)), ("2", "=A1*2", "=E5"))
    s.undo()
    text = s.copy(0, 0, 2, 0, True)
    s.selectSheet(1)
    destination = quote_sheet(s.sh["name"])
    s.paste(4, 4, 4, 4, text)
    check("cross-sheet move keeps old local references on source sheet", s.raw(5, 4), f"=E5+{source}!B1")
    check("cross-sheet move updates explicit reference", s.raw(0, 0), f"={destination}!$E$5")
    check("cross-sheet move qualifies reference left on source", s.book.sheets[0]["raw"][(0, 2)], f"={destination}!E5*2")
    s.undo()
    s.selectSheet(0)
    text = s.copy(0, 0, 2, 0, True)
    s.paste(1, 0, 1, 0, text)
    check("overlap follows the source cell before considering overwrites", s.raw(2, 0), "=A2+B1")
    check("overlap moves the whole range once", s.raw(1, 2), "=SUM($A$2:A4)")

print(f"{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
