"""Checking a person's own password through PAM, for Huginn's lock screen in its own compositor's session (KDE's
screen locker does this itself in the KWin session). It runs as the person, not root: pam_unix then asks its small
setgid helper, unix_chkpwd, which only ever answers for the person who's asking.

    check(user, password, service="huginn-lock") → (ok: bool, message: str)
    check_ex(...)                                → (ok, message, expired: bool)
    change(user, old, new, service)              → (ok, message): a password that has expired, changed
    check_isolated(...) / change_isolated(...)   → the same, in a short-lived process of its own with a time limit
                                                   (a PAM module that crashes or hangs takes that, not the lock screen)

Uses libpam through ctypes, so nothing has to be installed beyond PAM itself. The service is /etc/pam.d/huginn-lock.

How PAM is answered: only the first hidden prompt ("Password:") gets the password. A prompt that shows what's
typed, or a second hidden one, gets no answer (a conversation error), so the password is never handed to a module
asking for something else (a name, a code, a new password). When a password is changed, the current one answers
"Current password" and the new one "New password" and "Retype new password", as their words say.

The passwords are kept in bytearrays that are overwritten once used; what PAM is given it frees itself.
"""
import ctypes
import ctypes.util
import json
import os
import re
import subprocess
import sys
import threading
import time

PAM_PROMPT_ECHO_OFF, PAM_PROMPT_ECHO_ON, PAM_ERROR_MSG, PAM_TEXT_INFO = 1, 2, 3, 4
PAM_SUCCESS, PAM_BUF_ERR, PAM_AUTH_ERR, PAM_USER_UNKNOWN, PAM_MAXTRIES = 0, 5, 7, 10, 11
PAM_NEW_AUTHTOK_REQD, PAM_ACCT_EXPIRED, PAM_CONV_ERR, PAM_AUTHTOK_ERR = 12, 13, 19, 20
PAM_REFRESH_CRED, PAM_CHANGE_EXPIRED_AUTHTOK = 0x0010, 0x0020
WRONG = "Wrong password."
CANT = "The password can't be checked right now."
EXPIRED = "Your password has expired. Choose a new one."
# what each answer is said as: 7 and 10 alike (a name that doesn't exist reads as a wrong password); 12 is a password
# that has to be changed (it was "isn't allowed to sign in now"); 20 a new password that couldn't be set
SAYS = {PAM_AUTH_ERR: WRONG, 9: CANT, PAM_USER_UNKNOWN: WRONG, PAM_MAXTRIES: "Too many tries.", PAM_ACCT_EXPIRED: "This account has expired.",
        PAM_NEW_AUTHTOK_REQD: EXPIRED, PAM_AUTHTOK_ERR: "The new password couldn't be set."}
NAME_OK = re.compile(r"[^\x00-\x1f\x7f]{1,256}")


class PamMessage(ctypes.Structure):
    _fields_ = [("msg_style", ctypes.c_int), ("msg", ctypes.c_char_p)]


class PamResponse(ctypes.Structure):
    _fields_ = [("resp", ctypes.c_void_p), ("resp_retcode", ctypes.c_int)]


CONV = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.POINTER(PamMessage)),
                        ctypes.POINTER(ctypes.POINTER(PamResponse)), ctypes.c_void_p)


class PamConv(ctypes.Structure):
    _fields_ = [("conv", CONV), ("appdata_ptr", ctypes.c_void_p)]


_lib = None
_lock = threading.Lock()


