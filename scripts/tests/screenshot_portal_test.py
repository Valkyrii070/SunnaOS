#!/usr/bin/env python3
"""The Screenshot app and the desktop portal, on a D-Bus of their own.

1. The app reads the portal's real answer. (It asked through Qt, which gave the answer's details in a form Python can't
   read, so every picture ended as "No screenshot was taken.", although the portal had taken it.)
2. The portal's helper hears that a question was closed while it waited its turn. (It opened a window for nobody, which
   kept every later question from any app waiting.)
3. The portal is told which app asks. (Without a name the question was "Allow Apps to Take Screenshots?", and its answer was
   kept for every program without one.)

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/screenshot_portal_test.py .       (not as root; needs dbus-daemon)
"""
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("not as root")
ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
home = Path(tempfile.mkdtemp(prefix="screenshot-portal-"))
bus_process = subprocess.run(["dbus-daemon", "--session", "--fork", "--print-address=1", "--print-pid=1"], capture_output=True, text=True, check=True)
address, bus_pid = bus_process.stdout.split()[:2]
os.environ.update(HOME=str(home), XDG_RUNTIME_DIR=str(home), XDG_CACHE_HOME=str(home / "cache"), XDG_CONFIG_HOME=str(home / "config"),
                  DBUS_SESSION_BUS_ADDRESS=address, WAYLAND_DISPLAY="wayland-of-a-test", HUGINN_COMPOSITOR="1")
sys.path[:0] = [str(ROOT / "apps"), str(ROOT / "shell")]

from gi.repository import Gio, GLib  # noqa: E402
from PySide6.QtCore import QObject, Signal  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

import huginn_portal  # noqa: E402
from huginn_app_screenshot import Capture  # noqa: E402

PORTAL = ("org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop")
app = QGuiApplication([])
app.setDesktopFileName("huginn-screenshot")
passed = failed = 0


def check(what, good, extra=""):
    global passed, failed
    passed, failed = passed + bool(good), failed + (not good)
    print("ok  " if good else "FAIL", what, "" if good else extra, flush=True)


def until(done, seconds=4.0):
    end = time.monotonic() + seconds
    while not done() and time.monotonic() < end:
        app.processEvents()
        GLib.MainContext.default().iteration(False)
        time.sleep(0.005)
    return done()


def connection():
    """A connection of its own, as another program would have."""
    flags = Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
    return Gio.DBusConnection.new_for_address_sync(address, flags, None, None)


# ---------------------------------------------------------------- 1. the app, with a stand-in portal
PORTAL_XML = """<node><interface name="org.freedesktop.portal.Screenshot"><method name="Screenshot">
  <arg type="s" direction="in"/><arg type="a{sv}" direction="in"/><arg type="o" direction="out"/></method></interface></node>"""
REGISTRY_XML = """<node><interface name="org.freedesktop.host.portal.Registry"><method name="Register">
  <arg type="s" direction="in"/><arg type="a{sv}" direction="in"/></method></interface></node>"""
portal_side, asked, answers, names = connection(), [], [], {}


def portal_call(conn, sender, _path, _iface, _method, params, inv):
    _window, options = params.unpack()
    asked.append(options)
    asked_by.append(names.get(sender, ""))
    answer = answers.pop(0)
    if answer is None:
        inv.return_dbus_error("org.freedesktop.DBus.Error.Failed", "not today")
        return
    handle = f"/org/freedesktop/portal/desktop/request/{sender[1:].replace('.', '_')}/{options['handle_token']}"
    inv.return_value(GLib.Variant("(o)", (handle,)))
    conn.emit_signal(sender, handle, "org.freedesktop.portal.Request", "Response", GLib.Variant("(ua{sv})", answer))


def register_call(_conn, sender, _path, _iface, _method, params, inv):
    if sender in names:
        inv.return_dbus_error("org.freedesktop.DBus.Error.Failed", "Connection already associated with an application ID")
        return
    names[sender] = params.unpack()[0]
    inv.return_value(None)


asked_by = []                                                 # the app the portal would name in "Allow … to Take Screenshots?"
portal_side.register_object(PORTAL[1], Gio.DBusNodeInfo.new_for_xml(REGISTRY_XML).interfaces[0], register_call, None, None)
portal_side.register_object(PORTAL[1], Gio.DBusNodeInfo.new_for_xml(PORTAL_XML).interfaces[0], portal_call, None, None)
portal_side.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
                      GLib.Variant("(su)", (PORTAL[0], 4)), None, 0, 3000, None)


def take(answer, choose=False):
    """What the app has after the portal gave this answer: the picture, and what it told the person."""
    capture, said = Capture(), []
    capture.failed.connect(said.append)
    answers.append(answer)
    capture.take(choose, 0)
    check("…the app stops waiting", until(lambda: not capture._busy))
    return capture._image, said


