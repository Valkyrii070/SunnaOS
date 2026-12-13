#!/usr/bin/env python3
"""Tempo's plugins in a process of their own: an effect and an instrument sound the same as inside Tempo, a host
killed between plays is started again (the effect with it, knobs and all), a plugin that crashes or hangs while
playing is turned off (its sound passes through), kept out of the list and the songs, said once, and let back in when
plugins change; the other plugins carry on in a new host; the host goes when Tempo does.
Usage: tempo_plugin_host_test.py <kit root>   (QT_QPA_PLATFORM=offscreen; not as root)"""
import json
import os
import signal
import sys
import tempfile
import time
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root: this test writes and removes files")
home = tempfile.mkdtemp(prefix="tempohost-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/data", XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache",
                  QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"))
os.environ.pop("HUGINN_TEMPO_LV2_INPROC", None)
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
import numpy as np  # noqa: E402
import huginn_tempo_lv2 as lv2  # noqa: E402

passed = failed = 0


def ok(what, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok  ", what)
    else:
        failed += 1
        print("FAIL", what, extra, flush=True)


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:                                              # (a zombie isn't running)
        return Path(f"/proc/{pid}/stat").read_text().split(")")[-1].split()[0] != "Z"
    except OSError:
        return False


# ================================================================ the wire, without plugins
ok("the host is asked one request at a time, and has a time to answer by", lv2.RUN_WAIT <= 30 and lv2.NOTES_WAIT <= 600)
src = (KIT / "apps" / "huginn_tempo_lv2.py").read_text()
ok("the host runs isolated from the folder it's started in (-I)", '"-I", str(Path(__file__).resolve()), "--host"' in src)
ok("anything a plugin prints can't break the answers (standard output moved aside)", "os.dup2(2, 1)" in src)

if lv2.lilv is None:
    print("(lilv isn't installed here: the rest needs plugins)")
    print(f"\n{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)

cat = lv2.catalogue()
fx = [d for d in cat if d["kind"] == "effect"]
ins = [d for d in cat if d["kind"] == "instrument"]
if not fx:
    print("(no LV2 effects installed here: the rest needs one)")
    print(f"\n{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)

prefer = ("CompensationDelay", "Equalizer", "eq", "delay", "gain", "amp")
uri = next((d["uri"] for p in prefer for d in fx if p.lower() in d["uri"].lower()), fx[0]["uri"])
others = [d["uri"] for d in fx if d["uri"] != uri]
x = (np.random.default_rng(1).standard_normal((10000, 2)) * 0.1).astype(np.float32)

# ================================================================ the same sound
loc = lv2.LocalEffect(uri, {})
want = loc.run(x.copy())
loc.close()
e = lv2.Effect(uri, {})
got = e.run(x.copy())
ok("an effect plays in a host process, not Tempo's own", hasattr(e, "box") and e.box.proc is not None and e.box.proc.pid != os.getpid())
ok("…and sounds as it would inside Tempo", not e.missing and np.allclose(want, got, atol=1e-6), uri)
ok("…its knobs read from the host", isinstance(e.defaults, dict) and e.defaults == lv2.LocalEffect(uri, {}).defaults)
if ins:
    iu = ins[0]["uri"]
    a = lv2._render_notes_local(iu, {}, [[0, 0.2, 60, 100]], 0.3, tail=0.2)
    b = lv2.render_notes(iu, {}, [[0, 0.2, 60, 100]], 0.3, tail=0.2)
    ok("an instrument plays its notes in a host, and sounds the same", a.shape == b.shape and np.allclose(a, b, atol=1e-4), iu)

told = []
lv2.on_crash = told.append

# ================================================================ a host gone between plays
old = e.box.proc.pid
os.kill(old, signal.SIGKILL)
time.sleep(0.3)
again = e.run(x.copy())
ok("a host killed between plays: started again, and the effect in it", not e.missing and e.box.proc.pid != old and np.allclose(want, again, atol=1e-6))
ok("…and no plugin is blamed for it", told == [] and uri not in lv2._broken(), told)
if e.defaults:
    key = next(iter(e.defaults))
    os.kill(e.box.proc.pid, signal.SIGKILL)
    time.sleep(0.3)
    e.set({key: e.defaults[key]})
    ok("knobs turned after a host went: the effect starts again with them", not e.missing and e.p == {key: e.defaults[key]} and told == [])

# ================================================================ a plugin that crashes while playing
orig = lv2._Box.call


def crashing(self, kind, ident, body, uri_="", wait=lv2.RUN_WAIT):
    if kind == lv2.RUN and uri_ == uri:
        self._ensure()
        self.proc.send_signal(signal.SIGSEGV)
    return orig(self, kind, ident, body, uri_, wait)


lv2._Box.call = crashing
quiet = e.run(x.copy())
lv2._Box.call = orig
ok("a plugin that crashes while playing: its sound passes through untouched", np.array_equal(quiet, x))
ok("…it's turned off", e.missing and e.crashed)
ok("…Tempo is told which plugin it was, once", told == [uri], told)
ok("…it's kept out from then on (not started again, even from a song)", uri in lv2.crashed() and lv2.Effect(uri, {}).missing)
ok("…and left out of the list", uri not in {d["uri"] for d in lv2.catalogue()})
ok("…a song asking for it as an instrument hears silence, not a crash", not np.any(lv2.render_notes(uri, {}, [[0, 0.1, 60, 100]], 0.2)))
cache = lv2.CACHE / "plugins.json"
saved = json.loads(cache.read_text())
saved["stamp"] = "something else"
cache.write_text(json.dumps(saved))
ok("plugins installed, updated or removed: the one that crashed gets another chance", uri in {d["uri"] for d in lv2.catalogue()} and lv2.crashed() == [])
lv2.forgive(uri)

# ================================================================ a plugin that hangs
if others:
    lv2.RUN_WAIT = 2.0
    stuck_fx, other = lv2.Effect(uri, {}), lv2.Effect(others[0], {})
    stuck_fx.box = other.box                                  # (both in the same host)
    stuck_fx.gen = -1
    stuck_fx.run(x[:1024].copy())

    def hanging(self, kind, ident, body, uri_="", wait=lv2.RUN_WAIT):
        if kind == lv2.RUN and uri_ == uri:
            self._ensure()
            os.kill(self.proc.pid, signal.SIGSTOP)
        return orig(self, kind, ident, body, uri_, wait)
    lv2._Box.call = hanging
    t0 = time.monotonic()
    y = stuck_fx.run(x[:2048].copy())
    took = time.monotonic() - t0
    lv2._Box.call = orig
    ok("a plugin that hangs is stopped after a while, its sound passing through", took < 5 and np.array_equal(y, x[:2048]) and stuck_fx.missing, round(took, 1))
    ok("…and kept out", uri in lv2.crashed())
    z = other.run(x[:2048].copy())
    ok("the other plugin in that host carries on in a new one", not other.missing and other.box.proc.poll() is None and z.shape == (2048, 2))
    lv2.forgive(uri)
    lv2.RUN_WAIT = 20.0

# ================================================================ debugging inside Tempo
os.environ["HUGINN_TEMPO_LV2_INPROC"] = "1"
d = lv2.Effect(uri, {})
ok("HUGINN_TEMPO_LV2_INPROC=1 runs plugins inside the calling process (for debugging one)", d._local is not None and np.allclose(want, d.run(x.copy()), atol=1e-6))
d.close()
os.environ.pop("HUGINN_TEMPO_LV2_INPROC")

# ================================================================ Tempo itself
import huginn_tempo as ht  # noqa: E402
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])


def spin(ms):
    lp = QEventLoop()
    QTimer.singleShot(ms, lp.quit)
    lp.exec()


T = ht.Tempo()
said = []
T.said.connect(lambda text, bad: said.append((text, bad)))
for _ in range(600):
    if T._plugin_state != "finding":
        break
    spin(50)
name = next((d["name"] for d in T._plugins if d["uri"] == uri), "")
ok("Tempo listens for plugins going down", lv2.on_crash is not None and lv2.on_crash != told.append)
lv2._keep_out(uri)
spin(200)
ok("a plugin that went down: Tempo says so, by name, and that it kept going",
   any(name and name[:20] in t and "kept going" in t and bad for t, bad in said), said[-2:])
ok("…and it's gone from Tempo's plugin list", uri not in {d["uri"] for d in T._plugins})
lv2.forgive(uri)
T.leaving()

# ================================================================ the host goes with its owner
import subprocess  # noqa: E402
kid = subprocess.Popen([sys.executable, "-c", f"""
import sys, time; sys.path.insert(0, {str(KIT / 'apps')!r})
import numpy as np, huginn_tempo_lv2 as l
e = l.Effect({uri!r}, {{}}); e.run(np.zeros((64, 2), np.float32))
print(e.box.proc.pid, flush=True); time.sleep(60)
"""], stdout=subprocess.PIPE, text=True)
host = int(kid.stdout.readline())
kid.kill()
kid.wait()
for _ in range(50):
    if not alive(host):
        break
    time.sleep(0.1)
ok("a host doesn't outlive Tempo (even one stuck in a plugin)", not alive(host))

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
