"""Screenshot: the picture dragged out by its Drag button, with what's drawn on it, written off the window's thread; once
it's saved, the saved file itself. The button's click and Ctrl+C copy it. With no screen a drag ends as soon as it
begins: what it offers is checked, and dropping it on another app isn't.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/screenshot_drag_test.py .
"""
import os
import sys
import tempfile
import time
import traceback
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("run this as an ordinary user")
home = Path(tempfile.mkdtemp(prefix="screenshot-drag-"))
os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "config"), XDG_CACHE_HOME=str(home / "cache"), XDG_DATA_HOME=str(home / "data"),
                  XDG_RUNTIME_DIR=str(home), QT_QPA_PLATFORM="offscreen", DBUS_SESSION_BUS_ADDRESS=f"unix:path={home}/none")
ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
sys.path[:0] = [ROOT + "/apps", ROOT + "/shell"]
from PySide6.QtCore import QCoreApplication, QPoint, QPointF, Qt, QTimer, QUrl, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage  # noqa: E402
from PySide6.QtQml import QQmlExpression, qmlContext  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
import huginn_app as ha  # noqa: E402

failures, complaints, finished = [], [], []
qInstallMessageHandler(lambda _kind, _where, said: complaints.append(said) if ".qml" in said else None)
LEFT, PLAIN = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"   {extra}"), flush=True)
    if not cond:
        failures.append(name)


def until(test, seconds=8.0):
    end = time.monotonic() + seconds
    while not test() and time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.005)
    return bool(test())


def button(item, text):
    if item.property("visible") is False:
        return None
    if item.property("text") == text and item.metaObject().indexOfSignal("clicked()") >= 0:
        return item
    return next((b for b in (button(k, text) for k in item.childItems()) if b is not None), None)


def checks(engine):
    root = engine.rootObjects()[0]
    b = engine.rootContext().contextProperty("Backend")
    offered = []

    def run(code):
        expression = QQmlExpression(qmlContext(root), root, code)
        answer = expression.evaluate()[0]
        if expression.hasError():
            complaints.append(expression.error().toString())
        return answer

    def began():
        if run("dragger.dragging"):
            offered.append((run('dragger.Drag.mimeData["text/uri-list"]'), run("dragger.Drag.supportedActions === Qt.CopyAction")))

    run("dragger").draggingChanged.connect(began)

    def pull():
        """Drag by the button; the file that's offered."""
        offered.clear()
        handle = button(root.contentItem(), "Drag")
        at = handle.mapToScene(QPointF(handle.width() / 2, handle.height() / 2)).toPoint()
        QTest.mousePress(root, LEFT, PLAIN, at)
        for k in range(1, 6):
            QTest.mouseMove(root, at - QPoint(0, 6 * k), 5)
        until(lambda: offered, 5)
        QTest.mouseRelease(root, LEFT, PLAIN, at - QPoint(0, 30))
        until(lambda: False, 0.1)
        return QUrl(offered[0][0].strip()).toLocalFile() if len(offered) == 1 and offered[0][1] else ""

    shelf = str(home / "cache/huginn/drag")
    check("the picture is there to mark up", run("shot.sourceSize.width") == 800)
    run('marks = [{ tool: "box", ink: "#ff0000", pts: [0.25, 0.25, 0.75, 0.75] }]')
    until(lambda: False, 0.3)
    first = pull()
    dragged = QImage(first)
    check("dragged by its button: a picture on the shelf, only to copy", first.startswith(shelf) and Path(first).name.startswith("Screenshot 20"), (first, offered))
    check("…at its own size", (dragged.width(), dragged.height()) == (800, 600), dragged.size())
    edge = [dragged.pixelColor(200 + d, 300) for d in range(-3, 4)]
    check("…with what's drawn on it", any(c.red() > 200 and c.green() < 120 for c in edge), [c.name() for c in edge])
    check("…and nothing was saved in Pictures", not list(home.glob("Pictures/**/*.png")))
    check("dragged again unchanged: the same file", pull() == first)
    run("marks = []")
    until(lambda: False, 0.3)
    second = pull()
    check("drawn on since: a new one", second.startswith(shelf) and second != first, second)

    run("saveShot()")
    until(lambda: b._saved)
    check("once it's saved, the saved file itself goes out", pull() == b._saved and b._saved.startswith(str(home / "Pictures")), (offered, b._saved))
    check("…and is still there", os.path.isfile(b._saved))
    run('marks = [{ tool: "box", ink: "#00ff00", pts: [0.1, 0.1, 0.2, 0.2] }]')
    until(lambda: False, 0.3)
    check("drawn on after that: not the saved one, which hasn't got it", pull().startswith(shelf), offered)

    def copied():
        return QGuiApplication.clipboard().image().width() == 800
    QGuiApplication.clipboard().setText("before")
    QTest.keyClick(root, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    check("without a mouse: Ctrl+C copies it", until(copied))
    QGuiApplication.clipboard().setText("before")
    handle = button(root.contentItem(), "Drag")
    QTest.mouseClick(root, LEFT, PLAIN, handle.mapToScene(QPointF(handle.width() / 2, handle.height() / 2)).toPoint())
    check("…and so does a click on the Drag button", until(copied))
    check("no QML complaints", not complaints, complaints[:5])
    finished.append(True)


def go(engine):
    try:
        checks(engine)
    except Exception:
        traceback.print_exc()
    print(f"\n{'all fine' if finished and not failures else f'failed: {failures}'}", flush=True)
    os._exit(0 if finished and not failures else 1)


class Engine(ha.QQmlApplicationEngine):
    def load(self, *page):
        super().load(*page)
        QTimer.singleShot(1000, lambda: go(self))


sample = QImage(800, 600, QImage.Format.Format_RGB32)
sample.fill(QColor("#dde3ee"))
sample.save(str(home / "taken.png"))
ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", "screenshot", str(home / "taken.png")]
ha.main()
