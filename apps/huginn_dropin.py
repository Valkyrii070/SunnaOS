"""Files dropped on a window, or handed to it some other way: read as what they are, something a stranger may have made.

    picture = huginn_dropin.read_picture(path)       # .name .image (a QImage) .data
    data = huginn_dropin.read_file(path, most)       # any other file's bytes
    size = huginn_dropin.check_file(path, most)      # same checks, returns size without reading bytes
    huginn_dropin.read_for_document(self, paths, done)       # several, off the window's thread, to keep inside a document

They give back a sound answer or a Refused, whose words are for the person. The first two are slow for a big picture, so call
them on a thread. What is made sure of:

  - It's an ordinary file on this computer, by its whole path: no web address, folder, device or pipe (a pipe would hold
    the app up for ever, a device can do something just by being opened).
  - It isn't bigger than the app can take: how many bytes it has is looked at before it's read, and how many pixels
    before room is made for them.
  - It is what it says: the picture's own first bytes decide how it's read, not its name, and only the kinds in KINDS
    are. A picture that ends half way is refused, not filled in with grey.
  - A drawing (SVG) is only itself: one that shows other files of this computer, or is written to take for ever to draw,
    is refused.

A file can also come from the shelf another app drags from (huginn_dragout). Those are gone after a day, so an app that
remembers where a file is, and doesn't put what's in it into its own document, must make it last first:

    path = huginn_dropin.lasting(path, folder)       # a copy in `folder` if it's on the shelf, else `path` as it was
"""
import base64
import errno
import os
import re
import stat
import threading
import xml.etree.ElementTree as ElementTree
from pathlib import Path
from typing import NamedTuple

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, QRectF, Qt, Signal
from PySide6.QtGui import QImage, QImageIOHandler, QImageReader, QPainter

import huginn_dragout
import huginn_store
from huginn_app_core import free_name

KINDS = {"png", "jpeg", "webp", "bmp", "tiff", "gif"}             # as Qt names them
PICTURE_ENDINGS = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".gif", ".svg")
MOST_PICTURE_BYTES = 256 << 20
MOST_DRAWING_BYTES = 16 << 20                                     # a drawing is text: bigger than this it's no drawing
MOST_SIDE = 16384                                                 # pixels, as Easel's own pictures
MOST_PIXELS = 64_000_000                                          # Qt itself stops at 256 MB, which is this many
DRAWING_SIDE = 2048                                               # a small drawing is drawn this big, so it stays sharp
MOST_AT_ONCE = 20                                                 # pictures put in a document in one go
DOCUMENT_SIDE = 2400                                              # pixels: sharp across a printed page, without making the document huge
MOST_DRAWN = 200_000                                              # parts drawn, counting one that's used again each time


class Refused(ValueError):
    """This file isn't taken; str() of it says why, for the person."""


class Picture(NamedTuple):
    name: str                                                     # without its ending
    image: QImage
    data: bytes                                                   # the file as it was read
    turned: bool = False                                          # the camera's note says which way up it is: `image` is already turned, `data` isn't


def shown_name(path: str) -> str:
    """A file's name as it can be put in a window. Labels read <…> as HTML, so a name could otherwise bring in a picture
    from anywhere, even from the web."""
    return os.path.basename(str(path)).replace("<", "‹").replace("\0", "")


# ---------------------------------------------------------------- any file
def _open_checked(path: str, most: int):
    """Open an ordinary, non-empty local file up to `most` bytes safely and return `(file_obj, size)`."""
    name = shown_name(path) or "That"
    if not str(path).startswith("/") or "\0" in str(path):
        raise Refused("Only files on this computer can be dropped here.")
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):               # (asked before it's opened: opening a device can be enough to do harm)
            raise Refused(f"“{name}” isn't a file that can be added.")
        # if it's swapped for a pipe between the two, O_NONBLOCK keeps the opening from waiting for someone to write to it
        f = open(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC), "rb")
    except OSError as err:
        raise Refused(f"“{name}” couldn't be read: {err.strerror or err}.") from None
    try:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode):
            raise Refused(f"“{name}” isn't a file that can be added.")
        if st.st_size > most:
            raise Refused(f"“{name}” is too big: up to {most >> 20} MB can be added.")
        if st.st_size == 0:                                       # (the system's own made-up files in /proc say this too)
            raise Refused(f"“{name}” is empty.")
        return f, st.st_size
    except BaseException:
        f.close()
        raise


def check_file(path: str, most: int) -> int:
    """Verify `path` is an ordinary, non-empty local file of at most `most` bytes and return its size, without reading content."""
    f, size = _open_checked(path, most)
    with f:
        return size


