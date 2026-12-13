"""The one place to choose a colour (ColourPanel.qml): what's typed is read, the colours used lately are shared by apps that run
at once and nothing but a colour is ever taken from their file or from the portal, and an answer from the screen that comes
too late is dropped. In Easel: dragging a shape's colour is one step of Undo, and swatches people kept are still there. The
portal isn't asked for real: its answers are handed over as it would send them.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/colour_panel_test.py .
"""
import json
import os
import sys
import tempfile
import time
import traceback
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("run this as an ordinary user")
home = Path(tempfile.mkdtemp(prefix="colour-panel-"))
os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "config"), XDG_CACHE_HOME=str(home / "cache"), XDG_DATA_HOME=str(home / "data"),
                  XDG_RUNTIME_DIR=str(home), QT_QPA_PLATFORM="offscreen", DBUS_SESSION_BUS_ADDRESS=f"unix:path={home}/none")
ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
sys.path[:0] = [ROOT + "/apps", ROOT + "/shell"]
from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt, QTimer, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QColor, QKeyEvent  # noqa: E402
from PySide6.QtQml import QQmlExpression, qmlContext  # noqa: E402
import huginn_app as ha  # noqa: E402
import huginn_colour_panel as cp  # noqa: E402
import huginn_easel as ez  # noqa: E402

failures, complaints, finished = [], [], []
qInstallMessageHandler(lambda _kind, _where, said: complaints.append(said) if "Easel.qml" in said or "ColourPanel.qml" in said else None)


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


def reading():
    for typed, want in {"#1b2": "#11bb22", "11BB22": "#11bb22", " #11bb22 ": "#11bb22", "rgb(17, 187, 34)": "#11bb22", "rgb(17 187 34)": "#11bb22",
                        "hsl(0, 100%, 50%)": "#ff0000", "hsl(360,100%,50%)": "#ff0000", "Teal": "#008080", "#8011bb22": "#8011bb22"}.items():
        check(f"typed {typed!r} is {want}", cp.read_colour(typed) == want, cp.read_colour(typed))
    for typed in ("", "blueish", "rgb(300, 0, 0)", "rgb(1,2)", "hsl(0, 200%, 50%)", "rgb(1,2,3); x", "file:///etc/passwd", "<img src=x>", "#12345", "9" * 5000):
        check(f"typed {typed[:24]!r} isn't a colour", cp.read_colour(typed) == "")
    check("the portal's colour", cp.from_portal((1.0, 0.0, 0.0)).name() == "#ff0000")
    for answer in (None, (), (1.0, 0.0), (1.0, 0.0, float("nan")), (2.0, 0.0, 0.0), ("1", 0.0, 0.0), "red", {"r": 1}):
        check(f"not a colour from the portal: {answer!r}", not cp.from_portal(answer).isValid())


def sharing():
    one, two = cp.Colours(), cp.Colours()
    one.used("#111111")
    two.used("#222222")
    one.used("#333333")

    def kept():
        return json.loads(cp.recent_file().read_text())["recent"] if cp.recent_file().exists() else []
    check("two apps at once: each keeps what the other added", until(lambda: set(kept()) == {"#111111", "#222222", "#333333"}), kept())
    two.look()
    check("…and shows it", until(lambda: set(two.recent) == set(kept())), two.recent)
    for k in range(cp.MOST_RECENT + 5):
        one.used(f"#0000{k + 16:02x}")
    check("only so many are kept", until(lambda: len(kept()) == cp.MOST_RECENT and kept()[0] == f"#0000{cp.MOST_RECENT + 20:02x}") and len(one.recent) == cp.MOST_RECENT, kept())
    until(lambda: False, 0.5)
    cp.recent_file().write_text(json.dumps({"recent": ["#abcdef", 7, None, "file:///x", "#ABCDEF", {"a": 1}], "later": "kept"}))
    three = cp.Colours()
    three.look()
    check("a file with other things in it: only its colours, once each", until(lambda: three.recent) and three.recent == ["#abcdef"], three.recent)
    three.used("#010203")
    check("…and what another version keeps there stays", until(lambda: kept()[:1] == ["#010203"]) and json.loads(cp.recent_file().read_text())["later"] == "kept")
    for broken in ("{", "[]", json.dumps({"recent": "#fff"})):
        cp.recent_file().write_text(broken)
        four = cp.Colours()
        four.look()
        until(lambda: False, 0.2)
        four.used("#445566")
        check(f"a broken file ({broken[:8]}) doesn't stop it", until(lambda: kept() == ["#445566"]) and four.recent == ["#445566"], kept())
        until(lambda: False, 0.2)


