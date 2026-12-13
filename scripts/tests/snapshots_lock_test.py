#!/usr/bin/env python3
"""Restore points made, cleared out and gone back to by several programs at once (safety audit F34): each gets a number
of its own, none that's still being made is cleared out, apt's hook makes one and not five, and nobody waits for ever.
Real processes; btrfs, mount and blkid are stand-ins on a throwaway folder, slow enough to overlap. No disk, root or
real restore point is touched.
Usage: snapshots_lock_test.py <kit root>  (not as root)"""
import fcntl
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root")
home = Path(tempfile.mkdtemp(prefix="snapshots-lock-"))
BIN = home / "bin"
BIN.mkdir()
TOP, STATE, LOCK, LOG = home / "top", home / "state.json", home / "lock", home / "btrfs.log"
(BIN / "btrfs").write_text(f'''#!/bin/sh
shift
what=$1; shift
for last; do :; done
echo "$what $last" >> "{LOG}"
case $what in
  snapshot) if [ -e "$last" ]; then echo "ERROR: $last exists" >&2; exit 1; fi
            [ -e "{home}/full" ] && echo "ERROR: No space left" >&2 && exit 1
            sleep 0.15; mkdir "$last" && sleep 0.15 && echo whole > "$last/system" ;;
  delete)   [ -e "$last/system" ] || echo "HALF $last" >> "{LOG}"
            sleep 0.05; rm -r "$last" ;;
esac
''')
for name in ("mount", "umount", "blkid", "findmnt"):
    (BIN / name).write_text("#!/bin/sh\nexit 0\n")
for f in BIN.iterdir():
    f.chmod(0o755)
os.environ.update(HOME=str(home), PATH=f"{BIN}:{os.environ['PATH']}")
os.environ.pop("HUGINN_INSTALLING", None)
HEAD = f"""
import contextlib, json, os, sys, time
from pathlib import Path
sys.path.insert(0, {str(KIT / 'apps')!r})
import huginn_snapshots as snap
snap.STATE, snap.LOCK = Path({str(STATE)!r}), Path({str(LOCK)!r})
snap.system_device = lambda: "/dev/pretend"
snap.separate_boot = lambda: False
snap.write_menu = lambda points=None: None
@contextlib.contextmanager
def top_level(dev):
    yield Path({str(TOP)!r})
snap.top_level = top_level
def create(reason="", **kw): return snap.create(reason, "/dev/pretend", state=snap.STATE, kernel="7.0", **kw)
"""
passed = failed = 0


def ok(what, cond, extra=""):
    global passed, failed
    passed, failed = (passed + 1, failed) if cond else (passed, failed + 1)
    print("ok  " if cond else "FAIL", what, "" if cond else str(extra)[:700], flush=True)


def fresh():
    shutil.rmtree(TOP, ignore_errors=True)
    (TOP / "@").mkdir(parents=True)
    STATE.unlink(missing_ok=True)
    LOG.write_text("")