def read_file(path: str, most: int) -> bytes:
    """What's in an ordinary file of this computer, if that's at most `most` bytes."""
    name = shown_name(path) or "That"
    f, _size = _open_checked(path, most)
    try:
        with f:
            data = f.read(most + 1)
    except OSError as err:
        raise Refused(f"“{name}” couldn't be read: {err.strerror or err}.") from None
    if len(data) > most:                                          # (it grew meanwhile)
        raise Refused(f"“{name}” is too big: up to {most >> 20} MB can be added.")
    return data


# ---------------------------------------------------------------- pictures
def is_picture(path: str) -> bool:
    """Whether the name says it's a picture. Only for saying what a drop will do: read_picture looks inside."""
    return str(path).lower().endswith(PICTURE_ENDINGS)


def read_picture(path: str) -> Picture:
    return picture_in(shown_name(path), read_file(path, MOST_PICTURE_BYTES))


def picture_in(name: str, data: bytes) -> Picture:
    """The picture in these bytes, for one that came inside another file. `name` is what it's called in what's said."""
    if name.lower().endswith(".svg"):
        return Picture(Path(name).stem, _draw(name, data), data)
    buffer = QBuffer()
    buffer.setData(QByteArray(data))
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)
    reader.setAutoTransform(True)                                 # (a photo taken with the phone on its side)
    if bytes(reader.format()).decode("ascii", "replace") not in KINDS:
        raise Refused(f"“{name}” isn't a picture that can be added, or it's damaged.")
    size = reader.size()
    if not size.isValid() or size.isEmpty():
        raise Refused(f"“{name}” is damaged.")
    if max(size.width(), size.height()) > MOST_SIDE or size.width() * size.height() > MOST_PIXELS:
        raise Refused(f"“{name}” is {size.width():,} × {size.height():,} pixels: up to {MOST_PIXELS // 1_000_000} megapixels can be added.")
    if _jpeg_cut_short(data):
        raise Refused(f"“{name}” is damaged: part of it is missing.")
    image = reader.read()
    if image.isNull():
        raise Refused(f"“{name}” is damaged.")
    return Picture(Path(name).stem, image, data, reader.transformation() != QImageIOHandler.Transformation.TransformationNone)


def _jpeg_cut_short(data: bytes) -> bool:
    """Whether a JPEG stops before its end. Qt reads those without a word, and fills in the missing part with grey.

    A JPEG is a row of sections that each say how long they are, up to the picture itself (FF DA). The picture ends with
    FF D9, which can't come earlier in it; it can in the sections before, as a photo's small preview is a JPEG too."""
    if not data.startswith(b"\xff\xd8"):
        return False
    at = 2
    while data[at:at + 2] != b"\xff\xda":
        length = int.from_bytes(data[at + 2:at + 4], "big")
        if data[at:at + 1] != b"\xff" or length < 2:
            return data.find(b"\xff\xd9", at) < 0                 # (oddly made, though Qt may read it: at least it has an end)
        at += 2 + length
    return data.find(b"\xff\xd9", at) < 0


