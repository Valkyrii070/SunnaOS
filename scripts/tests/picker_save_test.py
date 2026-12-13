#!/usr/bin/env python3
"""Picker.save: an app asks where to save through the one Save window (backlog 155).

The real Picker, asked from a real QML page, over a message bus of its own. At the other end is a stand-in for the desktop
portal that uses the Save window's own code (huginn_portal.Chooser), or sends whatever bad answer a check wants.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/picker_save_test.py .       (not as root; needs dbus-daemon)
"""
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import quote

if os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")
ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
tmp = Path(tempfile.mkdtemp(prefix="picker-save-"))
home = tmp / "home"
(home / "Pictures").mkdir(parents=True)
(home / "rt").mkdir(mode=0o700)
os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "c"), XDG_DATA_HOME=str(home / "d"), XDG_CACHE_HOME=str(home / "k"),
                  XDG_STATE_HOME=str(home / "s"), XDG_RUNTIME_DIR=str(home / "rt"), QT_QPA_PLATFORM="offscreen")
sys.path[:0] = [str(ROOT / "apps"), str(ROOT / "shell")]
bus_process = subprocess.run(["dbus-daemon", "--session", "--fork", "--print-address=1", "--print-pid=1"], capture_output=True, text=True, check=True)
os.environ["DBUS_SESSION_BUS_ADDRESS"], bus_pid = bus_process.stdout.split()[:2]

from gi.repository import Gio, GLib  # noqa: E402
from PySide6.QtCore import Q_ARG, QCoreApplication, QMetaObject  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402

import huginn_picker as hp  # noqa: E402
import huginn_portal  # noqa: E402

app = QGuiApplication([])
PICTURES = home / "Pictures"
KINDS = [["PNG picture", "*.png"], ["JPEG picture", "*.jpg *.jpeg"]]
passed = failed = 0


def check(what, good, extra=""):
    global passed, failed
    passed, failed = passed + bool(good), failed + (not good)
    print("ok  " if good else "FAIL", what, "" if good else str(extra)[:400], flush=True)


def pump(until=lambda: False, seconds=0.4):
    """Lets Qt and the message bus work until something is so, or the time is up."""
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        QCoreApplication.processEvents()
        GLib.MainContext.default().iteration(False)
        time.sleep(0.002)


class Desktop:
    """The desktop portal's place on the bus. Each question is kept, and `answer` says what comes back."""
    XML = """<node><interface name="org.freedesktop.portal.FileChooser">
      <method name="SaveFile"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="a{sv}" direction="in"/>
        <arg type="o" direction="out"/></method>
      <method name="OpenFile"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="a{sv}" direction="in"/>
        <arg type="o" direction="out"/></method></interface></node>"""

    def __init__(self):
        self.bus = Gio.DBusConnection.new_for_address_sync(
            os.environ["DBUS_SESSION_BUS_ADDRESS"],
            Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
        self.bus.register_object(hp.PORTAL[1], Gio.DBusNodeInfo.new_for_xml(self.XML).interfaces[0], self._asked, None, None)
        self.questions, self.handles = [], []
        self.chooser = huginn_portal.Chooser()
        self.chooser.finished.connect(self._window_answered)
        self.answer = None
        self.own(True)

    def own(self, yes):
        args = GLib.Variant("(su)", (hp.PORTAL[0], 0)) if yes else GLib.Variant("(s)", (hp.PORTAL[0],))
        self.bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName" if yes else "ReleaseName",
                           args, None, Gio.DBusCallFlags.NONE, -1, None)

    def _asked(self, _bus, sender, _path, _iface, method, params, reply):
        _parent, title, options = params.unpack()
        handle = f"/org/freedesktop/portal/desktop/request/{sender[1:].replace('.', '_')}/{options['handle_token']}"
        self.handles.append((sender, handle))
        self.questions.append((method, title, options))
        reply.return_value(GLib.Variant("(o)", (handle,)))
        if callable(self.answer):                           # a person at the real Save window
            self.chooser.ask("save", "", title, options)
            self.answer(self.chooser)
        elif self.answer is not None:
            self.respond(*self.answer)

    def _window_answered(self, code, results):
        self.respond(code, results)

    def respond(self, code, results):
        sender, handle = self.handles[-1]
        packed = {k: v if isinstance(v, GLib.Variant) else GLib.Variant("as", v) if k == "uris" else GLib.Variant("s", v) for k, v in results.items()}
        self.bus.emit_signal(sender, handle, "org.freedesktop.portal.Request", "Response", GLib.Variant("(ua{sv})", (code, packed)))


