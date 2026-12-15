#!/usr/bin/env python3
"""Huginn's sign-in service (apps/huginn_signind.py), without being root and without PAM: the service is run for real
in a throwaway folder, with stand-in workers that speak the workers' own protocol and act as a script says.

    signin_test.py <kit root>

What the workers really do (PAM, becoming the person, the screen) is checked by signin_real_check.py, as root, in a
throwaway system.
"""
import json
import os
import socket
import sys
import tempfile
import textwrap
import time
from pathlib import Path
from types import SimpleNamespace

KIT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "apps"))
import huginn_signind as sd  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL", name, detail)


# a worker that does what PLAN/<user> says: "no" (wrong password), "yes" then a session that lasts <seconds>,
# "die" (ends before answering), "nostart" (right password, session can't start). It logs what it's told.
FAKE = textwrap.dedent('''
    import json, os, socket, sys, time
    plan = os.environ["PLAN"]
    chan = socket.socket(fileno=int(sys.argv[1])); f = chan.makefile("rb")
    def send(m): chan.sendall((json.dumps(m) + "\\n").encode())
    job = json.loads(f.readline())
    def log(*a):
        with open(os.path.join(plan, "log"), "a") as fh: fh.write(" ".join(str(x) for x in a) + "\\n")
    log("job", job["class"], job["user"], job["service"], "pw" if job.get("password") is not None else "nopw", " ".join(job["command"]))
    try: what = open(os.path.join(plan, job["user"])).read().split()
    except OSError: what = ["no"]
    if what[0] == "die": sys.exit(3)
    if what[0] == "early":                       # starts behind the sign-in screen: early <ready after s|never> <session s> [<drawn after s|never>]
        if job.get("password") != "right": send({"auth": False, "why": "Wrong password."}); sys.exit(0)
        send({"auth": True, "why": "", "early": True}); send({"started": True, "pid": 1, "vt": 2}); log("started-behind", job["user"])
        start = time.time(); ready_after = None if what[1] == "never" else float(what[1]); shown = None; said = False
        drawn_after = None if what[3:4] == ["never"] else float(what[3]) if len(what) > 3 else 0.0; drawn = False
        import select
        while True:
            if ready_after is not None and not said and time.time() - start >= ready_after:
                send({"ready": True}); said = True; log("ready", job["user"])
            m = f.readline() if select.select([chan], [], [], 0.05)[0] else b"-"
            if m == b"":
                break
            if m not in (b"-",) and json.loads(m).get("go") and shown is None:
                shown = time.time(); send({"shown": True}); log("shown", job["user"])
            if m not in (b"-",) and json.loads(m).get("stop"):
                break
            if shown and not drawn and drawn_after is not None and time.time() - shown >= drawn_after:
                send({"drawn": True}); drawn = True; log("drawn", job["user"])
            if shown and time.time() - shown > float(what[2]):
                break
        send({"ended": 0}); log("ended", job["user"]); sys.exit(0)
    if what[0] == "no" or (job["class"] == "user" and job.get("password") is not None and job["password"] != "right"):
        send({"auth": False, "why": "Wrong password."}); sys.exit(0)
    send({"auth": True, "why": ""})
    if not job.get("go"):
        m = f.readline()
        if not m or not json.loads(m).get("go"): log("cancelled", job["user"]); sys.exit(0)
    if what[0] == "nostart": send({"started": False, "why": "no screen"}); sys.exit(0)
    send({"started": True, "pid": 1}); log("started", job["user"])
    chan.settimeout(float(what[1]) if len(what) > 1 else 0.3)
    try:
        m = f.readline(); log("stopped", job["user"])
    except OSError: pass
    send({"ended": 0}); log("ended", job["user"])
''')


class Bench:
    def __init__(self, auto="", plans=None):
        self.tmp = Path(tempfile.mkdtemp(prefix="signin-"))
        (self.tmp / "etc/huginn/signin.conf.d").mkdir(parents=True)
        (self.tmp / "etc/login.defs").write_text("UID_MIN 1000\nUID_MAX 60000\n")
        (self.tmp / "etc/hostname").write_text("raven\n")
        (self.tmp / "usr/share/wayland-sessions").mkdir(parents=True)
        (self.tmp / "usr/share/wayland-sessions/huginn-game.desktop").write_text("")
        if auto:
            (self.tmp / "etc/huginn/signin.conf.d/20-autologin.conf").write_text(auto)
        self.plan = self.tmp / "plan"
        self.plan.mkdir()
        for user, what in (plans or {}).items():
            (self.plan / user).write_text(what)
        (self.tmp / "fake.py").write_text(FAKE)
        os.environ["PLAN"] = str(self.plan)
        self.clock = [1000.0]
        self.powered = []
        self.warmed = []
        self.svc = sd.Service(root=self.tmp, worker_argv=[sys.executable, str(self.tmp / "fake.py")], run_dir=self.tmp / "run",
                              power=self.powered.append, now=lambda: self.clock[0], warm=self.warmed.append)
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
        c.settimeout(3)
        self.spin(0.1)
        return c

    def ask(self, c, msg, wait=3.0):
        c.sendall((json.dumps(msg) + "\n").encode())
        c.setblocking(False)
        buf, end = b"", time.monotonic() + wait
        while time.monotonic() < end and b"\n" not in buf:
            self.svc.step(0.05)
            try:
                buf += c.recv(65536)
            except BlockingIOError:
                pass
        return json.loads(buf.split(b"\n")[0]) if b"\n" in buf else None

    def log(self):
        try:
            return (self.plan / "log").read_text().splitlines()
        except OSError:
            return []

    def close(self):
        self.svc.stop()


