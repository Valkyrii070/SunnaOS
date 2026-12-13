#!/usr/bin/env python3
"""Huginn's sign-in screen.

Drawn as the `huginn-greeter` account under Huginn's compositor, with nobody's session behind it (huginn-signind starts
/usr/libexec/huginn-greeter-session, which starts this). It can do nothing by itself: it shows who can sign in, sends a
name and a password to the sign-in service down the service's socket, and is told yes or no. On yes it plays the wake
(the dock fills, the clock blooms away) and says so; meanwhile that person's desktop has been starting on a terminal of
its own behind this one, and the service switches the screen to it once it's ready, ending this. The wake's last
picture stays up until then, so the screen goes from the sign-in screen's dock straight to the desktop's.

    huginn_greeter.py            under the compositor, as the service starts it
    HUGINN_SIGNIN_SOCK=…         the service's socket (the service sets it)
"""
import json
import os
import socket
import sys
import threading
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "wayland")
os.environ.pop("QT_WAYLAND_SHELL_INTEGRATION", None)

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402

HERE = Path(__file__).resolve().parent
for apps in (Path("/usr/share/huginn-apps"), HERE.parent / "apps"):
    if (apps / "huginn_signind.py").exists():
        sys.path.insert(0, str(apps))
        break
LIVE_PATHS = (Path("/usr/share/huginn-os/live"), HERE.parent / "config/overlay/usr/share/huginn-os/live")
SOCK = os.environ.get("HUGINN_SIGNIN_SOCK") or "/run/huginn-signin/greeter.sock"


def live_dir() -> str:
    for d in LIVE_PATHS:
        if (d / "LiveWallpaper.qml").exists():
            return QUrl.fromLocalFile(str(d) + "/").toString()
    return ""


def look() -> dict:
    """The sign-in screen's look, for everyone (huginn_signind.look: realm, who's shown, light by day)."""
    try:
        import huginn_signind
        return huginn_signind.look()
    except Exception:                                            # noqa: BLE001  (whatever's wrong with the files: the default)
        return {"realm": "own", "people": "all", "light": False}


def realm() -> str:
    """The realm the screen wears before anyone is picked (and for everyone, when one is set for everyone)."""
    r = look()["realm"]
    return r if r in REALMS else "aurora"


def daytime() -> bool:
    try:
        import huginn_sun
        return huginn_sun.is_day()
    except Exception:                                            # noqa: BLE001
        return False


REALMS = ("aurora", "bifrost", "muspelheim", "niflheim")
WALLS = "/run/huginn-signin/walls/"            # each person's own picture, copied there by the service (huginn_signind.wall_of)


def walls_folder() -> str:
    """Where the service puts each person's own picture: beside its socket."""
    sock = os.environ.get("HUGINN_SIGNIN_SOCK", "")
    return os.path.dirname(sock) + "/walls/" if sock.startswith("/") else WALLS


def clean_look(raw, walls: str = WALLS) -> dict:
    """A person's own ways for the screen, as the service sent them (huginn_signin_widgets.look_of): with the screen
    wearing each person's own, their realm and (a file URL) their picture, which can only be one the service put in
    its folder for this screen."""
    raw = raw if isinstance(raw, dict) else {}
    pic = raw.get("picture") if isinstance(raw.get("picture"), str) else ""
    pic = pic if pic.startswith(walls) and "/" not in pic[len(walls):] and ".." not in pic and os.path.isfile(pic) and not os.path.islink(pic) and os.access(pic, os.R_OK) else ""
    return {"greet": raw.get("greet") is True, "clock": "left" if raw.get("clock") == "left" else "centre",
            "wake": "fade" if raw.get("wake") == "fade" else "full",
            "realm": raw.get("realm") if raw.get("realm") in REALMS else "", "dark": raw.get("dark") is not False,
            "picture": QUrl.fromLocalFile(pic).toString() if pic else "",
            "scale": max(1.0, min(2.0, float(raw.get("scale")))) if isinstance(raw.get("scale"), (int, float)) and raw.get("scale") == raw.get("scale") else 1.0,
            "contrast": raw.get("contrast") is True}


