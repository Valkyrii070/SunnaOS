"""Huginn OS's session daemon: the background services Plasma used to provide, in one small process.

    Notifications   the session's notification server (org.freedesktop.Notifications): banners at the top right,
                    actions, replacing, Do Not Disturb and per-app choices from Settings › Notifications.
    Keys            volume, microphone, brightness, keyboard light, media and power keys, with an on-screen level.
                    In the KWin session they're registered with KWin's shortcut service (kglobalaccel); Huginn's
                    own compositor sends them over D-Bus instead (org.huginn.Session.Key).
    Power           Settings › Battery & Power carried out: dim, screen off, lock and sleep when idle (on battery or
                    plugged in), the lid, the power button (it asks), low and critical battery. Apps that ask the
                    screen to stay on (videos, calls) are listened to: org.freedesktop.PowerManagement.Inhibit, KDE's
                    PolicyAgent (which the screen locker and the portal forward to), and logind's idle inhibitors.
    Wi‑Fi           a NetworkManager secret agent: when a network needs its password, Huginn asks for it.
    Bluetooth       a BlueZ pairing agent: confirm the code on both devices, or type a PIN.

Everything is on D-Bus through Gio; the windows (banners, the level, the questions) are QML. In the KWin session
they're layer-shell surfaces; under Huginn's compositor they're ordinary windows that it places itself.

    python3 huginn_sessiond.py            the daemon (started by huginn-session-apps)
    python3 huginn_sessiond.py --demo     its windows with made-up content, for a look
"""
import argparse
import contextlib
import datetime as dt
import html
import json
import os
import sqlite3
import re
import shutil
import subprocess
import sys
import threading
import time
from contextlib import closing
from pathlib import Path

HERE = Path(__file__).resolve().parent
for shell_dir in (HERE.parent / "shell", Path("/usr/share/huginn-shell")):
    if (shell_dir / "huginn_shell.py").exists():
        sys.path.insert(0, str(shell_dir))
        break

from gi.repository import Gio, GLib  # noqa: E402
from PySide6.QtCore import Property, QFileSystemWatcher, QObject, QTimer, QUrl, Qt, Signal, Slot  # noqa: E402
from PySide6.QtGui import QGuiApplication, QIcon, QImage  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402

CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
STATE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "huginn"
RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp")
POWER_FILE = CONFIG / "huginn" / "power.json"
NOTIFY_FILE = CONFIG / "huginn-shell" / "notifications.json"
SYSFS = Path(os.environ.get("HUGINN_SYSFS") or "/sys/class")      # tests point this at a pretend /sys/class
TESTING = os.environ.get("HUGINN_SESSIOND_TEST") == "1"          # tests may answer questions over D-Bus
HISTORY = DATA / "huginn" / "notifications.jsonl"
CLEARED = DATA / "huginn" / "notifications-cleared"          # Clear all in the Control Centre: from when on it lists them
HISTORY_DAYS = 7                                            # Settings › Notifications › Keep a history (on): this long
# The installation drive's session: its account has no password, so nothing locks it by itself (asking still does).
LIVE = os.path.exists("/cdrom/casper/filesystem.squashfs")

POWER_DEFAULTS = {"ac": {"screenOff": 600, "sleep": 900}, "battery": {"screenOff": 300, "sleep": 600},
                  "lid": "1", "button": "16", "lockOnScreenOff": True, "low": 10, "critical": 5, "criticalAction": "2"}
# Settings stores PowerDevil's numbers, so files written before still mean the same
ACTIONS = {"0": "nothing", "1": "sleep", "2": "hibernate", "8": "shutdown", "16": "ask", "32": "lock", "64": "screenOff"}



def qt_runs_glib() -> bool:
    """Ubuntu's Qt runs GLib's loop itself, and GLib's sources (D-Bus) are served with Qt's events. Turning GLib's
    loop by hand from a Qt timer as well would run Qt's events inside Qt's events: a window drawn in the middle of
    drawing another, which can leave a surface waiting forever for its compositor."""
    from PySide6.QtCore import QAbstractEventDispatcher
    d = QAbstractEventDispatcher.instance()
    return d is not None and "Glib" in d.metaObject().className()

def power_settings() -> dict:
    try:
        saved = json.loads(POWER_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    out = json.loads(json.dumps(POWER_DEFAULTS))
    for k, v in saved.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k].update(v)
        else:
            out[k] = v
    return out


def action_of(code) -> str:
    code = str(code)
    return ACTIONS.get(code, code if code in ACTIONS.values() else "nothing")


def run(argv: list, timeout: float = 5) -> tuple:
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout
    except (OSError, subprocess.SubprocessError):
        return 127, ""


# ================================================================================================ D-Bus helpers
class Bus:
    """A Gio connection with a few conveniences: call, export, own a name, follow signals."""

    def __init__(self, kind):
        self.conn = Gio.bus_get_sync(kind, None) if not isinstance(kind, Gio.DBusConnection) else kind
        self.exported = []
        self.subs = []

    def call(self, name, path, iface, method, args=None, reply=None, timeout=4000, fds=None):
        try:
            if fds is not None:
                res, fdl = self.conn.call_with_unix_fd_list_sync(name, path, iface, method, args, GLib.VariantType(reply) if reply else None,
                                                                 Gio.DBusCallFlags.NONE, timeout, None, None)
                return res.unpack() if res else None, fdl
            res = self.conn.call_sync(name, path, iface, method, args, GLib.VariantType(reply) if reply else None, Gio.DBusCallFlags.NONE, timeout, None)
            return res.unpack() if res is not None else None
        except GLib.Error:
            return (None, None) if fds is not None else None

    def fire(self, name, path, iface, method, args=None, timeout=120000):
        """Call and don't wait (logind may stop to ask for a password first)."""
        self.conn.call(name, path, iface, method, args, None, Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION, timeout, None, None)

    def get(self, name, path, iface, prop, default=None):
        got = self.call(name, path, "org.freedesktop.DBus.Properties", "Get", GLib.Variant("(ss)", (iface, prop)), "(v)")
        return got[0] if got else default

    def export(self, path, xml, handler):
        node = Gio.DBusNodeInfo.new_for_xml(xml)
        for iface in node.interfaces:
            def call(conn, sender, p, i, method, params, inv, _h=handler):
                try:
                    out = _h(method, params.unpack(), inv, sender, i)
                except Exception as err:                      # noqa: BLE001  (an answer, never a hang)
                    inv.return_dbus_error("org.huginn.Session.Error", str(err))
                    return
                if out is not Ellipsis:                        # Ellipsis: the handler answers later itself
                    inv.return_value(out)
            self.exported.append(self.conn.register_object(path, iface, call, None, None))

    def own(self, name, replace=True):
        flags = Gio.BusNameOwnerFlags.ALLOW_REPLACEMENT | (Gio.BusNameOwnerFlags.REPLACE if replace else Gio.BusNameOwnerFlags.NONE)
        return Gio.bus_own_name_on_connection(self.conn, name, flags, None, None)

    def signal(self, path, iface, name, args):
        try:
            self.conn.emit_signal(None, path, iface, name, args)
        except GLib.Error:
            pass

    def follow(self, sender, iface, member, path, callback):
        self.subs.append(self.conn.signal_subscribe(sender, iface, member, path, None, Gio.DBusSignalFlags.NONE,
                                                    lambda c, s, p, i, m, params: callback(s, p, params.unpack())))

    def has(self, name) -> bool:
        got = self.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner", GLib.Variant("(s)", (name,)), "(b)")
        return bool(got and got[0])


NOTIFY_XML = """<node><interface name="org.freedesktop.Notifications">
  <method name="GetCapabilities"><arg type="as" direction="out"/></method>
  <method name="Notify"><arg type="s" name="app_name" direction="in"/><arg type="u" name="replaces_id" direction="in"/>
    <arg type="s" name="app_icon" direction="in"/><arg type="s" name="summary" direction="in"/><arg type="s" name="body" direction="in"/>
    <arg type="as" name="actions" direction="in"/><arg type="a{sv}" name="hints" direction="in"/><arg type="i" name="expire_timeout" direction="in"/>
    <arg type="u" direction="out"/></method>
  <method name="CloseNotification"><arg type="u" name="id" direction="in"/></method>
  <method name="GetServerInformation"><arg type="s" direction="out"/><arg type="s" direction="out"/><arg type="s" direction="out"/><arg type="s" direction="out"/></method>
  <signal name="NotificationClosed"><arg type="u"/><arg type="u"/></signal>
  <signal name="ActionInvoked"><arg type="u"/><arg type="s"/></signal>
  <signal name="NotificationReplied"><arg type="u"/><arg type="s"/></signal>
  <signal name="ActivationToken"><arg type="u"/><arg type="s"/></signal>
</interface></node>"""

SESSION_XML = """<node><interface name="org.huginn.Session">
  <method name="Key"><arg type="s" name="name" direction="in"/></method>
  <method name="Shown"><arg type="s" direction="out"/></method>
  <method name="Notifications"><arg type="s" direction="out"/></method>
  <method name="ClearNotifications"/>
  <method name="ClearHistory"/>
  <method name="Reload"/>
  <method name="Levels"><arg type="d" name="brightness" direction="out"/><arg type="d" name="volume" direction="out"/><arg type="b" name="muted" direction="out"/></method>
  <method name="SetBrightness"><arg type="d" name="level" direction="in"/></method>
  <method name="SetVolume"><arg type="d" name="level" direction="in"/></method>
  <method name="SetMuted"><arg type="b" name="muted" direction="in"/></method>
  <method name="SetDoNotDisturb"><arg type="b" name="on" direction="in"/></method>
  <method name="Do"><arg type="s" name="action" direction="in"/></method>
  <method name="Answer"><arg type="s" name="key" direction="in"/><arg type="s" name="text" direction="in"/><arg type="s" name="identity" direction="in"/></method>
  <property name="DoNotDisturb" type="b" access="read"/>
</interface></node>"""

INHIBIT_XML = """<node><interface name="org.freedesktop.PowerManagement.Inhibit">
  <method name="Inhibit"><arg type="s" name="application" direction="in"/><arg type="s" name="reason" direction="in"/><arg type="u" direction="out"/></method>
  <method name="UnInhibit"><arg type="u" name="cookie" direction="in"/></method>
  <method name="HasInhibit"><arg type="b" direction="out"/></method>
  <signal name="HasInhibitChanged"><arg type="b"/></signal>
</interface></node>"""

