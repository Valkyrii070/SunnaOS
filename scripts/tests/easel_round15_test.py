#!/usr/bin/env python3
"""Easel, the bug hunt's leftovers: a fill that reaches a soft selection's edge and takes no undo step when it
fills nothing, a move that lands on whole pixels and puts back what a tiny drag moved, Free Transform that takes
the layer's mask along, Quick Selection with a huge brush, Liquify kept as bytes, clone offsets on whole pixels,
history that doesn't wait for the newest step, an outline for a ragged selection without OpenCV, the ants worked
out once per selection, and Save that can ask before replacing a file.
Usage: easel_round15_test.py <kit root>   (QT_QPA_PLATFORM=offscreen; not as root)"""
import os, sys, tempfile, time  # noqa: E401
from pathlib import Path
KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root: this test writes and removes files")
home = tempfile.mkdtemp(prefix="easel15-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/d", XDG_CONFIG_HOME=home + "/c", QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"))
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]

from PySide6.QtGui import QGuiApplication, QPainter, QColor  # noqa: E402
app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
import numpy as np  # noqa: E402
import huginn_easel as ez, huginn_easel_ui as eu, huginn_easel_more as more  # noqa: E401,E402

passed = failed = 0


def ok(what, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok  ", what)
    else:
        failed += 1
        print("FAIL", what, extra)


def fresh(w=200, h=150, bg="#FFFFFF"):
    e = eu.Easel(False, "")
    e.newDoc(w, h, bg)
    msgs = []
    e.said.connect(lambda m, bad: msgs.append(m))
    return e, msgs


def arr(img):
    return ez.image_to_array(img)


def soft_selection(e, x0, y0, x1, y1, edge):
    """A selection fully on inside x0..x1 × y0..y1, fading to nothing over `edge` pixels outside it."""
    a = np.zeros((e.doc.h, e.doc.w), np.float32)
    yy, xx = np.mgrid[0:e.doc.h, 0:e.doc.w]
    dx = np.maximum(np.maximum(x0 - xx, xx - x1), 0)
    dy = np.maximum(np.maximum(y0 - yy, yy - y1), 0)
    a = np.clip(1 - np.maximum(dx, dy) / edge, 0, 1)
    e.doc.selection = ez.alpha_image((a * 255).astype(np.uint8))
    e._selection_changed()


# ================================================================ the fill: the soft edge, and nothing to fill
e, msgs = fresh()
soft_selection(e, 50, 50, 100, 100, 10)
e.setColour("fg", "#000000")
e.setTool("fill")
e.press(75, 75, 1, 0)
e.release(75, 75, 0)
px = arr(e.doc.layer()["image"])
ok("M-30: a fill in a feathered selection reaches into its soft edge (it stopped at the halfway line)", px[75, 104, 0] < 250 and px[75, 104, 0] > 5, px[75, 104, :3])
n = len(e._undo)
e.doc.selection = ez.alpha_image(np.zeros((e.doc.h, e.doc.w), np.uint8))
e._selection_changed()
e.press(10, 10, 1, 0)
e.release(10, 10, 0)
ok("…and a fill that fills nothing takes no undo step", len(e._undo) == n, (n, len(e._undo)))

# ================================================================ Move: whole pixels; a tiny drag changes nothing
e, msgs = fresh(bg="#00000000")
p = QPainter(e.doc.layer()["image"])
p.fillRect(40, 40, 20, 20, QColor("#FF0000"))
p.end()
e.doc.touch(e.doc.layer())
e.setTool("move")
e.press(50, 50, 1, 0)
e.move(53.4, 50, 0)
e.release(53.4, 50, 0)
a = arr(e.doc.layer()["image"])[:, :, 3]
cols = np.nonzero(a[50] > 0)[0]
ok("M-33: a move of 3.4 pixels lands on whole pixels (no half-covered column, no blur)", cols.min() == 43 and cols.max() == 62 and set(np.unique(a[50][a[50] > 0])) == {255},
   (cols.min(), cols.max(), np.unique(a[50])))
e, msgs = fresh(bg="#00000000")
e.addLayer("pixel")
first = e.doc.layer()
p = QPainter(first["image"])
p.fillRect(10, 10, 20, 20, QColor("#00FF00"))
p.end()
e.doc.touch(first)
e.groupLayer()
group = e.doc.layer()
before = arr(first["image"]).copy()
n = len(e._undo)
e.setTool("move")
e.press(20, 20, 1, 0)
e.move(20.6, 20, 0)                                     # a little way, the group's layer moved with it as it went
e.move(20.2, 20, 0)                                     # and back: under half a pixel when it's let go
e.release(20.2, 20, 0)
ok("M-32: a group dragged less than half a pixel: its layers are as they were, and no undo step is left over",
   np.array_equal(arr(first["image"]), before) and len(e._undo) == n, (len(e._undo), n))

# ================================================================ Free Transform takes the mask along
e, msgs = fresh(bg="#00000000")
e.addLayer("pixel")
l = e.doc.layer()
p = QPainter(l["image"])
p.fillRect(20, 20, 40, 40, QColor("#0000FF"))
p.end()
e.doc.touch(l)
e.addMask("reveal")
m = l["mask"]
p = QPainter(m)
p.fillRect(20, 20, 20, 40, QColor("#000000"))          # the left half of the square hidden
p.end()
e.setTool("transform")
e.startTransform()
e._xform["cx"] += 50                                    # 50 pixels to the right
e.applyTransform()
mk = arr(l["mask"])[:, :, 0]
ok("M-31: moved with Free Transform, the layer's mask moves with it (the left half stays hidden)", mk[40, 75] < 20 and mk[40, 95] > 235 and mk[40, 30] > 235, (mk[40, 30], mk[40, 75], mk[40, 95]))

# ================================================================ Quick Selection with a huge brush
e, msgs = fresh(2400, 1800)
e.setTool("quick")
e.setBrush("size", 1000)
t0 = time.time()
e.press(1200, 900, 1, 0)
e.release(1200, 900, 0)
ok("H-23: a 1000-pixel Quick Selection dab on a big picture is quick (its window is capped)", time.time() - t0 < 8, round(time.time() - t0, 2))

# ================================================================ Liquify as bytes
e, msgs = fresh(400, 300)
e.setTool("liquify")
e.press(200, 150, 1, 0)
e.move(230, 150, 0)
e.release(230, 150, 0)
lq = e._lq
ok("H-18: Liquify keeps the picture as bytes (a quarter of the memory floats took)", lq["src"].dtype == np.uint8 and lq["out"].dtype == np.uint8, (lq["src"].dtype, lq["out"].dtype))
e.setTool("brush")
ok("…and lets it go once another tool is picked", e._lq is None)
src = np.zeros((4, 4, 4), np.uint8)
src[:, :, :] = 200
out = np.zeros_like(src)
more.warp_region(src, np.zeros((4, 4), np.float32), np.zeros((4, 4), np.float32), (0, 0, 4, 4), out)
ok("…and warps bytes to bytes exactly", out[1, 1, 0] == 200, out[1, 1])

# ================================================================ clone offsets, history
e, msgs = fresh()
e.setTool("clone")
e.press(30.4, 30.7, 1, eu.ALT)
e.release(30.4, 30.7, eu.ALT)
e.press(80, 80, 1, 0)
ok("H-22: the clone offset is whole pixels, so the stroke is drawn patch by patch", all(float(v).is_integer() for v in e._drag["off"]) and "patch" in e._drag, e._drag["off"])
e.release(80, 80, 0)
e, msgs = fresh(1200, 900)
e.setTool("brush")
for k in range(4):
    e.press(100 + k * 50, 100, 1, 0)
    e.move(140 + k * 50, 160, 0)
    e.release(140 + k * 50, 160, 0)
ok("H-20: history doesn't wait for the newest step to be made into tiles before the next stroke (at most two in hand)", len(e._compacting) <= 2 and len(e._undo) >= 4, (len(e._compacting), len(e._undo)))
e.undo()
ok("…and undo still works through it", len(e._redo) == 1)

# ================================================================ a ragged selection's outline, without OpenCV
e, msgs = fresh(800, 600)
rng = np.random.default_rng(3)
e.doc.selection = ez.alpha_image(((rng.random((600, 800)) > 0.5) * 255).astype(np.uint8))
keep = ez.cv2
ez.cv2 = None
t0 = time.time()
path = e.doc.selection_path()
took = time.time() - t0
ez.cv2 = keep
ok("H-24: a speckled selection's outline without OpenCV comes in moments (it took seconds to minutes)", took < 5 and not path.isEmpty(), round(took, 2))
e._selection_changed()
first_path = e._sel_path
e._selection_changed()
ok("…and the same selection isn't outlined twice", e._sel_path is first_path)

# ================================================================ asking before replacing
e, msgs = fresh()
there = Path(home) / "pic.easel"
ok("M-24: the save sheet can tell a file is there before writing over it", not e.fileExists(str(there)))
e.saveAs(str(there))
ok("…and is told once it is", e.fileExists(str(there)) and e.fileExists("file://" + str(there)))

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