def battery() -> int:
    """This computer's battery, 0…100, or -1 when it has none."""
    try:
        for b in sorted(Path("/sys/class/power_supply").glob("BAT*")):
            return max(0, min(100, int((b / "capacity").read_text().strip())))
    except (OSError, ValueError):
        pass
    return -1


class Greeter(QObject):
    changed = Signal()
    screensChanged = Signal()
    frozenChanged = Signal()
    answered = Signal(bool, str, int)        # a sign-in try: right?, what to say, seconds to wait
    renew = Signal(str)                      # right, but the password has expired: a new one is asked for
    _heard = Signal(object)

    def __init__(self, app: QGuiApplication):
        super().__init__()
        self._app = app
        self._people, self._sessions, self._last, self._last_session, self._host = [], [], "", "huginn", ""
        self._others = False
        self._sock, self._lock, self._up = None, threading.Lock(), False
        self._battery = battery()
        self._look = look()
        self._light = self._look["light"] and daytime()
        self._left = False
        self._frozen = False
        app.screenAdded.connect(lambda _s: self.screensChanged.emit())
        app.screenRemoved.connect(lambda _s: self.screensChanged.emit())
        app.primaryScreenChanged.connect(lambda _s: self.screensChanged.emit())
        self._heard.connect(self._on_heard)
        self._again = QTimer(self, interval=1500)
        self._again.timeout.connect(self._connect)
        self._tick = QTimer(self, interval=60000)
        self._tick.timeout.connect(self._minute)
        self._tick.start()
        self._connect()

    # .................................................................................................. the service
    def _connect(self) -> None:
        if self._sock is not None:
            return
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.connect(SOCK)
        except OSError:
            if self._up:
                self._up = False
                self.changed.emit()
            self._again.start()
            return
        self._again.stop()
        self._sock, self._up = s, True
        threading.Thread(target=self._listen, args=(s,), daemon=True).start()
        self._send({"op": "people"})
        self.changed.emit()

    def _listen(self, s: socket.socket) -> None:
        buf = b""
        while True:
            try:
                chunk = s.recv(65536)
            except OSError:
                chunk = b""
            if not chunk:
                self._heard.emit(None)
                return
            buf += chunk
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                try:
                    msg = json.loads(raw.decode("utf-8"))
                except ValueError:
                    continue
                if isinstance(msg, dict):
                    self._heard.emit(msg)

    def _send(self, msg: dict) -> bool:
        with self._lock:
            if self._sock is None:
                return False
            try:
                self._sock.sendall((json.dumps(msg) + "\n").encode("utf-8"))
                return True
            except OSError:
                return False

    def _on_heard(self, msg) -> None:
        if msg is None:                                          # the service went away: keep trying, say so meanwhile
            with self._lock:
                try:
                    if self._sock:
                        self._sock.close()
                finally:
                    self._sock = None
            self._up = False
            self.changed.emit()
            # (said, if a try was waiting for its answer: it was a shake with no words)
            self.answered.emit(False, "The sign-in service stopped. Try again in a moment.", 0)
            self._again.start()
            return
        if msg.get("op") == "people":
            who = []
            for p in msg.get("people") or []:
                if isinstance(p, dict) and isinstance(p.get("name"), str):
                    face = p.get("face") or ""
                    who.append({"name": p["name"], "full": str(p.get("full") or p["name"]),
                                "face": QUrl.fromLocalFile(face).toString() if face and os.access(face, os.R_OK) else "",
                                "widgets": self._widgets(p.get("widgets")), "look": clean_look(p.get("look"), walls_folder())})
            self._people = who
            self._others = msg.get("others") is True
            self._sessions = [s for s in (msg.get("sessions") or []) if isinstance(s, dict) and "id" in s and "name" in s]
            self._last, self._last_session, self._host = str(msg.get("last") or ""), str(msg.get("lastSession") or "huginn"), str(msg.get("host") or "")
            self.changed.emit()
        elif msg.get("op") == "signin":
            if msg.get("expired") is True and not msg.get("ok"):
                self.renew.emit(str(msg.get("why") or "Your password has expired. Choose a new one."))
                return
            self.answered.emit(bool(msg.get("ok")), str(msg.get("why") or ""), int(msg.get("wait") or 0))

    @staticmethod
    def _widgets(rows) -> list:
        """A person's widgets as the service sent them, kept to what the tiles draw."""
        out = []
        for w in rows if isinstance(rows, list) else []:
            if isinstance(w, dict) and w.get("kind") in ("today", "weather", "pc", "music") and w.get("size") in ("small", "wide", "tall"):
                out.append({"kind": w["kind"], "name": str(w.get("name") or "")[:40], "size": w["size"], "private": w.get("private") is not False,
                            "data": w.get("data") if isinstance(w.get("data"), dict) and w.get("private") is False else {}})
            elif isinstance(w, dict) and w.get("kind") == "app" and w.get("size") in ("small", "wide", "tall"):
                # an app's widget: its words in one of this screen's own templates, checked again here
                try:
                    import huginn_signin_widgets as sw
                except Exception:                                # noqa: BLE001
                    continue
                if not sw.APP_ID.fullmatch(str(w.get("id") or "")):
                    continue
                accent = w.get("accent") if isinstance(w.get("accent"), str) and sw.ACCENT.fullmatch(w["accent"]) else ""
                out.append({"kind": "app", "id": w["id"], "name": str(w.get("name") or "")[:40], "size": w["size"],
                            "template": w.get("template") if w.get("template") in sw.TEMPLATES else "status", "accent": accent,
                            "private": w.get("private") is not False,
                            "data": sw.clean_app_data(w.get("data")) if w.get("private") is False else {}})
            if len(out) >= 6:
                break
        return out

    # ................................................................................................. what the screen asks
    @Slot(str, str, str, str)
    def signIn(self, user: str, password: str, session: str, arrival: str = "dock") -> None:
        """arrival: how the desktop should carry on from this screen's last picture (the dock, or the dock in the light
        look, or plainly after a fade): the session is told (HUGINN_ARRIVAL)."""
        msg = {"op": "signin", "user": user, "password": password, "session": session}
        if arrival in ("dock", "dock-light", "plain"):
            msg["arrival"] = arrival
        if not self._send(msg):
            self.answered.emit(False, "The sign-in service isn't answering.", 0)

    @Slot(str, str, str, str, str)
    def renewPassword(self, user: str, old: str, new: str, session: str, arrival: str = "dock") -> None:
        """An expired password: the current one and the new one, together (the service changes it, then signs in)."""
        msg = {"op": "signin", "user": user, "password": old, "new": new, "session": session}
        if arrival in ("dock", "dock-light", "plain"):
            msg["arrival"] = arrival
        if not self._send(msg):
            self.answered.emit(False, "The sign-in service isn't answering.", 0)

    @Slot(str)
    def power(self, what: str) -> None:
        self._send({"op": "power", "what": what})

    @Slot()
    def done(self) -> None:
        """The wake has played. The sign-in service hands the screen to the desktop starting behind this one as soon as
        that's ready, and ends this then; until it does, the wake's last picture stays. Without the service (or if it
        never does), this leaves by itself."""
        if self._left:
            return
        self._left = True
        # the scene stops where it is, on every screen, before its picture is taken: the screen then stays exactly at
        # the picture the desktop starts from, however long the desktop takes (it moved on meanwhile, and the
        # handover jumped back to the moment of the picture)
        self._frozen = True
        self.frozenChanged.emit()
        keep_last_pictures(os.environ.get("HUGINN_SIGNIN_FRAMES", ""))
        if not self._send({"op": "leaving"}) or os.environ.get("HUGINN_GREETER_LEAVE_NOW"):
            self._leave()
            return
        QTimer.singleShot(20000, self._leave)

    def _leave(self) -> None:
        if os.environ.get("HUGINN_GREETER_LEAVE_SLOWLY"):            # (tests watch the leaving)
            self._app.exit(0)
            return
        os._exit(0)                                               # at once: nothing here needs putting away

    def _minute(self) -> None:
        b = battery()
        light = self._look["light"] and daytime()
        if b != self._battery or light != self._light:
            self._battery, self._light = b, light
            self.changed.emit()

    def _screens(self) -> list:
        primary = self._app.primaryScreen()
        rest = [s for s in self._app.screens() if s is not primary]
        return ([primary] if primary else []) + rest

    screens = Property("QVariantList", _screens, notify=screensChanged)
    people = Property("QVariantList", lambda self: self._people, notify=changed)
    sessions = Property("QVariantList", lambda self: self._sessions, notify=changed)
    last = Property(str, lambda self: self._last, notify=changed)
    lastSession = Property(str, lambda self: self._last_session, notify=changed)
    host = Property(str, lambda self: self._host, notify=changed)
    up = Property(bool, lambda self: self._up, notify=changed)
    # only the last person is listed (Settings › Sign-In Screen): anyone else types their name
    others = Property(bool, lambda self: self._others, notify=changed)
    # light by day, and it's day
    light = Property(bool, lambda self: self._light, notify=changed)
    battery = Property(int, lambda self: self._battery, notify=changed)
    realm = Property(str, lambda self: self._look["realm"] if self._look["realm"] in REALMS else "aurora", constant=True)
    # the screen wears whoever is picked in the dock's own wallpaper: their desktop's realm, or their picture
    ownLook = Property(bool, lambda self: self._look["realm"] == "own", constant=True)
    liveDir = Property(str, lambda self: live_dir(), constant=True)
    # the wake has played and its last picture is kept: the scene holds still from here on (GreeterView.qml)
    frozen = Property(bool, lambda self: self._frozen, notify=frozenChanged)


