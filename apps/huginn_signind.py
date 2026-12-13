#!/usr/bin/env python3
"""Huginn's sign-in service: what stands between the computer starting and somebody's desktop.

It runs as root from huginn-signin.service (the system's display-manager.service), owns the first screen (VT 1), and
does three things and nothing else:

  * shows the sign-in screen: Huginn's own greeter (shell/huginn_greeter.py under huginn-compositor), as the
    `huginn-greeter` account, which can do nothing but draw and ask this service;
  * checks a password when the greeter asks, through PAM (/etc/pam.d/huginn-signin), with a wait that grows after
    wrong tries;
  * starts that person's session (/usr/bin/huginn-session) as them, registered with logind, and when it ends shows
    the sign-in screen again.

The greeter never sees a password checked and never becomes anyone: it sends a name and a password down a socket only
its account can open, and is told yes or no. On yes it plays the wake and leaves; the session starts on the same
screen once it has gone.

Each sign-in is done by a worker process of its own (this file with --worker): PAM's modules run there, so one that
crashes or hangs takes a worker down, not the service. The worker keeps the PAM session open for as long as the
person is signed in and closes it when their session ends.

    /etc/huginn/signin.conf.d/*.conf     [Autologin] User= Session= Relogin=   (the installer and Settings write it)
    /var/lib/huginn-signin/state.json    who signed in last
    /run/huginn-signin/greeter.sock      the greeter's way in (owned by huginn-greeter, mode 600)
    /run/huginn-signin/frame/            the greeter's last picture of each screen as its wake ends (last-<screen>.png),
                                         which the desktop shows over itself for a moment and fades: the handover is
                                         the same picture on both sides (owned by huginn-greeter; anyone may read it)

Messages are one JSON object per line. From the greeter: {"op": "people"}, {"op": "signin", "user", "password",
"session"}, {"op": "power", "what": "sleep" | "restart" | "off"}.

    huginn_signind.py                 the service (root)
    huginn_signind.py --worker FD     one sign-in (started by the service)
    huginn_signind.py --people        prints who the sign-in screen would list (anyone may ask)
"""
import configparser
import fcntl
import json
import os
import pwd
import re
import selectors
import signal
import socket
import struct
import subprocess
import sys
import termios
import time
from pathlib import Path

GREETER_USER = "huginn-greeter"
GREETER_COMMAND = ["/usr/libexec/huginn-greeter-session"]
SESSIONS = {"huginn": ("Sunna OS", ["/usr/bin/huginn-session"]), "game": ("Game Mode", ["/usr/bin/huginn-session", "--game"])}
VT = 1
SHELLS_THAT_READ_A_PROFILE = ("sh", "bash", "dash", "zsh", "ksh")
NO_SIGN_IN_SHELLS = ("nologin", "false", "sync", "halt", "shutdown")
PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/usr/games:/usr/local/games:/snap/bin"
TRIES_BEFORE_WAITING = 5          # wrong passwords in a row for one name before a wait
FIRST_WAIT, LONGEST_WAIT = 30, 600
GREETER_LEAVES_WITHIN = 12.0      # after a right password: its wake, then it must be gone (slow computers take a while to close it)
READY_MOST = 8.0                  # a session started behind the sign-in screen: how long it may take to be ready before it's shown anyway
GREETER_AFTER_GO = 15.0           # ...and how long the sign-in screen's last picture is kept for its first frame, at most
GREETER_QUICK, GREETER_GIVES_UP = 20.0, 4   # a greeter that ends this soon, this many times running: something's broken
AUTOLOGIN_QUICK = 10.0            # a by-itself sign-in that ends this soon isn't tried again
WRONG = "Wrong password."


def say(*a) -> None:
    print("huginn-signin:", *a, file=sys.stderr, flush=True)


# ---------------------------------------------------------------------------------------------------- what's on disk
def uid_range(root: Path = Path("/")) -> tuple:
    """The uids of people (not services), from login.defs."""
    lo, hi = 1000, 60000
    try:
        for line in (root / "etc/login.defs").read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[1].isdigit():
                if parts[0] == "UID_MIN":
                    lo = int(parts[1])
                elif parts[0] == "UID_MAX":
                    hi = int(parts[1])
    except OSError:
        pass
    return lo, hi


def may_sign_in(pw, lo: int, hi: int) -> bool:
    """A person's account: an ordinary uid and a shell that is one. (Never root: the sign-in screen is for people.)"""
    return lo <= pw.pw_uid <= hi and os.path.basename(pw.pw_shell or "") not in NO_SIGN_IN_SHELLS


def people(root: Path = Path("/"), everyone=None) -> list:
    """Who the sign-in screen lists: [{name, full, face}], by name. AccountsService's hidden accounts are left out."""
    lo, hi = uid_range(root)
    out = []
    for pw in (everyone if everyone is not None else pwd.getpwall()):
        if not may_sign_in(pw, lo, hi):
            continue
        acc = root / "var/lib/AccountsService/users" / pw.pw_name
        try:
            if "SystemAccount=true" in acc.read_text(encoding="utf-8", errors="replace"):
                continue
        except OSError:
            pass
        face = root / "var/lib/AccountsService/icons" / pw.pw_name
        out.append({"name": pw.pw_name, "full": (pw.pw_gecos or "").split(",")[0] or pw.pw_name,
                    "face": str(face) if face.is_file() else ""})
    return sorted(out, key=lambda p: p["full"].lower())


def read_conf(root: Path = Path("/")) -> dict:
    """{user, session, relogin} from /etc/huginn/signin.conf and signin.conf.d/*.conf (later files win)."""
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    cp.optionxform = str
    files = [root / "etc/huginn/signin.conf"] + sorted((root / "etc/huginn/signin.conf.d").glob("*.conf"))
    for f in files:
        try:
            cp.read_string(f.read_text(encoding="utf-8", errors="replace"))
        except (OSError, configparser.Error):
            continue
    auto = cp["Autologin"] if cp.has_section("Autologin") else {}
    session = (auto.get("Session", "") or "huginn").strip().removesuffix(".desktop")
    session = {"huginn-game": "game"}.get(session, session)
    return {"user": auto.get("User", "").strip(), "session": session if session in SESSIONS else "huginn",
            "relogin": auto.get("Relogin", "false").strip().lower() == "true"}


REALMS = ("aurora", "bifrost", "muspelheim", "niflheim")
PEOPLE_SHOWN = ("all", "last", "none")