# ------------------------------------------------------------------------------------------------- the small pieces
pw = lambda n, u, sh="/bin/bash", g="": SimpleNamespace(pw_name=n, pw_uid=u, pw_gid=u, pw_gecos=g, pw_dir="/home/" + n, pw_shell=sh)  # noqa: E731
everyone = [pw("root", 0), pw("daemon", 1, "/usr/sbin/nologin"), pw("astrid", 1000, g="Astrid Berg,,,"), pw("leif", 1001, "/bin/zsh", "Leif"),
            pw("svc", 1002, "/usr/sbin/nologin"), pw("nobody", 65534, "/usr/sbin/nologin"), pw("hidden", 1003, g="Hidden")]
tmp = Path(tempfile.mkdtemp(prefix="signin-p-"))
(tmp / "var/lib/AccountsService/users").mkdir(parents=True)
(tmp / "var/lib/AccountsService/icons").mkdir(parents=True)
(tmp / "var/lib/AccountsService/users/hidden").write_text("[User]\nSystemAccount=true\n")
(tmp / "var/lib/AccountsService/icons/astrid").write_text("x")
who = sd.people(tmp, everyone)
check("people: only people", [p["name"] for p in who] == ["astrid", "leif"], who)
check("people: full name and face", who[0]["full"] == "Astrid Berg" and who[0]["face"].endswith("icons/astrid") and who[1]["face"] == "")
check("root may not sign in", not sd.may_sign_in(everyone[0], 1000, 60000))
(tmp / "etc/huginn/signin.conf.d").mkdir(parents=True)
check("conf: nothing set", sd.read_conf(tmp) == {"user": "", "session": "huginn", "relogin": False})
(tmp / "etc/huginn/signin.conf.d/20-autologin.conf").write_text("[Autologin]\nUser=astrid\nSession=huginn.desktop\nRelogin=false\n")
check("conf: the installer's file", sd.read_conf(tmp) == {"user": "astrid", "session": "huginn", "relogin": False})
(tmp / "etc/huginn/signin.conf.d/30-x.conf").write_text("[Autologin]\nSession=huginn-game\nRelogin=true\n")
check("conf: later files win, game session", sd.read_conf(tmp) == {"user": "astrid", "session": "game", "relogin": True})
(tmp / "etc/huginn/signin.conf.d/40-bad.conf").write_text("not an ini file \x00\n[Autologin\nSession=/bin/sh\n")
check("conf: a broken file changes nothing", sd.read_conf(tmp)["session"] == "game")
(tmp / "etc/huginn/signin.conf.d/50-odd.conf").write_text("[Autologin]\nSession=/bin/sh\n")
check("conf: an unknown session is Sunna OS", sd.read_conf(tmp)["session"] == "huginn")
sd.save_state(tmp, user="leif", session="game")
check("state: remembered", sd.load_state(tmp) == {"user": "leif", "session": "game"})
(tmp / "var/lib/huginn-signin/state.json").write_text("[1, 2")
check("state: a broken file is empty", sd.load_state(tmp) == {})

t = [0.0]
m = sd.Misses(now=lambda: t[0])
for _ in range(4):
    m.missed("astrid")
check("misses: four wrong, no wait", m.wait("astrid") == 0)
m.missed("astrid")
check("misses: the fifth waits 30 s", m.wait("astrid") == 30, m.wait("astrid"))
check("misses: someone else isn't kept waiting", m.wait("leif") == 0)
t[0] = 29.5
check("misses: still waiting", m.wait("astrid") == 1)
t[0] = 31
check("misses: over", m.wait("astrid") == 0)
m.missed("astrid")
check("misses: the next wait is longer", m.wait("astrid") == 60)
for _ in range(10):
    m.missed("astrid")
check("misses: never more than ten minutes", m.wait("astrid") == 600)
m.right("astrid")
check("misses: a right password clears it", m.wait("astrid") == 0 and "astrid" not in m.count)
check("words", sd.wait_words(1) == "Too many tries. Wait 1 second." and sd.wait_words(30).endswith("30 seconds.") and sd.wait_words(600).endswith("10 minutes."))

# ---------------------------------------------------------------------------------------------- the service: a sign-in
b = Bench(plans={"huginn-greeter": "yes 30", "astrid": "yes 0.6", "leif": "no"})
check("starts the greeter", b.spin(2, lambda: any(line.startswith("started huginn-greeter") for line in b.log())), b.log())
check("the greeter's job", "job greeter huginn-greeter huginn-signin-greeter nopw /usr/libexec/huginn-greeter-session" in b.log(), b.log())
sock_mode = (b.tmp / "run/greeter.sock").stat().st_mode & 0o777
check("the socket is the greeter's alone", sock_mode == 0o600, oct(sock_mode))
c = b.connect()
r = b.ask(c, {"op": "people"})
check("people answered", r and r["op"] == "people" and r["host"] == "raven" and [s["id"] for s in r["sessions"]] == ["huginn", "game"], r)
r = b.ask(c, {"op": "signin", "user": "leif", "password": "nope"})
check("wrong password: no", r == {"op": "signin", "ok": False, "why": "Wrong password.", "wait": 0}, r)
r = b.ask(c, {"op": "signin", "user": "astrid", "password": "wrong"})
check("wrong password for a real person: no", r and r["ok"] is False, r)
check("no session started by a wrong password", not any(line.startswith("started astrid") for line in b.log()))
r = b.ask(c, {"op": "signin", "user": "astrid", "password": "right", "session": "game"})
check("right password: yes", r == {"op": "signin", "ok": True}, r)
check("the session waits for the greeter to leave", not any(line.startswith("started astrid") for line in b.log()), b.log())
check("the person's own services are started meanwhile, and only on a right password", b.warmed == ["astrid"], b.warmed)
r2 = b.ask(c, {"op": "signin", "user": "leif", "password": "right"}, wait=0.6)
check("a second sign-in while one is going through: no", r2 and r2["ok"] is False and "Still" in r2["why"], r2)
b.clock[0] += 13                                             # the greeter outstays its wake
check("a greeter that doesn't leave is closed", b.spin(3, lambda: "stopped huginn-greeter" in b.log()), b.log())
check("then the session starts", b.spin(3, lambda: "started astrid" in b.log()), b.log())
check("with the session asked for", any(line.startswith("job user astrid huginn-signin pw /usr/bin/huginn-session --game") for line in b.log()), b.log())
check("no greeter while someone is signed in", b.svc.greeter is None and b.svc.session is not None)
check("the greeter came back after sign-out", b.spin(4, lambda: b.log().count("started huginn-greeter") == 2), b.log())
check("who signed in last is remembered", sd.load_state(b.tmp) == {"user": "astrid", "session": "game"}, sd.load_state(b.tmp))
c = b.connect()
r = b.ask(c, {"op": "people"})
check("and offered next time", r and r["last"] == "astrid" and r["lastSession"] == "game", r)

