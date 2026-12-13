"""The apps that choose colours with the shared panel (ColourPanel.qml) and take them once they're settled:
Flipbook, Writer, Sheets and Slides. What's chosen takes the colour in one step of Undo, and a colour from the screen that comes when
something else is chosen is dropped. (The panel itself, and Easel: colour_panel_test.py. Clips: clips_text_style_ui.py.)

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/colour_panel_apps_test.py .
"""
import os
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("run this as an ordinary user")
home = Path(tempfile.mkdtemp(prefix="colour-apps-"))
os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "config"), XDG_CACHE_HOME=str(home / "cache"), XDG_DATA_HOME=str(home / "data"),
                  XDG_RUNTIME_DIR=str(home), QT_QPA_PLATFORM="offscreen", DBUS_SESSION_BUS_ADDRESS=f"unix:path={home}/none")
ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
sys.path[:0] = [ROOT + "/apps", ROOT + "/shell"]
from PySide6.QtCore import QCoreApplication, QObject, QTimer, qInstallMessageHandler  # noqa: E402
from PySide6.QtQml import QQmlExpression, qmlContext  # noqa: E402
import huginn_app as ha  # noqa: E402

APP = sys.argv[2] if len(sys.argv) > 2 else ""                     # (each app runs in a process of its own)
failures, complaints, finished = [], [], []
qInstallMessageHandler(lambda _kind, _where, said: complaints.append(said) if ".qml" in said else None)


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


class Window:
    def __init__(self, engine):
        self.root = engine.rootObjects()[0]
        self.b = engine.rootContext().contextProperty("Backend")

    def run(self, code):
        expression = QQmlExpression(qmlContext(self.root), self.root, code)
        answer = expression.evaluate()[0]
        if expression.hasError():
            complaints.append(expression.error().toString())
        return answer

    def drag(self):
        """Pull the marker about the panel's field, and let go."""
        self.run("colourPanel.began(); colourPanel.hue = 0.5; colourPanel.val = 1")
        for k in range(6):
            self.run(f"colourPanel.sat = {k / 5}; colourPanel.mix()")
        self.run("colourPanel.settle()")
        until(lambda: False, 0.1)

    def from_screen_later(self, meanwhile):
        """A colour is being taken from the screen; `meanwhile` happens; then it comes."""
        self.run("colourPanel.ticket = ++colourPanel.asked")
        ticket = self.run("colourPanel.ticket")
        meanwhile()
        until(lambda: False, 0.1)
        self.b.colours.picked.emit(ticket, "#abcdef")
        until(lambda: False, 0.1)


def animate(w):
    b = w.b
    import huginn_animate_doc as ad
    b._fresh(ad.new_doc(320, 180, 12))
    box = {"kind": "rect", "x": 50, "y": 50, "w": 60, "h": 60, "fill": "#ff0000", "stroke": "", "sw": 2}
    shapes = [{"id": b.add_shape(dict(box, x=x))} for x in (50, 200)]
    b._sel = [shapes[0]["id"]]
    b.changed.emit()
    w.run('colourFor = "fill"')
    steps = len(b._undo)
    w.drag()
    check("Flipbook: what's chosen takes the colour", b.chosen_shapes()[0]["fill"] == "#00ffff", b.chosen_shapes()[0]["fill"])
    check("…in one step of Undo", len(b._undo) == steps + 1, len(b._undo) - steps)

    def another():
        b._sel = [shapes[1]["id"]]
        b.changed.emit()
    w.from_screen_later(another)
    check("…and one from the screen isn't given to another drawing", b.chosen_shapes()[0]["fill"] == "#ff0000", b.chosen_shapes()[0])
    w.run('colourFor = "bg"')
    w.drag()
    check("…the background too", b.background == "#00ffff", b.background)


def close_while_moving(w):
    """The arrow keys are moving the colour when the little menu is closed: it's settled just then."""
    w.run("colourPanel.keyed(); colourPanel.hue = 0; colourPanel.sat = 1; colourPanel.val = 1; colourPanel.mix(); pop = ''")
    until(lambda: False, 0.1)