def programs(*codes, timeout=60):
    """Each in a program of its own, started at the same moment: [(exit code, what it printed, its errors)]."""
    at = time.time() + 1.0
    ps = [subprocess.Popen([sys.executable, "-c", f"{HEAD}\nwhile time.time() < {at}: pass\n{c}"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
          for c in codes]
    out = [p.communicate(timeout=timeout) for p in ps]
    return [(p.returncode, o, e) for p, (o, e) in zip(ps, out)]


def points():
    return {int(d.name): d for d in (TOP / "@snapshots").iterdir()}


def whole():
    return all((d / "snapshot/system").exists() and json.loads((d / "info.json").read_text())["n"] == n for n, d in points().items())


# 1. five at the same moment
fresh()
got = programs(*(f"print(create('by program {i}', mine=True)['n'])" for i in range(5)))
ok("five made at the same moment: each has a number of its own", sorted(o.strip() for _, o, _ in got) == list("12345"), got)
ok("…all whole, each with its own details", sorted(points()) == [1, 2, 3, 4, 5] and whole())
ok("…and the list for Settings has all five", sorted(p["n"] for p in json.loads(STATE.read_text())["points"]) == [1, 2, 3, 4, 5])

# 2. while others are cleared out
fresh()
got = programs(*(f"for n in range(3): create('automatic {i}')" for i in range(4)))
ok("twelve made by four programs, with the clear-out running: none fails", all(c == 0 for c, _, _ in got), [e[-300:] for c, _, e in got if c])
ok("…the newest six stay, whole", sorted(points()) == [7, 8, 9, 10, 11, 12] and whole(), sorted(points()))
ok("…and nothing half made was cleared out", "HALF" not in LOG.read_text(), LOG.read_text())

# 3. apt's hook and Settings together
fresh()
got = programs("snap.auto()", "snap.auto()", "snap.auto()")
ok("the hook run three times at once makes one restore point", all(c == 0 for c, _, _ in got) and sorted(points()) == [1], (got, sorted(points())))
fresh()
got = programs("create('Made by you', mine=True)", "time.sleep(0.1); snap.auto()")
ok("the hook waits for the one Settings is making, and needs no second", all(c == 0 for c, _, _ in got) and sorted(points()) == [1] and whole(), got)
fresh()
programs("[create(str(n), mine=True) for n in range(3)]")
got = programs("snap.forget(2, '/dev/pretend', snap.STATE)", "create('more', mine=True)", "snap.undo(1, '/dev/pretend', state=snap.STATE)", "snap.tidy('/dev/pretend', snap.STATE)")
ok("removing one, making one, going back and tidying, all at once: everyone gets there", all(c == 0 for c, _, _ in got) and sorted(points()) == [1, 3, 4] and whole(), got)
listed = json.loads(STATE.read_text())
left = sorted(p.name for p in TOP.iterdir() if p.name.startswith("@before"))
ok("…and the list says what's there", sorted(p["n"] for p in listed["points"]) == [1, 3, 4] and sorted(listed["leftovers"]) == left, (listed, left))

# 4. nobody waits for ever
fresh()
with open(str(LOCK) + ".lock", "a") as held:
    fcntl.flock(held, fcntl.LOCK_EX)
    began = time.monotonic()
    got = programs("snap.os.geteuid = lambda: 0; snap.AUTO_WAIT = 0.5; sys.exit(snap.main(['auto']))",
                   "snap.os.geteuid = lambda: 0; snap.one_at_a_time.__wrapped__.__defaults__ = (0.5,); sys.exit(snap.main(['create', 'x']))")
    took = time.monotonic() - began
ok("held for too long: apt goes on without one, with a word about it", got[0][0] == 0 and "still being made" in got[0][2] and took < 20, got[0])
ok("…and Settings is told why", got[1][0] == 1 and "still being made" in json.loads(got[1][1])["error"], got[1])
ok("…with nothing made", not (TOP / "@snapshots").exists())

# 5. killed while it has the lock, with the program it ran still going
p = subprocess.Popen([sys.executable, "-c", HEAD + "\nprint('in', flush=True)\nwith snap.one_at_a_time():\n    import subprocess; subprocess.run(['sleep', '20'])"],
                     stdout=subprocess.PIPE, text=True, start_new_session=True)
p.stdout.readline()
time.sleep(0.5)
p.kill()
p.wait()
began = time.monotonic()
got = programs("create('after')", timeout=30)
ok("killed while holding it: the next one doesn't wait, though what it had started still runs", got[0][0] == 0 and time.monotonic() - began < 10 and whole(), got)
os.killpg(p.pid, 9)

# 6. one that can't be made
fresh()
(home / "full").touch()
got = programs("create('no room')")
(home / "full").unlink()
ok("one that can't be made says so and leaves no number behind", got[0][0] != 0 and "No space left" in got[0][2] and not points(), got)
got = programs("print(create('room again')['n'])")
ok("…and the next one gets it", got[0][1].strip() == "1" and whole(), got)
got = programs(f"snap.LOCK = Path('/proc/nowhere/lock'); print(create('no locks here')['n'])")
ok("where nothing can be locked, it's made all the same", got[0][1].strip() == "2", got)

shutil.rmtree(home, ignore_errors=True)
print(f"snapshots_lock: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