picture = home / "My picture.png"
image, said = take((0, {"uri": GLib.Variant("s", picture.as_uri())}))
check("the portal's picture is shown", image == str(picture) and not said, (image, said))
check("the whole screen is asked for without a question", asked[-1].get("interactive") is False, asked[-1])
take((0, {"uri": GLib.Variant("s", picture.as_uri())}), choose=True)
check("an area is asked for with one", asked[-1].get("interactive") is True, asked[-1])
image, said = take((1, {}))
check("cancelled: no picture, and nothing to say", not image and not said, (image, said))
for what, answer in (("a failure", (2, {})), ("an answer with no picture", (0, {})), ("a picture that isn't a name", (0, {"uri": GLib.Variant("u", 7)})),
                     ("a picture on the web", (0, {"uri": GLib.Variant("s", "https://example.org/a.png")}))):
    image, said = take(answer)
    check(f"{what}: says so", not image and said == ["No screenshot was taken."], (image, said))
image, said = take(None)
check("the portal refuses: Qt is tried instead, once", bool(image) != bool(said) and len(said) < 2, (image, said))

check("the portal knew which app asked, every time", asked_by == ["huginn-screenshot"] * len(asked_by) and len(asked_by) == 8, asked_by)


# each of the others that asks through GLib: the colour panel and Picker
import huginn_colour_panel  # noqa: E402
import huginn_picker  # noqa: E402
import huginn_portal_name  # noqa: E402

for module in (huginn_colour_panel, huginn_picker):
    check(f"{module.__name__} says who asks", module.said_who is huginn_portal_name.said_who)
named = []
app.setDesktopFileName("huginn-nobody")
quiet = connection()                                          # (its own connection, and a portal that's too old to know the question)
huginn_portal_name.REGISTRY = ("org.freedesktop.DBus", "/nowhere", "org.freedesktop.host.portal.Registry")
huginn_portal_name.said_who(quiet, lambda: named.append("asked"))
check("a portal that can't hear a name is still asked, once", until(lambda: named) and named == ["asked"], named)


# ---------------------------------------------------------------- 2. the portal's helper, and questions waiting their turn
class Chooser(QObject):
    """Stands in for the Open window: notes whose question is showing."""
    finished = Signal(int, dict)

    def __init__(self):
        super().__init__()
        self.shown, self.showing = [], ""

    def ask(self, _mode, app_id, _title, _options):
        self.shown.append(app_id)
        self.showing = app_id

    def cancel(self):
        if self.showing:
            self.showing = ""
            self.finished.emit(1, {})


chooser, helper_side, app_side = Chooser(), connection(), connection()
portal = huginn_portal.Portal(chooser, helper_side)
replies = {}


def ask(name):
    def replied(conn, result):
        replies[name] = conn.call_finish(result).unpack()
    app_side.call(helper_side.get_unique_name(), huginn_portal.OBJECT, "org.freedesktop.impl.portal.FileChooser", "OpenFile",
                  GLib.Variant("(osssa{sv})", (f"/request/{name}", name, "", "Open", {})), None, 0, 5000, None, replied)


def close(name):
    app_side.call(helper_side.get_unique_name(), f"/request/{name}", "org.freedesktop.impl.portal.Request", "Close", None, None, 0, 5000, None, None)


for name in ("first", "second", "third"):
    ask(name)
until(lambda: len(portal.queue) == 2)
check("one question shows, two wait", chooser.shown == ["first"] and len(portal.queue) == 2, (chooser.shown, portal.queue))
check("the Open window has its own name for the desktop, which keeps its size", app.desktopFileName() == "huginn-files-chooser", app.desktopFileName())
close("second")
check("one closed while it waits is answered as cancelled", until(lambda: "second" in replies) and replies["second"] == (1, {}), replies)
check("the one showing stays", chooser.showing == "first" and "first" not in replies, (chooser.showing, replies))
close("first")
check("closing the one showing lets the next one open", until(lambda: chooser.showing == "third"), (chooser.showing, chooser.shown))
check("the closed one never opened a window", chooser.shown == ["first", "third"], chooser.shown)
chooser.cancel()
check("every question was answered", until(lambda: len(replies) == 3) and portal.current is None and not portal.queue, replies)
ask("first")
check("the same name can be asked again", until(lambda: chooser.showing == "first"), chooser.shown)

chooser.cancel()
shown_as = []
prompt = Chooser()
prompt.ask_access = lambda *_what: shown_as.append(app.desktopFileName())
portal.helpers["prompt"] = prompt
app_side.call(helper_side.get_unique_name(), huginn_portal.OBJECT, "org.freedesktop.impl.portal.Access", "AccessDialog",
              GLib.Variant("(osssssa{sv})", ("/request/may", "", "", "Allow?", "", "", {})), None, 0, 5000, None, None)
check("a question has another (the Open window came back at its size)", until(lambda: shown_as) and shown_as == ["huginn-files-question"], shown_as)
real = huginn_portal.Chooser()
real._app = "org.example.Photo_tool"
check("the Open window says the app's name, not its id", real.app == "Photo Tool", real.app)

os.kill(int(bus_pid), signal.SIGTERM)
print(f"{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