def _libs():
    global _lib
    if _lib is None:
        pam = ctypes.CDLL(ctypes.util.find_library("pam") or "libpam.so.0")
        libc = ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6")
        libc.calloc.restype = ctypes.c_void_p
        libc.calloc.argtypes = [ctypes.c_size_t, ctypes.c_size_t]
        libc.malloc.restype = ctypes.c_void_p
        libc.malloc.argtypes = [ctypes.c_size_t]
        libc.free.argtypes = [ctypes.c_void_p]
        pam.pam_start.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(PamConv), ctypes.POINTER(ctypes.c_void_p)]
        pam.pam_authenticate.argtypes = [ctypes.c_void_p, ctypes.c_int]
        pam.pam_acct_mgmt.argtypes = [ctypes.c_void_p, ctypes.c_int]
        pam.pam_setcred.argtypes = [ctypes.c_void_p, ctypes.c_int]
        pam.pam_chauthtok.argtypes = [ctypes.c_void_p, ctypes.c_int]
        pam.pam_end.argtypes = [ctypes.c_void_p, ctypes.c_int]
        pam.pam_strerror.argtypes = [ctypes.c_void_p, ctypes.c_int]
        pam.pam_strerror.restype = ctypes.c_char_p
        pam.pam_set_item.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p]
        _lib = (pam, libc)
    return _lib


# ------------------------------------------------------------------------------------------------- the secrets
def secret(password) -> bytearray:
    """A password as bytes that can be wiped: None when it can't be one (a NUL in it, which C would cut it at; text
    that isn't text, a lone surrogate from a JSON escape; more than 4096 characters)."""
    if not isinstance(password, (str, bytes, bytearray)) or len(password) > 4096:
        return None
    try:
        b = bytearray(password.encode("utf-8") if isinstance(password, str) else password)
    except UnicodeEncodeError:
        return None
    if 0 in b:
        wipe(b)
        return None
    return b


def wipe(b) -> None:
    """Overwrite a bytearray where it is (rebinding the name leaves the old bytes in memory)."""
    if isinstance(b, bytearray) and len(b):
        ctypes.memset((ctypes.c_char * len(b)).from_buffer(b), 0, len(b))


def name_ok(user) -> bool:
    return isinstance(user, str) and NAME_OK.fullmatch(user) is not None


def _c_copy(libc, b: bytearray):
    """A malloc'd, NUL-ended copy of a bytearray, for PAM to own and free (no Python bytes made on the way)."""
    p = libc.malloc(len(b) + 1)
    if not p:
        return None
    if len(b):
        ctypes.memmove(p, (ctypes.c_char * len(b)).from_buffer(b), len(b))
    ctypes.memset(p + len(b), 0, 1)
    return p


class _Talk:
    """PAM's conversation. mode "auth": the password answers the first hidden prompt, and nothing else is answered.
    mode "change": hidden prompts are answered by what they ask for (the current password or the new one)."""

    def __init__(self):
        self.said, self.answers, self.mode, self.given = [], {}, "auth", 0
        self.callback = CONV(self._conv)                           # kept: PAM calls it for as long as the handle lives
        self.conv = PamConv(self.callback, None)

    def _answer_for(self, style: int, text: str):
        if style != PAM_PROMPT_ECHO_OFF:                           # a prompt that shows what's typed: not answered
            return None
        if self.mode == "auth":
            if self.given:
                return None
            self.given += 1
            return self.answers.get("password")
        if self.given >= 4:
            return None
        self.given += 1
        t = text.lower()
        if "current" in t or "old" in t:
            return self.answers.get("old")
        if any(w in t for w in ("new", "retype", "again", "repeat", "confirm", "re-enter", "reenter")):
            return self.answers.get("new")
        # a plain "Password:" while changing: the current one first, if it's wanted and hasn't been given
        if not self.answers.get("_old_given") and self.answers.get("old") is not None:
            self.answers["_old_given"] = True
            return self.answers.get("old")
        return self.answers.get("new")

    def _conv(self, n, messages, responses, _data):
        pam, libc = _libs()
        replies = libc.calloc(n, ctypes.sizeof(PamResponse))       # PAM frees these itself
        if not replies:
            return PAM_BUF_ERR
        out = ctypes.cast(replies, ctypes.POINTER(PamResponse))
        made = []
        for i in range(n):
            m = messages[i].contents
            text = m.msg.decode("utf-8", "replace") if m.msg else ""
            if m.msg_style in (PAM_PROMPT_ECHO_OFF, PAM_PROMPT_ECHO_ON):
                b = self._answer_for(m.msg_style, text)
                p = _c_copy(libc, b) if isinstance(b, bytearray) else None
                if p is None:                                      # not answered, or no memory: none of it is given
                    for q in made:
                        libc.free(q)
                    libc.free(replies)
                    return PAM_CONV_ERR if not isinstance(b, bytearray) else PAM_BUF_ERR
                out[i].resp = p
                made.append(p)
            elif text and m.msg_style in (PAM_ERROR_MSG, PAM_TEXT_INFO):
                self.said.append(text[:300])
        responses[0] = out
        return PAM_SUCCESS


