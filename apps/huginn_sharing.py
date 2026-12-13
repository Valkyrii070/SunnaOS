"""Screen Sharing: let someone see and use this computer for a while, or see and use another one.

Sharing is Huginn's compositor's own RDP server (compositor/src/rdp.rs, asked over org.huginn.Compositor), with a
fresh one-time password, only while this window is open: the password is proved before anything is shown (Network
Level Authentication), over TLS with a certificate of this computer's own (~/.local/share/huginn/sharing). Any
Remote Desktop app can connect: Huginn's own viewer, Windows' Remote Desktop Connection, Microsoft's Windows App on
a Mac or phone. One screen or all of them; what's playing comes along, and the clipboard's text goes both ways. While
someone is looking, the island says so, with Stop. Looking at another computer runs FreeRDP's
viewer (sdl-freerdp, package freerdp-sdl), handing it the password on stdin so it never shows up in the process
list."""
import json
import os
import secrets
import shutil
import socket
import subprocess
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtNetwork import QAbstractSocket, QNetworkInterface

STATE = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "huginn" / "sharing.json"
TLS = STATE.parent / "sharing"                                 # cert.pem and key.pem: this computer's, for sharing
COMPOSITOR = ("org.huginn.Compositor", "/org/huginn/Compositor", "org.huginn.Compositor")
PORT = 3389
LOGIN = "huginn"
LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"                     # no 0/o, 1/l/i to misread over the phone
VIEWERS = ["sdl-freerdp", "sdl-freerdp3", "wlfreerdp3", "xfreerdp3", "xfreerdp"]


def one_time_password() -> str:
    return "-".join("".join(secrets.choice(LETTERS) for _ in range(4)) for _ in range(3))


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("0.0.0.0", port))
            return True
        except OSError:
            return False


def addresses() -> list:
    """This computer's addresses other computers on the network can reach, Wi-Fi/Ethernet first."""
    out = []
    for iface in QNetworkInterface.allInterfaces():
        flags = iface.flags()
        if not (flags & QNetworkInterface.IsUp) or flags & QNetworkInterface.IsLoopBack:
            continue
        name = iface.name()
        if name.startswith(("docker", "veth", "br-", "virbr", "lxc")):
            continue
        for entry in iface.addressEntries():
            ip = entry.ip()
            if ip.protocol() == QAbstractSocket.IPv4Protocol and not ip.isLoopback():
                kind = "Wi-Fi" if name.startswith("wl") else "Cable" if name.startswith(("en", "eth")) else "VPN" if name.startswith(("tun", "wg", "tailscale")) else name
                out.append({"ip": ip.toString(), "kind": kind})
    order = {"Wi-Fi": 0, "Cable": 0, "VPN": 2}
    return sorted(out, key=lambda a: order.get(a["kind"], 1))