class Page:
    """A small app page with a Picker, which keeps what it's told."""
    QML = """import QtQuick
    Item { property var told: []; property var opened: null
      function askOpen() { Picker.open("Open a picture", [["Pictures", "*.png"]], function (paths) { opened = paths }) }
      function ask(name, kinds) { Picker.save("Export the drawing", name, kinds, function (path, problem) { told = told.concat([[path, problem]]) }) } }"""

    def __init__(self, demo=False):
        self.engine = QQmlApplicationEngine()
        self.picker = hp.Picker(self.engine, "easel")
        self.engine.rootContext().setContextProperty("Picker", self.picker)
        self.engine.rootContext().setContextProperty("demo", demo)
        self.engine.loadData(self.QML.encode())
        self.item = self.engine.rootObjects()[0]

    def told(self):
        told = self.item.property("told")
        return told.toVariant() if hasattr(told, "toVariant") else told

    def ask(self, name="Drawing.png", kinds=KINDS, seconds=3.0):
        """Asks, and gives the one answer: [path, problem], or None when nothing was said."""
        before = len(self.told())
        QMetaObject.invokeMethod(self.item, "ask", Q_ARG("QVariant", name), Q_ARG("QVariant", kinds))
        pump(lambda: len(self.told()) > before, seconds)
        pump(seconds=0.05)                                  # (a second answer would be a fault)
        said = self.told()[before:]
        if len(said) > 1:
            check("an answer is given once", False, said)
        return said[0] if said else None


def files():
    """Everything in the pictures folder, with what's in it: Picker must never change this."""
    return {p.name: p.read_bytes() for p in PICTURES.iterdir() if p.is_file()}


def at_window(*names, folder=PICTURES):
    """A person at the Save window: goes to the folder, then says each name in turn, one for each time it opens. A name
    with a ! at its end says yes to replacing."""
    left = list(names)

    def person(chooser):
        chooser.open(str(folder))
        name = left.pop(0)
        said = chooser.save(name.rstrip("!"))
        seen.append((name, said))
        if said == "exists" and name.endswith("!"):
            chooser.replace()
        elif said:
            chooser.cancel()
    seen.clear()
    return person


