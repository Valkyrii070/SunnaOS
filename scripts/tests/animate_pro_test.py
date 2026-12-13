#!/usr/bin/env python3
"""Animate's pro round (asked for 2026-12-03: "catch the animation app up to the other pro apps, but make it easy to
pick up", for artists and storytellers making cartoons and anime): the version 2 file (and version 1 brought up to
date); easing from wind-up to spring and curves of your own; Morph tweens; motion paths; symbols with timelines of
their own; folders and layer opacity; the camera; pressure strokes; the paint bucket (gaps closed, holes kept, colour
changed in place); the pen; the eyedropper; runs of frames copied, pasted, emptied, removed, reversed, held on twos,
dragged along; labels; frame by frame on twos; Make It Move; sound layers (waveform, mixed into video); the exports
for games and the web (sprite sheet with JSON and Godot SpriteFrames, WebP, APNG, SVG, see-through); the start
screen, starter scenes, recent files and the first-run tips; and the window (demo).
Usage: animate_pro_test.py <kit root>  (not as root)"""
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else ".").resolve()
WINDOW = "--window" in sys.argv
if os.geteuid() == 0:
    sys.exit("not as root")
home = tempfile.mkdtemp(prefix="animate-pro-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/d", XDG_CONFIG_HOME=home + "/c", XDG_CACHE_HOME=home + "/cache",
                  QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"))
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
from PySide6.QtCore import QEvent, QEventLoop, QPointF, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage, QMouseEvent  # noqa: E402

if not WINDOW:
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])

passed = failed = 0


