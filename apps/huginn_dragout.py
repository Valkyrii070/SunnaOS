"""What an app's window hands over when something is dragged from it (apps/qml/DragOut.qml).

    self.drag_shelf = Shelf(self)                                    # in the app's backend
    self.drag_shelf.lend(ticket, "/home/me/Pictures/Boat.jpg")       # a file there is already: itself
    self.drag_shelf.put(ticket, key, "Boat.png", write)              # something that isn't one yet: write(path) makes it

Both answer with `ready(ticket, urls)` or `failed(ticket, why)`. The window starts the drag only then, so nothing is ever
dropped half written.

A file there is already goes out as itself, because some apps remember where a file is rather than what's in it (a Clips
project does). The drag offers only Copy, so the person's original stays where it is.

What is made for the drag goes in a private folder, the shelf. It can't go the moment the drag ends: the app it went to
may read it later (a message in Mail is sent when it's finished). So it's kept a day after it was last handed over,
however much there is of it. An app that remembers where files are makes its own copy of these: huginn_dropin.lasting.
"""
import os
import re
import shutil
import stat
import tempfile
import threading
import time
from pathlib import Path

from PySide6.QtCore import QMimeData, QObject, QUrl, Signal
from PySide6.QtGui import QGuiApplication

KEEP_SECONDS = 24 * 3600
NAME_BYTES = 200                 # a file's name can be 255 bytes long, and the one being written has a little added to it
ENTRY = "drag-"                  # each thing made has a folder of its own that starts so; nothing else is ever cleared


def shelf_folder() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "huginn" / "drag"


def private_folder() -> Path:
    """The shelf's folder, made if need be, and only this person's to look in. OSError if something else is there."""
    folder = shelf_folder()
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    st = os.lstat(folder)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
        raise OSError(f"{folder} isn't a private folder")
    os.chmod(folder, 0o700)
    return folder


def plain_name(name: str) -> str:
    """`name` as a file can be called: no folders in it, not hidden, no control characters, not too long."""
    name = re.sub(r"[\x00-\x1f\x7f/\\]+", " ", str(name)).strip(". ")
    stem, ending = os.path.splitext(name)
    room = max(0, NAME_BYTES - len(ending.encode("utf-8", "ignore")))
    stem = stem.encode("utf-8", "ignore")[:room].decode("utf-8", "ignore").strip()
    return (stem or "Picture") + ending


def file_url(path: str) -> str:
    return QUrl.fromLocalFile(path).toString(QUrl.ComponentFormattingOption.FullyEncoded)


def clear_old(now: float = None) -> None:
    """Throw away what was last handed over more than a day ago. (Each thing's folder has the time of that on it.)"""
    now = time.time() if now is None else now
    try:
        entries = [e for e in os.scandir(shelf_folder()) if e.name.startswith(ENTRY) and e.is_dir(follow_symlinks=False)]
    except OSError:                                                  # (nothing has ever been dragged out)
        return
    for e in entries:
        try:
            old = now - e.stat(follow_symlinks=False).st_mtime > KEEP_SECONDS
        except OSError:                                              # (another app's window is clearing it too)
            continue
        if old:
            shutil.rmtree(e.path, ignore_errors=True)                # (it never follows a link out of the folder)


def copy_file(path: str) -> None:
    """Copy a file to be pasted in a folder or another app: the way to do what a drag does without a mouse."""
    copy_urls([file_url(path)])


def copy_urls(urls: list) -> None:
    data = QMimeData()
    data.setUrls([QUrl(url) for url in urls])
    QGuiApplication.clipboard().setMimeData(data)


class Shelf(QObject):
    ready = Signal(int, "QStringList")                # the ticket asked with, and the files' addresses (file://…)
    failed = Signal(int, str)                         # …or why there is nothing to drag
    _written = Signal(int, str, str, str)             # (from the thread to the window's own: ticket, key, path, why not)

    def __init__(self, parent=None, demo: bool = False):
        super().__init__(parent)
        self._newest = 0                              # the last ticket asked for: an older one that hasn't begun isn't written
        self._kept = ("", "")                         # the last thing written, and where it is
        self._one_at_a_time = threading.Lock()
        self._written.connect(self._answer)
        if not demo:
            threading.Thread(target=clear_old, daemon=True).start()

    def lend(self, ticket: int, path: str) -> None:
        """Hand over a file there is already."""
        self._newest = ticket
        if os.path.isfile(path):                                     # (an ordinary one: never a folder, a pipe or a device)
            self.ready.emit(ticket, [file_url(path)])
        else:
            self.failed.emit(ticket, "the file isn't there any more.")

    def put(self, ticket: int, key: str, name: str, write) -> None:
        """Hand over what `write(path)` makes; it's called on a thread. `key` says what the thing is and how it is now:
        asked for again with the same key, the file written last time does (a big picture can take longer to write than
        the person keeps the button down, so the second try starts at once). "" always writes it."""
        self._newest = ticket
        if key and key == self._kept[0] and self._kept_again():
            self.ready.emit(ticket, [file_url(self._kept[1])])
            return

        def work() -> None:
            with self._one_at_a_time:
                if ticket != self._newest:
                    return
                path, problem = "", ""
                try:
                    clear_old()
                    path = os.path.join(tempfile.mkdtemp(prefix=ENTRY, dir=private_folder()), plain_name(name))
                    write(path)
                except Exception as err:                             # noqa: BLE001  (whatever went wrong, the person is told)
                    problem = str(getattr(err, "strerror", None) or err) or "it couldn't be written."
                    if path:
                        shutil.rmtree(os.path.dirname(path), ignore_errors=True)
            try:
                self._written.emit(ticket, key, path, problem)
            except RuntimeError:                                     # (the window has closed meanwhile)
                pass
        threading.Thread(target=work, daemon=True, name="drag-out").start()

    def _kept_again(self) -> bool:
        """Whether the last thing written is still there; if so, it stays for another day."""
        path = self._kept[1]
        try:
            os.utime(os.path.dirname(path))
        except OSError:
            return False
        return os.path.isfile(path)                                  # (whoever it was dropped on may have moved it)

    def _answer(self, ticket: int, key: str, path: str, problem: str) -> None:
        if problem:
            self.failed.emit(ticket, problem)
            return
        self._kept = (key, path)
        self.ready.emit(ticket, [file_url(path)])
