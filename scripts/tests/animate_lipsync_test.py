#!/usr/bin/env python3
"""Animate's lip sync (asked for 2026-12-03, after the pro round): mouth shapes worked out from the sound (vowels by
their resonances, lips closing in short pauses, teeth for hisses, rest in silence; anime flaps by loudness), held at
least two frames; a mouth symbol's frames found by their labels (Huginn's names, Preston Blair's, or in order; the
missing ones folded onto the nearest); ready-made mouth sets; the keyframes written on the mouth's own layer (moved
there if it shared one), back as it was after the line; undo; and the window's panel (demo).
Usage: animate_lipsync_test.py <kit root>  (not as root)"""
import os
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else ".").resolve()
WINDOW = "--window" in sys.argv
if os.geteuid() == 0:
    sys.exit("not as root")
home = tempfile.mkdtemp(prefix="animate-lip-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/d", XDG_CONFIG_HOME=home + "/c", XDG_CACHE_HOME=home + "/cache",
                  QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"))
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
import numpy as np  # noqa: E402
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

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
        t.start(40)
    QTimer.singleShot(ms, loop.quit)
    loop.exec()
    return until() if until else None


R = 16000


def vowel(f1, f2, dur, loud=0.3, f0=130):
    """A vowel made from its resonances (a buzz through three of them)."""
    from scipy.signal import lfilter
    n = int(dur * R)
    x = np.zeros(n)
    x[::int(R / f0)] = 1.0
    for f, bw in ((f1, 90), (f2, 110), (2600, 160)):
        r = np.exp(-np.pi * bw / R)
        th = 2 * np.pi * f / R
        x = lfilter([1 - r], [1, -2 * r * np.cos(th), r * r], x)
    x = x / (np.abs(x).max() + 1e-9) * loud
    ramp = min(n // 6, 400)
    x[:ramp] *= np.linspace(0, 1, ramp)
    x[-ramp:] *= np.linspace(1, 0, ramp)
    return x


def hiss(dur, loud=0.15):
    from scipy.signal import butter, lfilter
    b, a = butter(4, 4000 / (R / 2), "high")
    x = lfilter(b, a, np.random.default_rng(1).standard_normal(int(dur * R)))
    return x / np.abs(x).max() * loud


def gap(d):
    return np.zeros(int(d * R))


LINE = [("rest", gap(0.5)), ("ah", vowel(760, 1200, 0.42)), ("mbp", gap(0.08)), ("ee", vowel(290, 2300, 0.42)), ("mbp", gap(0.08)),
        ("oo", vowel(320, 780, 0.42)), ("mbp", gap(0.08)), ("eh", vowel(560, 1850, 0.42)), ("mbp", gap(0.08)), ("oh", vowel(520, 900, 0.42)),
        ("mbp", gap(0.08)), ("ee", hiss(0.3)), ("rest", gap(0.5))]


def middles(shapes, fps=24):
    """The shape in the middle of each stretch of the line."""
    out, t = [], 0.0
    for name, seg in LINE:
        a, b = t * fps, (t + len(seg) / R) * fps
        t += len(seg) / R
        out.append((name, shapes[int((a + b) / 2)]))
    return out


def write_wav(path, x):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(R)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


def model_checks():
    import huginn_animate as an
    import huginn_animate_lipsync as lip

    x = np.concatenate([seg for _, seg in LINE]).astype(np.float32)
    m = lip.measure(x, 24)
    f = m[int((0.5 + 0.21) * 24)]
    ok("a vowel's resonances found (ah: F1 near 760, F2 near 1200)", f["f1"] and abs(f["f1"] - 760) < 60 and abs(f["f2"] - 1200) < 80, (f["f1"], f["f2"]))
    cart = lip.shapes(m, "cartoon")
    got = middles(cart)
    vowels = [(want, have) for want, have in got if want not in ("mbp",)]
    ok("cartoon: each vowel its mouth, the hiss teeth (Ee), silence at rest", all(w == h for w, h in vowels), got)
    ok("…a short pause inside speech: the lips close (M B P)", sum(1 for w, h in got if w == "mbp" and h == "mbp") >= 3, got)
    runs = []
    for s in cart:
        if runs and runs[-1][0] == s:
            runs[-1][1] += 1
        else:
            runs.append([s, 1])
    ok("…no mouth for just one frame (but closing lips may be quick)", all(n >= 2 or s == "mbp" for s, n in runs[1:-1]), runs)
    quiet = np.concatenate([gap(0.4), vowel(700, 1200, 0.4, loud=0.04), gap(0.1), vowel(700, 1200, 0.4, loud=0.4), gap(0.4)]).astype(np.float32)
    an_ = lip.shapes(lip.measure(quiet, 24), "anime")
    ok("anime flaps: closed in silence, half for quiet, open for loud", an_[0] == "closed" and an_[int(0.6 * 24)] == "half" and an_[int(1.1 * 24)] == "open"
       and an_[-1] == "closed", " ".join(an_))
    ok("a silent sound: all at rest", set(lip.shapes(lip.measure(np.zeros(R, dtype=np.float32), 24), "cartoon")) == {"rest"})

    # which drawing is which
    named = [(0, "Rest"), (1, "M B P"), (2, "Ee"), (3, "Eh"), (4, "Ah"), (5, "Oh"), (6, "Oo"), (7, "F V")]
    ok("a mouth's frames found by their labels", lip.mapping(named, "cartoon") == {s: i for i, s in enumerate(lip.CARTOON)})
    blair = [(0, "rest"), (2, "MBP"), (4, "AI"), (6, "E"), (8, "O"), (10, "U"), (12, "etc"), (14, "FV"), (16, "WQ"), (18, "L")]
    mb = lip.mapping(blair, "cartoon")
    ok("…Preston Blair's names too (AI → Ah, E → Eh, O → Oh, U → Oo, etc → Ee)", mb == {"rest": 0, "mbp": 2, "ah": 4, "eh": 6, "oh": 8, "oo": 10, "ee": 12, "fv": 14}, mb)
    plain = lip.mapping([(0, ""), (3, ""), (6, "")], "anime")
    ok("…unlabelled, in order", plain == {"closed": 0, "half": 3, "open": 6}, plain)
    few = lip.mapping([(0, "Rest"), (1, "Ah"), (2, "Oh"), (3, "Ee")], "cartoon")
    ok("…shapes it hasn't got take the nearest (M B P as Rest, Oo as Oh, Eh as Ah, F V as M B P → Rest)",
       few["mbp"] == 0 and few["oo"] == 2 and few["eh"] == 1 and few["fv"] == 0, few)
    ok("three drawings or fewer: anime flaps; more: cartoon", lip.style_for(3) == "anime" and lip.style_for(8) == "cartoon")

    # the app
    a = an.Animate()
    a.startFrom("video")
    a._doc["fps"] = 24
    face = {"id": "face", "kind": "ellipse", "x": 960, "y": 540, "w": 600, "h": 600, "rot": 0, "sx": 1, "sy": 1, "opacity": 1, "fill": "#FFD9A8", "stroke": "#7A4A1C", "sw": 8}
    a._layers()[0]["keys"][0]["shapes"] = [face]
    a._layers()[0]["name"] = "Face"
    a.makeMouths("cartoon")
    sym = next(iter(a._doc["symbols"].values()))
    labels = [k.get("label") for k in sym["layers"][0]["keys"]]
    ok("Make Cartoon Mouths: eight drawings, one a frame, labelled", labels == ["Rest", "M B P", "Ee", "Eh", "Ah", "Oh", "Oo", "F V"] and sym["length"] == 8, labels)
    li = a.layer
    ok("…placed on a layer of its own above the face, and chosen", a._layers()[li]["name"] == "Mouth" and a.chosen.get("kind") == "symbol"
       and a._layers()[li + 1]["name"] == "Face")
    info = a.lipInfo
    ok("the panel: the mouth found, the cartoon set, each shape's drawing (a picture of it)", info["mouth"]["drawings"] == 8 and info["style"] == "cartoon"
       and [r["shape"] for r in info["map"]] == lip.CARTOON and all(r["pic"].startswith("file://") for r in info["map"]) and not info["ready"], info["map"][:1])
    wav = Path(home) / "hello.wav"
    write_wav(wav, np.concatenate([seg for _, seg in LINE]))
    a.goTo(12)
    a.addSound(str(wav))
    a.pickLayer(next(i for i, la in enumerate(a._layers()) if la["name"] == "Mouth"))
    a.choose([a._shapes_here()[0]["id"]])
    ok("…with a sound, ready", a.lipInfo["ready"] and a.lipInfo["sounds"][0]["name"] == "hello")
    a.stepLipFrame("oo", 1)
    ok("…a shape's drawing changed by hand", next(r for r in a.lipInfo["map"] if r["shape"] == "oo")["frame"] == 7)
    a.stepLipFrame("oo", -1)
    said = []
    a.said.connect(lambda msg, bad: said.append(msg))
    a.lipSync()
    ok("lip sync: it listens in the background", a.lipInfo["busy"] is True)
    settle(20000, lambda: not a.lipInfo["busy"])
    mouth = next(la for la in a._layers() if la["name"] == "Mouth")

    def shows(frame):
        s = an.shapes_at(mouth, frame)[0]
        return s["play"], s["first"]
    t, want = 0.0, []
    for name, seg in LINE:
        want.append((name, 12 + int((t + len(seg) / R / 2) * 24)))
        t += len(seg) / R
    seen = [(name, shows(f)) for name, f in want]
    ok("…the mouth shows each vowel's drawing as it's said, still (not playing)", all(p == "still" and fr == lip.CARTOON.index(name) for name, (p, fr) in seen if name not in ("mbp",)),
       seen)
    frames = [k["frame"] for k in mouth["keys"]]
    ok("…keyframes only where the mouth changes (the line's first half second is silence: it stays at rest until “ah” at frame 25)",
       frames[0] == 0 and frames[1] == 24 and 10 < len(frames) < 40, frames)
    end = 12 + int(t * 24)
    ok("…after the line, the mouth as it was", shows(end + 2) == ("still", 0) and a.length >= end, (shows(end + 2), a.length))
    ok("…and it says what it did", said and "Lip-synced" in said[-1], said[-1:])
    face_keys = next(la for la in a._layers() if la["name"] == "Face")["keys"]
    ok("…the face's layer untouched", len(face_keys) == 1 and face_keys[0]["shapes"][0]["id"] == "face")
    a.undo()
    mouth = next(la for la in a._layers() if la["name"] == "Mouth")
    ok("undone in one step", len(mouth["keys"]) == 1)

    # a mouth that shares its layer: moved to its own first
    b = an.Animate()
    b.startFrom("video")
    b.makeMouths("anime")
    sid = next(iter(b._doc["symbols"]))
    inst = b._shapes_here()[0]
    b.deleteLayer()
    b.pickLayer(0)
    k = b._layers()[0]["keys"][0]
    k["shapes"] = [dict(face), dict(inst)]
    b._layers()[0]["keys"].append({"frame": 30, "tween": "", "ease": "linear", "shapes": [dict(face, x=1000), dict(inst, x=1000)]})
    b._layers()[0]["keys"][0]["tween"] = "motion"
    b.choose([inst["id"]])
    b.addSound(str(wav))
    b.pickLayer([la["kind"] for la in b._layers()].index("art"))
    b.choose([inst["id"]])
    ok("anime mouths: three flaps, found by their labels", b.lipInfo["style"] == "anime" and [r["shape"] for r in b.lipInfo["map"]] == ["closed", "half", "open"]
       and b._doc["symbols"][sid]["length"] == 3)
    b.lipSync()
    settle(20000, lambda: not b.lipInfo["busy"])
    names = [la["name"] for la in b._layers() if la["kind"] == "art"]
    mouth = next(la for la in b._layers() if la["name"] == "Mouth")
    face_layer = next(la for la in b._layers() if la["kind"] == "art" and la["name"] != "Mouth")
    ok("a mouth sharing the face's layer is moved to one of its own first (the face's tween left alone)", names[0] == "Mouth" and len(face_layer["keys"]) == 2
       and all(s["id"] == "face" for k in face_layer["keys"] for s in k["shapes"]) and face_layer["keys"][0]["tween"] == "motion", names)
    xs = [an.shapes_at(mouth, f)[0]["x"] for f in (0, 15, 29)]
    ok("…and still follows the face as it moves (within a few pixels)", xs[0] == 960 and 960 < xs[1] < 1000 and abs(xs[2] - 998.7) < 5, xs)
    flaps = {an.shapes_at(mouth, f)[0]["first"] for f in range(0, 60)}
    ok("…flapping closed, half and open", flaps >= {0, 2}, flaps)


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

    def shown(name):
        k = next((k for k in items(root.contentItem()) if k.objectName() == name), None)
        return k is not None and k.isVisible()
    settle(500)
    ev("showLip = true")
    settle(200)
    ok("the Lip Sync panel: the ready-made mouths to start from, nothing to lip-sync yet", shown("lipPanel") and shown("makeCartoonMouths") and shown("makeAnimeMouths")
       and not ev("lipInfo.ready"))
    ev("Backend.makeMouths('cartoon')")
    settle(300)
    ok("…a mouth made: its eight shapes, each with its drawing", shown("lipShape-oo") and shown("lipShape-mbp") and shown("lipCartoon"))
    ev("showLip = false")
    settle(100)
    ok("…and chosen, Lip Sync… by it", shown("lipBtn"))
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
