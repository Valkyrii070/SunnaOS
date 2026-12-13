#!/usr/bin/env python3
"""Sign-in, the deep dive's findings: PAM answered only where it should be (the password for the first hidden prompt
alone; a change by what each prompt asks), passwords that can be wiped and can't be cut short, an expired password
changed at the sign-in screen (the service and its worker's protocol), what's said for each answer, waits that a
flood of made-up names can't clear, a worker that dies or hangs counted and stopped, power only while nobody is
signing in, a bad message dropping its connection and not the service, the lock screen's check in a helper with a
time limit, and its waits even without the sign-in service. No root and no real PAM: signin_real_check.py does that.
    signin_round2_test.py <kit root>"""
import json
import os
import socket
import sys
import tempfile
import textwrap
import time
from pathlib import Path

KIT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "apps"))
if os.geteuid() == 0:
    sys.exit("not as root")
import huginn_pam as hp  # noqa: E402
import huginn_signind as sd  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print("ok  ", name)
    else:
        failed += 1
        print("FAIL", name, detail)


# ================================================================ M-2: the conversation's discipline
t = hp._Talk()
t.answers["password"] = bytearray(b"hunter2")
check("M-2: the password answers the first hidden prompt", t._answer_for(hp.PAM_PROMPT_ECHO_OFF, "Password: ") == bytearray(b"hunter2"))
check("…not a second one", t._answer_for(hp.PAM_PROMPT_ECHO_OFF, "Password: ") is None)
t2 = hp._Talk()
t2.answers["password"] = bytearray(b"hunter2")
check("…and never a prompt that shows what's typed (a name, a code)", t2._answer_for(hp.PAM_PROMPT_ECHO_ON, "Verification code: ") is None)
c = hp._Talk()
c.mode = "change"
c.answers.update(old=bytearray(b"old1"), new=bytearray(b"new2"))
got = [bytes(c._answer_for(hp.PAM_PROMPT_ECHO_OFF, p)) for p in ("Current password: ", "New password: ", "Retype new password: ")]
check("H-1: changing a password: each prompt gets what it asks for", got == [b"old1", b"new2", b"new2"], got)
c2 = hp._Talk()
c2.mode = "change"
c2.answers.update(old=bytearray(b"old1"), new=bytearray(b"new2"))
got = [bytes(c2._answer_for(hp.PAM_PROMPT_ECHO_OFF, p)) for p in ("Password: ", "New password: ", "Retype new password: ")]
check("…a plain \"Password:\" while changing is the current one", got == [b"old1", b"new2", b"new2"], got)

# ================================================================ M-5, L-3: secrets
b = hp.secret("hunter2")
hp.wipe(b)
check("M-5: a password is held where it can be wiped, and wiping it leaves nothing", isinstance(b, bytearray) and bytes(b) == b"\x00" * 7)
check("L-3: a password with a NUL in it isn't cut short at it (it isn't one)", hp.secret("abc\x00def") is None)
check("…nor one that isn't text (a lone surrogate, from a JSON escape)", hp.secret("abc\ud800") is None)
check("…nor a name with control characters in it", not hp.name_ok("astrid\x1b[2J") and not hp.name_ok("a\rb") and hp.name_ok("astrid"))

# ================================================================ H-1, L-2: what's said
check("H-1: an expired password is said as such (it was \"isn't allowed to sign in now\")", hp.SAYS[12] == hp.EXPIRED and "expired" in hp.EXPIRED)
check("L-2: an unknown name and a wrong password read the same", hp._say(10, ["No such user"]) == hp._say(7, ["Authentication failure"]) == hp.WRONG)
check("…a module's own words for the rest (faillock's lock)", hp._say(25, ["The account is locked due to 5 failed logins."]).startswith("The account is locked"))

