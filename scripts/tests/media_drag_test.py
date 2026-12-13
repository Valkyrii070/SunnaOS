"""Clips and Tempo hand things to other apps: a file of Clips' library pulled out of its window, and Tempo's song or one of its
regions dragged by its button, as a WAV. Ctrl+C copies the same. A pull that stays in Clips' window still goes to the
timeline. With no screen a drag ends as soon as it begins: what it offers is checked, and dropping it on another app isn't.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/media_drag_test.py .
"""
import os
import subprocess
import sys
import tempfile
import time
import traceback
import wave
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("run this as an ordinary user")
home = Path(tempfile.mkdtemp(prefix="media-drag-"))
os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "config"), XDG_CACHE_HOME=str(home / "cache"), XDG_DATA_HOME=str(home / "data"),
                  XDG_RUNTIME_DIR=str(home), QT_QPA_PLATFORM="offscreen", DBUS_SESSION_BUS_ADDRESS=f"unix:path={home}/none")
ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
sys.path[:0] = [ROOT + "/apps", ROOT + "/shell"]
from PySide6.QtCore import QCoreApplication, QPoint, QPointF, Qt, QTimer, QUrl, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage  # noqa: E402
from PySide6.QtQml import QQmlExpression, qmlContext  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
import huginn_app as ha  # noqa: E402

APP = sys.argv[2] if len(sys.argv) > 2 else ""                     # (each app runs in a process of its own)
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


def named(item, name):
    if item.objectName() == name:
        return item
    return next((n for n in (named(k, name) for k in item.childItems()) if n is not None), None)


class Window:
    """The app's window, with what its drags offer."""

    def __init__(self, engine):
        self.root, self.offered, self.said = engine.rootObjects()[0], [], []
        self.b = engine.rootContext().contextProperty("Backend")
        self.b.said.connect(lambda words, bad: self.said.append((words, bad)))
        self.run("dragger").draggingChanged.connect(self._began)

    def run(self, code):
        expression = QQmlExpression(qmlContext(self.root), self.root, code)
        answer = expression.evaluate()[0]
        if expression.hasError():
            complaints.append(expression.error().toString())
        return answer

    def _began(self):
        if self.run("dragger.dragging"):
            self.offered.append((self.run('dragger.Drag.mimeData["text/uri-list"]'), self.run("dragger.Drag.supportedActions === Qt.CopyAction")))

    def pull(self, start, *places, wait=20):
        """Press at `start`, go through `places`, let go at the last; the file that was offered, or ""."""
        self.offered.clear()
        QTest.mousePress(self.root, LEFT, PLAIN, start)
        for place in places:
            QTest.mouseMove(self.root, place, 10)
        until(lambda: self.offered, wait)
        QTest.mouseRelease(self.root, LEFT, PLAIN, places[-1])
        until(lambda: False, 0.1)
        return QUrl(self.offered[0][0].strip()).toLocalFile() if len(self.offered) == 1 and self.offered[0][1] else ""

    def middle(self, item):
        return item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()


def pasted():
    urls = QGuiApplication.clipboard().mimeData().urls()
    return urls[0].toLocalFile() if urls else ""


