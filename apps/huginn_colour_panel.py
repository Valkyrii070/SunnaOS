"""What ColourPanel.qml needs from the computer: the colours used lately, in any app; typed colours read; and one taken from
anywhere on the screen.

    self._colours = Colours(self, demo)
    colours = Property(QObject, lambda self: self._colours, constant=True)         # then ColourPanel { colours: Backend.colours }

The recent colours are one small file for all the apps. Two that run at once each keep what the other added, as it's read,
changed and written under its lock. Whatever is in it, typed, or answered by the portal is checked to be a colour first, and
comes out as "#rrggbb" (or "#aarrggbb" when it's partly see-through).
"""
import math
import os
import re
import secrets
import sys
import threading
from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtGui import QColor

import huginn_store
from huginn_portal_name import said_who

MOST_RECENT = 16
PORTAL = ("org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop", "org.freedesktop.portal.Screenshot")


def recent_file() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "huginn" / "colours.json"


# ---------------------------------------------------------------- reading a colour
def read_colour(text) -> str:
    """A colour as someone types it: #1b2, 11bb22, #11bb22, rgb(17, 187, 34), hsl(126, 83%, 40%) or a name. "" if it isn't one."""
    said = str(text).strip().lower()[:64]
    if re.fullmatch(r"[0-9a-f]{3}|[0-9a-f]{6}", said):
        said = "#" + said
    numbers = re.fullmatch(r"(rgb|hsl)a?\(([^()]*)\)", said)
    colour = _from_numbers(numbers[1], re.split(r"[\s,]+", numbers[2].strip())) if numbers else QColor(said)
    if not colour.isValid():
        return ""
    return colour.name(QColor.NameFormat.HexArgb) if colour.alpha() < 255 else colour.name()


def _from_numbers(kind: str, parts: list) -> QColor:
    """rgb's three numbers up to 255, or hsl's degrees and two percentages. QColor() (not a colour) when they aren't that."""
    if len(parts) != 3 or not all(re.fullmatch(r"\d{1,3}(\.\d+)?%?", part) for part in parts):
        return QColor()
    a, b, c = (float(part.rstrip("%")) for part in parts)
    if kind == "rgb":
        return QColor(round(a), round(b), round(c)) if max(a, b, c) <= 255 and "%" not in "".join(parts) else QColor()
    return QColor.fromHslF((a % 360) / 360, b / 100, c / 100) if max(b, c) <= 100 else QColor()


def from_portal(answer) -> QColor:
    """The colour in the portal's answer: red, green and blue from 0 to 1, in sRGB. QColor() when it's anything else."""
    if not isinstance(answer, (tuple, list)) or len(answer) != 3:
        return QColor()
    if not all(isinstance(part, float) and math.isfinite(part) and 0 <= part <= 1 for part in answer):
        return QColor()
    return QColor.fromRgbF(*answer)


# ---------------------------------------------------------------- for the panel
class Colours(QObject):
    recentChanged = Signal()
    picked = Signal(int, str)                                     # the ticket asked with, and the colour; "" when none was taken
    trouble = Signal(str)
    _found = Signal(list)                                         # (from a thread to the window's own)

    def __init__(self, parent=None, demo: bool = False, from_screen=None):
        """`from_screen(colour)`: the app's own way of writing a QColor seen on the screen, when its document has other
        colours than the screen's (Easel)."""
        super().__init__(parent)
        self._demo, self._from_screen = demo, from_screen or QColor.name
        self._recent = []
        self._waiting = {}                                        # the portal's answers being waited for
        self._found.connect(self._took)

    recent = Property("QStringList", lambda self: self._recent, notify=recentChanged)

    @Slot(str, result=str)
    def read(self, text: str) -> str:
        return read_colour(text)

    # ------------------------------------------------------------ used lately
    @Slot()
    def look(self) -> None:
        """The panel has come up: what the other apps have added since is read."""
        self._on_thread(lambda: _sound(huginn_store.read_json(recent_file(), kind=dict)))

    @Slot(str)
    def used(self, colour: str) -> None:
        """A colour was chosen: it comes first from now on."""
        colour = read_colour(colour)
        if not colour or self._recent[:1] == [colour]:
            return
        self._took(_first(colour, self._recent))                  # (at once here; the file follows)
        self._on_thread(lambda: _sound(huginn_store.update_json(
            recent_file(), lambda kept: {**kept, "recent": _first(colour, _sound(kept))}, damaged=lambda _why: {})))

    def _on_thread(self, work) -> None:
        if self._demo:
            return

        def run() -> None:
            try:
                found = work()
            except (OSError, ValueError, huginn_store.Damaged) as err:       # (only what it remembers is lost, so it isn't said)
                print("recent colours:", err, file=sys.stderr)
                return
            try:
                self._found.emit(found)
            except RuntimeError:                                  # (the app has closed meanwhile)
                pass
        threading.Thread(target=run, name="recent-colours").start()

    def _took(self, recent: list) -> None:
        if recent != self._recent:
            self._recent = recent
            self.recentChanged.emit()

    # ------------------------------------------------------------ from the screen
    @Slot(int)
    def fromScreen(self, ticket: int) -> None:
        """Have the person click a colour anywhere on the screen. `picked` says which, with this ticket."""
        try:
            from gi.repository import Gio, GLib
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except Exception as err:                                  # noqa: BLE001  (no bus: nothing to ask)
            self._no_portal(ticket, err)
            return
        token = "huginn" + secrets.token_hex(6)
        handle = f"/org/freedesktop/portal/desktop/request/{bus.get_unique_name().lstrip(':').replace('.', '_')}/{token}"

        def stop_waiting() -> None:
            waiting = self._waiting.pop(handle, None)
            if waiting is not None:
                bus.signal_unsubscribe(waiting)

        def answered(_bus, _sender, _path, _interface, _signal, params) -> None:
            stop_waiting()
            code, results = params.unpack()
            colour = from_portal(results.get("color")) if code == 0 else QColor()
            self.picked.emit(ticket, self._from_screen(colour) if colour.isValid() else "")

        def asked(source, result) -> None:
            try:
                source.call_finish(result)
            except GLib.Error as err:
                stop_waiting()
                self._no_portal(ticket, err.message)
        self._waiting[handle] = bus.signal_subscribe(PORTAL[0], "org.freedesktop.portal.Request", "Response", handle, None,
                                                     Gio.DBusSignalFlags.NONE, answered)
        said_who(bus, lambda: bus.call(*PORTAL, "PickColor", GLib.Variant("(sa{sv})", ("", {"handle_token": GLib.Variant("s", token)})), None,
                                       Gio.DBusCallFlags.NONE, -1, None, asked))

    def _no_portal(self, ticket: int, why) -> None:
        print("colour from the screen:", why, file=sys.stderr)
        self.picked.emit(ticket, "")
        self.trouble.emit("A colour can't be taken from the screen just now.")


def _sound(kept) -> list:
    """The colours in what the file holds, whatever else is there."""
    listed = kept.get("recent") if isinstance(kept, dict) else None
    colours = [read_colour(c) for c in listed if isinstance(c, str)] if isinstance(listed, list) else []
    return list(dict.fromkeys(c for c in colours if c))[:MOST_RECENT]


def _first(colour: str, recent: list) -> list:
    return [colour, *(c for c in recent if c != colour)][:MOST_RECENT]