# org.freedesktop.ScreenSaver, as games (SDL, Wine), players and browsers ask it to keep the screen on: nobody
# answered it in Huginn's own session, so a game played with a controller (which the compositor never hears) let the
# screen dim, turn off and lock. Answered only on Huginn's compositor (KDE's screen locker answers it under KWin).
SCREENSAVER_XML = """<node><interface name="org.freedesktop.ScreenSaver">
  <method name="Inhibit"><arg type="s" name="application_name" direction="in"/><arg type="s" name="reason_for_inhibit" direction="in"/>
    <arg type="u" name="cookie" direction="out"/></method>
  <method name="UnInhibit"><arg type="u" name="cookie" direction="in"/></method>
  <method name="GetActive"><arg type="b" direction="out"/></method>
  <method name="SetActive"><arg type="b" name="e" direction="in"/><arg type="b" direction="out"/></method>
  <method name="GetActiveTime"><arg type="u" direction="out"/></method>
  <method name="GetSessionIdleTime"><arg type="u" direction="out"/></method>
  <method name="SimulateUserActivity"/>
  <method name="Lock"/>
  <signal name="ActiveChanged"><arg type="b"/></signal>
</interface></node>"""
POLICY_XML = """<node><interface name="org.kde.Solid.PowerManagement.PolicyAgent">
  <method name="AddInhibition"><arg type="u" name="types" direction="in"/><arg type="s" name="appName" direction="in"/>
    <arg type="s" name="reason" direction="in"/><arg type="u" direction="out"/></method>
  <method name="ReleaseInhibition"><arg type="u" name="cookie" direction="in"/></method>
  <method name="HasInhibition"><arg type="u" name="types" direction="in"/><arg type="b" direction="out"/></method>
</interface></node>"""

NM_AGENT_XML = """<node><interface name="org.freedesktop.NetworkManager.SecretAgent">
  <method name="GetSecrets"><arg type="a{sa{sv}}" name="connection" direction="in"/><arg type="o" name="connection_path" direction="in"/>
    <arg type="s" name="setting_name" direction="in"/><arg type="as" name="hints" direction="in"/><arg type="u" name="flags" direction="in"/>
    <arg type="a{sa{sv}}" direction="out"/></method>
  <method name="CancelGetSecrets"><arg type="o" name="connection_path" direction="in"/><arg type="s" name="setting_name" direction="in"/></method>
  <method name="SaveSecrets"><arg type="a{sa{sv}}" name="connection" direction="in"/><arg type="o" name="connection_path" direction="in"/></method>
  <method name="DeleteSecrets"><arg type="a{sa{sv}}" name="connection" direction="in"/><arg type="o" name="connection_path" direction="in"/></method>
</interface></node>"""

BT_AGENT_XML = """<node><interface name="org.bluez.Agent1">
  <method name="Release"/>
  <method name="RequestPinCode"><arg type="o" name="device" direction="in"/><arg type="s" direction="out"/></method>
  <method name="DisplayPinCode"><arg type="o" name="device" direction="in"/><arg type="s" name="pincode" direction="in"/></method>
  <method name="RequestPasskey"><arg type="o" name="device" direction="in"/><arg type="u" direction="out"/></method>
  <method name="DisplayPasskey"><arg type="o" name="device" direction="in"/><arg type="u" name="passkey" direction="in"/><arg type="q" name="entered" direction="in"/></method>
  <method name="RequestConfirmation"><arg type="o" name="device" direction="in"/><arg type="u" name="passkey" direction="in"/></method>
  <method name="RequestAuthorization"><arg type="o" name="device" direction="in"/></method>
  <method name="AuthorizeService"><arg type="o" name="device" direction="in"/><arg type="s" name="uuid" direction="in"/></method>
  <method name="Cancel"/>
</interface></node>"""

NM_NO_SECRETS = "org.freedesktop.NetworkManager.SecretAgent.NoSecrets"
NM_CANCELLED = "org.freedesktop.NetworkManager.SecretAgent.UserCanceled"
BT_REJECTED, BT_CANCELED = "org.bluez.Error.Rejected", "org.bluez.Error.Canceled"
KEY_NAMES = {   # our name → (Qt key, what it's called in KWin's shortcut list)
    "volumeUp": ("Key_VolumeUp", "Volume up"), "volumeDown": ("Key_VolumeDown", "Volume down"), "volumeMute": ("Key_VolumeMute", "Mute"),
    "micMute": ("Key_MicMute", "Mute the microphone"), "brightnessUp": ("Key_MonBrightnessUp", "Brighter screen"),
    "brightnessDown": ("Key_MonBrightnessDown", "Dimmer screen"), "keyboardLightUp": ("Key_KeyboardBrightnessUp", "Brighter keyboard"),
    "keyboardLightDown": ("Key_KeyboardBrightnessDown", "Dimmer keyboard"), "keyboardLight": ("Key_KeyboardLightOnOff", "Keyboard light on or off"),
    "power": ("Key_PowerOff", "Power button"), "sleep": ("Key_Sleep", "Sleep"), "suspend": ("Key_Suspend", "Sleep (suspend key)"),
    "playPause": ("Key_MediaTogglePlayPause", "Play or pause"), "play": ("Key_MediaPlay", "Play"), "pause": ("Key_MediaPause", "Pause"),
    "next": ("Key_MediaNext", "Next track"), "previous": ("Key_MediaPrevious", "Previous track"), "stop": ("Key_MediaStop", "Stop")}


