"""The one password vault Huginn's apps share.

Passwords, the Huginn browser and Mail all open the same file: the browser's own vault
(~/.local/share/SafariQt/SafariQt/passwords.vault), in the browser's own format. A login saved in the browser shows
in Passwords; one added in Passwords fills in the browser; Mail keeps its accounts' secrets in it too.

    file      JSON: {"format", "version", "kdf": scrypt parameters and salt, "master": the vault key sealed by the
              master password, "data": everything else sealed by the vault key}. AES-256-GCM throughout.
    sharing   each app keeps its own copy in memory. Before any app writes, it reads what is on disk and folds the
              two together change by change (a three-way merge against what it last read), so two apps open at once
              never lose each other's work. Each app also looks for the other's changes every couple of seconds.
    one       unlocking in one app can unlock the others for this login session, through a small agent that holds
    unlock    the vault key in memory (never the master password, never on disk). See VaultAgent for who it trusts.

No Qt in here, so the browser can carry the same logic.
"""
import base64
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import tempfile
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
from pathlib import Path

try:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except ImportError:                                               # python3-cryptography is in the image
    AESGCM = None

    class InvalidTag(Exception):
        pass

VAULT_FORMAT = "SafariQt passwords"                                # the browser's first name: kept so every vault still opens
SCRYPT_PARAMS = {"n": 2 ** 16, "r": 8, "p": 1}
MIN_MASTER_LENGTH = 10                     # (the apps asked for 10 and this layer for 8: one rule now)
PREVIOUS_DAYS = 90                         # a password changed away from is kept this long, then forgotten
SECOND_LEVEL = {"co", "com", "org", "net", "gov", "ac", "edu", "or", "ne", "go", "gob", "nom", "mil", "sch"}


class VaultError(Exception):
    pass


class WrongPassword(VaultError):
    pass


def vault_path() -> Path:
    """Where the browser keeps its vault, so there is only ever one."""
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return data / "SafariQt" / "SafariQt" / "passwords.vault"


def _b64e(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"))


def derive_key(password: str, salt: bytes, params: dict = None) -> bytes:
    p = params or SCRYPT_PARAMS
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=int(p["n"]), r=int(p["r"]), p=int(p["p"]), maxmem=512 * 1024 * 1024, dklen=32)


def seal(key: bytes, plaintext: bytes, aad: bytes) -> str:
    nonce = os.urandom(12)
    return _b64e(nonce + AESGCM(key).encrypt(nonce, plaintext, aad))


def unseal(key: bytes, token: str, aad: bytes) -> bytes:
    try:
        raw = _b64d(token)
    except (ValueError, TypeError):
        raise VaultError("The password file is damaged.") from None
    if not isinstance(raw, bytes) or len(raw) < 12 + 16:
        raise VaultError("The password file is damaged.")         # (a short token was a raw ValueError)
    return AESGCM(key).decrypt(raw[:12], raw[12:], aad)


def check_kdf(kdf) -> dict:
    """The key-derivation settings from the file's (unauthenticated) header, only within sane bounds: a file edited to
    ask for 2^30 rounds, or for something other than scrypt, is refused rather than obeyed."""
    if not isinstance(kdf, dict) or kdf.get("name", "scrypt") != "scrypt" or not isinstance(kdf.get("salt"), str):
        raise VaultError("The password file is damaged, or isn't a Sunna vault.")
    try:
        n, r, p = int(kdf.get("n", 0)), int(kdf.get("r", 0)), int(kdf.get("p", 0))
    except (TypeError, ValueError):
        raise VaultError("The password file is damaged.") from None
    if not (2 ** 14 <= n <= 2 ** 20 and n & (n - 1) == 0 and 1 <= r <= 16 and 1 <= p <= 4):
        raise VaultError("The password file asks for key settings Sunna won't use; it may have been tampered with.")
    return dict(kdf, n=n, r=r, p=p)