# what the greeter may and may not send
for bad in ({"op": "signin", "user": "", "password": "x"}, {"op": "signin", "user": "a\nb", "password": "x"}, {"op": "signin", "user": "astrid"},
            {"op": "signin", "user": ["astrid"], "password": "right"}, {"op": "signin", "user": "astrid", "password": "x\x00y"},
            {"op": "signin", "user": "a" * 300, "password": "x"}):
    r = b.ask(c, bad)
    check("an odd request is a no: " + json.dumps(bad)[:50], r and r["ok"] is False, r)
c.sendall(b"this is not json\n{\"op\": 5}\n[1,2]\n")
b.spin(0.3)
r = b.ask(c, {"op": "people"})
check("rubbish is ignored and the service carries on", r and r["op"] == "people")
r = b.ask(c, {"op": "signin", "user": "astrid", "password": "right", "session": "/bin/sh"})
check("an unknown session is Sunna OS", r and r["ok"] is True)
b.clock[0] += 13
b.spin(3, lambda: b.log().count("started astrid") == 2)
check("…the plain session", b.log()[-3:] and any(line == "job user astrid huginn-signin pw /usr/bin/huginn-session" for line in b.log()), b.log()[-6:])
b.spin(4, lambda: b.log().count("started huginn-greeter") == 3)

# power: from the sign-in screen only
c = b.connect()
b.ask(c, {"op": "power", "what": "restart"}, wait=0.3)
b.ask(c, {"op": "power", "what": "format the disk"}, wait=0.3)
check("power: asked for once, as asked", b.powered == ["restart"], b.powered)
b.close()
check("stopping the service stops the greeter", "stopped huginn-greeter" in b.log()[-3:] or "ended huginn-greeter" in b.log()[-2:], b.log()[-4:])
check("and takes its socket away", not (b.tmp / "run/greeter.sock").exists())

# ------------------------------------------------------------------------------------------------------ waits
b = Bench(plans={"huginn-greeter": "yes 60", "astrid": "yes 0.3"})
b.spin(2, lambda: "started huginn-greeter" in b.log())
c = b.connect()
for i in range(5):
    r = b.ask(c, {"op": "signin", "user": "astrid", "password": "wrong"})
check("the fifth wrong try says to wait", r and r["ok"] is False and r["wait"] == 30 and "Wait 30 seconds" in r["why"], r)
n = len(b.log())
r = b.ask(c, {"op": "signin", "user": "astrid", "password": "right"})
check("while waiting even the right password isn't tried", r and r["ok"] is False and r["wait"] == 30 and len(b.log()) == n, r)
b.clock[0] += 31
r = b.ask(c, {"op": "signin", "user": "astrid", "password": "right"})
check("after the wait the right password works", r == {"op": "signin", "ok": True}, r)
b.close()

# ------------------------------------------------------------------------------------------- things going wrong
b = Bench(plans={"huginn-greeter": "yes 60", "astrid": "die", "leif": "nostart"})
b.spin(2, lambda: "started huginn-greeter" in b.log())
c = b.connect()
r = b.ask(c, {"op": "signin", "user": "astrid", "password": "right"})
check("a worker that dies while checking is a no, never a yes", r and r["ok"] is False and "can't be checked" in r["why"], r)
r = b.ask(c, {"op": "signin", "user": "leif", "password": "right"})
check("(right password)", r and r["ok"] is True, r)
b.clock[0] += 13
check("a session that can't start brings the sign-in screen back", b.spin(5, lambda: b.log().count("started huginn-greeter") == 2), b.log())
check("and nobody is signed in", b.svc.session is None)
b.close()

b = Bench(plans={"huginn-greeter": "die"})
check("a greeter that keeps dying: the service gives up (so the system can fall back)", b.spin(6, lambda: b.svc.ending and b.svc.failed), (b.svc.greeter_fails, b.log()))
check("after four tries", b.log().count("job greeter huginn-greeter huginn-signin-greeter nopw /usr/libexec/huginn-greeter-session") == 4, len(b.log()))
b.close()

# a stranger on the socket
b = Bench(plans={"huginn-greeter": "yes 60"})
b.spin(2, lambda: "started huginn-greeter" in b.log())
b.svc.greeter_uid = os.geteuid() + 12345                    # the greeter is somebody else: we are a stranger
c = socket.socket(socket.AF_UNIX)
c.connect(str(b.tmp / "run/greeter.sock"))
b.spin(0.3)
c.settimeout(1)
try:
    c.sendall(b'{"op": "people"}\n')
    b.spin(0.3)
    got = c.recv(100)
except OSError:
    got = b""
check("anyone but the greeter's account is hung up on", got == b"" or os.geteuid() == 0, got)
b.close()

# --------------------------------------------------------------------------------------------- signing in by itself
auto = "[Autologin]\nUser=astrid\nSession=huginn\nRelogin=false\n"
b = Bench(auto=auto, plans={"huginn-greeter": "yes 60", "astrid": "yes 0.5"})
check("by itself: the session starts with no greeter", b.spin(3, lambda: "started astrid" in b.log()) and "started huginn-greeter" not in b.log(), b.log())
check("by itself: no password, its own PAM service", "job user astrid huginn-signin-autologin nopw /usr/bin/huginn-session" in b.log(), b.log())
b.clock[0] += 60
check("after signing out: the sign-in screen, not straight back in", b.spin(4, lambda: "started huginn-greeter" in b.log()) and b.log().count("started astrid") == 1, b.log())
b.close()

