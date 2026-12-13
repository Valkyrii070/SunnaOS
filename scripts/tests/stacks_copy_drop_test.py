"""Files dragged from an app that only lets them be copied (a photo from Photos) are copied to the desktop and the dock's
stacks, and the app's own file stays. Files dragged from anywhere else still move. Run: stacks_copy_drop_test.py <repo>"""
import errno
import os
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import Property, QMimeData, QObject, QPoint, QPointF, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QGuiApplication
from PySide6.QtQuick import QQuickView

if os.geteuid() == 0:
    raise SystemExit("Run as an ordinary user")

REPO = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(REPO / "shell"))


def url(path: Path) -> str:
    return QUrl.fromLocalFile(str(path)).toString()


def wait_for(app, condition):
    end = time.monotonic() + 5
    while not condition() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    assert condition()


class FakeStacks(QObject):
    """Stands in for the dock's backend, to see what the desktop's page asks for."""
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.asked = []

    desktop = Property("QVariantList", lambda self: [], notify=changed)
    desktopPlaces = Property("QVariantMap", lambda self: {}, notify=changed)

    @Slot("QVariantList", int, int, bool)
    def dropOnDesktop(self, urls, column, row, keep):
        self.asked.append(keep)


def drop_on_page(app, offered) -> tuple:
    """Drop a file on the real desktop page from a source offering these actions. Returns (what it asked for, the answer)."""
    from huginn_shell import make_theme
    fake = FakeStacks()
    view = QQuickView()
    _, _, theme = make_theme(False, False, "", False)
    view.rootContext().setContextProperty("Theme", theme)
    view.rootContext().setContextProperty("Stacks", fake)
    view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
    view.setSource(QUrl.fromLocalFile(str(REPO / "shell/qml/DesktopIcons.qml")))
    assert view.rootObject() is not None, view.errors()
    view.resize(800, 600)
    view.show()
    app.processEvents()
    data = QMimeData()
    data.setUrls([QUrl("file:///tmp/photo.jpg")])
    buttons, keys = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    app.sendEvent(view, QDragEnterEvent(QPoint(300, 300), offered, data, buttons, keys))
    drop = QDropEvent(QPointF(300, 300), offered, data, buttons, keys)
    app.sendEvent(view, drop)
    view.close()
    return fake.asked, drop.dropAction()


with TemporaryDirectory() as tmp:
    root = Path(tmp)
    os.environ.update(HOME=tmp, XDG_CONFIG_HOME=tmp)
    import huginn_stacks as stacks

    app = QGuiApplication([])
    dock = stacks.Stacks(False)
    notices = []
    dock._notice = lambda title, message: notices.append((title, message))
    pictures, dest = root / "Pictures", root / "dest"
    pictures.mkdir()
    dest.mkdir()
    photo = pictures / "photo.jpg"
    photo.write_bytes(b"the original")

    # on a stack: a copy, and a second drop gets a name of its own
    dock.dropInto(str(dest), [url(photo)], True)
    wait_for(app, (dest / "photo.jpg").exists)
    dock.dropInto(str(dest), [url(photo)], True)
    wait_for(app, (dest / "photo 2.jpg").exists)
    assert photo.read_bytes() == (dest / "photo.jpg").read_bytes() == (dest / "photo 2.jpg").read_bytes() == b"the original"

    # on the desktop: a copy, at the cell it was dropped on
    dock.dropOnDesktop([url(photo)], 2, 3, True)
    wait_for(app, lambda: "photo.jpg" in dock.desktopPlaces)
    assert dock.desktopPlaces["photo.jpg"] == [2, 3] and photo.exists() and (Path(dock.desktopFolder) / "photo.jpg").exists()

    # an app that allows a move: it moves, as before
    loose = root / "loose.txt"
    loose.write_text("moves")
    dock.dropInto(str(dest), [url(loose)], False)
    wait_for(app, lambda: not loose.exists())
    assert (dest / "loose.txt").read_text() == "moves" and not notices

    # hostile or unlucky: an address that isn't a file, a pipe, a file that's gone, a full disk
    before = sorted(p.name for p in dest.iterdir())
    dock.dropInto(str(dest), ["https://example.com/photo.jpg"], True)
    pipe = pictures / "pipe"
    os.mkfifo(pipe)
    dock.dropInto(str(dest), [url(pipe), url(pictures / "gone.jpg")], True)
    wait_for(app, lambda: len(notices) == 1)
    with patch.object(stacks.store(), "copy_file", side_effect=OSError(errno.ENOSPC, "disk full")):
        dock.dropInto(str(dest), [url(photo)], True)
        wait_for(app, lambda: len(notices) == 2)
    assert "couldn’t be copied" in notices[0][0] and "There isn’t enough room" in notices[1][1]
    assert sorted(p.name for p in dest.iterdir()) == before and photo.exists()

    # the page itself: what the source offers decides
    copy, move = Qt.DropAction.CopyAction, Qt.DropAction.MoveAction
    assert drop_on_page(app, copy) == ([True], copy)
    assert drop_on_page(app, copy | move) == ([False], move)

print("copy-only drops: all checks passed")
