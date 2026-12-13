"""Sheets: a picture dropped on its window goes on the sheet at the chosen cell, in one step of Undo; the keys move it and
take it off; and it's kept in the sheet's own file, in an Excel file and in a PDF. Damaged and hostile files change nothing.
What's dropped is handed to the page as GlassWindow does: a real drag between two apps isn't proved here.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/sheets_pictures_test.py .
"""
import base64
import io
import json
import os
import sys
import tempfile
import time
import traceback
import zipfile
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("run this as an ordinary user")
home = Path(tempfile.mkdtemp(prefix="sheets-drop-"))
os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "config"), XDG_CACHE_HOME=str(home / "cache"), XDG_DATA_HOME=str(home / "data"),
                  XDG_RUNTIME_DIR=str(home), QT_QPA_PLATFORM="offscreen", DBUS_SESSION_BUS_ADDRESS=f"unix:path={home}/none")
ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
sys.path[:0] = [ROOT + "/apps", ROOT + "/shell"]
from PySide6.QtCore import QCoreApplication, QTimer, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtQml import QQmlExpression, qmlContext  # noqa: E402
import huginn_app as ha  # noqa: E402
import huginn_sheet_pictures as hp  # noqa: E402
import huginn_sheets as hs  # noqa: E402
import huginn_xlsx as hx  # noqa: E402

failures, complaints, finished = [], [], []
qInstallMessageHandler(lambda _kind, _where, said: complaints.append(said) if "Sheets.qml" in said or "SheetPicture.qml" in said else None)


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"   {extra}"), flush=True)
    if not cond:
        failures.append(name)


def until(test, seconds=15.0):
    end = time.monotonic() + seconds
    while not test() and time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.005)
    return bool(test())


def picture(name, colour, side=40):
    img = QImage(side, side, QImage.Format.Format_RGB32)
    img.fill(QColor(colour))
    img.save(str(home / name))
    return img