b = Bench(auto=auto.replace("Relogin=false", "Relogin=true"), plans={"huginn-greeter": "yes 60", "astrid": "yes 0.4"})
b.spin(3, lambda: "started astrid" in b.log())
b.clock[0] += 60
check("Relogin: straight back in (the installation drive)", b.spin(4, lambda: b.log().count("started astrid") == 2) and "started huginn-greeter" not in b.log(), b.log())
check("Relogin, but the session ends at once: the sign-in screen", b.spin(5, lambda: "started huginn-greeter" in b.log()), b.log())
b.close()

b = Bench(auto="[Autologin]\nUser=nobody-here\n", plans={"huginn-greeter": "yes 60"})
check("by itself for someone who can't: the sign-in screen", b.spin(5, lambda: "started huginn-greeter" in b.log()), b.log())
b.close()

# -------------------------------------------------------------------------- the hand-over: a desktop started behind
b = Bench(plans={"huginn-greeter": "yes 60", "astrid": "early 1.0 1.5 0.4"})
b.spin(2, lambda: "started huginn-greeter" in b.log())
c = b.connect()
r = b.ask(c, {"op": "signin", "user": "astrid", "password": "right"})
check("behind: yes", r == {"op": "signin", "ok": True}, r)
check("behind: the session starts at once, while the greeter is still up", b.spin(2, lambda: "started-behind astrid" in b.log()) and b.svc.greeter is not None, b.log())
c.sendall(b'{"op": "leaving"}\n')
b.spin(0.4)
check("behind: the wake is over, but the desktop isn't ready: the greeter's last picture stays", "shown astrid" not in b.log() and b.svc.greeter is not None, b.log())
check("behind: once it's ready, the screen is handed over", b.spin(3, lambda: "shown astrid" in b.log()), b.log())
check("behind: the greeter's last picture stays until the desktop has drawn over it", b.svc.greeter is not None and "drawn astrid" not in b.log(), b.log())
check("behind: then the greeter is ended", b.spin(3, lambda: b.svc.greeter is None and "stopped huginn-greeter" in b.log()), b.log())
check("behind: …once the desktop had drawn", b.log().index("drawn astrid") < b.log().index("stopped huginn-greeter"), b.log())
check("behind: its ending isn't counted as the greeter failing", b.svc.greeter_fails == 0 and not b.svc.ending)
check("behind: after signing out, the sign-in screen again", b.spin(5, lambda: b.log().count("started huginn-greeter") == 2), b.log())
b.close()

b = Bench(plans={"huginn-greeter": "yes 60", "astrid": "early 0.1 0.5"})
b.spin(2, lambda: "started huginn-greeter" in b.log())
c = b.connect()
b.ask(c, {"op": "signin", "user": "astrid", "password": "right"})
b.spin(1.0, lambda: "ready astrid" in b.log())
check("ready before the wake is over: nothing is shown until the greeter says so", "shown astrid" not in b.log(), b.log())
c.sendall(b'{"op": "leaving"}\n')
check("then at once", b.spin(2, lambda: "shown astrid" in b.log()), b.log())
b.close()

b = Bench(plans={"huginn-greeter": "yes 60", "astrid": "early never 0.5"})
b.spin(2, lambda: "started huginn-greeter" in b.log())
c = b.connect()
b.ask(c, {"op": "signin", "user": "astrid", "password": "right"})
c.sendall(b'{"op": "leaving"}\n')
b.spin(0.5)
check("a desktop that never says it's ready isn't waited for for ever", "shown astrid" not in b.log())
b.clock[0] += 9
check("…after a while it's shown anyway", b.spin(3, lambda: "shown astrid" in b.log()), b.log())
b.close()

b = Bench(plans={"huginn-greeter": "yes 60", "astrid": "early 0.1 30 never"})
b.spin(2, lambda: "started huginn-greeter" in b.log())
c = b.connect()
b.ask(c, {"op": "signin", "user": "astrid", "password": "right"})
c.sendall(b'{"op": "leaving"}\n')
b.spin(2, lambda: "shown astrid" in b.log())
b.spin(0.5)
check("a desktop that never says it has drawn: the greeter's last picture stays a while", b.svc.greeter is not None, b.log())
b.clock[0] += 16
check("…but not for ever", b.spin(3, lambda: b.svc.greeter is None and "stopped huginn-greeter" in b.log()), b.log())
check("…and the sign-in screen doesn't come back over the desktop", b.log().count("started huginn-greeter") == 1 and b.svc.session is not None, b.log())
for w in [b.svc.session]:
    w.kill()
check("…until that session ends", b.spin(5, lambda: b.log().count("started huginn-greeter") == 2), b.log())
b.close()

b = Bench(plans={"huginn-greeter": "yes 60", "astrid": "early never 0.5"})
b.spin(2, lambda: "started huginn-greeter" in b.log())
c = b.connect()
b.ask(c, {"op": "signin", "user": "astrid", "password": "right"})
b.spin(0.5)
for w in [b.svc.pending]:
    w.kill()
check("a session that ends before it's shown: the sign-in screen starts afresh",
      b.spin(5, lambda: b.log().count("started huginn-greeter") == 2 and b.svc.pending is None and b.svc.session is None), b.log())
check("…and that isn't counted as the greeter failing", b.svc.greeter_fails == 0 and not b.svc.ending)
b.close()

# --------------------------------------------------------------------------------------------- sign-in widgets
import huginn_signin_widgets as sw  # noqa: E402
L = lambda *ws: json.dumps({"widgets": list(ws)})  # noqa: E731
check("layout: known kinds, each once, sizes they can have", sw.clean_layout({"widgets": [{"kind": "today", "size": "tall"}, {"kind": "today"}, {"kind": "bad"},
      {"kind": "weather", "size": "tall", "before": "yes"}, "x", {"kind": "music", "size": "wide", "before": True}]})
      == [{"kind": "today", "size": "tall", "before": False}, {"kind": "weather", "size": "small", "before": False}, {"kind": "music", "size": "wide", "before": True}])