# ---------------------------------------------------------------- pictures kept inside a document
def as_data_uri(picture: Picture, most_side: int = DOCUMENT_SIDE) -> tuple:
    """(data URI, width, height) of a picture, for a document to keep. A JPEG or PNG stays as it was in its file, byte for
    byte, unless it's very large or on its side; the other kinds become one of those two."""
    image, data = picture.image, picture.data
    kind = "jpeg" if data.startswith(b"\xff\xd8\xff") else "png" if data.startswith(b"\x89PNG\r\n\x1a\n") else ""
    too_large = max(image.width(), image.height()) > most_side
    if not kind or picture.turned or too_large:
        if too_large:
            image = image.scaled(most_side, most_side, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        kind = "png" if image.hasAlphaChannel() else "jpeg"
        packed = QBuffer()
        packed.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(packed, kind.upper(), 88 if kind == "jpeg" else -1)
        data = bytes(packed.data())
    return f"data:image/{kind};base64," + base64.b64encode(data).decode(), image.width(), image.height()


class _Reading(QObject):
    """Brings what a thread has read back to the window's own."""
    ready = Signal(object, object)

    def __init__(self, owner: QObject, done):
        super().__init__(owner)
        self._done = done
        self.ready.connect(self._hand_over)

    def _hand_over(self, pictures: list, problems: list) -> None:
        self.deleteLater()
        self._done(pictures, problems)


def read_for_document(owner: QObject, paths: list, done) -> None:
    """Read picture files on a thread, then call done(pictures, problems) on `owner`'s: [(data URI, width, height)], and why
    each of the others isn't taken."""
    reading = _Reading(owner, done)

    def work() -> None:
        pictures, problems = [], []
        for path in paths[:MOST_AT_ONCE]:
            try:
                pictures.append(as_data_uri(read_picture(path)))
            except Refused as err:
                problems.append(str(err))
            except Exception as err:                              # noqa: BLE001  (a damaged file can fail in any way at all)
                problems.append(f"“{shown_name(path)}” couldn't be put in: {err}")
        if len(paths) > MOST_AT_ONCE:
            problems.append(f"Up to {MOST_AT_ONCE} pictures can be put in at once.")
        try:
            reading.ready.emit(pictures, problems)
        except RuntimeError:                                      # (the app has closed meanwhile)
            pass
    threading.Thread(target=work, daemon=True, name="pictures-for-document").start()


def in_a_few_words(problems: list) -> str:
    """What went wrong with several, in one line."""
    return problems[0] + (f" ({len(problems) - 1} more couldn't be put in either.)" if len(problems) > 1 else "")


# ---------------------------------------------------------------- drawings
def check_drawing(name: str, data: bytes) -> None:
    """Refuse an SVG that isn't only itself. Qt shows the picture files a drawing names, so one sent by a stranger could
    show a file of yours in a picture you then send back; and a few lines can say "ten of these", of which each is ten
    of those, until it never ends."""
    if len(data) > MOST_DRAWING_BYTES:
        raise Refused(f"“{name}” is too big for a drawing.")
    said = re.match(rb"\s*<\?xml[^>]*encoding\s*=\s*[\"\'](?!utf-8|us-ascii|iso-8859-1)", data.removeprefix(b"\xef\xbb\xbf"), re.IGNORECASE)
    if b"<!ENTITY" in data or b"\0" in data or said:             # (shorthands can hide either, and so can an unusual way of writing letters)
        raise Refused(f"“{name}” is a kind of drawing that can't be added.")
    try:
        root = ElementTree.fromstring(data)
        by_id = {el.get("id"): el for el in root.iter() if el.get("id")}
        for el in root.iter():
            for key, value in el.attrib.items():
                if key.rpartition("}")[2] == "href" and _kind(el) != "a" and not re.match(r"\s*(#|data:image/(png|jpeg|jpg);)", value):
                    raise Refused(f"“{name}” shows other files, so it can't be added.")
        _count_drawn(root, by_id, {})
    except ElementTree.ParseError:
        raise Refused(f"“{name}” isn't a drawing that can be read, or it's damaged.") from None
    except RecursionError:
        raise Refused(f"“{name}” is too complicated to add.") from None


def _kind(el) -> str:
    return str(el.tag).rpartition("}")[2]


def _count_drawn(el, by_id: dict, counted: dict) -> int:
    """How many parts are drawn for `el`, with what it uses from elsewhere counted as often as it's used."""
    if id(el) in counted:
        return counted[id(el)]
    counted[id(el)] = MOST_DRAWN + 1                              # (one that uses itself is too many, not a circle to go round)
    total = 1 + sum(_count_drawn(child, by_id, counted) for child in el)
    if _kind(el) == "use":
        link = next((v for k, v in el.attrib.items() if k.rpartition("}")[2] == "href"), "").strip()
        if link[1:] in by_id:
            total += _count_drawn(by_id[link[1:]], by_id, counted)
    if total > MOST_DRAWN:
        raise RecursionError
    counted[id(el)] = total
    return total


def _draw(name: str, data: bytes) -> QImage:
    from PySide6.QtSvg import QSvgRenderer
    check_drawing(name, data)
    drawing = QSvgRenderer(QByteArray(data))
    size = drawing.defaultSize()
    if not drawing.isValid() or size.isEmpty():
        raise Refused(f"“{name}” isn't a drawing that can be read, or it's damaged.")
    longest = max(size.width(), size.height())
    if longest < DRAWING_SIDE // 2 or longest > DRAWING_SIDE * 2:
        size.scale(DRAWING_SIDE, DRAWING_SIDE, Qt.AspectRatioMode.KeepAspectRatio)
    image = QImage(max(1, size.width()), max(1, size.height()), QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    drawing.render(painter, QRectF(image.rect()))
    painter.end()
    return image


# ---------------------------------------------------------------- files lent for a drag
def on_shelf(path: str) -> bool:
    """Whether a file was only lent for a drag, and will be gone in a day."""
    shelf = os.path.realpath(huginn_dragout.shelf_folder())
    return os.path.realpath(path).startswith(shelf + os.sep)


def lasting(path: str, folder: str) -> str:
    """Where a file can be found from now on: a copy of it in `folder` if it was only lent, `path` itself if not.
    OSError when the copy can't be made."""
    if not on_shelf(path):
        return path
    for _try in range(20):
        to = free_name(Path(folder), os.path.basename(path))
        try:
            huginn_store.copy_file(path, to, overwrite=False)
            return str(to)
        except FileExistsError:                                   # (another app took that name this moment: the next one)
            continue
    raise OSError(errno.EEXIST, os.strerror(errno.EEXIST), str(folder))