def watchers(port: int, text: str = None) -> list:
    """Who is connected to the sharing port right now (from `ss -tnH state established`)."""
    if text is None:
        try:
            text = subprocess.run(["ss", "-tnH", "state", "established", f"( sport = :{port} )"], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return []
    seen = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        local, peer = parts[-2], parts[-1]
        if not local.endswith(f":{port}"):
            continue
        host = peer.rsplit(":", 1)[0].strip("[]")
        if host.startswith("::ffff:"):
            host = host[7:]
        if host not in seen:
            seen.append(host)
    return seen


def split_address(text: str) -> tuple:
    """'192.168.1.20', 'pc.local:3390', '[fe80::1]:3389' -> (host, port)."""
    text = text.strip().replace("rdp://", "").rstrip("/")
    if text.startswith("["):
        host, _, rest = text[1:].partition("]")
        return host, int(rest[1:]) if rest.startswith(":") and rest[1:].isdigit() else PORT
    if text.count(":") == 1:
        host, port = text.split(":")
        return host, int(port) if port.isdigit() else PORT
    return text, PORT


def viewer_args(host: str, port: int, user: str, password: str, full: bool, pin: str = "") -> list:
    """FreeRDP's arguments. `pin`: the SHA-256 of the certificate checked with you (only that one is accepted, as plain
    hex and as FreeRDP's colon form). Without one, the first certificate is trusted (TOFU) and kept by FreeRDP."""
    cert = "/cert:tofu"
    if pin:
        colons = ":".join(pin[i:i + 2] for i in range(0, len(pin), 2))
        cert = f"/cert:fingerprint:sha256:{pin},fingerprint:sha256:{colons}"
    args = [f"/v:{host}:{port}", f"/u:{user}", f"/p:{password}", cert, "/dynamic-resolution", "+clipboard", "/sound", "/t:" + f"{host} · Sunna"]
    if full:
        args.append("/f")
    return args


def probe_print(host: str, port: int, timeout: float = 8.0) -> str:
    """The SHA-256 (hex) of the certificate a Remote Desktop server shows: asked for the way an RDP client starts (an
    X.224 connection request offering TLS), then its certificate read and the connection closed. Nothing is sent
    after that, a password least of all. "" when it doesn't answer as a Remote Desktop server does."""
    import hashlib
    import ssl
    import struct
    neg = struct.pack("<BBHI", 0x01, 0x00, 8, 0x00000003)      # RDP_NEG_REQ: TLS or CredSSP
    x224 = bytes([6 + len(neg), 0xE0, 0, 0, 0, 0, 0]) + neg
    try:
        with socket.create_connection((host, port), timeout) as raw:
            raw.settimeout(timeout)
            raw.sendall(struct.pack(">BBH", 3, 0, 4 + len(x224)) + x224)
            head = raw.recv(4)
            if len(head) < 4 or head[0] != 3:
                return ""
            body = raw.recv(struct.unpack(">H", head[2:4])[0] - 4)
            if len(body) >= 8 and body[7] == 0x03:                 # RDP_NEG_FAILURE: no TLS offered
                return ""
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE   # (only to read the certificate; nothing goes over it)
            with ctx.wrap_socket(raw) as tls:
                der = tls.getpeercert(binary_form=True)
        return hashlib.sha256(der).hexdigest() if der else ""
    except (OSError, ValueError, struct.error):
        return ""


def short_print(full: str) -> str:
    d = full.upper()[:16]
    return " ".join(d[i:i + 4] for i in range(0, len(d), 4))


def find_viewer() -> str:
    for name in VIEWERS:
        path = shutil.which(name)
        if path:
            return path
    return ""


def fingerprint(cert: Path) -> str:
    """The start of the certificate's SHA-256 fingerprint, grouped to read out over the phone ("4F2A 91C0 7B3E
    D815"): what the other side's Remote Desktop app shows when it first connects, so a stranger's machine standing
    in between (whose certificate is different) can be told apart."""
    import base64
    import hashlib
    try:
        text = cert.read_text(encoding="ascii")
        der = base64.b64decode("".join(l for l in text.splitlines() if l and not l.startswith("-----")))
    except (OSError, ValueError):
        return ""
    digest = hashlib.sha256(der).hexdigest().upper()[:16]
    return " ".join(digest[i:i + 4] for i in range(0, 16, 4))


def _still_good(cert: Path, host: str) -> bool:
    """An earlier certificate goes on being used while it has a month left and names this computer."""
    import datetime as dt
    try:
        from cryptography import x509
        c = x509.load_pem_x509_certificate(cert.read_bytes())
        ends = c.not_valid_after_utc if hasattr(c, "not_valid_after_utc") else c.not_valid_after.replace(tzinfo=dt.timezone.utc)
        if ends < dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=30):
            return False
        names = c.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
        return host in names
    except Exception:                                       # noqa: BLE001  (unreadable, or made before names were in it)
        return False