check("layout: rubbish is no widgets", sw.clean_layout([1, 2]) == [] and sw.clean_layout({"widgets": "x"}) == [] and sw.clean_layout(None) == [])
snap = json.dumps({"data": {"today": {"events": [{"title": "Private thing", "date": "2026-11-27", "time": "10:30"}]},
                            "weather": {"place": "R" * 500, "temp": "4°", "words": "Clear", "high": "9°", "secret": "x", "at": 5},
                            "music": {"title": "A song", "sub": "x"}, "pc": {"downloads": -4, "at": "soon"}}})
m = sw.merge(L({"kind": "today", "size": "wide"}, {"kind": "weather", "before": True}, {"kind": "music"}, {"kind": "pc", "before": True}), snap, {"update": "Updated today"})
check("merge: in order, with names and sizes", [(w["kind"], w["name"], w["size"]) for w in m] == [("today", "Today", "wide"), ("weather", "Weather", "small"), ("music", "Now Playing", "wide"), ("pc", "This PC", "small")], m)
check("merge: a private widget carries nothing of its data", m[0]["private"] and m[0]["data"] == {} and m[2]["private"] and m[2]["data"] == {})
check("merge: an allowed one carries only what it draws, cut short", m[1]["data"] == {"place": "R" * 40, "temp": "4°", "words": "Clear", "high": "9°", "low": "", "at": 5}, m[1]["data"])
check("merge: numbers that aren't are none", m[3]["data"] == {"downloads": 0, "at": 0, "update": "Updated today"}, m[3]["data"])
check("merge: no layout, no widgets", sw.merge("", snap) == [] and sw.merge("{", snap) == [])
check("merge: a broken snapshot, the widgets without data", [w["data"] for w in sw.merge(L({"kind": "weather", "before": True}), "[1")] == [{}])
t2 = Path(tempfile.mkdtemp(prefix="signin-u-"))
(t2 / "var/lib/huginn-os-update").mkdir(parents=True)
(t2 / "var/lib/huginn-os-update/state.json").write_text(json.dumps({"applied": {"when": time.time() - 60}}))
check("system: just updated", sw.system_status(t2) == {"update": "Updated today"}, sw.system_status(t2))
(t2 / "var/lib/huginn-os-update/state.json").write_text(json.dumps({"staged": {"sha": "x"}, "applied": {"when": time.time() - 60}}))
(t2 / "var/lib/huginn-os-update/ready").write_text("")
check("system: one waiting goes first", sw.system_status(t2) == {"update": "Update at next restart"})
(t2 / "var/lib/huginn-os-update/state.json").write_text("nope")
check("system: a broken state says nothing", sw.system_status(t2) == {})
h = Path(tempfile.mkdtemp(prefix="signin-h-"))
check("the layout is saved cleaned, and an empty one removes the file",
      sw.write_layout(h, [{"kind": "pc"}, {"kind": "pc"}]) == [{"kind": "pc", "size": "small", "before": False}] and sw.read_layout(h) == [{"kind": "pc", "size": "small", "before": False}]
      and sw.write_layout(h, []) == [] and not sw.layout_path(h).exists())
check("the snapshot is the person's alone, and written only when it changes",
      sw.write_snapshot(h, {"pc": {"downloads": 1}}) and (sw.snapshot_path(h).stat().st_mode & 0o777) == 0o600 and not sw.write_snapshot(h, {"pc": {"downloads": 1}}))
check("no widgets allowed: no snapshot", sw.write_snapshot(h, {}) and not sw.snapshot_path(h).exists())

b = Bench(plans={"huginn-greeter": "yes 60"})
b.svc.widgets = lambda name, system: [{"kind": "pc", "name": "This PC", "size": "small", "private": False, "data": {"downloads": 2}}] if name == "astrid" else []
b.svc._root_people = None
real_people = sd.people
sd.people = lambda root=Path("/"), everyone=None: [{"name": "astrid", "full": "Astrid", "face": ""}, {"name": "leif", "full": "Leif", "face": ""}]
b.spin(2, lambda: "started huginn-greeter" in b.log())
c = b.connect()
r = b.ask(c, {"op": "people"})
check("people come with their widgets", r and [p.get("widgets") for p in r["people"]] == [[{"kind": "pc", "name": "This PC", "size": "small", "private": False, "data": {"downloads": 2}}], []], r)
def boom(name, system):
    raise OSError("odd files")
b.svc.widgets = boom
r = b.ask(c, {"op": "people"})
check("someone's odd files never stop the sign-in screen", r and [p.get("widgets") for p in r["people"]] == [[], []], r)
sd.people = real_people
b.close()

# ------------------------------------------------------------------------ a person's own picture, copied as them
import pwd  # noqa: E402
me = pwd.getpwuid(os.getuid())
h = Path(tempfile.mkdtemp(prefix="signin-wall-"))
out = Path(tempfile.mkdtemp(prefix="signin-walls-"))
(h / "sea.jpg").write_bytes(b"\xff\xd8picture" * 100)
check("a picture is copied as its owner reads it", sd.copy_as(me, str(h / "sea.jpg"), out / "1.img") and (out / "1.img").read_bytes() == (h / "sea.jpg").read_bytes()
      and oct((out / "1.img").stat().st_mode & 0o777) == "0o644" and not list(out.glob(".*part")))
(h / "link.jpg").symlink_to(h / "sea.jpg")
(h / "folder.jpg").mkdir()
check("…not through a link, not a folder, not one that's too big, not one that isn't there",
      not sd.copy_as(me, str(h / "link.jpg"), out / "2.img") and not sd.copy_as(me, str(h / "folder.jpg"), out / "2.img")
      and not sd.copy_as(me, str(h / "sea.jpg"), out / "2.img", most=50) and not sd.copy_as(me, str(h / "nope.jpg"), out / "2.img")
      and not (out / "2.img").exists() and not list(out.glob(".*part")))
