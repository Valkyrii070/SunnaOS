"""Clips' "Edit in Easel" and "Edit in Tempo", in its window: a picture goes to Easel as a copy with its layers, a sound to
Tempo as a WAV. Each save there is in the film in one step of Undo, and nothing is mixed up when the film is undone, another
project opened, or Clips closed meanwhile. Easel's and Tempo's own code opens and saves the copy, but their window and process
are a stand-in. (What goes wrong between the two: handoff_test.py.)

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/clips_edit_in_ui.py .
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("run this as an ordinary user")
home = Path(tempfile.mkdtemp(prefix="clips-edit-"))
os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "config"), XDG_CACHE_HOME=str(home / "cache"), XDG_DATA_HOME=str(home / "data"),
                  XDG_RUNTIME_DIR=str(home), QT_QPA_PLATFORM="offscreen", DBUS_SESSION_BUS_ADDRESS=f"unix:path={home}/none")
ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
sys.path[:0] = [ROOT + "/apps", ROOT + "/shell"]
from PySide6.QtCore import QCoreApplication, QMetaObject, QObject, QTimer, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtQml import QQmlExpression, qmlContext  # noqa: E402
import huginn_app as ha  # noqa: E402
import huginn_clips as hc  # noqa: E402
import huginn_easel as ez  # noqa: E402
import huginn_easel_ui as eu  # noqa: E402
import huginn_handoff as hh  # noqa: E402
import huginn_tempo_edit as te  # noqa: E402

failures, complaints, finished, started = [], [], [], []
qInstallMessageHandler(lambda _kind, _where, said: complaints.append(said) if ".qml" in said and "propertyCache" not in said else None)


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"   {extra}"), flush=True)
    if not cond:
        failures.append(name)


def until(test, seconds=20.0):
    end = time.monotonic() + seconds
    while not test() and time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.005)
    return bool(test())


class Other:
    """The other app's process: a real one that does nothing."""
    def __init__(self, words):
        self.words, self.file = words, words[-1]
        self.process = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.readline()"], stdin=subprocess.PIPE, text=True)
        self.pid, self.poll = self.process.pid, self.process.poll
        started.append(self)

    def close(self):
        self.process.communicate("\n")


hh._start = Other
hh.LOOK_EVERY = 40                                                # ms (a second in the app)


def picture(name, colour):
    img = QImage(64, 48, QImage.Format.Format_RGB32)
    img.fill(QColor(colour))
    img.save(str(home / name))
    return str(home / name)


def paint(easel, colour):
    """Paint a layer over everything in Easel, and press Save."""
    layer = ez.new_layer("pixel", colour, easel.doc.w, easel.doc.h)
    layer["image"].fill(QColor(colour))
    easel.doc.layers.append(layer)
    kept = easel.save()                                           # False: it would have asked where
    easel._wait_saves()
    return kept


