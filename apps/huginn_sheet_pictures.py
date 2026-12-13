"""Pictures on a sheet: they lie over the cells, as charts do.

A sheet keeps them in sh["pictures"], bottom first: {"id", "src", "x", "y", "w", "h"}. The place and size are in pixels from
the sheet's top left. `src` is a data URI of a PNG or JPEG, so the picture itself is in the workbook and not where its file
was. They come from a drop or the picker (read by huginn_dropin on a thread), and from .hsheet and .xlsx files made by
anyone, so whatever is in those is checked here before it's kept.

The functions with an `owner` work on the Sheets object (huginn_sheets), which is big enough already.
"""
import base64
import math
import re
import uuid

from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage

import huginn_dropin

FIRST_WIDTH, FIRST_HEIGHT = 480.0, 400.0                          # how big one is shown at most when it's put in
STEP = 24                                                         # several at once: each a little down and right of the last
SMALLEST, LARGEST = 8.0, 10_000.0
FARTHEST = 10_000_000.0                                           # beyond the last cell of any sheet
MOST_ON_A_SHEET = 200
MOST_PIXELS_READ = 200_000_000                                    # in all of a workbook made elsewhere: each is drawn once to check it
MOST_BYTES_READ = 256 << 20                                       # the same, in bytes
MOST_FROM_ONE = 40 << 20
MOST_STORED = 64 << 20                                            # bytes of one picture's data URI


# ---------------------------------------------------------------- on the sheet in front
def drop(owner, x: float, y: float, paths: list) -> None:
    """Read these picture files and put them on the sheet in front, the first at (x, y). One step of Undo."""
    path, sheet = owner._path, owner.sh["name"]

    def put(pictures: list, problems: list) -> None:
        if owner._path != path or owner.sh["name"] != sheet:
            problems = ["Another sheet was opened before the picture could be put in."]
        elif pictures:
            room = MOST_ON_A_SHEET - len(owner.sh["pictures"])
            if len(pictures) > room:
                problems = [*problems, f"A sheet holds up to {MOST_ON_A_SHEET} pictures."]
            if room > 0:
                _add(owner, x, y, pictures[:room])
        if problems:
            owner.failed.emit(huginn_dropin.in_a_few_words(problems))
    huginn_dropin.read_for_document(owner, paths, put)


def _add(owner, x: float, y: float, pictures: list) -> None:
    owner._keep("picture")
    for k, (src, width, height) in enumerate(pictures):
        scale = min(1.0, FIRST_WIDTH / width, FIRST_HEIGHT / height)
        picture = clean({"src": src, "x": x + k * STEP, "y": y + k * STEP, "w": width * scale, "h": height * scale})
        owner.sh["pictures"].append(picture)
    owner._done()
    owner.picturePlaced.emit(picture["id"])


def move(owner, ident: str, x: float, y: float, w: float, h: float, still: bool) -> None:
    """Where a picture is and how big, changed by dragging or the keys. `still`: a key held down goes on moving it, which is
    one step of Undo all together."""
    old = next((p for p in owner.sh["pictures"] if p["id"] == ident), None)
    new = clean({**old, "x": x, "y": y, "w": w, "h": h}) if old else None
    if new and new != old:
        if not still:
            owner._keep("move the picture")
        owner.sh["pictures"] = [new if p["id"] == ident else p for p in owner.sh["pictures"]]
        owner._done()


def remove(owner, ident: str) -> None:
    if any(p["id"] == ident for p in owner.sh["pictures"]):
        owner._keep("delete the picture")
        owner.sh["pictures"] = [p for p in owner.sh["pictures"] if p["id"] != ident]
        owner._done()


# ---------------------------------------------------------------- from a file anyone may have made
def clean(picture) -> dict | None:
    """A picture as a sheet keeps it, or None when it isn't one: only a PNG or JPEG in the file itself, never an address."""
    if not isinstance(picture, dict):
        return None
    src = picture.get("src")
    if not isinstance(src, str) or len(src) > MOST_STORED or not _starts_as_it_says(src):
        return None
    try:
        x, y, w, h = (float(picture[k]) for k in "xywh")
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    if not all(math.isfinite(v) for v in (x, y, w, h)):
        return None
    ident = picture.get("id")
    return {"id": ident if isinstance(ident, str) and re.fullmatch(r"[0-9a-f]{12}", ident) else uuid.uuid4().hex[:12], "src": src,
            "x": min(FARTHEST, max(0.0, x)), "y": min(FARTHEST, max(0.0, y)),
            "w": min(LARGEST, max(SMALLEST, w)), "h": min(LARGEST, max(SMALLEST, h))}