dest = out / f"{me.pw_uid}.img"
check("someone's own wallpaper: their picture, for the screen", sd.wall_of(me.pw_name, {"realm": "niflheim", "wallpaper": str(h / "sea.jpg")}, out) == ("niflheim", str(dest)) and dest.is_file())
(h / "made").mkdir()
(h / "made/wallpaper.json").write_text(json.dumps({"base": "picture", "file": "sea.jpg"}))
(h / "made/sea.jpg").write_bytes(b"made")
check("…a made one's picture", sd.wall_of(me.pw_name, {"realm": "aurora", "wallpaper": str(h / "made/wallpaper.json")}, out) == ("aurora", str(dest)) and dest.read_bytes() == b"made")
(h / "made/wallpaper.json").write_text(json.dumps({"base": "scene", "scene": "muspelheim"}))
check("…a made scene: its realm, and no picture left behind", sd.wall_of(me.pw_name, {"realm": "aurora", "wallpaper": str(h / "made/wallpaper.json")}, out) == ("muspelheim", "") and not dest.exists())
check("…their realm when they have none, and nobody's for a name nobody has", sd.wall_of(me.pw_name, {"realm": "bifrost", "wallpaper": ""}, out) == ("bifrost", "")
      and sd.wall_of("no-such-person-here", {"realm": "aurora", "wallpaper": str(h / "sea.jpg")}, out) == ("aurora", ""))

# -------------------------------------------------------------------------- the sign-in screen's options
check("options: the usual ways when nothing's said", sw.clean_options(None) == {"greet": False, "clock": "centre", "wake": True}
      and sw.clean_options({"greet": "yes", "clock": "middle", "wake": 0}) == {"greet": False, "clock": "centre", "wake": True})
h = Path(tempfile.mkdtemp(prefix="signin-o-"))
sw.write_layout(h, [{"kind": "pc"}])
check("options: changing one keeps the widgets", sw.write_options(h, greet=True, clock="left", nonsense=1) == {"greet": True, "clock": "left", "wake": True}
      and sw.read_layout(h) == [{"kind": "pc", "size": "small", "before": False}], sw.layout_path(h).read_text())
check("options: changing the widgets keeps the ways", sw.write_layout(h, []) == [] and sw.read_options(h)["greet"] is True and sw.layout_path(h).exists())
sw.write_options(h, greet=False, clock="centre")
check("options: no widgets and the usual ways, no file", not sw.layout_path(h).exists())
check("what the screen gets: wake off is a fade", {k: v for k, v in sw.look_of(json.dumps({"wake": False})).items() if k in ("greet", "clock", "wake")} == {"greet": False, "clock": "centre", "wake": "fade"})
got = sw.look_of("", json.dumps({"realm": "bifrost", "dark": "false", "wallpaper": "/home/astrid/Pictures/fjord.JPG"}))
check("…their desktop's realm, appearance and own picture come too", got["realm"] == "bifrost" and got["dark"] is False and got["wallpaper"] == "/home/astrid/Pictures/fjord.JPG", got)
got = [sw.look_of("", json.dumps({"realm": "atlantis", "wallpaper": w})) for w in ("Pictures/x.jpg", "/home/a/notes.txt", "/home/a/live/wallpaper.json", 5)]
check("…a realm it doesn't know is Aurora; only a picture or a made wallpaper, by its full path, is a wallpaper", [g["wallpaper"] for g in got] == ["", "", "/home/a/live/wallpaper.json", ""]
      and got[0]["realm"] == "aurora" and got[0]["dark"] is True, got)
check("a made wallpaper: a realm's scene is that realm, a picture is its file in its folder, a video is nothing",
      sw.made_picture(json.dumps({"base": "scene", "scene": "muspelheim"}), "/w") == ("muspelheim", "")
      and sw.made_picture(json.dumps({"base": "picture", "file": "sky.png"}), "/w") == ("", "/w/sky.png")
      and sw.made_picture(json.dumps({"base": "video", "file": "v.mp4"}), "/w") == ("", "")
      and sw.made_picture(json.dumps({"base": "picture", "file": "../../etc/x.png"}), "/w") == ("", "") and sw.made_picture("{", "/w") == ("", ""))
check("…and Reduce Motion makes it one too", sw.look_of("", json.dumps({"reduceMotion": "true"}))["wake"] == "fade"
      and sw.look_of("", json.dumps({"reduceMotion": "false"}))["wake"] == "full" and sw.look_of("{", "[")["wake"] == "full")

b = Bench(plans={"huginn-greeter": "yes 60", "astrid": "no"})
conf = b.tmp / "etc/huginn/signin.conf.d/10-look.conf"
check("the look: nothing said, each person's own wallpaper", sd.look(b.tmp) == {"realm": "own", "people": "all", "light": False}, sd.look(b.tmp))
conf.write_text("[Look]\nRealm=niflheim\nPeople=Last\nLightByDay=true\n")
check("the look: realm, who's shown, light by day", sd.look(b.tmp) == {"realm": "niflheim", "people": "last", "light": True}, sd.look(b.tmp))
conf.write_text("[Look]\nRealm=atlantis\nPeople=some\nLightByDay=maybe\n")
check("the look: words it doesn't know are the usual", sd.look(b.tmp) == {"realm": "own", "people": "all", "light": False}, sd.look(b.tmp))
sd.people = lambda root=Path("/"), everyone=None: [{"name": "astrid", "full": "Astrid", "face": ""}, {"name": "leif", "full": "Leif", "face": ""}]
b.svc.widgets = lambda name, system: {"widgets": [], "look": {"greet": name == "leif", "clock": "left", "wake": "full", "realm": "bifrost" if name == "leif" else "aurora",
                                                               "dark": True, "wallpaper": "/home/astrid/Pictures/sea.jpg" if name == "astrid" else ""}}