def login_origin(url: str) -> str:
    """'accounts.example.com:8443/login?x' → 'https://accounts.example.com:8443'. "" if it isn't a web address."""
    url = url.strip()
    if not url:
        return ""
    try:
        q = urllib.parse.urlsplit(url if "://" in url else "https://" + url)
        host, port = (q.hostname or "").lower(), q.port
    except ValueError:
        return ""
    if q.scheme not in ("http", "https") or not host or " " in host:
        return ""
    default = 443 if q.scheme == "https" else 80
    host = f"[{host}]" if ":" in host else host
    return f"{q.scheme}://{host}" + (f":{port}" if port not in (None, default) else "")


def site_of(url: str) -> str:
    """The site a login belongs to ('https://news.bbc.co.uk' → 'bbc.co.uk'), as the browser reckons it."""
    try:
        host = (urllib.parse.urlsplit(url if "://" in url else "//" + url).hostname or "").lower().strip(".")
    except ValueError:
        return ""
    if not host or "." not in host or ":" in host or re.fullmatch(r"[\d.]+", host):
        return host
    parts = host.split(".")
    if len(parts) >= 3 and len(parts[-1]) == 2 and parts[-2] in SECOND_LEVEL:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def merge3(base: dict, mine: dict, theirs: dict) -> dict:
    """Fold two sets of changes to the same {key: value} together. A key changed (or removed) here keeps this
    side's answer; anything else takes what the other side has now."""
    out = {}
    for key in set(mine) | set(theirs):
        was, me, them = base.get(key), mine.get(key), theirs.get(key)
        if me != was and them != was and me != them and me is not None and them is not None:
            # both changed it: field by field (a password changed in the browser while the title was changed here
            # used to lose one of the two, the new password perhaps)
            take = _merge_json(was, me, them)
        else:
            take = me if me != was else them
        if take is not None:
            out[key] = take
    return out


def _merge_json(was, me, them) -> str:
    try:
        b, m, t = (json.loads(x) if isinstance(x, str) else {} for x in (was or "{}", me, them))
    except ValueError:
        return me
    return json.dumps(_merge_value(b, m, t), sort_keys=True)


def _merge_value(b, m, t):
    """Three-way, deeper: dicts key by key, lists of things with ids item by item (so two codes added to the
    Authenticator's drawer at once both stay); where both changed one value, the later change wins and a password
    that loses is kept as the previous one."""
    if m == t:
        return m
    if m == b:
        return t
    if t == b:
        return m
    if isinstance(m, dict) and isinstance(t, dict):
        bd = b if isinstance(b, dict) else {}
        later_m = (m.get("updated") or 0) >= (t.get("updated") or 0)
        out, lost = {}, None
        for k in set(m) | set(t) | set(bd):
            bv, mv, tv = bd.get(k), m.get(k), t.get(k)
            if mv == tv:
                v = mv
            elif mv == bv:
                v = tv
            elif tv == bv:
                v = mv
            elif isinstance(mv, (dict, list)) and isinstance(tv, (dict, list)):
                v = _merge_value(bv, mv, tv)
            else:
                v = mv if later_m else tv
                if k == "password":
                    lost = tv if later_m else mv
            if v is not None:
                out[k] = v
        if lost:
            out["previous"], out["previousAt"] = lost, time.time()
        return out
    ids = lambda xs: isinstance(xs, list) and all(isinstance(x, dict) and x.get("id") for x in xs)     # noqa: E731
    if ids(m) and ids(t) and (b is None or ids(b)):
        bi = {x["id"]: json.dumps(x, sort_keys=True) for x in (b or [])}
        mi = {x["id"]: json.dumps(x, sort_keys=True) for x in m}
        ti = {x["id"]: json.dumps(x, sort_keys=True) for x in t}
        merged = merge3(bi, mi, ti)
        order = [x["id"] for x in m] + [x["id"] for x in t]
        return [json.loads(merged[i]) for i in dict.fromkeys(order) if i in merged]
    return m


