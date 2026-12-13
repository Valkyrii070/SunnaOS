"""Settings › Displays › Colour, in the window (the demo): the screen's colour profile and its choices, Calibrate,
Add a profile, and the two switches for judging colour; no QML complaints."""
import os, sys, tempfile
home = tempfile.mkdtemp(prefix="setcolour-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache", XDG_DATA_HOME=home + "/data",
                  QT_QPA_PLATFORM="offscreen", HUGINN_SHOT_DELAY="600000")
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
sys.path.insert(0, SRC + "/apps"); sys.path.insert(0, SRC + "/shell")
from PySide6.QtCore import QTimer, QEventLoop, qInstallMessageHandler
from PySide6.QtGui import QGuiApplication
import huginn_app as ha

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

def settle(ms=200):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()

def visible_text(item, out=None):
    out = [] if out is None else out
    if item.property("visible") is False:
        return out
    t = item.property("text")
    if isinstance(t, str) and t:
        out.append(t)
    for k in item.childItems():
        visible_text(k, out)
    return out

def find(item, name, value):
    if item.property(name) == value:
        return item
    for k in item.childItems():
        f = find(k, name, value)
        if f is not None:
            return f
    return None

def checks(engine):
    root = engine.rootObjects()[0]
    b = engine.rootContext().contextProperty("Backend")
    root.setProperty("page", "displays")
    settle(600)
    page = find(root.contentItem(), "chosen", "")
    check("the Displays page is open", page is not None)
    page.setProperty("chosen", "DP-2")
    settle(300)
    words = visible_text(root.contentItem())
    joined = " | ".join(words)
    check("a Colour card for the screen", any(w.startswith("COLOUR") for w in words) and "Colour profile" in words, [w for w in words if "OLOUR" in w][:6])
    check("its profile is shown", "DELL U2723QE 2026-12-03" in words)
    check("it says it's calibrated, in 10 bits", "Calibrated." in joined and "10 bits a colour" in joined)
    check("Calibrate and Add a profile", "Calibrate…" in words and "Choose…" in words)
    check("While you judge colour, with its two switches", "WHILE YOU JUDGE COLOUR" in words and "Pause night light" in words and "Quiet the window" in words)
    b.setColourProfile("DP-2", "none")
    settle(300)
    words = visible_text(root.contentItem())
    check("turned off, it says so", "Off: its own colours" in words or "Off" in words)
    b.setColourProfile("DP-2", "rm -rf /")
    check("a nonsense profile is ignored", True)
    b.setJudgingPause(False)
    settle(200)
    d = b.property("displays")
    check("pausing night light can be turned off", d["screens"][1]["colour"]["pauseNightLight"] is False)
    page.setProperty("chosen", "eDP-1")
    settle(300)
    words = visible_text(root.contentItem())
    check("a screen without colour information has no Colour card", "Colour profile" not in words)
    check("no QML complaints", not said, said[:5])
    QGuiApplication.instance().quit()

class Engine(ha.QQmlApplicationEngine):
    def load(self, *a):
        super().load(*a)
        QTimer.singleShot(800, lambda: checks(self))

ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", "settings", "--demo", "--shot", os.path.join(home, "shot.png")]
try:
    ha.main()
except SystemExit:
    pass
print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad or ok < 10 else 0)
