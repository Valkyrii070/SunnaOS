#!/usr/bin/env python3
"""Easel, round 17 (layer styles as Photoshop has them): bevel and emboss (inner, outer, emboss, pillow), inner glow,
gradient overlay, blends for the styles on a layer, Fill (the layer's own pixels fainter, its styles as they are),
looks to start from, Copy and Paste Style; styles worked out only round what the layer holds. Each new style is
checked for what it does, every window and smaller copy against the whole picture, and the old styles' numbers
against what they were.
Usage: easel_round17_test.py <kit root>   (QT_QPA_PLATFORM=offscreen; not as root)"""
import hashlib
import os
import sys
import tempfile
import time
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root: this test writes and removes files")
home = tempfile.mkdtemp(prefix="easel17-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/data", XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache",
                  QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"))
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
from PySide6.QtCore import QPointF, QRect, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter, QPolygonF  # noqa: E402
app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
import numpy as np  # noqa: E402
import huginn_easel as ez  # noqa: E402
import huginn_easel_more as more  # noqa: E402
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


def arr(img):
    return ez.image_to_array(img).astype(int)


def off(a, b) -> int:
    x, y = arr(a), arr(b)
    return int(np.abs(x - y).max()) if x.shape == y.shape else 999


def shape(w=400, h=240, at=(120, 70, 160, 100), text=False):
    img = QImage(w, h, more.FMT)
    img.fill(0)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    if text:
        p.setPen(QColor("#2C7BE5"))
        f = QFont("DejaVu Sans", 48)
        f.setBold(True)
        p.setFont(f)
        p.drawText(img.rect(), Qt.AlignmentFlag.AlignCenter, "Easel")
    else:
        p.setBrush(QColor("#2C7BE5"))
        p.setPen(QColor(0, 0, 0, 0))
        p.drawRect(*at)
    p.end()
    return img


# ============================================================================ the old styles, as they were
print("== the old styles")
# what the old styles gave before this round (13e851c), as hashes of the picture: kept to the last bit. (Recorded in the
# test system; another NumPy / OpenCV / Qt could round differently, so a mismatch elsewhere is worth a look, not proof.)
OLD = {"shadow": "551fc4710a485494", "glow": "c43f87fcf6514f55", "outside": "21763747b12f866d", "inside": "17b7bd2181657b97",
       "centre": "f4bfb533994bea70", "overlay": "58933be625fe1155", "inner": "5a08c0a0e70b5acf", "all": "5c63d71174d9905e"}
pic = QImage(480, 300, more.FMT)
pic.fill(0)
p = QPainter(pic)
p.setRenderHint(QPainter.RenderHint.Antialiasing)
p.setPen(QColor(0, 0, 0, 0))
p.setBrush(QColor("#2878D0"))
p.drawEllipse(110, 80, 220, 130)
p.setBrush(QColor(224, 160, 48, 200))
p.drawPolygon(QPolygonF([QPointF(300, 60), QPointF(380, 200), QPointF(250, 230)]))
p.end()
differ = []
for key, fx in (("shadow", {"shadow": {"on": True}}), ("glow", {"glow": {"on": True}}), ("outside", {"stroke": {"on": True}}),
                ("inside", {"stroke": {"on": True, "where": "inside"}}), ("centre", {"stroke": {"on": True, "where": "centre"}}),
                ("overlay", {"overlay": {"on": True}}), ("inner", {"inner": {"on": True}}),
                ("all", {"shadow": {"on": True, "spread": 0.3}, "glow": {"on": True}, "stroke": {"on": True, "where": "centre"}, "overlay": {"on": True}, "inner": {"on": True}})):
    got = more.render_fx(pic, {"fx": fx})                    # (kept: its bytes are read from the picture itself)
    if hashlib.sha256(bytes(got.constBits())).hexdigest()[:16] != OLD[key]:
        differ.append(key)
ok("the old styles (shadow, glow, the three outlines, colour overlay, inner shadow, all together) as they were, to the last bit", not differ, differ)
img = shape(text=True)
big = QImage(1200, 900, more.FMT)
big.fill(0)
p = QPainter(big)
p.drawImage(400, 300, img)
p.end()
same = True
for key, fx in (("shadow", {"shadow": {"on": True}}), ("all", {"shadow": {"on": True, "spread": 0.3}, "glow": {"on": True}, "stroke": {"on": True, "where": "centre"},
                                                                 "overlay": {"on": True}, "inner": {"on": True}})):
    small = more.render_fx(img, {"fx": fx})
    whole = more.render_fx(big, {"fx": fx})
    same = same and off(whole.copy(QRect(400, 300, 400, 240)), small) == 0 and arr(whole).sum() == arr(small).sum()
ok("styles worked out only round what the layer holds: the same picture on a canvas nine times bigger", same)

# ============================================================================ what each new style does
print("== the new styles")
sq = shape()
lit = arr(more.render_fx(sq, {"fx": {"bevel": {"on": True, "angle": 120.0, "size": 12.0}}}))
plain = arr(sq)
tl, br = lit[75:90, 125:140, :3].mean(), lit[155:168, 262:276, :3].mean()
ok("bevel: the edge toward the light (top left) is lit, the far one (bottom right) in shade", tl > plain[75:90, 125:140, :3].mean() > br, (tl, br))
ok("…and the middle, flat, is as it was", np.abs(lit[110:130, 180:220] - plain[110:130, 180:220]).max() <= 1)
down = arr(more.render_fx(sq, {"fx": {"bevel": {"on": True, "angle": 120.0, "size": 12.0, "direction": "down"}}}))
ok("…direction Down turns it round (shade at the top left)", down[75:90, 125:140, :3].mean() < plain[75:90, 125:140, :3].mean())
outer = arr(more.render_fx(sq, {"fx": {"bevel": {"on": True, "kind": "outer", "size": 12.0}}}))
ok("an outer bevel is outside the shape, and leaves the shape itself alone",
   outer[60:68, 110:270, 3].max() > 0 and np.array_equal(outer[90:150, 140:260], plain[90:150, 140:260]))
emboss = arr(more.render_fx(sq, {"fx": {"bevel": {"on": True, "kind": "emboss", "size": 12.0}}}))
ok("emboss: inside and out", emboss[60:68, 110:270, 3].max() > 0 and np.abs(emboss[75:90, 125:140] - plain[75:90, 125:140]).max() > 5)
edge = arr(more.render_fx(sq, {"fx": {"innerglow": {"on": True, "colour": "#FFFFFF", "size": 14.0, "blend": "normal"}}}))
centre = arr(more.render_fx(sq, {"fx": {"innerglow": {"on": True, "colour": "#FFFFFF", "size": 14.0, "source": "centre", "blend": "normal"}}}))
ok("inner glow from the edge: brightest at the edge, the middle as it was; only inside the shape",
   edge[72, 200, :3].mean() > edge[120, 200, :3].mean() and np.abs(edge[120, 200] - plain[120, 200]).max() <= 2 and edge[60, 200, 3] == 0)
ok("…from the centre: the other way round", centre[120, 200, :3].mean() > centre[72, 200, :3].mean())
grad = arr(more.render_fx(sq, {"fx": {"gradient": {"on": True, "gradient": "bw", "angle": 90.0}}}))
ok("gradient overlay (black to white, 90°): dark at the bottom of the shape, light at the top, across what the layer holds",
   grad[165, 200, :3].mean() < 40 and grad[72, 200, :3].mean() > 215 and grad[60, 200, 3] == 0, (grad[165, 200], grad[72, 200]))
rev = arr(more.render_fx(sq, {"fx": {"gradient": {"on": True, "gradient": "bw", "angle": 90.0, "reverse": True}}}))
ok("…Reverse turns it round", rev[165, 200, :3].mean() > 215 and rev[72, 200, :3].mean() < 40)
side = arr(more.render_fx(sq, {"fx": {"gradient": {"on": True, "gradient": "bw", "angle": 0.0}}}))
ok("…at 0° it runs left to right", side[120, 125, :3].mean() < 40 and side[120, 275, :3].mean() > 215)

# blends against the layer's own pixels
mul = arr(more.render_fx(sq, {"fx": {"overlay": {"on": True, "colour": "#808080", "blend": "multiply"}}}))
want = (np.array([0x2C, 0x7B, 0xE5]) * 0x80 / 255).round()                 # (#2C7BE5 times 50% grey)
ok("a colour overlay set to Multiply: the layer's colour times the overlay's", np.abs(mul[120, 200, :3] - want).max() <= 2, (mul[120, 200], want))
scr = arr(more.render_fx(sq, {"fx": {"overlay": {"on": True, "colour": "#808080", "blend": "screen"}}}))
cb = np.array([0x2C, 0x7B, 0xE5]) / 255
ok("…Screen: lighter, as screen lightens", np.abs(scr[120, 200, :3] - (cb + 0.502 - cb * 0.502) * 255).max() <= 2, scr[120, 200])
ok("…and only where the layer is", mul[60, 200, 3] == 0 and scr[60, 200, 3] == 0)
cb = np.random.default_rng(1).random((5, 5, 3))
cs = np.random.default_rng(2).random((5, 5, 3))
ok("the blends' sums are W3C's (multiply, screen, overlay, soft light, add, darken, lighten)",
   np.allclose(more._mix("multiply", cb, cs), cb * cs) and np.allclose(more._mix("screen", cb, cs), 1 - (1 - cb) * (1 - cs))
   and np.allclose(more._mix("overlay", cb, cs), np.where(cb <= 0.5, 2 * cb * cs, 1 - 2 * (1 - cb) * (1 - cs)))
   and np.allclose(more._mix("add", cb, cs), np.minimum(1, cb + cs)) and np.allclose(more._mix("darken", cb, cs), np.minimum(cb, cs))
   and np.allclose(more._mix("lighten", cb, cs), np.maximum(cb, cs)) and np.allclose(more._mix("soft", cb, np.full_like(cb, 0.5)), cb))
n1 = more.render_fx(sq, {"fx": {"overlay": {"on": True, "colour": "#AA3311", "opacity": 0.6}}})
n2 = more.render_fx(sq, {"fx": {"overlay": {"on": True, "colour": "#AA3311", "opacity": 0.6, "blend": "normal"}}})
ok("Normal is the old overlay to the last bit", off(n1, n2) == 0)

# Fill
gone = arr(more.render_fx(sq, {"fx": {"fill": {"on": True, "amount": 0.0}, "stroke": {"on": True, "width": 4.0}}}))
ok("Fill 0 with an outline: the outline alone (the shape hollow)", gone[120, 200, 3] == 0 and gone[68, 200, 3] > 200)
over = arr(more.render_fx(sq, {"fx": {"fill": {"on": True, "amount": 0.0}, "overlay": {"on": True, "colour": "#FF0000"}}}))
ok("Fill 0 with a colour overlay: the overlay still fills the shape", over[120, 200, 0] > 250 and over[120, 200, 3] == 255, over[120, 200])
half = arr(more.render_fx(sq, {"fx": {"fill": {"on": True, "amount": 0.5}}}))
ok("Fill 50% on its own: the pixels half there", abs(half[120, 200, 3] - 128) <= 1)

# ============================================================================ in the picture: windows and smaller copies
print("== in the picture")
e = eu.Easel(False, "")
e.newDoc(1200, 800, "#FFFFFF")
e.addLayer("pixel")
lay = e.doc.layer()
p = QPainter(lay["image"])
p.setRenderHint(QPainter.RenderHint.Antialiasing)
p.setBrush(QColor("#2C7BE5"))
p.setPen(QColor(0, 0, 0, 0))
p.drawEllipse(300, 200, 500, 300)
p.end()
e.doc.touch(lay)
e.markFx()
for prop, v in (("on", True), ("kind", "emboss"), ("size", 10.0)):
    e.setFx("bevel", prop, v)
e.setFx("innerglow", "on", True)
e.setFx("gradient", "on", True)
e.setFx("gradient", "angle", 30.0)
e.setFx("fill", "amount", 0.7)
e.setFx("shadow", "on", True)
worst = 0
for k in (1, 2, 4):
    whole = e.doc.composite() if k == 1 else e.doc.composite_small(k)
    for r in (QRect(0, 0, 400, 400), QRect(500, 300, 300, 300), QRect(640, 160, 560, 640)):
        r = ez.aligned(r, k, e.doc.w, e.doc.h)
        got = e.doc.composite_view(r, k)
        rs = QRect(r.x() // k, r.y() // k, got.width(), got.height())
        worst = max(worst, off(got, whole.copy(rs)))
ok("every window, at full size and smaller, is that part of the whole picture (bevel, inner glow, gradient, Fill, shadow)", worst == 0, worst)
e.setTool("brush")
e.setBrush("size", 30)
worst = 0
for zoom in (1.0, 0.5):
    view = QRectF(100, 100, min(1200, 900 / zoom) - 100, min(800, 600 / zoom) - 100)
    e.render_view(view, zoom)
    e.press(350, 300, 1, 0)
    for s in range(1, 10):
        e.move(350 + s * 30, 300 + (s % 3) * 20, 0)
        img, f, k = e.render_view(view, zoom)
        worst = max(worst, off(img, e._shown(e.doc.composite_view(f, k, e._live[:2]))))
    e.release(620, 300, 0)
ok("painting on it: every frame the true picture (a patch at a time)", worst == 0, worst)

# ============================================================================ the sheet's doings
print("== the sheet")
before = dict(e.doc.layer().get("fx") or {})
e.setFx("bevel", "kind", "sideways")
e.setFx("bevel", "hblend", "dissolve")
e.setFx("gradient", "gradient", "nonesuch")
e.setFx("bevel", "highlight", "not a colour")
ok("settings that aren't one of the choices are refused", (e.doc.layer().get("fx") or {}) == before)
e.setFx("bevel", "hblend", "overlay")
e.setFx("gradient", "gradient", "gold")
e.setFx("bevel", "shadowc", "#203040")
fx = e.doc.layer()["fx"]
ok("…ones that are, kept", fx["bevel"]["hblend"] == "overlay" and fx["gradient"]["gradient"] == "gold" and fx["bevel"]["shadowc"] == "#203040")
e.applyStylePreset("neon")
ok("a look replaces the layer's styles with its own", set(k for k, v in e.doc.layer()["fx"].items() if v.get("on")) == {"glow", "innerglow"})
e.undo()
ok("…and Undo brings them back", e.doc.layer()["fx"]["bevel"]["hblend"] == "overlay")
e.copyStyle()
e.addLayer("pixel")
fresh = e.doc.layer()
e.pasteStyle()
ok("Copy Style, Paste Style: the same styles on another layer", fresh["fx"] == e.doc.layer(lay["id"])["fx"] and fresh["fx"] is not e.doc.layer(lay["id"])["fx"])
path = os.path.join(home, "styled.easel")
e.saveAs(path)
e2 = eu.Easel(False, "")
e2.open(path)
ok("saved and opened again: the styles as they were", e2.doc.layer(lay["id"])["fx"] == e.doc.layer(lay["id"])["fx"])
ok("…and the picture the same", off(e2.doc.composite(), e.doc.composite()) == 0)
ora = os.path.join(home, "styled.ora")
e.exportAs(ora, 90)
e3 = eu.Easel(False, "")
e3.open(ora)
ok("exported to OpenRaster: the styles go in as pixels (the picture the same)", off(e3.doc.composite(), e.doc.composite()) <= 2)

# ============================================================================ how long
big = QImage(4000, 3000, more.FMT)
big.fill(0)
p = QPainter(big)
p.setPen(QColor("#2C7BE5"))
f = QFont("DejaVu Sans", 120)
f.setBold(True)
p.setFont(f)
p.drawText(QRect(1200, 1200, 1600, 400), Qt.AlignmentFlag.AlignCenter, "Huginn")
p.end()
t = time.perf_counter()
more.render_fx(big, {"fx": {"shadow": {"on": True}, "bevel": {"on": True}, "innerglow": {"on": True}, "gradient": {"on": True}, "stroke": {"on": True}}})
ms = (time.perf_counter() - t) * 1000
ok(f"five styles on a line of text on 4000 x 3000: {ms:.0f} ms (only round the text)", ms < 900, f"{ms:.0f} ms")

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
