"""Writer: a picture dropped on its window goes into the document at the cursor, in one step of Undo, and a document opens as
before. Damaged and hostile files change nothing. What's dropped is handed to the page as GlassWindow does: a real drag
between two apps isn't proved here.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/writer_drop_test.py .
"""
import base64
import json
import os
import sys
import tempfile
import time
import traceback
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("run this as an ordinary user")
home = Path(tempfile.mkdtemp(prefix="writer-drop-"))
os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "config"), XDG_CACHE_HOME=str(home / "cache"), XDG_DATA_HOME=str(home / "data"),
                  XDG_RUNTIME_DIR=str(home), QT_QPA_PLATFORM="offscreen", DBUS_SESSION_BUS_ADDRESS=f"unix:path={home}/none")
ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
sys.path[:0] = [ROOT + "/apps", ROOT + "/shell"]
from PySide6.QtCore import QCoreApplication, QTimer, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QColor, QImage, QTextCursor  # noqa: E402
from PySide6.QtQml import QQmlExpression, qmlContext  # noqa: E402
import huginn_app as ha  # noqa: E402

failures, complaints, finished = [], [], []
qInstallMessageHandler(lambda _kind, _where, said: complaints.append(said) if "Writer.qml" in said or "GlassWindow.qml" in said else None)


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
        """The pictures in the document, in order: (position, width, what it is, whole)."""
        found, at = [], 0
        for at in range(b._doc.characterCount()):
            cursor = QTextCursor(b._doc)
            cursor.setPosition(at)
            cursor.movePosition(QTextCursor.MoveOperation.NextCharacter)
            fmt = cursor.charFormat()
            if fmt.isImageFormat():
                found.append((at, fmt.toImageFormat().width(), fmt.toImageFormat().name()))
        return found

    picture("red.png", "#ff0000")
    picture("blue.png", "#0000ff")
    picture("wide.png", "#00ff00", 3000)
    (home / "damaged.png").write_bytes((home / "red.png").read_bytes()[:60])
    (home / "words.png").write_text("not a picture")
    os.mkfifo(home / "pipe.png")
    (home / "peeks.svg").write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"><image href="{home}/red.png" width="9" height="9"/></svg>')
    red = "data:image/png;base64," + base64.b64encode((home / "red.png").read_bytes()).decode()
    check("the document is open", b._doc.toPlainText() == "before after" and b.saved, b._doc.toPlainText())
    run("editor.cursorPosition = 7")

    words = drop("red.png")
    check("a picture over the window: it says where it will go", words == "Drop to put in where the cursor is", words)
    until(pictures)
    check("dropped: it's in the document at the cursor, as it was in its file", [(p[0], p[2]) for p in pictures()] == [(7, red)], (pictures(), said))
    until(lambda: "data:image/png" in document.read_text())
    check("…and the saved document holds the picture itself, not where it was", red in document.read_text() and str(home) not in document.read_text())
    b._doc.undo()
    check("one Undo takes it back", not pictures() and b._doc.toPlainText() == "before after", b._doc.toPlainText())

    drop("red.png", "blue.png", "wide.png")
    until(pictures)
    check("three at once go in, in their order", len(pictures()) == 3 and pictures()[0][2] == red, len(pictures()))
    check("…one that's too wide no wider than the text", abs(pictures()[2][1] - b.text_width()) <= 1, pictures()[2][1])
    b._doc.undo()
    check("…and still one Undo", not pictures() and b._doc.toPlainText() == "before after")

    run("editor.cursorPosition = 7")
    drop("red.png")
    run("editor.insert(0, 'typed ')")
    until(pictures)
    check("typed meanwhile: the picture still goes where the cursor was", [p[0] for p in pictures()] == [13], pictures())
    b._doc.undo()
    b._doc.undo()

    for bad in ("damaged.png", "words.png", "pipe.png", "peeks.svg", "not there.png"):
        said.clear()
        steps = b._doc.availableUndoSteps()
        drop(bad)
        until(lambda: said)
        check(f"{bad}: says so, and changes nothing", not pictures() and b._doc.availableUndoSteps() == steps and len(said) == 1 and bad in said[0], said)
    said.clear()
    drop("damaged.png", "red.png")
    until(pictures)
    check("a damaged one among good ones: the good one goes in, the other is said", len(pictures()) == 1 and "damaged.png" in said[0], said)
    b._doc.undo()
    check("the menu's way is as careful", "peeks.svg" in b.insertPicture(0, str(home / "peeks.svg")) and not pictures())
    check("…and puts one in without a mouse", b.insertPicture(0, str(home / "red.png")) == "" and len(pictures()) == 1)

    said.clear()
    words = run(f"(function () {{ dropPaths = ['{home}/red.png', '{home}/other.html']; var said = dropLabel; dropPaths = []; return said }})()")
    drop("red.png")
    drop("red.png", "other.html")
    check("a document among them opens, as before", words == "" and b.title == "other", (words, b.title))
    until(lambda: said)
    check("a picture still on its way to the last one isn't put in this one", not pictures() and b._doc.toPlainText() == "another" and "closed" in said[0], said)
    check("…and what was in the last one is kept", "data:image/png" in document.read_text())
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


document = home / "work.html"
document.write_text("<html><body><p>before after</p></body></html>")
(home / "other.html").write_text("<html><body><p>another</p></body></html>")
ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", "writer", str(document)]
ha.main()
