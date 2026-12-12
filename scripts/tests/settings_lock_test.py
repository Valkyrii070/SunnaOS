"""Settings changed at nearly the same time by different programs (audit F18): every change stays. The shell's
settings.json, the dock's stacks.json and Today's today.json, written by real processes at once; huginn_store's
locked, update_json and Later, which they go through; and what Huginn sync does with the settings.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/settings_lock_test.py .
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")
sys.path[:0] = [str(ROOT / "apps"), str(ROOT / "shell")]
PRELUDE = f"""
import json, os, sys, time
from pathlib import Path
sys.path[:0] = [{str(ROOT / 'apps')!r}, {str(ROOT / 'shell')!r}]
from PySide6.QtGui import QGuiApplication
app = QGuiApplication([])
import huginn_shell as hs, huginn_store
CONF = Path(os.environ["XDG_CONFIG_HOME"]) / "huginn-shell"
def settings():
    return hs.Settings(CONF / "settings.json", ["aurora", "bifrost"])
def ready():
    print("ready", flush=True); sys.stdin.readline()
"""
tmp = Path(tempfile.mkdtemp(prefix="settings-lock-"))
ok = fail = 0


def check(what, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
        print("ok  ", what)
    else:
        fail += 1
        print("FAIL", what, extra)


def home(name):
    h = tmp / name
    (h / "c/huginn-shell").mkdir(parents=True)
    (h / "Downloads").mkdir()
    return h


def env(h):
    return {**os.environ, "HOME": str(h), "XDG_CONFIG_HOME": str(h / "c"), "XDG_DATA_HOME": str(h / "d"),
            "XDG_RUNTIME_DIR": str(h), "QT_QPA_PLATFORM": "offscreen"}


def together(h, bodies):
    """Each body in a process of its own; all have started, and read the files, before any carries on from ready()."""
    ps = [subprocess.Popen([sys.executable, "-c", PRELUDE + b], env=env(h), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for b in bodies]
    for p in ps:
        line = p.stdout.readline()
        if line != "ready\n":
            sys.exit("a process didn't start: " + line + p.stderr.read())
    for p in ps:
        p.stdin.write("go\n")
        p.stdin.flush()
    out = [p.communicate(timeout=90) for p in ps]
    return [p.returncode for p in ps], out


# ---- many programs, one setting each, all from the same old file
h = home("many")
f = h / "c/huginn-shell/settings.json"
f.write_text(json.dumps({"dark": "true", "fromTheFuture": "kept"}))
KEYS = ["clock24", "barDate", "batteryPercent", "barEverywhere", "dockMakeRoom", "dockDots", "contrast", "keySheet"]
flip = {k: ("false" if k in ("clock24", "barDate", "barEverywhere", "dockMakeRoom", "dockDots", "keySheet") else "true") for k in KEYS}
codes, out = together(h, [f"s = settings(); ready()\ns.set({k!r}, {v!r})\n" for k, v in flip.items()])
now = json.loads(f.read_text())
check("eight programs each change a setting at once, and close: all eight are there", codes == [0] * 8 and {k: now.get(k) for k in KEYS} == flip, (codes, now, out))
check("…what was in the file and nobody changed is there too, even what this version doesn't know", now.get("dark") == "true" and now.get("fromTheFuture") == "kept", now)
check("…only what was changed was written", set(now) == set(KEYS) | {"dark", "fromTheFuture"}, sorted(now))

# ---- one that read the file long ago doesn't put its old values back
codes, out = together(h, ["s = settings(); ready()\ntime.sleep(1); s.set('realm', 'bifrost')\n", "s = settings(); ready()\ns.set('dark', 'false')\n"])
now = json.loads(f.read_text())
check("a program with an old copy saves its own setting only", now.get("dark") == "false" and now.get("realm") == "bifrost", now)

# ---- the same again many times, by the shell, Settings, Today, the dock and sync together
h = home("mixed")
conf = h / "c/huginn-shell"
(conf / "settings.json").write_text("{}")
folders = []
for n in range(12):
    (h / f"folder{n}").mkdir()
    folders.append(str(h / f"folder{n}"))
bodies = [
    "s = settings(); ready()\nfor n in range(40): s.set('dockSize', ('36', '40', '44', '52')[n % 4]); time.sleep(.005)\ns.set('dockSize', '60')\n",
    "s = settings(); ready()\nfor n in range(40): s.set('menuStyle', ('row', 'inline')[n % 2]); time.sleep(.005)\ns.set('menuStyle', 'dropdown')\n",
    "import huginn_sync as sy\nl = sy.Local(Path('n'), Path('r'), CONF / 'settings.json', 'x'); ready()\n"
    "for n in range(60): l.apply_settings({str(n): {'k': f'synced{n}', 'v': str(n)}})\n",
    f"import huginn_stacks as st\ns = st.Stacks(False); ready()\nfor x in {folders!r}: s.addFolder(x); time.sleep(.01)\n",
    "import huginn_deskprefs as dp\nd = dp.DeskPrefs(); ready()\nfor n in range(30): d.setStack('sort', ('name', 'kind')[n % 2]); d.setIsland('month', n % 2 == 0); time.sleep(.005)\nd.setClock('Paris', True)\n",
    "import huginn_today as t\nd = t.Today(False); ready()\nfor n in range(30): d.setIsland('weather', n % 2 == 0); time.sleep(.005)\n",
]
codes, out = together(h, bodies)
now, stacks, today = (json.loads((conf / n).read_text()) for n in ("settings.json", "stacks.json", "today.json"))
check("the shell, Settings and sync on settings.json: nothing lost", codes == [0] * 6 and now.get("dockSize") == "60" and now.get("menuStyle") == "dropdown"
      and all(now.get(f"synced{n}") == str(n) for n in range(60)), (codes, now, out))
check("the dock and Settings on stacks.json: every folder, and the order Settings chose", stacks.get("folders") == [str(h / "Downloads"), *folders] and stacks.get("sort") == "kind", stacks)
check("Today and Settings on today.json: each one's choice", today["islands"]["month"] is False and today["islands"]["weather"] is False
      and today["clocks"] == ["Reykjavík", "New York", "Tokyo", "Paris"], today)
check("…and the islands nobody touched are written, as an older version needs", today["islands"].get("agenda") is True and today["islands"].get("clocks") is True, today)

# ---- a lock somebody doesn't let go of: the window carries on, and the change arrives when it's free
h = home("held")
f = h / "c/huginn-shell/settings.json"
f.write_text(json.dumps({"dark": "true", "clock24": "true"}))
codes, out = together(h, [
    "ready()\nwith huginn_store.locked(CONF / 'settings.json'):\n    data = json.loads((CONF / 'settings.json').read_text()); time.sleep(2)\n    data['barDate'] = 'false'; huginn_store.write_json(CONF / 'settings.json', data)\n",
    """s = settings(); heard = []; ready()