def _say(rc: int, said: list) -> str:
    """What to tell the person: a wrong password and an unknown name alike; a module's own words only for the rest
    (pam_faillock's "locked" and the like), never for those two."""
    if rc in (PAM_AUTH_ERR, PAM_USER_UNKNOWN):
        return WRONG
    return SAYS.get(rc) or (said[-1] if said else "") or WRONG


# ------------------------------------------------------------------------------------------------- checking
def check_ex(user: str, password, service: str = "huginn-lock") -> tuple:
    """Whether `password` is `user`'s, by PAM (the person's own account rules apply too): (ok, what to say, expired).
    `expired`: the password was right but has to be changed first (change()). Takes about two seconds when it's
    wrong: PAM waits a little on purpose."""
    if not name_ok(user):
        return False, WRONG, False
    b = secret(password)
    if b is None:
        time.sleep(2)                                              # (as long as a wrong one takes)
        return False, WRONG, False
    pam, _libc = _libs()
    talk = _Talk()
    talk.answers["password"] = b
    handle = ctypes.c_void_p()
    try:
        with _lock:                                                # libpam's modules aren't all thread-safe
            rc = pam.pam_start(service.encode(), user.encode(), ctypes.byref(talk.conv), ctypes.byref(handle))
            if rc != PAM_SUCCESS:
                return False, CANT, False
            try:
                rc = pam.pam_authenticate(handle, 0)
                if rc == PAM_SUCCESS:
                    rc = pam.pam_acct_mgmt(handle, 0)
                if rc == PAM_SUCCESS:
                    # renews Kerberos tickets and the like, if any: one that can't be renewed doesn't keep the
                    # person out of their own session (the password was right)
                    pam.pam_setcred(handle, PAM_REFRESH_CRED)
            finally:
                pam.pam_end(handle, rc)
    finally:
        wipe(b)
    if rc == PAM_SUCCESS:
        return True, "", False
    if rc == PAM_NEW_AUTHTOK_REQD:
        return False, EXPIRED, True
    return False, _say(rc, talk.said), False


def check(user: str, password, service: str = "huginn-lock") -> tuple:
    ok, why, _expired = check_ex(user, password, service)
    return ok, why


def change(user: str, old, new, service: str = "huginn-lock") -> tuple:
    """An expired password changed: the current one checked, then the new one set (the account's own rules on what
    a password may be apply: pam_pwquality and the like say why one is refused), then the account checked again."""
    if not name_ok(user):
        return False, WRONG
    a, b = secret(old), secret(new)
    if a is None or b is None or not len(b):
        wipe(a)
        wipe(b)
        return False, WRONG if a is None else "That can't be a password."
    pam, _libc = _libs()
    talk = _Talk()
    talk.answers.update(password=a, old=a, new=b)
    handle = ctypes.c_void_p()
    try:
        with _lock:
            rc = pam.pam_start(service.encode(), user.encode(), ctypes.byref(talk.conv), ctypes.byref(handle))
            if rc != PAM_SUCCESS:
                return False, CANT
            try:
                rc = pam.pam_authenticate(handle, 0)
                if rc == PAM_SUCCESS:
                    rc = pam.pam_acct_mgmt(handle, 0)
                if rc == PAM_NEW_AUTHTOK_REQD:
                    talk.mode, talk.given = "change", 0
                    rc = pam.pam_chauthtok(handle, PAM_CHANGE_EXPIRED_AUTHTOK)
                    if rc == PAM_SUCCESS:
                        rc = pam.pam_acct_mgmt(handle, 0)
            finally:
                pam.pam_end(handle, rc)
    finally:
        wipe(a)
        wipe(b)
    if rc == PAM_SUCCESS:
        return True, ""
    if rc == PAM_AUTHTOK_ERR and talk.said:                        # (the module said why: too short, too like the old one…)
        return False, talk.said[-1]
    return False, _say(rc, talk.said)