asked = []
b.svc.walls = lambda name, look_, folder, group=-1: (asked.append((name, look_.get("wallpaper"), str(folder))), (look_["realm"], str(folder / "1500.img") if look_.get("wallpaper") else ""))[1]
sd.save_state(b.tmp, user="leif", session="huginn")
b.spin(2, lambda: "started huginn-greeter" in b.log())
c = b.connect()
r = b.ask(c, {"op": "people"})
check("each person's own: their realm, and their picture (copied for the screen), and not where it is in their home",
      r and [(p["look"]["realm"], p["look"]["picture"]) for p in r["people"]] == [("aurora", str(b.svc.run_dir / "walls/1500.img")), ("bifrost", "")]
      and "wallpaper" not in r["people"][0]["look"] and "/home/astrid" not in json.dumps(r) and asked[0][2] == str(b.svc.run_dir / "walls"), (r, asked))
conf.write_text("[Look]\nRealm=niflheim\n")
asked.clear()
r = b.ask(c, {"op": "people"})
check("…and with one realm for everyone, nothing of theirs is copied", r and asked == [] and all("picture" not in p["look"] and "wallpaper" not in p["look"] for p in r["people"]), r)
conf.write_text("")
walls_dir = b.svc.run_dir / "walls"
check("their pictures have a folder of their own", walls_dir.is_dir())
check("everyone shown: both, with their ways, nobody else to type", r and [p["name"] for p in r["people"]] == ["astrid", "leif"] and r["others"] is False
      and r["people"][1]["look"]["greet"] is True and r["last"] == "leif", r)
conf.write_text("[Look]\nPeople=last\n")
r = b.ask(c, {"op": "people"})
check("only the last: just them, and anyone else types", r and [p["name"] for p in r["people"]] == ["leif"] and r["others"] is True and r["last"] == "leif", r)
sd.save_state(b.tmp, user="", session="huginn")
r = b.ask(c, {"op": "people"})
check("only the last, nobody yet: no one listed", r and r["people"] == [] and r["last"] == "", r)
sd.save_state(b.tmp, user="leif", session="huginn")
conf.write_text("[Look]\nPeople=none\n")
r = b.ask(c, {"op": "people"})
check("no one: no names at all, not even the last", r and r["people"] == [] and r["last"] == "" and "leif" not in json.dumps(r), r)
jobs = []
real_spawn = b.svc._spawn
b.svc._spawn = lambda job: (jobs.append(job), real_spawn(job))[1]
b.ask(c, {"op": "signin", "user": "astrid", "password": "x", "session": "huginn", "arrival": "plain"})
b.spin(1.5, lambda: b.svc.checking is None)
b.ask(c, {"op": "signin", "user": "astrid", "password": "x", "session": "huginn", "arrival": "; rm -rf"})
b.spin(1.5, lambda: b.svc.checking is None)
b.ask(c, {"op": "signin", "user": "astrid", "password": "x", "session": "huginn", "arrival": "dock-light"})
b.spin(1.5, lambda: b.svc.checking is None)
check("how the desktop carries on reaches its session (and nothing else does)",
      [j["env"].get("HUGINN_ARRIVAL") for j in jobs if j["class"] == "user"] == ["plain", "dock", "dock-light"], [j.get("env") for j in jobs])
frames = b.svc.run_dir / "frame"
check("the sign-in screen's last pictures: a folder of their own, anyone may read it", frames.is_dir() and oct(frames.stat().st_mode & 0o777) == "0o755")
check("…named to each desktop that follows", all(j["env"].get("HUGINN_ARRIVAL_FRAMES") == str(frames) for j in jobs if j["class"] == "user"))
(frames / "last-DP-1.png").write_bytes(b"old")
b.svc.clear_frames()
check("…and an earlier sign-in's go before the sign-in screen comes back", not list(frames.glob("*.png")))
sd.people = real_people
b.close()

# ------------------------------------------------------------------------------------------- widgets from apps
M = {"id": "com.example.raid", "name": "Raid Night", "app": "Example Studio", "about": "Who's in tonight", "template": "list",
     "sizes": ["small", "wide", "huge"], "size": "wide", "before": True, "accent": "#E8505B"}
m = sw.clean_manifest(M, "system")
check("an app's widget: its declaration, checked", m and m["sizes"] == ["small", "wide"] and m["template"] == "list" and m["accent"] == "#E8505B" and m["before"] is True, m)
check("…odd ids, no name, or not a dict: not a widget", sw.clean_manifest(M | {"id": "../../etc"}) == {} and sw.clean_manifest(M | {"id": "Com.Example"}) == {}
      and sw.clean_manifest(M | {"name": "  "}) == {} and sw.clean_manifest([M]) == {})
check("…odd parts are the plain ones", sw.clean_manifest(M | {"template": "html", "accent": "red; x", "size": "tall"}) | {"where": ""}
      == m | {"template": "status", "accent": "", "size": "small", "where": ""})
apps_home = Path(tempfile.mkdtemp(prefix="signin-a-"))
sysdir = apps_home / "sys"
sysdir.mkdir()
(sysdir / "raid.json").write_text(json.dumps(M))
(sysdir / "broken.json").write_text("{")
(sysdir / "big.json").write_text(json.dumps(M | {"id": "com.example.big", "about": "x" * 20000}))
mine = apps_home / ".local/share/huginn/signin-widgets"
mine.mkdir(parents=True)
(mine / "a.json").write_text(json.dumps(M | {"name": "Not the system's"}))
(mine / "b.json").write_text(json.dumps(M | {"id": "org.me.thing", "name": "Mine"}))
found = sw.app_widgets(apps_home, dirs=(sysdir,))
check("…found where they're installed; a person's own can't take a system id; broken and huge files skipped",
      sorted(found) == ["com.example.raid", "org.me.thing"] and found["com.example.raid"]["name"] == "Raid Night" and found["org.me.thing"]["where"] == "yours", found)