def in_easel(engine):
    root = engine.rootObjects()[0]
    b = engine.rootContext().contextProperty("Backend")
    QCoreApplication.instance().setQuitOnLastWindowClosed(False)

    def run(code):
        expression = QQmlExpression(qmlContext(root), root, code)
        answer = expression.evaluate()[0]
        if expression.hasError():
            complaints.append(expression.error().toString())
        return answer
    def keyed(which):
        """An arrow key on the field, as it gets one."""
        root.findChild(QObject, "colourField").forceActiveFocus()
        before = b.fgColour
        for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QCoreApplication.postEvent(root, QKeyEvent(kind, getattr(Qt.Key, f"Key_{which}"), Qt.KeyboardModifier.NoModifier))
        until(lambda: b.fgColour != before, 2)
        return b.fgColour
    check("swatches kept before are still there", b.swatches[:2] == ["#123456", "#654321"], b.swatches[:3])
    run('colourFor = "fg"; open("colour")')
    until(lambda: False, 0.3)
    check("the panel is up, with Easel's own colours", run("colourPanel.visible") and run("colourPanel.own.length") == len(b.swatches))
    check("…and it fits in its card", run("colourPanel.y + colourPanel.height + 60 <= card.height"), run("card.height"))
    run('colourPanel.choose("#ff8800")')
    check("a colour clicked is the paint", b.fgColour == "#ff8800", b.fgColour)
    check("…and is remembered", b.colours.recent[:1] == ["#ff8800"])
    shown = [round(run("colourPanel." + part), 2) for part in ("hue", "sat", "val")]
    check("…and the marker and the bar are on it", shown == [0.09, 1, 1], shown)

    check("from the keyboard: an arrow on the field changes it", keyed("Left") != "#ff8800", b.fgColour)
    until(lambda: b.colours.recent[0] == b.fgColour, 2)
    check("…and it counts as used once the key has been still", b.colours.recent[0] == b.fgColour, b.colours.recent[:2])
    run("colourPanel.ticket = ++colourPanel.asked")
    ticket = run("colourPanel.ticket")
    b.colours.picked.emit(ticket, "#00ff00")
    check("a colour from the screen is taken", b.fgColour == "#00ff00", b.fgColour)
    check("…and the bar is on it", round(run("colourPanel.hue"), 2) == 0.33, run("colourPanel.hue"))
    b.colours.picked.emit(ticket, "#0000ff")
    check("…once", b.fgColour == "#00ff00", b.fgColour)
    run("colourPanel.ticket = ++colourPanel.asked")
    ticket = run("colourPanel.ticket")
    run('colourFor = "bg"')
    second = b.bgColour
    b.colours.picked.emit(ticket, "#0000ff")
    check("one that comes when something else is being coloured is dropped", (b.fgColour, b.bgColour) == ("#00ff00", second), (b.fgColour, b.bgColour))
    run("colourPanel.ticket = ++colourPanel.asked")
    ticket = run("colourPanel.ticket")
    run('sheet = ""')
    b.colours.picked.emit(ticket, "#0000ff")
    check("…and so is one that comes when the panel has gone", b.bgColour == second, b.bgColour)

    # a shape: dragging its colour about is one step
    b.addLayer("vector")
    b.setPersona("vector")
    b.setTool("rect")
    b.press(20, 20, 1, 0)
    b.move(80, 70, 0)
    b.release(80, 70, 0)
    check("a shape is picked", run("p.count") == 1, run("p.count"))
    was, steps = run("p.fill"), len(b._undo)
    run('colourFor = "fill"; open("colour")')
    run("colourPanel.began()")
    for k in range(8):
        run(f"colourPanel.sat = {k / 8}; colourPanel.val = 1; colourPanel.hue = 0.5; colourPanel.mix()")
    run("colourPanel.settle()")
    check("dragging its colour changes it", run("p.fill") != was, run("p.fill"))
    check("…in one step of Undo", len(b._undo) == steps + 1, len(b._undo) - steps)
    b.undo()
    check("…which takes all of it back", run("p.fill") == was, (run("p.fill"), was))
    grey = run("colourPanel.hue")
    run("colourPanel.began(); colourPanel.sat = 0; colourPanel.mix(); colourPanel.settle()")
    check("a grey keeps the hue the bar was on", run("colourPanel.hue") == grey, run("colourPanel.hue"))
    run('colourPanel.choose("")')
    check("None takes the fill away", run("p.fill") == "", run("p.fill"))

    from huginn_colour import standard
    import huginn_easel_drop as drop
    b.doc.icc = standard("display-p3")
    seen = drop.colour_from_screen(b, QColor("#ff0000"))
    check("from the screen into a wide-colour picture: written as that picture writes it", 225 < seen.red() < 242 and seen.green() > 40, seen.name())
    b.doc.icc = b""
    check("no QML complaints", not complaints, complaints[:5])
    finished.append(True)


def go(engine):
    try:
        reading()
        sharing()
        in_easel(engine)
    except Exception:
        traceback.print_exc()
    sys.stdout.flush()
    print(f"\n{'all fine' if finished and not failures else f'failed: {failures}'}", flush=True)
    os._exit(0 if finished and not failures else 1)


class Engine(ha.QQmlApplicationEngine):
    def load(self, *page):
        super().load(*page)
        QTimer.singleShot(800, lambda: go(self))


import huginn_easel_ui  # noqa: E402
huginn_easel_ui.PREFS.parent.mkdir(parents=True, exist_ok=True)
huginn_easel_ui.PREFS.write_text(json.dumps({"swatches": ["#123456", "#654321"]}))
ez.Document(100, 100, "#FFFFFF").save_easel(str(home / "work.easel"))
ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", "easel", str(home / "work.easel")]
ha.main()
