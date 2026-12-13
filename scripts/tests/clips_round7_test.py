"""Clips, the bug hunt's findings: a project file that can't be read is kept and said, not lost; projects from
anywhere are made safe; undo inside a compound clip stays inside it; locked tracks hold; relinking forgets the old
file's copies; ducking under a voice that's already talking; word listening with faster-whisper; multicam that
won't be made from clips that changed; and helpers that can't start end their jobs.
Usage: clips_round7_test.py <kit>   (QT_QPA_PLATFORM=offscreen; not as root)"""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

home = tempfile.mkdtemp(prefix="clips8-")
if os.geteuid() == 0:
    sys.exit("not as root: this test writes and removes files")
os.environ["HOME"] = home
os.environ["XDG_DATA_HOME"] = home + "/data"
os.environ["XDG_CACHE_HOME"] = home + "/cache"
for d in ("Videos", "Pictures", "Music", "Downloads", "pylib"):
    os.makedirs(os.path.join(home, d), exist_ok=True)
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
sys.path.insert(0, SRC + "/apps")
sys.path.insert(0, SRC + "/shell")
from PySide6.QtCore import QEventLoop, QProcess  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
app = QGuiApplication(["x", "-platform", "offscreen"])
import numpy as np  # noqa: E402
import huginn_clips as hc  # noqa: E402

ok = bad = 0


def check(name, cond, extra=""):
    global ok, bad
    if cond:
        ok += 1
        print("ok  ", name)
    else:
        bad += 1
        print("FAIL", name, extra, flush=True)


def wait(cond, secs=30):
    end = time.time() + secs
    while time.time() < end and not cond():
        app.processEvents(QEventLoop.AllEvents, 50)
        time.sleep(0.02)
    return cond()


# ================================================================ word listening with faster-whisper (a stand-in for it)
fake = Path(home) / "pylib" / "faster_whisper.py"
fake.write_text('''
class _W:
    def __init__(self, start, end, word): self.start, self.end, self.word = start, end, word
class _S:
    def __init__(self, words): self.words = words; self.start = words[0].start; self.end = words[-1].end; self.text = " ".join(w.word for w in words)
class WhisperModel:
    def __init__(self, *a, **k): pass
    def transcribe(self, path, language=None, word_timestamps=False, initial_prompt=None, vad_filter=False):
        open(path + ".prompt", "w").write(initial_prompt or "")
        return [_S([_W(0.5, 1.9996, " So"), _W(2.0, 3599.9999, " um,")])], None
''')
work = Path(home) / "words"
work.mkdir()
wav = work / "sound.wav"
wav.write_bytes(b"")
cmd = hc.whisper_words_command({"kind": "python"}, str(wav), str(work / "words"), "")
env = dict(os.environ, PYTHONPATH=str(fake.parent))
r = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=60)
check("faster-whisper word listening runs (it's given the prompt it asks for)", r.returncode == 0 and (work / "words.srt").is_file(), r.stderr[-300:])
check("…with the prompt about ums", "um" in Path(str(wav) + ".prompt").read_text().lower())
srt = (work / "words.srt").read_text() if (work / "words.srt").is_file() else ""
check("a time of 1.9996 s is 00:00:02,000 (the carry goes into the seconds)", "00:00:00,500 --> 00:00:02,000" in srt, srt)
check("…and 3599.9999 s is a whole hour", "--> 01:00:00,000" in srt, srt)

# ================================================================ a project file that can't be read
store = hc.STORE
store.mkdir(parents=True, exist_ok=True)
pf = store / "project.json"
for bad_text, what in (("[1, 2]", "a list"), ('"x"', "a string"), ("{not json", "broken JSON")):
    pf.write_text(bad_text)
    for old in store.glob("project.json.corrupt"):
        old.unlink()
    said = []
    c = hc.Clips(demo=False)
    c.said.connect(lambda m, w: said.append(m))
    wait(lambda: bool(said), 3)
    check(f"a project file that's {what}: Clips starts, with a new film", c._root.get("clips") == [] and c._root.get("version") == 2)
    check(f"…the unreadable file is kept as project.json.corrupt ({what})", (store / "project.json.corrupt").read_text() == bad_text)
    check(f"…and it says so ({what})", any("couldn't be read" in m for m in said), said)