def look(root: Path = Path("/")) -> dict:
    """How the sign-in screen looks, for everyone: [Look] in the same files (Settings writes signin.conf.d/10-look.conf
    through huginn-login-look, as an administrator).
        Realm=        own | aurora | bifrost | muspelheim | niflheim     its wallpaper: each person's own (their
                      desktop's realm or picture, whoever is picked in the dock), or one realm for everyone (own)
        People=       all | last | none     who is in the dock: everyone; only whoever signed in last (the others
                      type their name); no one (everyone types their name) (all)
        LightByDay=   true | false          light between sunrise and sunset (false)"""
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    cp.optionxform = str
    for f in [root / "etc/huginn/signin.conf"] + sorted((root / "etc/huginn/signin.conf.d").glob("*.conf")):
        try:
            cp.read_string(f.read_text(encoding="utf-8", errors="replace"))
        except (OSError, configparser.Error):
            continue
    realm = cp.get("Look", "Realm", fallback="own").strip().lower()
    shown = cp.get("Look", "People", fallback="all").strip().lower()
    return {"realm": realm if realm in REALMS or realm == "own" else "own", "people": shown if shown in PEOPLE_SHOWN else "all",
            "light": cp.get("Look", "LightByDay", fallback="false").strip().lower() == "true"}


def look_realm(root: Path = Path("/")) -> str:
    """Which realm the sign-in screen wears (look()): "own" (each person's) when nothing says."""
    return look(root)["realm"]


def _games_left_out(root: Path) -> bool:
    try:
        import huginn_included
        return "games" in huginn_included.left_out(root)
    except Exception:                                   # noqa: BLE001  (no such module on an older system)
        return False


def sessions(root: Path = Path("/")) -> list:
    """The sessions there are to choose from: Huginn OS always, Game Mode when its entry is installed (and Valhalla
    wasn't left out when Huginn was installed: Steam's big-screen mode is what Game Mode is)."""
    out = [{"id": "huginn", "name": SESSIONS["huginn"][0]}]
    if (root / "usr/share/wayland-sessions/huginn-game.desktop").exists() and not _games_left_out(root):
        out.append({"id": "game", "name": SESSIONS["game"][0]})
    return out