# ================================================================ L-1: waits a flood of names can't clear
for M in (hp.Misses, sd.Misses):
    clock = [0.0]
    m = M(now=lambda: clock[0])
    for _ in range(6):
        m.missed("astrid")
    waiting = m.wait("astrid")
    for i in range(1200):
        m.missed(f"nobody{i}")
    check(f"L-1: {M.__module__}: 1200 made-up names later, a real person's wait still stands", m.wait("astrid") == waiting > 0, (waiting, m.wait("astrid")))
    check(f"…and the made-up names don't pile up for ever ({M.__module__})", len(m.count) <= M.MOST, len(m.count))

# ================================================================ the lock screen's helper
t0 = time.monotonic()
ok, why, expired = hp.check_isolated("astrid\x07", "x")
check("M-3/M-10: the lock screen's helper says no to a name it can't use", ok is False and why == hp.WRONG, (ok, why))
ok, why, expired = hp.check_isolated("astrid", "x", timeout=0.01)
check("…and a check past its time limit is a no (it never hangs the lock screen)", ok is False and why == hp.CANT, (ok, why))
check("…in about that time", time.monotonic() - t0 < 8, round(time.monotonic() - t0, 2))

# ================================================================ the service: an expired password changed; workers that die or hang
FAKE = textwrap.dedent('''
    import json, os, socket, sys, time
    plan = os.environ["PLAN"]
    chan = socket.socket(fileno=int(sys.argv[1])); f = chan.makefile("rb")
    def send(m): chan.sendall((json.dumps(m) + "\\n").encode())
    job = json.loads(f.readline())
    with open(os.path.join(plan, "log"), "a") as fh: fh.write(json.dumps({"user": job["user"], "new": job.get("new")}) + "\\n")
    if job["class"] == "greeter":                   # the sign-in screen: up until it's told to stop
        send({"auth": True, "why": ""})
        if not job.get("go"):
            f.readline()
        send({"started": True, "pid": 1})
        f.readline(); send({"ended": 0}); sys.exit(0)
    try: what = open(os.path.join(plan, job["user"])).read().split()
    except OSError: what = ["no"]
    if what[0] == "die": sys.exit(3)
    if what[0] == "hang": time.sleep(60); sys.exit(0)
    if what[0] == "expired":
        if job.get("password") != "old": send({"auth": False, "why": "Wrong password."}); sys.exit(0)
        if job.get("new") != "brandnew":
            send({"auth": False, "why": "Your password has expired. Choose a new one." if job.get("new") is None else "The password is too short", "expired": True}); sys.exit(0)
        send({"auth": True, "why": ""})
        m = f.readline()
        send({"started": True, "pid": 1}); time.sleep(0.2); send({"ended": 0}); sys.exit(0)
    send({"auth": False, "why": "Wrong password."})
''')


class Bench:
    def __init__(self, plans):
        self.tmp = Path(tempfile.mkdtemp(prefix="signin2-"))
        (self.tmp / "etc/huginn/signin.conf.d").mkdir(parents=True)
        (self.tmp / "etc/login.defs").write_text("UID_MIN 1000\nUID_MAX 60000\n")
        (self.tmp / "usr/share/wayland-sessions").mkdir(parents=True)
        self.plan = self.tmp / "plan"
        self.plan.mkdir()
        for user, what in plans.items():
            (self.plan / user).write_text(what)
        (self.tmp / "fake.py").write_text(FAKE)
        os.environ["PLAN"] = str(self.plan)
        self.clock = [1000.0]
        self.powered = []
        self.svc = sd.Service(root=self.tmp, worker_argv=[sys.executable, str(self.tmp / "fake.py")], run_dir=self.tmp / "run",
                              power=self.powered.append, now=lambda: self.clock[0], warm=lambda u: None)
        self.svc.listen()
        self.svc.next()

    def spin(self, seconds=0.6, until=None):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.svc.step(0.05)
            if until and until():
                return True
        return until() if until else True

    def connect(self):
        c = socket.socket(socket.AF_UNIX)
        c.connect(str(self.tmp / "run/greeter.sock"))
        self.spin(0.1)
        return c

    def ask(self, c, msg, wait=3.0, raw=None):
        c.sendall(raw if raw is not None else (json.dumps(msg) + "\n").encode())
        c.setblocking(False)
        buf, end = b"", time.monotonic() + wait
        while time.monotonic() < end and b"\n" not in buf:
            self.svc.step(0.05)
            try:
                got = c.recv(65536)
                if not got:
                    return "closed"
                buf += got
            except BlockingIOError:
                pass
        return json.loads(buf.split(b"\n")[0]) if b"\n" in buf else None

    def log(self):
        try:
            return [json.loads(x) for x in (self.plan / "log").read_text().splitlines()]
        except OSError:
            return []