# ================================================================================================ notifications
def strip_markup(text: str) -> str:
    """The body's simple markup (<b>, <i>, <a>, &amp;) as plain text: banners show text, not HTML."""
    text = re.sub(r"<br\s*/?>", "\n", text or "", flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    for a, b in (("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&apos;", "'"), ("&#39;", "'"), ("&amp;", "&")):
        text = text.replace(a, b)
    return text.strip()


def icon_url(name: str, cache: Path) -> str:
    """A URL QML can show for an icon given as a path, a file:// URL or a themed icon name."""
    if not name:
        return ""
    if name.startswith("file://"):
        return name
    if name.startswith("/"):
        return QUrl.fromLocalFile(name).toString() if os.path.isfile(name) else ""
    for folder in ("/usr/share/icons/hicolor/256x256/apps", "/usr/share/icons/hicolor/128x128/apps", "/usr/share/icons/hicolor/scalable/apps",
                   str(HERE.parent / "config/overlay/usr/share/icons/hicolor/256x256/apps"), "/usr/share/pixmaps"):
        for ext in (".png", ".svg"):
            f = Path(folder) / (name + ext)
            if f.is_file():
                return QUrl.fromLocalFile(str(f)).toString()
    if QIcon.hasThemeIcon(name):
        out = cache / f"icon-{re.sub(r'[^A-Za-z0-9_.-]', '_', name)}.png"
        if not out.exists():
            QIcon.fromTheme(name).pixmap(96, 96).save(str(out))
        return QUrl.fromLocalFile(str(out)).toString()
    return ""


def image_data(v, cache: Path, key: str) -> str:
    """The image-data hint (width, height, rowstride, has alpha, bits, channels, bytes) saved as a PNG."""
    try:
        w, h, stride, alpha, _bits, _ch, data = v
        img = QImage(bytes(data), w, h, stride, QImage.Format_RGBA8888 if alpha else QImage.Format_RGB888).copy()
        out = cache / f"image-{key}.png"
        img.save(str(out))
        return QUrl.fromLocalFile(str(out)).toString()
    except (TypeError, ValueError):
        return ""


QUIET_FLAG = Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp") / "huginn-busy-screen"


def busy_screen() -> bool:
    """The shell says something has the whole screen (a film or a game) or the screen is being shared."""
    try:
        return QUIET_FLAG.read_text(encoding="utf-8").strip() != ""
    except OSError:
        return False


def _app_colours() -> dict:
    try:
        from huginn_shell import app_colours
        return app_colours()
    except Exception:  # noqa: BLE001
        return {}


APP_COLOURS = _app_colours()


class Notifications(QObject):
    changed = Signal()

    def __init__(self, bus: Bus, demo: bool = False):
        super().__init__()
        self.bus, self._demo = bus, demo
        self._next = 1
        self._shown = []                      # banners on screen: dicts
        self._timers = {}
        self._default_actions = {}
        self._cache = RUNTIME / "huginn-notifications"
        self._cache.mkdir(parents=True, exist_ok=True)
        self._prefs = {}
        self._load_prefs()
        if bus:
            bus.export("/org/freedesktop/Notifications", NOTIFY_XML, self._call)
            bus.own("org.freedesktop.Notifications")

    def _load_prefs(self) -> None:
        try:
            self._prefs = json.loads(NOTIFY_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._prefs = {}

    def quiet(self) -> bool:
        """Do Not Disturb: switched on, or the scheduled hours (Settings › Notifications)."""
        p = self._prefs
        if p.get("dnd"):
            return True
        if p.get("focus"):
            now = time.strftime("%H:%M")
            a, b = p.get("from", "22:00"), p.get("to", "07:00")
            return (a <= now < b) if a < b else (now >= a or now < b)
        return False

    def set_quiet(self, on: bool) -> None:
        """Do Not Disturb on or off from the control centre: the same switch as Settings › Notifications."""
        self._prefs["dnd"] = on
        try:
            import huginn_store
            huginn_store.write_json(NOTIFY_FILE, self._prefs, mode=None, indent=1)
        except OSError:
            pass

    def _app_prefs(self, app: str, entry: str) -> dict:
        per = self._prefs.get("apps") or {}
        for key in (entry, "huginn-" + app.lower(), app.lower()):
            if key and key in per:
                return per[key]
        return {}

    def _call(self, method, args, inv, sender, iface):
        if method == "GetCapabilities":
            return GLib.Variant("(as)", (["body", "actions", "icon-static", "persistence", "body-hyperlinks", "inline-reply", "x-kde-urls"],))
        if method == "GetServerInformation":
            return GLib.Variant("(ssss)", ("Huginn", "Sunna OS", "0.1", "1.2"))
        if method == "CloseNotification":
            self.close(args[0], 3)
            return None
        if method == "Notify":
            return GLib.Variant("(u)", (self.notify(*args, sender=sender),))
        return None

    def notify(self, app, replaces, icon, summary, body, actions, hints, timeout, sender="", on_default=None) -> int:
        nid = replaces if replaces and any(n["id"] == replaces for n in self._shown) else self._next
        if nid == self._next:
            self._next += 1
        entry = str(hints.get("desktop-entry", "")) if hints else ""
        urgency = int(hints.get("urgency", 1)) if hints else 1
        mine = self._app_prefs(app, entry)
        img = ""
        if hints:
            for k in ("image-data", "image_data", "icon_data"):
                if k in hints:
                    img = image_data(hints[k], self._cache, str(nid))
                    break
            if not img:
                img = icon_url(str(hints.get("image-path") or hints.get("image_path") or ""), self._cache)
        key = entry.lower().replace(".desktop", "")
        colours = APP_COLOURS.get(key[7:] if key.startswith("huginn-") else key) or APP_COLOURS.get((app or "").lower()) or []
        category = str(hints.get("category", "")) if hints else ""
        item = {"id": nid, "app": app or "", "icon": img or icon_url(icon, self._cache) or icon_url(entry, self._cache),
                "colour": colours[0] if colours else "", "colourLight": colours[1] if len(colours) > 1 else "",
                "reply": "inline-reply" in actions[0::2], "replyHint": str(hints.get("x-kde-reply-placeholder-text", "")) if hints else "",
                "summary": summary or app or "", "body": strip_markup(body), "urgency": urgency, "time": time.strftime("%H:%M"),
                "actions": [{"key": actions[i], "label": actions[i + 1] or "Open"} for i in range(0, len(actions) - 1, 2) if actions[i] not in ("default", "inline-reply")],
                "hasDefault": "default" in actions[0::2], "resident": bool(hints.get("resident")) if hints else False,
                "sender": sender}
        if mine.get("allow") is False:
            return nid                                        # (not kept either: it used to go into the history first)
        # what a notification says is kept on disk only when you let it be shown (Show what it says: Never keeps
        # just that one came, from which app)
        self._remember(dict(item, summary=item["app"] or "Notification", body="", private=True) if self._prefs.get("previews", "always") == "never" else item)
        fresh = nid != replaces                               # a new one, not one changing (a download's progress)
        if fresh and not (self.quiet() and urgency < 2):
            self._sound(mine, hints or {}, urgency, category)
        if (self.quiet() and urgency < 2) or mine.get("banner") is False:
            return nid                                        # kept in the history, not shown
        if busy_screen() and urgency < 2 and category not in ("call", "call.incoming", "x-huginn.alarm", "alarm"):
            return nid                                        # a film or game full screen, or the screen shared: it waits in the Control Centre
        if self._private():                                   # Settings › Notifications › Show what it says: never (or locked)
            item = dict(item, summary=item["app"] or "Notification", body="Open the Control Centre to read it.", reply=False, private=True)
        self._shown = [n for n in self._shown if n["id"] != nid]
        if on_default is not None:
            self._default_actions[nid] = on_default
        self._shown.insert(0, item)
        apps = []                                             # three apps' piles at most on screen; the oldest steps aside
        for n in self._shown:
            if n["app"] not in apps:
                apps.append(n["app"])
        for old in [n for n in self._shown if n["app"] in apps[3:]] + [n for n in self._shown if n["app"] in apps[:3]][12:]:
            self._expire(old["id"])
        wait = 0 if urgency >= 2 else (timeout if timeout > 0 else 6500)
        self._arm(nid, wait)
        self.changed.emit()
        return nid

    def _private(self) -> bool:
        """Whether banners keep what a notification says to themselves (Settings › Notifications › Show what a
        notification says: "Never", or "When unlocked" while the screen is locked)."""
        how = self._prefs.get("previews", "always")
        if how == "never":
            return True
        if how == "unlocked" and self.bus:
            got = self.bus.call("org.huginn.Compositor", "/org/huginn/Compositor", "org.huginn.Compositor", "Locked", None, "(b)", timeout=500)
            return bool(got and got[0])
        return False

    def _sound(self, mine: dict, hints: dict, urgency: int, category: str) -> None:
        """A notification's sound: unless Settings › Notifications turned sounds off (for every app, or this one), or
        the app asked for none. The app's own sound if it named one, else Huginn's."""
        if self._demo or self._prefs.get("sounds") is False or mine.get("sound") is False or hints.get("suppress-sound"):
            return
        if category in ("call", "call.incoming", "x-huginn.alarm", "alarm"):
            return                                            # those ring with their own sound (Phone, Clock)
        try:
            import huginn_sounds
            own = str(hints.get("sound-file") or "")
            if own.startswith("file://"):
                own = own[7:]
            if not own and hints.get("sound-name"):
                own = huginn_sounds.find(f"{hints['sound-name']}.oga")
            player = shutil.which("pw-play")
            if own and os.path.isfile(own) and player:
                huginn_sounds.run([player, "--volume=0.8", own])
            else:
                huginn_sounds.play("message", 0.8 if urgency < 2 else 1.0)
        except Exception:                                     # noqa: BLE001  (a sound is never worth a lost notification)
            pass

    def _arm(self, nid: int, wait: int) -> None:
        t = self._timers.pop(nid, None)
        if t:
            t.stop()
        if wait > 0:
            t = QTimer(self, singleShot=True, interval=wait)
            t.timeout.connect(lambda n=nid: self.close(n, 1))
            t.start()
            self._timers[nid] = t

    def _expire(self, nid):
        self.close(nid, 1)

    @staticmethod
    def keeps_history() -> bool:
        try:
            cfg = json.loads((Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "huginn-shell" / "settings.json").read_text())
            return cfg.get("notifHistory", True) not in (False, "false")
        except (OSError, ValueError):
            return True

    def _remember(self, item: dict) -> None:
        """Every notification you allow goes here: the Control Centre lists the newest, its History all of the last week
        (or, with Keep a history off, the last day, for the Control Centre's list). The file is yours alone (it was
        readable by every account here), one line is added per notification, and the whole is tidied only now and
        then (it was read and written whole at every one, progress updates included)."""
        if self._demo:
            return
        try:
            HISTORY.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            row = json.dumps({k: item[k] for k in ("app", "summary", "body", "time", "icon")} | {"at": int(time.time())}
                             | ({"private": True} if item.get("private") else {}))
            fd = os.open(HISTORY, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as f:
                if os.fstat(f.fileno()).st_mode & 0o077:
                    os.fchmod(f.fileno(), 0o600)
                f.write(row + "\n")
            self._added = getattr(self, "_added", 0) + 1
            if self._added % 50 == 1:
                self._tidy_history()
        except OSError:
            pass

    def _tidy_history(self) -> None:
        """The history's last week (or day) and newest 300, written whole: at the first notification and every 50th."""
        lines = HISTORY.read_text(encoding="utf-8").splitlines()[-300:] if HISTORY.exists() else []
        oldest = int(time.time()) - (HISTORY_DAYS * 86400 if self.keeps_history() else 86400)
        kept = []
        for line in lines:
            try:
                if int(json.loads(line).get("at", 0)) >= oldest:
                    kept.append(line)
            except (ValueError, AttributeError):
                continue
        import huginn_store
        huginn_store.write_text(HISTORY, "".join(line + "\n" for line in kept), mode=0o600)

    def close(self, nid: int, reason: int) -> None:
        self._default_actions.pop(nid, None)
        t = self._timers.pop(nid, None)
        if t:
            t.stop()
        if any(n["id"] == nid for n in self._shown):
            self._shown = [n for n in self._shown if n["id"] != nid]
            self.changed.emit()
        if self.bus:
            self.bus.signal("/org/freedesktop/Notifications", "org.freedesktop.Notifications", "NotificationClosed", GLib.Variant("(uu)", (nid, reason)))

    shown = Property("QVariantList", lambda self: self._shown, notify=changed)

    @Slot(int, str)
    def invoke(self, nid: int, key: str) -> None:
        item = next((n for n in self._shown if n["id"] == nid), None)
        if item and key == "default":
            callback = self._default_actions.pop(nid, None)
            if callback is not None:
                callback()
        if self.bus:
            self.bus.signal("/org/freedesktop/Notifications", "org.freedesktop.Notifications", "ActionInvoked", GLib.Variant("(us)", (nid, key)))
        if item and not item.get("resident"):
            self.close(nid, 2)

    @Slot(int)
    def dismiss(self, nid: int) -> None:
        self.close(nid, 2)

    @Slot(int, str)
    def reply(self, nid: int, text: str) -> None:
        """A reply typed in the banner (apps that offer one: org.freedesktop.Notifications.NotificationReplied)."""
        if self.bus and text.strip():
            self.bus.signal("/org/freedesktop/Notifications", "org.freedesktop.Notifications", "NotificationReplied", GLib.Variant("(us)", (nid, text)))
        self.close(nid, 2)

    @Slot(str)
    def dismissApp(self, app: str) -> None:
        for n in [n for n in self._shown if n["app"] == app]:
            self.close(n["id"], 2)

    @Slot(int, bool)
    def hold(self, nid: int, held: bool) -> None:
        """The pointer is on a banner: it waits; when it leaves, it gives the reader a moment more."""
        item = next((n for n in self._shown if n["id"] == nid), None)
        if not item or item["urgency"] >= 2:
            return
        if held:
            t = self._timers.pop(nid, None)
            if t:
                t.stop()
        else:
            self._arm(nid, 3000)

    def history(self) -> str:
        try:
            return HISTORY.read_text(encoding="utf-8")
        except OSError:
            return ""


# ================================================================================================ levels: volume, brightness
def volume_get() -> tuple:
    code, out = run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"])
    m = re.search(r"Volume:\s*([\d.]+)", out)
    if code == 0 and m:
        return float(m.group(1)), "[MUTED]" in out
    code, out = run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"])
    m = re.search(r"(\d+)%", out)
    _, muted = run(["pactl", "get-sink-mute", "@DEFAULT_SINK@"])
    return (int(m.group(1)) / 100 if m else 0.0), "yes" in muted


def volume_change(step: float) -> None:
    if shutil.which("wpctl"):
        run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "0"])
        run(["wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", f"{abs(step) * 100:.0f}%{'+' if step > 0 else '-'}"])
    else:
        run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "0"])
        run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{'+' if step > 0 else '-'}{abs(step) * 100:.0f}%"])


def volume_set(level: float) -> None:
    level = max(0.0, min(1.0, level))
    if shutil.which("wpctl"):
        run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "0"])
        run(["wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", f"{level:.2f}"])
    else:
        run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "0"])
        run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{round(level * 100)}%"])


def volume_mute(muted: bool) -> None:
    if shutil.which("wpctl"):
        run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "1" if muted else "0"])
    else:
        run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "1" if muted else "0"])


def mute_toggle(source: bool = False) -> bool:
    if shutil.which("wpctl"):
        target = "@DEFAULT_AUDIO_SOURCE@" if source else "@DEFAULT_AUDIO_SINK@"
        run(["wpctl", "set-mute", target, "toggle"])
        _, out = run(["wpctl", "get-volume", target])
        return "[MUTED]" in out
    if source:
        run(["pactl", "set-source-mute", "@DEFAULT_SOURCE@", "toggle"])
        return "yes" in run(["pactl", "get-source-mute", "@DEFAULT_SOURCE@"])[1]
    run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"])
    return "yes" in run(["pactl", "get-sink-mute", "@DEFAULT_SINK@"])[1]