time.sleep(.5)
t = time.monotonic(); s.set('dark', 'false'); took = time.monotonic() - t
from PySide6.QtCore import QCoreApplication
(CONF / 'something-else').write_text('x')          # the folder is watched: the file is read again, still without the change
s.changed.connect(lambda: heard.append((s.dark, s.barDate)))
worst, last, end = 0, time.monotonic(), time.monotonic() + 3
while time.monotonic() < end:
    QCoreApplication.processEvents(); n = time.monotonic(); worst = max(worst, n - last); last = n; time.sleep(.002)
print(json.dumps([took, worst, s.dark, s.barDate, heard]))
"""])
took, worst, dark, bar, heard = json.loads(out[1][0].strip().splitlines()[-1])
now = json.loads(f.read_text())
check("a setting changed while another program holds the lock for 2 s: the window waits for nothing", took < 0.1 and worst < 0.5, (took, worst))
check("…the switch never flips back meanwhile, and the other program's change shows", not dark and not bar and all(not d for d, _ in heard) and len(heard) == 1, heard)
check("…and both are in the file", now == {"dark": "false", "clock24": "true", "barDate": "false"}, now)

# ---- nothing changed, nothing written
import huginn_store as store  # noqa: E402

f = tmp / "same.json"
store.write_json(f, {"a": 1, "b": [1, 2]})
was = (f.stat().st_mtime_ns, f.stat().st_ino)
store.update_json(f, lambda d: d.update(a=1))
check("a change that changes nothing doesn't write the file (nobody reloads)", (f.stat().st_mtime_ns, f.stat().st_ino) == was)
store.update_json(f, lambda d: d.update(a=True))
check("…though 1 isn't true", f.read_text() == '{"a": true, "b": [1, 2]}', f.read_text())
check("no file yet and nothing to say: none is made", store.update_json(tmp / "none.json", lambda d: None) == {} and not (tmp / "none.json").exists())
check("a change may return the new contents, and a list", store.update_json(tmp / "list.json", lambda d: d + [1], kind=list) == [1] and json.loads((tmp / "list.json").read_text()) == [1])

# ---- damaged
f.write_text("{ half a")
try:
    store.update_json(f, lambda d: d.update(x=1))
    raised = False
except store.Damaged as err:
    raised = bool(err.kept) and Path(err.kept).read_text() == "{ half a"
check("a damaged file is kept aside, and said", raised)
h = home("damaged")
f = h / "c/huginn-shell/settings.json"
f.write_text(json.dumps({"dark": "false", "realm": "bifrost", "fromTheFuture": "kept"}))
codes, out = together(h, ["s = settings(); (CONF / 'settings.json').write_text('{ half a'); ready()\ns.set('clock24', 'false')\n"])
now = json.loads(f.read_text())
check("settings.json damaged while a program runs: what it knew is put back, with the change", now == {"dark": "false", "realm": "bifrost", "fromTheFuture": "kept", "clock24": "false"}, now)
check("…and the damaged file is kept", [p.read_text() for p in f.parent.glob("settings.json.damaged-*")] == ["{ half a"])

# ---- places without locks, waiting, failing
real = __import__("fcntl").flock
import fcntl  # noqa: E402


def no_locks(fd, how):
    raise OSError(95, "Operation not supported")


fcntl.flock = no_locks
store.update_json(tmp / "share.json", lambda d: d.update(x=1), wait=1)
store.update_json(tmp / "share.json", lambda d: d.update(y=1))
fcntl.flock = real
check("a network share without locks: saved all the same", json.loads((tmp / "share.json").read_text()) == {"x": 1, "y": 1})
with store.locked(tmp / "a.json"):
    t = time.monotonic()
    try:
        store.update_json(tmp / "a.json", lambda d: d.update(x=1), wait=0.2)
        busy = False
    except store.Busy:
        busy = 0.15 < time.monotonic() - t < 2
check("waiting for a lock has an end when asked, and nothing is written", busy and not (tmp / "a.json").exists())
full, said = tmp / "full", []
full.mkdir()
later = store.Later(full / "x.json", failed=said.append)
os.chmod(full, 0o500)
later.change(lambda d: d.update(x=1))
first = later.settle()
shown = later.read()
os.chmod(full, 0o700)
later.change(lambda d: d.update(y=2))
check("a change that can't be written is said, still shown, and written with the next", not first and len(said) == 1 and shown == {"x": 1}
      and later.settle() and json.loads((full / "x.json").read_text()) == {"x": 1, "y": 2}, (first, said, shown))
check("threads changing one file through one Later", [t.start() or t for t in [threading.Thread(target=lambda n=n: later.change(lambda d: d.update({str(n): n}))) for n in range(50)]] != []
      and not time.sleep(0.3) and later.settle() and len(json.loads((full / "x.json").read_text())) == 52)

# ---- Huginn sync and a settings file that was lost
import huginn_sync as sy  # noqa: E402


class Keeper:
    secret = b"\x07" * 32

    def __init__(self, folder):
        self.folder = folder

    def ask(self):
        return "key", self.secret

    def read_file(self):
        return None, False


def computer(name):
    h = tmp / ("pc-" + name)
    (h / "browser").mkdir(parents=True)
    (h / "browser/config.json").write_text(json.dumps({"folder": str(tmp / "meet")}))
    s = sy.Sync(h / "own", h / "browser", sy.Local(h / "notes", h / "data/reminders.json", h / "settings.json", name), Keeper(h / "browser"))
    s._save_config()
    return s


a, b = computer("a"), computer("b")
a.local.settings.write_text(json.dumps({"dark": "false", "realm": "bifrost", "uiScale": "2"}))
for s in (a, b):
    s.run()
check("settings go over", json.loads(b.local.settings.read_text()) == {"dark": "false", "realm": "bifrost"}, b.local.settings.read_text())
was = b.local.settings.stat().st_mtime_ns
b.run()
check("another round with nothing new doesn't write the settings", b.local.settings.stat().st_mtime_ns == was)
a.local.settings.write_text("{ half a")
for s in (a, b, a):
    s.run()
check("a damaged settings file isn't every setting deleted: the other computer keeps them, and they come back here",
      json.loads(b.local.settings.read_text()) == json.loads(a.local.settings.read_text()) == {"dark": "false", "realm": "bifrost"}
      and len(list(a.local.settings.parent.glob("settings.json.damaged-*"))) == 1, (a.local.settings.read_text(), b.local.settings.read_text()))
a.local.settings.unlink()
store.update_json(a.local.settings, lambda d: d.update(dark="true"))
for s in (a, b):
    s.run()
check("…nor is a lost one, and a change made since counts", json.loads(b.local.settings.read_text()) == json.loads(a.local.settings.read_text()) == {"dark": "true", "realm": "bifrost"},
      (a.local.settings.read_text(), b.local.settings.read_text()))

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
