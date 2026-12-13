"""Photos: a picture dragged off the wall, or off the open picture, goes out as its own file and only to be copied; a
click still opens it; and Copy does the same from the keyboard. With no screen a drag ends as soon as it begins: what
it offers is checked, and dropping it on another app isn't.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/photos_drag_test.py .
"""
import os
import sys
import tempfile
import time
import traceback
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("run this as an ordinary user")
home = Path(tempfile.mkdtemp(prefix="photos-drag-"))
os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "config"), XDG_CACHE_HOME=str(home / "cache"), XDG_DATA_HOME=str(home / "data"),
                  XDG_RUNTIME_DIR=str(home), QT_QPA_PLATFORM="offscreen", DBUS_SESSION_BUS_ADDRESS=f"unix:path={home}/none")
ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
sys.path[:0] = [ROOT + "/apps", ROOT + "/shell"]
from PySide6.QtCore import QCoreApplication, QPoint, Qt, QTimer, QUrl, qInstallMessageHandler  # noqa: E402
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

    def pull(at):
        offered.clear()
        QTest.mousePress(root, LEFT, PLAIN, at)
        for k in range(1, 6):
            QTest.mouseMove(root, at + QPoint(5 * k, 4 * k), 5)
        until(lambda: offered, 3)
        QTest.mouseRelease(root, LEFT, PLAIN, at + QPoint(25, 20))
        until(lambda: False, 0.1)

    until(lambda: len(b._items) == 2)
    first = b._items[0]["path"]
    expected = [(QUrl.fromLocalFile(first).toString(QUrl.ComponentFormattingOption.FullyEncoded) + "\r\n", True)]
    on_the_wall = QPoint(80, 120)
    pull(on_the_wall)
    check("a picture dragged off the wall goes out as its own file, only to copy", offered == expected, offered)
    check("…and isn't opened by that", root.property("viewing") == -1)
    check("…and is still where it was", os.path.isfile(first))
    QTest.mouseClick(root, LEFT, PLAIN, on_the_wall)
    check("a click still opens it", until(lambda: run("viewer.p") == 1) and root.property("viewing") == 0, run("viewer.p"))
    until(lambda: run("big.paintedWidth") > 0)
    middle = QPoint(root.width() // 2, root.height() // 2 + 29)
    pull(middle)
    check("the open picture can be dragged too", offered == expected, offered)
    pull(QPoint(root.width() // 2 - run("big.paintedWidth") / 2 - 12, middle.y()))
    check("…but not the empty room beside it", offered == [], offered)
    run("asking = pic")
    pull(middle + QPoint(0, 150))
    check("…nor through a question that's over it", offered == [], offered)
    run("asking = null")

    run("viewing = -1")
    run("photoKeys.forceActiveFocus()")
    QTest.keyClick(root, Qt.Key.Key_Return)
    check("without a mouse: Return opens the first picture", until(lambda: root.property("viewing") == 0))
    QGuiApplication.clipboard().setText("before")
    QTest.keyClick(root, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    clipboard = QGuiApplication.clipboard().mimeData
    until(lambda: clipboard().hasUrls())
    check("…and Ctrl+C copies it: the file, and what's in it", [u.toLocalFile() for u in clipboard().urls()] == [first]
          and QGuiApplication.clipboard().image().width() == 600, clipboard().formats())
    os.remove(first)
    said = []
    b._drag_shelf.failed.connect(lambda _ticket, why: said.append(why))
    b.dragOut(99, first)
    check("a picture that has gone isn't handed over", said and not offered, said)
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


pictures = home / "Pictures"
pictures.mkdir()
for name, colour in (("Boat & sea.png", "#3377aa"), ("Hill.png", "#33aa44")):
    img = QImage(600, 400, QImage.Format.Format_RGB32)
    img.fill(QColor(colour))
    img.save(str(pictures / name))
ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", "photos", str(pictures)]
ha.main()