pf.unlink(missing_ok=True)

# ================================================================ projects from anywhere
p = hc.tidy_project({"version": 2, "fps": 29.97, "size": "huge", "next": 3,
                     "tracks": [{"id": "v1", "kind": "video"}, {"id": "a1", "kind": "audio"}, {"id": "x", "kind": "smell"}, "junk"],
                     "media": [{"id": "m1", "path": "/nowhere.mp4", "duration": "long"}],
                     "clips": [{"id": "c9", "track": "v1", "media": "m1", "at": -3, "in": "a", "out": 2, "speed": "fast", "ramp": [[1], [0.5, 2], "x"],
                                "colour": "red", "keys": {"opacity": [[0, 1], ["a", 2]]}},
                               {"id": "c9", "track": "v1", "media": "m1", "at": 0, "in": 0, "out": 1},
                               {"id": "c10", "track": "nowhere", "at": 0, "in": 0, "out": 1},
                               {"id": "c11", "track": "v1", "kind": "compound", "at": 4, "in": 0, "out": 1, "inner": "nothing"}],
                     "markers": [{"t": 3, "name": "ok"}, {"name": "no time"}]})
check("29.97 frames a second: the nearest rate Clips plays", p["fps"] == 30)
check("an unknown size is 1080p", p["size"] == "1080p")
check("tracks without a known kind are left out", [t["id"] for t in p["tracks"]] == ["v1", "a1"])
cl = p["clips"]
check("a duplicate id, a clip on a track that isn't there, a compound with no insides: left out", [x["id"] for x in cl] == ["c9"], [x["id"] for x in cl])
c9 = cl[0]
check("a clip's numbers made numbers (start, in, speed)", c9["at"] == 0.0 and c9["in"] == 0.0 and c9["speed"] == 1.0 and c9["out"] == 2.0, c9)
check("a speed ramp's broken points are dropped", c9["ramp"] == [[0.5, 2.0]], c9["ramp"])
check("its colour settings: the defaults, not a word", isinstance(c9["colour"], dict) and c9["colour"]["exposure"] == 0.0)
check("keyframes that aren't numbers are dropped", c9["keys"] == {"opacity": [[0, 1]]})
check("a marker with no time is dropped", [m_["name"] for m_ in p["markers"]] == ["ok"])
check("the next id is past every id there is (c9: 10, not the file's 3)", p["next"] == 10, p["next"])
try:
    hc.tidy_project([1, 2])
    check("a list isn't a project", False)
except ValueError:
    check("a list isn't a project", True)
old = hc.tidy_project({"name": "Old", "clips": [{"path": "/a.mp4", "start": 0, "end": 3}]})
check("a first-Clips project is still brought up to date", old["version"] == 2 and len(old["clips"]) == 1)

# ================================================================ undo inside a compound clip, locked tracks
c = hc.Clips(demo=False)
P = hc.new_project()
P["media"] = [{"id": "m1", "path": "/a.mp4", "name": "a.mp4", "kind": "video", "duration": 30.0, "width": 320, "height": 180, "fps": 25, "audio": True, "bin": "Footage"}]
for i in range(3):
    P["clips"].append(hc.blank_clip(f"c{i + 1}", "m1", "v1", i * 4.0, 0.0, 4.0))