class Light:
    """A backlight (/sys/class/backlight) or the keyboard's (/sys/class/leds/*kbd_backlight*), changed through
    logind (no root needed for the person at the seat), or straight through sysfs where that's writable."""

    def __init__(self, bus: Bus, keyboard: bool = False, root: Path = SYSFS):
        self.bus = bus
        self.subsystem = "leds" if keyboard else "backlight"
        self.dev = None
        folder = root / self.subsystem
        found = sorted(folder.glob("*kbd_backlight*") if keyboard else folder.glob("*")) if folder.is_dir() else []
        rank = {"firmware": 0, "platform": 1, "raw": 2}
        if not keyboard:
            found.sort(key=lambda d: rank.get((d / "type").read_text().strip() if (d / "type").exists() else "raw", 3))
        self.dev = found[0] if found else None
        self.saved = None

    def ok(self) -> bool:
        return self.dev is not None

    def max(self) -> int:
        try:
            return max(1, int((self.dev / "max_brightness").read_text()))
        except (OSError, ValueError, TypeError):
            return 1

    def now(self) -> int:
        try:
            return int((self.dev / "brightness").read_text())
        except (OSError, ValueError, TypeError):
            return 0

    def set(self, value: int) -> None:
        if not self.dev:
            return
        value = max(0, min(self.max(), int(value)))
        done = self.bus and self.bus.call("org.freedesktop.login1", "/org/freedesktop/login1/session/auto", "org.freedesktop.login1.Session",
                                           "SetBrightness", GLib.Variant("(ssu)", (self.subsystem, self.dev.name, value)), timeout=2000) is not None
        if not done:
            try:
                (self.dev / "brightness").write_text(str(value))
            except OSError:
                pass

    def fraction(self) -> float:
        return self.now() / self.max() if self.dev else 0.0

    def step(self, delta: float, floor: int = 1) -> float:
        """Up or down by a share of the range (a screen never goes fully dark from the keys)."""
        m = self.max()
        if m <= 10:                                           # few steps (keyboard lights): one at a time
            self.set(self.now() + (1 if delta > 0 else -1))
        else:
            self.set(max(floor if self.subsystem == "backlight" else 0, round(self.now() + delta * m)))
        return self.fraction()


# ================================================================================================ the session
class CalendarAlerts:
    """Check the cached events each session, even when Calendar is closed."""

    def __init__(self, calendar, state, notify, clock=time.time):
        self.calendar, self.state, self.notify, self.clock = calendar, state, notify, clock
        self._stamp, self._events = None, []
        self._waiting = {}                                         # due, but not yet noted as said: (event, occurrence) → (event, day)

    def _read(self):
        try:
            st = self.calendar.stat()
            stamp = st.st_ino, st.st_mtime_ns, st.st_size
            if stamp != self._stamp:
                rows = json.loads(self.calendar.read_text(encoding="utf-8"))
                if not isinstance(rows, list):
                    return []
                self._events = [e for e in rows if isinstance(e, dict) and
                                all(isinstance(e.get(k), str) and e[k] for k in ("id", "date", "title"))]
                self._stamp = stamp
            return self._events
        except (OSError, ValueError):
            self._stamp, self._events = None, []
            return []

    def _due(self, now):
        from huginn_app_calendar import Calendar

        rows = self._read()
        if not rows:
            return
        emails = {}
        if any(e.get("declined_by") for e in rows):
            from huginn_accounts import read_list
            emails = {a["id"]: str(a.get("email") or "").casefold() for a in read_list()}
        replaced = {(e.get("account"), e["series"], e["instead_of"]) for e in rows if e.get("series") and e.get("instead_of")}
        today = dt.datetime.fromtimestamp(now).date()
        end = dt.datetime.fromtimestamp(now + max(Calendar.ALERT_MINUTES) * 60).date()
        for e in rows:
            alert = e.get("alert", 10)
            response = e.get("responseStatus") or {}
            status = str(e.get("status", "")).lower()
            if (not e.get("time") or e.get("isAllDay") or not alert or alert not in Calendar.ALERT_MINUTES or
                    status in ("cancelled", "canceled", "declined") or e.get("cancelled") or e.get("isCancelled") or
                    e.get("declined") or (isinstance(response, dict) and response.get("response") == "declined")):
                continue
            account = e.get("account")
            own = {emails.get(account)} if account else set(emails.values())
            if own.intersection(e.get("declined_by") or ()):
                continue
            try:
                start_time = dt.time.fromisoformat(e["time"])
                for day in dict.fromkeys((today, end)):
                    iso = day.isoformat()
                    if (account, e["id"], iso) in replaced:
                        continue
                    remaining = dt.datetime.combine(day, start_time).timestamp() - now
                    if 0 < remaining <= alert * 60 and Calendar._falls_on(e, day):
                        yield e, iso
            except (AttributeError, KeyError, ValueError, TypeError, OverflowError):
                continue

    def _claim(self, keys) -> set:
        """Note these as said, all or none. Gives back those that hadn't been: committed before anything is shown, so
        neither a crash nor another session says one again."""
        import huginn_store
        with closing(huginn_store.open_db(self.state, isolation_level=None)) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS alerted (event TEXT, day TEXT, PRIMARY KEY (event, day))")
            new = {key for key in keys if db.execute("INSERT OR IGNORE INTO alerted VALUES (?, ?)", key).rowcount}
            db.execute("COMMIT")
        return new

    def tick(self):
        """Say what's due. One that can't be noted now (the database is busy, the disk is full) waits for the next round;
        when its event has begun by then it's said all the same, noted or not."""
        due = {}
        for event, day in self._due(self.clock()):
            # An exception to a repeating event keeps its original occurrence identity if it moves.
            due[event.get("series") or event["id"], event.get("instead_of") or (day if event.get("repeat") else "")] = event, day
        late = {key: w for key, w in self._waiting.items() if key not in due and w[0] in self._events}
        self._waiting = {**late, **due}
        if not self._waiting:
            return
        try:
            new = self._claim(self._waiting)
            say, self._waiting = {key: w for key, w in self._waiting.items() if key in new}, {}
        except (OSError, sqlite3.Error) as err:
            print(f"calendar alerts: {err}", file=sys.stderr)
            if isinstance(err, sqlite3.DatabaseError) and not isinstance(err, sqlite3.OperationalError):
                import huginn_store
                huginn_store.set_aside(self.state)                 # (damaged: kept aside, and a new one next time)
                for log in ("-wal", "-shm"):
                    with contextlib.suppress(OSError):
                        self.state.with_name(self.state.name + log).unlink()
            say, self._waiting = late, due
        for event, day in say.values():                            # (with the database closed: showing one may take a while)
            self.notify(event, day)


