#!/usr/bin/env python3
"""Easel, the bug hunt's findings: Curves that undo, groups in a ring that keep their layers, files that can't ask for
more memory than there is or open damaged without saying so, sliders that are one undo step, "edited" that follows
undo and redo, a fill that only lands on the picture it was made for, filters that don't wrap or change by the second,
Select commands that say when nothing is chosen, and a recovery copy of unsaved work.
Usage: easel_round14_test.py <kit root>   (QT_QPA_PLATFORM=offscreen; not as root)"""
import json, os, sys, tempfile, zipfile  # noqa: E401
from pathlib import Path
KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root: this test writes and removes files")
home = tempfile.mkdtemp(prefix="easel14-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/d", XDG_CONFIG_HOME=home + "/c", QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"))
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
from PySide6.QtGui import QGuiApplication, QPainter, QColor, QImage  # noqa: E402
app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
import numpy as np  # noqa: E402
import huginn_easel as ez, huginn_easel_ui as eu  # noqa: E401,E402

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


def same(a, b):
    return a.size() == b.size() and arr(a).tobytes() == arr(b).tobytes()


# ================================================================ Curves undo, and defaults left alone
default = json.dumps(ez.ADJUST_DEFAULTS["curves"])
e, msgs = fresh()
e.addAdjustment("curves")
before = json.dumps(e.doc.layer()["params"]["curves"])
e.markLayer()
e.setCurve("rgb", [[0, 0], [0.5, 0.9], [1, 1]])
ok("a curve point dragged changes the curve", e.doc.layer()["params"]["curves"]["rgb"] == [[0, 0], [0.5, 0.9], [1, 1]])
e.undo()
ok("Undo brings the curve back as it was", json.dumps(e.doc.layer()["params"]["curves"]) == before, e.doc.layer()["params"]["curves"])
ok("…and the defaults for the next Curves layer are untouched", json.dumps(ez.ADJUST_DEFAULTS["curves"]) == default)
e.addAdjustment("curves")
e.setCurve("rgb", [[0, 0], [0.4, 0.1], [1, 1]])
e.addAdjustment("curves")
ok("a second Curves layer starts from the defaults, not the first one's curve", json.dumps(e.doc.layer()["params"]["curves"]) == json.dumps(ez.ADJUST_DEFAULTS["curves"]["curves"]))
n = len(e._undo)
e.setCurve("rgb", [[0, 0], [1], "junk", None, [0.5, "x"], [1, 1]])
ok("broken curve points are passed over (no error)", e.doc.layer()["params"]["curves"]["rgb"] == [[0, 0], [1, 1]])
e.setCurve("rgb", None)
ok("…and a curve that isn't a list changes nothing", len(e._undo) == n)

# ================================================================ groups in a ring
d = ez.Document(40, 30, "#FFFFFF")
a = ez.new_layer("group", "A")
b = ez.new_layer("group", "B")
px = ez.new_layer("pixel", "Inside", 40, 30)
a["group"], b["group"], px["group"] = b["id"], a["id"], a["id"]
d.layers = [px, a, b]
d.tidy()
ok("groups inside each other in a ring: every layer is kept", {l["name"] for l in d.layers} == {"Inside", "A", "B"}, [l["name"] for l in d.layers])
ok("…and the picture still has layers to draw", len(d.layers) == 3 and d.flattened().width() == 40)

# ================================================================ files: sizes, damage, the manifest
src, _ = fresh(60, 40)
p = QPainter(src.doc.layer()["image"])
p.fillRect(5, 5, 20, 20, QColor("#E5484D"))
p.end()
src.doc.touch(src.doc.layer())
good = Path(home) / "good.easel"
src.doc.save_easel(str(good))
lid = src.doc.layer()["id"]


def rewrite(target, change):
    with zipfile.ZipFile(good) as zin, zipfile.ZipFile(target, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            data = change(item.filename, data)
            if data is not None:
                zout.writestr(item.filename, data)


huge = QImage(4, 4, QImage.Format.Format_ARGB32)
huge.fill(0)
raw = bytearray(ez.png_bytes(huge))
raw[16:20], raw[20:24] = (40000).to_bytes(4, "big"), (40000).to_bytes(4, "big")      # it says it's 40000 × 40000
bigf = Path(home) / "big.easel"
rewrite(bigf, lambda name, data: bytes(raw) if name == f"layers/{lid}.png" else data)
try:
    ez.open_any(str(bigf))
    ok("a layer that says it's 40000 pixels a side is refused before it's unpacked", False)
except ValueError as err:
    ok("a layer that says it's 40000 pixels a side is refused before it's unpacked", "40,000" in str(err), str(err))
bad = Path(home) / "damaged.easel"
rewrite(bad, lambda name, data: data[:40] if name == f"layers/{lid}.png" else data)
e, msgs = fresh()
e.open(str(bad))
ok("a damaged layer: the picture opens", e.doc is not None and e.doc.w == 60)
ok("…and it says which layer is blank", any("damaged" in m for m in msgs), msgs)
listy = Path(home) / "list.easel"
rewrite(listy, lambda name, data: b"[1, 2]" if name == "manifest.json" else data)
try:
    ez.Document.load_easel(str(listy))
    ok("a manifest that's a list: refused as not an Easel picture", False)
except ValueError:
    ok("a manifest that's a list: refused as not an Easel picture", True)
newer = Path(home) / "newer.easel"
rewrite(newer, lambda name, data: json.dumps(dict(json.loads(data), version=99)).encode() if name == "manifest.json" else data)
try:
    ez.Document.load_easel(str(newer))
    ok("a picture from a newer Easel is refused with a reason", False)
except ValueError as err:
    ok("a picture from a newer Easel is refused with a reason", "newer" in str(err))
odd = Path(home) / "odd.easel"
rewrite(odd, lambda name, data: json.dumps(dict(json.loads(data), dpi="lots")).encode() if name == "manifest.json" else data)
ok("a dpi that isn't a number is 72", ez.Document.load_easel(str(odd)).dpi == 72)
d = ez.Document(20, 20, "#FFFFFF")
adj = ez.new_layer("adjust", "Light", 20, 20)
adj["adjust"], adj["params"] = "light", {"brightness": "red", "contrast": 0.2}
d.layers.append(adj)
d.tidy()
ok("an adjustment's number given as a colour is dropped (it would crash every redraw)", "brightness" not in d.layers[-1]["params"] and d.layers[-1]["params"]["contrast"] == 0.2)
ok("…and the picture draws", d.flattened().width() == 20)
sm = ez.new_layer("smart", "Photo", 20, 20)
sm["source"] = QImage()
d.layers.append(sm)
d.tidy()
ok("a smart object whose picture is gone is kept (blank, to mend), not dropped", any(l["name"] == "Photo" for l in d.layers))
try:
    ez.array_to_image(np.zeros((4, 4, 2), np.uint8))
    ok("two channels aren't read as four", False)
except ValueError:
    ok("two channels aren't read as four", True)
try:
    ez._channel(b"\0\0" + b"\0" * 10, 0, 12, 30000, 30000)
    ok("a Photoshop layer 30000 pixels a side is refused before anything is set aside", False)
except ValueError:
    ok("a Photoshop layer 30000 pixels a side is refused before anything is set aside", True)
ok("true isn't a number in a file", ez._number(True, 0, 10, 5) == 5 and ez._number(3, 0, 10, 5) == 3)

# ================================================================ colour: a wide-gamut photo keeps its profile (the colour round:
# Easel manages colour now, so its numbers are kept and it's shown through its profile); exports say what they are
from PySide6.QtGui import QColorSpace  # noqa: E402
import huginn_colour  # noqa: E402
p3 = QImage(8, 8, QImage.Format.Format_RGB32)
p3.fill(QColor(40, 200, 60))
p3.setColorSpace(QColorSpace(QColorSpace.NamedColorSpace.DisplayP3))
p3f = Path(home) / "p3.png"
p3.save(str(p3f))
doc = ez.open_any(str(p3f))
px = doc.layers[0]["image"].pixelColor(4, 4)
ok("a Display P3 photo opens as Display P3, its numbers kept", doc.icc is not None and (px.red(), px.green(), px.blue()) == (40, 200, 60), (px.red(), px.green(), px.blue()))
shown = QColor(huginn_colour.to_srgb(doc.layers[0]["image"], doc.icc).pixel(4, 4))
ok("…shown through its profile (its green is greener in sRGB numbers)", shown.green() > 200 and shown.red() < 40, shown.getRgb())
outp = Path(home) / "out.png"
doc.export(str(outp))
back = QImage(str(outp))
ok("…and an export says its colours are Display P3", back.colorSpace().isValid() and back.colorSpace().primaries() == QColorSpace.Primaries.DciP3D65)
plain = ez.Document(8, 8)
plain.export(str(Path(home) / "plain.png"))
ok("a picture without a profile exports saying sRGB", QImage(str(Path(home) / "plain.png")).colorSpace() == QColorSpace(QColorSpace.NamedColorSpace.SRgb))
doc.dpi = 300
doc.export(str(outp))
ok("…and keeps the picture's print size (300 dpi)", round(QImage(str(outp)).dotsPerMeterX() * 0.0254) == 300)

# ================================================================ a new picture no larger than a stroke can work on
e, msgs = fresh()
e.newDoc(16384, 16384, "#FFFFFF")
ok("New 16384 × 16384: made the largest Easel makes, the same shape, and said", e.doc.w * e.doc.h <= ez.NEW_AREA and e.doc.w == e.doc.h and any("megapixels" in m for m in msgs),
   (e.doc.w, e.doc.h))
e.newDoc(300, 200, "#FFFFFF")

# ================================================================ sliders: one undo step a drag
e, msgs = fresh()
l = e.doc.layer()
n = len(e._undo)
for v in (0.9, 0.8, 0.7, 0.6):
    e.setLayer(l["id"], "opacity", v)
ok("a layer's opacity dragged: one step of undo", len(e._undo) == n + 1, len(e._undo) - n)
e.undo()
ok("…and Undo takes it back", e.doc.layer(l["id"])["opacity"] == 1.0)
e.addAdjustment("light")
n = len(e._undo)
for v in (0.1, 0.2, 0.3):
    e.setAdjust("brightness", v)
ok("an adjustment's slider dragged: one step", len(e._undo) == n + 1)
e.undo()
ok("…which Undo takes back", e.doc.layer()["params"].get("brightness", 0) == 0)

# ================================================================ "edited" follows the picture
e, msgs = fresh()
path = Path(home) / "kept.easel"
e.saveAs(str(path))
ok("saved: not edited", not e.dirty)
e.addLayer("pixel")
ok("a change: edited", e.dirty)
e.undo()
ok("undone back to what was saved: not edited", not e.dirty)
e.redo()
ok("redone: edited", e.dirty)
e.undo()
e.redo()
e.undo()
ok("…and back again: not edited", not e.dirty)
ok("a layer id that isn't there is no layer (not the last one)", e.doc.layer("no-such-layer") is None)

# ================================================================ a fill made for another state of the picture
e, msgs = fresh()
l = e.doc.layer()
e._took_fill((l["id"], "image", np.zeros((150, 200, 4), np.uint8), e.doc, e._sid - 1))
ok("a fill that finishes after the picture changed is left out, and it's said", not same(l["image"], ez.array_to_image(np.zeros((150, 200, 4), np.uint8)))
   and any("changed while it was being filled" in m for m in msgs), msgs)

# ================================================================ filters
img = np.zeros((20, 60, 4), np.uint8)
img[..., 3] = 255
img[:, 55:, :3] = 255
out = ez.filter_array(img, "motion", 0.6)
ok("a strong motion blur doesn't bring the right edge round to the left", int(out[:, :5, :3].max()) == 0, int(out[:, :5, :3].max()))
grey = np.full((40, 40, 4), 128, np.uint8)
ok("noise: the same picture and amount give the same grain", np.array_equal(ez.filter_array(grey, "noise", 0.5), ez.filter_array(grey, "noise", 0.5)))

# ================================================================ Select commands with nothing chosen
e, msgs = fresh()
n = len(e._undo)
e.feather(10)
ok("Feather with nothing chosen: said", any("Choose part of the picture" in m for m in msgs))
e.invertSelection()
ok("Invert with nothing chosen: no empty undo step", len(e._undo) == n)
e.selectAll()
n = len(e._undo)
e.feather(0)
ok("Feather 0: no step, nothing softened", len(e._undo) == n)

# ================================================================ shapes keep their gradient through Rotate Canvas
e, msgs = fresh()
e.addLayer("vector")
lay = e.doc.layer()
lay["shapes"] = [{"id": "s1", "type": "rect", "x": 10, "y": 10, "w": 50, "h": 30, "fill": "#FF0000", "fill2": "#0000FF", "gkind": "radial", "gangle": 30, "hidden": True,
                  "stroke": "", "width": 0, "opacity": 1}]
e.doc.touch(lay)
e.transformCanvas("cw")
s = e.doc.layer(lay["id"])["shapes"][0]
ok("Rotate Canvas keeps a shape's gradient kind and whether it's hidden", s.get("gkind") == "radial" and s.get("hidden") is True, s)

# ================================================================ a recovery copy of unsaved work
e, msgs = fresh()
e.addLayer("pixel")
e._autosave()
e.leaving()                                                 # (it's written in the background: waited for here)
copies = list(eu.RECOVERY.glob("*.easel"))
ok("unsaved changes: a recovery copy is made (not over the picture's own file)", len(copies) == 1 and not e.doc.path, (copies, e.doc.path))
e2 = eu.Easel(False, "")
ok("Easel started again: the copy is offered", len(e2.recoverable) == 1, e2.recoverable)
e2.recover(e2.recoverable[0]["path"])
ok("…opened, it has its layers and is unsaved", e2.doc is not None and len(e2.doc.layers) == len(e.doc.layers) and e2.dirty)
e2.saveAs(str(Path(home) / "recovered.easel"))
ok("…and saving it throws the copy away", not list(eu.RECOVERY.glob(f"{copies[0].stem}.*")))
e3, _ = fresh()
e3.addLayer("pixel")
e3._autosave()
e3.closeDoc()
e3.leaving()
ok("a picture closed on purpose leaves no copy", not list(eu.RECOVERY.glob("*.easel")))

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