def writer(w):
    b = w.b
    b.create()
    until(lambda: b._doc is not None)
    w.run('editor.insert(0, "red and blue")')

    def look(at):
        state = b.state(at + 1)
        return state["colour"], state["mark"]
    plain = look(8)
    w.run('editor.select(0, 3); openPop("colour", contentItem)')
    field = w.root.findChild(QObject, "colourField")
    field.forceActiveFocus()
    w.drag()
    check("Writer: the chosen words take the colour", look(1)[0] == "#00ffff" and look(8) == plain, (look(1), look(8), plain))
    check("…and the keys stay in the panel", field.property("focus") and not w.run("editor.focus"))
    b._doc.undo()
    check("…in one step of Undo", look(1) == plain, look(1))
    w.from_screen_later(lambda: w.run("editor.select(8, 12)"))
    check("…and one from the screen isn't given to other words", look(9) == plain and look(1) == plain, (look(9), look(1)))
    w.run('pop = "mark"')
    close_while_moving(w)
    check("…closing it gives the keys back to the text", w.run("editor.focus"))
    check("…a highlight still being moved when the menu closes is a highlight, not the words' colour", look(9) == (plain[0], "#ff0000"), look(9))


def sheets(w):
    b = w.b
    b.create()
    w.run('ar = cr = ac = cc = 1; openPop("fill", contentItem)')
    steps = len(b._undo)
    w.drag()
    check("Sheets: the chosen cell is filled", b.fmt_of(1, 1).get("fill", "").lower() == "#00ffff", b.fmt_of(1, 1))
    check("…in one step of Undo", len(b._undo) == steps + 1, len(b._undo) - steps)
    w.from_screen_later(lambda: w.run("ar = cr = 3"))
    check("…and one from the screen isn't given to another cell", not b.fmt_of(3, 1).get("fill"), b.fmt_of(3, 1))
    w.run('pop = "ink"')
    close_while_moving(w)
    f = b.fmt_of(3, 1)
    check("…a colour still being moved when the menu closes goes on the words, not the cell", f.get("color", "").lower() == "#ff0000" and not f.get("fill"), f)
    w.run('pop = "ink"; colourPanel.choose("")')
    check("…and can be taken away", not b.fmt_of(3, 1).get("color"), b.fmt_of(3, 1))


def slides(w):
    b = w.b
    b.create()
    ids = [b.addItem("shape", "rect") for _ in range(2)]

    def item(at):
        return next(it for it in b._slide["items"] if it["id"] == ids[at])
    plain = item(1).get("fill")
    w.run(f'sel = ["{ids[0]}"]; openPop("fill", contentItem)')
    steps = len(b._undo)
    w.drag()
    check("Slides: the chosen shape is filled", item(0)["fill"].lower() == "#00ffff", item(0))
    check("…in one step of Undo", len(b._undo) == steps + 1, len(b._undo) - steps)
    w.from_screen_later(lambda: w.run(f'sel = ["{ids[1]}"]'))
    check("…and one from the screen isn't given to another shape", item(1).get("fill") == plain, item(1))
    w.run('pop = "line"')
    close_while_moving(w)
    check("…a line's colour still being moved when the menu closes is the line's", item(1)["line"].lower() == "#ff0000" and item(1).get("fill") == plain, item(1))
    w.run('pop = "fill"; popPick("accent2")')
    check("…a colour of the theme still follows the theme", item(1)["fill"] == "accent2", item(1))
    w.run('pop = "bg"')
    w.drag()
    check("…the background too", (b._slide["bg"] or {}).get("color", "").lower() == "#00ffff", b._slide["bg"])


TRY = {"animate": animate, "writer": writer, "sheets": sheets, "slides": slides}


def go(engine):
    try:
        TRY[APP](Window(engine))
        check(f"{APP}: no QML complaints", not complaints, complaints[:5])
        finished.append(True)
    except Exception:
        traceback.print_exc()
    sys.stdout.flush()
    os._exit(0 if finished and not failures else 1)


class Engine(ha.QQmlApplicationEngine):
    def load(self, *page):
        super().load(*page)
        QTimer.singleShot(800, lambda: go(self))


if not APP:
    bad = [app for app in TRY if subprocess.run([sys.executable, __file__, ROOT, app], timeout=120).returncode]
    print(f"\n{'all fine' if not bad else f'failed: {bad}'}", flush=True)
    sys.exit(1 if bad else 0)
ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", APP]
ha.main()