def ok(what, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok  ", what)
    else:
        failed += 1
        print("FAIL", what, extra)


def settle(ms=200, until=None):
    loop = QEventLoop()
    if until is not None:
        t = QTimer()
        t.timeout.connect(lambda: until() and loop.quit())
        t.start(50)
    QTimer.singleShot(ms, loop.quit)
    loop.exec()
    return until() if until else None


def px(img: QImage, x: int, y: int) -> str:
    return QColor(img.pixel(x, y)).name()


def shape(sid, kind, **kw):
    return dict({"id": sid, "kind": kind, "x": 0, "y": 0, "rot": 0, "sx": 1, "sy": 1, "opacity": 1, "fill": "", "stroke": "", "sw": 0}, **kw)


def model_checks():
    import huginn_animate as an
    import huginn_animate_doc as ad
    import huginn_animate_fill as af

    # ---- the file
    old = {"format": "huginn-animate-1", "w": 640, "h": 360, "fps": 12, "length": 24,
           "layers": [{"id": "L1", "name": "One", "keys": [{"frame": 0, "shapes": [shape("s1", "rect", w=10, h=10, fill="#000000")]}]}]}
    d = ad.clean(old)
    ok("a version 1 file opens, brought up to date (a drawing layer, full opacity, no folder, drawn on ones)",
       d["format"] == ad.FORMAT and d["layers"][0]["kind"] == "art" and d["layers"][0]["opacity"] == 1 and d["layers"][0]["parent"] == ""
       and d["step"] == 1 and d["symbols"] == {})
    raw = {"format": ad.FORMAT, "step": 9, "layers": [
        {"id": "C1", "kind": "camera", "keys": [{"frame": 0, "cam": {"x": 1, "y": 2, "zoom": 999, "rot": 0}}]},
        {"id": "C2", "kind": "camera", "keys": []},
        {"id": "F1", "kind": "folder", "parent": "F1"},
        {"id": "S1", "kind": "sound", "sound": {"file": "/x.wav", "start": -4, "volume": 9}},
        {"id": "L1", "kind": "art", "parent": "nope", "opacity": 7, "keys": [{"frame": 0, "ease": "custom", "curve": [9, 9, -9, -9], "label": "x" * 99,
                                                                             "path": [[0, 0], [10, "a"]], "shapes": [shape("a", "path", pts=[[0, 0], [1, 1]], pw=[0.5, 9, 3], _t=5)]}]}],
           "symbols": {"y1": {"name": "Walk", "length": 0, "layers": [{"id": "L1", "kind": "camera"}, {"id": "L2", "keys": [{"frame": 5, "shapes": []}]}]}}}
    d = ad.clean(raw)
    kinds = [la["kind"] for la in d["layers"]]
    la = d["layers"][-1]
    k0 = la["keys"][0]
    ok("…and one that's odd, made safe: one camera, zoom in range, a folder not in itself, sound starting at 0 at most twice as loud",
       kinds == ["camera", "folder", "sound", "art"] and d["layers"][0]["keys"][0]["cam"]["zoom"] == 20 and d["layers"][1]["parent"] == ""
       and d["layers"][2]["sound"] == {"file": "/x.wav", "start": 0, "volume": 2} and d["step"] == 4, kinds)
    ok("…a layer's folder must be one, opacity 0–1, a curve in range, labels short, nothing of the app's own kept, widths matching points",
       la["parent"] == "" and la["opacity"] == 1 and k0["curve"] == [1, 2, 0, -1] and len(k0["label"]) == 60 and "_t" not in k0["shapes"][0]
       and "pw" not in k0["shapes"][0] and k0["path"] == [[0, 0], [10, 0]], (la, k0))
    sym = d["symbols"]["y1"]
    ok("…a symbol keeps no camera, and is as long as its keyframes", [x["kind"] for x in sym["layers"]] == ["art"] and sym["length"] == 6, sym)

    # ---- easing
    e = {h: [ad.ease(t / 10, h) for t in range(11)] for h in ad.EASES if h != "custom"}
    ok("easing: wind up backs up first, overshoot goes past, bounce and spring both end where they're going",
       min(e["anticipate"]) < 0 and max(e["back"]) > 1 and abs(e["bounce"][-1] - 1) < 1e-9 and abs(e["elastic"][-1] - 1) < 1e-9 and e["linear"][5] == 0.5)
    ok("…a curve of your own (CSS's cubic-bezier: ease is slow, fast, slow)", abs(ad.ease(0.5, "custom", [0.25, 0.1, 0.25, 1]) - 0.8024) < 0.01
       and abs(ad.ease(0.5, "custom", [0, 0, 1, 1]) - 0.5) < 1e-3)

    # ---- Morph tweens
    circ = shape("m1", "ellipse", x=100, y=100, w=100, h=100, fill="#FF0000")
    box = shape("m2", "rect", x=300, y=100, w=60, h=60, fill="#0000FF")
    morph = {"kind": "art", "keys": [{"frame": 0, "tween": "shape", "ease": "linear", "shapes": [circ]}, {"frame": 10, "tween": "", "ease": "linear", "shapes": [box]}]}
    m = ad.shapes_at(morph, 5)[0]
    ok("a Morph tween: a circle halfway to a square, half-way across, the colour between, as one outline",
       m["kind"] == "path" and len(m["pts"]) == ad.MORPH_POINTS and abs(m["x"] - 200) < 1e-6 and m["fill"] in ("#800080", "#7f007f", "#800080".lower()) and m["closed"], m["fill"])
    span = max(q[0] for q in m["pts"]) - min(q[0] for q in m["pts"])
    ok("…its size between the two", 65 < span < 95, span)
    morph["keys"][1]["shapes"].append(shape("m3", "rect", x=0, y=0, w=10, h=10, fill="#000000"))
    out = ad.shapes_at(morph, 5)
    ok("…a drawing with no partner fades in", len(out) == 2 and abs(out[1]["opacity"] - 0.5) < 1e-6)

    # ---- motion paths
    ball = shape("b", "ellipse", w=10, h=10, fill="#000000")
    arc = {"kind": "art", "keys": [{"frame": 0, "tween": "motion", "ease": "linear", "path": [[0, 0], [100, -100], [200, 0]], "orient": True, "shapes": [dict(ball, x=0, y=0)]},
                                   {"frame": 10, "tween": "", "ease": "linear", "shapes": [dict(ball, x=200, y=0)]}]}
    mid = ad.shapes_at(arc, 5)[0]
    ok("a motion path: halfway, it's at the top of the arc (not on the straight line between), turned along it (from heading up-right to across)",
       abs(mid["x"] - 100) < 8 and mid["y"] < -50 and 20 < mid["rot"] < 60, (mid["x"], mid["y"], mid["rot"]))
    ok("…and it starts and ends where the keyframes put it", ad.shapes_at(arc, 0)[0]["x"] == 0 and ad.shapes_at(arc, 10)[0]["x"] == 200)

    # ---- symbols, folders, the camera
    doc = ad.new_doc(400, 300, 12)
    blue = shape("e1", "rect", w=50, h=50, fill="#0000FF")
    doc["symbols"] = {"y1": {"name": "Blink", "length": 4, "layers": [ad.new_layer("L1", "L")]}}
    doc["symbols"]["y1"]["layers"][0]["keys"] = [ad.new_key(0, [blue]), ad.new_key(2, [])]
    inst = shape("i1", "symbol", x=100, y=100, sym="y1", play="loop", first=0)
    doc["layers"][0]["keys"] = [ad.new_key(0, [inst]), ad.new_key(3, [dict(inst, x=110)])]
    seen = [px(ad.frame_image(doc, f), 105 if f >= 3 else 100, 100) for f in range(6)]
    ok("a symbol plays its own timeline where it's placed (and carries on through the keyframes it's moved in)",
       seen == ["#0000ff", "#0000ff", "#ffffff", "#ffffff", "#0000ff", "#0000ff"], seen)
    inst_once = dict(inst, play="once", first=1)
    doc["layers"][0]["keys"] = [ad.new_key(0, [inst_once])]
    ok("…played once it stays on its last frame; still, on the one it's set to", px(ad.frame_image(doc, 9), 100, 100) == "#ffffff"
       and ad.symbol_frame(doc["symbols"]["y1"], dict(inst, play="still", first=1, _t=7)) == 1)
    doc["symbols"]["y1"]["layers"][0]["keys"][0]["shapes"].append(shape("self", "symbol", sym="y1"))
    ok("…a symbol put inside itself is drawn a few deep, then stops (no hang)", px(ad.frame_image(doc, 0), 100, 100) == "#0000ff")
    doc["symbols"]["y1"]["layers"][0]["keys"][0]["shapes"].pop()
    folder = ad.new_layer("F1", "Folder", "folder")
    doc["layers"][0]["parent"] = "F1"
    doc["layers"].insert(0, folder)
    folder["opacity"] = 0.5
    c = QColor(ad.frame_image(doc, 0).pixel(100, 100))
    ok("a folder fades what's in it", 100 < c.red() < 160 and c.blue() == 255, c.name())
    folder["visible"] = False
    ok("…and hides it", px(ad.frame_image(doc, 0), 100, 100) == "#ffffff")
    folder["visible"] = True
    folder["opacity"] = 1
    cam = ad.new_layer("C1", "Camera", "camera")
    cam["keys"] = [dict(ad.new_key(0), tween="motion", cam={"x": 100, "y": 100, "zoom": 2, "rot": 0}), dict(ad.new_key(10), cam={"x": 200, "y": 150, "zoom": 1, "rot": 0})]
    doc["layers"].insert(0, cam)
    ok("the camera: what it frames fills the picture (at 2×, the blue square fills the middle)", px(ad.frame_image(doc, 0), 200, 150) == "#0000ff"
       and px(ad.frame_image(doc, 0), 200 + 40, 150) == "#0000ff" and px(ad.frame_image(doc, 0), 200 + 60, 150) == "#ffffff")
    c5 = ad.cam_at(doc, 5)
    ok("…tweened, zooming at an even pace", abs(c5["x"] - 150) < 1e-6 and abs(c5["zoom"] - math.sqrt(2)) < 1e-6, c5)
    ok("…and switched off (hidden), the whole stage", px(ad.frame_image(doc, 0, camera=False), 200, 150) == "#ffffff")

    # ---- pressure
    pw = shape("w", "path", x=100, y=100, pts=[[x, 0] for x in range(-60, 61, 5)], pw=[max(0.1, 1 - abs(x) / 60) for x in range(-60, 61, 5)], stroke="#000000", sw=24)
    b = ad.bounds(pw)
    ok("a pressure stroke: thick where pressed, thin at the ends", 20 < b.height() < 28 and ad.hit(pw, 100, 110, 0) and not ad.hit(pw, 158, 110, 0), b)

    # ---- the paint bucket (it needs OpenCV: without it, these are passed over and said so, not failed)
    try:
        import cv2  # noqa: F401
        have_cv = True
    except ImportError:
        have_cv = False
        print("skip the paint bucket's checks: OpenCV (python3-opencv) isn't installed")
    if have_cv:
        ring = shape("r", "ellipse", x=200, y=150, w=200, h=160, stroke="#000000", sw=6)
        eye = shape("eye", "ellipse", x=200, y=150, w=40, h=40, stroke="#000000", sw=4)
        layers = [dict(ad.new_layer("L1", "Lines"), keys=[ad.new_key(0, [ring, eye])])]
        s, said = af.bucket(400, 300, layers, 0, {}, 130, 150, "#FF0000", "small")
        ok("the paint bucket: the space between the lines, with the eye left open as a hole", s is not None and s["bucket"] and len(s["subs"]) == 1 and said == "", said)
        layers[0]["keys"][0]["shapes"].insert(0, dict(s, id="f"))
        doc2 = dict(ad.new_doc(400, 300), layers=layers)
        img = ad.frame_image(doc2, 0)
        ok("…coloured right up under the line (no pale edge) and not in the eye", px(img, 130, 150) == "#ff0000" and px(img, 200, 150) == "#ffffff"
           and QColor(img.pixel(103, 150)).red() > 200 and QColor(img.pixel(103, 150)).green() < 60, (px(img, 130, 150), px(img, 200, 150), px(img, 103, 150)))
        gappy = shape("g", "path", x=200, y=150, closed=False, stroke="#000000", sw=4, smooth=False,
                      pts=[[80 * math.cos(math.radians(a)), 80 * math.sin(math.radians(a))] for a in range(8, 361, 8)])
        gl = [dict(ad.new_layer("L1", "L"), keys=[ad.new_key(0, [gappy])])]
        s_none, said_none = af.bucket(400, 300, gl, 0, {}, 200, 150, "#00FF00", "none")
        s_small, said_small = af.bucket(400, 300, gl, 0, {}, 200, 150, "#00FF00", "medium")
        ok("…a gap in the lines leaks out to the edges (and says so) unless gaps are closed", s_none is not None and "edges" in said_none and s_small is not None and said_small == "",
           (said_none, said_small))
        thick = [dict(ad.new_layer("L1", "L"), keys=[ad.new_key(0, [shape("t", "line", x=200, y=150, dx=300, dy=0, stroke="#000000", sw=30)])])]
        got, why = af.bucket(400, 300, thick, 0, {}, 200, 150, "#FF0000", "none")
        ok("…on a line it says so", got is None and "line" in why, why)

    # ---- the app
    a = an.Animate()
    ok("a new window starts on the start screen", a.showStart is True)
    a.startFrom("anime")
    ok("Anime & Cartoons: 1920 × 1080 at 24, drawn on twos, onion skin on", a.stageW == 1920 and a.fps == 24 and a.step == 2 and a.onion and not a.showStart)
    a._doc = an.new_doc(320, 180, 12)
    a._doc["step"] = 2
    stage = an.AnimStage()
    stage.setWidth(320 + 48)
    stage.setHeight(180 + 48)
    stage.backend = a

    def press(kind, x, y, mods=Qt.KeyboardModifier.NoModifier, button=Qt.MouseButton.LeftButton):
        ev = QMouseEvent({"press": QEvent.Type.MouseButtonPress, "move": QEvent.Type.MouseMove, "release": QEvent.Type.MouseButtonRelease,
                          "double": QEvent.Type.MouseButtonDblClick}[kind],
                         QPointF(x + 24, y + 24), QPointF(x + 24, y + 24), button, Qt.MouseButton.NoButton if kind == "release" else button, mods)
        {"press": stage.mousePressEvent, "move": stage.mouseMoveEvent, "release": stage.mouseReleaseEvent, "double": stage.mouseDoubleClickEvent}[kind](ev)

    def drag(points, mods=Qt.KeyboardModifier.NoModifier):
        press("press", *points[0], mods)
        for q in points[1:]:
            press("move", *q, mods)
        press("release", *points[-1], mods)

    def keys(i=None):
        return [k["frame"] for k in a._layers()[a._layer if i is None else i]["keys"]]

    a.setTool("brush")
    drag([(20 + i * 6, 40 + (i % 3)) for i in range(16)])
    st = a._layers()[0]["keys"][0]["shapes"][-1]
    ok("a mouse line tapers at both ends", st.get("pw") and st["pw"][0] < 0.6 and st["pw"][-1] < 0.6 and max(st["pw"]) == 1.0, st.get("pw"))
    a.setSmoothing(10)
    drag([(20, 100), (40, 140), (60, 100)])
    st = a._layers()[0]["keys"][0]["shapes"][-1]
    ok("smoothing evens a line out (and it still ends where the pointer lifted)", abs(st["x"] + max(q[0] for q in st["pts"]) - 60) < 1.5, st["pts"][-3:])
    a.setSmoothing(3)

    # the pen: a closed curve
    a.setTool("pen")
    press("press", 100, 40)
    press("release", 100, 40)
    press("press", 150, 40)
    press("move", 170, 60)
    press("release", 170, 60)
    press("press", 130, 90)
    press("release", 130, 90)
    press("press", 100.5, 40.5)
    pen_shape = a._layers()[0]["keys"][0]["shapes"][-1]
    ok("the pen: corners, a curve where it was dragged, closed by clicking the first point", pen_shape["kind"] == "path" and pen_shape["closed"]
       and len(pen_shape["pts"]) == 3 and len(pen_shape["c"]) == 3 and pen_shape["c"][0][2:] != pen_shape["pts"][1], pen_shape)
    a.setColour("fill", "#123456")
    a.setTool("picker")
    a.setColour("fill", "#FFFFFF")
    press("press", 1, 1)
    ok("the eyedropper takes the colour under it", a.fill == "#ffffff")
    a.pick_at(120, 55)
    ok("…from a drawing (the pen's shape, filled as it was drawn)", a.fill == "#43d9b8", a.fill)

    # handles: stretch one way, flip
    a.setTool("rect")
    drag([(200, 100), (260, 140)])
    rid = a._layers()[0]["keys"][0]["shapes"][-1]["id"]
    a.setTool("select")
    press("press", 230, 120)
    press("release", 230, 120)
    k_, _, _ = stage._fit()
    h = stage._handles(a.chosen_shapes()[0], k_, a.lib())
    drag([(h["r"].x(), h["r"].y()), (h["r"].x() + 30, h["r"].y())])
    r = next(s for s in a._layers()[0]["keys"][0]["shapes"] if s["id"] == rid)
    ok("a side handle stretches it one way only", 1.3 < r["sx"] < 2.2 and r["sy"] == 1, (r["sx"], r["sy"]))
    a.flip("h")
    r = next(s for s in a._layers()[0]["keys"][0]["shapes"] if s["id"] == rid)
    ok("…and Flip mirrors it", r["sx"] < 0)

    # frames: copy, paste, empty, remove, reverse, hold, move; labels; frame by frame
    a._doc = an.new_doc(320, 180, 12)
    a._layer, a._frame, a._sel = 0, 0, []
    for f in (0, 1, 2, 3):
        a._frame = f
        a.setTool("rect")
        drag([(10 + f * 20, 10), (25 + f * 20, 25)])
    ok("four drawings, one a frame", keys() == [0, 1, 2, 3])
    a.selectFrames(0, 0, 3)
    a.holdFrames(2)
    ok("held on twos: each lasts two frames, and the run is chosen again", keys() == [0, 2, 4, 6] and a.frameRange == {"layer": 0, "from": 0, "to": 7}, (keys(), a.frameRange))
    a.reverseFrames()
    firsts = [len(k["shapes"]) for k in a._layers()[0]["keys"]]
    ok("reversed: the last drawing first (and after the run, what showed there carries on)", keys() == [0, 2, 4, 6, 8] and firsts == [4, 3, 2, 1, 4], (keys(), firsts))
    a.undo()
    a.selectFrames(0, 2, 3)
    a.copyFrames()
    a.goTo(8)
    a.pasteFrames()
    ok("copied and pasted further along (and the paste is chosen)", 8 in keys() and len(a._layers()[0]["keys"][keys().index(8)]["shapes"]) == 2
       and a.frameRange["from"] == 8, keys())
    ids_a = {s["id"] for s in a._layers()[0]["keys"][1]["shapes"]}
    ids_b = {s["id"] for s in a._layers()[0]["keys"][keys().index(8)]["shapes"]}
    ok("…as drawings of their own", not ids_a & ids_b)
    a.selectFrames(0, 8, 9)
    a.moveFrames(4, False)
    ok("dragged four frames along", 12 in keys() and 8 not in keys(), keys())
    a.moveFrames(-2, True)
    ok("…and Alt-dragged back two, a copy (the first stays)", 10 in keys() and 12 in keys(), keys())
    a.selectFrames(0, 10, 13)
    a.clearFrames()
    ok("emptied: nothing there, what was before stays", a._layers()[0]["keys"][keys().index(10)]["shapes"] == [] and 0 in keys())
    a.selectFrames(0, 2, 5)
    n0 = len(keys())
    a.removeFrames()
    ok("removed: the frames after close up", keys()[:2] == [0, 2] and len(keys()) < n0, keys())
    a.goTo(2)
    a.setLabel("The big jump")
    ok("a label on a frame", a._layers()[0]["keys"][1].get("label") == "The big jump" and a.here["label"] == "The big jump")
    a._doc["step"] = 3
    a.goTo(0)
    a.newDrawing()
    ok("New Drawing: on by the step (threes) to an empty drawing, onion skin on", a.frame == 3 and 3 in keys() and a._layers()[0]["keys"][keys().index(3)]["shapes"] == []
       and a.onion, (a.frame, keys()))

    # tweens: Morph, your own easing, a motion path drawn
    a._doc = an.new_doc(320, 180, 12)
    a._frame = 0
    a.setTool("ellipse")
    drag([(20, 20), (60, 60)])
    a.goTo(10)
    a.setTool("rect")
    a.insertBlankKeyframe()
    drag([(200, 100), (240, 140)])
    a.goTo(0)
    a.setTweenKind("shape")
    ok("Morph from the circle to the square", a.here["tween"] == "shape" and an.shapes_at(a._layers()[0], 5)[0]["kind"] == "path")
    a.setCurve(0.1, 0.9, 0.2, 1.0)
    ok("…eased along a curve of your own", a.here["ease"] == "custom" and a.here["curve"] == [0.1, 0.9, 0.2, 1.0])
    a.setTweenKind("motion")
    a._layers()[0]["keys"][1]["shapes"] = [dict(a._layers()[0]["keys"][0]["shapes"][0], x=220, y=120)]
    a.setTool("path")
    drag([(40, 40), (130, -30), (220, 120)])
    ok("a motion path drawn with the path tool", a.here["hasPath"] and a._layers()[0]["keys"][0]["path"][0] == [40.0, 40.0])
    a.setOrient(True)
    ok("…turning along it", a.here["orient"] is True)

    # Make It Move
    a._doc = an.new_doc(320, 180, 12)
    a._frame, a._sel = 0, []
    a.setTool("ellipse")
    drag([(100, 60), (140, 100)])
    a.setTool("select")
    a.makeItMove("spin")
    ks = a._layers()[0]["keys"]
    ok("Make It Move, Spin: a whole turn over a second, tweened", [k["frame"] for k in ks] == [0, 12] and ks[0]["tween"] == "motion" and ks[1]["shapes"][0]["rot"] == 360)
    a.undo()
    a.makeItMove("pop")
    ks = a._layers()[0]["keys"]
    ok("…Pop In: from small and see-through, past full size, then settled", ks[0]["shapes"][0]["opacity"] == 0 and ks[0]["shapes"][0]["sx"] < 0.2
       and ks[1]["shapes"][0]["sx"] > 1 and ks[-1]["shapes"][0]["sx"] == 1 and ks[0]["ease"] == "out", [(k["frame"], k["shapes"][0]["sx"]) for k in ks])
    made = {}
    for pid in [p["id"] for p in an.PRESETS]:
        a._doc = an.new_doc(320, 180, 12)
        a._frame, a._sel = 0, []
        a.setTool("rect")
        drag([(100, 60), (140, 100)])
        a.setTool("select")
        a.makeItMove(pid)
        ks = a._layers()[0]["keys"]
        made[pid] = (len(ks), ks[0]["tween"], ks[-1]["shapes"][0] == ks[0]["shapes"][0] if pid in ("float", "pulse", "shake", "squash") else True)
    ok("…every one of the ten makes tweened keyframes (and the ones that come back, come back)",
       len(made) == 10 and all(n >= 2 and t == "motion" for n, t, _ in made.values()), made)
    a._doc = an.new_doc(320, 180, 12)
    said = []
    a.said.connect(lambda m, bad: said.append(m))
    a.makeItMove("pop")
    ok("…with nothing drawn, it says what to do", said and "Draw something" in said[-1])

    # symbols
    a._doc = an.new_doc(320, 180, 12)
    a._frame, a._sel = 0, []
    a.setTool("rect")
    drag([(100, 60), (140, 100)])
    a.setTool("select")
    a.selectAll()
    a.makeSymbol()
    shapes = a._layers()[0]["keys"][0]["shapes"]
    ok("F8: the drawing becomes a symbol, an instance in its place (where it was)", len(shapes) == 1 and shapes[0]["kind"] == "symbol"
       and abs(shapes[0]["x"] - 120) < 4 and len(a.symbols) == 1 and a.symbols[0]["uses"] == 1, shapes)
    sid = shapes[0]["sym"]
    press("double", 120, 80)
    ok("double-click goes inside: its own timeline, around its middle", a.editing.get("sym") == sid and a.length == 1 and a.origin() == (160.0, 90.0))
    a.goTo(0)
    a.setLength(6)
    a.goTo(3)
    a.insertBlankKeyframe()
    a.setTool("ellipse")
    drag([(150, 80), (170, 100)])
    ok("…drawn in there around its middle", abs(a._layers()[0]["keys"][1]["shapes"][0]["x"] - 0) < 1, a._layers()[0]["keys"][1]["shapes"][0]["x"])
    a.placeSymbol(sid)
    ok("…never inside itself", sum(1 for s in a._layers()[0]["keys"][1]["shapes"] if s["kind"] == "symbol") == 0)
    a.leaveSymbol()
    ok("back out in the scene", a.editing == {} and a.length == 24)
    a.placeSymbol(sid)
    ok("placed again: two of it", a.symbols[0]["uses"] == 2 and a.symbols[0]["length"] == 6)
    a.setInstance("play", "once")
    ok("…this one plays once", a.chosen.get("play") == "once")
    ok("its picture in the library", a.symbols[0]["pic"].startswith("file://") and Path(a.symbols[0]["pic"][7:]).is_file())
    a.deleteSymbol(sid)
    ok("deleted, and every one placed with it", a.symbols == [] and all(s["kind"] != "symbol" for s in a._layers()[0]["keys"][0]["shapes"]))
    a.undo()
    ok("…and undone, back", len(a.symbols) == 1)

    # layers: folders, opacity
    a.addLayer()
    a.addFolder()
    L = a._layers()
    ok("a folder, with the layer in it", L[0]["kind"] == "folder" and L[1]["parent"] == L[0]["id"] and a.layers[1]["depth"] == 1)
    a.setLayer(0, "open", False)
    ok("…closed, its layers aren't listed", a.layers[1]["shown"] is False)
    a.setLayer(1, "opacity", 0.4)
    ok("a layer's opacity", a._layers()[1]["opacity"] == 0.4)
    a.leaveFolder(1)
    ok("…out of the folder", a._layers()[1]["parent"] == "")

    # the camera
    a.setTool("camera")
    cam = ad.camera_layer(a._doc)
    ok("the camera tool adds a camera, framing the whole stage", cam is not None and a.tool == "camera" and a._layers()[a.layer]["kind"] == "camera"
       and cam["keys"][0]["cam"]["zoom"] == 1)
    a.goTo(12)
    a.setCam("zoom", 2)
    ok("…zoomed in at frame 13: a camera keyframe there", [k["frame"] for k in cam["keys"]] == [0, 12] and cam["keys"][1]["cam"]["zoom"] == 2 and a.camZoom == 2)
    a.setCamView(True)
    ok("Camera View", a.camView is True)
    said.clear()
    a.setTool("brush")
    a.setCamView(True)
    drag([(10, 10), (30, 30)])
    ok("…in which nothing's drawn (it says so)", said and "Camera View" in said[-1])
    a.setCamView(False)

    # sound
    snd = Path(home) / "line.wav"
    with wave.open(str(snd), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"".join(struct.pack("<h", int(12000 * math.sin(i / 8) * (1 if i < 8000 else 0.2))) for i in range(16000)))
    a.goTo(0)
    a.addSound(str(snd))
    sl = next(la for la in a._layers() if la["kind"] == "sound")
    ok("a sound on a layer of its own, starting here", sl["sound"]["file"] == str(snd.resolve()) and sl["sound"]["start"] == 0)
    if shutil.which("ffmpeg"):
        got = settle(6000, lambda: any(r.get("peaks") for r in a.layers))
        peaks = next(r["peaks"] for r in a.layers if r["kind"] == "sound")
        ok("…its waveform along the timeline: loud for a second, then quiet", got and len(peaks) == 24 and peaks[3] > 0.9 and peaks[20] < 0.3, peaks[:3] + peaks[-3:])
    else:
        ok("(no ffmpeg here: the waveform wasn't read)", True)

    # exports
    a._export_opts = {"bg": False, "scale": 0.5, "range": "all"}
    done = []
    a._exported.connect(lambda where, problem: done.append((where, problem)))
    out = Path(home) / "out"
    out.mkdir()
    for kind, name in (("sheet", "walk.png"), ("webp", "a.webp"), ("apng", "a.png"), ("svg", "a.svg")):
        a._export = None
        a.exportTo(kind, str(out / name))
        settle(20000, lambda n=len(done): len(done) > n)
    ok("exports: a sprite sheet, animated WebP and PNG, animated SVG, all without a problem", len(done) == 4 and not any(p for _, p in done), done)
    sheet = QImage(str(out / "walk.png"))
    meta = json.loads((out / "walk.json").read_text())
    tres = (out / "walk.tres").read_text()
    ok("…the sheet: every frame in a grid, see-through, at half size; a JSON of where each is; a Godot SpriteFrames",
       len(meta["frames"]) == 24 and meta["meta"]["size"]["w"] == sheet.width() and QColor.fromRgba(sheet.pixel(0, 0)).alpha() == 0
       and next(iter(meta["frames"].values()))["frame"]["w"] == 160 and '[gd_resource type="SpriteFrames"' in tres and tres.count("AtlasTexture_") >= 48
       and '"speed": 12.0' in tres and 'path="walk.png"' in tres, (sheet.width(), meta["meta"]))
    gd = out / "game"
    (gd / "art").mkdir(parents=True)
    (gd / "project.godot").write_text("[application]\n")
    a._export = None
    a.exportTo("sheet", str(gd / "art" / "hero.png"))
    settle(20000, lambda: len(done) > 4)
    ok("…in a Godot project, the sheet's found by its res:// path", 'path="res://art/hero.png"' in (gd / "art" / "hero.tres").read_text())
    ok("…WebP and APNG are animated", (out / "a.webp").read_bytes()[:4] == b"RIFF" and b"acTL" in (out / "a.png").read_bytes()[:200])
    svg = (out / "a.svg").read_text()
    ok("…the SVG has every frame, each shown in its turn", svg.count('attributeName="display"') == 24 and svg.startswith("<?xml"))
    if shutil.which("ffmpeg"):
        a._export_opts = {"bg": True, "scale": 0.5, "range": "all"}
        a._export = None
        a.exportTo("mp4", str(out / "talk.mp4"))
        settle(60000, lambda: len(done) > 5)
        probe = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(out / "talk.mp4")], capture_output=True, text=True).stderr
        ok("…and the video carries the sound layer", "Audio:" in probe and "Video:" in probe and not done[-1][1], done[-1])
    else:
        ok("(no ffmpeg here: video wasn't tried)", True)

    # files, the start screen, tips
    a._path = None
    a._dirty = True
    a.save()
    ok("saved as you go, into Documents, and remembered", a._path is not None and a._path.is_file() and a.recent and a.recent[0]["path"] == str(a._path))
    a.rename("Fox Chase")
    ok("named", a._path.name == "Fox Chase.hanim" and a.title == "Fox Chase" and a.recent[0]["name"] == "Fox Chase")
    b = an.Animate(target=str(a._path))
    ok("opened again: the same, sound, symbols and all", b._doc == a._doc and not b.showStart)
    a.openStarter("board")
    ok("the Storyboard starter: story beats as labels, a camera pushing in", ad.camera_layer(a._doc) is not None
       and [k.get("label") for k in a._doc["layers"][1]["keys"]] == ["Opening", "The problem", "The chase", "Home again"])
    a.openStarter("blink")
    ok("the Blinking Face: eyes as a symbol that loops (open, then shut at its frame 43)", "eyes" in a._doc["symbols"]
       and px(ad.frame_image(a._doc, 0, 0.25), 212, 130) == "#1b1f24" and px(ad.frame_image(a._doc, 43, 0.25), 212, 130) != "#1b1f24")
    ok("tips: four, from the first", a.tipStep == 0 and a.tips == 4)
    a.nextTip()
    c2 = an.Animate()
    ok("…where they were left, next time", c2.tipStep == 1)
    c2.skipTips()
    ok("…skipped, gone for good", an.Animate().tipStep == 4)