seen = []
try:
    desk, page = Desktop(), Page()

    # ---- what's asked of the portal
    desk.answer = at_window("Boat.png")
    got = page.ask()
    method, title, options = desk.questions[-1]
    check("it asks the portal's SaveFile, with the title and the name", (method, title, options["current_name"]) == ("SaveFile", "Export the drawing", "Drawing.png"))
    check("and the kinds, the first one chosen", [f[0] for f in options["filters"]] == ["PNG picture", "JPEG picture"] and options["current_filter"][0] == "PNG picture")
    check("a new name comes back as a whole path", got == [str(PICTURES / "Boat.png"), ""], got)
    check("and nothing is made there: that's the app's to do", files() == {})

    # ---- the suggested name
    for given, want in (("../x.png", "x.png"), ("/etc/x", "x"), ("a/b/", "Untitled.png"), ("", "Untitled.png"), ("  ", "Untitled.png"), ("..", "Untitled.png"),
                        (".", "Untitled.png"), ("tab\there\n.png", "tabhere.png"), ("Été 😀.png", "Été 😀.png")):
        desk.answer = (1, {})
        page.ask(given)
        check(f"the suggested name {given!r} is put as {want!r}", desk.questions[-1][2]["current_name"] == want, desk.questions[-1][2]["current_name"])
    desk.answer = (1, {})
    page.ask("é" * 300 + ".png")
    long_name = desk.questions[-1][2]["current_name"]
    check("one that's too long is cut and keeps its ending", len(long_name.encode()) <= 255 and long_name.endswith("é.png"), long_name)
    check("a NUL in one is left out", hp.safe_name("a\0b.png", []) == "ab.png")

    # ---- replacing
    (PICTURES / "Old.png").write_bytes(b"keep me")
    desk.answer = at_window("Old.png")
    check("an existing file, and No: nothing comes back", page.ask() == ["", ""] and seen == [("Old.png", "exists")], seen)
    desk.answer = at_window("Old.png!")
    check("an existing file, and Replace: that file comes back", page.ask() == [str(PICTURES / "Old.png"), ""], page.told()[-1:])
    check("Picker itself leaves it alone", files() == {"Old.png": b"keep me"}, files())

    # ---- endings
    desk.answer = at_window("Photo")
    check("a name without an ending gets the kind's", page.ask() == [str(PICTURES / "Photo.png"), ""], page.told()[-1:])
    desk.answer = at_window("Photo.JPG")
    check("one of the kinds' endings is kept, capitals or not", page.ask() == [str(PICTURES / "Photo.JPG"), ""], page.told()[-1:])
    desk.answer = at_window("v1.2")
    check("a dot in the name isn't taken for an ending", page.ask() == [str(PICTURES / "v1.2.png"), ""], page.told()[-1:])
    desk.answer = at_window("Team")
    check("an ending with a dash in it is added too", page.ask(kinds=[["VS Code workspace", "*.code-workspace"]]) == [str(PICTURES / "Team.code-workspace"), ""],
          page.told()[-1:])

    def picks_jpeg(chooser):
        chooser.open(str(PICTURES))
        chooser.setFilter(1)
        chooser.save("Photo")
    desk.answer = picks_jpeg
    check("the ending is the kind's that was picked in the window", page.ask() == [str(PICTURES / "Photo.jpg"), ""], page.told()[-1:])
    desk.answer = at_window("Photo")
    check("with no kinds, the name stays as typed", page.ask(kinds=[]) == [str(PICTURES / "Photo"), ""], page.told()[-1:])
    desk.answer = at_window("Photo")
    check("and with a kind that takes anything", page.ask(kinds=[["Any file", "*"]]) == [str(PICTURES / "Photo"), ""], page.told()[-1:])

    asked = len(desk.questions)
    desk.answer = at_window("Old", "Old.png")
    check("an ending that would land on an existing file: it's asked about, and No means no", page.ask() == ["", ""] and seen == [("Old", ""), ("Old.png", "exists")], seen)
    again = desk.questions[-1][2]
    check("the window opens again in that folder with the whole name", len(desk.questions) == asked + 2 and again["current_name"] == "Old.png"
          and huginn_portal.bytes_path(again["current_folder"]) == str(PICTURES), again)
    desk.answer = at_window("Old", "Old.png!")
    check("and Replace means yes", page.ask() == [str(PICTURES / "Old.png"), ""], page.told()[-1:])
    desk.answer = at_window("Old", "Old")
    check("the ending taken off twice: the name as typed, which is free", page.ask() == [str(PICTURES / "Old"), ""], page.told()[-1:])
    (PICTURES / "Plain").write_bytes(b"plain")
    desk.answer = at_window("Plain!")
    check("a file without an ending that was asked about is that file", page.ask() == [str(PICTURES / "Plain"), ""], page.told()[-1:])
    os.symlink(PICTURES / "nowhere", PICTURES / "Link.png")
    desk.answer = at_window("Link", "Link.png")
    page.ask()
    check("a broken link counts as something there", len(seen) == 2, seen)

    # ---- answers that can't be trusted
    os.mkfifo(PICTURES / "pipe.png")
    os.symlink("/dev/null", PICTURES / "device.png")
    here = "file://" + quote(str(PICTURES))
    for what, uris, why in (
            ("a remote address", ["sftp://server/Boat.png"], hp.ELSEWHERE), ("another computer", ["file://server/share/Boat.png"], hp.ELSEWHERE),
            ("a web address", ["https://example.org/Boat.png"], hp.ELSEWHERE), ("a bare path", [str(PICTURES / "Boat.png")], hp.ELSEWHERE),
            ("part of a path", ["file:Boat.png"], hp.NOT_A_FILE), ("a folder", [here], hp.NOT_A_FILE), ("a folder with a /", [here + "/"], hp.NOT_A_FILE),
            ("a device", ["file:///dev/null"], hp.NOT_A_FILE), ("a link to a device", [here + "/device.png"], hp.NOT_A_FILE), ("a pipe", [here + "/pipe.png"], hp.NOT_A_FILE),
            ("a NUL", [here + "/Boat%00.png"], hp.NOT_A_FILE), ("a way up", [here + "/../x.png"], hp.NOT_A_FILE), ("a hidden way up", [here + "/%2e%2e/x.png"], hp.NOT_A_FILE),
            ("a question mark", [here + "/a.png?x"], hp.NOT_A_FILE), ("a name that isn't text", [here + "/%ff.png"], hp.NOT_A_FILE),
            ("a broken address", ["file://[x/Boat.png"], hp.NOT_A_FILE), ("a folder that's gone", [here + "/gone/Boat.png"], hp.NO_FOLDER),
            ("a file as a folder", [here + "/Old.png/Boat.png"], hp.CANT_LOOK), ("nothing", [], hp.NOT_A_FILE), ("two", [here + "/a.png", here + "/b.png"], hp.NOT_A_FILE)):
        desk.answer = (0, {"uris": uris})
        got = page.ask()
        check(f"{what}: refused, with a plain sentence", got == ["", why], got)
    desk.answer = (0, {})
    check("no address at all: refused", page.ask() == ["", hp.NOT_A_FILE])
    desk.answer = (0, {"uris": "file:///tmp/x"})
    check("an answer of the wrong kind: refused", page.ask() == ["", hp.NOT_A_FILE], page.told()[-1:])
    desk.answer = (0, {"uris": [here + "/50%25%20%23%3F.png"]})
    check("odd signs in a name are the name's own", page.ask() == [str(PICTURES / "50% #?.png"), ""], page.told()[-1:])

    # ---- when it goes wrong
    desk.answer = (1, {})
    check("closing the window says nothing", page.ask() == ["", ""])
    desk.answer = (2, {})
    check("the window stopping is said plainly", page.ask() == ["", hp.WINDOW_STOPPED])
    desk.answer = at_window("Boat.png")
    page.ask()
    desk.respond(0, {"uris": [here + "/Again.png"]})
    before = len(page.told())
    pump()
    check("a second answer to the same question is ignored", len(page.told()) == before)

    closing = Page()
    desk.answer = None                                      # nobody has answered yet
    check("until there's an answer, nothing is said", closing.ask(seconds=0.2) is None)
    closing.item.deleteLater()
    pump()
    desk.respond(0, {"uris": [here + "/Late.png"]})
    pump()
    check("an answer after the page is gone does nothing", not closing.picker._waiting)
    closing = Page()
    closing.ask(seconds=0.2)
    closing.engine.deleteLater()
    pump()
    desk.respond(0, {"uris": [here + "/Late.png"]})
    pump()
    check("nor after the whole app has closed", not closing.picker._waiting)

    desk.own(False)
    check("no portal: a plain sentence", page.ask() == ["", hp.NO_WINDOW], page.told()[-1:])
    asked = len(desk.questions)
    desk.own(True)
    desk.answer = at_window("Boat.png")
    check("a demo saves nothing and asks nobody", Page(demo=True).ask() == ["", hp.IN_A_DEMO] and len(desk.questions) == asked)

    # ---- Open still works as it did, as it shares the asking
    desk.answer = (0, {"uris": [here + "/Old.png"]})
    QMetaObject.invokeMethod(page.item, "askOpen")
    pump(seconds=0.5)
    opened = page.item.property("opened")
    method, title, options = desk.questions[-1]
    check("Picker.open asks and answers as before", method == "OpenFile" and options["multiple"] is False and options["filters"][0][0] == "Pictures"
          and (opened.toVariant() if hasattr(opened, "toVariant") else opened) == [str(PICTURES / "Old.png")], opened)
    check("after all this, no file was made, changed or removed", files() == {"Old.png": b"keep me", "Plain": b"plain"}, files())
finally:
    os.kill(int(bus_pid), signal.SIGTERM)
    shutil.rmtree(tmp, ignore_errors=True)
print(f"{passed} passed, {failed} failed")
sys.stdout.flush()
os._exit(1 if failed else 0)
