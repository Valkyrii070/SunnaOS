"""Clips titles in their window (the demo): the title inspector's font list, colour swatches and hex fields, and the
Outline switch with its thickness and colour, driven by their objectNames; what they set is what the title keeps;
no QML complaints.
Usage: clips_text_style_ui.py <kit>   (QT_QPA_PLATFORM=offscreen; not as root)"""
import os
import sys
import tempfile

if os.geteuid() == 0:
    sys.exit("not as root: this test writes and removes files")
home = tempfile.mkdtemp(prefix="clipstextui-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache", XDG_DATA_HOME=home + "/data",
                  QT_QPA_PLATFORM="offscreen", HUGINN_SHOT_DELAY="600000")
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
sys.path.insert(0, SRC + "/apps")
sys.path.insert(0, SRC + "/shell")
from PySide6.QtCore import QTimer, QEventLoop, QObject, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
import huginn_app as ha  # noqa: E402

ok = bad = 0
said = []


def check(name, cond, extra=""):
    global ok, bad
    if cond:
        ok += 1
        print("ok  ", name)
    else:
        bad += 1
        print("FAIL", name, extra, flush=True)


def heard(kind, ctx, msg):
    if "qml" in msg.lower() and ("Error" in msg or "TypeError" in msg or "ReferenceError" in msg or "Unable to assign" in msg):
        said.append(msg)


qInstallMessageHandler(heard)


def settle(ms=250):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def checks(engine):
    root = engine.rootObjects()[0]
    b = engine.rootContext().contextProperty("Backend")
    tid = b.addTitle("lower", 0.0)
    b._picked = [tid]
    b.pickChanged.emit()
    settle()
    root.setProperty("tab", "title")
    settle(400)
    st = lambda: b._c(tid)["style"]                       # noqa: E731
    chips = root.findChild(QObject, "fontChips")
    check("the title inspector shows a list of installed fonts", chips is not None and chips.property("visible") is True
          and len(chips.property("items").toVariant() if hasattr(chips.property("items"), "toVariant") else chips.property("items")) > 0)
    fonts = b.property("titleFonts")
    pick = fonts[-1] if fonts else "DejaVu Sans"
    chips.chosen.emit(pick)
    settle()
    check("choosing one there sets the title's font", st()["font"] == pick, st()["font"])
    missing = root.findChild(QObject, "fontMissing")
    check("…an installed font: no warning", missing is not None and missing.property("visible") is False)
    b._setting = None
    b.set(tid, "style.font", "No Such Font Here")
    settle()
    check("a font that isn't installed: the inspector says it's drawn in Inter", missing.property("visible") is True and "Inter" in missing.property("text"))

    hexf = root.findChild(QObject, "colourHex")
    check("the letters' hex field shows the colour in use", hexf is not None and hexf.property("text") == "#FFFFFF", hexf and hexf.property("text"))
    hexf.setProperty("text", "#ff8800")
    hexf.accepted.emit()
    settle()
    check("a colour typed there colours the letters", st()["colour"] == "#FF8800", st()["colour"])

    dot, panel = root.findChild(QObject, "colourDot"), root.findChild(QObject, "colourPanel")
    check("the panel of any colour is away until its dot is pressed", panel is not None and panel.property("visible") is False)
    dot.clicked.emit()
    settle()
    check("…and then there, with the colours titles come in", panel.property("visible") is True and panel.property("current") == "#FF8800")
    b._setting = None
    steps = len(b._undo)
    for colour in ("#102030", "#112233", "#223344"):
        panel.chosen.emit(colour)
    panel.settled.emit("#223344")
    settle()
    check("dragging in it colours the letters, as one step of Undo", st()["colour"] == "#223344" and len(b._undo) == steps + 1, (st()["colour"], len(b._undo) - steps))
    b.undo()
    settle()
    check("…taken back at once", st()["colour"] == "#FF8800", st()["colour"])
    dot.clicked.emit()

    tog = root.findChild(QObject, "outlineToggle")
    out_hex = root.findChild(QObject, "outlineColourHex")
    check("an Outline switch, off for a new title; its colour row hidden", tog is not None and tog.property("on") is False
          and out_hex is not None and out_hex.parent().parent().property("visible") is False)
    tog.toggled.emit(True)
    settle()
    check("switching it on gives the title an outline", float(st()["outline"]) > 0 and tog.property("on") is True, st()["outline"])
    check("…and shows the outline colour", out_hex.parent().parent().property("visible") is True and out_hex.property("text") == "#000000")
    b._setting = None
    out_hex.setProperty("text", "#F5C542")
    out_hex.accepted.emit()
    settle()
    check("the outline's colour, typed", st()["outlineColour"] == "#F5C542", st())
    b.undo()
    settle()
    check("undo: black again", st()["outlineColour"] == "#000000" and out_hex.property("text") == "#000000", (st(), out_hex.property("text")))
    tog.toggled.emit(False)
    settle()
    check("switching it off takes the outline away", float(st()["outline"]) == 0)
    check("no QML complaints", not said, said[:5])
    QGuiApplication.instance().quit()


class Engine(ha.QQmlApplicationEngine):
    def load(self, *a):
        super().load(*a)
        QTimer.singleShot(500, lambda: checks(self))


ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", "clips", "--demo", "--shot", os.path.join(home, "shot.png")]
try:
    ha.main()
except SystemExit:
    pass
print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad or ok < 12 else 0)
