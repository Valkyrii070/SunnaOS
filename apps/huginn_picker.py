"""Open… and Save… for any Huginn app: the desktop's own windows (Huginn's, through the desktop portal), asked from QML.

    Picker.open("Open a document", [["Documents", "*.odt *.docx *.md *.txt"]], function (paths) { ... })
    Picker.openFolder("Choose a sync folder", function (paths) { ... })
    Picker.save("Export the drawing", "Drawing.png", [["PNG picture", "*.png"], ["JPEG picture", "*.jpg *.jpeg"]],
                function (path, problem) { if (path) Backend.exportTo(path); else if (problem) toast.say(problem, true) })

Open gives the chosen paths: an empty list if nothing was chosen, or if there's no portal to ask.

Save gives one path, or "" with nothing to do. `problem` is "" when the person closed the window, or else a sentence to
show them. Picker writes nothing: the app does, to exactly that path. If there's a file there, the person was asked in the
Save window and said Replace. The app goes by the path's ending for the kind of file to write.
"""
from __future__ import annotations

import fnmatch
import os
import re
import secrets
import stat
import sys
import urllib.parse
import weakref

import shiboken6
from PySide6.QtCore import QObject, Slot
from PySide6.QtQml import QJSValue

from huginn_portal_name import said_who

PORTAL = ("org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop", "org.freedesktop.portal.FileChooser")
CHOSEN, CLOSED = 0, 1                    # the portal's answers; anything else means its window stopped working
NAME_BYTES = 255                         # the longest file name Linux takes

NO_WINDOW = "The Save window couldn't be opened, so nothing was saved."
WINDOW_STOPPED = "The Save window stopped before you chose a place, so nothing was saved."
ELSEWHERE = "Sunna can't save straight to that address. Choose a folder on this computer."
NOT_A_FILE = "That isn't a place a file can be saved. Choose another name or folder."
NO_FOLDER = "That folder isn't there any more. Choose another one."
CANT_LOOK = "Sunna can't reach that folder. Choose another one."
IN_A_DEMO = "This is a demo, so nothing is saved."


class BadPlace(Exception):
    """An answer that can't be saved to. Its text is the sentence to show."""


def file_filters(kinds) -> list:
    """[["PNG picture", "*.png"], …] as the portal takes it: [(name, [(0, "*.png"), …]), …], where 0 says a name pattern."""
    rows = []
    for kind in kinds or []:
        name, patterns = (list(kind) + ["", ""])[:2]
        globs = [(0, g) for g in str(patterns).split()]
        if globs:
            rows.append((str(name), globs))
    return rows


def plain_ending(globs: list) -> str:
    """The ending a kind's first simple pattern asks for ("*.png" gives ".png"), or "" when none is that simple."""
    for _type, glob in globs:
        if re.fullmatch(r"\*(\.[A-Za-z0-9_-]+)+", glob):
            return glob[1:]
    return ""


def safe_name(suggested: str, kinds: list) -> str:
    """The suggested name as a name and nothing more: no folder, nothing unprintable, never empty and not too long."""
    name = str(suggested).rsplit("/", 1)[-1]
    name = "".join(c for c in name if c.isprintable()).strip()
    if name in ("", ".", ".."):
        name = "Untitled" + (plain_ending(kinds[0][1]) if kinds else "")
    stem, ending = os.path.splitext(name)
    while len((stem + ending).encode()) > NAME_BYTES and stem:
        stem = stem[:-1]
    return stem + ending if stem else "Untitled"


def saved_path(uris) -> str:
    """The one path in the portal's answer, or BadPlace. The answer comes from another program, so nothing in it is trusted."""
    if not isinstance(uris, list) or len(uris) != 1 or not isinstance(uris[0], str):
        raise BadPlace(NOT_A_FILE)
    try:
        address = urllib.parse.urlsplit(uris[0])
    except ValueError:
        raise BadPlace(NOT_A_FILE) from None
    if address.scheme != "file" or address.netloc not in ("", "localhost"):
        raise BadPlace(ELSEWHERE)
    if address.query or address.fragment:                   # a real ? or # in a name comes as %3F or %23
        raise BadPlace(NOT_A_FILE)
    try:
        path = urllib.parse.unquote_to_bytes(address.path).decode()
    except UnicodeDecodeError:                              # QML's text can't hold such a name: it would reach another file
        raise BadPlace(NOT_A_FILE) from None
    parts = path.split("/")
    if not path.startswith("/") or "\0" in path or not parts[-1] or "." in parts or ".." in parts:
        raise BadPlace(NOT_A_FILE)
    check_place(path)
    return path


def check_place(path: str) -> None:
    """BadPlace unless it's a file, or nothing yet in a folder that's there (so not a folder, a device or a pipe)."""
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            raise BadPlace(NOT_A_FILE)
    except FileNotFoundError:
        if not os.path.isdir(os.path.dirname(path)):
            raise BadPlace(NO_FOLDER) from None
    except OSError:
        raise BadPlace(CANT_LOOK) from None


def missing_ending(path: str, kinds: list, chosen) -> str:
    """The ending to add to a name typed without one, or "" when it's fine as it is. `chosen` is the kind picked in the window."""
    name = os.path.basename(path).lower()
    if not kinds or any(fnmatch.fnmatchcase(name, glob.lower()) for _name, globs in kinds for _type, glob in globs):
        return ""
    if os.path.lexists(path):                               # this very file was chosen, and replacing it agreed to
        return ""
    return plain_ending(next((globs for label, globs in kinds if label == chosen), kinds[0][1]))