class VaultFile:
    """The vault as one app holds it: locked, or unlocked with the logins in memory."""

    def __init__(self, path: Path = None):
        self.path = Path(path) if path else vault_path()
        self.entries, self.never, self.extras = [], set(), {}
        self._key, self._header, self._base, self._stamp = None, {}, None, None

    # ------------------------------------------------------------------ state
    def exists(self) -> bool:
        return self.path.is_file()

    def locked(self) -> bool:
        return self._key is None

    def _read_header(self, fresh: bool = False) -> dict:
        if fresh or not self._header:
            try:
                with open(self.path, encoding="utf-8") as f:
                    header = json.load(f)
            except (ValueError, UnicodeDecodeError):           # (empty, cut short, or not JSON at all)
                raise VaultError("The password file is damaged, or isn't a Sunna vault.") from None
            if not isinstance(header, dict) or header.get("format") != VAULT_FORMAT:
                raise VaultError("The password file isn't a Sunna vault.")
            self._header = header
        return self._header

    def _disk_stamp(self):
        try:
            st = os.stat(self.path)
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def _snapshot(self) -> dict:
        return {"entries": {e["id"]: json.dumps(e, sort_keys=True) for e in self.entries if e.get("id")},
                "never": {n: True for n in self.never}, "extras": {k: json.dumps(v, sort_keys=True) for k, v in self.extras.items()}}

    # ------------------------------------------------------------------ create, unlock, lock
    def create(self, master: str) -> None:
        if self.exists():
            raise VaultError("A password vault already exists.")
        if len(master) < MIN_MASTER_LENGTH:
            raise VaultError(f"The master password needs at least {MIN_MASTER_LENGTH} characters.")
        salt, key = os.urandom(16), os.urandom(32)
        self._header = {"format": VAULT_FORMAT, "version": 1, "kdf": {"name": "scrypt", **SCRYPT_PARAMS, "salt": _b64e(salt)},
                        "master": seal(derive_key(master, salt), key, b"master")}
        self._key, self.entries, self.never, self.extras, self._base = key, [], set(), {}, None
        self.save()

    def master_key(self, master: str) -> bytes:
        header = self._read_header(fresh=True)                     # fresh: another app may have changed the master password
        kdf = check_kdf(header.get("kdf"))
        if not isinstance(header.get("master"), str):
            raise VaultError("The password file is damaged.")      # (a missing key was a raw KeyError)
        try:
            return unseal(derive_key(master, _b64d(kdf["salt"]), kdf), header["master"], b"master")
        except InvalidTag:
            raise WrongPassword("That isn't the master password.") from None
        except (ValueError, TypeError):
            raise VaultError("The password file is damaged.") from None

    def unlock(self, master: str) -> None:
        self.adopt(self.master_key(master))

    def adopt(self, key: bytes) -> None:
        """Unlock with the vault key itself (from the session agent). Raises VaultError if it doesn't fit."""
        payload = self._open(key)
        self._key = key
        self._take(payload)

    def _open(self, key: bytes) -> dict:
        header = self._read_header(fresh=True)
        stamp = self._disk_stamp()
        if not isinstance(header.get("data"), str):
            raise VaultError("The password file is damaged.")
        try:
            payload = json.loads(unseal(key, header["data"], b"data"))
        except InvalidTag:
            raise VaultError("The password file is damaged, or was changed by something other than Sunna.") from None
        except (ValueError, TypeError, UnicodeDecodeError):
            raise VaultError("The password file is damaged.") from None
        if not isinstance(payload, dict):
            raise VaultError("The password file is damaged.")
        self._stamp = stamp
        return payload

    def _take(self, payload: dict) -> None:
        self.entries = [e for e in payload.get("entries", []) if isinstance(e, dict)]
        self.never = set(payload.get("never", []))
        self.extras = payload.get("extras") if isinstance(payload.get("extras"), dict) else {}
        self._base = self._snapshot()

    def key(self) -> bytes:
        return self._key

    def lock(self) -> None:
        self._key, self.entries, self.never, self.extras, self._base = None, [], set(), {}, None

    def change_master(self, old: str, new: str) -> None:
        self.master_key(old)
        if len(new) < MIN_MASTER_LENGTH:
            raise VaultError(f"The master password needs at least {MIN_MASTER_LENGTH} characters.")
        self._require()
        salt = os.urandom(16)
        self._pending_master = {"kdf": {"name": "scrypt", **SCRYPT_PARAMS, "salt": _b64e(salt)}, "master": seal(derive_key(new, salt), self._key, b"master")}
        try:
            self.save()
        finally:
            self._pending_master = None

    def _require(self) -> None:
        if self._key is None:
            raise VaultError("The passwords are locked.")

    # ------------------------------------------------------------------ reading what another app wrote, and writing
    def refresh(self) -> bool:
        """Pick up what another app has saved since this one last looked. True if anything changed."""
        if self._key is None or self._disk_stamp() == self._stamp:
            return False
        try:
            payload = self._open(self._key)
        except (VaultError, OSError, ValueError):
            return False
        before = self._snapshot()
        self._take(payload)
        return self._snapshot() != before

    def _fold_in_disk(self) -> None:
        """Just before writing: if the file moved on since this app read it, fold its changes into ours."""
        if self._base is None or not self.exists() or self._disk_stamp() == self._stamp:
            if self.exists():
                self._read_header(fresh=True)
            return
        try:
            payload = self._open(self._key)
        except (VaultError, OSError, ValueError):
            return                                                 # unreadable on disk: ours is the only good copy
        theirs = VaultFile(self.path)
        theirs._take(payload)
        base, mine, other = self._base, self._snapshot(), theirs._snapshot()
        entries = merge3(base["entries"], mine["entries"], other["entries"])
        order = [e["id"] for e in self.entries] + [e["id"] for e in theirs.entries]
        self.entries = [json.loads(entries[i]) for i in dict.fromkeys(order) if i in entries]
        self.never = set(merge3(base["never"], mine["never"], other["never"]))
        # drawers merged inside, not each as one blob (see _merge_value)
        self.extras = {k: json.loads(v) for k, v in merge3(base["extras"], mine["extras"], other["extras"]).items()}

    def save(self) -> None:
        self._require()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock = open(str(self.path) + ".lock", "a+")
        try:
            try:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX)                   # one writer at a time, across apps
            except (ImportError, OSError):
                pass
            self._fold_in_disk()
            if getattr(self, "_pending_master", None):
                self._header.update(self._pending_master)
            cutoff = time.time() - PREVIOUS_DAYS * 86400
            for e in self.entries:                                 # an old password isn't kept for ever
                if e.get("previous"):
                    e.setdefault("previousAt", time.time())
                    if e["previousAt"] < cutoff:
                        e.pop("previous", None)
                        e.pop("previousAt", None)
            payload = {"entries": self.entries, "never": sorted(self.never), "saved": time.time()}
            if self.extras:
                payload["extras"] = self.extras
            self._header["data"] = seal(self._key, json.dumps(payload).encode("utf-8"), b"data")
            # a temporary file of its own (made new, never through a link someone left at a known name), flushed,
            # then the folder flushed after the swap so the swap itself survives a power cut
            import huginn_store
            if self.exists():
                shutil.copy2(self.path, str(self.path) + ".bak")   # the previous version, in case of a crash
            huginn_store.write_json(self.path, self._header, mode=0o600, ensure_ascii=True)
            self._stamp, self._base = self._disk_stamp(), self._snapshot()
        finally:
            lock.close()

    # ------------------------------------------------------------------ logins
    def entry(self, ident: str):
        return next((e for e in self.entries if e.get("id") == ident), None)

    def put(self, ident: str, url: str, username: str, password: str, title: str = "", note: str = "", save: bool = True) -> dict:
        """Add a login (ident "") or change one. The browser's fields, the browser's rules: a changed password keeps
        the one before it."""
        self._require()
        now = time.time()
        entry = self.entry(ident) if ident else None
        if entry is None:
            entry = {"id": uuid.uuid4().hex, "url": "", "username": "", "password": "", "title": "", "note": "", "created": now, "updated": now, "used": 0}
            self.entries.append(entry)
        elif entry.get("password") and entry["password"] != password:
            entry["previous"], entry["previousAt"] = entry["password"], now
        entry.update({"url": login_origin(url) if login_origin(url) else "", "username": username, "password": password, "title": title, "note": note, "updated": now})
        if url.strip() and not entry["url"]:
            entry["place"] = url.strip()                            # not a web address ("Wi-Fi at home"): kept as written
        else:
            entry.pop("place", None)
        if save:
            self.save()
        return entry

    def delete(self, ident: str) -> None:
        self._require()
        self.entries = [e for e in self.entries if e.get("id") != ident]
        self.save()

    def matches(self, url: str) -> list:
        """Logins for a page: the same origin first, then the same site (https only)."""
        origin = login_origin(url)
        if not origin or self.locked():
            return []
        site, secure = site_of(origin), origin.startswith("https://")
        exact = [e for e in self.entries if e.get("url") == origin]
        related = [e for e in self.entries if e.get("url") and e["url"] != origin and secure and e["url"].startswith("https://") and site_of(e["url"]) == site]
        newest = lambda e: -float(e.get("used") or e.get("updated") or 0)       # noqa: E731
        return sorted(exact, key=newest) + sorted(related, key=newest)

    # ------------------------------------------------------------------ other apps' secrets (Mail's), under the same lock
    def secret(self, drawer: str, name: str):
        return (self.extras.get(drawer) or {}).get(name)

    def set_secret(self, drawer: str, name: str, value) -> None:
        self._require()
        self.refresh()
        box = dict(self.extras.get(drawer) or {})
        if value is None:
            box.pop(name, None)
        else:
            box[name] = value
        if box:
            self.extras[drawer] = box
        else:
            self.extras.pop(drawer, None)
        self.save()


