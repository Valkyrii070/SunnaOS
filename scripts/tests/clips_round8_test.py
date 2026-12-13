"""Clips, the bug hunt's mediums, lows and polish: what set() may change, a drag as one undo step, transitions that
meet as the film is made (and go when they don't), keyframes a frame apart at 60 fps and kept on their footage
when the start is trimmed, fades never longer than the clip, ducking that follows solo, captions that overlap, the
place a clip goes, Follow that says why not, markers named and kept, safe ids, missing footage matched by size,
multicam cameras at normal speed, room for an export, titles trimmed as lengths, caption times past 99 minutes,
folder scans that skip what can't be read, and a flattened multicam that keeps its keyframes.
Usage: clips_round8_test.py <kit>   (QT_QPA_PLATFORM=offscreen; not as root)"""
import copy
import os
import sys
import tempfile
import time
from pathlib import Path

home = tempfile.mkdtemp(prefix="clips9-")
if os.geteuid() == 0:
    sys.exit("not as root: this test writes and removes files")
os.environ["HOME"] = home
os.environ["XDG_DATA_HOME"] = home + "/data"
os.environ["XDG_CACHE_HOME"] = home + "/cache"
for d in ("Videos", "Pictures", "Music", "Downloads"):
    os.makedirs(os.path.join(home, d), exist_ok=True)
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
sys.path.insert(0, SRC + "/apps")
sys.path.insert(0, SRC + "/shell")
from PySide6.QtCore import QEventLoop  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
app = QGuiApplication(["x", "-platform", "offscreen"])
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


said = []


def fresh(fps=25, n=3, length=4.0):
    c = hc.Clips(demo=False)
    P = hc.new_project()
    P["fps"] = fps
    P["media"] = [{"id": "m1", "path": "/a.mp4", "name": "a.mp4", "kind": "video", "duration": 600.0, "width": 320, "height": 180, "fps": fps, "audio": True, "bin": "Footage"}]
    for i in range(n):
        P["clips"].append(hc.blank_clip(f"c{i + 1}", "m1", "v1", i * length, 10.0 + i * length, 10.0 + (i + 1) * length))
    P["next"] = 50
    c._p = c._root = P
    c._path, c._picked = [], []
    c.said.connect(lambda t, b: said.append(t))
    return c


# ================================================================ M-14: what set() may change
c = fresh()
c.set("c1", "id", "x")
c.set("c1", "track", "a1")
c.set("c1", "keys", "x")
c.set("c1", "in", "abc")
check("set() leaves a clip's id, track, keys and footage alone (they have edits of their own)",
      c._c("c1") is not None and c._c("c1")["track"] == "v1" and isinstance(c._c("c1").get("keys", {}), dict) and c._c("c1")["in"] == 10.0)
c.set("c1", "volume", float("nan"))
check("…and a number that isn't one isn't stored", c._c("c1")["volume"] == 0.0, c._c("c1")["volume"])
c.set("c1", "volume", "loud")
check("…nor a word where a number goes", c._c("c1")["volume"] == 0.0)
c.set("c1", "volume", -6.0)
check("an ordinary setting still changes", abs(c._c("c1")["volume"] + 6.0) < 1e-6)

# ---- M-10: a drag is one undo step
before = len(c._undo)
for v in (0.1, 0.2, 0.3, 0.4):
    c.set("c1", "colour.exposure", v)
check("a slider dragged through four values: one undo step", len(c._undo) == before + 1, (before, len(c._undo)))
c.undo()
check("…and undo takes the whole drag back", abs(float(c._c("c1")["colour"]["exposure"])) < 1e-9, c._c("c1")["colour"])

# ================================================================ transitions
c = fresh(fps=60)
c._c("c2")["at"] = round(4.0 + 0.03, 4)                # 30 ms after the first ends: 1.8 frames at 60
c._c("c3")["at"] = round(8.0 + 0.03, 4)
why = c.setTransition("c1", "dissolve", 1.0)
check("M-4: at 60 fps a 30 ms gap isn't 'right after' (the film would have cut)", why != "" and not c._c("c1").get("transition"), why)
c = fresh(fps=60)
check("…touching clips take one", c.setTransition("c1", "dissolve", 1.0) == "" and c._c("c1")["transition"]["kind"] == "dissolve")
said.clear()
check("M-5: trimming the first clip's end leaves the transition with nothing to meet: it goes", c.trim("c1", "out", 3.0, False) and not c._c("c1").get("transition"))
check("…and that's said", any("transition went" in s for s in said), said)
c = fresh()
c._c("c2")["reverse"] = True
why = c.setTransition("c1", "dissolve", 1.0)
check("M-3: no transition next to a clip playing backwards (its room was worked out forwards)", why != "" and not c._c("c1").get("transition"), why)

