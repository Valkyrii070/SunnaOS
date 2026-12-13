"""Clips and colour, in its window (the demo): judging colour while the Colour tab is open (the window goes neutral,
and back), the export sheet's 10-bit choice for H.265 and AV1, and Rec. 709 written into every export; no QML
complaints."""
import os, sys, tempfile
home = tempfile.mkdtemp(prefix="clipscolour-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache", XDG_DATA_HOME=home + "/data",
                  QT_QPA_PLATFORM="offscreen", HUGINN_SHOT_DELAY="600000")
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
sys.path.insert(0, SRC + "/apps"); sys.path.insert(0, SRC + "/shell")
from PySide6.QtCore import QTimer, QEventLoop, QObject, qInstallMessageHandler
from PySide6.QtGui import QGuiApplication
import huginn_app as ha
import huginn_clips as hc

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
    theme = engine.rootContext().contextProperty("Theme")
    t = theme.property("t")
    glow = t.property("glowStrength")
    clip = next(c for c in b._p["clips"] if c.get("kind") == "media")
    b._picked = [clip["id"]]; b.pickChanged.emit(); settle()
    root.setProperty("tab", "video"); settle()
    check("not judging on the Place tab", root.property("judgingColour") is False and t.property("glowStrength") == glow)
    root.setProperty("tab", "colour"); settle(400)
    check("the Colour tab: judging colour", root.property("judgingColour") is True and theme.property("judging") is True)
    check("…the light is off and the accent grey", t.property("glowStrength") == 0 and t.property("accent") in ("#E6E6E6", "#3A3A3A"))
    root.setProperty("tab", "audio"); settle(400)
    check("another tab: the light is back", root.property("judgingColour") is False and t.property("glowStrength") == glow)
    check("8-bit to start with", b.property("exportDepth") == 8)
    b.setProject("depth", 10); settle()
    check("10-bit chosen", b.property("exportDepth") == 10)
    b.setProject("depth", 12); settle()
    check("…not 12", b.property("exportDepth") == 10)
    root.setProperty("sheet", {"kind": "export", "preset": "h265", "quality": "high", "size": ""}); settle(300)
    row = root.findChild(QObject, "depthRow")
    check("the export sheet offers 10-bit for H.265", row is not None and row.property("visible") is True)
    root.setProperty("sheet", {"kind": "export", "preset": "h264", "quality": "high", "size": ""}); settle(300)
    check("…not for H.264", row.property("visible") is False)
    root.setProperty("sheet", None); settle()
    a = hc.export_command("p.mlt", "o.mp4", "h265", "high", 1920, 1080, 30, depth=10)
    check("H.265 10-bit: Main 10, Rec. 709", "pix_fmt=yuv420p10le" in a and "colorspace=709" in a and "color_primaries=bt709" in a and "color_trc=bt709" in a)
    a = hc.export_command("p.mlt", "o.mp4", "h264", "high", 1920, 1080, 30, depth=10)
    check("H.264 stays 8-bit (10-bit H.264 plays almost nowhere)", "pix_fmt=yuv420p" in a and "pix_fmt=yuv420p10le" not in a)
    a = hc.export_command("p.mlt", "o.wav", "wav", "high", 1920, 1080, 30)
    check("sound only: no picture tags", "color_trc=bt709" not in a)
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
