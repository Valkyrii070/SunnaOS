"""Opening the files in a folder to draw a small picture of each. Files and Photos do that by themselves as soon as a folder
is shown, so a file someone was sent must not be able to do harm by only lying there: nobody has to open it.

    image = huginn_thumb_files.picture(path, 256, 216)           # covers that, not cut to it yet. None: show the icon
    image = huginn_thumb_files.inside(data)                      # a small picture a document keeps of itself
    text, deck = web_page(path), first_slide(path)               # a document's own words: show the page in a Page

Everything here gives None, or raises ValueError, when there's no picture to draw safely. What's made sure of:

  - Only ordinary files are opened. A pipe would hold up the folder for ever.
  - Pixels are counted before there's room made for them, and so are those of the picture once it's stretched to cover its
    place: one of 1 × 20,000 pixels became 128 × 2.5 million.
  - Nothing is unpacked without an end (huginn_unpack), also not what is packed inside a picture.
  - A drawing or a web page shows only what is in it, no other file of this computer.

What isn't bounded is how long a PDF's own reader, or a JPEG made to be slow, works on one file.
"""
import base64
import json
import os
import re
import stat
import zlib
import xml.etree.ElementTree as ElementTree
from urllib.parse import unquote_to_bytes

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize, Qt, QUrl
from PySide6.QtGui import QImage, QImageReader, QTextDocument

import huginn_unpack

MOST_PIXELS = 120_000_000                                         # of a picture file in a folder
MOST_STRETCHED = 64_000_000                                       # of any picture once it covers its place
INSIDE_BYTES, INSIDE_PIXELS = 16 << 20, 16_000_000                # of the small picture a document keeps of itself: some 256 pixels wide, as a rule
EMBEDDED_PIXELS = 200_000_000                                     # of all the pictures on a page or a slide
MOST_DRAWING = 16 << 20                                           # bytes of an SVG (as huginn_dropin)
MOST_TAGS = 400_000                                               # in an SVG; each takes far more memory than it has letters
MOST_PAGE, MOST_PAGE_TAGS, MOST_TABLES = 4_000_000, 100_000, 8    # of a web page; tables inside one another take twice as long with each
MOST_DECK, MOST_DECK_PARTS, MOST_SLIDE = 128 << 20, 3_000_000, 1_000_000       # a presentation: bytes, things in it, and letters of one slide
LINE_COUNTS_AS = 100                                              # letters: each line is a paragraph of its own once it's laid out
# and for huginn_app_thumbs itself
MOST_SHEET_XML = 64 << 20                                         # what an Excel file's parts may unpack to for a picture of one corner of it
FILMS = "mov,mp4,matroska,webm,avi,mpegts,mpeg,mpegvideo,flv,asf,ogg"        # what ffmpeg may take a film for: not a list of other files
MOST_PAGE_PIXELS = 16_000_000                                     # of a PDF's first page
# kinds that hold pictures or files of other kinds, or that aren't pictures. (Drawings are read by `drawing` alone)
NOT_HERE = {"svg", "svgz", "pdf", "ico", "cur", "icns"}


def ordinary(path: str) -> bool:
    """Whether it's a plain file: not a pipe, a device or a folder."""
    try:
        return stat.S_ISREG(os.stat(path).st_mode)
    except (OSError, ValueError):
        return False


def can_cover(size: QSize, w: int, h: int) -> bool:
    """Whether a picture can be stretched until it covers w × h. A very long, thin one gets far too many pixels."""
    if size.isEmpty():
        return False
    scale = max(w / size.width(), h / size.height())
    return size.width() * scale * size.height() * scale <= MOST_STRETCHED


