#!/usr/bin/env python3
"""The desktop is on the account's own message bus, where the sign-in opened the keyring (backlog item 88), and:
  * a bus that isn't there, is dead or never answers doesn't keep anyone from signing in (a bus of its own, as before);
  * what the desktop started on that bus ends with the desktop, and what isn't its own is left alone.
Runs the real huginn-desktop-session with a real message bus, and stand-ins for the compositor, systemctl and
dbus-run-session. Needs dbus-daemon, busctl and python3-gi. Not covered: systemd, portals and PAM (checked in a VM).
Usage: session_bus_test.py <kit root>   (not as root)"""
import os, re, shutil, signal, socket, subprocess, sys, tempfile, time
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("not as root")
KIT = Path(sys.argv[1] if len(sys.argv) > 1 else "/src").resolve()
LIBEXEC = KIT / "config/overlay/usr/libexec"
DESKTOP = LIBEXEC / "huginn-desktop-session"
passed = failed = 0


def ok(what, cond, extra=""):
    global passed, failed
    passed, failed = (passed + 1, failed) if cond else (passed, failed + 1)
    print("ok  " if cond else "FAIL", what, "" if cond else str(extra)[:600], flush=True)


def wait(cond, most=10.0):
    end = time.monotonic() + most
    while not cond() and time.monotonic() < end:
        time.sleep(0.05)
    return cond()