# ============================================================================================= one unlock
def runtime_dir() -> Path:
    return Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")


def agent_socket() -> Path:
    return runtime_dir() / "huginn-vault.sock"


def sharing_on() -> bool:
    """"Unlock once for all Huginn apps" (Passwords can turn it off)."""
    try:
        cfg = json.loads((Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "huginn" / "vault.json").read_text(encoding="utf-8"))
        return bool(cfg.get("share", True))
    except (OSError, ValueError):
        return True


def set_sharing(on: bool) -> None:
    folder = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "huginn"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "vault.json").write_text(json.dumps({"share": bool(on)}), encoding="utf-8")
    if not on:
        agent_ask({"do": "lock"})


TRUSTED_SCRIPTS = ("huginn_app.py", "huginn_vault.py", "huginn_mail.py", "huginn_accounts.py", "safari_browser.py", "huginn")
IDLE_SECONDS = 60 * 60                                            # the same hour the browser has always used


def peer_is_huginn(pid: int) -> bool:
    """Is the program on the other end one of Huginn's own, installed where only the administrator can change it?

    The agent only answers programs run as you, and of those only a Python started on one of Huginn's own scripts
    that sits in a root-owned place (/usr/share/huginn-apps, /opt/huginn, /usr/bin). A script in your home folder
    doesn't qualify, so a copy someone altered can't ask. This narrows who can ask; it is not a wall: a program
    already running as you has other ways to reach an unlocked app's memory. Locking (or turning sharing off) is."""
    try:
        argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
        exe = os.path.realpath(f"/proc/{pid}/exe")
    except OSError:
        return False
    if not os.path.basename(exe).startswith("python"):
        return False
    words = [a.decode("utf-8", "replace") for a in argv[1:] if a]
    while words and words[0] in ("-I", "-E", "-s", "-B", "-u", "-O"):
        words.pop(0)
    if not words or words[0].startswith("-"):
        return False                                               # -c, -m and friends run code that isn't ours
    script = os.path.realpath(words[0] if os.path.isabs(words[0]) else os.path.join(os.path.realpath(f"/proc/{pid}/cwd"), words[0]))
    if os.path.basename(script) not in TRUSTED_SCRIPTS:
        return False
    try:
        for part in (script, os.path.dirname(script)):
            st = os.stat(part)
            if st.st_uid != 0 or st.st_mode & 0o022:
                return False
    except OSError:
        return False
    return True