class Session(QObject):
    """Keys, power, the agents and the windows' state, in one object the QML reads."""
    osdChanged = Signal()
    promptChanged = Signal()
    _calendarDue = Signal(object, object)  # (from the thread that looks for them)
    _calendar_round = None

    def __init__(self, session_bus: Bus, system_bus: Bus, notes: Notifications, demo: bool = False):
        super().__init__()
        self.sb, self.yb, self.notes, self._demo = session_bus, system_bus, notes, demo
        self._osd = {"kind": "", "level": 0.0, "muted": False, "text": ""}
        self._osd_timer = QTimer(self, singleShot=True, interval=1400, timeout=self._osd_hide)
        self._prompts = []                   # questions waiting: the first is shown
        self.screen = Light(system_bus)
        self.keyboard = Light(system_bus, keyboard=True)
        self.power = power_settings()
        self._stage = ""                     # "", "dim", "off", "slept"
        self._dimmed_from = None
        self._inhibits = {}                  # cookie → (sender, app, reason, types)
        self._cookie = 1
        self._lid_fd = self._key_fd = None
        self._battery_warned = ""
        self._compositor = False
        watcher = QFileSystemWatcher(self)
        for f in (POWER_FILE, NOTIFY_FILE):
            f.parent.mkdir(parents=True, exist_ok=True)
            watcher.addPath(str(f.parent))
        watcher.directoryChanged.connect(self.reload)
        self._watcher = watcher
        if demo:
            return
        if session_bus:
            session_bus.export("/org/huginn/Session", SESSION_XML, self._session_call)
            session_bus.own("org.huginn.Session")
            session_bus.export("/org/freedesktop/PowerManagement/Inhibit", INHIBIT_XML, self._inhibit_call)
            session_bus.own("org.freedesktop.PowerManagement.Inhibit", replace=False)
            session_bus.export("/org/kde/Solid/PowerManagement/PolicyAgent", POLICY_XML, self._policy_call)
            session_bus.own("org.kde.Solid.PowerManagement.PolicyAgent", replace=False)
            session_bus.follow("org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged", "/org/freedesktop/DBus", self._owner_changed)
            self._compositor = session_bus.has("org.huginn.Compositor")
            if not self._compositor:
                QTimer.singleShot(1500, self.register_keys)
            else:
                for path in ("/ScreenSaver", "/org/freedesktop/ScreenSaver"):
                    session_bus.export(path, SCREENSAVER_XML, self._screensaver_call)
                session_bus.own("org.freedesktop.ScreenSaver", replace=False)
        if system_bus:
            system_bus.export("/org/freedesktop/NetworkManager/SecretAgent", NM_AGENT_XML, self._nm_call)
            system_bus.export("/org/huginn/bluetooth/agent", BT_AGENT_XML, self._bt_call)
            system_bus.follow("org.freedesktop.UPower", "org.freedesktop.DBus.Properties", "PropertiesChanged", None, lambda *a: self.check_battery())
            system_bus.follow("org.freedesktop.UPower", "org.freedesktop.DBus.Properties", "PropertiesChanged", "/org/freedesktop/UPower", self._upower_changed)
            system_bus.follow("org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged", "/org/freedesktop/DBus", self._system_owner)
            QTimer.singleShot(500, self.register_agents)
            QTimer.singleShot(800, self.take_inhibitors)
        self._idle = QTimer(self, interval=2000, timeout=self.tick)
        self._idle.start()
        calendar = CalendarAlerts(DATA / "huginn" / "calendar.json", STATE / "calendar-alerts.sqlite3", self._calendarDue.emit)
        self._calendarDue.connect(self.calendar_note)
        self._calendar_timer = QTimer(self, interval=30000, timeout=lambda: self.calendar_tick(calendar))
        self._calendar_timer.start()
        QTimer.singleShot(0, lambda: self.calendar_tick(calendar))
        QTimer.singleShot(2000, self.keep_private)
        self._battery = QTimer(self, interval=60000, timeout=self.check_battery)
        self._battery.start()
        QTimer.singleShot(3000, self.check_battery)
        # night light on Huginn's own compositor (KWin keeps its own): every minute, and when Settings changes it
        self._night_sent = None
        self._night = QTimer(self, interval=60000, timeout=self.night_light)
        self._night.start()
        self._night_watch = QFileSystemWatcher([str(Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"))], self)
        self._night_watch.directoryChanged.connect(lambda *_: QTimer.singleShot(300, self.config_changed))
        # Settings › Privacy & Security › Empty the Trash by itself: a minute after signing in, then every six hours
        QTimer.singleShot(60000, self.empty_old_trash)
        self._trash = QTimer(self, interval=6 * 3600 * 1000, timeout=self.empty_old_trash)
        self._trash.start()
        QTimer.singleShot(2500, self.night_light)
        QTimer.singleShot(4000, self.keyboard_on_screen)
        # drives inside the computer opened in Files before (a Steam library on a second SSD): open again, before Steam looks
        QTimer.singleShot(1000, self.open_kept_drives)
        # the apps that were open, again (Settings › Desktop & Dock), then noting them as they change
        QTimer.singleShot(6000, self.reopen_apps)
        self._apps_timer = QTimer(self, interval=60000, timeout=self.note_apps)
        # back from Game Mode because it couldn't start: say why
        QTimer.singleShot(7000, self.game_mode_note)

    @staticmethod
    def keep_private() -> None:
        """Contacts, the calendar and the lists of accounts, where an earlier version left them readable by others."""
        try:
            from huginn_accounts import keep_private
            keep_private()
        except Exception as err:                                  # noqa: BLE001  (never in the way of the session)
            print(f"private files: {err}", file=sys.stderr)

    def calendar_tick(self, calendar) -> None:
        """Off the session's own thread: the database may have to be waited for. What's due comes back as calendarDue."""
        if self._calendar_round is None or not self._calendar_round.is_alive():
            self._calendar_round = threading.Thread(target=calendar.tick, name="calendar alerts", daemon=True)
            self._calendar_round.start()

    def calendar_note(self, event, day):
        from PySide6.QtCore import QProcess

        place = event.get("location")
        if isinstance(place, dict):
            place = place.get("displayName")
        body = event["time"]
        if place:
            body += " · " + str(place)
        page = f"event:{day}:{event['id']}"
        self.notes.notify("Calendar", 0, "huginn-calendar", event["title"], html.escape(body),
                          ["default", "Open Calendar"], {"desktop-entry": "huginn-calendar"}, 0,
                          on_default=lambda: QProcess.startDetached(sys.executable, [str(HERE / "huginn_app.py"), "calendar", "--page", page]))

    GAME_NOTES = {
        "no-steam": ("Game Mode needs Steam", "Install Steam from Valhalla (Games) › Get Steam, sign in to it once, then try Game Mode again."),
        "no-gamescope": ("Game Mode isn't installed", "gamescope, which Game Mode runs on, is missing. Software Update can put it back."),
        "failed": ("Game Mode couldn't start", "Steam or gamescope closed straight away, so you're back on the desktop. "
                   "Make a problem report in Settings › About to see why."),
    }

    def game_mode_note(self) -> None:
        f = GAME_NEXT.with_name("game-mode-note")
        try:
            why = f.read_text().strip()
            f.unlink()
        except OSError:
            return
        if why in self.GAME_NOTES:
            title, body = self.GAME_NOTES[why]
            self.notes.notify("Valhalla", 0, "huginn-games", title, body, [], {"desktop-entry": "huginn-games"}, 0)

    LAST_APPS = STATE / "last-apps.json"
    NOT_REOPENED = ("huginn-installer", "huginn-welcome", "huginn-authenticate")
    BOOT_ID = Path("/proc/sys/kernel/random/boot_id")    # new every time the computer starts

    def _boot_id(self) -> str:
        try:
            return self.BOOT_ID.read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def _shell_setting(self, key: str, default: str) -> str:
        try:
            data = json.loads((Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "huginn-shell" / "settings.json").read_text(encoding="utf-8"))
            return str(data.get(key, default))
        except (OSError, ValueError, AttributeError):
            return default

    def _open_apps(self) -> list:
        got = self.sb.call("org.huginn.Compositor", "/org/huginn/Compositor", "org.huginn.Compositor", "Windows", None, "(s)", timeout=2000) if self.sb else None
        try:
            wins = json.loads(got[0]).get("windows", []) if got else []
        except (ValueError, AttributeError):
            return []
        apps = []
        for w in wins:
            app = w.get("app") or ""
            if app and app not in apps and app not in self.NOT_REOPENED:
                apps.append(app)
        return apps

    def note_apps(self) -> None:
        """Which apps are open, every minute (and the last time before the session ends): for Reopen apps."""
        if not getattr(self, "_compositor", False) or LIVE:
            return
        apps = self._open_apps()
        try:
            self.LAST_APPS.parent.mkdir(parents=True, exist_ok=True)
            self.LAST_APPS.write_text(json.dumps({"apps": apps, "boot": self._boot_id()}), encoding="utf-8")
        except OSError:
            pass

    def _last_apps(self) -> list:
        """The apps noted last, if they were noted since the computer last started: signing out and back in, or the
        session coming back after the desktop restarted, reopens them; a restart of the computer starts clean. A list
        without the boot it was noted in (written before this check) counts as another boot."""
        try:
            data = json.loads(self.LAST_APPS.read_text(encoding="utf-8"))
            apps, boot = data.get("apps", []), data.get("boot")
        except (OSError, ValueError, AttributeError):
            return []
        now = self._boot_id()
        if not now or boot != now or not isinstance(apps, list):
            return []
        return [a for a in apps if isinstance(a, str) and a]

    def _launch_app(self, app: str) -> None:
        from gi.repository import Gio as _Gio
        try:
            info = _Gio.DesktopAppInfo.new(f"{app}.desktop") or _Gio.DesktopAppInfo.new(f"{app.lower()}.desktop")
            if info:
                info.launch([], None)
        except GLib.Error:
            pass

    def reopen_apps(self) -> None:
        """Signed in on Huginn's own compositor: the apps that were open last time, opened again (they open where
        they were, the compositor remembers that), unless Settings says not to or the computer has restarted since."""
        if getattr(self, "_compositor", False) and not LIVE and self._shell_setting("reopenApps", "true") == "true":
            for app in self._last_apps()[:12]:
                self._launch_app(app)
        self._apps_timer.start()

    def keyboard_on_screen(self) -> None:
        """Settings' on-screen keyboard, on Huginn's own compositor: Squeekboard (KWin starts its own)."""
        if not getattr(self, "_compositor", False) or not shutil.which("squeekboard"):
            return
        try:
            text = (Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "kwinrc").read_text(encoding="utf-8")
        except OSError:
            return
        if re.search(r"^InputMethod=\S", text, re.M):
            subprocess.Popen(["squeekboard"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    def config_changed(self) -> None:
        """Something in ~/.config changed (Settings): night light, and the screen lock's rules."""
        self._locks = None
        self.night_light()

    def empty_old_trash(self) -> None:
        """Things in the Trash longer than Settings › Privacy & Security says go for good (ktrashrc, as KDE keeps it:
        UseTimeLimit and Days, in the Trash folder's own group)."""
        trash = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "Trash"
        rc = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "ktrashrc"
        try:
            text = rc.read_text(encoding="utf-8")
        except OSError:
            return
        group, days, on = f"[{trash}]", 0, False
        inside = False
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("["):
                inside = line == group
            elif inside and "=" in line:
                k, _, v = line.partition("=")
                if k.strip() == "UseTimeLimit":
                    on = v.strip() == "true"
                elif k.strip() == "Days":
                    days = int(v.strip()) if v.strip().isdigit() else 0
        if not on or days <= 0:
            return
        removed = empty_trash_older(trash, days)
        if removed:
            print(f"huginn-sessiond: emptied {removed} things from the Trash older than {days} days", file=sys.stderr)

    def open_kept_drives(self) -> None:
        """Files remembers the drives inside the computer that were opened (Files' own files.json, keepDrives); they
        are opened again here, in the background, without a password prompt. Encrypted ones wait for Files."""
        import threading
        import huginn_drives as hdrives
        from huginn_store import Damaged
        prefs = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "huginn/files.json"

        def work():
            try:
                drives = hdrives.reopen_kept(prefs)
            except (Damaged, OSError) as err:
                print(f"huginn-sessiond: couldn't read remembered drives from Files. {err}", file=sys.stderr)
                return
            for uuid, path in drives:
                if not path:
                    print(f"huginn-sessiond: couldn't open the drive {uuid} kept open in Files", file=sys.stderr)
        threading.Thread(target=work, daemon=True, name="kept-drives").start()

    def night_light(self) -> None:
        """Settings › Displays' night light ([NightColor] in kwinrc, which KWin reads too), as a colour temperature for
        Huginn's compositor: warm from the evening time to the morning one (\"Automatic\" has no location here, so
        20:00 to 06:00), easing in and out over half an hour; 6500 K is off."""
        if not getattr(self, "_compositor", False) or not self.sb:
            return
        import configparser
        rc = configparser.ConfigParser(strict=False, interpolation=None)
        rc.optionxform = str
        try:
            rc.read(Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "kwinrc", encoding="utf-8")
        except (configparser.Error, OSError):
            pass
        night = rc["NightColor"] if rc.has_section("NightColor") else {}
        kelvin = 6500
        if night.get("Active", "false") == "true":
            warm = int(night.get("NightTemperature", "4500") or 4500)
            mode = night.get("Mode", "Automatic")
            if mode == "Constant":
                kelvin = warm
            else:
                times = (night.get("EveningBeginFixed", "2000"), night.get("MorningBeginFixed", "0600")) if mode == "Times" else ("2000", "0600")
                eve, morn = (int(t[:2]) * 60 + int(t[2:4]) for t in (re.sub(r"\D", "", x).zfill(4) for x in times))
                if mode != "Times":                     # "Sunset to sunrise": where the time zone's city is
                    try:
                        import huginn_sun
                        sun = huginn_sun.today()
                    except Exception:                   # noqa: BLE001
                        sun = None
                    if sun:
                        morn, eve = sun[0], sun[1]
                now = time.localtime()
                m = now.tm_hour * 60 + now.tm_min
                after_eve = (m - eve) % 1440            # minutes since the evening began
                to_morn = (morn - m) % 1440             # minutes until morning
                night_len = (morn - eve) % 1440
                if after_eve < night_len:               # it's night
                    k = min(1.0, after_eve / 30, to_morn / 30)
                    kelvin = round(6500 - (6500 - warm) * k)
        if kelvin != self._night_sent:
            self._night_sent = kelvin
            self.sb.call("org.huginn.Compositor", "/org/huginn/Compositor", "org.huginn.Compositor", "NightLight",
                         GLib.Variant("(u)", (kelvin,)), timeout=1000)

    # ---------------------------------------------------------------- settings
    @Slot()
    def reload(self, *_):
        self.power = power_settings()
        self.notes._load_prefs()
        self.take_inhibitors()

    def _session_call(self, method, args, inv, sender, iface):
        if method == "Key":
            self.key(args[0])
            return None
        if method == "Notifications":
            return GLib.Variant("(s)", (self.notes.history(),))
        if method == "Shown":                                 # what's on screen now: banners, the level, a question
            return GLib.Variant("(s)", (json.dumps({"banners": self.notes._shown, "osd": self._osd, "prompt": self.prompt}),))
        if method == "Answer" and TESTING:                    # tests only: answer the question on screen
            if self._prompts:
                self.answer(self._prompts[0][0]["uid"], args[0], args[1], args[2])
            return None
        if method == "Levels":                                # the control centre's sliders (-1: no screen light here)
            level, muted = volume_get()
            return GLib.Variant("(ddb)", (self.screen.fraction() if self.screen.ok() else -1.0, float(level), bool(muted)))
        if method == "SetBrightness":
            if self.screen.ok():
                self._dimmed_from = None
                self.screen.set(max(1, round(float(args[0]) * self.screen.max())))
            return None
        if method == "SetVolume":
            volume_set(float(args[0]))
            return None
        if method == "SetMuted":
            volume_mute(bool(args[0]))
            return None
        if method == "SetDoNotDisturb":
            self.notes.set_quiet(bool(args[0]))
            return None
        if method == "Do":                                    # the start menu's power row: someone at the computer asked
            if args[0] in ("lock", "sleep", "hibernate", "restart", "shutdown", "signout", "gamemode"):
                self.do(args[0], interactive=True)
            return None
        if method == "ClearNotifications":                   # Clear all: the list empties; the history stays, if it's kept
            try:
                if self.notes.keeps_history():
                    CLEARED.parent.mkdir(parents=True, exist_ok=True)
                    CLEARED.write_text(str(int(time.time())), encoding="utf-8")
                else:
                    HISTORY.unlink()
            except OSError:
                pass
            return None
        if method == "ClearHistory":
            for f in (HISTORY, CLEARED):
                try:
                    f.unlink()
                except OSError:
                    pass
            return None
        if method == "Reload":
            self.reload()
            return None
        if method == "Get":
            return GLib.Variant("(v)", (GLib.Variant("b", self.notes.quiet()),))
        return None

    # ---------------------------------------------------------------- keys
    def register_keys(self) -> None:
        """Ask KWin's shortcut service for the hardware keys (as Plasma's own services did)."""
        if not self.sb:
            return
        comp = ["huginn-session", "", "Sunna OS", ""]
        for name, (qt_key, label) in KEY_NAMES.items():
            key = getattr(Qt.Key, qt_key, None)
            if key is None:
                continue
            action = [comp[0], name, comp[2], label]
            self.sb.call("org.kde.kglobalaccel", "/kglobalaccel", "org.kde.KGlobalAccel", "doRegister", GLib.Variant("(as)", (action,)))
            for flags in (1, 2):                              # IsDefault, then SetPresent (a person's own choice wins)
                self.sb.call("org.kde.kglobalaccel", "/kglobalaccel", "org.kde.KGlobalAccel", "setShortcut",
                             GLib.Variant("(asaiu)", (action, [int(key.value) if hasattr(key, "value") else int(key)], flags)), "(ai)")
        self.sb.follow("org.kde.kglobalaccel", "org.kde.kglobalaccel.Component", "globalShortcutPressed", None,
                       lambda s, p, a: self.key(a[1]) if a and a[0] == "huginn-session" else None)

    @Slot(str)
    def key(self, name: str) -> None:
        if name in ("volumeUp", "volumeDown"):
            volume_change(0.05 if name == "volumeUp" else -0.05)
            level, muted = volume_get()
            self.osd("volume", level, muted)
            try:                                              # Settings › Sound › "Play a sound when the volume changes"
                import huginn_sounds
                if not muted and huginn_sounds.settings().get("volumeFeedback", True):
                    huginn_sounds.play("volume", 1.0)
            except Exception:                                 # noqa: BLE001
                pass
        elif name == "volumeMute":
            muted = mute_toggle()
            self.osd("volume", volume_get()[0], muted)
        elif name == "micMute":
            muted = mute_toggle(source=True)
            self.osd("mic", 0.0 if muted else 1.0, muted, "Microphone off" if muted else "Microphone on")
        elif name in ("brightnessUp", "brightnessDown") and self.screen.ok():
            self._dimmed_from = None
            self.osd("brightness", self.screen.step(0.05 if name == "brightnessUp" else -0.05))
        elif name in ("keyboardLightUp", "keyboardLightDown", "keyboardLight") and self.keyboard.ok():
            if name == "keyboardLight":
                self.keyboard.set(0 if self.keyboard.now() else self.keyboard.max())
                level = self.keyboard.fraction()
            else:
                level = self.keyboard.step(0.34 if name.endswith("Up") else -0.34)
            self.osd("keyboard", level)
        elif name == "power":
            self.power_button()
        elif name in ("sleep", "suspend"):
            self.do("sleep")
        elif name in ("playPause", "play", "pause", "next", "previous", "stop"):
            self.media(name)

    def osd(self, kind: str, level: float, muted: bool = False, text: str = "") -> None:
        self._osd = {"kind": kind, "level": max(0.0, min(1.0, level)), "muted": muted, "text": text}
        self._osd_timer.start()
        self.osdChanged.emit()

    def _osd_hide(self) -> None:
        self._osd = dict(self._osd, kind="")
        self.osdChanged.emit()

    osdState = Property("QVariantMap", lambda self: self._osd, notify=osdChanged)

    def media(self, what: str) -> None:
        # The dock's live island first: the keys work on whatever is playing there (two players: the one it shows).
        if what in ("playPause", "play", "pause", "next", "previous"):
            handled = self.sb.call("org.huginn.Live", "/org/huginn/Live", "org.huginn.Live", "Media", GLib.Variant("(s)", (what,)), "(b)", 1000)
            if handled and handled[0]:
                return
        names = (self.sb.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ListNames", None, "(as)") or ([],))[0]
        players = [n for n in names if n.startswith("org.mpris.MediaPlayer2.")]
        if not players:
            return
        playing = [p for p in players if self.sb.get(p, "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player", "PlaybackStatus") == "Playing"]
        target = (playing or players)[0]
        method = {"playPause": "PlayPause", "play": "Play", "pause": "Pause", "next": "Next", "previous": "Previous", "stop": "Stop"}[what]
        self.sb.call(target, "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player", method)

    # ---------------------------------------------------------------- power: idle
    def on_battery(self) -> bool:
        return bool(self.yb and self.yb.get("org.freedesktop.UPower", "/org/freedesktop/UPower", "org.freedesktop.UPower", "OnBattery", False))

    def idle_ms(self) -> int:
        """How long nobody has touched the computer: from Huginn's compositor, or KWin's screen locker."""
        if not self.sb:
            return 0
        if self._compositor:
            got = self.sb.call("org.huginn.Compositor", "/org/huginn/Compositor", "org.huginn.Compositor", "IdleTime", None, "(t)", timeout=1000)
        else:
            got = self.sb.call("org.freedesktop.ScreenSaver", "/ScreenSaver", "org.freedesktop.ScreenSaver", "GetSessionIdleTime", None, "(u)", timeout=1000)
        return int(got[0]) if got else 0

    def inhibited(self, what: str) -> bool:
        """Whether an app asked to keep the screen on (what="screen") or the computer awake (what="sleep")."""
        if self._demo:
            return False
        wants = 4 if what == "screen" else 1
        if any(types & wants for _s, _a, _r, types in self._inhibits.values()):
            return True
        # logind's list asked once a tick at most (each tick asked it several times, each a wait on the bus)
        now = time.monotonic()
        cached = getattr(self, "_inhibitors", None)
        if cached and now - cached[0] < 1.5:
            got = cached[1]
        else:
            got = self.yb and self.yb.call("org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "ListInhibitors", None,
                                           "(a(ssssuu))", timeout=1000)
            self._inhibitors = (now, got)
        for w, _who, _why, mode, uid, _pid in (got[0] if got else []):
            # this person's apps, or the system's own work (root: Huginn OS installing what was chosen, an update)
            if mode == "block" and uid in (os.getuid(), 0) and ("idle" in w.split(":") or (what == "sleep" and "sleep" in w.split(":"))):
                return True
        return False

    def lock_rules(self) -> dict:
        """Settings › Privacy & Security › Screen lock (kscreenlockerrc, as KDE keeps it): whether the screen locks by
        itself, after how many minutes without use, and whether it locks before the computer sleeps."""
        import configparser
        rc = configparser.ConfigParser(strict=False, interpolation=None)
        rc.optionxform = str
        try:
            rc.read(Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "kscreenlockerrc", encoding="utf-8")
        except (configparser.Error, OSError):
            pass
        d = rc["Daemon"] if rc.has_section("Daemon") else {}
        try:
            after = max(1, int(d.get("Timeout", "5") or 5))
        except ValueError:
            after = 5
        return {"auto": d.get("Autolock", "true") != "false", "after": after * 60, "onSleep": d.get("LockOnResume", "true") != "false"}

    def tick(self) -> None:
        source = "battery" if self.on_battery() else "ac"
        rules = self.power.get(source) or {}
        off, sleep = int(rules.get("screenOff") or 0), int(rules.get("sleep") or 0)
        idle = self.idle_ms() / 1000.0
        if idle < 3:
            if self._stage:
                self.wake_up()
            if getattr(self, "_saver_on", False):
                self._saver_on = False
                self.shell_key("saver-off")
            self._idle_locked = False
            return
        # the screen saver (Settings › Appearance › Screen saver): shown by the shell after its time left alone, before
        # the screen dims; never over a film or a game, or while an app asks the screen to stay on
        mode, after = self.saver_rules()
        if mode != "off" and idle >= after and not getattr(self, "_saver_on", False) and self._stage == "" and not LIVE \
                and not busy_screen() and not self.inhibited("screen"):
            self._saver_on = True
            self.shell_key("saver")
        locks = self._locks = getattr(self, "_locks", None) or self.lock_rules()
        if locks["auto"] and idle >= locks["after"] and not getattr(self, "_idle_locked", False) and not LIVE and not self.inhibited("screen"):
            self._idle_locked = True                          # once each time it's left alone
            self.lock()
        # (never by itself from the installation drive: the system is running off that drive, and a computer that went
        # to sleep on it came back at the sign-in screen, asking for a password the trial account doesn't have)
        if sleep > 0 and idle >= sleep and self._stage != "slept" and not LIVE and not self.inhibited("sleep"):
            self._stage = "slept"
            self.do("sleep")
        elif off > 0 and idle >= off and self._stage in ("", "dim") and not self.inhibited("screen"):
            self._stage = "off"
            if locks["auto"] and locks["after"] <= off and not LIVE and not getattr(self, "_idle_locked", False):
                self._idle_locked = True
                self.lock()
            self.screen_off(True)
        elif off > 0 and idle >= max(15, off - 30) and self._stage == "" and not self.inhibited("screen") and self.screen.ok():
            self._stage = "dim"
            self._dimmed_from = self.screen.now()
            self.screen.set(max(1, round(self._dimmed_from * 0.3)))

    @staticmethod
    def saver_rules() -> tuple:
        try:
            cfg = json.loads((Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "huginn-shell" / "settings.json").read_text())
        except (OSError, ValueError):
            cfg = {}
        mode = cfg.get("saver", "clock")
        try:
            after = max(1, int(cfg.get("saverAfter", "5"))) * 60
        except (TypeError, ValueError):
            after = 300
        return (mode if mode in ("off", "clock", "photos", "wallpaper") else "clock"), after

    def shell_key(self, what: str) -> None:
        """Tell the shell something (as the compositor's keys do: org.huginn.Shell.Key)."""
        if self.sb:
            self.sb.fire("org.huginn.Shell", "/org/huginn/Shell", "org.huginn.Shell", "Key", GLib.Variant("(s)", (what,)), timeout=2000)

    def wake_up(self) -> None:
        if self._stage == "off":
            self.screen_off(False)
        if self._dimmed_from is not None:
            self.screen.set(self._dimmed_from)
            self._dimmed_from = None
        self._stage = ""

    def screen_off(self, off: bool) -> None:
        if self._compositor:
            self.sb.call("org.huginn.Compositor", "/org/huginn/Compositor", "org.huginn.Compositor", "Blank", GLib.Variant("(b)", (off,)))
        elif off and shutil.which("kscreen-doctor"):
            run(["kscreen-doctor", "--dpms", "off"])        # any key or movement turns it back on (KWin does that)

    def lock(self) -> None:
        if not self.sb:
            return
        if self._compositor:
            self.sb.call("org.huginn.Compositor", "/org/huginn/Compositor", "org.huginn.Compositor", "Lock")
        else:
            self.sb.call("org.freedesktop.ScreenSaver", "/ScreenSaver", "org.freedesktop.ScreenSaver", "Lock")

    def do(self, what: str, interactive: bool = False) -> None:
        """Carry out an action by its name: sleep, hibernate, shutdown, restart, signout, lock, screenOff, nothing.
        interactive: a person asked (the start menu), so logind may ask for a password if it needs one."""
        if what == "gamemode":
            # Game Mode: huginn-session starts it in the desktop's place once the desktop has ended (no signing out)
            if not shutil.which("gamescope", path=os.environ.get("PATH", "") + ":/usr/games"):
                return
            try:
                GAME_NEXT.parent.mkdir(parents=True, exist_ok=True)
                GAME_NEXT.write_text("game\n")
            except OSError:
                return
            what = "signout"
        if what == "signout":
            # Huginn's compositor closes the apps and ends the session itself, so the sign-in screen comes back
            # (ending it through logind takes SDDM's helper down too, and SDDM takes that for a crash)
            if getattr(self, "_compositor", False) and self.sb:
                self.note_apps()
                self._apps_timer.stop()
                if self.sb.call("org.huginn.Compositor", "/org/huginn/Compositor", "org.huginn.Compositor", "SignOut") is not None:
                    return
            if self.yb:
                self.yb.fire("org.freedesktop.login1", "/org/freedesktop/login1/session/auto", "org.freedesktop.login1.Session", "Terminate")
            return
        if what == "lock":
            self.lock()
        elif what == "screenOff":
            self.screen_off(True)
            self._stage = "off"
        elif what in ("sleep", "hibernate", "shutdown", "restart") and self.yb:
            if what in ("sleep", "hibernate") and not LIVE and self.lock_rules()["onSleep"]:
                self.lock()
            method = {"sleep": "Suspend", "hibernate": "Hibernate", "shutdown": "PowerOff", "restart": "Reboot"}[what]
            if what == "hibernate":
                can = self.yb.call("org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "CanHibernate", None, "(s)")
                if not can or can[0] != "yes":
                    method = "Suspend"
            if interactive:
                self.yb.fire("org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager", method, GLib.Variant("(b)", (True,)))
            else:
                self.yb.call("org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager", method, GLib.Variant("(b)", (False,)))

    # ---------------------------------------------------------------- power: the lid and the button
    def take_inhibitors(self) -> None:
        """logind does the lid and the power button itself unless someone holds them: Huginn holds each one whose
        setting isn't what logind would do anyway."""
        if not self.yb or self._demo:
            return
        want_lid = action_of(self.power.get("lid")) != "sleep"
        want_key = action_of(self.power.get("button")) != "shutdown"
        self._lid_fd = self._hold("handle-lid-switch", want_lid, self._lid_fd, "Closing the lid does what Settings says")
        self._key_fd = self._hold("handle-power-key", want_key, self._key_fd, "The power button asks first")

    def _hold(self, what: str, want: bool, fd, why: str):
        if not want:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
            return None
        if fd is not None:
            return fd
        got, fdl = self.yb.call("org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "Inhibit",
                                GLib.Variant("(ssss)", (what, "Sunna OS", why, "block")), "(h)", fds=True)
        if got and fdl:
            return fdl.get(got[0])
        return None

    def _upower_changed(self, sender, path, args):
        changed = args[1] if len(args) > 1 else {}
        if "LidIsClosed" in changed and self._lid_fd is not None:
            if changed["LidIsClosed"]:
                self.do(action_of(self.power.get("lid")))
            else:
                self.wake_up()
        if "OnBattery" in changed:
            self.check_battery()

    def power_button(self) -> None:
        act = action_of(self.power.get("button"))
        if act == "ask":
            self.ask({"kind": "power", "title": "Turn off the computer?", "detail": "It turns off by itself in a minute.", "countdown": 60,
                      "buttons": [{"key": "cancel", "label": "Cancel"}, {"key": "sleep", "label": "Sleep"}, {"key": "restart", "label": "Restart"},
                                  {"key": "shutdown", "label": "Shut Down", "primary": True}], "timeoutKey": "shutdown"},
                     lambda key, text: self.do(key) if key in ("sleep", "restart", "shutdown") else None)
        else:
            self.do(act)

    # ---------------------------------------------------------------- power: the battery
    def check_battery(self) -> None:
        if not self.yb or self._demo:
            return
        dev = "/org/freedesktop/UPower/devices/DisplayDevice"
        present = self.yb.get("org.freedesktop.UPower", dev, "org.freedesktop.UPower.Device", "IsPresent", False)
        if not present or not self.on_battery():
            self._battery_warned = ""
            return
        pct = float(self.yb.get("org.freedesktop.UPower", dev, "org.freedesktop.UPower.Device", "Percentage", 100.0) or 100)
        left = int(self.yb.get("org.freedesktop.UPower", dev, "org.freedesktop.UPower.Device", "TimeToEmpty", 0) or 0)
        mins = f" (about {left // 60} minutes)" if left >= 120 else ""
        if pct <= int(self.power.get("critical", 5)) and self._battery_warned != "critical":
            self._battery_warned = "critical"
            act = action_of(self.power.get("criticalAction", "2"))
            if act in ("sleep", "hibernate", "shutdown"):
                word = {"sleep": "go to sleep", "hibernate": "hibernate", "shutdown": "shut down"}[act]
                self.ask({"kind": "battery", "title": "The battery is almost empty", "detail": f"{pct:.0f}% left. Plug in the charger, or the computer will {word} in a minute to keep your work safe.",
                          "countdown": 60, "buttons": [{"key": "cancel", "label": "Not Now"}, {"key": act, "label": word.capitalize() + " Now", "primary": True}],
                          "timeoutKey": act, "cancelWhen": "charging"},
                         lambda key, text: self.do(key) if key == act and self.on_battery() else None)
        elif pct <= int(self.power.get("low", 10)) and not self._battery_warned:
            self._battery_warned = "low"
            self.notes.notify("Battery", 0, "battery-caution", "The battery is low", f"{pct:.0f}% left{mins}. Plug in the charger soon.",
                              [], {"urgency": 2}, -1)

    # ---------------------------------------------------------------- apps keeping the screen on
    def _add_inhibit(self, sender, app, reason, types) -> int:
        cookie = self._cookie
        self._cookie += 1
        self._inhibits[cookie] = (sender, app, reason, types)
        return cookie

    def _inhibit_call(self, method, args, inv, sender, iface):
        if method == "Inhibit":
            return GLib.Variant("(u)", (self._add_inhibit(sender, args[0], args[1], 1 | 4),))
        if method == "UnInhibit":
            self._inhibits.pop(args[0], None)
            return None
        if method == "HasInhibit":
            return GLib.Variant("(b)", (bool(self._inhibits),))
        return None

    def _screensaver_call(self, method, args, inv, sender, iface):
        if method == "Inhibit":                               # keeps the screen on, and the computer from sleeping by itself
            return GLib.Variant("(u)", (self._add_inhibit(sender, args[0], args[1], 1 | 4),))
        if method == "UnInhibit":
            self._inhibits.pop(args[0], None)
            return None
        if method == "GetActive":
            return GLib.Variant("(b)", (self._stage == "off",))
        if method == "SetActive":
            if args[0]:
                self._stage = "off"
                self.screen_off(True)
            else:
                self.wake_up()
            return GLib.Variant("(b)", (True,))
        if method == "GetActiveTime":
            return GLib.Variant("(u)", (0,))
        if method == "GetSessionIdleTime":
            return GLib.Variant("(u)", (int(self.idle_ms() / 1000),))
        if method == "SimulateUserActivity":
            self.wake_up()
            return None
        if method == "Lock":
            self.lock()
            return None
        return None

    def _policy_call(self, method, args, inv, sender, iface):
        if method == "AddInhibition":
            return GLib.Variant("(u)", (self._add_inhibit(sender, args[1], args[2], int(args[0])),))
        if method == "ReleaseInhibition":
            self._inhibits.pop(args[0], None)
            return None
        if method == "HasInhibition":
            return GLib.Variant("(b)", (any(t & int(args[0]) for _s, _a, _r, t in self._inhibits.values()),))
        return None

    def _owner_changed(self, sender, path, args):
        name, _old, new = args
        if not new and name.startswith(":"):                 # an app that left takes its requests with it
            self._inhibits = {c: v for c, v in self._inhibits.items() if v[0] != name}
        if name == "org.huginn.Compositor":
            self._compositor = bool(new)
        if name == "org.kde.kglobalaccel" and new and not self._compositor:
            QTimer.singleShot(500, self.register_keys)

    def _system_owner(self, sender, path, args):
        name, _old, new = args
        if new and name in ("org.freedesktop.NetworkManager", "org.bluez"):
            QTimer.singleShot(1000, self.register_agents)

    # ---------------------------------------------------------------- Wi‑Fi and Bluetooth agents
    def register_agents(self) -> None:
        if not self.yb:
            return
        self.yb.call("org.freedesktop.NetworkManager", "/org/freedesktop/NetworkManager/AgentManager", "org.freedesktop.NetworkManager.AgentManager",
                     "RegisterWithCapabilities", GLib.Variant("(su)", ("org.huginn.SecretAgent", 0)))
        if self.yb.call("org.bluez", "/org/bluez", "org.bluez.AgentManager1", "RegisterAgent",
                        GLib.Variant("(os)", ("/org/huginn/bluetooth/agent", "KeyboardDisplay"))) is not None:
            self.yb.call("org.bluez", "/org/bluez", "org.bluez.AgentManager1", "RequestDefaultAgent", GLib.Variant("(o)", ("/org/huginn/bluetooth/agent",)))

    def _nm_call(self, method, args, inv, sender, iface):
        if method == "GetSecrets":
            connection, path, setting, hints, flags = args
            if not flags & 0x1:                               # not allowed to ask anyone: nothing to give
                inv.return_dbus_error(NM_NO_SECRETS, "Sunna only answers by asking")
                return Ellipsis
            conn = connection.get("connection", {})
            wifi = connection.get("802-11-wireless", {})
            ssid = bytes(wifi.get("ssid", b"")).decode("utf-8", "replace") if wifi.get("ssid") else conn.get("id", "the network")
            enterprise = setting == "802-1x"
            again = bool(flags & 0x2)
            self.ask({"kind": "wifi", "title": f"Password for “{ssid}”" if not enterprise else f"Sign in to “{ssid}”",
                      "detail": ("That password didn't work. Try again." if again else "This network needs a password to join."),
                      "field": "password", "identity": enterprise, "tag": str(path),
                      "buttons": [{"key": "cancel", "label": "Cancel"}, {"key": "join", "label": "Join", "primary": True}]},
                     lambda key, text, ident="": self._nm_answer(inv, setting, key, text, ident, enterprise))
            return Ellipsis
        if method == "CancelGetSecrets":
            self.cancel_prompt(str(args[0]))
            return None
        return None                                           # SaveSecrets, DeleteSecrets: NetworkManager keeps them itself

    def _nm_answer(self, inv, setting, key, text, ident, enterprise):
        if key != "join" or not text:
            inv.return_dbus_error(NM_CANCELLED, "Cancelled")
            return
        if enterprise:
            secrets = {"802-1x": {"password": GLib.Variant("s", text)} | ({"identity": GLib.Variant("s", ident)} if ident else {})}
        else:
            secrets = {"802-11-wireless-security": {"psk": GLib.Variant("s", text)}}
        inv.return_value(GLib.Variant("(a{sa{sv}})", (secrets,)))

    def _device_name(self, path: str) -> str:
        return self.yb.get("org.bluez", path, "org.bluez.Device1", "Alias", "") or self.yb.get("org.bluez", path, "org.bluez.Device1", "Name", "") or "A device"

    def _bt_call(self, method, args, inv, sender, iface):
        if method in ("Release", "Cancel"):
            self.cancel_prompt("bluetooth")
            return None
        name = self._device_name(args[0]) if args else ""
        if method == "RequestConfirmation":
            code = f"{args[1]:06d}"
            self.ask({"kind": "bluetooth", "title": f"Pair with {name}?", "detail": "Check that it shows this code too.", "code": code, "tag": "bluetooth",
                      "buttons": [{"key": "cancel", "label": "Cancel"}, {"key": "pair", "label": "Pair", "primary": True}]},
                     lambda key, text: inv.return_value(None) if key == "pair" else inv.return_dbus_error(BT_REJECTED, "Not paired"))
            return Ellipsis
        if method in ("RequestPinCode", "RequestPasskey"):
            numeric = method == "RequestPasskey"
            self.ask({"kind": "bluetooth", "title": f"Pair with {name}", "detail": "Type the code shown on it, or the one in its instructions (often 0000).",
                      "field": "number" if numeric else "pin", "tag": "bluetooth",
                      "buttons": [{"key": "cancel", "label": "Cancel"}, {"key": "pair", "label": "Pair", "primary": True}]},
                     lambda key, text: self._bt_code(inv, key, text, numeric))
            return Ellipsis
        if method in ("DisplayPinCode", "DisplayPasskey"):
            code = args[1] if method == "DisplayPinCode" else f"{args[1]:06d}"
            self.ask({"kind": "bluetooth", "title": f"Type this code on {name}", "detail": "Then press Enter on it.", "code": code, "tag": "bluetooth",
                      "buttons": [{"key": "cancel", "label": "Done"}]}, lambda key, text: None)
            return None
        if method == "RequestAuthorization":
            self.ask({"kind": "bluetooth", "title": f"Let {name} connect?", "detail": "It wants to pair without a code.", "tag": "bluetooth",
                      "buttons": [{"key": "cancel", "label": "Don't Allow"}, {"key": "allow", "label": "Allow", "primary": True}]},
                     lambda key, text: inv.return_value(None) if key == "allow" else inv.return_dbus_error(BT_REJECTED, "Not allowed"))
            return Ellipsis
        if method == "AuthorizeService":
            paired = self.yb.get("org.bluez", args[0], "org.bluez.Device1", "Paired", False)
            trusted = self.yb.get("org.bluez", args[0], "org.bluez.Device1", "Trusted", False)
            if paired or trusted:
                return None
            inv.return_dbus_error(BT_REJECTED, "Pair first")
            return Ellipsis
        return None

    def _bt_code(self, inv, key, text, numeric):
        if key != "pair" or not text.strip():
            inv.return_dbus_error(BT_CANCELED, "Cancelled")
        elif numeric:
            try:
                inv.return_value(GLib.Variant("(u)", (int(text.strip()),)))
            except ValueError:
                inv.return_dbus_error(BT_REJECTED, "Not a number")
        else:
            inv.return_value(GLib.Variant("(s)", (text.strip(),)))

    # ---------------------------------------------------------------- questions (one at a time)
    def ask(self, prompt: dict, answer) -> None:
        prompt = dict(prompt, uid=f"{time.time():.6f}")
        self._prompts.append((prompt, answer))
        if len(self._prompts) == 1:
            self.promptChanged.emit()

    def cancel_prompt(self, tag: str) -> None:
        keep = []
        for p, ans in self._prompts:
            if p.get("tag") == tag:
                try:
                    ans("cancel", "")
                except Exception:                             # noqa: BLE001  (already answered)
                    pass
            else:
                keep.append((p, ans))
        if len(keep) != len(self._prompts):
            self._prompts = keep
            self.promptChanged.emit()

    prompt = Property("QVariantMap", lambda self: self._prompts[0][0] if self._prompts else {}, notify=promptChanged)

    @Slot(str, str, str, str)
    def answer(self, uid: str, key: str, text: str, identity: str = "") -> None:
        if not self._prompts or self._prompts[0][0]["uid"] != uid:
            return
        prompt, ans = self._prompts.pop(0)
        try:
            if prompt.get("identity"):
                ans(key, text, identity)
            else:
                ans(key, text)
        finally:
            self.promptChanged.emit()

    @Slot(result=bool)
    def charging(self) -> bool:
        return not self.on_battery()


# ================================================================================================ start
def empty_trash_older(trash: Path, days: int, now: float = None) -> int:
    """Delete what went in the Trash more than `days` ago (by each item's DeletionDate); how many went."""
    import datetime
    now = now or time.time()
    gone = 0
    for info in (trash / "info").glob("*.trashinfo"):
        try:
            m = re.search(r"^DeletionDate=(\S+)", info.read_text(encoding="utf-8", errors="replace"), re.M)
            when = datetime.datetime.fromisoformat(m.group(1)).timestamp() if m else info.stat().st_mtime
        except (OSError, ValueError):
            continue
        if now - when < days * 86400:
            continue
        item = trash / "files" / info.name[:-len(".trashinfo")]
        try:
            if item.is_dir() and not item.is_symlink():
                shutil.rmtree(item)
            elif item.exists() or item.is_symlink():
                item.unlink()
            info.unlink()
            gone += 1
        except OSError:
            continue
    return gone


def has_layer_shell(engine) -> bool:
    for d in engine.importPathList():
        if (Path(d) / "org" / "huginn" / "layershell").is_dir():          # Huginn's own (qt/layershell)
            return True
    return False


# huginn-session reads it when the desktop ends: "game" starts Game Mode in its place
GAME_NEXT = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "huginn" / "next-session"


def name_process(name: str) -> None:
    """The name top, Monitor and earlyoom see for this process (its comm), in place of "python3": earlyoom
    (/etc/default/earlyoom) is told to leave the shell, the session daemon and their helpers be."""
    try:
        import ctypes
        ctypes.CDLL(None).prctl(15, name.encode()[:15], 0, 0, 0)          # PR_SET_NAME
    except (OSError, AttributeError):
        pass


def main() -> int:
    name_process("huginn-sessiond")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--demo", action="store_true", help="the windows with made-up content, and no D-Bus")
    ap.add_argument("--plain", action="store_true", help="ordinary windows even where layer-shell exists")
    args = ap.parse_args()
    app = QGuiApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setDesktopFileName("huginn-sessiond")
    from huginn_shell import make_theme
    tokens, settings, theme = make_theme(False, False, "", persist=False)        # the person's light or dark, and realm
    sb = yb = None
    if not args.demo:
        try:
            sb = Bus(Gio.BusType.SESSION)
        except GLib.Error as err:
            print(f"huginn-sessiond: no session bus ({err.message})", file=sys.stderr)
            return 1
        try:
            yb = Bus(Gio.BusType.SYSTEM)
        except GLib.Error:
            yb = None
    notes = Notifications(sb, demo=args.demo)
    session = Session(sb, yb, notes, demo=args.demo)
    engine = QQmlApplicationEngine()
    ctx = engine.rootContext()
    ctx.setContextProperty("Theme", theme)
    ctx.setContextProperty("Notifier", notes)    # (not "Notes": QML takes capitalised names as types first)
    ctx.setContextProperty("Session", session)
    # Layer-shell on KWin; under Huginn's own compositor (HUGINN_COMPOSITOR=1) plain windows, which it places by title.
    ctx.setContextProperty("layerShell", has_layer_shell(engine) and not args.plain and os.environ.get("WAYLAND_DISPLAY", "") != ""
                           and os.environ.get("HUGINN_COMPOSITOR") != "1")
    engine.load(QUrl.fromLocalFile(str(HERE / "qml" / "SessionUi.qml")))
    if not engine.rootObjects():
        return 1
    if args.demo:
        QTimer.singleShot(300, lambda: notes.notify("Mail", 0, "huginn-mail", "Astrid Berg", "Tickets for Saturday — I got us two seats near the front.",
                                                    ["reply", "Reply", "default", ""], {}, 0))
        QTimer.singleShot(400, lambda: notes.notify("Software Update", 0, "huginn-settings", "Updates are ready", "3 updates, including Huginn 1.4.", [], {}, 0))
        QTimer.singleShot(500, lambda: session.osd("volume", 0.62))
    pump = QTimer(interval=50)                                # GLib's sources, where Qt doesn't run GLib's loop itself
    pump.timeout.connect(lambda: GLib.MainContext.default().iteration(False))
    if not qt_runs_glib():
        pump.start()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
