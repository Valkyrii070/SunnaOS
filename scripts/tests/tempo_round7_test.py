#!/usr/bin/env python3
"""Tempo, the bug hunt's leftovers: a song can't read files outside its folder, a game export says what it left out,
empty variations, a mono export as loud as asked, the region cut keeping its controllers, quantize and the drum grid,
the plugin list's stamp, the crash note, hearing yourself, and the sound editor's box, preview and measure.
Usage: tempo_round7_test.py <kit root>   (QT_QPA_PLATFORM=offscreen; not as root)"""
import json
import os
import stat
import sys
import tempfile
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root: this test writes and removes files")
home = tempfile.mkdtemp(prefix="tempo7-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/data", XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache",
                  QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"))
for d in ("Music", "Videos"):
    os.makedirs(os.path.join(home, d), exist_ok=True)
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
import numpy as np  # noqa: E402
import huginn_tempo_engine as se  # noqa: E402
import huginn_tempo_edit as ed  # noqa: E402
import huginn_tempo_game as tg  # noqa: E402

SR = se.SR
passed = failed = 0


def ok(what, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok  ", what)
    else:
        failed += 1
        print("FAIL", what, extra, flush=True)


# ================================================================ a song's sounds stay in its folder
song = Path(home) / "Music" / "Tempo" / "Fjord.tempo"
(song / "audio").mkdir(parents=True)
ok("a sound in the song's folder is read from there", se.resolve("audio/take.wav", song) == str(song / "audio" / "take.wav"))
ok("one reaching out of it by .. isn't read at all", se.resolve("../../../../etc/passwd", song) == "")
ok("…nor by a folder named like the song's but beside it", se.resolve("../Fjord.tempo-x/a.wav", song) == "")
ok("a sound named in full is read when it's a sound file by its name", se.resolve("/home/astrid/drop/kick.flac", song) == "/home/astrid/drop/kick.flac")
ok("…a film's sound too", se.resolve("/home/astrid/Videos/trailer.mp4", song) == "/home/astrid/Videos/trailer.mp4")
ok("…and any other file named in full isn't", se.resolve("/home/astrid/.ssh/id_ed25519", song) == "" and se.resolve("/etc/shadow", None) == "")
secret = Path(home) / "secret.txt"
secret.write_text("hush " * 4000)
ok("a song naming a private file plays silence for it, not the file as noise",
   se.load_audio(se.resolve(str(secret), song)).size == 0 and se.sample_mono(str(secret), song).size == 0)
ok("freezing a track that names one doesn't fail", len(se.freeze_key({"regions": [{"track": "t", "file": str(secret)}]}, {"id": "t"}, song)) == 40)

# ================================================================ game sounds
v = tg.variations(np.ones((SR // 100, 2), np.float32) * 0.2, 8, seed=3, start=2.0)
ok("variations starting past the end of a short sound: none of them empty", all(len(a) > 0 for a in v), [len(a) for a in v])
noise = np.random.default_rng(4).normal(0, 0.1, (SR * 2, 2)).astype(np.float32)
st, _note = tg.normalise(noise, "lufs", -26.0, -1.0)
mo, _note = tg.normalise(noise, "lufs", -26.0, -1.0, mono=True)
gain = 20 * np.log10(float(np.abs(mo).max()) / float(np.abs(st).max()))
ok("a mono export is brought to the loudness asked for (3 dB more than stereo, which it would have measured)", 2.5 < gain < 3.5, round(gain, 2))

# ================================================================ the plugin list's stamp
import huginn_tempo_lv2 as lv2  # noqa: E402
lvdir = Path(home) / ".lv2" / "fake.lv2"
lvdir.mkdir(parents=True)
(lvdir / "manifest.ttl").write_text("@prefix lv2: <http://lv2plug.in/ns/lv2core#> .\n")
(lvdir / "fake.so").write_bytes(b"\0" * 64)
os.environ["LV2_PATH"] = str(Path(home) / ".lv2")
s1 = lv2._stamp()
(lvdir / "fake.so").write_bytes(b"\1" * 64)                          # replaced where it is: same name, same size
os.utime(lvdir / "fake.so", ns=(1, 1))
s2 = lv2._stamp()
ok("a plugin replaced in place (same name and size) makes the list be looked for again", s1 != s2)
ok("a plugin that takes too long to try is stopped (and the whole look, after a while)", lv2.SCAN_EACH <= 30 and lv2.SCAN_ALL <= 600)

# ================================================================ the crash note
import huginn_tempo as ht  # noqa: E402
mark, log = Path(home) / "open.json", Path(home) / "crash.log"
ok("Tempo closed properly: nothing said", ht.last_time(mark, log) == "")
mark.write_text(json.dumps({"plugins": ["Dragonfly Hall"]}))
log.write_text('Fatal Python error: Segmentation fault\n\nThread 0x1 (most recent call first):\n  File "/usr/lib/huginn/huginn_tempo_lv2.py", line 10 in scan\n\n'
               'Current thread 0x2 (most recent call first):\n  File "/usr/lib/huginn/huginn_tempo_lv2.py", line 602 in run\n  File "/usr/lib/huginn/huginn_tempo_engine.py", line 1 in mix\n\n')
said_ = ht.last_time(mark, log)
ok("a crash inside a plugin: said, with the plugins in the song", "inside a plugin" in said_ and "Dragonfly Hall" in said_, said_)
log.write_text('Fatal Python error: Segmentation fault\n\nThread 0x1 (most recent call first):\n  File "/usr/lib/huginn/huginn_tempo_lv2.py", line 10 in scan\n\n'
               'Current thread 0x2 (most recent call first):\n  File "/usr/lib/huginn/huginn_tempo.py", line 5 in paint\n\n')
said_ = ht.last_time(mark, log)
ok("a crash elsewhere, a plugin waiting in another thread: not blamed on the plugin", "inside a plugin" not in said_ and "Dragonfly Hall" in said_, said_)
log.write_text("")
mark.write_text("not json")
ok("a mark that can't be read: nothing to blame, nothing said wrongly", ht.last_time(mark, log) == "")

# ================================================================ the backend
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])


def spin(ms):
    lp = QEventLoop()
    QTimer.singleShot(ms, lp.quit)
    lp.exec()


T = ht.Tempo()
T._demo = False
said = []
T.said.connect(lambda text, bad: said.append(text))
T.newProject("empty", "Harbour")
spin(100)

# ---- the crash mark follows the song's plugins; a proper close takes it away
T._watch_crashes()
ok("Tempo open: the mark is there", ht.OPEN_MARK.exists())
tid = T.addTrack("instrument", "grand")
T._t(tid).setdefault("effects", []).append({"kind": "plugin", "uri": "urn:fake:hall", "name": "Fake Hall", "params": {}, "on": True})
T._write()
ok("…naming the plugins in the song once it's saved", json.loads(ht.OPEN_MARK.read_text()).get("plugins") == ["Fake Hall"], ht.OPEN_MARK.read_text())
ok("…and the crash record is armed", ht.CRASH_LOG.exists())

# ---- regions: the cut keeps each half's controllers; quantize; the drum grid
rid = T.addRegion(tid, 0.0, 8.0)
T._r(rid)["cc"] = {"mod": [[0.0, 0], [8.0, 100]]}
T._r(rid)["notes"] = [{"t": 3.0, "d": 2.0, "p": 60, "v": 90}]
b = T.splitRegion(rid, 4.0)
ra, rb = T._r(rid), T._r(b)
ok("cut in two: the first half's controller ends at the cut, at the value there", ra["cc"]["mod"][-1] == [4.0, 50.0], ra["cc"])
ok("…the second's starts from zero at that value (it played the start's before)", rb["cc"]["mod"][0] == [0.0, 50.0] and rb["cc"]["mod"][-1] == [4.0, 100], rb["cc"])
ok("…and a note across the cut ends at it", ra["notes"][0]["d"] == 1.0, ra["notes"])
T._r(rid)["notes"] = [{"t": 3.95, "d": 0.05, "p": 60, "v": 90}]
T.quantize(rid, 1.0, 1.0)
ok("quantize: a note near the end isn't rounded onto it (where it would never play)", T._r(rid)["notes"][0]["t"] < T._r(rid)["length"], T._r(rid)["notes"])
did = T.addTrack("drums", "kit")
dr = T.addRegion(did, 0.0, 4.0)
T._r(dr)["notes"] = [{"t": 0.27, "d": 0.25, "p": 36, "v": 100}]      # played in, a little after the second sixteenth
T._audition = lambda *a_: None
T.toggleStep(dr, 36, 1)
ok("the drum grid: a hit played in near a step is that step's (taken off, not a second added)", T._r(dr)["notes"] == [], T._r(dr)["notes"])

# ---- a game export says what it left out
for k in range(5):
    T.addRegion(tid, 20.0 + k * 2, 1.0)
keep = tg.MAX_FILES
tg.MAX_FILES = 3
plan = T.gamePlan({"what": "regions", "track": tid})
ok("past the most one export writes: the plan says how many more, rather than leaving them out quietly",
   plan and plan[-1].get("over") and "more" in plan[-1]["file"] and len([p_ for p_ in plan if not p_.get("over")]) == 3, plan)
tg.MAX_FILES = keep
plan = T.gamePlan({"what": "regions", "track": tid})
ok("…and nothing is said when all of it fits", not any(p_.get("over") for p_ in plan))

# ---- where sounds go before a song is saved
d_ = T._unsaved()
ok("sounds before there's a song folder: a private folder of Tempo's own, not /tmp", str(d_).startswith(home) and stat.S_IMODE(d_.stat().st_mode) == 0o700, (d_, oct(d_.stat().st_mode)))

# ---- hearing yourself
said.clear()
T.setMonitor(True)
ok("hearing yourself is off until asked for, and then says to use headphones", T.monitor and any("headphones" in s_ for s_ in said), said)
T.setMonitor(False)
ok("…and goes off again", not T.monitor and T._mon_sink is None)

# ---- the sound editor: the box, preview, measure
E = T._editor
E._set_doc(ed.Doc.from_array(np.random.default_rng(5).normal(0, 0.1, (SR * 4, 1)).astype(np.float32), "voice"))
E.anchorAt(SR * 0.5)
E.selectBox(SR * 0.5, SR * 1.5, 1000, 3000)
ok("a box on the spectrogram: its frequencies kept", E._spec == (1000.0, 3000.0), E._spec)
E.extendTo(SR * 2.5)
ok("Shift-click lets the box go (a spectral effect then works on no old box)", E._spec == (0.0, 0.0), E._spec)
said.clear()
E.said.connect(lambda t_, b_: said.append(t_))
E.preview("spectral", {})
ok("previewing a spectral effect with no box drawn says to draw one (it said nothing)", any("Draw a box" in s_ for s_ in said), said)
E.select(SR * 1.0, SR * 2.0)
E.measureSelection()
m = E.measure
ok("Measure the Selection: its peak, average and loudness, for the second selected", m.get("peak") is not None and abs(m.get("seconds", 0) - 1.0) < 1e-6 and m.get("lufs") is not None, m)
E.selectNone()
E.measureSelection()
ok("…and all of it when nothing's selected", E.measure.get("whole") is True, E.measure)

# ---- closing properly
T.leaving()
ok("closed properly: the mark is gone, so nothing is said next time", not ht.OPEN_MARK.exists() and ht.last_time() == "")

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