def checks(engine):
    root = engine.rootObjects()[0]
    b = engine.rootContext().contextProperty("Backend")
    QCoreApplication.instance().setQuitOnLastWindowClosed(False)
    said = []
    b.failed.connect(said.append)

    def run(code):
        expression = QQmlExpression(qmlContext(root), root, code)
        answer = expression.evaluate()[0]
        if expression.hasError():
            complaints.append(expression.error().toString())
        return answer

    def drop(*names):
        """As GlassWindow does: what it says while they're over the window, then letting go."""
        paths = json.dumps([str(home / n) for n in names])
        words = run(f"(function () {{ dropPaths = {paths}; var said = dropLabel; dropPaths = []; return said }})()")
        run(f"openDropped({paths})")
        return words

    def pictures():
        return b.sh["pictures"]

    def key(which, mods=""):
        """A key pressed on the grid, as its own handler gets it."""
        run(f"gridKey({{ key: Qt.Key_{which}, modifiers: {mods or 0}, isAutoRepeat: false, accepted: false, text: '' }})")

    def chosen():
        return root.property("pictureSel")

    picture("red.png", "#ff0000")
    picture("blue.png", "#0000ff")
    picture("wide.png", "#00ff00", 3000)
    (home / "damaged.png").write_bytes((home / "red.png").read_bytes()[:60])
    (home / "words.png").write_text("not a picture")
    os.mkfifo(home / "pipe.png")
    (home / "peeks.svg").write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"><image href="{home}/red.png" width="9" height="9"/></svg>')
    red = "data:image/png;base64," + base64.b64encode((home / "red.png").read_bytes()).decode()
    check("the sheet is open", b.raw(0, 0) == "1" and b.title == "work" and not pictures(), b.title)
    run("select(2, 1, false)")

    words = drop("red.png")
    check("a picture over the window: it says where it will go", words == "Drop to put on the sheet, at the chosen cell", words)
    until(pictures)
    check("dropped: it's on the sheet at the chosen cell, as it was in its file",
          [(p["x"], p["y"], p["w"], p["h"], p["src"]) for p in pictures()] == [(b.colWidth(0), b.rowHeight(0) + b.rowHeight(1), 40, 40, red)], said)
    ident = pictures()[0]["id"]
    until(lambda: chosen() == ident)
    check("…chosen, so the keys move it", chosen() == ident, chosen())
    check("…and the window draws it", b.pictureSource(ident) == red and len(b.pictures) == 1)
    check("…and the cells are as they were", b.raw(0, 0) == "1")
    b.undo()
    check("one Undo takes it back", not pictures() and not b.pictures)
    b.redo()

    x, y = pictures()[0]["x"], pictures()[0]["y"]
    key("Right")
    key("Down")
    check("the arrows move it, not the cell", (pictures()[0]["x"], pictures()[0]["y"], root.property("ar")) == (x + 8, y + 8, 2), pictures()[0]["x"])
    key("Right", "Qt.ShiftModifier")
    check("…and with Shift make it bigger, in its own shape", (pictures()[0]["w"], pictures()[0]["h"]) == (48, 48), pictures()[0]["w"])
    key("Escape")
    key("Right")
    check("Escape goes back to the cells", chosen() == "" and root.property("ac") == 2)
    key("5", "Qt.ControlModifier | Qt.AltModifier")
    check("Ctrl+Alt+5 chooses it again", chosen() == ident)
    key("Delete")
    check("Delete takes it off, and leaves the cells", not pictures() and b.raw(0, 0) == "1" and chosen() == "")
    b.undo()
    changed = []
    b.picturesChanged.connect(lambda: changed.append(1))
    b.put(9, 0, "typed")
    check("typing in a cell doesn't draw the pictures again", not changed and len(pictures()) == 1)
    b.removePicture(ident)

    steps = len(b._undo)
    drop("red.png", "blue.png", "wide.png")
    until(pictures)
    check("three at once, the wide one made smaller", len(pictures()) == 3 and pictures()[2]["w"] == pictures()[2]["h"] == 400, [p["w"] for p in pictures()])
    check("…in one step of Undo", len(b._undo) == steps + 1)

    saved = b.save() and json.loads((home / "work.hsheet").read_text())["sheets"][0]["pictures"]
    check("saved with the sheet, the pictures themselves and not where they were", saved and len(saved) == 3 and saved[0]["src"] == red and str(home) not in (home / "work.hsheet").read_text())
    again = hs.read_hsheet((home / "work.hsheet").read_text())[0][0]["pictures"]
    check("…and read back as they were", again == pictures())

    excel = b.export("xlsx")
    with zipfile.ZipFile(excel) as z:
        media = sorted(n for n in z.namelist() if n.startswith("xl/media/"))
        check("in an Excel file, each as a picture", len(media) == 3 and z.read(media[0]) == (home / "red.png").read_bytes(), media)
    back, dropped = hx.read(excel)
    check("…which come back where they were", not dropped and [p["src"] for p in back[0]["pictures"]] == [p["src"] for p in pictures()]
          and all(abs(p[k] - q[k]) < 1 for p, q in zip(back[0]["pictures"], pictures()) for k in "xywh"), (dropped, [(p["x"], p["w"]) for p in back[0]["pictures"]]))
    b.addChart("column", 0, 0, 1, 0, 300, 10)
    both = hx.read(b.export("xlsx"))[0][0]
    check("…beside a chart", len(both["charts"]) == 1 and len(both["pictures"]) == 3)

    from PySide6.QtPdf import QPdfDocument
    pdf = QPdfDocument()
    pdf.load(b.export("pdf"))
    page = pdf.render(0, pdf.pagePointSize(0).toSize())
    colours = {page.pixelColor(px, py).name() for px in range(0, page.width(), 4) for py in range(0, page.height(), 4)}
    check("the PDF shows them", bool({"#00ff00", "#00ff01"} & colours), sorted(colours)[:8])

    for bad in ("damaged.png", "words.png", "pipe.png", "peeks.svg", "not there.png"):
        said.clear()
        steps = len(b._undo)
        drop(bad)
        until(lambda: said)
        check(f"{bad}: says so, and changes nothing", len(pictures()) == 3 and len(b._undo) == steps and len(said) == 1 and bad in said[0], said)

    peek = "data:image/png;base64," + base64.b64encode((home / "peeks.svg").read_bytes()).decode()
    place = {"x": 1, "y": 1, "w": 9, "h": 9}
    hostile = [{"src": f"file://{home}/red.png", **place}, {"src": "https://example.com/a.png", **place}, {"src": peek, **place}, {"src": red, "x": 1}, {"src": 7, **place},
               {"src": red, **place, "w": float("nan")}, "words", None, {"src": red, **place, "id": "a'); evil("}, {"src": red, "x": -5, "y": 1e300, "w": 0, "h": 1e300}]
    kept = hp.clean_all(hostile)
    check("a sheet from anyone: nothing but pictures that are in it", len(kept) == 2 and all(p["src"] == red and "evil" not in p["id"] for p in kept), kept)
    check("…at places and sizes a sheet has", kept[1]["x"] == 0 and kept[1]["y"] <= hp.FARTHEST and kept[1]["w"] >= 1 and kept[1]["h"] <= hp.LARGEST)
    check("…and no list of them at all is fine too", hp.clean_all({"a": 1}) == [])
    (home / "odd.xlsx").write_bytes(rewritten(excel, {media[0]: (home / "peeks.svg").read_bytes(), media[1]: b""}))
    odd, dropped = hx.read(str(home / "odd.xlsx"))
    check("an Excel file with bad pictures opens without them, and says so", len(odd[0]["pictures"]) == 1 and odd[0]["raw"][(0, 0)] == "1" and "pictures and shapes" in dropped, dropped)

    with_accent = red[:60] + "é" + red[61:]
    for what, src in (("too few letters", red[:-1]), ("a letter that isn't base64", with_accent)):
        (home / "hurt.hsheet").write_text(json.dumps({"format": "huginn-sheet-3", "front": 0, "sheets": [
            {"name": "One", "cells": {"A1": "1"}, "pictures": [{"src": src, **place}, {"src": red, **place}]}]}))
        said.clear()
        b.open(str(home / "hurt.hsheet"))
        check(f"a picture with {what}: left out, the sound one is kept", [p["src"] for p in pictures()] == [red] and b.raw(0, 0) == "1", len(pictures()))
        until(lambda: said)
        check("…and it's said", len(said) == 1 and said[0].startswith("A picture in “hurt.hsheet” couldn't be read"), said)
        said.clear()
        made = [b.export("xlsx"), b.export("pdf")]
        check("…and the workbook still goes to Excel and PDF", all(m and Path(m).stat().st_size > 500 for m in made) and not said, (made, said))

    b.open(str(home / "values.csv"))
    drop("red.png")
    until(pictures)
    said.clear()
    b.save()
    check("on a CSV, which holds only values, it's kept in a Sheets file beside it", b._path.suffix == ".hsheet" and (home / "values.csv").read_text() == "5,6\n" and "only values" in said[0], said)

    said.clear()
    drop("red.png")
    words = drop("red.png", "work.hsheet")
    check("a document among them opens, as before", words == "" and b.title == "work", (words, b.title))
    until(lambda: said)
    check("a picture still on its way to the last one isn't put in this one", len(pictures()) == 3 and "Another sheet" in said[0], said)
    check("no QML complaints", not complaints, complaints[:5])
    finished.append(True)


def rewritten(path, parts):
    """The zip at `path` with some of its parts changed."""
    out = io.BytesIO()
    with zipfile.ZipFile(path) as z, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as to:
        for name in z.namelist():
            to.writestr(name, parts.get(name, z.read(name)))
    return out.getvalue()


def go(engine):
    try:
        checks(engine)
    except Exception:
        traceback.print_exc()
    sys.stdout.flush()
    print(f"\n{'all fine' if finished and not failures else f'failed: {failures}'}", flush=True)
    os._exit(0 if finished and not failures else 1)


class Engine(ha.QQmlApplicationEngine):
    def load(self, *page):
        super().load(*page)
        QTimer.singleShot(800, lambda: go(self))


(home / "work.hsheet").write_text(json.dumps({"format": "huginn-sheet-3", "front": 0, "sheets": [{"name": "One", "cells": {"A1": "1", "A2": "2"}}]}))
(home / "values.csv").write_text("5,6\n")
ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", "sheets", str(home / "work.hsheet")]
ha.main()
