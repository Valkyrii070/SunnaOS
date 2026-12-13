#!/usr/bin/env python3
"""Animate (asked for in testing on the PC, 2026-11-29: "our own Animate app, to replace Adobe's"): its files read
safely; what a frame shows (keyframes, motion tweens with easing, colours between); keyframes and frames made and taken
away as Animate's F5, F6 and F7 do; drawing (brush, boxes, lines, text), choosing, moving, sizing, turning, erasing on
the stage itself, a change on a frame between keyframes making a keyframe there; undo; saving and opening; exporting
PNG frames and a GIF through ffmpeg; and the window (demo). Usage: animate_test.py <kit root>  (not as root)"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else ".").resolve()
WINDOW = "--window" in sys.argv
if os.geteuid() == 0:
    sys.exit("not as root")
home = tempfile.mkdtemp(prefix="animate-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/d", XDG_CONFIG_HOME=home + "/c", QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"))
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
from PySide6.QtCore import QEventLoop, QPointF, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QMouseEvent  # noqa: E402
from PySide6.QtCore import QEvent  # noqa: E402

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


def settle(ms=200):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def model_checks():
    import huginn_animate as an
    for bad in ({"format": "nope"}, [], {"format": an.FORMAT, "layers": "x"}):
        try:
            an.clean(bad)
            ok(f"a file that isn't one is refused ({str(bad)[:20]})", isinstance(bad, dict) and bad.get("layers") == "x")
        except (ValueError, TypeError, AttributeError):
            ok(f"a file that isn't one is refused ({str(bad)[:20]})", True)
    d = an.clean({"format": an.FORMAT, "w": 99999, "h": 2, "fps": 0, "length": 3, "layers": [{"keys": [{"frame": 9, "shapes": [{"kind": "rect", "id": "s1"},
                                                                                                                         {"kind": "virus"}]}]}]})
    ok("…and one that is, made safe: sizes in range, a first keyframe, the length covering every key, unknown shapes dropped",
       d["w"] == 8192 and d["h"] == 16 and d["fps"] == 1 and [k["frame"] for k in d["layers"][0]["keys"]] == [0, 9] and d["length"] == 10
       and len(d["layers"][0]["keys"][1]["shapes"]) == 1)

    # what a frame shows: tweens
    ball = {"id": "b", "kind": "ellipse", "x": 0, "y": 0, "w": 10, "h": 10, "rot": 0, "sx": 1, "sy": 1, "opacity": 1, "fill": "#000000", "stroke": "", "sw": 0}
    layer = {"keys": [{"frame": 0, "tween": "motion", "ease": "linear", "shapes": [ball]},
                      {"frame": 10, "tween": "", "ease": "linear", "shapes": [dict(ball, x=100, rot=90, fill="#FFFFFF", opacity=0)]}]}
    mid = an.shapes_at(layer, 5)[0]
    ok("a motion tween: halfway there, halfway turned, the colour and fade between", abs(mid["x"] - 50) < 1e-6 and abs(mid["rot"] - 45) < 1e-6
       and mid["fill"].upper() in ("#808080", "#7F7F7F") and abs(mid["opacity"] - 0.5) < 1e-6, mid)
    layer["keys"][0]["ease"] = "in"
    ok("…easing in starts slow", an.shapes_at(layer, 5)[0]["x"] < 30 and an.shapes_at(layer, 10)[0]["x"] == 100)
    layer["keys"][0]["tween"] = ""
    ok("…and without a tween it holds until the next keyframe", an.shapes_at(layer, 9)[0]["x"] == 0)

    # the app: frames and keyframes
    a = an.Animate()
    a._doc = an.new_doc(320, 180, 12)
    stage = an.AnimStage()
    stage.setWidth(320 + 48)
    stage.setHeight(180 + 48)
    stage.backend = a
    k, ox, oy = stage._fit()
    ok("the stage fits the view", abs(k - 1) < 1e-6 and ox == 24 and oy == 24, (k, ox, oy))

    def press(kind, x, y, mods=Qt.KeyboardModifier.NoModifier):
        ev = QMouseEvent({"press": QEvent.Type.MouseButtonPress, "move": QEvent.Type.MouseMove, "release": QEvent.Type.MouseButtonRelease}[kind],
                         QPointF(x + 24, y + 24), QPointF(x + 24, y + 24), Qt.MouseButton.LeftButton,
                         Qt.MouseButton.NoButton if kind == "release" else Qt.MouseButton.LeftButton, mods)
        {"press": stage.mousePressEvent, "move": stage.mouseMoveEvent, "release": stage.mouseReleaseEvent}[kind](ev)

    def drag(points, mods=Qt.KeyboardModifier.NoModifier):
        press("press", *points[0], mods)
        for q in points[1:]:
            press("move", *q, mods)
        press("release", *points[-1], mods)

    a.setTool("brush")
    drag([(20, 20), (40, 30), (60, 20), (80, 40)])
    shapes = a._doc["layers"][0]["keys"][0]["shapes"]
    ok("the brush: a stroke, its points around its middle", len(shapes) == 1 and shapes[0]["kind"] == "path" and abs(shapes[0]["x"] - 50) < 1
       and shapes[0]["stroke"] == a.stroke, shapes)
    a.setTool("rect")
    drag([(100, 100), (150, 140)])
    a.setTool("ellipse")
    drag([(200, 20), (230, 30)], Qt.KeyboardModifier.ShiftModifier)
    a.setTool("line")
    drag([(10, 170), (300, 170)])
    kinds = [s["kind"] for s in a._doc["layers"][0]["keys"][0]["shapes"]]
    ell = a._doc["layers"][0]["keys"][0]["shapes"][2]
    ok("rectangles, ellipses (Shift: a circle) and lines", kinds == ["path", "rect", "ellipse", "line"] and ell["w"] == ell["h"] == 30, kinds)
    a.addText(160, 60, "Hello", 40)
    ok("text, then chosen", a._doc["layers"][0]["keys"][0]["shapes"][-1]["text"] == "Hello" and a.selection and a.tool == "select")
    rect_id = a._doc["layers"][0]["keys"][0]["shapes"][1]["id"]
    press("press", 125, 120)
    ok("choosing: a click on the rectangle", a.selection == [rect_id])
    press("move", 135, 125)
    press("release", 135, 125)
    r = next(s for s in a._doc["layers"][0]["keys"][0]["shapes"] if s["id"] == rect_id)
    ok("…dragging moves it", (r["x"], r["y"]) == (135, 125), (r["x"], r["y"]))
    knob = stage._knob(r, 1)
    drag([(knob.x(), knob.y()), (r["x"] + 60, r["y"])])
    r = next(s for s in a._doc["layers"][0]["keys"][0]["shapes"] if s["id"] == rect_id)
    ok("…its knob turns it", 80 < r["rot"] < 100, r["rot"])
    a.undo()
    r = next(s for s in a._doc["layers"][0]["keys"][0]["shapes"] if s["id"] == rect_id)
    ok("undo takes the turn back (one step)", r["rot"] == 0 and (r["x"], r["y"]) == (135, 125))
    a.redo()
    a.undo()

    # a tween made the way Animate makes them: a change further along makes a keyframe there
    a.choose([rect_id])
    a.setTween(True)
    ok("a tween needs a keyframe after", a._doc["layers"][0]["keys"][0]["tween"] == "")
    a.goTo(8)
    a.move_by([rect_id], 100, 0)
    keys = a._doc["layers"][0]["keys"]
    ok("moving it on frame 9 made a keyframe there, from what showed", [k["frame"] for k in keys] == [0, 8] and len(keys[1]["shapes"]) == len(keys[0]["shapes"]))
    a.goTo(0)
    a.setTween(True)
    a.goTo(4)
    rx = next(s for s in an.shapes_at(a._doc["layers"][0], 4) if s["id"] == rect_id)["x"]
    ok("…and with the tween, frame 5 shows it halfway", abs(rx - 185) < 1e-6, rx)
    a.goTo(4)
    a.insertFrame()
    ok("F5: a frame more, the keyframe after moves along", [k["frame"] for k in a._doc["layers"][0]["keys"]] == [0, 9])
    a.removeFrame()
    ok("Shift+F5: and back", [k["frame"] for k in a._doc["layers"][0]["keys"]] == [0, 8])
    a.goTo(15)
    a.insertBlankKeyframe()
    ok("F7: an empty keyframe", a._doc["layers"][0]["keys"][-1]["frame"] == 15 and a._doc["layers"][0]["keys"][-1]["shapes"] == [] and a.length >= 16)
    a.clearKeyframe()
    ok("…cleared away", [k["frame"] for k in a._doc["layers"][0]["keys"]] == [0, 8])
    a.goTo(0)
    a.setTool("eraser")
    drag([(50, 25)])
    ok("the eraser takes a stroke away", not any(s["kind"] == "path" for s in a._doc["layers"][0]["keys"][0]["shapes"]))
    a.addLayer()
    a.setLayer(0, "locked", True)
    said = []
    a.said.connect(lambda t, bad: said.append(t))
    a.setTool("rect")
    drag([(10, 10), (40, 40)])
    ok("a locked layer isn't drawn on (and says so)", a._doc["layers"][0]["keys"][0]["shapes"] == [] and said and "locked" in said[-1])

    # saving, opening
    target = Path(home) / "Bounce.hanim"
    a.saveAs(str(target))
    b = an.Animate(target=str(target))
    ok("saved and opened again, the same", b._doc == a._doc and b.title == "Bounce")

    # exporting
    small = an.new_doc(64, 36, 6)
    small["length"] = 6
    small["layers"][0]["keys"] = [{"frame": 0, "tween": "motion", "ease": "linear", "shapes": [dict(ball, x=0, y=18, w=12, h=12, fill="#7B61FF")]},
                                  {"frame": 5, "tween": "", "ease": "linear", "shapes": [dict(ball, x=64, y=18, w=12, h=12, fill="#7B61FF")]}]
    img0, img5 = an.frame_image(small, 0), an.frame_image(small, 5)
    ok("frames drawn as they'll be seen", QColor(img0.pixel(2, 18)).name() == "#7b61ff" and QColor(img5.pixel(2, 18)).name() == "#ffffff")
    c = an.Animate()
    c._doc = small
    done = []
    c.said.connect(lambda t, bad: done.append((t, bad)))

    def wait():
        for _ in range(200):
            settle(30)
            if c.exporting < 0:
                return
    c.exportTo("png", str(Path(home) / "frames"))
    wait()
    ok("PNG frames: one each", len(list((Path(home) / "frames").glob("frame-*.png"))) == 6, done)
    if shutil.which("ffmpeg"):
        gif = Path(home) / "bounce.gif"
        c.exportTo("gif", str(gif))
        wait()
        ok("a GIF, through ffmpeg", gif.is_file() and gif.read_bytes()[:6] in (b"GIF89a", b"GIF87a"), done)
    else:
        ok("(no ffmpeg here: the GIF wasn't tried)", True)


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
    settle(500)
    ok("the window: the stage, the tools, the timeline with its layers", find("stage") is not None and find("tools") is not None
       and find("layer-0") is not None and find("layer-2") is not None)
    ev("Backend.togglePlay()")
    settle(400)
    ok("Enter plays", ev("Backend.playing") is True and ev("Backend.frame") > 0)
    ev("Backend.togglePlay()")
    ev("Backend.goTo(30)")
    ev("Backend.pickLayer(1)")
    ev("menu = { x: 300, y: 600, kind: 'frames' }")
    settle(150)
    labels = json.loads(ev("JSON.stringify(here)"))
    ok("the frames' menu knows where it is (inside the sky's tween)", labels["tween"] and not labels["isKey"], labels)
    ok("…and offers the tween's easing", find("do-ease:inout") is not None and find("do-untween") is not None)
    ev("menu = null")
    ev("Backend.setOnion(true)")
    settle(100)
    ok("onion skin on", ev("Backend.onion") is True)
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


heard = []


class Engine(ha.QQmlApplicationEngine):
    def load(self, *a):
        self.warnings.connect(lambda ws: heard.extend(w.toString() for w in ws if "propagateSize" not in w.toString()))
        super().load(*a)
        QTimer.singleShot(900, lambda: run(self))


if not WINDOW:
    model_checks()
    import subprocess
    out = subprocess.run([sys.executable, __file__, str(KIT), "--window"], capture_output=True, text=True, timeout=240).stdout
    print(out.rsplit("\n", 2)[0] if out.strip() else "FAIL the window checks didn't run")
    last = out.strip().splitlines()[-1] if out.strip() else "0 passed, 1 failed"
    w_ok, w_bad = int(last.split()[0]), int(last.split()[2])
    passed, failed = passed + w_ok, failed + w_bad
    print(f"{passed} passed, {failed} failed")
    sys.exit(1 if failed or passed < 34 else 0)
ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", "animate", "--demo", "--shot", os.path.join(home, "shot.png")]
os.environ["HUGINN_SHOT_DELAY"] = "600000"
try:
    ha.main()
except SystemExit:
    pass
print(f"{passed} passed, {failed} failed")