def alive(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


home = Path(tempfile.mkdtemp(prefix="session-bus-"))
stubs, run = home / "bin", home / "run"
stubs.mkdir()
run.mkdir(mode=0o700)
CLIENT = """import sys
from gi.repository import Gio, GLib
bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
if len(sys.argv) > 2:
    Gio.bus_own_name_on_connection(bus, sys.argv[2], 0, None, None)
    bus.call_sync("org.freedesktop.DBus", "/", "org.freedesktop.DBus", "GetId", None, None, 0, -1, None)
import os
open(sys.argv[1], "w").write(str(os.getpid()))
GLib.MainLoop().run()
"""
(home / "client.py").write_text(CLIENT)


def stub(name, body):
    (stubs / name).write_text("#!/bin/sh\n" + body)
    (stubs / name).chmod(0o755)


# the compositor: notes its bus, starts what $T/starts says, and leaves when told
stub("huginn-compositor", """echo "bus=$DBUS_SESSION_BUS_ADDRESS args=$*" >> "$T/compositor"
trap 'echo told >> "$T/compositor"; exit 0' TERM
[ -x "$T/starts" ] && "$T/starts"
while [ ! -e "$T/leave" ]; do sleep 0.05; done
exit 7
""")
stub("dbus-run-session", 'echo "$*" >> "$T/private"\n')
stub("systemctl", 'echo "$*" >> "$T/systemctl"\ncase "$*" in *ConsistsOf*) echo "one.service two.service" ;; esac\n')
# (where a program runs: a sign-in's scope, whatever runs this test; or one of systemd's services, if $T/services names it)
stub("cat", """case "$1" in /proc/*/cgroup)
    pid=${1#/proc/}; pid=${pid%/cgroup}
    if grep -qx "$pid" "$T/services" 2>/dev/null; then echo 0::/user.slice/user@1000.service/app.slice/theirs.service
    else echo 0::/user.slice/user-1000.slice/session-3.scope; fi ;;
*) exec /usr/bin/cat "$@" ;; esac
""")
base = {k: v for k, v in os.environ.items() if k not in ("HUGINN_SESSION_ENV", "DBUS_SESSION_BUS_ADDRESS", "WAYLAND_DISPLAY", "DISPLAY")}
base.update(HOME=str(home), T=str(home), PATH=f"{stubs}:{os.environ['PATH']}", XDG_RUNTIME_DIR=str(run), XDG_CONFIG_HOME=str(home / "config"))
started = []


def fresh():
    for name in ("compositor", "private", "systemctl", "starts", "leave", "services"):
        (home / name).unlink(missing_ok=True)


def desktop(**env):
    p = subprocess.Popen(["sh", str(DESKTOP)], env={**base, **env}, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, start_new_session=True)
    started.append(p.pid)
    return p


def text(name):
    return (home / name).read_text() if (home / name).exists() else ""


def client(name, *more, **env):
    """A program on the account's bus; its pid."""
    note = home / name
    note.unlink(missing_ok=True)
    p = subprocess.Popen([sys.executable, str(home / "client.py"), str(note), *more],
                         env={**base, "DBUS_SESSION_BUS_ADDRESS": f"unix:path={run}/bus", **env}, stderr=subprocess.DEVNULL)
    started.append(p.pid)
    ok(f"({name} is on the bus)", wait(lambda: note.exists() and note.read_text()), p.poll())
    return p


def falls_back(what, quick, **env):
    fresh()
    t = time.monotonic()
    p = desktop(**env)
    err = p.communicate(timeout=60)[1]
    took = time.monotonic() - t
    ok(f"{what}: the desktop starts all the same, on a bus of its own", text("private").strip() == "-- huginn-compositor -- /usr/libexec/huginn-session-apps", (text("private"), err))
    ok("…and the log says so", "doesn't answer" in err, err)
    ok(f"…within {quick} s", took < quick, took)


try:
    # ------------------------------------------------------------------------------------------- never locked out
    falls_back("no bus", 5)
    falls_back("no runtime folder", 5, XDG_RUNTIME_DIR="")
    dead = socket.socket(socket.AF_UNIX)
    dead.bind(str(run / "bus"))
    dead.close()
    falls_back("a dead socket, nobody behind it", 8)
    (run / "bus").unlink()
    silent = socket.socket(socket.AF_UNIX)
    silent.bind(str(run / "bus"))
    silent.listen(8)
    falls_back("a socket that takes calls and never answers", 12)
    silent.close()
    (run / "bus").unlink()

    # --------------------------------------------------------------------------------------------- the account's bus
    # (the plain configuration, with nothing this computer's services could be started from)
    (home / "bus.conf").write_text('<busconfig><type>session</type><listen>unix:path=%s/bus</listen><auth>EXTERNAL</auth><policy context="default">'
                                   '<allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/><allow own="*"/></policy></busconfig>' % run)
    bus = subprocess.Popen(["dbus-daemon", f"--config-file={home}/bus.conf", "--nofork", "--nopidfile"])
    started.append(bus.pid)
    ok("(a bus is up)", wait(lambda: (run / "bus").exists()))
    falls_back("a bus without the service manager behind it", 8)
    manager = client("manager", "org.freedesktop.systemd1")
    falls_back("started by hand inside a desktop that's there", 5, HUGINN_SESSION_ENV="X")

    fresh()
    theirs = client("theirs")                                         # SSH's or a text console's: not the desktop's
    stale = client("stale", HUGINN_SESSION_ENV="X")                   # left by a desktop that was cut short
    service = client("service", HUGINN_SESSION_ENV="X")               # systemd's own, started while a desktop was there
    (home / "services").write_text(f"{service.pid}\n")
    apps = home / "huginn-session-apps"                               # the session's script: would start things again
    apps.write_text(f"#!/bin/sh\necho $$ > {home}/apps-pid\nwhile :; do sleep 0.2; done\n")
    apps.chmod(0o755)
    (home / "starts").write_text(f"#!/bin/sh\n{sys.executable} {home}/client.py {home}/ours &\nsetsid {apps} --services &\nsleep 600 &\necho $! > {home}/tmux\n")
    (home / "starts").chmod(0o755)
    for old in ("ours", "apps-pid", "tmux"):
        (home / old).unlink(missing_ok=True)
    p = desktop()
    ok("a bus that answers: the desktop is on it", wait(lambda: "bus=" in text("compositor")) and f"bus=unix:path={run}/bus " in text("compositor")
       and "args=-- /usr/libexec/huginn-session-apps" in text("compositor") and not text("private"), (text("compositor"), text("private")))
    ok("what a desktop cut short left on the bus is gone before this one starts", stale.poll() is not None)
    ok("…another sign-in's programs stay", theirs.poll() is None)
    ok("(the desktop's own programs are running)", wait(lambda: all(text(n).strip() for n in ("ours", "apps-pid", "tmux"))))
    ours, script, tmux = (int(text(n)) for n in ("ours", "apps-pid", "tmux"))
    started += [ours, script, tmux]
    (home / "leave").touch()
    code = p.wait(30)
    ok("signing out: what the desktop started on the bus ends", not alive(ours))
    ok("…and the session's script, so nothing is started again", not alive(script))
    ok("…what isn't on the bus carries on, as it did (tmux, a server)", alive(tmux))
    ok("…so do another sign-in's programs and systemd's services", theirs.poll() is None and service.poll() is None and manager.poll() is None)
    calls = text("systemctl")
    ok("…the desktop's services under systemd (portals…) are stopped", "--user stop one.service two.service" in calls, calls)
    names = re.search(r'HUGINN_SESSION_ENV="([^"]*)"', DESKTOP.read_text()).group(1).replace("\\\n", "").split()
    ok("…and systemd forgets its screen", calls.strip().splitlines()[-1].split()[2:] == names and "WAYLAND_DISPLAY" in names and "HUGINN_SESSION_ENV" in names, calls)
    ok("…the compositor's own code comes back", code == 7, code)

    # told to end (the computer shutting down, the sign-in service stopping): the whole group hears it, as from huginn-signind
    fresh()
    (home / "ours").unlink()
    (home / "starts").write_text(f"#!/bin/sh\n{sys.executable} {home}/client.py {home}/ours &\n")
    (home / "starts").chmod(0o755)
    p = desktop()
    wait(lambda: text("ours"))
    started.append(int(text("ours")))
    n = len(text("systemctl").splitlines())
    os.killpg(p.pid, signal.SIGTERM)
    p.wait(30)
    ok("told to end: the compositor hears it, and it still clears up", "told" in text("compositor") and len(text("systemctl").splitlines()) > n
       and not alive(int(text("ours"))), (text("compositor"), text("systemctl")))

    # ------------------------------------------------------------------------------------------- handing it over
    stub("dbus-update-activation-environment", 'echo "$*" > "$T/handed"; kill -9 $PPID\n')
    subprocess.run(["sh", str(LIBEXEC / "huginn-session-apps"), "--services"], env={**base, "HUGINN_SESSION_ENV": " ".join(names)}, capture_output=True, timeout=20)
    ok("the session hands the same names to the bus and systemd", text("handed").split() == ["--systemd", *names], text("handed"))
    exported = set(re.findall(r"\b([A-Z][A-Z0-9_]+)=", "\n".join(line for line in DESKTOP.read_text().splitlines() if line.lstrip().startswith("export "))))
    ok("…everything huginn-desktop-session sets", exported - {"DBUS_SESSION_BUS_ADDRESS"} <= set(names), exported - set(names))
    ok("the keyring is opened by the sign-in's PAM", "pam_gnome_keyring.so auto_start" in (KIT / "config/overlay/etc/pam.d/huginn-signin").read_text())
finally:
    for pid in started:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    shutil.rmtree(home, ignore_errors=True)

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
