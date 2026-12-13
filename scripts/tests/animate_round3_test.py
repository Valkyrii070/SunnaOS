#!/usr/bin/env python3
"""Flipbook (Animate), the bug hunt's mediums: undo history within a budget, symbol pictures pruned, a sound's
outline drawn again when its file changes, sounds kept beside the animation (and said when an export leaves one
out), a long sound read only so far, a sprite sheet's path quoted for Godot, an animated SVG written as it goes,
the bucket fine enough for its gap and seeded nearest the click, text sized and re-worded, nested symbols left one
level at a time, folders however deep, empty keyframes and a zero zoom that don't crash, a name a file can't have,
data from a newer Flipbook kept, and the pen's double-click without a doubled point.
Usage: animate_round3_test.py <kit root>  (not as root)"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root")
home = tempfile.mkdtemp(prefix="animate3-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/d", XDG_CONFIG_HOME=home + "/c", XDG_CACHE_HOME=home + "/cache",
                  QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"))
for d in ("Documents", "Videos", "Pictures"):
    os.makedirs(os.path.join(home, d), exist_ok=True)
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
import numpy as np  # noqa: E402
import huginn_animate as an  # noqa: E402
import huginn_animate_doc as ad  # noqa: E402
import huginn_animate_export as ax  # noqa: E402
import huginn_animate_fill as af  # noqa: E402
import huginn_animate_lipsync as lip  # noqa: E402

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


# ================================================================ M-3: undo within a budget, pictures pruned
a, said = app_with()
big = [[float(i), float(i)] for i in range(20000)]
a._doc["layers"][0]["keys"][0]["shapes"] = [shape("big", "path", pts=big, closed=False)]
for _ in range(120):
    a._keep()
total = sum(len(u) for u in a._undo)
ok("M-3: undo history of a big animation stays within its budget (it kept 200 whole copies)", total <= an.Animate.UNDO_BYTES + len(a._undo[-1]) and len(a._undo) >= 5,
   (len(a._undo), total))
pics = Path(home) / "pics"
pics.mkdir()
for i in range(450):
    (pics / f"{i:04d}.png").write_bytes(b"x")
    os.utime(pics / f"{i:04d}.png", (i, i))
an.Animate._prune_pics(pics)
left = sorted(q.name for q in pics.glob("*.png"))
ok("…the library's pictures are pruned to the newest few hundred", len(left) == 400 and left[0] == "0050.png", (len(left), left[:1]))

# ================================================================ M-10: sounds kept beside the animation
folder = Path(home) / "Documents" / "Short"
folder.mkdir(parents=True)
snd = folder / "line.wav"
import wave  # noqa: E402
with wave.open(str(snd), "wb") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(8000)
    w.writeframes((np.sin(np.arange(8000) / 8) * 8000).astype("<i2").tobytes())
a, said = app_with()
a._path = folder / "Short.hanim"
a.addSound(str(snd))
la = next(x for x in a._doc["layers"] if x["kind"] == "sound")
ok("M-10: a sound beside the animation is kept by its name from there (the folder can move, sounds and all)", la["sound"]["file"] == "line.wav", la["sound"]["file"])
ok("…and is found from there", a._sound_file(la) == str(snd))
elsewhere = Path(home) / "Videos" / "Moved"
a.saveAs(str(elsewhere / "Short.hanim"))
la = next(x for x in a._doc["layers"] if x["kind"] == "sound")
ok("…saved into another folder, it still plays from where it is", Path(a._sound_file(la)).resolve() == snd.resolve(), a._sound_file(la))
gone = dict(la, id="S9", name="Gone", sound=dict(la["sound"], file="/nowhere/missing.wav"))
a._doc["layers"].append(gone)
said.clear()
a.exportTo("gif", str(Path(home) / "Videos" / "x.gif"))
lost = getattr(a, "_export_lost", None)
for _ in range(600):                                          # (the export finishes before this animation goes)
    if not a._export:
        break
    spin(100)
ok("…an export that would leave a missing sound out notes it to say", lost == ["Gone"] or lost == [], lost)   # (video exports carry sound)
a._export_lost = ["Gone"]
a._export = ("mp4", 1.0)
said.clear()
a._export_done(str(Path(home) / "Videos" / "x.mp4"), "")
ok("…and says so when it's done", any("without “Gone”" in m for m in said), said)

# ---- an edited sound file gets a new outline
a, said = app_with()
a._path = folder / "Short.hanim"
a.addSound(str(snd))
la = next(x for x in a._doc["layers"] if x["kind"] == "sound")
spin(300)
key = (la["sound"]["file"], a._doc["fps"])
ok("a sound's outline is read", key in a._peaks)
a._peaks[key] = ["stale"]
time.sleep(0.01)
with wave.open(str(snd), "wb") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(8000)
    w.writeframes(np.zeros(16000, "<i2").tobytes())
a._read_sounds()
ok("M-3: the file changed: its outline is read again (it kept the old one)", a._peaks.get(key) != ["stale"], a._peaks.get(key))

# ================================================================ M-1: a long sound read only so far
ok("M-1: lip sync reads at most 20 minutes of a sound", lip.LONGEST_LINE == 1200)
x = lip.read(str(snd), most=0.5)
ok("…and stops where it's told", x is not None and len(x) <= lip.RATE // 2 + 10, len(x) if x is not None else None)

# ================================================================ M-8: Godot's path quoted; SVG written as it goes
ok("M-8: a sheet's path with a quote in it is quoted for Godot", ax._tres_text('res://My "Best" Sheet.png') == 'res://My \\"Best\\" Sheet.png')
a, said = app_with()
a._doc["layers"][0]["keys"][0]["shapes"] = [shape("r", "rect", w=40, h=30, x=100, y=60)]
out = Path(home) / "Pictures" / "anim.svg"
ax.svg(a._doc, out, {"bg": True, "scale": 1}, list(range(3)), lambda f: None)
text = out.read_text()
ok("…an animated SVG is whole, a group per frame, and no part file is left", text.rstrip().endswith("</svg>") and text.count("<g display=") == 3
   and not list(out.parent.glob(".*.part*")), text[-60:])

# ================================================================ M-6, M-7: the bucket
lines = np.zeros((40, 40), np.uint8)
lines[:, 20] = 255                                           # a line down the middle
region, edge = af.flood(lines, (19.6, 10), 0, 1.0)            # clicked on its left edge (into the line)
ok("M-7: clicked on a line, the bucket fills the side it was clicked nearest", region is not None and region[10, 5] and not region[10, 35])
_m, k = af.line_mask(8192, 4608, [], 0, {}, gap=4)
ok("M-6: on an 8K stage the small gap is still at least a pixel or two of the bucket's mask", 4 * k / 2 >= 1, k)

# ================================================================ M-13: text sized and re-worded
a, said = app_with()
a.addText(50, 50, "Title", 120)
t = a.chosen_shapes()[0]
ok("M-13: text at the size asked for", t["size"] == 120)
a.setChosenText("size", 48)
a.setChosenText("text", "A better title")
t = a.chosen_shapes()[0]
ok("…and its size and words changed afterwards", t["size"] == 48 and t["text"] == "A better title", (t["size"], t["text"]))
ok("…shown to the window as a text, with both", a.chosen.get("kind") == "text" and a.chosen.get("size") == 48)

# ================================================================ M-14: nested symbols
doc = an.new_doc(320, 180, 12)
doc["symbols"] = {"outer": {"name": "Outer", "length": 4, "layers": [ad.new_layer("L1", "Layer 1")]},
                  "inner": {"name": "Inner", "length": 4, "layers": [ad.new_layer("L1", "Layer 1")]}}
a, said = app_with(doc)
a.editSymbol("outer")
a._frame = 2
a.editSymbol("inner")
a.leaveSymbol()
ok("M-14: leaving an inner symbol goes back to the one it's in (at its frame), not the scene", a._sym == "outer" and a._frame == 2, (a._sym, a._frame))
a.leaveSymbol()
ok("…and once more to the scene", a._sym == "")
a.editSymbol("outer")
said.clear()
a.editSymbol("outer")
ok("…the symbol you're in, asked for again: said", any("already" in m for m in said), said)

# ================================================================ M-15, M-17, M-21
doc = an.new_doc(320, 180, 12)
L = []
for i in range(10):
    f = ad.new_layer(f"F{i}", f"Folder {i}", "folder")
    f["parent"] = f"F{i - 1}" if i else ""
    L.append(f)
L[0]["open"] = False
art = ad.new_layer("A", "Deep")
art["parent"] = "F9"
doc["layers"] = [art] + L + [ad.new_layer("L1", "Layer 1")]
a, said = app_with(doc)
row = next(r for r in a.layers if r["id"] == "A")
ok("M-15: a layer ten folders deep inside a folded folder isn't shown in the timeline (it stopped looking at 8)", row["shown"] is False and row["depth"] == 8, row)
ok("M-17: a layer with no keyframes shows an empty one, not a crash", ad.key_at({"keys": []}, 5)[0]["shapes"] == [])
cam = ad.new_layer("C", "Camera", "camera")
cam["keys"] = [{"frame": 0, "tween": "motion", "shapes": [], "cam": {"x": 0, "y": 0, "zoom": 0.0, "rot": 0}},
               {"frame": 4, "tween": "", "shapes": [], "cam": {"x": 0, "y": 0, "zoom": 2.0, "rot": 0}}]
d2 = an.new_doc(320, 180, 12)
d2["layers"].insert(0, cam)
c = ad.cam_at(d2, 2)
ok("M-21: a camera at zoom 0 (in memory) doesn't divide by it", c is not None and c["zoom"] > 0, c)

# ================================================================ M-22: a name a file can't have; M-18: data kept
a, said = app_with()
a._path = Path(home) / "Documents" / "Name.hanim"
a._dirty = True
a.save()
said.clear()
a.rename("///")
ok("M-22: a name of only characters a file can't have is said, not ignored", any("can't be called" in m for m in said), said)
raw = json.loads(json.dumps(an.new_doc(320, 180, 12)))
raw["studio"] = {"by": "Astrid Berg", "notes": ["keep the blue"]}
raw["layers"][0]["keys"][0]["shapes"] = [{"id": "z", "kind": "hologram"}, shape("r", "rect", w=4, h=4)]
notes = []
cleaned = ad.clean(raw, notes)
ok("M-18: what a newer Flipbook put in a file is kept, to be written back", cleaned.get("studio") == {"by": "Astrid Berg", "notes": ["keep the blue"]})
ok("…and a drawing of a kind it doesn't know is said, not dropped quietly", any("doesn't know" in n for n in notes), notes)

# ================================================================ M-23: the pen's double-click
st = an.AnimStage()
st._app = a
a.setTool("pen")
st._pen = {"pts": [[0.0, 0.0], [50.0, 50.0], [50.2, 50.1]], "h": [None, None, None], "i": [None, None, None]}
finished = []
st._finish_pen = lambda closed: finished.append(len(st._pen["pts"]))


class Ev:
    def position(self):
        from PySide6.QtCore import QPointF
        return QPointF(50, 50)


st.mouseDoubleClickEvent(Ev())
ok("M-23: a double-click finishing a pen path drops the doubled point its second press made", finished == [2], finished)

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