b = Bench({"astrid": "expired", "leif": "die", "ingrid": "hang"})
c = b.connect()
r = b.ask(c, {"op": "signin", "user": "astrid", "password": "old", "session": "huginn"})
check("H-1: an expired password, right: the sign-in screen is told to ask for a new one", r and r.get("expired") is True and r.get("ok") is False, r)
check("…and it isn't counted as a wrong try", b.svc.misses.count.get("astrid") is None, b.svc.misses.count)
r = b.ask(c, {"op": "signin", "user": "astrid", "password": "old", "new": "short", "session": "huginn"})
check("…a new one refused: still asked for, with the reason", r and r.get("expired") is True and "short" in r.get("why", ""), r)
r = b.ask(c, {"op": "signin", "user": "astrid", "password": "old", "new": "brandnew", "session": "huginn"})
check("…the new one taken: signed in", r and r.get("ok") is True, r)
check("…the worker was given both, in one job", any(x.get("new") == "brandnew" for x in b.log()), b.log())
b.spin(1.0)
b.svc.stop()

b = Bench({"leif": "die", "ingrid": "hang"})
c = b.connect()
r = b.ask(c, {"op": "signin", "user": "leif", "password": "x", "session": "huginn"})
check("L-9: a worker that dies while checking is a no", r and r.get("ok") is False, r)
check("…and counted as a try", b.svc.misses.count.get("leif") == 1, b.svc.misses.count)
r = b.ask(c, {"op": "signin", "user": "astrid\x1b[31m", "password": "x", "session": "huginn"})
check("L-3: a name with control characters is refused before anything else", r and r.get("ok") is False, r)
r = b.ask(c, {"op": "signin", "user": "ingrid", "password": "x", "session": "huginn"}, wait=0.5)
check("M-10: a check that hangs…", r is None and b.svc.checking is not None)
b.ask(c, {"op": "power", "what": "restart"}, wait=0.3)
check("L-10: Restart while a password is being checked: not done", b.powered == [], b.powered)
b.clock[0] += sd.CHECK_MOST + 1
r = b.ask(c, {}, wait=3.0, raw=b"")
b.spin(2.0, until=lambda: b.svc.checking is None)
check("…is stopped after its time, as a no", b.svc.checking is None)
r = b.ask(c, {}, wait=1.0, raw=b"[1, 2]\n{\"op\": \"signin\", \"user\": 5}\n")
check("M-7: messages that aren't what's expected: the service carries on", r is not None or b.svc.server is not None)
c2 = b.connect()
r = b.ask(c2, {"op": "people"})
check("…and still answers", isinstance(r, dict) and "people" in r, r)
b.svc.stop()

# ================================================================ the lock screen's waits, without the sign-in service
src = (KIT / "shell/huginn_locker.py").read_text()
check("M-1: the lock screen's waits come from the PAM bridge (no quiet way round them)",
      "huginn_pam.Misses()" in src and "huginn_signind.Misses" not in src and "check_isolated" in src)
comp = (KIT / "shell/huginn_compositor.py").read_text()
check("H-2: the Qt compositor's unlock waits after wrong passwords too, and checks in a helper", "Misses()" in comp and "check_isolated" in comp)
check("…and unlocks only after a right one", "if self._locked and not self._passed" in comp)
rs = (KIT / "compositor/src/huginn.rs").read_text()
check("H-3: logind's unlock is refused while the lock screen works", "refused while the lock screen works" in rs and "l.broken < 3" in rs)
pamd = (KIT / "config/overlay/etc/pam.d/huginn-lock").read_text()
check("H-1: the lock screen's PAM service can change a password", "@include common-password" in pamd)

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
