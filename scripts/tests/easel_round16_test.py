#!/usr/bin/env python3
"""Easel, round 16 (speed at 100% on big pictures): while a layer is moved, transformed or a slider dragged, the
canvas puts together only what shows, and for a move or a transform only the part that changed (where the layer
was and is, and as far as its styles reach); a styled layer moved whole slides its styled picture; painting on a
layer with styles works a patch at a time; Hue & Saturation in one OpenCV pass; the magic wand's and the bucket's
fill and the selection's picture in one pass each; and a picture with a damaged colour profile can be saved.
Every frame checked against putting the whole thing together the slow way.
Usage: easel_round16_test.py <kit root>   (QT_QPA_PLATFORM=offscreen; not as root)"""
import os
import struct
import sys
import tempfile
import time
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root: this test writes and removes files")
home = tempfile.mkdtemp(prefix="easel16-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/data", XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache",
                  QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"))
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF  # noqa: E402
from PySide6.QtGui import QColor, QColorSpace, QGuiApplication, QPainter  # noqa: E402
app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
import numpy as np  # noqa: E402
import huginn_easel as ez  # noqa: E402
import huginn_easel_ui as eu  # noqa: E402

passed = failed = 0


def ok(what, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok  ", what)
    else:
        failed += 1
        print("FAIL", what, str(extra)[:700], flush=True)


def off(a, b) -> int:
    x, y = ez.image_to_array(a).astype(int), ez.image_to_array(b).astype(int)
    return int(np.abs(x - y).max()) if x.shape == y.shape else 999


def picture(w=1600, h=1200):
    """Painted layers, a shadow, a clipped layer, a Multiply layer and Hue & Saturation on top."""
    e = eu.Easel(False, "")
    e.newDoc(w, h, "#FFFFFF")
    e.addLayer("pixel")
    a = e.doc.layer()
    p = QPainter(a["image"])
    p.setBrush(QColor("#2060E0"))
    p.drawEllipse(500, 400, 300, 200)
    p.end()
    e.doc.touch(a)
    e.markFx()
    e.setFx("shadow", "on", True)
    e.setFx("shadow", "size", 14)
    e.setFx("shadow", "distance", 20)
    e.addLayer("pixel")
    b = e.doc.layer()
    p = QPainter(b["image"])
    p.setBrush(QColor("#E03060"))
    p.drawRect(300, 300, 900, 100)
    p.end()
    e.doc.touch(b)
    e.setLayer(b["id"], "blend", "multiply")
    e.addLayer("pixel")
    c = e.doc.layer()
    p = QPainter(c["image"])
    p.fillRect(0, 0, w, h, QColor("#30C060"))
    p.end()
    e.doc.touch(c)
    e.clipLayer()
    e.addAdjustment("colour")
    e.setAdjust("hue", 0.3)
    e.setAdjust("saturation", 0.2)
    time.sleep(0.3)                                             # (the slider's moment is over)
    return e, a, b


# ============================================================================ moving
print("== moving a layer")
e, styled, plain = picture()
W, H = e.doc.w, e.doc.h
for zoom, layer, path, label in ((1.0, plain, [(10, 5), (40, 25), (90, 60)], "a layer"), (1.0, styled, [(15, 10), (60, 40)], "a styled layer"),
                                 (1.0, styled, [(-300, 0), (-480, -380)], "a styled layer, its shadow past the edge"),
                                 (0.5, plain, [(30, 30), (60, -20)], "a layer, at 50%")):
    view = QRectF(0, 0, min(W, 1100 / zoom), min(H, 800 / zoom))
    e.selectLayer(layer["id"])
    e.render_view(view, zoom)
    e.setTool("move")
    e.press(600, 450, 1, 0)
    worst, sizes = 0, set()
    for dx, dy in path:
        e.move(600 + dx, 450 + dy, 0)
        img, f, k = e.render_view(view, zoom)
        sizes.add((f.width(), f.height()))
        worst = max(worst, off(img, e._shown(e.doc.composite_view(f, k, e._live[:4]))))
    e.release(600 + path[-1][0], 450 + path[-1][1], 0)
    ok(f"moving {label}: every frame is the true picture (only what changed put together again)", worst == 0, worst)
    e.undo()
margin_f = e.frame_rect(1)
e.selectLayer(plain["id"])
e.setTool("move")
e.press(600, 450, 1, 0)
e.move(620, 460, 0)
img, f, k = e.render_view(QRectF(0, 0, 1100, 800), 1.0)
ok("while dragging, only what shows is put together (not the margin round it)", f.width() * f.height() < margin_f.width() * margin_f.height() * 0.6,
   (f.width(), f.height(), margin_f.width(), margin_f.height()))
e.release(620, 460, 0)
img2, f2, _k = e.render_view(QRectF(0, 0, 1100, 800), 1.0)
ok("…and let go, the canvas has its margin again", f2.width() > f.width(), (f2.width(), f.width()))
e.undo()

# ============================================================================ a transform, a slider
print("== a transform, a slider")
e.selectLayer(plain["id"])
e.startTransform()
view = QRectF(0, 0, 1100, 800)
worst = 0
for step in range(4):
    e.setTransform(40 + step * 15, 20 + step * 7, 5 + step * 6)
    img, f, k = e.render_view(view, 1.0)
    worst = max(worst, off(img, e._shown(e.doc.composite_view(f, k, e._live[:4]))))
e.applyTransform()
ok("a free transform: every frame the true picture", worst == 0, worst)
e.undo()
adj = next(l for l in e.doc.layers if l["kind"] == "adjust")
e.selectLayer(adj["id"])
e.setAdjust("hue", 0.35)
a, f, k = e.render_view(view, 1.0)
b, f2, _ = e.render_view(view, 1.0)
ok("dragging a slider: only what shows, the true picture there", f.width() < margin_f.width() and off(a, e._shown(e.doc.composite_view(f, k))) == 0)
ok("…asked again with nothing changed, the same picture (not put together again)", a is b)
time.sleep(0.3)
c, _f, _ = e.render_view(view, 1.0)
ok("…and once it rests, still the same until something changes", c is a)

# ============================================================================ painting on a styled layer
print("== painting on a styled layer")
e.selectLayer(styled["id"])
e.setTool("brush")
e.setBrush("size", 30)
for zoom in (1.0, 0.5, 0.25):
    view = QRectF(100, 80, min(W, 900 / zoom) - 100, min(H, 700 / zoom) - 80)
    e.render_view(view, zoom)
    e.press(150, 300, 1, 0)
    worst = 0
    for s in range(1, 16):
        e.move(150 + s * 40, 300 + (s % 5) * 25, 0)
        img, f, k = e.render_view(view, zoom)
        worst = max(worst, off(img, e._shown(e.doc.composite_view(f, k, e._live[:2]))))
    patchy = e._drag.get("patchy")
    e.release(800, 300, 0)
    ok(f"at {int(zoom * 100)}%: a patch at a time, each frame the true picture (the shadow worked out for the patch)", patchy and worst == 0, (patchy, worst))

# ============================================================================ the sums
print("== the sums")
rng = np.random.default_rng(16)
photo = rng.integers(0, 256, (500, 700, 4), dtype=np.uint8)
photo[..., 3] = np.where(rng.random((500, 700)) < 0.1, rng.integers(0, 256, (500, 700)), 255)
img = ez.array_to_image(photo)
src = ez.image_to_array(img)
for params in ({"hue": 0.2}, {"hue": -0.7, "saturation": 0.5}, {"lightness": 0.4, "hue": 0.1}, {"lightness": -0.6, "saturation": -1}):
    got = ez.image_to_array(ez.apply_adjust_image(img, "colour", params))
    x = src.astype(np.float32) / 255
    want = (np.concatenate([ez.adjust_array(np.where(x[..., 3:] > 0, x[..., :3], 0), "colour", params), x[..., 3:]], axis=2) * 255 + 0.5).astype(np.uint8)
    want = ez.image_to_array(ez.array_to_image(want))
    d = np.abs(got.astype(int) - want.astype(int))
    solid = want[..., 3] == 255
    ok(f"Hue & Saturation {params}: one pass, a shade at most from the per-pixel sums where solid",
       d[solid].max() <= 1 and np.count_nonzero(d) / d.size < 0.001, (d[solid].max(), np.count_nonzero(d) / d.size))
cv2 = ez.cv2
same = True
for trial in range(3):
    mask = rng.random((300, 400)) < [0.5, 0.6, 0.7][trial]
    for x, y in zip(rng.integers(0, 400, 4), rng.integers(0, 300, 4)):
        fast = ez.flood(mask, int(x), int(y))
        ez.cv2 = None
        slow = ez.flood(mask, int(x), int(y))
        ez.cv2 = cv2
        same = same and np.array_equal(fast, slow)
ok("the fill in one pass: the same region as the row-by-row fill (four neighbours)", same)
alpha = rng.integers(0, 256, (120, 160), dtype=np.uint8)
ok("a selection's picture made in one step: the same alpha, white", np.array_equal(ez.alpha_of(ez.alpha_image(alpha)), alpha) and ez.alpha_image(alpha).pixelColor(3, 3).red() == 255)

# ============================================================================ a damaged colour profile
good_icc = bytes(QColorSpace(QColorSpace.NamedColorSpace.SRgb).iccProfile())
broken = ez.new_image(64, 48)
broken.setColorSpace(QColorSpace.fromIccProfile(struct.pack(">I", len(good_icc) + 40) + good_icc[4:]))
data = QByteArray()
buf = QBuffer(data)
buf.open(QIODevice.OpenModeFlag.WriteOnly)
qt_alone = broken.save(buf, "PNG")
ok("a picture with a damaged colour profile (as a damaged WebP gives): Qt alone can't save it, Easel packs it",
   not qt_alone and len(ez.png_bytes(broken, True)) > 0, qt_alone)

# ============================================================================ how long
print("== how long, on 4000 x 3000 at 100% in a 1600 x 1000 window")
e = eu.Easel(False, "")
W, H = 4000, 3000
e.newDoc(W, H, "#FFFFFF")
e.setTool("brush")
e.setBrush("size", 40)


def stroke(y):
    e.press(100, y, 1, 0)
    for s in range(1, 21):
        e.move(100 + s * (W - 200) / 20, y + (40 if s % 2 else -40), 0)
    e.release(W - 100, y, 0)


stroke(H * 0.2)
for s in range(4):
    e.addLayer("pixel")
    stroke(H * (0.3 + 0.1 * s))
e.selectLayer(e.doc.layers[-1]["id"])
e.addAdjustment("colour")
e.setAdjust("hue", 0.2)
e.selectLayer(e.doc.layers[3]["id"])
e.markFx()
e.setFx("shadow", "on", True)
time.sleep(0.3)
view = QRectF((W - 1600) / 2, (H - 1000) / 2, 1600, 1000)


def timed(fn, n):
    fn()
    t = time.perf_counter()
    for _ in range(n):
        fn()
    return (time.perf_counter() - t) * 1000 / n


e.selectLayer(e.doc.layers[2]["id"])
e.render_view(view, 1.0)
e.setTool("move")
e.press(500, 500, 1, 0)
e.move(510, 505, 0)
e.render_view(view, 1.0)
at = [0]


def move_step():
    at[0] += 6
    e.move(510 + at[0], 505 + at[0] // 2, 0)
    e.render_view(view, 1.0)


ms = timed(move_step, 6)
e.release(510, 505, 0)
ok(f"a step of moving a layer: {ms:.0f} ms (it was 142 ms)", ms < 80, f"{ms:.0f} ms")
adj = next(l for l in e.doc.layers if l["kind"] == "adjust")
e.selectLayer(adj["id"])
h = [0.2]


def slider_step():
    h[0] += 0.01
    e.setAdjust("hue", h[0])
    e.render_view(view, 1.0)


ms = timed(slider_step, 5)
ok(f"a step of an adjustment slider: {ms:.0f} ms (it was 140 ms)", ms < 90, f"{ms:.0f} ms")
e.selectLayer(e.doc.layers[3]["id"])
e.setTool("brush")
time.sleep(0.3)
e.render_view(view, 1.0)
e.press(1300, 1500, 1, 0)
e.render_view(view, 1.0)
frames = []
for s in range(1, 21):
    t = time.perf_counter()
    e.move(1300 + s * 60, 1500 + (40 if s % 2 else -40), 0)
    e.render_view(view, 1.0)
    frames.append((time.perf_counter() - t) * 1000)
e.release(2500, 1500, 0)
mean = sum(frames) / len(frames)
ok(f"painting on a layer with a shadow: {mean:.0f} ms a frame (it was over a second)", mean < 60, f"{mean:.0f} ms")
e.setTool("wand")
ms = timed(lambda: (e.press(W * 0.1, H * 0.9, 1, 0), e.release(W * 0.1, H * 0.9, 0), e.deselect()), 2)
ok(f"the magic wand on 12 megapixels: {ms:.0f} ms (it was 409 ms)", ms < 300, f"{ms:.0f} ms")

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
