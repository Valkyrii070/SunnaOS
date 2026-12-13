"""Maps keeps its saved places and Books keeps your place in a book: both saved, then read back by a fresh copy of the
app, in a home folder of the test's own (backlog item 47: both saves had failed since 2026-12-05).

    python3 scripts/tests/maps_books_save_test.py [kit]"""
import json
import os
import sys
import tempfile
from pathlib import Path

if hasattr(os, "geteuid") and os.geteuid() == 0:
    sys.exit("run this as yourself, not as root")

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]).resolve()
HOME = Path(tempfile.mkdtemp(prefix="huginn-maps-books-"))
os.environ["HOME"] = str(HOME)                                     # set before the apps are imported: they read it then
os.environ["XDG_DATA_HOME"] = str(HOME / ".local/share")
os.environ["XDG_CONFIG_HOME"] = str(HOME / ".config")
os.environ["XDG_CACHE_HOME"] = str(HOME / ".cache")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(KIT / "apps"))
from PySide6.QtCore import QCoreApplication  # noqa: E402

import huginn_extra as hx  # noqa: E402

app = QCoreApplication.instance() or QCoreApplication([])
ok = bad = 0


def check(name, cond, info=""):
    global ok, bad
    if cond:
        ok += 1
        print(f"ok   {name}")
    else:
        bad += 1
        print(f"FAIL {name}  {str(info)[:300]}")


def attempt(what, fn):
    """Calls a slot as QML would, but a Python error is a failed check here instead of a line in the log."""
    try:
        fn()
        return None
    except Exception as err:                                      # any error at all is the failure being looked for
        return f"{what}: {type(err).__name__}: {err}"


check("the test's data folder is its own", str(hx.DATA_HOME).startswith(str(HOME)), hx.DATA_HOME)

# Maps: a kept place, the units and where the map was left, read back by a new Maps
maps = hx.Maps()
said = []
maps.said.connect(lambda text, err: said.append(text))
err = attempt("keep", lambda: maps.keep({"name": "Lakeside Vets", "detail": "Hafnarfjörður", "lat": 64.067, "lon": -21.957}))
check("Maps: keeping a place raises nothing", err is None, err)
check("…and says it was kept", any("Kept" in s for s in said), said)
err = attempt("flipUnits", maps.flipUnits)
check("Maps: switching to miles raises nothing", err is None, err)
err = attempt("looked", lambda: maps.looked(64.1, -21.9, 9.0))
check("Maps: moving the map raises nothing", err is None, err)
f = hx.DATA_HOME / "maps.json"
check("Maps: maps.json is written", f.is_file())
if f.is_file():
    check("…and is yours alone (0600)", (f.stat().st_mode & 0o777) == 0o600, oct(f.stat().st_mode & 0o777))
    check("…and is whole JSON", isinstance(json.loads(f.read_text(encoding="utf-8")), dict))
again = hx.Maps()
check("Maps: the kept place is there next time", [p["name"] for p in again._saved] == ["Lakeside Vets"], again._saved)
check("…in miles", again._miles is True, again._miles)
check("…where the map was left", again._view == [64.1, -21.9, 9.0], again._view)
check("Maps: no half-written files left beside it", not [p.name for p in f.parent.glob(".maps.json.*")], list(f.parent.iterdir()))

# Books: the reading position and the reader's settings, read back by a new Books
book = str(HOME / "Books" / "raven.epub")
books = hx.Books()
books._open, books._chapter, books._info = book, 3, {"chapters": [{"name": f"c{i}.xhtml"} for i in range(6)]}
err = attempt("at", lambda: books.at(0.375))
check("Books: keeping your place raises nothing", err is None, err)
err = attempt("setSize", lambda: books.setSize(22))
check("Books: changing the text size raises nothing", err is None, err)
err = attempt("setPaper", lambda: books.setPaper("sepia"))
check("Books: changing the paper raises nothing", err is None, err)
b = hx.DATA_HOME / "books.json"
check("Books: books.json is written", b.is_file())
again = hx.Books()
got = again._state.get(book, {})
check("Books: the place in the book is there next time", got.get("chapter") == 3 and got.get("at") == 0.375, again._state)
check("…with the text size and paper", again._state.get("size") == 22 and again._state.get("paper") == "sepia", again._state)
check("Books: no half-written files left beside it", not [p.name for p in b.parent.glob(".books.json.*")], list(b.parent.iterdir()))

print(f"\n{ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