P["next"] = 10
c._p = c._root = P
c._path = []
c._picked = ["c1", "c2"]
c.makeCompound()
comp = next(x for x in c._root["clips"] if x.get("kind") == "compound")
c.openCompound(comp["id"])
check("inside the compound", c._path == [comp["id"]])
c._picked = [c._p["clips"][0]["id"]]
c.removePicked(False)
n_inside = len(c._p["clips"])
c.undo()
check("undo inside a compound: still inside it", c._path == [comp["id"]], c._path)
check("…with the clip back", len(c._p["clips"]) == n_inside + 1)
c.redo()
check("redo: still inside, the clip gone again", c._path == [comp["id"]] and len(c._p["clips"]) == n_inside)
c.closeCompound()
lock_t = c._root["tracks"][1]["id"]
c.setTrack(lock_t, "locked", True)
said = []
c.said.connect(lambda m, w: said.append(m))
target = next(x for x in c._p["clips"] if x["track"] == lock_t)
c._picked = [target["id"]]
c.removePicked(False)
check("Delete on a locked track: the clip stays", c._c(target["id"]) is not None)
check("…and it's said", any("locked" in m for m in said), said)
n_locked = sum(1 for x in c._p["clips"] if x["track"] == lock_t)
c.duplicatePicked()
check("Duplicate on a locked track: nothing new", sum(1 for x in c._p["clips"] if x["track"] == lock_t) == n_locked)
c.set(target["id"], "volume", -6)
check("a setting on a locked track doesn't change", target.get("volume") == 0.0)
c.setKey(target["id"], "opacity", 0.5)
check("nor a keyframe", not (target.get("keys") or {}).get("opacity"))
c.setTrack(lock_t, "locked", False)
c.set(target["id"], "fadeIn", 999)
check("a fade longer than the clip is made as long as the clip", target["fadeIn"] <= hc.clip_len(target) + 1e-6, target["fadeIn"])
check("an unknown transition is refused, not drawn as a dissolve", c.setTransition(target["id"], "spin", 1.0) != "" and not target.get("transition"))

# ================================================================ start over, relinking
said.clear()
c.startOver()
check("Start Over says Ctrl+Z brings it back", any("Ctrl+Z" in m for m in said), said)
c.undo()
check("…and it does", any(x.get("kind") == "compound" for x in c._root["clips"]))
c._proxies["m1"] = "/cache/old-proxy.mp4"
c._thumbs["m1"], c._waves["m1"] = ["x"], [0.1]
newfile = Path(home) / "a-moved.mp4"
newfile.write_bytes(b"\0" * 64)
c._relink({"m1": str(newfile)})
check("relinking forgets the old file's light copy, pictures and outline", "m1" not in c._proxies and c._thumbs.get("m1") in (None, []) and c._waves.get("m1") in (None, []))
f1 = Path(home) / "same.bin"
f1.write_bytes(b"a" * 10)
k1 = hc.file_key(str(f1))
os.utime(f1, ns=(f1.stat().st_atime_ns, f1.stat().st_mtime_ns + 1000))
check("a file changed within the same second is a different file to the caches", hc.file_key(str(f1)) != k1)

# ================================================================ export and captions are the film's, from inside a compound
check("the media a film plays, inside compound clips too", "m1" in hc.media_used(c._root))
comp = next(x for x in c._root["clips"] if x.get("kind") == "compound")
c._root["name"] = "Harbour Film"
c.openCompound(comp["id"])
check("…and an export from inside one is named after the film", c._target(".mp4", c._root.get("name")).stem.startswith("Harbour Film"))
said.clear()
c.exportPart("h264", "high", "")
check("Export Part from inside a compound: said, not the wrong part", any("leave the compound" in m.lower() or "melt" in m for m in said), said)
c.closeCompound()
c._root.pop("range", None)
said.clear()
import shutil  # noqa: E402
if shutil.which("melt"):
    c.exportPart("h264", "high", "")
    check("Export Part with no marks: said, not the whole film", any("Mark where the part" in m for m in said) and not c._export["busy"], said)

# ================================================================ ducking under a voice already talking
pts = {0.0: -6.0}
d = hc.ducked_points(pts, [(-5.0, 5.0)], 20.0, -12.0)
check("voice talking before the music starts: the music starts ducked", abs(d[0.0] - (-18.0)) < 1e-6, d)
check("…comes back up after the voice", abs(d[5.4] - (-6.0)) < 1e-6 and abs(d[5.0] - (-18.0)) < 1e-6, d)
check("…with no dip after the voice has stopped", all(v >= -6.0 - 1e-6 for t, v in d.items() if t > 5.4), d)
d = hc.ducked_points({0.0: -60.0, 1.0: -6.0}, [(3.0, 4.0)], 10.0, -12.0)
check("a voice in the middle: down for it, up after", abs(d[3.0] + 18) < 1e-6 and abs(d[2.6] + 6) < 1e-6 and abs(d[4.4] + 6) < 1e-6, d)
check("…the fade in is kept", d[0.0] == -60.0)