check("…named after their app", sw.display_name(found["com.example.raid"]) == "Example Studio · Raid Night")
rows = sw.clean_layout({"widgets": [{"kind": "app:com.example.raid", "size": "wide", "before": True, "name": "Raid", "template": "list", "accent": "#E8505B"},
                                    {"kind": "app:com.example.raid"}, {"kind": "app:../x"}, {"kind": "app:"}, {"kind": "app:org.me.thing", "template": "<b>", "accent": "javascript:"}]})
check("…in a layout: kept with its name, template and colour; the same twice, or a bad id, isn't",
      [r["kind"] for r in rows] == ["app:com.example.raid", "app:org.me.thing"] and rows[0]["template"] == "list" and rows[1]["template"] == "status" and rows[1]["accent"] == ""
      and rows[1]["name"] == "org.me.thing", rows)
sw.write_layout(apps_home, [{"kind": "app:com.example.raid", "size": "wide", "before": True, "name": "Forged", "template": "status"}], found)
check("…saved with what its declaration says, not what was sent", sw.read_layout(apps_home)[0]["name"] == "Example Studio · Raid Night" and sw.read_layout(apps_home)[0]["template"] == "list",
      sw.read_layout(apps_home))
check("what it says: published by the app, only its own to read", sw.publish("com.example.raid", apps_home, rows=[["20:00", "Molten Core"], ["21:30", "Onyxia"]])
      and (sw.app_data_path(apps_home, "com.example.raid").stat().st_mode & 0o777) == 0o600)
check("…the same again isn't written", not sw.publish("com.example.raid", apps_home, rows=[["20:00", "Molten Core"], ["21:30", "Onyxia"]]))
try:
    sw.publish("../../.bashrc", apps_home, big="x")
    check("…a bad id is refused", False)
except ValueError:
    check("…a bad id is refused", True)
odd = sw.clean_app_data({"big": "x" * 500, "small": ["no"], "state": "evil", "rows": [["a", "b"]] * 9 + [["c"]], "at": True, "html": "<img>"})
check("…cut short and plain: long words, odd types, unknown states and fields", len(odd["big"]) == 60 and odd["small"] == "" and odd["state"] == "" and len(odd["rows"]) == 4
      and odd["at"] == 0 and "html" not in odd, odd)
got = sw.collect(apps_home, ["app:com.example.raid"])
check("…the desktop's snapshot takes it", got.get("app:com.example.raid", {}).get("rows", [[None]])[0] == ["20:00", "Molten Core"], got)
sw.app_data_path(apps_home, "com.example.raid").write_text(json.dumps({"big": "y" * 30000}))
check("…but not an oversized file", sw.collect(apps_home, ["app:com.example.raid"]) == {})
lay = json.dumps({"widgets": [{"kind": "app:com.example.raid", "size": "wide", "before": True, "name": "Raid", "template": "list"},
                              {"kind": "app:org.me.thing", "size": "small", "before": False, "name": "Mine"}]})
snap = json.dumps({"data": {"app:com.example.raid": {"rows": [["20:00", "Molten Core"]], "evil": 1}, "app:org.me.thing": {"big": "secret"}}})
merged = sw.merge(lay, snap)
check("…on the sign-in screen: the allowed one with its words, the private one with its name alone",
      merged[0] == {"kind": "app", "id": "com.example.raid", "name": "Raid", "template": "list", "accent": "", "size": "wide", "private": False,
                    "data": {"big": "", "small": "", "state": "", "rows": [["20:00", "Molten Core"]], "at": 0}}
      and merged[1]["private"] is True and merged[1]["data"] == {} and "secret" not in json.dumps(merged), merged)
real_home = os.environ.get("HOME")
os.environ["HOME"] = str(apps_home)
check("the command: set, clear, and nonsense refused", sw.main(["set", "org.me.thing", "--big", "Done", "--state", "good", "--row", "a", "b"]) == 0
      and json.loads(sw.app_data_path(apps_home, "org.me.thing").read_text())["big"] == "Done"
      and sw.main(["clear", "org.me.thing"]) == 0 and not sw.app_data_path(apps_home, "org.me.thing").exists()
      and sw.main(["set", "BAD ID"]) == 2 and sw.main(["set", "org.me.thing", "--nope"]) == 2 and sw.main([]) == 2)
from types import SimpleNamespace as NS  # noqa: E402
from forge_qml import build_qt as huginn_build  # noqa: E402
import huginn_tempo  # noqa: E402
huginn_build.Builder._tell_signin(NS(_stopped=False, _task={"name": "Build"}, _root=Path("/work/huginn-os")), 2, False)
built = json.loads(sw.app_data_path(apps_home, "huginn.code.build").read_text())
check("Code's Last Build: a failed build says so, with the project and task", built["big"] == "Build failed" and built["state"] == "bad"
      and built["small"] == "huginn-os · Build" and built["at"] > 0, built)
huginn_build.Builder._tell_signin(NS(_stopped=True, _task={"name": "Build"}, _root=Path("/work/x")), 0, False)
check("…a stopped one says nothing new", json.loads(sw.app_data_path(apps_home, "huginn.code.build").read_text())["big"] == "Build failed")
song = NS(_folder=Path("/music/Tempo/Night Drive.tempo"), _p={"tracks": [1, 2, 3]})
huginn_tempo.Tempo._tell_signin(song) if hasattr(huginn_tempo, "Tempo") else None
said = json.loads(sw.app_data_path(apps_home, "huginn.tempo.song").read_text()) if sw.app_data_path(apps_home, "huginn.tempo.song").exists() else {}
check("Tempo's Current Song: the song, and how big it is", said.get("big") == "Night Drive" and "3 tracks" in said.get("small", ""), said)
for f in ("code.build", "tempo.song"):
    m = sw.clean_manifest(json.loads((KIT / f"config/overlay/usr/share/huginn/signin-widgets/huginn.{f}.json").read_text()))
    check(f"the {f} declaration is a widget", m and m["id"] == f"huginn.{f}", m)
os.environ["HOME"] = real_home or "/tmp"

print(f"{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