def _starts_as_it_says(src: str) -> bool:
    """Whether a data URI holds a PNG or a JPEG. Its first bytes are looked at too: a drawing under another name could show
    files of this computer."""
    said = re.match(r"data:image/(png|jpeg);base64,", src)
    if not said:
        return False
    try:
        start = base64.b64decode(src[said.end():said.end() + 12], validate=True)
    except ValueError:
        return False
    return start.startswith(b"\x89PNG\r\n\x1a\n" if said[1] == "png" else b"\xff\xd8\xff")


def _reads_to_the_end(src: str) -> bool:
    """Whether a data URI can be read to its end. A letter that isn't base64, or too few of them, stopped the whole workbook
    from being saved as Excel or PDF. It's asked once, when a file is read: clean() runs at every step of a drag."""
    try:
        base64.b64decode(src.partition(",")[2], validate=True)
    except ValueError:
        return False
    return True


def clean_all(pictures) -> list:
    """The sound ones of a .hsheet's, each with an id of its own."""
    kept, ids = [], set()
    for picture in pictures if isinstance(pictures, list) else []:
        picture = clean(picture)
        if picture and len(kept) < MOST_ON_A_SHEET and _reads_to_the_end(picture["src"]):
            if picture["id"] in ids:
                picture["id"] = uuid.uuid4().hex[:12]
            ids.add(picture["id"])
            kept.append(picture)
    return kept


class FromExcel:
    """The pictures of one .xlsx being read: it counts what they take all together."""

    def __init__(self):
        self._pixels = self._bytes = 0

    def room(self) -> int:
        """How many bytes the next one may have."""
        return 0 if self._pixels > MOST_PIXELS_READ else min(MOST_FROM_ONE, MOST_BYTES_READ - self._bytes)

    def add(self, sheet: dict, name: str, data: bytes, x: float, y: float, w: float, h: float) -> bool:
        """Put one on `sheet`. False when it isn't taken."""
        self._bytes += len(data)
        if len(sheet["pictures"]) >= MOST_ON_A_SHEET:
            return False
        try:
            read = huginn_dropin.picture_in(name, data)
        except huginn_dropin.Refused:                             # (also the kinds only Windows draws: EMF and WMF)
            return False
        self._pixels += read.image.width() * read.image.height()
        picture = clean({"src": huginn_dropin.as_data_uri(read)[0], "x": x, "y": y, "w": w, "h": h})
        if picture:
            sheet["pictures"].append(picture)
        return picture is not None


# ---------------------------------------------------------------- out to other files
def in_bytes(picture: dict) -> tuple:
    """("png" or "jpeg", the picture's own file)."""
    head, _, body = picture["src"].partition(",")
    return ("png" if "png" in head else "jpeg"), base64.b64decode(body)


def reach(owner, last_row: int, last_col: int) -> tuple:
    """The last row and column to print, so that the pictures beside and under the cells are printed too."""
    for picture in owner.sh["pictures"]:
        right, bottom = picture["x"] + picture["w"], picture["y"] + picture["h"]
        last_col = max(last_col, _cell_at(right, owner.colWidth, owner.cols))
        last_row = max(last_row, _cell_at(bottom, owner.rowHeight, owner.rows))
    return last_row, last_col


def _cell_at(where: float, size_of, count: int) -> int:
    """Which row (or column) of `count` a place in pixels is in."""
    edge = 0.0
    for k in range(count):
        edge += size_of(k)
        if edge >= where:
            return k
    return count - 1


def paint(painter, pictures: list, left: float, top: float, width: float, height: float) -> None:
    """Draw the part of a sheet's pictures that falls on a page, which shows the sheet from (left, top)."""
    painter.save()
    painter.setClipRect(QRectF(0, 0, width, height))
    for picture in pictures:
        place = QRectF(picture["x"] - left, picture["y"] - top, picture["w"], picture["h"])
        if place.intersects(QRectF(0, 0, width, height)):
            painter.drawImage(place, QImage.fromData(in_bytes(picture)[1]))
    painter.restore()