# ================================================================ keyframes
c = fresh(fps=60)
c.seek(1.0)
c.setKey("c1", "opacity", 0.5)
c.seek(1.0 + 1 / 60)
c.setKey("c1", "opacity", 0.7)
check("M-19: keyframes on two frames side by side at 60 fps: both kept", len(c._c("c1")["keys"]["opacity"]) == 2, c._c("c1")["keys"])
c = fresh()
c._c("c2")["keys"] = {"opacity": [[1.0, 0.2], [3.0, 0.9]]}
c.trim("c2", "in", 5.0, False)                         # its start, a second later
k = c._c("c2")["keys"]["opacity"]
check("M-20: trimming a clip's start keeps its keyframes on the footage they were set on", k == [[0.0, 0.2], [2.0, 0.9]], k)

# ================================================================ fades
f = hc.fades({"in": 0.0, "out": 1.0, "speed": 1.0, "fadeIn": 2.0, "fadeOut": 2.0, "kind": "media"})
check("M-17: fades longer together than the clip are drawn shortened in step", abs(sum(f) - 1.0) < 1e-6 and abs(f[0] - f[1]) < 1e-6, f)

# ================================================================ ducking follows solo
P = hc.new_project()
P["media"] = [{"id": "v", "path": "/v.wav", "name": "v.wav", "kind": "audio", "duration": 10, "audio": True}]
P["tracks"].append({"id": "a9", "kind": "audio", "name": "Music", "role": "music", "solo": True})
P["clips"].append(hc.blank_clip("cv", "v", next(t["id"] for t in P["tracks"] if t["kind"] == "audio" and t["id"] != "a9"), 0.0, 0.0, 5.0))
check("M-23: a voice on a track nobody hears (another is soloed) ducks nothing", hc.duck_spans(P) == [], hc.duck_spans(P))

# ================================================================ captions that overlap
c = fresh()
n = c._put_captions([(0.0, 2.0, "one"), (1.8, 4.0, "two"), (3.95, 4.05, "too short")], True)
caps = sorted((x["at"], hc.clip_end(x)) for x in c._p["clips"] if x["kind"] == "title")
check("M-24: a caption starting before the last ends starts where it ends", n == 2 and abs(caps[1][0] - 2.0) < 1e-6, caps)
check("…and one left out is counted", c._captions_skipped == 1, c._captions_skipped)

# ================================================================ where a clip goes
c = fresh(n=0)
c._p["media"].append({"id": "m2", "path": "/z.mp4", "name": "z.mp4", "kind": "video", "duration": 0.0, "width": 320, "height": 180, "fps": 25, "audio": False, "bin": "Footage"})
c.place("m2", "v1", 0.0)
z = next(x for x in c._p["clips"] if x["media"] == "m2")
check("L-6: footage whose length came back 0 still makes a clip that ends after it starts", hc.clip_len(z) >= hc.SHORTEST - 1e-9, hc.clip_len(z))
c._p["media"].append({"id": "m3", "path": "/long.mp4", "name": "long.mp4", "kind": "video", "duration": 7200.0, "width": 320, "height": 180, "fps": 25, "audio": False, "bin": "Footage"})
said.clear()
c.place("m3", "v1", 100.0)
long_clip = c._p["clips"][-1]
check("P-8: a two-hour file goes onto the timeline whole", long_clip["media"] == "m3" and hc.clip_len(long_clip) == 7200.0,
      hc.clip_len(long_clip))
check("P-8: no first-hour cutoff message", all("first hour" not in s for s in said), said)
c = fresh(n=0)
c._p["tracks"].insert(0, {"id": "v2x9", "kind": "video", "name": "V2", "hidden": False, "locked": False})
next(t for t in c._p["tracks"] if t["id"] == "v1")["locked"] = True
check("L-6: V1 locked, a picture with no track named goes on another video track", c.place("m1", "", -1) == "" and c._p["clips"][-1]["track"] == "v2x9",
      c._p["clips"][-1]["track"] if c._p["clips"] else None)

# ================================================================ Follow says why not
c = fresh()
check("M-31: Follow with nothing tracked says so (the window said it worked)", c.follow("c1", "c2") != "")

# ================================================================ markers
c = fresh()
c.seek(2.0)
c.addMarker("")
c.setMarker(2.0, "The storm", "#4BA3FF")
m = c._p["markers"][0]
check("M-33: a marker can be named and coloured (its chapter's name)", m["name"] == "The storm" and m["colour"] == "#4BA3FF", m)
c.setMarker(2.0, "", "red; drop table")
check("…a colour that isn't one of the marker colours isn't stored", c._p["markers"][0]["colour"] == "#4BA3FF")
ch = hc.chapter_list({"clips": c._p["clips"], "markers": [{"t": 11.8, "name": "End credits"}]}, 12.0)
check("L-17: a marker in the last half second is a chapter (it was dropped, and the film had none)", [x[2] for x in ch] == ["Start", "End credits"], ch)
c = fresh()
c._p["markers"] = [{"t": 9.0, "name": "Later", "colour": "#F5C542"}]
hc.ripple_delete(c._p, ["c1"])
check("P-1: ripple delete on the main track brings the markers after it along", abs(c._p["markers"][0]["t"] - 5.0) < 1e-6, c._p["markers"])