class VaultAgent:
    """Holds the vault key for this login session, in memory only, and hands it to Huginn's own apps.

    Started by whichever app unlocks first. It forgets the key after an hour without use, when any app says Lock,
    and when it exits (logging out ends it). It never sees the master password."""

    def __init__(self, path: Path = None, check=peer_is_huginn, idle: float = IDLE_SECONDS):
        self.path, self.check, self.idle = path or agent_socket(), check, idle
        self._key, self._used, self._gen, self._idled = None, 0.0, 0, False
        self._lock = threading.Lock()

    def answer(self, ask: dict) -> dict:
        with self._lock:
            if self._key is not None and time.monotonic() - self._used > self.idle:
                self._key, self._idled = None, True
                self._gen += 1
            do = ask.get("do")
            if do == "put" and sharing_on():
                try:
                    key = _b64d(str(ask.get("key", "")))
                except ValueError:
                    key = b""
                if len(key) == 32:
                    if key != self._key:
                        self._gen += 1
                    self._key, self._used, self._idled = key, time.monotonic(), False
            elif do == "get":
                if self._key is not None and sharing_on():
                    if ask.get("touch", True):
                        self._used = time.monotonic()
                    return {"ok": True, "key": _b64e(self._key), "gen": self._gen}
                return {"ok": True, "key": "", "gen": self._gen, "idled": self._idled}
            elif do == "touch":
                if self._key is not None:
                    self._used = time.monotonic()
            elif do == "lock":
                if self._key is not None:
                    self._gen += 1
                self._key, self._idled = None, False
            return {"ok": True, "open": self._key is not None, "gen": self._gen}

    def serve(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.path.unlink()
        except OSError:
            pass
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        old = os.umask(0o177)
        try:
            server.bind(str(self.path))
        finally:
            os.umask(old)
        server.listen(8)
        self._server = server
        quiet_since = time.monotonic()
        server.settimeout(30)
        while True:
            try:
                conn, _ = server.accept()
            except socket.timeout:
                with self._lock:
                    if self._key is not None and time.monotonic() - self._used > self.idle:
                        self._key, self._idled = None, True
                        self._gen += 1
                    if self._key is None and time.monotonic() - quiet_since > 120:
                        break                                      # nothing to hold and nobody asking: go away
                continue
            except OSError:
                break
            quiet_since = time.monotonic()
            threading.Thread(target=self._talk, args=(conn,), daemon=True).start()
        try:
            server.close()
            self.path.unlink()
        except OSError:
            pass

    def _talk(self, conn) -> None:
        try:
            pid, uid, _gid = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")))
            if uid != os.getuid() or not self.check(pid):
                conn.sendall(b'{"ok": false}\n')
                return
            conn.settimeout(5)
            line = conn.makefile("rb").readline(4096)
            conn.sendall(json.dumps(self.answer(json.loads(line.decode("utf-8")))).encode() + b"\n")
        except (OSError, ValueError, struct.error):
            pass
        finally:
            conn.close()


def agent_ask(ask: dict, start: bool = False, path: Path = None) -> dict:
    """One question to the session agent. {} if there is none (and `start` is off) or it won't answer us."""
    if not hasattr(socket, "AF_UNIX"):
        return {}
    path = path or agent_socket()
    for attempt in range(2):
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
                conn.settimeout(3)
                conn.connect(str(path))
                conn.sendall(json.dumps(ask).encode() + b"\n")
                reply = json.loads(conn.makefile("rb").readline(4096).decode("utf-8") or "{}")
                return reply if reply.get("ok") else {}
        except (OSError, ValueError):
            if attempt or not start:
                return {}
            home = path.parent if path.parent.exists() else path.parent.parent
            if not os.access(home, os.W_OK):            # (no runtime folder of ours: an agent couldn't open its socket)
                return {}
            try:
                subprocess.Popen([sys.executable or "python3", str(Path(__file__).resolve()), "agent"], start_new_session=True,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                return {}
            for _ in range(40):
                if path.exists():
                    break
                time.sleep(0.05)
    return {}


class Session:
    """What an app does around its VaultFile to take part in "unlock once"."""

    AGENT_RETRY = 60.0                          # an agent that couldn't be started isn't tried again for this long

    def __init__(self, vault: VaultFile):
        self.vault, self.gen = vault, None
        self._retry_at = 0.0

    def try_unlock(self) -> bool:
        """Unlock from the session, if another Huginn app already did. No prompt, no error."""
        if not self.vault.locked():
            return True
        if not self.vault.exists() or not sharing_on():
            return False
        reply = agent_ask({"do": "get"})
        if not reply.get("key"):
            return False
        try:
            self.vault.adopt(_b64d(reply["key"]))
        except (VaultError, OSError, ValueError):
            return False
        self.gen = reply.get("gen")
        return True

    def unlocked(self) -> None:
        """This app was just unlocked with the master password: let the others in.
        (Mail asks again every couple of seconds until it works: when no agent can be started, starting one, which
        waits up to two seconds, is only tried again after a minute, so the window doesn't stall on every tick.)"""
        if sharing_on() and not self.vault.locked() and time.monotonic() >= self._retry_at:
            reply = agent_ask({"do": "put", "key": _b64e(self.vault.key())}, start=True)
            self.gen = reply.get("gen")
            if self.gen is None:
                self._retry_at = time.monotonic() + self.AGENT_RETRY

    def lock_everywhere(self) -> None:
        agent_ask({"do": "lock"})
        self.gen = None

    def locked_elsewhere(self, by_hand_only: bool = False) -> bool:
        """Did another app lock the session since this one joined it? (Then this one should lock too.)
        `by_hand_only` ignores the session simply going idle: Mail keeps checking for mail then."""
        if self.gen is None or self.vault.locked():
            return False
        reply = agent_ask({"do": "get", "touch": False})
        if not reply:
            # no agent any more (it died, its socket went): this app is on its own, and its own idle lock applies
            # again (it waited on the session's hour for ever, so the vault stayed open)
            self.gen = None
            return False
        if reply.get("key") and reply.get("gen") == self.gen:
            return False
        return not (by_hand_only and reply.get("idled") and not reply.get("key"))

    def touch(self) -> None:
        if self.gen is not None:
            agent_ask({"do": "touch"})


# ============================================================================================ wrong guesses
def _misses_file() -> Path:
    return Path(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()) / f"huginn-vault-misses-{os.getuid()}.json"


def misses_wait() -> float:
    """Seconds to wait before another master password may be tried, counted for every Huginn app together (each app
    kept its own count, and restarting it began again)."""
    try:
        until = float(json.loads(_misses_file().read_text()).get("until", 0))
    except (OSError, ValueError, AttributeError, TypeError):
        return 0.0
    return max(0.0, until - time.time())


def misses_note(wrong: bool) -> None:
    f = _misses_file()
    try:
        n = int(json.loads(f.read_text()).get("n", 0)) if wrong else 0
    except (OSError, ValueError, AttributeError, TypeError):
        n = 0
    if wrong:
        n += 1
    try:
        if not n:
            f.unlink(missing_ok=True)
            return
        fd = os.open(str(f), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as out:
            json.dump({"n": n, "until": time.time() + (min(300, 5 * 2 ** (n - 5)) if n >= 5 else 0)}, out)
    except OSError:
        pass


# ============================================================================================ small helpers
PASSWORD_ALPHABET = "abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def generate_password() -> str:
    """The browser's strong password: three groups of six, mixed case and digits."""
    while True:
        word = "-".join("".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(6)) for _ in range(3))
        if any(c.islower() for c in word) and any(c.isupper() for c in word) and any(c.isdigit() for c in word):
            return word


if __name__ == "__main__":
    if sys.argv[1:2] == ["agent"]:
        VaultAgent().serve()
    else:
        print(__doc__)
