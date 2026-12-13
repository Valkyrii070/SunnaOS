"""The shared part of dragging between apps: DragOut.qml with its shelf (huginn_dragout), and reading what is dropped
(huginn_dropin), hostile files included. With no screen a drag ends as soon as it begins, so what's checked is when one
begins and what it offers: dropping it on another window isn't proved here.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/drag_drop_test.py .
"""
import os
import sys
import tempfile
import threading
import time
import zlib
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("run this as an ordinary user")
home = Path(tempfile.mkdtemp(prefix="drag-drop-"))
os.environ.update(HOME=str(home), XDG_CACHE_HOME=str(home / "cache"), XDG_RUNTIME_DIR=str(home), QT_QPA_PLATFORM="offscreen",
                  QT_QUICK_BACKEND="software")
ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
sys.path.insert(0, str(ROOT / "apps"))
from PySide6.QtCore import QObject, QPoint, Qt, QUrl, Slot, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine, QQmlExpression, qmlContext  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
import PySide6.QtQuick  # noqa: E402,F401 — so a window from QML is known as the kind it is
import huginn_dragout as dragout  # noqa: E402
import huginn_dropin as dropin  # noqa: E402

failures = []
complaints = []
qInstallMessageHandler(lambda _kind, _where, said: complaints.append(said))
app = QGuiApplication(sys.argv[:1])


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"   {extra}"), flush=True)
    if not cond:
        failures.append(name)


def until(test, seconds=10.0):
    end = time.monotonic() + seconds
    while not test() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)
    return bool(test())


def file_url(path):
    return dragout.file_url(str(path))


def refused(path):
    """Why a dropped picture isn't taken ("" if it is)."""
    began = time.monotonic()
    try:
        dropin.read_picture(str(path))
    except dropin.Refused as err:
        why = str(err)
        return why if time.monotonic() - began < 5 else f"refused, but it took too long: {why}"
    return ""


# ================================================================ what is dropped
pics = home / "pics"
pics.mkdir()
photo = QImage(400, 300, QImage.Format.Format_RGB32)
for y in range(300):
    for x in range(0, 400, 4):
        photo.fill(QColor("#3377AA")) if (x, y) == (0, 0) else photo.setPixelColor(x, y, QColor((x * 7) % 256, (y * 5) % 256, 90))
for ending in ("png", "jpg", "bmp", "webp"):
    photo.save(str(pics / f"ok.{ending}"))
    got = dropin.read_picture(str(pics / f"ok.{ending}"))
    check(f"a {ending} is read", (got.image.width(), got.image.height(), got.name) == (400, 300, "ok"), got[:2])