# ================================================================ ids from a file
bad_p = hc.new_project()
bad_p["clips"] = [hc.blank_clip('c1" producer="x', "m1", "v1", 0, 0, 1), hc.blank_clip("c2", "m1", "v1", 2, 0, 1)]
tidy = hc.tidy_project(copy.deepcopy(bad_p))
check("M-13: an id with quotes in it (it goes into the film's XML as it is) is left out on load", [x["id"] for x in tidy["clips"]] == ["c2"], [x["id"] for x in tidy["clips"]])

# ================================================================ missing footage, by size
shoot = Path(home) / "Videos" / "shoot"
(shoot / "day1").mkdir(parents=True)
(shoot / "day2").mkdir(parents=True)
(shoot / "day1" / "clip001.mp4").write_bytes(b"a" * 1000)
(shoot / "day2" / "clip001.mp4").write_bytes(b"b" * 2000)
c = fresh(n=0)
c._root["media"] = c._p["media"] = [{"id": "m1", "path": str(Path(home) / "gone" / "clip001.mp4"), "name": "clip001.mp4", "kind": "video", "duration": 5, "size": 2000, "bin": "Footage"}]
said.clear()
c.findMissing()
check("M-6: two files of the missing one's name: the one of its size is picked", wait(lambda: c._root["media"][0]["path"].endswith("day2/clip001.mp4"), 30),
      (c._root["media"][0]["path"], said))
c._root["media"][0].update(path=str(Path(home) / "gone" / "clip001.mp4"), size=0)
said.clear()
c.findMissing()
check("…with no size known, neither is guessed, and that's said", wait(lambda: any("more than one" in s for s in said), 30) and "gone" in c._root["media"][0]["path"], said)

# ================================================================ multicam cameras at normal speed
c = fresh()
c._c("c2")["speed"] = 2.0
c._c("c2")["track"] = "v1"
c._picked = ["c1", "c2"]
said.clear()
c.makeMulticam()
check("M-18: a camera sped up isn't made into a multicam (its speed would be lost)", any("normal speed" in s for s in said) and not any(x.get("kind") == "multicam" for x in c._p["clips"]), said)

# ================================================================ room for an export
need = hc.export_bytes("prores", "high", 3840, 2160, 30, 3600)
check("M-16: an hour of 4K ProRes is known to need hundreds of GB (and is checked before it starts)", need > 300e9, hc.gb(need))
check("…an hour of 1080p H.264 a few GB", 2e9 < hc.export_bytes("h264", "medium", 1920, 1080, 30, 3600) < 10e9)

# ================================================================ titles, the engine, caption times, folder scans
c = fresh()
c.addTitle("lower", 20.0)
t = c._p["clips"][-1]
c.trim(t["id"], "in", 21.0, False)
check("L-20: a title trimmed at its start is a length from 0, not a made-up source range", t["in"] == 0.0 and abs(t["out"] - 3.0) < 1e-6, (t["in"], t["out"]))
check("M-11: the player starts with a rate (it divided by one never set)", hc.Engine(lambda *a: None, lambda *a: None).rate == 1.0)
m_ = hc._STAMP.search("100:00.000 --> 100:02.500")
check("L-18: a caption at 100 minutes reads as 100 minutes", m_ and abs(hc._secs(m_) - 6000.0) < 1e-6, m_.groups() if m_ else None)
locked = Path(home) / "Downloads" / "locked"
locked.mkdir()
(locked / "x.mp4").write_bytes(b"x")
(Path(home) / "Downloads" / "ok.mp4").write_bytes(b"x")
os.chmod(locked, 0)
got = hc.files_under(Path(home) / "Downloads", (".mp4",), 100)
os.chmod(locked, 0o755)
check("L-3: a folder that can't be read is passed over, not the whole list emptied", [q.name for q in got] == ["ok.mp4"], got)

# ================================================================ a flattened multicam keeps its keyframes
c = fresh(n=0)
c._p["media"].append(dict(c._p["media"][0], id="m2", path="/b.mp4", name="b.mp4"))
mc = hc.blank_clip("mc", "m1", "v1", 0.0, 0.0, 4.0)
mc.update(kind="multicam", angles=[{"media": "m1", "offset": 0.0}, {"media": "m2", "offset": 0.0}], cuts=[[0.0, 0], [2.0, 1]], audioAngle=0,
          keys={"opacity": [[0.0, 0.0], [4.0, 1.0]]})
c._p["clips"].append(mc)
c.flatten("mc")
pieces = sorted((x for x in c._p["clips"] if x.get("kind") == "media" and x["track"] == "v1"), key=lambda x: x["at"])
second = pieces[-1] if pieces else {}
check("L-19: flattened, each piece carries the multicam's keyframes at the same moments of the film",
      len(pieces) == 2 and second.get("keys", {}).get("opacity", [[None, None]])[0] == [0.0, 0.5], [(x["at"], x.get("keys")) for x in pieces])

print(f"\n{ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