def certificate(folder: Path = TLS) -> tuple:
    """This computer's certificate for sharing (made the first time: RSA, which every Remote Desktop app takes),
    and its key, private to you. It lasts two years (it used to be ten: a key taken would have stood for this computer
    that long), names the computer (a subject alternative name, as clients check), and is made again a month before
    it ends or when the computer's name changes."""
    cert, key = folder / "cert.pem", folder / "key.pem"
    host = socket.gethostname() or "huginn"
    if cert.is_file() and key.is_file() and _still_good(cert, host):
        return cert, key
    import datetime as dt
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    folder.mkdir(parents=True, exist_ok=True)
    os.chmod(folder, 0o700)
    k = rsa.generate_private_key(65537, 2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host), x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Sunna OS")])
    now = dt.datetime.now(dt.timezone.utc)
    names = [x509.DNSName(host)] + ([x509.DNSName(host + ".local")] if "." not in host else [])
    c = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(k.public_key()).serial_number(x509.random_serial_number())
         .not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=730))
         .add_extension(x509.SubjectAlternativeName(names), critical=False)
         .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False).sign(k, hashes.SHA256()))
    fd = os.open(key, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    cert.write_bytes(c.public_bytes(serialization.Encoding.PEM))
    return cert, key


class Sharing(QObject):
    changed = Signal()
    said = Signal(str, bool)

    def __init__(self, demo: bool = False):
        super().__init__()
        self._demo = demo
        self._viewer = find_viewer()
        self._on = False
        self._password, self._port, self._monitor = "", PORT, -1
        self._print = ""
        # whether the viewer may use it (not only see and hear it), and whether the clipboard is shared both ways:
        # chosen before sharing (the clipboard off unless asked for: copies here would reach them, theirs replace
        # what's copied here)
        self._control, self._clipboard = True, False
        self._had = []                                       # who was connected, to name when the session ends
        self._watching, self._why = [], ""
        self._recent = []
        self._kids = []
        self._bus, self._live = None, None
        if demo:
            self._viewer = "/usr/bin/sdl-freerdp"
            self._on, self._password, self._watching = True, "k7mp-2xq9-w4rt", ["192.168.1.37"]
            self._print = "4F2A 91C0 7B3E D815"
            self._recent = [{"host": "studio-pc.local", "port": PORT, "user": "astrid", "name": "Studio PC"},
                            {"host": "192.168.1.52", "port": PORT, "user": "huginn", "name": "Mum's laptop"}]
        else:
            try:
                self._recent = json.loads(STATE.read_text(encoding="utf-8")).get("recent", [])[:8]
            except (OSError, ValueError, AttributeError):
                pass
            try:
                from gi.repository import Gio
                self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            except Exception:
                self._bus = None
        self._server = self._demo or self._status() is not None
        self._timer = QTimer(self)
        self._timer.setInterval(2000)
        self._timer.timeout.connect(self._look)

    def _call(self, method: str, sig: str = "", args: tuple = (), timeout: int = 10000):
        from gi.repository import Gio, GLib
        if self._bus is None:
            return None
        try:
            out = self._bus.call_sync(*COMPOSITOR, method, GLib.Variant(f"({sig})", args) if sig else None, None, Gio.DBusCallFlags.NO_AUTO_START, timeout, None)
        except Exception:
            return None
        return out.unpack() if out is not None else ()

    def _status(self):
        """The compositor's word on sharing ({"on", "viewers"…}); None if it has no sharing to offer. Asking keeps
        sharing going: if this window stops asking (it closed or crashed), the compositor stops sharing."""
        got = self._call("ShareStatus", timeout=3000)
        try:
            return json.loads(got[0]) if got else None
        except (ValueError, TypeError):
            return None

    def _keep(self) -> None:
        if self._demo:
            return
        try:
            STATE.parent.mkdir(parents=True, exist_ok=True)
            STATE.write_text(json.dumps({"recent": self._recent}), encoding="utf-8")   # never a password
        except OSError:
            pass

    def _look(self) -> None:
        status = self._status() or {}
        if self._on and not status.get("on"):
            self._on, self._password = False, ""
            self._why = "Sharing stopped."
            self._timer.stop()
        elif self._on and status.get("closed"):
            # the compositor takes no more connections: ten failed (wrong passwords, most likely), or the viewer the
            # password was for left two minutes ago (a password is for one viewer, who may come back for a while)
            who = ", ".join(self._had) or "the viewer"
            self._stop_server()
            self._password = ""
            if status.get("why") == "ended":
                self._why = (f"Sharing stopped: the session with {who} ended. A password is for one person, once. "
                             "Share again for a new one.")
            else:
                self._why = ("Sharing stopped: someone tried to connect and failed ten times. If that wasn't the person "
                             "you're helping, someone else on this network may be trying to get in. Share again for a new password.")
        now = [str(v) for v in status.get("viewers", [])] if self._on else []
        if now != self._watching:
            new = [w for w in now if w not in self._watching]
            self._watching = now
            if now:
                self._had = list(now)
            for w in new:
                self.said.emit(f"{w} is looking at your screen", False)
        self._tell_island()
        self.changed.emit()

    def _tell_island(self) -> None:
        """While someone is looking, the island says so, with Stop (it isn't PipeWire, so the Privacy Report's watcher
        can't see it)."""
        if self._demo:
            return
        if self._live is None:
            try:
                from huginn_live import LiveReport
                self._live = LiveReport("Screen Sharing")
                self._live.action.connect(lambda _key, what: self.stop() if what == "stop" else None)
            except Exception:
                return
        if self._on and self._watching:
            can = "can see and use it" if self._control else "can see it"
            self._live.report("watching", {"kind": "screen", "title": "Your screen is shared", "sub": ", ".join(self._watching) + " " + can,
                                           "glyph": "display", "actions": [{"id": "stop", "label": "Stop", "glyph": "stop", "tone": "danger"}]})
        else:
            self._live.end("watching")

    # ---------------- what QML sees
    sharing = Property(bool, lambda self: self._on, notify=changed)
    password = Property(str, lambda self: self._password, notify=changed)
    certPrint = Property(str, lambda self: self._print, notify=changed)
    control = Property(bool, lambda self: self._control, notify=changed)
    clipboard = Property(bool, lambda self: self._clipboard, notify=changed)

    @Slot(bool)
    def setControl(self, on: bool) -> None:
        """Whether the viewer may use the computer (the next time sharing starts)."""
        self._control = bool(on)
        self.changed.emit()

    @Slot(bool)
    def setClipboard(self, on: bool) -> None:
        """Whether the clipboard is shared both ways (the next time sharing starts)."""
        self._clipboard = bool(on)
        self.changed.emit()
    login = Property(str, lambda self: LOGIN, constant=True)
    port = Property(int, lambda self: self._port, notify=changed)
    watching = Property("QStringList", lambda self: self._watching, notify=changed)
    why = Property(str, lambda self: self._why, notify=changed)
    canShare = Property(bool, lambda self: bool(self._server), constant=True)
    canView = Property(bool, lambda self: bool(self._viewer), constant=True)
    recent = Property("QVariantList", lambda self: self._recent, notify=changed)
    monitor = Property(int, lambda self: self._monitor, notify=changed)
    hostname = Property(str, lambda self: socket.gethostname(), constant=True)

    def _get_addresses(self) -> list:
        if self._demo:
            return [{"ip": "192.168.1.24", "kind": "Wi-Fi"}, {"ip": "100.92.14.3", "kind": "VPN"}]
        return addresses()

    def _screens(self) -> list:
        app = QGuiApplication.instance()
        return app.screens() if app else []

    def _get_screens(self) -> list:
        """The first screen is shared unless another is picked, or all of them, side by side as they're arranged
        (none listed with one screen)."""
        if self._demo:
            return [{"name": "Built-in screen"}, {"name": "DELL U2720Q"}, {"name": "All screens"}]
        screens = self._screens()
        return [{"name": s.model() or s.name()} for s in screens] + [{"name": "All screens"}] if len(screens) > 1 else []

    addresses = Property("QVariantList", _get_addresses, notify=changed)
    screens = Property("QVariantList", _get_screens, constant=True)

    @Slot(int)
    def setMonitor(self, n: int) -> None:
        self._monitor = n
        self.changed.emit()
        if self._on:
            self.start()

    @Slot()
    def start(self) -> None:
        """(Re)start sharing with a new one-time password."""
        if self._demo:
            self._password = one_time_password()
            self.changed.emit()
            return
        if not self._server:
            self._why = "Sharing needs Sunna's own desktop session, which shares the screen itself."
            self.changed.emit()
            return
        self._stop_server()
        if not port_free(self._port):
            self._why = f"Something else is already using port {self._port}, so sharing can't start."
            self.changed.emit()
            return
        try:
            cert, key = certificate()
        except (OSError, ImportError) as err:
            self._why = f"Sharing's certificate couldn't be made ({err})."
            self.changed.emit()
            return
        screens = self._screens()
        output = screens[self._monitor].name() if 0 <= self._monitor < len(screens) else "*" if self._monitor == len(screens) > 1 else ""
        password = one_time_password()
        self._had = []
        got = self._call("ShareStartWith", "sqssssbb", (output, self._port, LOGIN, password, str(cert), str(key), self._control, self._clipboard))
        why = got[0] if got else "The compositor didn't answer."
        if why:
            self._why, self._password = "Sharing didn't start: " + why, ""
        else:
            self._why, self._password, self._on = "", password, True
            self._print = fingerprint(cert)
            self._timer.start()
        self.changed.emit()

    def _stop_server(self) -> None:
        if not self._demo:
            # always asked of the compositor, on or not: a start whose answer was lost left _on false while it shared
            self._call("ShareStop", timeout=3000)
        self._on = False
        self._timer.stop()
        self._watching = []
        self._tell_island()

    @Slot()
    def stop(self) -> None:
        if self._demo:
            self.said.emit("Stopped sharing (demo)", False)
            return
        self._stop_server()
        self._password = ""
        self.changed.emit()
        self.said.emit("Stopped sharing. Nobody can see your screen.", False)

    @Slot(str)
    def copy(self, text: str) -> None:
        if QGuiApplication.instance():
            QGuiApplication.clipboard().setText(text)
            self.said.emit("Copied", False)

    @Slot(str, str, str, bool, result=str)
    def view(self, address: str, user: str, password: str, full: bool) -> str:
        """Open another computer's screen in FreeRDP's viewer."""
        host, port = split_address(address)
        if not host or " " in host:
            return "Type the other computer's address, like 192.168.1.20."
        if not user.strip():
            return "Type the name to sign in with."
        if not self._viewer:
            return "Looking at other screens needs FreeRDP's viewer (freerdp-sdl). Get it from the App Store."
        known = next((r for r in self._recent if r["host"] == host and r.get("port", PORT) == port), {})
        pin = known.get("print", "")
        if not self._demo and not pin:
            # the first time: its certificate is read, and shown to be compared with the one the other computer shows,
            # before any password goes to it (whatever answered first was trusted, a stranger on the network included)
            seen = probe_print(host, port)
            if not seen:
                return f"No Remote Desktop answered at {host}:{port}. Is sharing on there, and the address right?"
            self._pending = {"host": host, "port": port, "user": user.strip(), "password": password, "full": full, "print": seen}
            return "confirm:" + short_print(seen)
        return self._connect(host, port, user.strip(), password, full, pin)

    @Slot(result=str)
    def viewConfirmed(self) -> str:
        """The fingerprint was compared and matches: connect, and remember it (later, only that certificate is taken)."""
        p, self._pending = getattr(self, "_pending", None), None
        if not p:
            return "Type the address again."
        return self._connect(p["host"], p["port"], p["user"], p["password"], p["full"], p["print"])

    @Slot()
    def viewCancelled(self) -> None:
        self._pending = None

    def _connect(self, host: str, port: int, user: str, password: str, full: bool, pin: str) -> str:
        old = next((r for r in self._recent if r["host"] == host), {})
        entry = {"host": host, "port": port, "user": user, "name": old.get("name", ""), **({"print": pin} if pin else {})}
        self._recent = [entry] + [r for r in self._recent if r["host"] != host]
        del self._recent[8:]
        self._keep()
        self.changed.emit()
        if self._demo:
            return ""
        try:
            kid = subprocess.Popen([self._viewer, "/args-from:stdin"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   start_new_session=True)
            kid.stdin.write(("\n".join(viewer_args(host, port, user, password, full, pin)) + "\n").encode())
            kid.stdin.close()
            self._kids.append(kid)
        except OSError as e:
            return f"The viewer didn't start: {e.strerror}"
        self.said.emit(f"Connecting to {host}…", False)
        return ""

    @Slot(str, str)
    def rename(self, host: str, name: str) -> None:
        for r in self._recent:
            if r["host"] == host:
                r["name"] = name.strip()
        self._keep()
        self.changed.emit()

    @Slot(str)
    def forget(self, host: str) -> None:
        self._recent = [r for r in self._recent if r["host"] != host]
        self._keep()
        self.changed.emit()

    def leaving(self) -> None:
        """The window closed: sharing never outlives it (asked to stop even if this window never heard it start)."""
        if self._on or not self._demo:
            self._stop_server()
