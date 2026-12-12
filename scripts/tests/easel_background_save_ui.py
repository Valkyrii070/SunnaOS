"""Easel's window while a picture is being saved: it says so, opening or closing waits for the save, a save that fails
keeps the picture open, Save First goes on once it's saved, and closing with unsaved changes asks. No QML complaints.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/easel_background_save_ui.py .
"""
import os
import sys
if os.geteuid() == 0:
    sys.exit("run this as an ordinary user")
import faulthandler  # noqa: E402
import tempfile  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
import traceback  # noqa: E402

home = tempfile.mkdtemp(prefix="easelsaveui-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache", XDG_DATA_HOME=home + "/data", XDG_RUNTIME_DIR=home,
                  QT_QPA_PLATFORM="offscreen")
os.environ["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={home}/none"
SRC = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
sys.path[:0] = [SRC + "/apps", SRC + "/shell"]
from PySide6.QtCore import QCoreApplication, QObject, QTimer, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtQml import QQmlExpression, qmlContext  # noqa: E402
import huginn_app as ha  # noqa: E402
import huginn_easel as ez  # noqa: E402

good = bad = 0
said = []
finished = []


def check(name, cond, extra=""):
    global good, bad
    good, bad = good + bool(cond), bad + (not cond)
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"   {extra}"), flush=True)


def heard(_kind, _ctx, msg):
    if "Easel.qml" in msg or "GlassWindow.qml" in msg:
        said.append(msg)


qInstallMessageHandler(heard)


def until(test, seconds=15.0):
    end = time.monotonic() + seconds
    while not test() and time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.005)
    return bool(test())


def settle():
    end = time.monotonic() + 0.2
    until(lambda: time.monotonic() > end)


def words(item):
    if item.property("visible") is False:
        return []
    t = item.property("text")
    return ([t] if isinstance(t, str) and t else []) + [w for k in item.childItems() for w in words(k)]


def button(item, text):
    """The button of that name, in view."""
    if item.property("visible") is False:
        return None
    if item.property("text") == text and item.metaObject().indexOfSignal("clicked()") >= 0:
        return item
    return next((b for b in (button(k, text) for k in item.childItems()) if b is not None), None)


real, gate = ez.Document.save_easel, threading.Event()


def slow(self, path):
    gate.wait(15)
    real(self, path)


def broken(self, path):
    gate.wait(15)
    raise OSError(28, "No space left on device")


def checks(engine):
    root = engine.rootObjects()[0]
    b = engine.rootContext().contextProperty("Backend")
    QCoreApplication.instance().setQuitOnLastWindowClosed(False)

    def run(code):
        """Something the page itself does (what a shortcut or a drop runs)."""
        expression = QQmlExpression(qmlContext(root), root, code)
        expression.evaluate()
        if expression.hasError():
            said.append("Easel.qml: " + expression.error().toString())

    def paint(c):
        layer = b.doc.layers[0]
        b._push("Paint")
        layer["image"].fill(QColor(c))
        b.doc.touch(layer)
        b._refresh()

    def colour(name):
        return ez.Document.load_easel(f"{home}/{name}").layers[0]["image"].pixelColor(5, 5).name()

    def drop(name):
        run(f"openDropped(['{home}/{name}'])")

    def hold(how=slow):
        gate.clear()
        ez.Document.save_easel = how

    check("the picture is open", b.docName == "a.easel" and not b.dirty, b.docName)
    paint("#ff0000")
    hold()
    run("save(null)")
    settle()
    check("while it's being saved the window says so, and no sheet opens", b.saving and any("a.easel  saving…" in w for w in words(root.contentItem())) and root.property("sheet") == "",
          words(root.contentItem())[:12])
    drop("b.easel")
    settle()
    check("another picture dropped on it meanwhile waits for the save", b.docName == "a.easel" and root.property("sheet") == "")
    gate.set()
    check("…and opens once it's saved", until(lambda: b.docName == "b.easel") and colour("a.easel") == "#ff0000")

    paint("#00ff00")
    hold(broken)
    run("save(null)")
    run("Qt.callLater(close)")          # (from the window's own loop, as its close button does)
    settle()
    check("closing the window during a save: it stays until it's done", root.isVisible() and b.saving)
    gate.set()
    until(lambda: not b.saving)
    settle()
    check("the save failed: the window and the picture stay, unsaved", root.isVisible() and b.docName == "b.easel" and b.dirty and colour("b.easel") == "#ffffff")

    drop("a.easel")
    settle()
    check("unsaved changes: asked before another opens", root.property("sheet") == "discard" and b.docName == "b.easel")
    hold()
    first = button(root.contentItem(), "Save First")
    check("Save First is there", first is not None)
    first.clicked.emit()
    settle()
    check("Save First: nothing is replaced until it's saved", b.docName == "b.easel" and b.saving and root.property("sheet") == "")
    paint("#0000ff")
    gate.set()
    until(lambda: not b.saving)
    settle()
    check("changed again while it was saved: asked again, not lost", b.docName == "b.easel" and b.dirty and root.property("sheet") == "discard" and colour("b.easel") == "#00ff00")
    ez.Document.save_easel = real
    button(root.contentItem(), "Save First").clicked.emit()
    check("Save First again: saved, then the other opens", until(lambda: b.docName == "a.easel") and colour("b.easel") == "#0000ff")

    paint("#123456")
    run("Qt.callLater(close)")
    settle()
    check("closing the window with unsaved changes asks", root.isVisible() and root.property("sheet") == "discard")
    root.setProperty("sheet", "")
    hold()
    run("save(null)")
    run("Qt.callLater(close)")
    settle()
    check("closing during a save: still open…", root.isVisible())
    gate.set()
    check("…and it closes by itself once saved", until(lambda: not root.isVisible()) and colour("a.easel") == "#123456")
    check("no QML complaints", not said, said[:5])
    finished.append(True)
    QCoreApplication.quit()


def go(engine):
    try:
        checks(engine)
    except Exception:
        traceback.print_exc()
        QCoreApplication.quit()


class Engine(ha.QQmlApplicationEngine):
    def load(self, *a):
        super().load(*a)
        QTimer.singleShot(800, lambda: go(self))


first = QObject()                             # (Qt takes the thread that makes its first object for the main one: not a packing thread)
for name in ("a", "b"):
    ez.Document(120, 80).save_easel(f"{home}/{name}.easel")
ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", "easel", f"{home}/a.easel"]
faulthandler.dump_traceback_later(90, exit=True)
try:
    ha.main()
except SystemExit:
    pass
print(f"\n{good} passed, {bad} failed", flush=True)
os._exit(0 if finished and not bad else 1)
