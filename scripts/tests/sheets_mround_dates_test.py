"""Sheets formula rounding and date series through the fill handle's backend."""
import os
import sys
import tempfile

ROOT = sys.argv[1] if len(sys.argv) > 1 else "."
if os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")
sys.path[:0] = [ROOT + "/apps", ROOT + "/shell"]
from PySide6.QtGui import QGuiApplication
from huginn_sheet_engine import literal
from huginn_sheets import Sheets

ok = fail = 0


def check(what, actual, expected):
    global ok, fail
    if actual == expected:
        ok += 1
    else:
        fail += 1
        print("FAIL", what, repr(actual), "!=", repr(expected))


with tempfile.TemporaryDirectory(prefix="sheets-round-dates-") as home:
    os.environ.update(HOME=home, QT_QPA_PLATFORM="offscreen")
    app = QGuiApplication([])
    s = Sheets(False)
    s.create()
    for formula, expected in [
        ("MROUND(5,2)", "6"), ("MROUND(7,2)", "8"), ("MROUND(-5,-2)", "-6"),
        ("MROUND(10,3)", "9"), ("MROUND(1.3,0.2)", "1.4"), ("MROUND(5,0)", "0"),
        ("MROUND(5,-2)", "#NUM!"), ("MROUND(0,-2)", "0"),
        ("ROUND(2.5,0)", "3"), ("ROUND(-2.5,0)", "-3"), ("ROUND(0.125,2)", "0.13"),
        ("ROUNDUP(-2.1,0)", "-3"), ("ROUNDDOWN(-2.9,0)", "-2"), ("EVEN(-2.5)", "-4"), ("ODD(2.5)", "3"),
        ("FIXED(2.5,0)", "3"), ("DOLLAR(-2.5,0)", "-$3"), ("DOLLAR(125,-1)", "$130"),
        ('TEXT(0.125,"0.00")', "0.13"), ('TEXT(2.5,"0.0E+00")', "2.5E+00"),
        ('TEXT(2.5,"0E+00")', "3E+00"), ('TEXT(0.125,"0%")', "13%"),
        ("SECOND(0.5/86400)", "1"), ('TEXT(0.5/86400,"hh:mm:ss")', "00:00:01"),
    ]:
        s.put(0, 0, "=" + formula)
        check(formula, s.shown(0, 0), expected)

    for day_first, cases in [
        (True, [("05/01/2024", "06/01/2024", "2024-01-07", "2024-01-08"),
                ("31/01/2024", "", "2024-02-01", "2024-02-02"),
                ("01/01/2024", "01/02/2024", "2024-03-01", "2024-04-01"),
                ("12/01/2024", "13/01/2024", "2024-01-14", "2024-01-15")]),
        (False, [("01/05/2024", "01/06/2024", "2024-01-07", "2024-01-08"),
                 ("01/31/2024", "", "2024-02-01", "2024-02-02"),
                 ("01/01/2024", "02/01/2024", "2024-03-01", "2024-04-01")]),
    ]:
        s.create()
        s.book.day_first = day_first
        for col, (first, second, next_date, last_date) in enumerate(cases):
            s.put(0, col, first)
            if second:
                s.put(1, col, second)
            end = int(bool(second))
            s.fill(0, col, end, col, end + 2, col)
            actual = tuple(s.book.value(0, r, col) for r in range(end + 1, end + 3))
            expected = tuple(literal(date)[0] for date in (next_date, last_date))
            check((first, second), actual, expected)

print(f"{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