# ================================================================ multicam
rng = np.random.default_rng(4)
a = (rng.normal(0, 3000, 8000 * 20) * np.repeat(rng.random(200) > 0.7, 800)).astype(np.int16)
b = np.concatenate([np.zeros(4000, np.int16), a])[:len(a)]
sure = []
off = hc.audio_sync(a, b, 8000, sure)
check("the same sound half a second later in b: +0.5 s (b started first), and sure of it", abs(off - 0.5) < 0.02 and sure == [True], (off, sure))
sure = []
hc.audio_sync(a, np.zeros_like(a), 8000, sure)
check("a silent camera: not sure", sure == [False])
c2 = hc.Clips(demo=False)
P = hc.new_project()
P["media"] = [{"id": f"m{k}", "path": f"/{k}.mp4", "name": f"{k}.mp4", "kind": "video", "duration": 30.0, "width": 320, "height": 180, "fps": 25, "audio": True, "bin": "Footage"} for k in (1, 2)]
P["clips"] = [hc.blank_clip("c1", "m1", "v1", 0.0, 0.0, 10.0), hc.blank_clip("c2", "m2", "v2", 0.0, 0.0, 10.0)]
P["next"] = 5
c2._p = c2._root = P
c2._path = []
clips = [c2._c("c1"), c2._c("c2")]
before = [(x["id"], x["media"], x["track"], x["at"], x["in"], x["out"]) for x in clips]
c2._c("c2")["out"] = 6.0                                  # trimmed while the sound was being compared
said2 = []
c2.said.connect(lambda m, w: said2.append(m))
c2._made_multicam(clips, [0.0, 0.3], before, [True])
check("a clip changed while lining up: no multicam made from it, and said", not any(x.get("kind") == "multicam" for x in c2._p["clips"]) and any("changed" in m for m in said2), said2)

# ================================================================ beats, in pieces
x = (rng.normal(0, 2000, 11025 * 20)).astype(np.int16)


def old_onset(x, rate, hop=128):
    n = 1024
    x = x.astype(np.float32) / 32768.0
    frames = np.lib.stride_tricks.sliding_window_view(x, n)[::hop] * np.hanning(n).astype(np.float32)
    mag = np.log1p(100 * np.abs(np.fft.rfft(frames, axis=1)))
    rise = np.maximum(0, np.diff(mag, axis=0))
    freqs = np.fft.rfftfreq(n, 1 / rate)
    k = max(1, int(rate / hop * 0.5))
    env = np.zeros(rise.shape[0], np.float32)
    for lo, hi, w in hc.BEAT_BANDS:
        sel = (freqs >= lo) & (freqs < hi)
        if not sel.any():
            continue
        band = rise[:, sel].sum(axis=1)
        band = np.maximum(0, band - np.convolve(band, np.ones(2 * k + 1) / (2 * k + 1), mode="same"))
        sd = float(band.std())
        if sd > 1e-9:
            env += w * band / sd
    env = np.concatenate([[0.0], env])
    sd = float(env.std()) or 1.0
    return env / sd


new_env, old_env = hc.onset_envelope(x, 11025), old_onset(x, 11025)
check("beat finding a few thousand moments at a time hears the same as all at once", new_env.shape == old_env.shape and np.allclose(new_env, old_env, atol=1e-3),
      (new_env.shape, old_env.shape, float(np.abs(new_env - old_env).max()) if new_env.shape == old_env.shape else None))

# ================================================================ pictures, and helpers that can't start
junk = Path(home) / "junk.png"
junk.write_bytes(b"not a picture")
if shutil.which("ffprobe"):
    try:
        hc.probe(str(junk))
        check("a picture that can't be read is refused (not a 1920×1080 made-up one)", False)
    except ValueError:
        check("a picture that can't be read is refused (not a 1920×1080 made-up one)", True)
ended = []
proc = QProcess()
hc._on_start_failure(proc, lambda: ended.append(True))
proc.start("/no/such/helper", [])
check("a helper that can't start ends its job (nothing waits for it forever)", wait(lambda: bool(ended), 5))

print(f"\n{ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