def clips_checks(engine):
    w = Window(engine)
    b = w.b
    mine = str(home / "Pictures/mine.png")
    b.importFiles([mine])
    until(lambda: len(b._p["media"]) == 1, 20)
    grid = named(w.root.contentItem(), "mediaGrid")
    until(lambda: w.run("mediaGrid.itemAtIndex(0) !== null"))
    until(lambda: False, 0.5)
    at = grid.mapToScene(QPointF(60, 40)).toPoint()

    over = w.middle(named(w.root.contentItem(), "lanes") or w.run("lanes"))
    check("Clips: pulled over the timeline it goes in there, and isn't a drag to another app", w.pull(at, at + QPoint(20, 0), over, wait=0.3) == "" and len(b._p["clips"]) == 1, len(b._p["clips"]))
    check("…pulled out of the window: the file itself, only to copy", w.pull(at, at + QPoint(20, 0), QPoint(-30, at.y())) == mine, (w.offered, w.said))
    check("…which goes nowhere in the project", len(b._p["clips"]) == 1 and w.run("dragMedia") is None and os.path.isfile(mine))
    check("…and once more", w.pull(at, at + QPoint(20, 0), QPoint(-30, at.y())) == mine, w.offered)
    QGuiApplication.clipboard().setText("before")
    QTest.keyClick(w.root, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    check("without a mouse: Ctrl+C copies the file that's picked", until(lambda: pasted() == mine), (pasted(), w.said))
    os.remove(mine)
    w.said.clear()
    b.copyMedia(b._p["media"][0]["id"])
    check("a file that has gone missing: says so", w.said and w.said[0][1] and "missing" in w.said[0][0], w.said)
    check("…and can't be dragged", w.pull(at, at + QPoint(20, 0), QPoint(-30, at.y()), wait=0.5) == "")


def seconds(path):
    with wave.open(path) as sound:
        return sound.getnframes() / sound.getframerate()


def loudest(path):
    with wave.open(path) as sound:
        return max(sound.readframes(sound.getnframes()))


def tempo_checks(engine):
    w = Window(engine)
    b = w.b
    b.newProject(b.templates()[0]["id"], "Night/ride")
    w.run('sheet = ""')
    for name in ("one", "two"):
        with wave.open(str(home / f"{name}.wav"), "wb") as sound:
            sound.setnchannels(1)
            sound.setsampwidth(2)
            sound.setframerate(48000)
            sound.writeframes(bytes(range(0, 120)) * 800 * (1 if name == "one" else 2))
        b.importFiles([QUrl.fromLocalFile(str(home / f"{name}.wav"))])
    until(lambda: len(b._p["regions"]) >= 2, 20)
    until(lambda: False, 0.5)
    shelf = str(home / "cache/huginn/drag")
    up = [QPoint(0, 8), QPoint(0, 16), QPoint(0, 30)]

    def drag(name):
        at = w.middle(named(w.root.contentItem(), name))
        return w.pull(at, *[at + d for d in up], wait=60)
    song = drag("dragSong")
    check("Tempo: the song by its button: a WAV on the shelf, only to copy", song.startswith(shelf) and song.endswith(".wav") and Path(song).parent.parent == Path(shelf), (song, w.offered, w.said))
    check("…with the song in it", seconds(song) > 1 and loudest(song) > 0)
    check("…and nothing is left in Music", not list(home.glob("Music/Tempo Exports/*")))
    check("dragged again unchanged: the same file", drag("dragSong") == song)

    region = b._p["regions"][-1]
    b.moveRegion(region["id"], region["track"], 16.0)
    b.selectRegion(region["id"])
    until(lambda: False, 0.3)
    one = drag("dragRegion")
    check("a region by its button: its own sound, from where it starts", one.startswith(shelf) and one != song and seconds(one) < seconds(drag("dragSong")) - 2 and loudest(one) > 0, (one, w.said))
    QGuiApplication.clipboard().setText("before")
    b.copySound("")
    check("without a mouse: it's copied, to paste as a file", until(lambda: pasted().startswith(shelf), 60) and seconds(pasted()) > 1, (pasted(), w.said))
    b._p["regions"] = []
    w.said.clear()
    b.copySound("")
    check("nothing in the song yet: says so", any(bad for _words, bad in w.said), w.said)


def go(engine):
    try:
        (clips_checks if APP == "clips" else tempo_checks)(engine)
        check(f"{APP}: no QML complaints", not complaints, complaints[:5])
        finished.append(True)
    except Exception:
        traceback.print_exc()
    sys.stdout.flush()
    os._exit(0 if finished and not failures else 1)


class Engine(ha.QQmlApplicationEngine):
    def load(self, *page):
        super().load(*page)
        QTimer.singleShot(1500, lambda: go(self))


if not APP:
    bad = [app for app in ("clips", "tempo") if subprocess.run([sys.executable, __file__, ROOT, app], timeout=280).returncode]
    print(f"\n{'all fine' if not bad else f'failed: {bad}'}", flush=True)
    sys.exit(1 if bad else 0)
for folder in ("Pictures", "Music", "Videos"):
    (home / folder).mkdir()
sample = QImage(320, 180, QImage.Format.Format_RGB32)
sample.fill(QColor("#3377aa"))
sample.save(str(home / "Pictures/mine.png"))
ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", APP]
ha.main()
