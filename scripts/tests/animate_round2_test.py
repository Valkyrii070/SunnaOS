#!/usr/bin/env python3
"""Flipbook (Animate), the bug hunt's findings: files with words where numbers go; a save that fails never loses the
animation; Save In Another Folder only once it's written; exports that fail loudly, leave nothing behind, stay within
memory and can be stopped; a keyframe replaced by a move is said; the camera's wheel is one undo step; a hidden
folder's sounds aren't heard; what loading leaves out is said; lip sync's helpers with odd mouths; no symbol pasted
inside itself; and no undo step for nothing.  Usage: animate_round2_test.py <kit root>  (not as root)"""
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root")
home = tempfile.mkdtemp(prefix="animate2-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/d", XDG_CONFIG_HOME=home + "/c", XDG_CACHE_HOME=home + "/cache",
                  QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"))
for d in ("Documents", "Videos", "Pictures"):
    os.makedirs(os.path.join(home, d), exist_ok=True)
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtGui import QFocusEvent, QGuiApplication  # noqa: E402
from PySide6.QtCore import QEvent  # noqa: E402
app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
import huginn_animate as an  # noqa: E402
import huginn_animate_doc as ad  # noqa: E402
import huginn_animate_export as ax  # noqa: E402

passed = failed = 0


def ok(what, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok  ", what)
    else:
        failed += 1
        print("FAIL", what, extra)


def spin(ms):
    lp = QEventLoop()
    QTimer.singleShot(ms, lp.quit)
    lp.exec()


def shape(sid, kind, **kw):
    return dict({"id": sid, "kind": kind, "x": 0, "y": 0, "rot": 0, "sx": 1, "sy": 1, "opacity": 1, "fill": "#FF0000", "stroke": "", "sw": 0}, **kw)


def app_with(doc=None):
    a = an.Animate()
    said = []
    a.said.connect(lambda m, bad: said.append(m))
    a._fresh(doc or an.new_doc(320, 180, 12))
    return a, said


# ================================================================ a file with words where numbers go
raw = {"format": ad.FORMAT, "w": 320, "h": 180, "fps": 12, "length": 12,
       "layers": [{"id": "L1", "name": "Art", "kind": "art", "keys": [{"frame": 0, "shapes": [
           {"id": 5, "kind": "rect", "x": "left", "y": None, "w": "wide", "h": 40, "fill": 7, "rot": "a bit", "sx": float("nan")},
           {"id": "t1", "kind": "text", "x": 10, "y": 10, "text": 12345, "size": "big"}]}]},
                  {"id": "C1", "name": "Camera", "kind": "camera", "keys": [{"frame": 0}]},
                  {"id": "C2", "name": "Camera two", "kind": "camera", "keys": [{"frame": 0}]}]}
f = Path(home) / "odd.hanim"
f.write_text(json.dumps(raw))
a, said = app_with()
a.open(str(f))
ok("a file whose shapes say \"left\" and \"big\" for numbers opens", a._path == f, said)
img = ad.frame_image(a._doc, 0)
ok("…and its first frame draws", img.width() == 320)
s0 = a._doc["layers"][0]["keys"][0]["shapes"][0]
ok("…its numbers are numbers and its id is text", isinstance(s0["x"], float) and s0["id"] == "5" and s0["fill"] == "", s0)
ok("what loading left out (a second camera) is said", any("second camera" in m for m in said), said)

# ================================================================ a save that fails
a, said = app_with()
a._doc["layers"][0]["keys"][0]["shapes"].append(shape("s1", "rect", w=40, h=30))
a._dirty = True
locked = Path(home) / "locked"
locked.mkdir()
a._path = locked / "Mine.hanim"
os.chmod(locked, 0o500)
a.newDoc()
os.chmod(locked, 0o700)
kept = list(an.RECOVERY.glob("Mine (unsaved *.hanim"))
ok("New while the open one can't be saved: a copy is kept, and said", len(kept) == 1 and any("a copy is kept" in m for m in said), (kept, said))
ok("…the copy holds the drawing", kept and json.loads(kept[0].read_text())["layers"][0]["keys"][0]["shapes"][0]["id"] == "s1")
a, said = app_with()
a._dirty = True
before = a._path
ok("Save In Another Folder that can't be written: the animation stays where it was", a.saveAs("/proc/no/such/place/x.hanim") is False and a._path == before)
target = Path(home) / "Elsewhere" / "Copy.hanim"
ok("…and one that can: written, then it's the file worked on", a.saveAs(str(target)) and a._path == target and target.is_file() and not a._dirty)
a._dirty = True
other = Path(home) / "Elsewhere" / "Other.hanim"
other.write_text("{}")
a.saveAs(str(other))
ok("…never over another animation", other.read_text() == "{}" and a._path.name == "Other 2.hanim", a._path)
ok("leaving with something to save: saved, so the window closes", a.leaving() is True)

# ================================================================ exports
doc = an.new_doc(64, 48, 12)
doc["length"] = 12
doc["layers"][0]["keys"][0]["shapes"].append(shape("b", "rect", x=32, y=24, w=20, h=20))
ro = Path(home) / "ro"
ro.mkdir()
os.chmod(ro, 0o500)
try:
    ax.export(doc, "png", ro / "frames")
    ok("PNG frames that can't be written: an error, not \"exported\"", False)
except OSError:
    ok("PNG frames that can't be written: an error, not \"exported\"", True)
os.chmod(ro, 0o700)
big = an.new_doc(4000, 3000, 24)
big["length"] = 60
try:
    ax.export(big, "webp", Path(home) / "big.webp", {"scale": 1})
    ok("an animated WebP that wouldn't fit in memory is refused before it starts", False)
except OSError as err:
    ok("an animated WebP that wouldn't fit in memory is refused before it starts", "too much" in str(err), str(err))
if shutil.which("ffmpeg"):
    real = ax.image
    calls = []

    def flaky(*args, **kw):
        calls.append(1)
        if len(calls) == 3:
            raise RuntimeError("a frame that can't be drawn")
        return real(*args, **kw)
    ax.image = flaky
    out = Path(home) / "Videos" / "broken.mp4"
    try:
        ax.export(doc, "mp4", out)
        ok("a frame that fails mid-video: the export fails", False)
    except RuntimeError:
        ok("a frame that fails mid-video: the export fails", True)
    ax.image = real
    time.sleep(0.3)
    left = [p for p in Path("/proc").iterdir() if p.name.isdigit() and (p / "cmdline").exists()
            and b"broken" in (p / "cmdline").read_bytes() and b"ffmpeg" in (p / "cmdline").read_bytes()]
    ok("…with no ffmpeg left running and no half-made file", not left and not out.exists() and not list(out.parent.glob(".broken*")), left)
    stopper = {"n": 0}

    def step(fr):
        stopper["n"] += 1
        if stopper["n"] == 4:
            raise ax.Cancelled()
    try:
        ax.export(doc, "mp4", Path(home) / "Videos" / "stopped.mp4", {}, step)
        ok("a video export can be stopped", False)
    except ax.Cancelled:
        ok("a video export can be stopped", not (Path(home) / "Videos" / "stopped.mp4").exists())
a, said = app_with(doc)
a._export = ("mp4", 0.5)
a.exportTo("gif", str(Path(home) / "x.gif"))
ok("a second export while one is being made: said (not a click that does nothing)", any("already being made" in m for m in said), said)
a._export = None
sheet = Path(home) / "Pictures" / "Untitled Animation sprite sheet.json"
sheet.write_text("{}")
ok("a sprite sheet's name isn't taken while its .json is still there", Path(a.suggestedExport("sheet")).name == "Untitled Animation 2 sprite sheet.png", a.suggestedExport("sheet"))

# ================================================================ the timeline
a, said = app_with()
la = a._doc["layers"][0]
la["keys"] = [ad.new_key(0, [shape("x", "rect")]), ad.new_key(4, [shape("y", "rect")])]
a._doc["length"] = 12
a.selectFrames(0, 0, 0)
a.moveFrames(4)
ok("moving a keyframe onto another: its drawings were replaced, and that's said", any("were replaced" in m and "Undo" in m for m in said), said)
a.selectFrames(0, 0, 0)
a.moveFrames(2147483647)
ok("a run moved a huge way: no further than the longest a timeline can be", a.length == ad.LONGEST, a._tl()["length"])
a, said = app_with()
a.addCamera()
cam = ad.camera_layer(a._doc)
cam["locked"] = True
a._layer = 0
was = a._layer
a.cam_begin()
ok("a locked camera: the layer being drawn on stays the same", a._layer == was)
cam["locked"] = False
n = len(a._undo)
for _ in range(5):
    if a.cam_begin(coalesce=True):
        a.cam_end()
ok("five turns of the wheel on the camera: one undo step", len(a._undo) == n + 1, len(a._undo) - n)
n = len(a._undo)
a.setLayer(0, "opacity", a._layers()[0]["opacity"])
a.setLayer(0, "opacity", "half")
ok("a layer set to what it was, or to something that isn't a value: no undo step", len(a._undo) == n)

# ================================================================ sounds in a hidden folder
d2 = an.new_doc(64, 48, 12)
wav = Path(home) / "beep.wav"
wav.write_bytes(b"RIFF")
d2["layers"].append({"id": "F1", "name": "Folder", "kind": "folder", "visible": False, "locked": False, "opacity": 1.0, "parent": "", "open": True})
d2["layers"].append({"id": "S1", "name": "Line", "kind": "sound", "visible": True, "locked": False, "opacity": 1.0, "parent": "F1",
                     "sound": {"file": str(wav), "start": 0, "volume": 1.0}})
ok("a sound in a hidden folder isn't in the export", ax.sounds_in(d2) == [])
d2["layers"][-2]["visible"], d2["layers"][-2]["opacity"] = True, 0.5
ok("…and a half-faded folder makes it half as loud", ax.sounds_in(d2) and abs(ax.sounds_in(d2)[0][2] - 0.5) < 1e-6)

# ================================================================ symbols and lip sync
a, said = app_with()
mouth = {"name": "Mouth", "length": 3, "layers": [{"id": "F", "name": "Folder", "kind": "folder", "visible": True, "locked": False, "opacity": 1.0, "parent": "", "open": True},
                                                    dict(ad.new_layer("A", "Shapes"), keys=[ad.new_key(0), ad.new_key(1), ad.new_key(2)])]}
try:
    style = a._lip_style(mouth)
    ok("a mouth whose first layer is a folder: lip sync reads its drawings layer", isinstance(style, str))
except KeyError:
    ok("a mouth whose first layer is a folder: lip sync reads its drawings layer", False)
a._doc["symbols"]["m1"] = {"name": "Empty", "length": 1, "layers": [{"id": "F", "name": "Folder", "kind": "folder", "visible": True, "locked": False, "opacity": 1.0, "parent": "", "open": True}]}
a._doc["layers"][0]["keys"][0]["shapes"].append(shape("i1", "symbol", sym="m1", play="still", first=0))
a._sel = ["i1"]
try:
    a.stepLipFrame("A", 1)
    ok("stepping a mouth with no drawings: nothing happens (no error)", True)
except ZeroDivisionError:
    ok("stepping a mouth with no drawings: nothing happens (no error)", False)
a._doc["symbols"]["s1"] = {"name": "Walk", "length": 4, "layers": [ad.new_layer("A", "Art")]}
a._clip = {"kind": "art", "len": 1, "keys": [ad.new_key(0, [shape("p", "symbol", sym="s1", play="loop", first=0)])]}
a.editSymbol("s1")
a._frame = 0
a.pasteFrames()
inside = [s for la in a._doc["symbols"]["s1"]["layers"] for k in la.get("keys", []) for s in k["shapes"] if s.get("sym") == "s1"]
ok("pasting a symbol into itself is refused, and said", not inside and any("can't go inside itself" in m for m in said), said)
a.leaveSymbol()
a._sel = ["i1"]
a.setInstance("first", 999)
ok("a symbol's first frame past its end: its last frame (not wrapped round)", a._doc["layers"][0]["keys"][0]["shapes"][-1]["first"] == 0)
a._clip = {"kind": "art", "len": 1, "keys": []}
a.newDoc()
ok("frames copied from one animation don't paste into the next", a._clip is None)

a, said = app_with()
a.addText(3.0, float("nan"), "Hi", 48.0)
t = a._doc["layers"][0]["keys"][0]["shapes"][-1]
ok("text put at a point that isn't a number: put at the edge instead", t["y"] == 0.0 and t["x"] == 3.0, t)

# ================================================================ Space can't stick
st = an.AnimStage()
st._space = True
st.focusOutEvent(QFocusEvent(QEvent.Type.FocusOut))
ok("the keyboard gone elsewhere: Space isn't held down any more", st._space is False)

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