# ---------------------------------------------------------------- the window (demo)
import huginn_app as ha  # noqa: E402
from PySide6.QtQml import QQmlExpression, qmlContext  # noqa: E402


def items(item):
    for k in item.childItems():
        yield k
        yield from items(k)


def checks(engine):
    root = engine.rootObjects()[0]
    ctx = qmlContext(root)

    def ev(code):
        x = QQmlExpression(ctx, root, code)
        v = x.evaluate()
        if x.hasError():
            raise RuntimeError(f"{code}: {x.error().toString()}")
        return v[0] if isinstance(v, tuple) else v

    def find(name):
        return next((k for k in items(root.contentItem()) if k.objectName() == name), None)

    def shown(name):
        k = find(name)
        return k is not None and k.isVisible()
    settle(500)
    ok("the window: tools for drawing, colouring in, curves, motion paths and the camera", all(shown("tool-" + t) for t in ("brush", "bucket", "pen", "path", "camera", "picker")))
    ok("…Make It Move and Symbols by Play; the hint line; no start screen in the demo", shown("moveBtn") and shown("libBtn") and shown("hint") and not shown("startScreen"))
    ev("Backend.setTool('bucket')")
    settle(150)
    ok("the bucket's options: gaps to close", shown("gap-small") and shown("gap-large"))
    ev("showMove = true")
    settle(150)
    ok("Make It Move: ten motions", shown("movePanel") and shown("move-pop") and shown("move-squash"))
    ev("showMove = false")
    ev("Backend.goTo(30); Backend.pickLayer(1)")
    ev("showEase = true")
    settle(150)
    ok("the easing picker, nine ways", shown("easePanel") and all(shown("ease-" + e) for e in ("linear", "bounce", "elastic", "custom")))
    ev("Backend.setEase('custom')")
    settle(150)
    ok("…your own: the curve to drag", shown("curveEditor"))
    ev("showEase = false")
    ev("showLib = true; Backend.pickLayer(0); Backend.goTo(0); Backend.setTool('select'); Backend.selectAll(); Backend.makeSymbol()")
    settle(300)
    ok("the library, with the new symbol in it", shown("library") and any(k.objectName().startswith("sym-") and k.isVisible() for k in items(root.contentItem())))
    ev("Backend.showStartScreen()")
    settle(200)
    ok("the start screen: sizes, starter scenes", shown("startScreen") and shown("tmpl-anime") and shown("starter-blink") and not shown("tools"))
    ev("Backend.openStarter('title')")
    settle(200)
    ok("…a starter opened from it", not shown("startScreen") and ev("Backend.layers.length") == 3)
    ev("Backend.showTips()")
    settle(150)
    ok("the first tip", shown("tip"))
    ev("Backend.skipTips()")
    ev("menu = { x: 300, y: 600, kind: 'export' }")
    settle(150)
    ok("export: video, GIF, WebP, APNG, SVG, sprite sheet, frames", all(find("do-x:" + k) is not None for k in ("mp4", "gif", "webp", "apng", "svg", "sheet", "png")))
    ev("menu = null")
    ok("no QML complaints", not heard, heard[:4])
    QGuiApplication.instance().quit()


def run(engine):
    try:
        checks(engine)
    except Exception as err:                                       # noqa: BLE001
        import traceback
        traceback.print_exc()
        ok("the window checks ran through", False, repr(err))
        QGuiApplication.instance().quit()
    print(f"{passed} passed, {failed} failed")


heard = []


class Engine(ha.QQmlApplicationEngine):
    def load(self, *a):
        self.warnings.connect(lambda ws: heard.extend(w.toString() for w in ws if "propagateSize" not in w.toString()))
        super().load(*a)
        QTimer.singleShot(900, lambda: run(self))


if not WINDOW:
    model_checks()
    out = subprocess.run([sys.executable, __file__, str(KIT), "--window"], capture_output=True, text=True, timeout=240).stdout
    print(out.rsplit("\n", 2)[0] if out.strip() else "FAIL the window checks didn't run")
    last = out.strip().splitlines()[-1] if out.strip() else "0 passed, 1 failed"
    w_ok, w_bad = (int(last.split()[0]), int(last.split()[2])) if last.endswith("failed") else (0, 1)
    passed, failed = passed + w_ok, failed + w_bad
    print(f"{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)
ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", "animate", "--demo", "--shot", os.path.join(home, "shot.png")]
try:
    ha.main()
except SystemExit:
    pass