# ---------------------------------------------------------------- pictures
def picture(path: str, w: int, h: int, most: int = MOST_PIXELS, whole: bool = False):
    """The picture in a file, read small: just big enough to cover w × h, or (`whole`) no bigger than fits in it."""
    if not ordinary(path):
        return None
    reader = _reader_of(path)
    reader.setAutoTransform(True)
    full = reader.size()
    if not full.isValid() or full.width() * full.height() > most:
        return None
    if not whole:
        if not can_cover(full, w, h):
            return None
        reader.setScaledSize(full.scaled(QSize(w, h), Qt.AspectRatioMode.KeepAspectRatioByExpanding))
    elif full.width() > w or full.height() > h:
        reader.setScaledSize(full.scaled(QSize(w, h), Qt.AspectRatioMode.KeepAspectRatio))
    return reader.read()


def _reader_of(path: str) -> QImageReader:
    with open(path, "rb") as f:
        head = f.read(1024)
        size = huginn_unpack.png_size(head)
        if size:
            f.seek(0)
            return _reader_in(huginn_unpack.read_png(f, os.fstat(f.fileno()).st_size, huginn_unpack.png_limit(*size)))
        if _is_drawing(head):
            f.seek(0)
            return _reader_in(drawing(f.read(MOST_DRAWING + 1)), b"svg")
    reader = QImageReader(path)
    _known(reader)
    return reader


def _reader_in(data: bytes, kind: bytes = b"") -> QImageReader:
    buffer = QBuffer()
    buffer.setData(QByteArray(data))
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer, QByteArray(kind)) if kind else QImageReader(buffer)
    reader.buffer = buffer                                        # (the reader doesn't keep it alive itself)
    if not kind:
        _known(reader)
    return reader


def _known(reader: QImageReader) -> None:
    if bytes(reader.format()).decode("ascii", "replace") in NOT_HERE:
        raise ValueError("not a kind of picture that's read here")


def inside(data: bytes, most: int = INSIDE_PIXELS):
    """A picture that was inside another file, whole. None when there isn't one, or it's too big."""
    reader = _reader_in(huginn_unpack.without_words(data))
    size = reader.size()
    if size.isEmpty() or size.width() * size.height() > most:
        return None
    image = reader.read()
    return None if image.isNull() else image


# ---------------------------------------------------------------- drawings
def _is_drawing(data: bytes) -> bool:
    return data[:2] == b"\x1f\x8b" or data.removeprefix(b"\xef\xbb\xbf").lstrip()[:1] == b"<"


def drawing(data: bytes) -> bytes:
    """An SVG that's safe to draw, as it was wherever that can be. ValueError when it isn't."""
    import huginn_dropin
    if data[:2] == b"\x1f\x8b":                                   # (Qt unpacks these by itself, without an end)
        data = zlib.decompressobj(31).decompress(data, MOST_DRAWING + 1)
    if len(data) > MOST_DRAWING or data.count(b"<") > MOST_TAGS:
        raise ValueError("too big for a drawing")
    try:
        root = ElementTree.fromstring(data)
    except ElementTree.ParseError:
        raise ValueError("a damaged drawing") from None
    # its pictures, looked for in what was read: in the text itself an address can be spelled so that it isn't seen
    room, changed = _Room(), False
    for el in root.iter():
        for key, value in el.attrib.items():
            if key.rpartition("}")[2] == "href" and value.strip().startswith("data:"):
                sound = room.sound(value.strip())
                if sound != value.strip():
                    el.set(key, sound or "#")
                    changed = True
    # Illustrator's drawings have shorthands (<!ENTITY), which check_drawing refuses: it's shown them written out
    plain = _written(root) if changed or b"<!ENTITY" in data else data
    huginn_dropin.check_drawing("drawing", plain)
    return plain if changed else data


def _written(root) -> bytes:
    # with the names Qt knows: it looks for "xlink:href" as it's spelled
    ElementTree.register_namespace("", "http://www.w3.org/2000/svg")
    ElementTree.register_namespace("xlink", "http://www.w3.org/1999/xlink")
    return ElementTree.tostring(root)