# ------------------------------------------------------------------------------- in a process of its own, with a limit
LIMIT = 25.0          # seconds a check may take before it's taken as a no (an LDAP server gone quiet, a wedged helper)


def _helper(op: str, user: str, lines: list, service: str, timeout: float) -> dict:
    """Runs this file as a short-lived helper (as the same person) and reads its answer: a crash, a hang past
    `timeout` or anything garbled is a no, never a yes."""
    data = bytearray()
    for x in lines:
        s = secret(x)
        if s is None:
            wipe(data)
            return {"ok": False, "why": WRONG, "expired": False}
        data.extend(s)
        data.append(10)
        wipe(s)
    env = {"PATH": "/usr/bin:/bin", "LANG": os.environ.get("LANG", "C.UTF-8")}
    try:
        p = subprocess.Popen([sys.executable, "-I", os.path.abspath(__file__), "--" + op, user, service], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, close_fds=True)
    except OSError:
        wipe(data)
        return {"ok": False, "why": CANT, "expired": False}
    try:
        out, _ = p.communicate(memoryview(data), timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
        return {"ok": False, "why": CANT, "expired": False, "late": True}
    finally:
        wipe(data)
    try:
        ans = json.loads(out.decode("utf-8").strip().splitlines()[-1]) if p.returncode in (0, 1) and out else None
    except (ValueError, IndexError, UnicodeDecodeError):
        ans = None
    if not isinstance(ans, dict) or not isinstance(ans.get("ok"), bool):
        return {"ok": False, "why": CANT, "expired": False}
    return {"ok": ans["ok"] is True and p.returncode == 0, "why": str(ans.get("why") or "")[:300], "expired": ans.get("expired") is True}


def check_isolated(user: str, password, service: str = "huginn-lock", timeout: float = LIMIT) -> tuple:
    a = _helper("check", user, [password], service, timeout)
    return a["ok"], a["why"] if not a["ok"] else "", a["expired"]


def change_isolated(user: str, old, new, service: str = "huginn-lock", timeout: float = LIMIT) -> tuple:
    a = _helper("change", user, [old, new], service, timeout)
    return a["ok"], a["why"] if not a["ok"] else ""


def _harden() -> None:
    """No core file with a password in it: this process may not be dumped (PR_SET_DUMPABLE) and has no core limit."""
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except (ImportError, ValueError, OSError):
        pass
    try:
        ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6").prctl(4, 0, 0, 0, 0)   # PR_SET_DUMPABLE, 0
    except (OSError, AttributeError):
        pass


# ---------------------------------------------------------------------------------- wrong passwords and waiting
TRIES_BEFORE_WAITING, FIRST_WAIT, LONGEST_WAIT = 5, 30, 600


class Misses:
    """Wrong passwords per name: after TRIES_BEFORE_WAITING in a row, a wait that doubles each time (30 s … 10 min).
    Kept in memory: it starts fresh when the computer does, as a person at the keyboard would expect. When it holds
    too many names, the oldest that aren't waiting go first: a flood of made-up names never clears a real wait."""
    MOST = 500

    def __init__(self, now=time.monotonic):
        self.now, self.count, self.until, self.seen = now, {}, {}, {}

    def wait(self, user: str) -> int:
        """Seconds until this name may be tried again (0: now)."""
        return max(0, int(self.until.get(user, 0) - self.now() + 0.999))

    def missed(self, user: str) -> None:
        if len(self.count) >= self.MOST and user not in self.count:
            t = self.now()
            free = sorted((k for k in self.count if self.until.get(k, 0) <= t), key=lambda k: self.seen.get(k, 0))
            for k in free[:max(1, len(self.count) - self.MOST + 1)]:
                self.count.pop(k, None)
                self.until.pop(k, None)
                self.seen.pop(k, None)
            if len(self.count) >= self.MOST:                       # (everyone held is waiting: this name isn't kept)
                return
        n = self.count[user] = self.count.get(user, 0) + 1
        self.seen[user] = self.now()
        if n >= TRIES_BEFORE_WAITING:
            self.until[user] = self.now() + min(LONGEST_WAIT, FIRST_WAIT * 2 ** (n - TRIES_BEFORE_WAITING))

    def right(self, user: str) -> None:
        self.count.pop(user, None)
        self.until.pop(user, None)
        self.seen.pop(user, None)


def wait_words(seconds: int) -> str:
    if seconds >= 90:
        return f"Too many tries. Wait {round(seconds / 60)} minutes."
    return f"Too many tries. Wait {seconds} second{'' if seconds == 1 else 's'}."


# ------------------------------------------------------------------------------------------- a whole sign-in (root)
PAM_TTY, PAM_ESTABLISH_CRED, PAM_DELETE_CRED = 3, 0x0002, 0x0004


class Session:
    """One person's sign-in from start to finish, for Huginn's sign-in service (huginn_signind.py, as root):

        s = Session("huginn-signin", "astrid")
        ok, why = s.authenticate(password)      # their password and their account's own rules
        s.expired                               # True: right, but it has to be changed (authenticate(old, new))
        ok, why = s.open({"XDG_SEAT": "seat0", ...}, tty="/dev/tty1")   # the session (logind hears of it here)
        s.env()                                 # what PAM wants in the session's environment
        s.close()                               # when the session is over

    Not for threads: one Session in one process, used and closed by it."""

    def __init__(self, service: str, user: str):
        self.user, self._open, self._cred, self.expired = user, False, False, False
        pam, libc = _libs()
        pam.pam_putenv.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        pam.pam_open_session.argtypes = [ctypes.c_void_p, ctypes.c_int]
        pam.pam_close_session.argtypes = [ctypes.c_void_p, ctypes.c_int]
        pam.pam_getenvlist.argtypes = [ctypes.c_void_p]
        pam.pam_getenvlist.restype = ctypes.POINTER(ctypes.c_void_p)
        self._talk = _Talk()
        self.said = self._talk.said
        self._h = ctypes.c_void_p()
        self._rc = pam.pam_start(service.encode(), user.encode(), ctypes.byref(self._talk.conv), ctypes.byref(self._h)) \
            if name_ok(user) else 9
        self.started = self._rc == PAM_SUCCESS

    def _why(self, rc: int) -> str:
        return _say(rc, self.said) if rc not in (PAM_SUCCESS,) else ""

    def authenticate(self, password, new=None) -> tuple:
        """Their password (or none, for a service that asks for none), then whether the account may sign in now.
        A password that has expired: `expired` is set and, with `new`, it's changed there and then."""
        if not self.started:
            return False, CANT
        pam, _libc = _libs()
        b = secret(password if password is not None else "")
        n = secret(new) if new is not None else None
        if b is None or (new is not None and (n is None or not len(n))):
            wipe(b)
            wipe(n)
            return False, WRONG
        self._talk.answers.update(password=b, old=b, new=n)
        self._talk.mode, self._talk.given = "auth", 0
        try:
            rc = pam.pam_authenticate(self._h, 0)
            if rc == PAM_SUCCESS:
                rc = pam.pam_acct_mgmt(self._h, 0)
            if rc == PAM_NEW_AUTHTOK_REQD:
                self.expired = True
                if n is not None:
                    self._talk.mode, self._talk.given = "change", 0
                    rc = pam.pam_chauthtok(self._h, PAM_CHANGE_EXPIRED_AUTHTOK)
                    if rc == PAM_SUCCESS:
                        rc = pam.pam_acct_mgmt(self._h, 0)
                        self.expired = rc == PAM_NEW_AUTHTOK_REQD
        finally:
            self._talk.answers.clear()
            wipe(b)
            wipe(n)
        self._rc = rc
        if rc == PAM_SUCCESS:
            return True, ""
        if rc == PAM_AUTHTOK_ERR and self.said:
            return False, self.said[-1]
        return False, self._why(rc)

    def open(self, env: dict, tty: str = "") -> tuple:
        """Opens the session: credentials, then every `session` module (pam_systemd tells logind, from `env`)."""
        pam, _libc = _libs()
        if tty and pam.pam_set_item(self._h, PAM_TTY, tty.encode()) != PAM_SUCCESS:
            self.said.append("The terminal couldn't be named for the session.")   # (logind's seat and login uid may be off)
        for k, v in env.items():
            pam.pam_putenv(self._h, f"{k}={v}".encode())
        rc = pam.pam_setcred(self._h, PAM_ESTABLISH_CRED)
        self._cred = rc == PAM_SUCCESS
        if rc == PAM_SUCCESS:
            rc = pam.pam_open_session(self._h, 0)
            self._open = rc == PAM_SUCCESS
        self._rc = rc
        return (True, "") if rc == PAM_SUCCESS else (False, self._why(rc) or "The session couldn't be opened.")

    def env(self) -> dict:
        """PAM's environment for the session (XDG_RUNTIME_DIR and XDG_SESSION_ID from logind, the locale, …)."""
        pam, libc = _libs()
        out, lst = {}, pam.pam_getenvlist(self._h)
        i = 0
        while lst and lst[i]:
            k, _, v = ctypes.cast(lst[i], ctypes.c_char_p).value.decode("utf-8", "replace").partition("=")
            out[k] = v
            libc.free(lst[i])
            i += 1
        if lst:
            libc.free(ctypes.cast(lst, ctypes.c_void_p))
        return out

    def close(self) -> None:
        pam, _libc = _libs()
        if not self.started:
            return
        if self._open:
            self._rc = pam.pam_close_session(self._h, 0)
            self._open = False
        if self._cred:
            pam.pam_setcred(self._h, PAM_DELETE_CRED)
            self._cred = False
        pam.pam_end(self._h, self._rc)
        self.started = False


def _main(argv: list) -> int:
    """huginn_pam.py USER [SERVICE]          (password on stdin; says yes or no)
    huginn_pam.py --check USER SERVICE      (password on stdin; one line of JSON: the lock screen's helper)
    huginn_pam.py --change USER SERVICE     (current, then new, a line each on stdin)"""
    _harden()
    if argv[:1] in (["--check"], ["--change"]) and len(argv) >= 3:
        raw = bytearray(sys.stdin.buffer.read(16384))
        parts = raw.split(b"\n")
        wipe(raw)
        if argv[0] == "--check":
            ok, why, expired = check_ex(argv[1], parts[0] if parts else b"", argv[2])
        else:
            ok, why = change(argv[1], parts[0] if parts else b"", parts[1] if len(parts) > 1 else b"", argv[2])
            expired = False
        for x in parts:
            wipe(x)
        print(json.dumps({"ok": ok, "why": why, "expired": expired}), flush=True)
        return 0 if ok else 1
    raw = bytearray(sys.stdin.buffer.readline().rstrip(b"\n"))
    ok, why = check(argv[0], raw, *(argv[1:2]))
    wipe(raw)
    print("yes" if ok else "no: " + why)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