class Picker(QObject):
    def __init__(self, engine, app: str = ""):
        super().__init__()
        self._engine, self._app, self._waiting = weakref.ref(engine), app, {}     # (weak: the app tears the engine down first)

    @Slot(str, "QVariantList", QJSValue)
    def open(self, title: str, filters, done: QJSValue) -> None:
        self._open(title, filters, done)

    @Slot(str, "QVariantList", QJSValue)
    def openMany(self, title: str, filters, done: QJSValue) -> None:
        self._open(title, filters, done, multiple=True)

    @Slot(str, QJSValue)
    def openFolder(self, title: str, done: QJSValue) -> None:
        """Choose a folder (Settings › Sync's sync folder): the paths list holds the one chosen."""
        self._open(title, [], done, directory=True)

    @Slot(str, str, "QVariantList", QJSValue)
    def save(self, title: str, suggestedName: str, kinds, done: QJSValue) -> None:
        """Ask where to save. The notes at the top of this file say what `done` gets."""
        if self._in_demo():
            self._answer(done, "", IN_A_DEMO)
            return
        kinds = file_filters(kinds)
        self._ask_save(title, safe_name(suggestedName, kinds), kinds, done)

    def _open(self, title: str, filters, done: QJSValue, multiple: bool = False, directory: bool = False) -> None:
        from gi.repository import GLib
        options = self._kind_options(file_filters(filters))
        options["multiple"] = GLib.Variant("b", multiple)
        if directory:
            options["directory"] = GLib.Variant("b", True)

        def answered(code, results):
            uris = results.get("uris", []) if code == CHOSEN else []
            self._answer(done, [urllib.parse.unquote(urllib.parse.urlparse(u).path) for u in uris if u.startswith("file://")])
        self._request("OpenFile", title, options, answered)

    def _ask_save(self, title: str, name: str, kinds: list, done: QJSValue, folder: str = "", as_typed: str = "") -> None:
        """Opens the Save window. folder: where it starts. as_typed: a path that was already asked about without its ending."""
        from gi.repository import GLib
        options = self._kind_options(kinds)
        options["current_name"] = GLib.Variant("s", name)
        if folder:
            options["current_folder"] = GLib.Variant("ay", os.fsencode(folder) + b"\0")

        def answered(code, results):
            if code != CHOSEN:
                problem = {None: NO_WINDOW, CLOSED: ""}.get(code, WINDOW_STOPPED)
                self._answer(done, "", problem)
                return
            try:
                path = saved_path(results.get("uris"))
            except BadPlace as why:
                self._answer(done, "", str(why))
                return
            ending = "" if path == as_typed else missing_ending(path, kinds, (results.get("current_filter") or [""])[0])
            if ending and os.path.lexists(path + ending):
                # With its ending it's a file that's already there, which the Save window didn't ask about. So the window
                # opens again with the whole name, and asks. If the ending is taken off again, the name is kept as typed.
                self._ask_save(title, os.path.basename(path) + ending, kinds, done, os.path.dirname(path), as_typed=path)
                return
            self._answer(done, path + ending, "")
        self._request("SaveFile", title, options, answered)

    @staticmethod
    def _kind_options(kinds: list) -> dict:
        from gi.repository import GLib
        if not kinds:
            return {}
        return {"filters": GLib.Variant("a(sa(us))", kinds), "current_filter": GLib.Variant("(sa(us))", kinds[0])}

    def _request(self, method: str, title: str, options: dict, answered) -> None:
        """Asks the portal, and calls answered(code, results) once. The code is None when there was no portal to ask."""
        try:
            from gi.repository import Gio, GLib
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except Exception as err:                                  # noqa: BLE001 (no bus: nothing to ask)
            print("picker:", err, file=sys.stderr)
            answered(None, {})
            return
        token = "huginn" + secrets.token_hex(6)
        sender = bus.get_unique_name().lstrip(":").replace(".", "_")
        handle = f"/org/freedesktop/portal/desktop/request/{sender}/{token}"
        options = {**options, "handle_token": GLib.Variant("s", token), "modal": GLib.Variant("b", True)}

        def finish(code, results):
            sub = self._waiting.pop(handle, None)
            if sub is None:                                       # already answered
                return
            bus.signal_unsubscribe(sub)
            answered(code, results)

        def responded(_c, _s, _p, _i, _sig, params):
            finish(*params.unpack())
        self._waiting[handle] = bus.signal_subscribe(PORTAL[0], "org.freedesktop.portal.Request", "Response", handle, None,
                                                     Gio.DBusSignalFlags.NONE, responded)

        def asked(source, result):
            try:
                source.call_finish(result)
            except GLib.Error as err:                             # no portal running: say nothing was chosen
                print("picker: the desktop portal didn't answer:", err.message, file=sys.stderr)
                finish(None, {})
        said_who(bus, lambda: bus.call(PORTAL[0], PORTAL[1], PORTAL[2], method, GLib.Variant("(ssa{sv})", ("", title, options)), None,
                                       Gio.DBusCallFlags.NONE, -1, None, asked))

    def _living_engine(self):
        """The app's engine, or None once it has closed (an answer can still come after that)."""
        engine = self._engine()
        return engine if engine is not None and shiboken6.isValid(engine) else None

    def _in_demo(self) -> bool:
        engine = self._living_engine()
        return bool(engine is not None and engine.rootContext().contextProperty("demo"))

    def _answer(self, done: QJSValue, *what) -> None:
        engine = self._living_engine()
        if engine is None or done is None or not done.isCallable():
            return
        result = done.call([engine.toScriptValue(value) for value in what])
        if result.isError():                                      # the page that asked may be gone by now
            print("picker: the answer couldn't be given:", result.toString(), file=sys.stderr)
