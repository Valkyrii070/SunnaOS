"""Easel: a picture dropped on its window becomes a layer, in one step of Undo, and a document of Easel's own kinds opens
as before, with unsaved changes asked about first. Damaged and hostile files change nothing. The whole picture is dragged
out as a PNG by its Drag button, or copied. What's dropped is handed to the page as GlassWindow does, and with no screen a
drag ends as soon as it begins: a real drag between two apps isn't proved here.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/easel_drop_test.py .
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
home = Path(tempfile.mkdtemp(prefix="easel-drop-"))
os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "config"), XDG_CACHE_HOME=str(home / "cache"), XDG_DATA_HOME=str(home / "data"),
                  XDG_RUNTIME_DIR=str(home), QT_QPA_PLATFORM="offscreen", DBUS_SESSION_BUS_ADDRESS=f"unix:path={home}/none")
ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
sys.path[:0] = [ROOT + "/apps", ROOT + "/shell"]
from PySide6.QtCore import QCoreApplication, QEvent, QMimeData, QPoint, QPointF, Qt, QTimer, QUrl, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QColor, QColorSpace, QGuiApplication, QImage, QMouseEvent  # noqa: E402
from PySide6.QtQml import QQmlExpression, qmlContext  # noqa: E402
import huginn_app as ha  # noqa: E402
import huginn_easel as ez  # noqa: E402

failures, complaints, finished = [], [], []
qInstallMessageHandler(lambda _kind, _where, said: complaints.append(said) if "Easel.qml" in said or "GlassWindow.qml" in said else None)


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
    b.said.connect(lambda words, bad: said.append((words, bad)))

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
        until(lambda: not b.busy)
        return words

    def layers():
        return [layer["name"] for layer in b.doc.layers]

    def middle():
        return b.doc.flattened().pixelColor(b.docW // 2, b.docH // 2).name()

    picture("red.png", "#ff0000")
    picture("blue.png", "#0000ff")
    (home / "damaged.png").write_bytes((home / "red.png").read_bytes()[:60])
    os.mkfifo(home / "pipe.png")
    (home / "peeks.svg").write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"><image href="{home}/red.png" width="9" height="9"/></svg>')
    check("the picture is open", b.hasDoc and b.docName == "work.easel" and not b.dirty, b.docName)
    start, steps = layers(), len(b._undo)

    words = drop("red.png")
    check("a picture over the window: it says it will be a layer", words == "Drop to add as a layer", words)
    check("dropped: it's a layer of the picture that's open", layers() == [*start, "red"] and b.docName == "work.easel" and middle() == "#ff0000", (layers(), middle(), said))
    check("…which is now unsaved", b.dirty)
    check("…as a smart object, so it can be made bigger again", b.doc.layers[-1]["kind"] == "smart")
    b.undo()
    check("one Undo takes it back", layers() == start and len(b._undo) == steps and not b.dirty, layers())

    words = drop("red.png", "blue.png")
    check("two at once: two layers", words == "Drop to add as layers" and layers() == [*start, "red", "blue"], (words, layers()))
    b.undo()
    check("…and still one Undo", layers() == start, layers())

    for bad in ("damaged.png", "pipe.png", "peeks.svg", "not there.png"):
        said.clear()
        steps = len(b._undo)
        drop(bad)
        check(f"{bad}: says so, and changes nothing", layers() == start and len(b._undo) == steps and not b.dirty and len(said) == 1 and said[0][1] and bad in said[0][0], said)
    said.clear()
    drop("damaged.png", "red.png")
    check("a damaged one among good ones: the good one is added, the other said", layers() == [*start, "red"] and "damaged.png" in said[0][0], (layers(), said))
    b.undo()

    # colours: a Display P3 picture joins an sRGB one, and looks the same there
    wide = picture("wide.png", "#c83c28")
    wide.setColorSpace(QColorSpace(QColorSpace.NamedColorSpace.DisplayP3))
    wide.save(str(home / "wide.png"))
    drop("wide.png")
    red = QColor(middle()).red()
    check("a picture with its own colours is turned into the document's", red > 0xc8 + 5, middle())
    b.undo()

    files = QMimeData()
    files.setUrls([QUrl.fromLocalFile(str(home / "blue.png"))])
    QGuiApplication.clipboard().setMimeData(files)
    b.paste()
    until(lambda: not b.busy)
    check("without a mouse: a file copied in Files is pasted as a layer", layers() == [*start, "blue"], layers())

    words = drop("other.easel")
    check("Easel's own document still opens, and says so", words == "", words)
    check("…but unsaved changes are asked about first", root.property("sheet") == "discard" and b.docName == "work.easel" and layers() == [*start, "blue"], root.property("sheet"))
    run('sheet = ""')
    b.undo()
    drop("other.easel")
    check("with nothing unsaved it opens at once", b.docName == "other.easel", b.docName)

    # out again: the whole picture, by its button
    drop("red.png")
    work, offered = run("dragger"), []
    work.draggingChanged.connect(lambda: run("dragger.dragging") and offered.append(
        (run('dragger.Drag.mimeData["text/uri-list"]'), run("dragger.Drag.supportedActions === Qt.CopyAction"), run("dropOpens"))))

    def handle_at(item):
        """The middle of the Drag button, in the window."""
        if item.property("tile") is not None and item.metaObject().indexOfSignal("clicked()") >= 0 and item.property("visible"):
            return item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
        return next((at for at in map(handle_at, item.childItems()) if at is not None), None)

    def pointer(kind, at):
        """Posted, so it arrives by the event loop as a person's does. (QTest's own calls keep Python to themselves, and the
        layers' small pictures, which are made in Python on another thread, would be waited for for ever.)"""
        left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
        QCoreApplication.postEvent(root, QMouseEvent(kind, QPointF(at), QPointF(at), none if kind == QEvent.Type.MouseMove else left,
                                                     none if kind == QEvent.Type.MouseButtonRelease else left, Qt.KeyboardModifier.NoModifier))
        until(lambda: False, 0.02)

    def pull():
        offered.clear()
        at = handle_at(root.contentItem())
        pointer(QEvent.Type.MouseButtonPress, at)
        for k in range(1, 6):
            pointer(QEvent.Type.MouseMove, at + QPoint(0, 6 * k))
        until(lambda: offered, 8)
        pointer(QEvent.Type.MouseButtonRelease, at + QPoint(0, 30))
        until(lambda: False, 0.1)
        return QUrl(offered[0][0].strip()).toLocalFile() if len(offered) == 1 else ""
    before = layers()
    first = pull()
    out = QImage(first)
    check("dragged out by its button: a PNG of the whole picture, only to copy", Path(first).name == "other.png" and (out.width(), out.height()) == (60, 60)
          and out.pixelColor(30, 30).name() == "#ff0000" and out.pixelColor(2, 2).name() == "#ffffff" and offered[0][1], (first, offered))
    check("…which changes nothing here, and can't be dropped back on itself", layers() == before and offered and offered[0][2] is False, offered)
    check("dragged again unchanged: the same file", pull() == first)
    b.undo()
    second = pull()
    check("changed since: a new one, as it is now", second != first and QImage(second).pixelColor(30, 30).name() == "#ffffff", second)
    QGuiApplication.clipboard().setText("before")
    engine.rootContext().contextProperty("AppMenu").trigger("short:Ctrl+Alt+C")      # (sets that key's Shortcut off; QTest's keys: see pointer)
    until(lambda: not QGuiApplication.clipboard().image().isNull())
    check("without a mouse: Ctrl+Alt+C copies all of it", QGuiApplication.clipboard().image().width() == 60)

    b.closeDoc()
    said.clear()
    drop("peeks.svg")
    check("with nothing open, a drawing that shows another file isn't opened", not b.hasDoc and "peeks.svg" in said[0][0], said)
    words = drop("red.png")
    check("…and a picture opens as one of its own", words == "" and b.hasDoc and (b.docW, b.docH) == (40, 40), (words, b.hasDoc))
    check("no QML complaints", not complaints, complaints[:5])
    finished.append(True)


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


for name, side in (("work.easel", 100), ("other.easel", 60)):
    ez.Document(side, side, "#FFFFFF").save_easel(str(home / name))
ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", "easel", str(home / "work.easel")]
ha.main()