png, jpg = (pics / "ok.png").read_bytes(), (pics / "ok.jpg").read_bytes()
(pics / "half.png").write_bytes(png[:len(png) // 2])
(pics / "half.jpg").write_bytes(jpg[:len(jpg) // 2])
(pics / "words.png").write_text("not a picture at all")
(pics / "empty.png").write_bytes(b"")
header = b"IHDR" + (15000).to_bytes(4, "big") * 2 + png[24:29]     # (a picture that says it's 225 megapixels, in a few bytes)
(pics / "bomb.png").write_bytes(png[:12] + header + zlib.crc32(header).to_bytes(4, "big") + png[33:])
(pics / "jpg called.png").write_bytes(jpg)
(pics / "preview.jpg").write_bytes(jpg[:2] + b"\xff\xe1" + (2 + 4).to_bytes(2, "big") + b"\xff\xd8\xff\xd9" + jpg[2:len(jpg) // 2])
for name in ("half.png", "half.jpg", "words.png", "empty.png", "bomb.png", "preview.jpg"):
    check(f"{name}: refused, saying which file", name in refused(pics / name), refused(pics / name))
check("a small file that says it's an enormous picture is refused for that", "megapixels" in refused(pics / "bomb.png"), refused(pics / "bomb.png"))
check("a picture with another kind's ending is read for what it is", refused(pics / "jpg called.png") == "")

(pics / "<img src=x>.png").write_bytes(b"no")
check("a name that would be read as HTML isn't", "<" not in refused(pics / "<img src=x>.png"), refused(pics / "<img src=x>.png"))

os.mkfifo(pics / "pipe.png")
(pics / "folder.png").mkdir()
(pics / "to a pipe.png").symlink_to(pics / "pipe.png")
(pics / "to zero.png").symlink_to("/dev/zero")
for odd in (pics / "pipe.png", pics / "folder.png", pics / "to a pipe.png", pics / "to zero.png", "/dev/zero", "/proc/self/environ",
            pics / "nothing here.png", "https://example.org/a.png", "a.png", "/tmp/a\0.png"):
    check(f"{str(odd)[-24:]!r}: refused, and at once", bool(refused(odd)) and "too long" not in refused(odd), refused(odd))
with open(pics / "huge.png", "wb") as f:
    f.truncate(dropin.MOST_PICTURE_BYTES + 1)
check("a huge file is refused before it's read", "too big" in refused(pics / "huge.png"), refused(pics / "huge.png"))

SVG = '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="50" height="50">{}</svg>'
bomb = '<defs><g id="a0"><rect width="9" height="9"/></g>' + "".join(
    f'<g id="a{k}">' + f'<use xlink:href="#a{k - 1}"/>' * 10 + "</g>" for k in range(1, 12)) + '</defs><use xlink:href="#a11"/>'
drawings = {"shows a file of mine": SVG.format(f'<image xlink:href="{pics}/ok.png" width="50" height="50"/>'),
            "shows one by its address": SVG.format(f'<image href="file://{pics}/ok.png" width="50" height="50"/>'),
            "opens a pipe": SVG.format(f'<image href="{pics}/pipe.png" width="50" height="50"/>'),
            "never ends": SVG.format(bomb),
            "uses itself": SVG.format('<g id="a"><use href="#a"/></g>'),
            "hides it in an entity": f'<!DOCTYPE svg [<!ENTITY x "{pics}/ok.png">]>' + SVG.format('<image href="&x;" width="9" height="9"/>'),
            "hides it in an encoding": '<?xml version="1.0" encoding="cp037"?>' + SVG.format(""),
            "is broken": SVG.format("<g>")}
for what, text in drawings.items():
    (pics / "drawing.svg").write_text(text)
    check(f"a drawing that {what}: refused", "drawing.svg" in refused(pics / "drawing.svg") and "too long" not in refused(pics / "drawing.svg"))
(pics / "wide.svg").write_bytes(SVG.format("<rect width='50' height='50' fill='#FF0000'/>").encode("utf-16"))
check("a drawing in UTF-16: refused", bool(refused(pics / "wide.svg")))
(pics / "good.svg").write_text(SVG.format('<defs><g id="dot"><circle cx="25" cy="25" r="20" fill="#FF0000"/></g></defs><use xlink:href="#dot"/>'))
drawn = dropin.read_picture(str(pics / "good.svg")).image
check("an honest drawing is drawn, big enough to stay sharp", drawn.width() == dropin.DRAWING_SIDE and drawn.pixelColor(1024, 1024).name() == "#ff0000", drawn.size())

# ================================================================ the shelf
shelf = dragout.Shelf()
answers = []
shelf.ready.connect(lambda ticket, urls: answers.append((ticket, urls)))
shelf.failed.connect(lambda ticket, why: answers.append((ticket, why)))
window_thread, wrote_on = threading.get_ident(), []


def write(path):
    wrote_on.append(threading.get_ident())
    Path(path).write_bytes(png)


shelf.lend(1, str(pics / "ok.png"))
check("a file there is already goes out as itself", answers[-1] == (1, [file_url(pics / "ok.png")]), answers)
shelf.lend(2, str(pics / "pipe.png"))
check("a pipe isn't handed over", isinstance(answers[-1][1], str), answers[-1])
shelf.put(3, "boat 1", "../../.Boat/of mine.png", write)
until(lambda: answers[-1][0] == 3)
made = Path(QUrl(answers[-1][1][0]).toLocalFile())
check("what isn't a file yet is written on the shelf, under a plain name", made.read_bytes() == png and made.parent.parent == dragout.shelf_folder()
      and not made.name.startswith("."), made)
check("…off the window's thread", wrote_on and wrote_on[-1] != window_thread)
check("…where only this person can look", (dragout.shelf_folder().stat().st_mode & 0o777, made.parent.stat().st_mode & 0o777) == (0o700, 0o700))
shelf.put(4, "boat 1", "Boat.png", write)
check("asked for again unchanged: the same file, at once", answers[-1] == (4, [file_url(made)])
      and len(wrote_on) == 1, answers[-1])


def no_room(_path):
    raise OSError(28, "No space left on device")


shelf.put(5, "", "Boat.png", no_room)
until(lambda: answers[-1][0] == 5)
check("one that can't be written says why, and leaves nothing", answers[-1][1] == "No space left on device" and len(list(dragout.shelf_folder().iterdir())) == 1,
      answers[-1])

check("huginn_dropin knows a file that's on the shelf", dropin.on_shelf(str(made)) and not dropin.on_shelf(str(pics / "ok.png")))
project = home / "project"
project.mkdir()
(project / made.name).write_text("someone else's")
kept = dropin.lasting(str(made), str(project))
check("…and makes it last in the project's folder, over nothing that's there", Path(kept).parent == project and Path(kept).read_bytes() == png
      and (project / made.name).read_text() == "someone else's", kept)
check("a file that isn't on the shelf stays where it is", dropin.lasting(str(pics / "ok.png"), str(project)) == str(pics / "ok.png"))

day = dragout.KEEP_SECONDS
(dragout.shelf_folder() / "not ours").mkdir()
(dragout.shelf_folder() / (dragout.ENTRY + "link")).symlink_to(pics)
dragout.clear_old(time.time() + day - 60)
check("nothing is cleared within a day of being handed over", made.is_file())
dragout.clear_old(time.time() + day + 60)
check("after a day it goes, and nothing else does", not made.parent.exists() and (dragout.shelf_folder() / "not ours").is_dir() and (pics / "ok.png").is_file())


# ================================================================ dragging from a window
class Backend(QObject):
    def __init__(self):
        super().__init__()
        self.gate = threading.Event()
        self.gate.set()
        self.clicks = 0

    @Slot(int, str)
    def lend(self, ticket, path):
        shelf.lend(ticket, path)

    @Slot(int)
    def slow(self, ticket):
        shelf.put(ticket, "slow", "Slow.png", lambda path: (self.gate.wait(10), write(path)))


PAGE = """
import QtQuick
import "file://%s/apps/qml"
QtObject {
    property var one: Window { id: here; objectName: "from"; visible: true; width: 300; height: 300; x: 0; y: 0
        property int clicks: 0
        property var said: []
        DragOut { id: dragger; objectName: "dragger"; shelf: Shelf; onTrouble: function (why) { here.said = here.said.concat([why]) } }
        Flickable { id: wall; objectName: "wall"; anchors.fill: parent; contentHeight: 2000
            Rectangle { id: tile; objectName: "tile"; width: 200; height: 100; color: "red"
                DragOut.Grip { anchors.fill: parent; out: dragger; onTapped: here.clicks++; ask: function (ticket) { Tests.lend(ticket, "%s") } } }
            Rectangle { y: 110; width: 200; height: 100; color: "blue"
                DragOut.Grip { anchors.fill: parent; out: dragger; onTapped: here.clicks++; ask: function (ticket) { Tests.slow(ticket) } } } }
        Rectangle { x: 220; width: 80; height: 100; color: "green"; MouseArea { anchors.fill: parent } }      // a button that floats…
        MouseArea { x: 150; y: 60; width: 50; height: 40 } }                                                  // …and one over the tile
}
""" % (ROOT, pics / "ok.png")
tests = Backend()
engine = QQmlApplicationEngine()
engine.rootContext().setContextProperty("Shelf", shelf)
engine.rootContext().setContextProperty("Tests", tests)
engine.loadData(PAGE.encode(), QUrl.fromLocalFile(str(home / "Page.qml")))
root = engine.rootObjects()[0]
source = next(w for w in app.topLevelWindows() if w.objectName() == "from")
dragger, wall = source.findChild(QObject, "dragger"), source.findChild(QObject, "wall")
until(source.isExposed)
drags = []             # what each drag that began offered: the files, and whether they may be moved


def value(of, name):
    v = of.property(name)
    return v.toVariant() if hasattr(v, "toVariant") else v


def pull(start, way):
    """Press, and move far enough for it to be a drag."""
    QTest.mousePress(source, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
    for k in range(1, 5):
        QTest.mouseMove(source, start + way * k, 5)


def let_go(start, way):
    QTest.mouseRelease(source, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start + way * 4)


def asked_of(expression):
    return QQmlExpression(qmlContext(dragger), dragger, expression).evaluate()[0]


def began():
    if dragger.property("dragging"):
        drags.append((asked_of('Drag.mimeData["text/uri-list"]'), asked_of("Drag.supportedActions === Qt.CopyAction")))


dragger.draggingChanged.connect(began)
for direction, way in (("sideways", QPoint(12, 0)), ("downwards, in a list that scrolls", QPoint(0, 12))):
    drags.clear()
    pull(QPoint(50, 30), way)
    until(lambda: drags, 4)
    check(f"dragged {direction}: the file is offered, and only to copy", drags == [(file_url(pics / "ok.png") + "\r\n", True)], (drags, value(source, "said")))
    let_go(QPoint(50, 30), way)
    check("…and the list didn't scroll", wall.property("contentY") == 0)
QTest.mouseClick(source, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(50, 30))
until(lambda: value(source, "clicks") == 1, 2)
check("a click is still a click, after a drag too", value(source, "clicks") == 1, value(source, "clicks"))

drags.clear()
pull(QPoint(160, 70), QPoint(-12, 0))
let_go(QPoint(160, 70), QPoint(-12, 0))
check("a pull on something that lies over it isn't a drag of it", not drags)

tests.gate.clear()
SLOW, SIDEWAYS = QPoint(50, 150), QPoint(12, 0)
pull(SLOW, SIDEWAYS)
until(lambda: dragger.property("preparing"), 2)
check("a slow one: being written, nothing dragged yet", dragger.property("preparing") and not drags)
let_go(SLOW, SIDEWAYS)
tests.gate.set()
until(lambda: value(source, "said"), 5)
until(lambda: False, 0.3)
check("ready after the button was let go: no drag starts, and it says to try again", not drags and "once more" in value(source, "said")[-1],
      (drags, value(source, "said")))
pull(SLOW, SIDEWAYS)
until(lambda: drags, 4)
let_go(SLOW, SIDEWAYS)
check("…and that one goes at once", len(drags) == 1 and drags[0][0].endswith("/Slow.png\r\n") and len(wrote_on) == 2, (drags, wrote_on))

check("…and a pull isn't a click", value(source, "clicks") == 1, value(source, "clicks"))

finger = QTest.createTouchDevice()
touch = QTest.touchEvent(source, finger)
touch.press(0, QPoint(50, 90), source).commit()
for k in range(1, 8):
    touch.move(0, QPoint(50, 90 - 10 * k), source).commit()
    QTest.qWait(10)
check("a finger scrolls the list instead", wall.property("contentY") > 10 and not dragger.property("dragging"), wall.property("contentY"))
touch.release(0, QPoint(50, 20), source).commit()
ours = [c for c in complaints if ".qml" in c]
check("no QML complaints", not ours, ours[:5])
print(f"\n{'all fine' if not failures else f'{len(failures)} failed: {failures}'}")
sys.stdout.flush()
os._exit(1 if failures else 0)