def screen_file_name(name: str) -> str:
    """A screen's name as a file name: last-<name>.png (only letters, digits, - and _)."""
    return "last-" + ("".join(c if c.isalnum() or c in "-_" else "_" for c in name)[:64] or "screen") + ".png"


def keep_last_pictures(folder: str) -> list:
    """The wake's last picture of each screen, as it is on that screen, for the desktop that follows: it shows the
    same picture over itself for a moment and fades it (the compositor, render.rs), so the handover can't be seen.
    Written beside, then put in place whole. Returns the files written."""
    if not folder or not os.path.isdir(folder):
        return []
    from PySide6.QtQuick import QQuickWindow
    written = []
    for win in QGuiApplication.topLevelWindows():
        if not isinstance(win, QQuickWindow) or not win.isVisible() or win.screen() is None:
            continue
        try:
            img = win.grabWindow()
        except RuntimeError:
            continue
        if img.isNull():
            continue
        target = os.path.join(folder, screen_file_name(win.screen().name()))
        part = target + ".part"
        if img.save(part, "PNG", 80):                            # (light compression: quick to write, quick to read)
            try:
                os.chmod(part, 0o644)
                os.replace(part, target)
                written.append(target)
            except OSError:
                pass
    return written


def main() -> int:
    app = QGuiApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)             # a screen unplugged mustn't end the sign-in screen
    host = Greeter(app)
    engine = QQmlApplicationEngine()
    import huginn_layerfallback
    huginn_layerfallback.use(engine)               # (Huginn's layer-shell module, or a stand-in: see there)
    engine.rootContext().setContextProperty("Host", host)
    engine.load(QUrl.fromLocalFile(str(HERE / "qml" / "Greeter.qml")))
    if not engine.rootObjects():
        return 2
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
