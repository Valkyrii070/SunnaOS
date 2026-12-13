"""Pictures coming into Easel from other apps, and Easel's going out to them.

In: dropped on the window, pasted as files, or placed. Each becomes a smart object (a layer that keeps the picture as it
was, however small it's shown), in the colours of the picture it joins. All that come at once are one step of Undo.
They're read by huginn_dropin, which says what a file from anywhere has to be, on a thread: a big photo takes a second,
and the window stays free meanwhile.

Out: dragged by the Drag button, as a PNG of the whole picture, or copied whole.

These are functions on the Easel object (huginn_easel_ui), which is big enough already.
"""
import threading

from PySide6.QtGui import QColor, QGuiApplication, QImage

import huginn_colour
import huginn_dropin
import huginn_easel as ez
import huginn_easel_more as more

MOST_AT_ONCE = 20
MOST_PIXELS_AT_ONCE = 200_000_000                                 # 800 MB of layers
SHARE_OF_CANVAS = 0.8                                             # a picture too big for the canvas is shown this much of it
STEP = 24                                                         # several at once: each a little down and right of the last


def add_pictures(easel, paths: list) -> None:
    """Read these files and put them on the open picture as layers. What can't be added is said, and the others are added."""
    doc = easel.doc
    if doc is None or not paths:
        return
    if easel.busy:
        easel.said.emit("Still working on the last one.", True)
        return
    icc = doc.icc or b""
    easel.busy = "Adding the picture…" if len(paths) == 1 else "Adding the pictures…"
    easel.changed.emit()

    def work() -> None:
        pictures, problems = _read(paths, icc)
        try:
            easel._call.emit(lambda: _took(easel, doc, pictures, problems))
        except RuntimeError:                                      # (Easel has closed meanwhile)
            pass
    threading.Thread(target=work, daemon=True, name="easel-drop").start()


def _read(paths: list, icc: bytes) -> tuple:
    """([(name, picture)], [why one wasn't taken]), the pictures in the colours of `icc`."""
    pictures, problems, pixels = [], [], 0
    for path in paths[:MOST_AT_ONCE]:
        try:
            picture = huginn_dropin.read_picture(path)
            pixels += picture.image.width() * picture.image.height()
            if pixels > MOST_PIXELS_AT_ONCE:
                problems.append("The rest are too much to add at once.")
                break
            own = ez.embedded_profile(picture.image) or b""
            pictures.append((picture.name, in_colours_of(picture.image.convertToFormat(ez.FMT), own, icc)))
        except huginn_dropin.Refused as err:
            problems.append(str(err))
        except Exception as err:                                  # noqa: BLE001  (a damaged file can fail in any way at all)
            problems.append(f"“{huginn_dropin.shown_name(path)}” couldn't be added: {err}")
    if len(paths) > MOST_AT_ONCE:
        problems.append(f"Up to {MOST_AT_ONCE} pictures can be added at once.")
    return pictures, problems


def in_colours_of(image, own: bytes, wanted: bytes):
    """A picture with the profile `own`, in the colours of a document with `wanted` (none: sRGB), so it looks the same there."""
    if own == wanted or (huginn_colour.same_as_srgb(own) and huginn_colour.same_as_srgb(wanted)):
        return image
    return huginn_colour.convert_qimage(image, own, wanted, "relative").convertToFormat(ez.FMT)


def colour_from_screen(easel, seen: QColor) -> QColor:
    """A colour taken from the screen, which is in sRGB, as the open picture writes it."""
    icc = (easel.doc.icc if easel.doc else None) or b""
    if huginn_colour.same_as_srgb(icc):
        return seen
    dot = QImage(1, 1, ez.FMT)
    dot.fill(seen)
    return in_colours_of(dot, b"", icc).pixelColor(0, 0)


def _took(easel, doc, pictures: list, problems: list) -> None:
    easel.busy = ""
    if easel.doc is not doc:
        easel.said.emit("That picture was closed before the new one could be added to it.", True)
    else:
        if pictures:
            place(easel, pictures)
        if problems:
            more_of_them = f" ({len(problems) - 1} more couldn't be added either.)" if len(problems) > 1 else ""
            easel.said.emit(problems[0] + more_of_them, True)
    easel.changed.emit()


def place(easel, pictures: list) -> None:
    """Put pictures [(name, picture)] on the open one, in the middle, as smart objects. One step of Undo."""
    easel._push("Place")
    doc = easel.doc
    for k, (name, image) in enumerate(pictures):
        layer = ez.new_layer("pixel", name, 1, 1)
        layer.pop("image", None)
        scale = min(1.0, doc.w * SHARE_OF_CANVAS / image.width(), doc.h * SHARE_OF_CANVAS / image.height())
        where = more.smart_place(image, (doc.w - image.width()) / 2 + k * STEP, (doc.h - image.height()) / 2 + k * STEP)
        where.update(sx=scale, sy=scale)
        layer.update(kind="smart", source=image, place=where, sfilters=[])
        easel._insert(layer)
    easel._refresh()


def open_dropped(easel, path: str) -> None:
    """Open a file that was dropped. Easel's own reading is careful already, except that a drawing may show other files of
    this computer: fine for one the person chose themselves, not for one that came from anywhere."""
    if path.lower().endswith(".svg"):
        try:
            huginn_dropin.check_drawing(huginn_dropin.shown_name(path), huginn_dropin.read_file(path, huginn_dropin.MOST_DRAWING_BYTES))
        except huginn_dropin.Refused as err:
            easel.said.emit(str(err), True)
            return
    easel.open(path)


# ---------------------------------------------------------------- going out
def _as_it_looks(easel):
    """The open picture as it is on the screen now, to be worked on by a thread; None when none is open."""
    if easel.doc is None:
        return None
    if easel._drag is not None:
        easel._settle()                                           # (in the middle of a stroke: as far as it got)
    if easel._xform is not None:
        easel.applyTransform()
    return easel.doc.still()


def drag_out(easel, ticket: int) -> None:
    """Have the whole picture written as a PNG for a drag, with its layers in one and its colour profile in it."""
    still = _as_it_looks(easel)
    if still is not None:
        now = f"{easel._doc_key} {easel._sid} {still.state}"      # (the same until something in the picture changes)
        easel.drag_shelf.put(ticket, now, f"{easel.suggestedName()}.png", still.export)


def copy_whole(easel) -> None:
    """Copy the whole picture, all its layers as one (Ctrl+C copies the layer, or what's selected on it)."""
    still = _as_it_looks(easel)
    if still is None:
        return

    def work() -> None:
        try:
            image = still.flattened()
            if still.icc:                                         # (the clipboard has no room for a profile)
                image = huginn_colour.to_srgb(image, still.icc)
        except Exception:                                         # noqa: BLE001  (said below, as a picture that isn't there)
            image = QImage()
        try:
            easel._call.emit(lambda: _copied(easel, image))
        except RuntimeError:                                      # (Easel has closed meanwhile)
            pass
    threading.Thread(target=work, daemon=True, name="easel-copy").start()


def _copied(easel, image) -> None:
    if image.isNull():
        easel.said.emit("The picture couldn't be copied.", True)
        return
    QGuiApplication.clipboard().setImage(image)
    easel._copied_at = (0, 0)                                     # (pasted back, it goes where it was)
    easel.said.emit("Copied the whole picture. Paste it in another app.", False)