# ---------------------------------------------------------------- pictures written into a document
class _Room:
    """How many pixels the pictures of one page may still have together."""

    def __init__(self):
        self.pixels, self.seen = EMBEDDED_PIXELS, {}

    def sound(self, uri: str) -> str:
        """A "data:image/…" as it was if it can be read safely, without its words if it had any, and "" if it can't."""
        if uri not in self.seen:
            try:
                self.seen[uri] = self._looked_at(uri)
            except (ValueError, RecursionError, zlib.error):
                self.seen[uri] = ""
        return self.seen[uri]

    def _looked_at(self, uri: str) -> str:
        about, _, packed = uri.partition(",")
        if not (about.startswith("data:image/") and about.endswith(";base64")) or "," in packed:
            return ""
        data = base64.b64decode(unquote_to_bytes(packed))
        if _is_drawing(data):
            clean = drawing(data)
        else:
            clean = huginn_unpack.without_words(data)
            size = _reader_in(clean).size()
            self.pixels -= max(0, size.width()) * max(0, size.height())
            if size.isEmpty() or self.pixels < 0:
                return ""
        return uri if clean == data else f"{about},{base64.b64encode(clean).decode()}"


# ---------------------------------------------------------------- documents
class Page(QTextDocument):
    """A web page that shows the pictures written into it and nothing else. Qt would open any file a page names, and one that
    never ends (/dev/zero) ended Files."""

    def __init__(self):
        super().__init__()
        self.room, self.blank = _Room(), QImage(1, 1, QImage.Format.Format_ARGB32_Premultiplied)
        self.blank.fill(Qt.GlobalColor.transparent)

    def loadResource(self, kind: int, name: QUrl):
        sound = self.room.sound(name.toString()) if name.scheme() == "data" else ""
        if sound:
            return super().loadResource(kind, QUrl(sound))
        # given nothing, Qt goes and opens the file by itself: it's given an empty picture
        return self.blank if kind == QTextDocument.ResourceType.ImageResource.value else None


def web_page(path: str):
    """The text of one of Writer's own web pages, to show in a Page. None when it isn't one, or it's made to take for ever."""
    if not ordinary(path) or os.path.getsize(path) > MOST_PAGE:
        return None
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read(MOST_PAGE + 1)
    if 'name="huginn-writer"' not in text[:4000] or text.count("<") > MOST_PAGE_TAGS:
        return None
    depth = 0
    for tag in re.finditer(r"<(/?)table\b", text, re.IGNORECASE):
        depth = max(0, depth - 1) if tag[1] else depth + 1
        if depth > MOST_TABLES:
            return None
    return text


def first_slide(path: str):
    """A presentation of Slides with only the slide that's shown first in it. None when it's made to fill the memory."""
    if not ordinary(path) or os.path.getsize(path) > MOST_DECK:
        return None
    with open(path, "rb") as f:
        raw = f.read(MOST_DECK + 1)
    # a letter or two can stand for a thing that takes a hundred bytes once it's read: those are counted. The pictures,
    # which are nearly all of a real presentation, have none of these marks in them
    if sum(raw.count(mark) for mark in (b",", b"{", b"[")) > MOST_DECK_PARTS:
        return None
    deck = json.loads(raw.decode("utf-8"))
    new = deck.get("format") == "huginn-slides-2" and bool(deck.get("slides"))
    slides = deck.get("slides") or []
    first = next((s for s in slides if not s.get("hidden")), slides[0]) if new else next((s for s in slides if isinstance(s, dict)), None)
    if first is None:
        return None
    # the slides before it, as no more than a name: they're counted for the number on the slide
    before = [{"id": s["id"] if isinstance(s.get("id"), str) else "", "hidden": True} for s in slides[:slides.index(first)]] if new else []
    room, letters = _Room(), [0]

    def sound(part):
        if isinstance(part, dict):
            return {key: sound(value) for key, value in part.items()}
        if isinstance(part, list):
            return [sound(value) for value in part]
        if isinstance(part, str):
            if part.startswith("data:"):
                return room.sound(part)
            letters[0] += len(part) + LINE_COUNTS_AS * part.count("\n")
        letters[0] += 1
        return part
    deck = sound(dict({key: deck.get(key) for key in ("format", "theme", "look", "size", "footer") if key in deck}, slides=[*before, first]))
    return deck if letters[0] <= MOST_SLIDE else None