def checks(engine):
    root = engine.rootObjects()[0]
    b = engine.rootContext().contextProperty("Backend")
    QCoreApplication.instance().setQuitOnLastWindowClosed(False)
    said = []
    b.said.connect(lambda words, _bad: said.append(words))

    def run(code):
        expression = QQmlExpression(qmlContext(root), root, code)
        answer = expression.evaluate()[0]
        if expression.hasError():
            complaints.append(expression.error().toString())
        return answer

    def shows(media_id):
        """The colour of the picture a library item has now."""
        return QImage(next(m["path"] for m in b._root["media"] if m["id"] == media_id)).pixelColor(5, 5).name()

    def edit(media_id):
        n = len(started)
        run(f'libPick = "{media_id}"; editElsewhere(libPick)')
        until(lambda: len(started) > n)
        return eu.Easel(False, started[-1].file)

    red = picture("Red.png", "#ff0000")
    before = Path(red).read_bytes()
    b.importFiles([red, picture("Blue.png", "#0000ff")])
    until(lambda: len(b._root["media"]) == 2)
    first, second = (m["id"] for m in b._root["media"])
    b.place(first, "", -1)
    button = root.findChild(QObject, "editInBtn")
    run(f'libPick = ""; Backend.pick("{b._p["clips"][0]["id"]}", false)')
    check("a picture picked on the timeline: the button is there", button.property("visible") and button.property("text") == "Edit in Easel", button.property("text"))
    run(f'libPick = "{first}"')
    check("…and in the library", root.findChild(QObject, "editLibBtn").property("visible"))

    run(f'libPick = "{second}"')                                  # (another one picked in the library: not that one)
    QMetaObject.invokeMethod(button, "clicked")
    until(lambda: started)
    easel = eu.Easel(False, started[-1].file)
    check("the timeline's button opens the picture picked there", Path(started[-1].file).name == "Red.easel", started[-1].file)
    check("Easel opens a copy", easel.doc is not None and easel.doc.path == started[-1].file and started[-1].file != red, started[-1].file)
    check("…and Clips knows it's open there", next(m["editing"] for m in b.media if m["id"] == first) == "Easel")
    thumb = until(lambda: b._thumbs.get(first)) and b._thumbs[first]
    steps = len(b._undo)
    check("Save in Easel doesn't ask where", paint(easel, "#00ff00"))
    until(lambda: shows(first) == "#00ff00")
    check("…and the film shows the new picture, in one step of Undo", shows(first) == "#00ff00" and len(b._undo) == steps + 1, shows(first))
    check("…and says so", any("is now as you saved it in Easel" in s for s in said), said)
    check("…with its small picture made again", until(lambda: b._thumbs.get(first) and b._thumbs[first] != thumb), b._thumbs.get(first))
    check("…and the original file is as it was", Path(red).read_bytes() == before)
    b.undo()
    check("Undo brings the old one back, and its small picture", shows(first) == "#ff0000" and until(lambda: b._thumbs.get(first) == thumb), shows(first))
    paint(easel, "#ffff00")
    until(lambda: shows(first) == "#ffff00")
    check("saved again after Undo: the newest comes", shows(first) == "#ffff00", shows(first))
    started[-1].close()
    until(lambda: not b._handoff.editing(first, b._root["media"][0]["path"]))
    easel = edit(first)
    check("edited again: its layers are still there", len(easel.doc.layers) == 3, [layer["name"] for layer in easel.doc.layers])

    b.startOver()                                                 # (a new film: its first picture gets the same id)
    b.importFiles([picture("Grey.png", "#808080")])
    until(lambda: len(b._root["media"]) == 1)
    said.clear()
    check("(the new film's picture has the old one's id)", b._root["media"][0]["id"] == first)
    paint(easel, "#ffffff")
    until(lambda: said)
    check("a picture with the same id isn't taken for the one being edited", shows(first) == "#808080" and any("isn't in this film any more" in s for s in said), (shows(first), said))
    b.undo()
    b.undo()
    paint(easel, "#123456")
    until(lambda: shows(first) == "#123456")
    check("…and when that film is back, what's saved comes again", shows(first) == "#123456", shows(first))

    was = b.projectPath
    copy = b.duplicateProject(was)
    check("a copy of the project doesn't have the edit", copy and not (Path(copy) / hh.LIST).exists() and (Path(was) / hh.LIST).exists())
    b.newProject("Another", "")
    paint(easel, "#654321")
    until(lambda: False, 0.5)
    check("with another project open, nothing comes into that one", not b._root["media"], b._root["media"])
    b.openProject(was)
    until(lambda: shows(first) == "#654321")
    check("opened again: what was saved meanwhile comes", shows(first) == "#654321", shows(first))
    saved = json.loads((Path(was) / "project.json").read_text())["media"]
    check("…and is saved with the project", next(m["path"] for m in saved if m["id"] == first) == b._root["media"][0]["path"])
    check("the other picture was never touched", shows(second) == "#0000ff")

    b.newProject("With sound", "")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=440:duration=2", str(home / "Song.mp3")], check=True)
    before = (home / "Song.mp3").read_bytes()
    b.importFiles([str(home / "Song.mp3")])
    until(lambda: b._root["media"])
    sound = b._root["media"][0]
    b.place(sound["id"], "", -1)
    run(f'libPick = ""; Backend.pick("{b._p["clips"][0]["id"]}", false)')
    n, long, reach = len(started), sound["duration"], b._p["clips"][0]["out"]
    check("a sound picked on the timeline: Edit in Tempo", button.property("visible") and button.property("text") == "Edit in Tempo", button.property("text"))
    QMetaObject.invokeMethod(button, "clicked")
    until(lambda: len(started) > n)
    doc = te.Doc.open(started[-1].file)
    said.clear()
    te.write_clip(doc.path, doc.clip, doc.info["kind"], doc.info["rate"], doc.info["bits"], doc.channels, 0, doc.clip.length // 2)
    until(lambda: said)
    now = b._root["media"][0]
    check("saved in Tempo, half as long: the film has the new sound", now["path"].endswith("Song (edited).wav") and now["kind"] == "audio", (now, said))
    check("…made up with silence, so nothing on the timeline moves", abs(now["duration"] - long) < 0.02 and b._p["clips"][0]["out"] == reach, (now["duration"], long))
    check("…and the original is as it was", (home / "Song.mp3").read_bytes() == before)
    b.undo()
    check("…and one Undo brings it back", b._root["media"][0]["path"] == str(home / "Song.mp3"))
    b.openProject(was)

    run('libPick = ""; Backend.pick("", false)')
    n = len(started)
    run('editElsewhere("")')
    check("with nothing picked nothing is opened", len(started) == n)
    os.remove(b._root["media"][1]["path"])
    said.clear()
    b.editElsewhere(second)
    check("a missing picture: it's said", said and "missing" in said[0], said)
    check("no QML complaints", not complaints, complaints[:5])
    finished.append(True)


def go(engine):
    try:
        checks(engine)
    except Exception:
        traceback.print_exc()
    for other in started:
        if other.poll() is None:
            other.close()
    print(f"\n{'all fine' if finished and not failures else f'failed: {failures}'}", flush=True)
    os._exit(0 if finished and not failures else 1)


class Engine(ha.QQmlApplicationEngine):
    def load(self, *page):
        super().load(*page)
        QTimer.singleShot(800, lambda: go(self))


assert home in hc.STORE.parents                                   # (never the real one's)
ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", "clips"]
ha.main()
