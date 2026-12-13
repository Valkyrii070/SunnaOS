"""Cut/paste replaces the whole block, including conditional formatting, in one undo."""
import os
import sys
import tempfile

sys.path[:0] = [sys.argv[1] + "/apps", sys.argv[1] + "/shell"]
from PySide6.QtGui import QGuiApplication
import huginn_xlsx as xlsx
from huginn_sheets import Sheets, snap_sheet

if os.geteuid() == 0:
    sys.exit("Run as a regular user")

ok = failed = 0


def check(label, actual, expected):
    global ok, failed
    if actual == expected:
        ok += 1
    else:
        failed += 1
        print(f"FAIL {label}: {actual!r} != {expected!r}")


with tempfile.TemporaryDirectory(prefix="sheets-cut-formats-") as home:
    os.environ.update(HOME=home, QT_QPA_PLATFORM="offscreen")
    app = QGuiApplication([])
    s = Sheets(False)
    s.create()
    s.put(0, 0, "8")
    s.setNote(0, 0, "Follow me")
    s.setCheck(0, 0, 0, 0, "list", "Yes, No", "", "", "", True)
    s.addRule(0, 0, 0, 2, "blank", "", "", 10, "blue")
    s.addRule(0, 1, 1, 1, "notblank", "", "", 10, "yellow")
    source = s.sh
    s.addSheet()
    s.put(3, 2, "old")
    s.put(3, 3, "123")
    s.put(3, 4, "=1+2")
    s.setFormat(3, 2, 3, 4, "num", "0.00")
    s.setFormat(3, 2, 3, 4, "b", True)
    s.setNote(3, 3, "Replaced")
    s.setCheck(3, 3, 4, 3, "list", "Old, Other", "", "", "", True)
    s.addRule(3, 3, 4, 3, "blank", "", "", 10, "red")
    s.addRule(3, 4, 3, 4, "error", "", "", 10, "green")
    before = [snap_sheet(sh) for sh in s.book.sheets]
    s.selectSheet(0)
    text = s.copy(0, 0, 0, 2, True)
    s.selectSheet(1)
    check("cross-sheet paste bounds", s.paste(3, 2, 3, 2, text), [3, 2, 3, 4])
    check("blanks clear values and formulas", [s.raw(3, c) for c in range(2, 5)], ["8", "", ""])
    check("blanks clear number formats and bold", [s.sh["fmt"].get((3, c)) for c in (3, 4)], [None, None])
    check("notes move and are cleared", [s.noteAt(3, c).get("text") for c in (2, 3)], ["Follow me", None])
    check("validation moves and trims overwritten ranges", [s.choicesAt(r, c) for r, c in ((3, 2), (3, 3), (4, 3))],
          [["Yes", "No"], [], ["Old", "Other"]])
    check("source rule remainder", [r["range"] for r in source["rules"]], [[1, 1, 1, 1]])
    check("moved rules and trimmed destination", sorted((r["kind"], r["range"]) for r in s.rules),
          [("blank", [3, 2, 3, 4]), ("blank", [4, 3, 4, 3]), ("notblank", [3, 3, 3, 3])])
    s.undo()
    check("one undo restores both sheets", s.book.sheets, before)

    s.create()
    s.put(0, 0, "8")
    s.put(0, 1, "2")
    s.put(2, 2, "3")
    s.sh["rules"] = [
        {"kind": "formula", "formula": "=$A1>B1", "id": "c1", "range": [0, 0, 1, 0], "style": "green"},
        {"kind": "formula", "formula": "=C3>0", "id": "c2", "range": [4, 4, 4, 4], "style": "red"},
    ]
    path = home + "/rules.xlsx"
    xlsx.write(s.book, path)
    sheets, _ = xlsx.read(path)
    check("Excel expression round trip", [r.get("formula") for r in sheets[0].get("rules", [])], ["=$A1>B1", "=C3>0"])
    check("formula rule evaluates", bool(s.looks.look(0, s.sh["rules"], 0, 0).get("fill")), True)
    before = snap_sheet(s.sh)
    text = s.copy(0, 0, 0, 1, True)
    s.paste(2, 2, 2, 2, text)
    check("formula reanchors on split, follows the move and invalidates replaced references",
          sorted((r["range"], r["formula"]) for r in s.sh["rules"]),
          [([1, 0, 1, 0], "=$A2>B2"), ([2, 2, 2, 2], "=$C3>D3"), ([4, 4, 4, 4], "=#REF!>0")])
    check("moved formula rule evaluates", bool(s.looks.look(0, s.sh["rules"], 2, 2).get("fill")), True)
    check("broken formula rule gives no styling", s.looks.look(0, s.sh["rules"], 4, 4), {})
    s.undo()
    check("undo restores formulas and ranges", s.sh, before)
    text = s.copy(0, 0, 0, 1, False)
    s.paste(2, 2, 2, 2, text)
    check("copy leaves rules alone", s.sh["rules"], before["rules"])

    s.create()
    s.put(0, 1, "old")
    app.clipboard().setText("unrelated clipboard text")
    # The QML Cut action calls this slot, and Paste reads the system clipboard.
    if hasattr(s, "cutToClipboard"):
        s.cutToClipboard(0, 0, 0, 0)
    else:
        s.copy(0, 0, 0, 0, True)
    s.paste(0, 1, 0, 1, app.clipboard().text())
    check("a single blank cut replaces the old clipboard and clears the destination", s.raw(0, 1), "")

print(f"{ok} passed, {failed} failed")
sys.exit(bool(failed))