def load_state(root: Path) -> dict:
    try:
        d = json.loads((root / "var/lib/huginn-signin/state.json").read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(root: Path, **changes) -> None:
    d = {**load_state(root), **changes}
    where = root / "var/lib/huginn-signin"
    try:
        # (root's alone: who signed in last is told to the sign-in screen over its socket, not read by anyone)
        if str(Path(__file__).resolve().parent) not in sys.path:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
        import huginn_store
        huginn_store.write_json(where / "state.json", d, mode=0o600)
    except OSError as err:
        say("can't remember who signed in:", err)


def _become_only(pw) -> None:
    """In a child about to read someone's files: be them, with nothing of root's left (or end)."""
    if os.geteuid() == 0:
        os.setgroups([])
        os.setgid(pw.pw_gid)
        os.setuid(pw.pw_uid)
        if os.geteuid() == 0 or os.getuid() != pw.pw_uid:
            os._exit(1)


WALL_MOST = 48 * 1024 * 1024           # a picture of one's own the sign-in screen will wear, at most


def copy_as(pw, src: str, dest: Path, most: int = WALL_MOST, timeout: float = 6.0, mode: int = 0o644, group: int = -1) -> bool:
    """Copy one of someone's files to `dest` (a folder of the service's), read in a process of its own that has become
    that person first, as read_as: only what they could read anyway, a regular file, at most `most` bytes. Nothing is
    made of what's in it here: the sign-in screen (an account of its own) is what opens it. True when copied."""
    import stat
    part = dest.with_name("." + dest.name + ".part")
    try:
        part.unlink()
    except OSError:
        pass
    try:
        out = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, mode)
    except OSError:
        return False
    pid = os.fork()
    if pid == 0:                                                       # the child: become them, copy, go
        code = 1
        try:
            _become_only(pw)
            fd = os.open(src, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
            st = os.fstat(fd)
            if stat.S_ISREG(st.st_mode) and 0 < st.st_size <= most:
                left = most + 1
                while left > 0:
                    chunk = os.read(fd, min(1 << 20, left))
                    if not chunk:
                        break
                    left -= len(chunk)
                    while chunk:
                        chunk = chunk[os.write(out, chunk):]
                code = 0 if left > 0 else 1
        except BaseException:                                          # noqa: BLE001  (whatever it is: not copied)
            code = 1
        finally:
            os._exit(code)
    os.close(out)
    code, until = 1, time.monotonic() + timeout
    try:
        while time.monotonic() < until:
            done, status = os.waitpid(pid, os.WNOHANG)
            if done:
                code = os.waitstatus_to_exitcode(status)
                break
            time.sleep(0.02)
        else:
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
    except OSError:
        pass
    try:
        if code == 0 and 0 < part.stat().st_size <= most:
            if group >= 0 and os.geteuid() == 0:
                os.chown(part, 0, group)
            os.chmod(part, mode)
            os.replace(part, dest)
            return True
    except OSError:
        pass
    try:
        part.unlink()
    except OSError:
        pass
    return False


def wall_of(name: str, look_: dict, folder: Path, group: int = -1) -> tuple:
    """What the sign-in screen wears for someone (Realm=own): (realm, picture), picture being their own picture (or a
    made live wallpaper's), copied as them to folder/<uid>.img for the screen alone, or "" for their realm's scene."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import huginn_signin_widgets as sw
    realm, src = look_.get("realm") if look_.get("realm") in REALMS else "aurora", str(look_.get("wallpaper") or "")
    try:
        pw = pwd.getpwnam(name)
    except KeyError:
        return realm, ""
    dest = folder / f"{pw.pw_uid}.img"
    if src.endswith("/wallpaper.json"):
        made, src = sw.made_picture(read_as(pw, [src], most=64 * 1024)[0], src.rsplit("/", 1)[0])
        realm = made or realm
    if src and copy_as(pw, src, dest, mode=0o640 if group >= 0 else 0o644, group=group):
        return realm, str(dest)
    try:
        dest.unlink()
    except OSError:
        pass
    return realm, ""


def person_realm(pw) -> str:
    """The realm someone's desktop wears (their settings, read as them)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import huginn_signin_widgets as sw
    return sw.look_of("", read_as(pw, [str(sw.settings_path(pw.pw_dir))])[0])["realm"]


def read_as(pw, paths: list, timeout: float = 2.0, most: int = 256 * 1024) -> list:
    """The text of these files (or "" for each that can't be read), read in a process of its own that has become the
    person first: the service never opens a file in someone's home as root, so whatever a link there points at, it
    gets only what that person could read anyway. Regular files only, at most `most` bytes each."""
    import select
    import stat
    r, w = os.pipe()
    pid = os.fork()
    if pid == 0:                                                       # the child: become them, read, say, go
        code = 1
        try:
            os.close(r)
            _become_only(pw)
            out = []
            for p in paths:
                try:
                    fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
                except OSError:
                    out.append("")
                    continue
                try:
                    st = os.fstat(fd)
                    out.append(os.read(fd, most + 1).decode("utf-8", "replace") if stat.S_ISREG(st.st_mode) and st.st_size <= most else "")
                except OSError:
                    out.append("")
                finally:
                    os.close(fd)
            data = json.dumps(out).encode("utf-8")
            while data:
                data = data[os.write(w, data):]
            code = 0
        finally:
            os._exit(code)
    os.close(w)
    buf, until = b"", time.monotonic() + timeout
    try:
        while time.monotonic() < until:
            ready, _, _ = select.select([r], [], [], max(0.0, until - time.monotonic()))
            if not ready:
                break
            chunk = os.read(r, 65536)
            if not chunk:
                break
            buf += chunk
            if len(buf) > (most + 1024) * len(paths) * 2:
                break
    finally:
        os.close(r)
        try:
            done, _ = os.waitpid(pid, os.WNOHANG)
            if not done:
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
        except OSError:
            pass
    try:
        got = json.loads(buf.decode("utf-8"))
        return [g if isinstance(g, str) else "" for g in got][:len(paths)] + [""] * (len(paths) - len(got))
    except (ValueError, TypeError):
        return [""] * len(paths)


ROTATIONS = ("normal", "left", "inverted", "right")


def screens_for_greeter(text: str) -> dict:
    """Someone's screens as Settings › Displays keeps them (~/.config/huginn/displays.json, compositor/src/displays.rs),
    kept to how each screen is driven and laid out: its resolution and refresh rate, size of things, rotation and place,
    and which is the main one. The sign-in screen's compositor drives the screens that way too, so handing the screen
    to that person's desktop needs no change of mode (a screen changing its mode goes black for a moment, or longer).
    Not HDR, mirroring or a colour profile: the desktop, started behind the sign-in screen, can't change those until
    it's in front, and would find the screen in a state it didn't choose."""
    try:
        raw = json.loads(text) if text else {}
    except ValueError:
        return {}
    out = {}
    for key, v in list(raw.items())[:32] if isinstance(raw, dict) else []:
        if key == "_main":
            if isinstance(v, str) and 0 < len(v) <= 64:
                out[key] = v
            continue
        if not isinstance(v, dict) or not 0 < len(key) <= 256:
            continue
        kept = {k: v[k] for k in ("w", "h", "mhz", "x", "y") if type(v.get(k)) is int and -65536 <= v[k] <= 1 << 20}
        if type(v.get("scale")) in (int, float) and 0.5 <= v["scale"] <= 4.0:
            kept["scale"] = v["scale"]
        if v.get("rotation") in ROTATIONS:
            kept["rotation"] = v["rotation"]
        if kept:
            out[key] = kept
    return out


def write_as(pw, path: Path, text, timeout: float = 4.0) -> bool:
    """Writes `text` to `path` (or removes it, for None) in a process of its own that has become `pw` first, as read_as
    reads: the service never writes in another account's home as root. True when done."""
    pid = os.fork()
    if pid == 0:
        code = 1
        try:
            _become_only(pw)
            if text is None:
                try:
                    os.unlink(path)
                except FileNotFoundError:
                    pass
            else:
                os.makedirs(path.parent, mode=0o700, exist_ok=True)
                if str(Path(__file__).resolve().parent) not in sys.path:
                    sys.path.insert(0, str(Path(__file__).resolve().parent))
                import huginn_store
                huginn_store.write_text(path, text, mode=0o600)
            code = 0
        except BaseException:                                          # noqa: BLE001  (whatever it is: not written)
            code = 1
        finally:
            os._exit(code)
    code, until = 1, time.monotonic() + timeout
    try:
        while time.monotonic() < until:
            done, status = os.waitpid(pid, os.WNOHANG)
            if done:
                code = os.waitstatus_to_exitcode(status)
                break
            time.sleep(0.02)
        else:
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
    except OSError:
        pass
    return code == 0


def give_greeter_screens(person, greeter) -> bool:
    """The sign-in screen drives the screens as the last person to sign in had them (screens_for_greeter): their
    settings, read as them, written as the sign-in screen's account to its own ~/.config/huginn/displays.json (removed
    when there are none, so nobody else's stay). True when the sign-in screen's file is as it should be."""
    mine = Path(greeter.pw_dir) / ".config/huginn/displays.json"
    if person is None:
        return write_as(greeter, mine, None)
    theirs = Path(person.pw_dir) / ".config/huginn/displays.json"
    screens = screens_for_greeter(read_as(person, [str(theirs)], most=256 * 1024)[0])
    return write_as(greeter, mine, json.dumps(screens, indent=1) if screens else None)


def widgets_of(name: str, system: dict) -> dict:
    """One person's sign-in widgets, as the sign-in screen may see them (huginn_signin_widgets.merge), and their own
    ways for it (look_of): {widgets, look}."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import huginn_signin_widgets as sw
    try:
        pw = pwd.getpwnam(name)
    except KeyError:
        return {"widgets": [], "look": sw.look_of("")}
    layout, snap, settings = read_as(pw, [str(sw.layout_path(pw.pw_dir)), str(sw.snapshot_path(pw.pw_dir)),
                                          str(sw.settings_path(pw.pw_dir))])
    return {"widgets": sw.merge(layout, snap, system) if layout else [], "look": sw.look_of(layout, settings)}


# ------------------------------------------------------------------------------------------------- waits after misses
class Misses:
    """Wrong passwords per name: after TRIES_BEFORE_WAITING in a row, a wait that doubles each time (30 s … 10 min).
    Kept in memory: it starts fresh when the computer does, as a person at the keyboard would expect."""

    MOST = 500

    def __init__(self, now=time.monotonic):
        self.now, self.count, self.until, self.seen = now, {}, {}, {}

    def wait(self, user: str) -> int:
        """Seconds until this name may be tried again (0: now)."""
        return max(0, int(self.until.get(user, 0) - self.now() + 0.999))

    def missed(self, user: str) -> None:
        # names nobody has aren't kept for ever: when there are too many, the oldest that aren't waiting go (it used
        # to forget them all, so 500 made-up names wiped a real person's ten-minute wait)
        if len(self.count) >= self.MOST and user not in self.count:
            t = self.now()
            free = sorted((k for k in self.count if self.until.get(k, 0) <= t), key=lambda k: self.seen.get(k, 0))
            for k in free[:max(1, len(self.count) - self.MOST + 1)]:
                self.count.pop(k, None)
                self.until.pop(k, None)
                self.seen.pop(k, None)
            if len(self.count) >= self.MOST:
                return
        n = self.count[user] = self.count.get(user, 0) + 1
        self.seen[user] = self.now()
        if n >= TRIES_BEFORE_WAITING:
            self.until[user] = self.now() + min(LONGEST_WAIT, FIRST_WAIT * 2 ** (n - TRIES_BEFORE_WAITING))

    def right(self, user: str) -> None:
        self.count.pop(user, None)
        self.until.pop(user, None)
        self.seen.pop(user, None)


def no_dump() -> None:
    """No core file with a password in it from this process (it's root, and holds them for a moment). Only this
    process: a person's session, started from it as them, dumps as usual (the flag goes when the user changes)."""
    try:
        import ctypes
        import ctypes.util
        ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6").prctl(4, 0, 0, 0, 0)   # PR_SET_DUMPABLE, 0
    except (OSError, AttributeError):
        pass


CONTROL = re.compile(r"[\x00-\x1f\x7f]")
CHECK_MOST = 30.0                    # seconds a password check may take before it's stopped (and is a no)
EXPIRED = "Your password has expired. Choose a new one."


def _text(s: str) -> bool:
    """Text that can be written as UTF-8 (a lone surrogate, from a JSON escape, can't)."""
    try:
        s.encode("utf-8")
        return True
    except UnicodeEncodeError:
        return False


def wait_words(seconds: int) -> str:
    if seconds >= 90:
        return f"Too many tries. Wait {round(seconds / 60)} minutes."
    return f"Too many tries. Wait {seconds} second{'' if seconds == 1 else 's'}."


# ------------------------------------------------------------------------------------------------------ the service
class Line:
    """A socket that speaks one JSON object per line."""

    def __init__(self, sock: socket.socket):
        self.sock, self.buf, self.gone = sock, b"", False
        sock.setblocking(False)

    def fileno(self) -> int:
        return self.sock.fileno()

    def read(self) -> list:
        """Every whole message that has arrived; sets `gone` when the other end has closed."""
        try:
            while True:
                chunk = self.sock.recv(65536)
                if not chunk:
                    self.gone = True
                    break
                self.buf += chunk
                if len(self.buf) > 1 << 20:                         # nothing honest sends a megabyte
                    self.gone, self.buf = True, b""
                    break
        except BlockingIOError:
            pass
        except OSError:
            self.gone = True
        out = []
        while b"\n" in self.buf:
            raw, self.buf = self.buf.split(b"\n", 1)
            try:
                msg = json.loads(raw.decode("utf-8"))
            except ValueError:
                continue
            if isinstance(msg, dict):
                out.append(msg)
        return out

    def send(self, msg: dict) -> None:
        try:
            self.sock.setblocking(True)
            self.sock.sendall((json.dumps(msg) + "\n").encode("utf-8"))
        except OSError:
            self.gone = True
        finally:
            try:
                self.sock.setblocking(False)
            except OSError:
                pass

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


class Worker(Line):
    """One sign-in's worker process, from the service's side."""

    def __init__(self, argv: list, job: dict):
        ours, theirs = socket.socketpair()
        self.proc = subprocess.Popen(argv + [str(theirs.fileno())], pass_fds=[theirs.fileno()], stdin=subprocess.DEVNULL)
        theirs.close()
        super().__init__(ours)
        self.user, self.kind, self.asked_by, self.started_at = job["user"], job["class"], None, time.monotonic()
        self.session = job.get("session", "")
        self.auto = False
        self.early = False                 # started behind the sign-in screen (on a terminal of its own)
        self.started_at_ok = None          # when its session started
        self.ready = False                 # its desktop said it has loaded
        self.stopped_by_us = False
        self.send(job)

    def stop(self) -> None:
        self.send({"stop": True})

    def kill(self) -> None:
        try:
            self.proc.terminate()
        except OSError:
            pass


class Service:
    def __init__(self, root: Path = Path("/"), worker_argv=None, run_dir=None, power=None, now=time.monotonic, warm=None, widgets=None, walls=None):
        self.root = root
        self.worker_argv = worker_argv or [sys.executable, "-I", os.path.abspath(__file__), "--worker"]
        self.run_dir = Path(run_dir) if run_dir else root / "run/huginn-signin"
        self.power = power or self._power
        self.warm = warm or (self._warm if str(root) == "/" else (lambda user: None))
        self.widgets = widgets or (widgets_of if str(root) == "/" else (lambda name, system: []))
        self.walls = walls or (wall_of if str(root) == "/" else (lambda name, look_, folder, group=-1: (look_.get("realm") or "aurora", "")))
        self.now = now
        self.misses = Misses(now)
        self.sel = selectors.DefaultSelector()
        self.clients, self.greeter, self.checking, self.pending, self.session = [], None, None, None, None
        self.pending_since = 0.0
        self.greeter_fails, self.autologin_done, self.ending = 0, False, False
        self.server = None

    # .................................................................................................. setting up
    def listen(self) -> None:
        self.run_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.run_dir, 0o755)                              # noqa: S103  (a folder anyone may look in; the socket in it is the greeter's alone)
        path = self.run_dir / "greeter.sock"
        try:
            path.unlink()
        except OSError:
            pass
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        old = os.umask(0o177)
        try:
            self.server.bind(str(path))
        finally:
            os.umask(old)
        try:
            self.greeter_uid = pwd.getpwnam(GREETER_USER).pw_uid
        except KeyError:
            self.greeter_uid = os.geteuid()                         # (a test, or a system without the account: us)
        if os.geteuid() == 0:
            os.chown(path, self.greeter_uid, 0)
        frames = self.run_dir / "frame"                            # the greeter's last pictures (see the top)
        frames.mkdir(exist_ok=True)
        os.chmod(frames, 0o755)                                    # noqa: S103  (read by the desktop that follows)
        if os.geteuid() == 0:
            os.chown(frames, self.greeter_uid, 0)
        walls = self.run_dir / "walls"                             # each person's own picture, for the sign-in screen alone
        walls.mkdir(exist_ok=True)
        try:
            self.greeter_gid = pwd.getpwnam(GREETER_USER).pw_gid if os.geteuid() == 0 else -1
        except KeyError:
            self.greeter_gid = -1
        if os.geteuid() == 0 and self.greeter_gid >= 0:
            os.chown(walls, 0, self.greeter_gid)
            os.chmod(walls, 0o750)
        self.server.listen(4)
        self.server.setblocking(False)
        self.sel.register(self.server, selectors.EVENT_READ, "server")
        if self.root == Path("/"):                                     # started properly: the fallback isn't wanted now
            try:
                Path("/run/huginn-signin.failed").unlink()
            except OSError:
                pass

    def _allowed(self, conn: socket.socket) -> bool:
        """Only the greeter's account (or root) may talk to the service, whatever the file's permissions say."""
        try:
            _pid, uid, _gid = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")))
        except OSError:
            return False
        return uid in (0, self.greeter_uid)

    # ................................................................................................ starting things
    def _spawn(self, job: dict) -> Worker:
        w = Worker(self.worker_argv, job)
        w.started_at = self.now()
        self.sel.register(w, selectors.EVENT_READ, "worker")
        return w

    def clear_frames(self) -> None:
        """Last pictures from an earlier sign-in go (each sign-in's are its own)."""
        for old in (self.run_dir / "frame").glob("*.png"):
            try:
                old.unlink()
            except OSError:
                pass

    def start_greeter(self) -> None:
        self.clear_frames()
        if os.geteuid() == 0 and self.root == Path("/"):               # (the real thing: not a test's folder)
            try:
                last = load_state(self.root).get("user")
                person = pwd.getpwnam(last) if isinstance(last, str) and last else None
                give_greeter_screens(person, pwd.getpwnam(GREETER_USER))
            except Exception as err:                                    # noqa: BLE001  (the screens as they come, then)
                say("couldn't give the sign-in screen the last person's screens:", err)
        self.greeter =self._spawn({"class": "greeter", "service": "huginn-signin-greeter", "user": GREETER_USER, "password": None,
                                    "command": GREETER_COMMAND, "vt": VT, "go": True,
                                    "env": {"HUGINN_SIGNIN_SOCK": str(self.run_dir / "greeter.sock"),
                                            "HUGINN_SIGNIN_FRAMES": str(self.run_dir / "frame")}})

    def start_autologin(self, conf: dict) -> None:
        say("signing", conf["user"], "in by itself")
        self.session = self._spawn({"class": "user", "service": "huginn-signin-autologin", "user": conf["user"], "password": None,
                                    "command": SESSIONS[conf["session"]][1], "session": conf["session"], "vt": VT, "go": True, "env": {}})
        self.session.auto = True

    def next(self) -> None:
        """Nobody is signed in and no sign-in screen is up: put up whichever comes next."""
        if self.ending or self.greeter or self.session or self.pending:
            return
        conf = read_conf(self.root)
        if conf["user"] and not self.autologin_broken and (not self.autologin_done or conf["relogin"]):
            self.autologin_done = True
            self.start_autologin(conf)
        else:
            self.start_greeter()

    # ................................................................................................... the greeter asks
    def _people(self) -> dict:
        last = load_state(self.root)
        everyone = people(self.root)
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import huginn_signin_widgets as sw
        seen = look(self.root)
        # who the dock shows (Settings › Sign-In Screen, for everyone): the others type their name, and a list that
        # isn't shown isn't sent either
        if seen["people"] == "none":
            who, last_user = [], ""
        elif seen["people"] == "last":
            who = [p for p in everyone if p["name"] == last.get("user")]
            last_user = last.get("user", "") if who else ""
        else:
            who, last_user = everyone, last.get("user", "")
        system = sw.system_status(self.root)
        for p in who[:12]:                                              # each person's widgets and ways (most have none)
            try:
                got = self.widgets(p["name"], system)
            except Exception as err:                                    # noqa: BLE001  (someone's odd files never stop the sign-in screen)
                say("couldn't read", p["name"] + "'s sign-in widgets:", err)
                got = []
            got = got if isinstance(got, dict) else {"widgets": got}
            p["widgets"] = got.get("widgets") or []
            p["look"] = dict(got.get("look") or sw.look_of(""))
            if seen["realm"] == "own":                                  # their desktop's realm, or their own picture
                try:
                    realm, picture = self.walls(p["name"], p["look"], self.run_dir / "walls", getattr(self, "greeter_gid", -1))
                except Exception as err:                                # noqa: BLE001
                    say("couldn't copy", p["name"] + "'s wallpaper:", err)
                    realm, picture = p["look"].get("realm") or "aurora", ""
                p["look"].update(realm=realm, picture=picture)
            p["look"].pop("wallpaper", None)                            # (where it is in their home isn't the screen's business)
        try:
            host = (self.root / "etc/hostname").read_text(encoding="utf-8").strip()
        except OSError:
            host = ""
        return {"op": "people", "people": who, "last": last_user, "lastSession": last.get("session", "huginn"),
                "sessions": sessions(self.root), "host": host, "others": seen["people"] == "last"}

    def _signin(self, client: Line, msg: dict) -> None:
        user, password, session = msg.get("user"), msg.get("password"), msg.get("session") or "huginn"
        new = msg.get("new")                                             # an expired password's replacement, with the old
        if not isinstance(user, str) or not isinstance(password, str) or not user or len(user) > 256 or len(password) > 4096 \
                or CONTROL.search(user) or "\x00" in password or not _text(password) or not _text(user) \
                or (new is not None and (not isinstance(new, str) or not new or len(new) > 4096 or "\x00" in new or not _text(new))):
            # (a name with control characters in it would have gone into the journal as it was; a lone surrogate
            # from a JSON escape killed the worker, and wasn't counted)
            if isinstance(user, str) and _text(user) and not CONTROL.search(user) and 0 < len(user) <= 256:
                self.misses.missed(user)
            client.send({"op": "signin", "ok": False, "why": WRONG})
            return
        if self.checking or self.pending or self.session:
            client.send({"op": "signin", "ok": False, "why": "Still working on the last try."})
            return
        wait = self.misses.wait(user)
        if wait:
            client.send({"op": "signin", "ok": False, "why": wait_words(wait), "wait": wait})
            return
        if session not in SESSIONS:
            session = "huginn"
        # how the desktop carries on from the sign-in screen's last picture (its dock, light or not, or plainly after
        # the fade): the shell's arrival (huginn_shell.py) reads it
        arrival = msg.get("arrival") if msg.get("arrival") in ("dock", "dock-light", "plain") else "dock"
        job = {"class": "user", "service": "huginn-signin", "user": user, "password": password,
               "command": SESSIONS[session][1], "session": session, "vt": VT, "go": False,
               "env": {"HUGINN_ARRIVAL": arrival, "HUGINN_ARRIVAL_FRAMES": str(self.run_dir / "frame")}}
        if new is not None:
            job["new"] = new
        self.checking = self._spawn(job)
        self.checking.asked_by = client
        self.checking.checking_since = self.now()

    def _warm(self, user: str) -> None:
        """A right password: the person's own service manager (systemd --user) is started now, while the sign-in
        screen plays its wake, so their session doesn't wait for it on a black screen."""
        try:
            uid = pwd.getpwnam(user).pw_uid
            subprocess.Popen(["systemctl", "start", "--no-block", f"user@{uid}.service"], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (KeyError, OSError):
            pass

    def _power(self, what: str) -> None:
        verb = {"sleep": "suspend", "restart": "reboot", "off": "poweroff"}[what]
        subprocess.Popen(["systemctl", verb], stdin=subprocess.DEVNULL)

    def on_client(self, client: Line) -> None:
        try:
            self._on_client(client)
        except Exception as err:                                       # noqa: BLE001
            # whatever a message did, it ends that connection, not the service (which, failing three times in a
            # minute, would leave the machine on the fallback sign-in)
            say("a message from the sign-in screen couldn't be handled:", type(err).__name__)
            client.gone = True
        if client.gone:
            self.drop(client)

    def _on_client(self, client: Line) -> None:
        for msg in client.read():
            if not isinstance(msg, dict):
                continue
            op = msg.get("op")
            if op == "people":
                client.send(self._people())
            elif op == "signin":
                self._signin(client, msg)
            elif op == "leaving":                                       # its wake has played: its last picture stays up
                self.greeter_leaving = True
                self.maybe_switch()
            elif op == "power" and msg.get("what") in ("sleep", "restart", "off"):
                # (only from the sign-in screen, where nobody's work is open: a session asks logind itself; and not
                # while a password is being checked or a desktop is starting behind it)
                if not self.session and not self.pending and not self.checking:
                    say("the sign-in screen asked to", msg["what"])
                    self.power(msg["what"])

    def drop(self, line: Line) -> None:
        try:
            self.sel.unregister(line)
        except (KeyError, ValueError):
            pass
        line.close()
        if line in self.clients:
            self.clients.remove(line)

    # ....................................................................................................... the workers say
    def on_worker(self, w: Worker) -> None:
        for msg in w.read():
            if "auth" in msg and w is self.checking:
                self.checking = None
                asker = w.asked_by
                if msg["auth"]:
                    self.misses.right(w.user)
                    self.warm(w.user)
                    w.early = msg.get("early") is True
                    self.pending, self.pending_since, self.greeter_leaving = w, self.now(), False
                    if asker and not asker.gone:
                        asker.send({"op": "signin", "ok": True})
                    self.maybe_switch()
                elif msg.get("expired") is True:                           # right, but it has to be changed first
                    self.misses.right(w.user)
                    if asker and not asker.gone:
                        asker.send({"op": "signin", "ok": False, "why": msg.get("why") or EXPIRED, "wait": 0, "expired": True})
                else:
                    self.misses.missed(w.user)
                    wait = self.misses.wait(w.user)
                    why = msg.get("why") or WRONG
                    if asker and not asker.gone:
                        asker.send({"op": "signin", "ok": False, "why": wait_words(wait) if wait else why, "wait": wait})
            elif "started" in msg:
                if msg["started"] and w is self.pending:
                    w.started_at_ok = self.now()
                    say(w.user, "is signing in" + (" (behind the sign-in screen, on its own terminal)" if w.early else ""))
                    self.maybe_switch()
                elif w is self.session and msg["started"]:
                    say(w.user, "is signed in" if w.kind == "user" else "(the sign-in screen) is up")
                elif not msg["started"]:
                    say("couldn't start", "the sign-in screen:" if w.kind == "greeter" else f"{w.user}'s session:", msg.get("why", ""))
            elif msg.get("ready") and w is self.pending:
                w.ready = True
                say(w.user + "'s desktop is ready")
                self.maybe_switch()
            elif "shown" in msg and w is self.session:
                say(w.user, "is signed in" if msg["shown"] else "is signed in (its terminal didn't come to the front)")
                if not msg["shown"]:
                    self._greeter_goes()
            elif "drawn" in msg and w is self.session:                 # the desktop's first frame is up: the sign-in screen can go
                if not msg["drawn"]:
                    say(w.user + "'s desktop hasn't drawn yet: the sign-in screen goes anyway")
                self._greeter_goes()
        if w.gone or w.proc.poll() is not None:
            self._ended(w)

    greeter_leaving = False

    def maybe_switch(self) -> None:
        """Hands the screen to the person whose password was right, when it's time: the greeter has played its wake
        (or gone, or taken too long) and, for a session started behind it, that desktop is ready (or has had long
        enough). Until then the greeter's last picture stays on the screen."""
        w = self.pending
        if w is None:
            return
        greeter_done = self.greeter is None or self.greeter_leaving or self.now() - self.pending_since > GREETER_LEAVES_WITHIN
        if w.early:
            if w.started_at_ok is None:
                return                                                 # (still opening the session)
            desktop_ready = w.ready or self.now() - w.started_at_ok > READY_MOST
            if not (greeter_done and desktop_ready):
                return
        elif not greeter_done:
            return
        if self.greeter is not None and not self.greeter_leaving and self.now() - self.pending_since > GREETER_LEAVES_WITHIN:
            say("the sign-in screen didn't finish its wake in time: handing over anyway")
        self._go()

    def _go(self) -> None:
        """The person whose password was right gets the screen; the sign-in screen goes. A session started behind it
        is brought to the front while the sign-in screen is still there: its last picture stays on the screen until
        the desktop has drawn its first frame over it (the worker says "drawn"), so there's never a black moment."""
        w, self.pending = self.pending, None
        if w is None:
            return
        self.session = w
        w.send({"go": True})
        if w.early and self.greeter is not None:
            self.letting_go = self.now()
        else:
            self._greeter_goes()

    letting_go = None

    def _greeter_goes(self) -> None:
        self.letting_go = None
        if self.greeter is not None:
            self.greeter.stopped_by_us = True
            self.greeter.stop()

    def _ended(self, w: Worker) -> None:
        for m in w.read():                                             # (anything it said on its way out)
            if m.get("started") is False:
                say("couldn't start", w.user + ":", m.get("why", ""))
        self.drop(w)
        try:
            w.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            w.kill()
        if w is self.checking:                                         # died while checking: say no, never yes
            self.checking = None
            self.misses.missed(w.user)                                 # (and it counts: crashing it isn't a free try)
            if w.asked_by and not w.asked_by.gone:
                w.asked_by.send({"op": "signin", "ok": False, "why": "The password can't be checked right now."})
        elif w is self.pending:
            self.pending = None
            say(w.user + "'s session ended before it was shown")
            if self.greeter is not None:                               # its wake played for nothing: start it afresh
                self.greeter.stopped_by_us = True
                self.greeter.stop()
                return
        elif w is self.greeter:
            self.greeter = None
            for c in list(self.clients):                               # its connections go with it
                self.drop(c)
            if self.pending:
                self.greeter_fails = 0
                self.greeter_leaving = True
                self.maybe_switch()
                return
            if w.stopped_by_us or self.letting_go is not None:             # (or gone by itself while the desktop came up)
                self.letting_go = None
                self.greeter_fails = 0
                self.next()
                return
            quick = self.now() - w.started_at < GREETER_QUICK
            self.greeter_fails = self.greeter_fails + 1 if quick else 0
            if self.greeter_fails >= GREETER_GIVES_UP:
                say("the sign-in screen keeps stopping: giving up, so the system can fall back to something that works")
                self.ending = True
                self.failed = True
                return
        elif w is self.session:
            self.session = None
            if self.letting_go is not None:                            # ended at once: a fresh sign-in screen, not the old picture
                self._greeter_goes()
            if w.kind == "user":
                say(w.user, "signed out")
                if w.auto and self.now() - w.started_at < AUTOLOGIN_QUICK:
                    say("signing in by itself ended at once: showing the sign-in screen instead")
                    self.autologin_broken = True
                save_state(self.root, user=w.user, session=w.session or "huginn")
        self.next()

    # ......................................................................................................... running
    failed = False
    autologin_broken = False

    def tick(self) -> None:
        """Things that depend on time passing: a desktop slow to be ready, a greeter slow to finish its wake, a
        password check that has hung (an LDAP server gone quiet, a wedged helper): stopped after CHECK_MOST, a no."""
        if self.checking is not None and self.now() - getattr(self.checking, "checking_since", self.now()) > CHECK_MOST:
            say("a password check took too long: stopped")
            self.checking.kill()
        if self.pending:
            self.maybe_switch()
        if self.letting_go is not None and self.now() - self.letting_go > GREETER_AFTER_GO:
            self._greeter_goes()

    def step(self, timeout: float = 0.5) -> None:
        for key, _ in self.sel.select(timeout):
            if key.data == "server":
                try:
                    conn, _ = self.server.accept()
                except OSError:
                    continue
                if not self._allowed(conn) or len(self.clients) >= 8:
                    conn.close()
                    continue
                line = Line(conn)
                self.clients.append(line)
                self.sel.register(line, selectors.EVENT_READ, "client")
            elif key.data == "client":
                self.on_client(key.fileobj)
            elif key.data == "worker":
                self.on_worker(key.fileobj)
        for w in (self.greeter, self.checking, self.pending, self.session):   # one that died without a word
            if w and w.proc.poll() is not None:
                self.on_worker(w)
        self.tick()

    def stop(self) -> None:
        """Ending the service ends what it started: the sign-in screen, and a session if there is one."""
        self.ending = True
        ws = [w for w in (self.greeter, self.checking, self.pending, self.session) if w]
        for w in ws:
            w.stop()
        until = time.monotonic() + 12
        for w in ws:
            try:
                w.proc.wait(timeout=max(0.1, until - time.monotonic()))
            except subprocess.TimeoutExpired:
                w.kill()
        if self.server:
            self.server.close()
            try:
                (self.run_dir / "greeter.sock").unlink()
            except OSError:
                pass

    def run(self) -> int:
        self.listen()
        self.next()
        while not self.ending:
            self.step()
        self.stop()
        return 1 if self.failed else 0


# ----------------------------------------------------------------------------------------------------------- a worker
KDSETMODE, KD_TEXT, VT_ACTIVATE, VT_WAITACTIVE, VT_OPENQRY = 0x4B3A, 0, 0x5606, 0x5607, 0x5600


def free_vt() -> int:
    """A virtual terminal nobody has open (the kernel's VT_OPENQRY), or 0 when there's none to have (no terminals)."""
    try:
        fd = os.open("/dev/tty0", os.O_RDWR | os.O_NOCTTY)
    except OSError:
        return 0
    try:
        n = struct.unpack("i", fcntl.ioctl(fd, VT_OPENQRY, struct.pack("i", 0)))[0]
    except OSError:
        n = 0
    finally:
        os.close(fd)
    return n if 2 <= n <= 63 else 0


def ready_screen(vt: int) -> int:
    """Opens a terminal for a session that starts behind the sign-in screen, without bringing it to the front. Its fd,
    or -1."""
    try:
        fd = os.open(f"/dev/tty{vt}", os.O_RDWR | os.O_NOCTTY)
    except OSError:
        return -1
    try:
        fcntl.ioctl(fd, KDSETMODE, KD_TEXT)
        os.write(fd, b"\033[2J\033[H\033[?25l")
    except OSError:
        pass
    return fd


def show_screen(vt: int, within: float = 3.0) -> bool:
    """Brings a terminal to the front (logind then makes the session on it the active one). True once it is."""
    try:
        fd = os.open("/dev/tty0", os.O_RDWR | os.O_NOCTTY)
    except OSError:
        return False
    try:
        fcntl.ioctl(fd, VT_ACTIVATE, vt)
    except OSError:
        return False
    finally:
        os.close(fd)
    until = time.monotonic() + within
    while time.monotonic() < until:
        try:
            if Path("/sys/class/tty/tty0/active").read_text().strip() == f"tty{vt}":
                return True
        except OSError:
            return True                                              # (can't tell: it was asked for)
        time.sleep(0.02)
    return False


def take_screen(vt: int) -> int:
    """Opens the screen's terminal and brings it to the front; returns its fd (or -1: no such terminal, as in a test)."""
    try:
        fd = os.open(f"/dev/tty{vt}", os.O_RDWR | os.O_NOCTTY)
    except OSError:
        return -1
    for req, arg in ((KDSETMODE, KD_TEXT), (VT_ACTIVATE, vt), (VT_WAITACTIVE, vt)):
        try:
            fcntl.ioctl(fd, req, arg)
        except OSError:
            pass
    try:
        # whatever start-up wrote there is wiped and the cursor hidden: between the sign-in screen leaving and the
        # session drawing, the screen is plain black, not a page of text
        os.write(fd, b"\033[2J\033[H\033[?25l")
    except OSError:
        pass
    return fd


def session_log(home: str, kind: str) -> int:
    """Where the session's own messages go (problem reports read it): ~/.local/share/huginn/session.log, the one
    before it kept as session.log.1. Opened as the person."""
    where = Path(home) / ".local/share/huginn"
    name = "greeter.log" if kind == "greeter" else "session.log"
    try:
        where.mkdir(parents=True, exist_ok=True)
        try:
            os.replace(where / name, where / (name + ".1"))
        except OSError:
            pass
        return os.open(where / name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    except OSError:
        return os.open(os.devnull, os.O_WRONLY)


def become(pw, tty: int, env: dict, command: list, kind: str) -> None:
    """In the child: this process becomes the person and then their session. Never returns."""
    try:
        os.setsid()
        if tty >= 0:
            try:
                fcntl.ioctl(tty, termios.TIOCSCTTY, 1)
            except OSError:
                pass
            os.dup2(tty, 0)
        else:
            os.dup2(os.open(os.devnull, os.O_RDONLY), 0)
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGPIPE, signal.SIGCHLD):
            signal.signal(sig, signal.SIG_DFL)
        os.initgroups(pw.pw_name, pw.pw_gid)
        os.setgid(pw.pw_gid)
        os.setuid(pw.pw_uid)
        if os.getuid() != pw.pw_uid or os.geteuid() != pw.pw_uid or (pw.pw_uid != 0 and os.getgid() != pw.pw_gid):
            os._exit(126)                                             # not who it should be: start nothing
        os.umask(0o022)
        try:
            os.chdir(pw.pw_dir)
        except OSError:
            os.chdir("/")
        log = session_log(pw.pw_dir, kind)
        os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
        os.dup2(log, 2)
        os.closerange(3, 4096)
        shell = pw.pw_shell if os.path.basename(pw.pw_shell or "") in SHELLS_THAT_READ_A_PROFILE and os.access(pw.pw_shell, os.X_OK) else "/bin/sh"
        # a login shell, so /etc/profile and the person's own profile set up the session's environment
        os.execve(shell, ["-" + os.path.basename(shell), "-c", 'exec "$@"', "huginn-session", *command], env)
    except BaseException as err:                                      # noqa: BLE001  (whatever went wrong: don't carry on as root)
        try:
            os.write(2, f"huginn-signin: couldn't start the session: {err}\n".encode())
        finally:
            os._exit(127)


def worker(fd: int) -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import huginn_pam
    no_dump()
    chan = socket.socket(fileno=fd)
    rfile = chan.makefile("rb")

    def send(msg: dict) -> None:
        try:
            chan.sendall((json.dumps(msg) + "\n").encode("utf-8"))
        except OSError:
            pass

    def recv():
        line = rfile.readline()
        try:
            return json.loads(line) if line else None
        except ValueError:
            return None

    job = recv()
    if not job:
        return 2
    user, kind, password = job["user"], job["class"], job.get("password")
    lo, hi = uid_range()
    try:
        pw = pwd.getpwnam(user)
    except KeyError:
        pw = None
    if kind == "user" and (pw is None or not may_sign_in(pw, lo, hi)):
        time.sleep(2)                                                  # as long as PAM takes over a wrong password
        send({"auth": False, "why": WRONG})
        return 0
    if pw is None:
        send({"auth": False, "why": f"There's no {user} account."})
        return 0
    pam = huginn_pam.Session(job["service"], user)
    ok, why = pam.authenticate(password or "", job.get("new"))
    password = job["password"] = job["new"] = None
    if not ok and pam.expired:                                         # right, but it has to be changed: said, no session
        send({"auth": False, "why": why if job.get("new") is not None and why else huginn_pam.EXPIRED, "expired": True})
        pam.close()
        return 0
    # A sign-in from the sign-in screen starts at once, on a terminal of its own behind the sign-in screen, while the
    # wake plays: the desktop gets ready unseen, and the screen is handed over (told "go") once it is. Signing in by
    # itself, and a computer with no spare terminal, start on the first one when told, as before.
    vt = free_vt() if kind == "user" and not job.get("go") else 0
    early = vt > 0
    send({"auth": ok, "why": why, "early": early})
    if not ok:
        pam.close()
        return 0
    if not job.get("go") and not early:
        msg = recv()                                                   # waits here while the greeter plays its wake and leaves
        if not msg or not msg.get("go"):
            pam.close()
            return 0
    if early:
        tty = ready_screen(vt)
    else:
        vt = int(job.get("vt") or VT)
        tty = take_screen(vt)
    asks = {"XDG_SEAT": "seat0", "XDG_VTNR": str(vt), "XDG_SESSION_CLASS": kind, "XDG_SESSION_TYPE": "wayland", "XDG_SESSION_DESKTOP": "huginn"}
    ok, why = pam.open(asks, f"/dev/tty{vt}" if tty >= 0 else "")
    if not ok:
        send({"started": False, "why": why})
        pam.close()
        return 0
    env = {"PATH": PATH, "TERM": "linux", **asks, **pam.env(), **(job.get("env") or {}),
           "HOME": pw.pw_dir, "USER": pw.pw_name, "LOGNAME": pw.pw_name, "SHELL": pw.pw_shell or "/bin/sh"}
    if kind == "user":
        # the session's compositor shows the sign-in screen's wallpaper (a still) from its first frame, so the screen
        # isn't black while the desktop gets ready
        try:
            mine = person_realm(pw)
        except Exception:                                               # noqa: BLE001
            mine = "aurora"
        still = Path("/usr/share/huginn-os/live/arrive") / (mine + ".png")
        if still.is_file():
            env["HUGINN_SPLASH"] = str(still)
    pid = os.fork()
    if pid == 0:
        chan.close()
        become(pw, tty, env, list(job["command"]), kind)
    if tty >= 0:
        os.close(tty)
    started_at = time.time()
    send({"started": True, "pid": pid, "vt": vt})
    # ready: the desktop has loaded (the shell says so in its runtime folder); the service hands the screen over then
    ready_file = Path(env.get("XDG_RUNTIME_DIR") or f"/run/user/{pw.pw_uid}") / "huginn/shell-ready" if early else None
    said_ready = False
    # drawn: once shown, the compositor's first frame on the screen (it says so there too); the sign-in screen's last
    # picture stays up until then
    drawn_file = ready_file.with_name("drawn") if ready_file else None
    drawn_by = None
    stop_at, killed = None, False
    signal.signal(signal.SIGTERM, lambda *_: None)                     # ending is asked for below, in order
    sel = selectors.DefaultSelector()
    sel.register(chan, selectors.EVENT_READ)
    code, asked = None, False
    while code is None:
        try:
            done, status = os.waitpid(pid, os.WNOHANG)
        except ChildProcessError:
            done, status = pid, 0
        if done:
            code = os.waitstatus_to_exitcode(status)
            break
        if ready_file is not None and not said_ready:
            try:
                if ready_file.stat().st_mtime >= started_at - 1:
                    said_ready = True
                    send({"ready": True})
            except OSError:
                pass
        if drawn_by is not None:
            try:
                drawn = drawn_file.stat().st_mtime >= started_at - 1
            except OSError:
                drawn = False
            if drawn or time.monotonic() > drawn_by:
                send({"drawn": drawn})
                drawn_by = None
        quick = drawn_by is not None or (ready_file is not None and not said_ready)
        if not asked and sel.select(0.05 if quick else 0.2):
            msg = recv()
            if msg is None or msg.get("stop"):                         # told to stop, or the service has gone
                asked = True
                sel.unregister(chan)
            elif msg.get("go") and early:                              # the screen is the desktop's now
                shown = show_screen(vt)
                send({"shown": shown})
                if shown:
                    drawn_by = time.monotonic() + 14
        elif asked:
            time.sleep(0.2)
        if asked and stop_at is None:
            stop_at = time.monotonic()
            for sig_to in (os.killpg, os.kill):
                try:
                    sig_to(pid, signal.SIGTERM)
                except OSError:
                    pass
        if stop_at and not killed and time.monotonic() - stop_at > 8:
            killed = True
            try:
                os.killpg(pid, signal.SIGKILL)
            except OSError:
                pass
    pam.close()
    send({"ended": code})
    return 0


def main(argv: list) -> int:
    if len(argv) >= 2 and argv[0] == "--worker":
        return worker(int(argv[1]))
    if argv[:1] == ["--people"]:
        out = {"people": people(), "sessions": sessions()}
        if os.geteuid() == 0:                                           # (who signs in with no password: root's to know)
            out["conf"] = read_conf()
        print(json.dumps(out, indent=1))
        return 0
    if os.geteuid() != 0:
        print("huginn-signind: the sign-in service runs as root (systemctl start huginn-signin)", file=sys.stderr)
        return 2
    no_dump()
    svc = Service()
    signal.signal(signal.SIGTERM, lambda *_: setattr(svc, "ending", True))
    signal.signal(signal.SIGINT, lambda *_: setattr(svc, "ending", True))
    return svc.run()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
