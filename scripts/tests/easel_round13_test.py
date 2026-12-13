#!/usr/bin/env python3
"""Easel, round thirteen: big pictures. The canvas puts together only the window it shows (at the size it shows it),
strokes draw into that window a patch at a time and the frame is kept when they end, layers' small copies follow a
stroke instead of being shrunk again, styles are worked on a window (or on the small copy), and history keeps only
the 256-pixel tiles each step changed. Every one of these is checked against the long way, to the last bit.
Usage: easel_round13_test.py <kit root>   (QT_QPA_PLATFORM=offscreen; as an ordinary user)"""
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("run this as an ordinary user")
KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
home = tempfile.mkdtemp(prefix="easel13-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/d", XDG_CONFIG_HOME=home + "/c", XDG_CACHE_HOME=home + "/cache",
                  QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"), EASEL_CHECK_MIPS="1")
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
from PySide6.QtCore import QRect, QRectF  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QPainter  # noqa: E402

app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
import numpy as np  # noqa: E402

import huginn_easel as ez  # noqa: E402
import huginn_easel_ui as eu  # noqa: E402

passed = failed = 0


def ok(what, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok  ", what, flush=True)
    else:
        failed += 1
        print("FAIL", what, extra, flush=True)


def arr(img):
    return ez.image_to_array(img).astype(np.int16)


def off(a, b):
    return 999 if a.size() != b.size() else int(np.abs(arr(a) - arr(b)).max())


def fresh(w=1800, h=1300):
    e = eu.Easel(False, "")
    e.newDoc(w, h, "#FFFFFF")
    e.setTool("brush")
    e.setBrush("size", 50)
    return e


def stroke(e, pts):
    e.press(*pts[0], 1, 0)
    for p in pts[1:]:
        e.move(*p, 0)
    e.release(*pts[-1], 0)


def zig(x0, x1, y, n=14, amp=40):
    return [(x0 + k * (x1 - x0) / n, y + (amp if k % 2 else -amp)) for k in range(n + 1)]


def busy_picture(e, styled=True, adjust=True):
    """Layers with paint, a Multiply layer, a masked layer, a clipped layer, a group, Luminosity, an adjustment."""
    W, H = e.doc.w, e.doc.h
    for k in range(4):
        e.addLayer("pixel")
        e.setColour("fg", ["#D0402A", "#2A70D0", "#30A050", "#E0C020"][k])
        stroke(e, zig(80, W - 80, 200 + k * (H - 400) / 3))
    L = e.doc.layers
    e.setLayer(L[1]["id"], "blend", "multiply")
    e.selectLayer(L[2]["id"])
    e.addMask("reveal")
    m = L[2]["mask"]
    p = QPainter(m)
    p.fillRect(0, 0, W // 3, H, QColor(0, 0, 0, 0))
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
    p.fillRect(0, 0, W // 3, H, QColor(0, 0, 0))
    p.end()
    e.doc.touch(L[2])
    e.selectLayer(L[4]["id"])
    e.clipLayer()
    e.setLayer(L[3]["id"], "blend", "luminosity")
    if styled:
        e.selectLayer(L[3]["id"])
        e.markFx()
        e.setFx("shadow", "on", True)
        e.setFx("stroke", "on", True)
    if adjust:
        e.selectLayer(e.doc.layers[-1]["id"])
        e.addAdjustment("colour")
        e.setAdjust("hue", 0.2)
        e.addAdjustment("curves") if hasattr(e, "addAdjustment") else None
    e.selectLayer(L[2]["id"])
    return e


# ---------------------------------------------------------------- a window of the picture, at every size
e = busy_picture(fresh())
W, H = e.doc.w, e.doc.h
worst = 0
for k in (1, 2, 4, 8):
    whole = e.doc.composite() if k == 1 else e.doc.composite_small(k)
    for r in (QRect(0, 0, W, H), QRect(333, 517, 901, 455), QRect(W - 300, H - 200, 300, 200), QRect(7, 3, 50, 61), QRect(-50, -50, 400, 300)):
        rr = ez.aligned(r, k, W, H)
        got = e.doc.composite_view(rr, k)
        want = whole.copy(QRect(rr.x() // k, rr.y() // k, got.width(), got.height()))
        worst = max(worst, off(got, want))
ok("a window of the picture is exactly that window of the whole, at every size (blends, masks, clipping, styles, adjustments)", worst == 0, worst)
ok("the window is grown to whole blocks of the small copy", ez.aligned(QRect(5, 6, 10, 10), 4, W, H) == QRect(4, 4, 12, 12))

# a picture with no styles or adjustments too (the plain path), and a group
e2 = busy_picture(fresh(1200, 900), styled=False, adjust=False)
e2.selectLayer(e2.doc.layers[1]["id"])
if hasattr(e2, "groupLayers"):
    e2.groupLayers()
worst = 0
for k in (1, 2, 4):
    whole = e2.doc.composite() if k == 1 else e2.doc.composite_small(k)
    for r in (QRect(100, 100, 500, 400), QRect(0, 0, 1200, 900)):
        rr = ez.aligned(r, k, 1200, 900)
        got = e2.doc.composite_view(rr, k)
        worst = max(worst, off(got, whole.copy(QRect(rr.x() // k, rr.y() // k, got.width(), got.height()))))
ok("…and the same without styles or adjustments", worst == 0, worst)

# ---------------------------------------------------------------- styles on a window, styles on the small copy
L3 = e.doc.layers[3]
full = e.doc.styled_image(L3)
for r in (QRect(300, 200, 600, 400), QRect(0, 0, 200, 150), QRect(W - 220, H - 180, 220, 180)):
    e.doc._win = r
    try:
        got = e.doc._styled_window(L3, r)
    finally:
        e.doc._win = None
    if off(got, full.copy(r)):
        break
ok("a styled layer's window (styled with what the styles reach round it) is exactly that window of it", off(got, full.copy(r)) == 0, off(got, full.copy(r)))
ok("how far a shadow reaches is counted", ez.more.fx_reach(L3) > 14 if hasattr(ez, "more") else __import__("huginn_easel_more").fx_reach(L3) > 14)
import huginn_easel_more as more  # noqa: E402
small = e.doc.composite_small(4)
t = time.time()
e.doc._mip = 4
try:
    fx_small = e.doc._small_styled(L3)
finally:
    e.doc._mip = 0
gap = np.abs(arr(fx_small) - arr(ez.shrink(full, 4)))
ok("styles on the small copy look like the whole styled and shrunk (the same but for a pixel's shift at edges)",
   fx_small.size() == ez.shrink(full, 4).size() and gap.mean() < 1.5 and np.percentile(gap, 99) < 40, (gap.mean(), np.percentile(gap, 99)))
ok("the sizes of styles go down with the copy", abs(more.fx_at(L3, 4)["fx"]["shadow"]["distance"] - more.style_of(L3, "shadow")["distance"] / 4) < 1e-9)

# ---------------------------------------------------------------- the block shrink: a patch is that patch of the whole
img = e.doc.layers[1]["image"]
for k in (2, 4, 8):
    whole = ez.shrink(img, k)
    r = ez.aligned(QRect(613, 389, 517, 401), k, W, H)
    part = ez.shrink(img.copy(r), k)
    if off(part, whole.copy(QRect(r.x() // k, r.y() // k, part.width(), part.height()))):
        break
ok("a patch shrunk on its own is exactly that patch of the whole shrunk", off(part, whole.copy(QRect(r.x() // k, r.y() // k, part.width(), part.height()))) == 0)
edge = ez.aligned(QRect(W - 37, H - 21, 37, 21), 8, W, H)
part = ez.shrink(img.copy(edge), 8)
ok("…at the picture's edges too", off(part, ez.shrink(img, 8).copy(QRect(edge.x() // 8, edge.y() // 8, part.width(), part.height()))) == 0)

# ---------------------------------------------------------------- strokes in the canvas's window
for label, setup in (("plain layers", lambda e: (e.addLayer("pixel"), e.addLayer("pixel"))), ("under an adjustment and styles", lambda e: busy_picture(e))):
    for z in (1.0, 0.45, 0.2):
        e = fresh()
        setup(e)
        e.selectLayer(e.doc.layers[2]["id"])
        e.zoom = z
        view = QRectF(300, 250, 1400 / z, 860 / z)
        e.render_view(view, z)
        pts = zig(500, 1500, 700, 10, 60)
        e.press(*pts[0], 1, 0)
        worst = 0
        for p in pts[1:]:
            e.move(*p, 0)
            img, f, k = e.render_view()
            worst = max(worst, off(img, e.doc.composite_view(f, k, e._live)))
        e.release(*pts[-1], 0)
        img, f, k = e.render_view()
        after = off(img, e.doc.composite_view(f, k))
        ok(f"a stroke, {label}, at {int(z * 100)}%: every frame is the true picture in the window, and so is the frame kept when it ends",
           worst == 0 and after == 0, (worst, after, k))

# locked transparency, a selection, painting on a mask
e = busy_picture(fresh())
e.zoom = 1.0
view = QRectF(300, 250, 1400, 860)
e.render_view(view, 1.0)
lay = e.doc.layers[1]
e.selectLayer(lay["id"])
e.setLayer(lay["id"], "lockAlpha", True)
e.setTool("select")
e.press(400, 300, 1, 0)
e.move(1200, 900, 0)
e.release(1200, 900, 0)
e.setTool("brush")
e.render_view(view, 1.0)
stroke(e, zig(350, 1500, 600, 10, 120))
img, f, k = e.render_view()
ok("a stroke with locked transparency and a selection: the kept frame is the true picture", off(img, e.doc.composite_view(f, k)) == 0)
e.deselect()

# ---------------------------------------------------------------- small copies follow a stroke (EASEL_CHECK_MIPS checks each)
e = busy_picture(fresh(2600, 1900), styled=False)
e.zoom = 0.2
e.render_view(QRectF(0, 0, 2600, 1900), 0.2)
layer = e.doc.layers[1]
e.selectLayer(layer["id"])
before = {key: got[0] for key, got in e.doc._mip_cache.items() if key[0] == layer["id"]}
stroke(e, zig(300, 2300, 950, 12, 80))
after = {key: got[0] for key, got in e.doc._mip_cache.items() if key[0] == layer["id"]}
ok("after a stroke the layer's small copies are brought up to date, not dropped", before and all(after.get(k, (None,))[0] == layer["v"] for k in before), (before, after))
try:
    e.render_view()
    e.doc.composite_small(4)
    good = True
except AssertionError as err:
    good = str(err)
ok("…and each is exactly what shrinking the layer afresh gives", good is True, good)

# ---------------------------------------------------------------- the last picture shown, and when it's stale
e = busy_picture(fresh())
e.zoom = 1.0
view = QRectF(200, 200, 1400, 860)
a, f, k = e.render_view(view, 1.0)
b, _, _ = e.render_view(view, 1.0)
ok("asked again with nothing changed, the canvas's picture isn't put together again", a is b)
changes = [("opacity", lambda: (setattr(e, "_x", 1), e.doc.layers[1].__setitem__("opacity", 0.5))),
           ("hidden", lambda: e.doc.layers[2].__setitem__("visible", False)),
           ("blend", lambda: e.doc.layers[1].__setitem__("blend", "screen")),
           ("adjustment", lambda: next(l for l in e.doc.layers if l["kind"] == "adjust")["params"].__setitem__("hue", 0.5)),
           ("style", lambda: e.doc.layers[3]["fx"]["shadow"].__setitem__("distance", 30)),
           ("mask off", lambda: e.doc.layers[2].__setitem__("maskOn", False))]
stale = []
for name, change in changes:
    prev, _, _ = e.render_view(view, 1.0)
    change()
    now, f, k = e.render_view(view, 1.0)
    if now is prev or off(now, e.doc.composite_view(f, k)) != 0:
        stale.append(name)
ok("a change to how any layer shows, even without a new version, gives a fresh picture", not stale, stale)

# ---------------------------------------------------------------- history in tiles
e = busy_picture(fresh(2048, 1536))
e.setTool("brush")
at = {len(e._undo): e.doc.composite()}                   # the picture at each depth of history (the last thing done at that depth)
ops = [lambda: stroke(e, zig(100, 1900, 300, 10, 50)),
       lambda: (e.selectLayer(e.doc.layers[1]["id"]), stroke(e, zig(100, 900, 900, 8, 40))),
       lambda: e.applyFilter("blur", 0.2),
       lambda: e.addLayer("pixel"),
       lambda: stroke(e, zig(1000, 1900, 1200, 6, 40)),
       lambda: e.setLayer(e.doc.layers[2]["id"], "blend", "screen"),
       lambda: e.selectAll(),
       lambda: e.fillSelection(),
       lambda: e.deselect(),
       lambda: e.deleteLayer(),
       lambda: stroke(e, zig(200, 1800, 600, 12, 60))]
for op in ops:
    op()
    at[len(e._undo)] = e.doc.composite()
depth = len(e._undo)
e._settle_history()
kinds = [type(pic).__name__ if not isinstance(pic, str) else pic for _n, snap in e._undo[:-1] for holder, key in ez._snap_pictures(snap)
         for pic in [holder[key]]]
deltas = [pic for _n, snap in e._undo[:-1] for holder, key in ez._snap_pictures(snap) for pic in [holder[key]] if isinstance(pic, ez.Delta)]
ok("older steps of history keep tiles, or nothing at all, instead of whole pictures (but for selections with none after them)",
   kinds.count("QImage") <= 4 and kinds.count("Delta") >= 5, (kinds.count("QImage"), kinds.count("Delta")))
full_layer = 2048 * 1536 * 4
ok("a stroke's step keeps a fraction of a layer", deltas and min(d.nbytes for d in deltas) < full_layer * 0.5, [d.nbytes // 1000 for d in deltas])
bad = []
while e._undo and len(e._undo) > depth - len(ops):
    e.undo()
    if len(e._undo) in at and off(e.doc.composite(), at[len(e._undo)]):
        bad.append(("undo", len(e._undo)))
while e._redo:
    e.redo()
    if len(e._undo) in at and off(e.doc.composite(), at[len(e._undo)]):
        bad.append(("redo", len(e._undo)))
ok("Undo all the way back and Redo all the way forward: every step exactly as it was", not bad and len(e._undo) == depth, (bad, len(e._undo), depth))
e.historyTo(depth - 6)
mid = off(e.doc.composite(), at[depth - 6]) if depth - 6 in at else 0
e.historyTo(depth)
ok("jumping about in History lands on exactly the right pictures", mid == 0 and off(e.doc.composite(), at[depth]) == 0)
e.historyTo(depth - 4)
there = e.doc.composite()
stroke(e, zig(300, 700, 300, 4, 30))
ok("a new step after going back drops what could be redone", not e._redo and len(e._undo) == depth - 3)
e.undo()
ok("…and that one undoes to where it was exactly", off(e.doc.composite(), there) == 0)
# a gradient clicked without dragging takes its step back off: the step under it must still be good
e.setTool("gradient")
before_click = e.doc.composite()
e.press(100, 100, 1, 0)
e.release(100, 100, 0)
e.undo()
e.redo()
ok("a step taken back off (nothing was done) leaves the history whole", off(e.doc.composite(), before_click) == 0)
# budget
old_budget = eu.history_budget
eu.history_budget = lambda: 1 << 20
e.setTool("brush")
for k in range(12):
    stroke(e, zig(100, 1900, 100 + k * 100, 6, 20))
eu.history_budget = old_budget
ok("past its budget, history keeps at least the last eight steps", len(e._undo) >= 8 and len(e._undo) <= 12, len(e._undo))

# ---------------------------------------------------------------- files: unpacked side by side, the same picture
e = busy_picture(fresh(2400, 1800))
p = home + "/round13.easel"
e.saveAs(p)
want = e.doc.composite()
t = time.time()
e.open(p)
ok("an Easel file opens to the same picture (layers unpacked side by side)", off(e.doc.composite(), want) == 0)
raw = ez.png_bytes(e.doc.layers[2]["image"], True)
ok("OpenCV's unpacking gives exactly Qt's", off(ez.layer_from_png(raw), ez.image_from_bytes(raw)) == 0)
big = fresh(3000, 2000)
calls = []
real_flat = ez.Document.flattened
ez.Document.flattened = lambda self, *a: (calls.append(1), real_flat(self, *a))[1]
try:
    big.doc.tidy()
finally:
    ez.Document.flattened = real_flat
ok("checking a big picture when it opens doesn't put all of it together", not calls)

# ---------------------------------------------------------------- filters in bands
rgba = (np.random.default_rng(3).random((2300, 2000, 4)) * 255).astype(np.uint8)
rgba[..., 3] = 255
ok("Blur and Sharpen in bands on every core give the same picture to the last bit",
   np.array_equal(ez.filter_array(rgba, "blur", 0.4), ez._filter_whole(rgba, "blur", 0.4)) and
   np.array_equal(ez.filter_array(rgba, "sharpen", 0.6), ez._filter_whole(rgba, "sharpen", 0.6)))

# ---------------------------------------------------------------- the canvas item: it asks only when it must
from PySide6.QtQuick import QQuickWindow  # noqa: E402
win = QQuickWindow()
win.resize(1400, 860)
view = eu.EaselView(win.contentItem())
view.setSize(win.size().toSizeF())
e = busy_picture(fresh(4000, 3000))
time.sleep(0.3)                                                # (at rest: its adjustment's slider set a moment ago no longer moving)
asked = []
real = e.render_view
e.render_view = lambda *a, **kw: (asked.append(1), real(*a, **kw))[1]
view.backend = e
view.setZoom(1.0)
from PySide6.QtGui import QImage  # noqa: E402
target = QImage(1400, 860, QImage.Format.Format_ARGB32_Premultiplied)


def draw():
    target.fill(0)
    pp = QPainter(target)
    view.paint(pp)
    pp.end()


draw()
n0 = len(asked)
view._ox -= 120
draw()
view._ox -= 120
draw()
ok("a short pan is drawn from the picture in hand (nothing put together)", len(asked) == n0, len(asked) - n0)
view._ox -= 2000
draw()
ok("a pan past the margin puts the new window together", len(asked) == n0 + 1)
img, f = view._img, view._frame[0]
vis = view._visible().intersected(QRectF(0, 0, 4000, 3000))
ok("what the canvas holds covers what shows", QRectF(f).contains(vis))
view.setZoom(0.2)
draw()
ok("zooming out past a sharpness step puts it together smaller", view._frame[1] == e.mip() and e.mip() > 1)
ok("the window it holds is smaller than the picture at 100% (only what shows, and a margin)", f.width() * f.height() < 4000 * 3000 / 2, (f.width(), f.height()))

shutil.rmtree(home, ignore_errors=True)
print(f"{passed} passed, {failed} failed")
sys.stdout.flush()
os._exit(1 if failed else 0)
