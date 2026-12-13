#!/usr/bin/env python3
"""Slides: moving pictures and more ways in (from testing on the PC, 2026-11-29). A GIF put on a slide is kept as it
is, so it moves while editing and presenting (its first frame in the slide list), and goes to PowerPoint as a GIF and
comes back as one. Builds: fly in, wipe, spin and bounce besides appear, fade, rise and zoom, each with a time.
Transitions: uncover, split and flip besides the others. Pictures dropped on the window go on the slide.
Usage: slides_motion_test.py <kit root>  (not as root)"""
import json
import os
import sys
import tempfile
import zipfile
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else ".").resolve()
WINDOW = "--window" in sys.argv
if os.geteuid() == 0:
    sys.exit("not as root")
home = tempfile.mkdtemp(prefix="slides-motion-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/d", XDG_CONFIG_HOME=home + "/c", XDG_CACHE_HOME=home + "/cache",
                  QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"))
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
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


# a two-frame GIF, 1 x 1, looping
FRAME = b"\x21\xf9\x04\x00\x0a\x00\x00\x00" + b"\x2c\x00\x00\x00\x00\x01\x00\x01\x00\x00" + b"\x02\x02\x44\x01\x00"
GIF = (b"GIF89a\x01\x00\x01\x00\x80\x00\x00" + b"\x00\x00\x00\xff\xff\xff" + b"\x21\xff\x0bNETSCAPE2.0\x03\x01\x00\x00\x00"
       + FRAME * 2 + b"\x3b")
gif = Path(home) / "wave.gif"
gif.write_bytes(GIF)


def model_checks():
    import huginn_pptx
    import huginn_slides as hs
    uri, w, h = hs.picture_uri(str(gif))
    ok("a GIF stays a GIF (so it moves), its size read", uri.startswith("data:image/gif;base64,") and (w, h) == (1, 1), (uri[:30], w, h))
    s = hs.Slides()
    s._path = Path(home) / "talk.hslides"
    iid = s.addItem("picture", str(gif))
    it = s._find(iid)
    ok("…put on a slide as one", it is not None and it["src"].startswith("data:image/gif"))
    url = next(v for v in s._all_views()[0]["items"] if v["id"] == iid)["url"]
    ok("…and shown from a .gif file", url.endswith(".gif") and Path(url[7:]).read_bytes() == GIF, url)
    for kind in ("fly", "wipe", "spin", "bounce"):
        s.setItems([iid], "anim", {"kind": kind, "ms": 800})
        ok(f"the {kind} build is taken, with its time", (s._find(iid).get("anim") or {}).get("kind") == kind and s._find(iid)["anim"]["ms"] == 800)
    s.setItems([iid], "anim", {"kind": "teleport"})
    ok("…a build that isn't one isn't", not s._find(iid).get("anim"))
    s.setItems([iid], "anim", {"kind": "bounce", "ms": 1200})
    for kind in ("uncover", "split", "flip"):
        s.setTransition(kind, 700, False)
        ok(f"the {kind} transition is taken", s._slide["transition"] == {"kind": kind, "ms": 700}, s._slide["transition"])
    s.setTransition("teleport", 700, False)
    ok("…one that isn't one isn't", s._slide["transition"]["kind"] == "flip")

    # to PowerPoint and back: the GIF, the builds, the transitions
    deck = json.loads(json.dumps(s._deck))
    extra = []
    for n, (tr, build) in enumerate((("uncover", "fly"), ("split", "wipe"), ("flip", "spin"))):
        extra.append({"id": f"x{n}", "layout": "blank", "notes": "", "bg": None, "hidden": False, "transition": {"kind": tr, "ms": 600},
                      "items": [dict(json.loads(json.dumps(it)), id=f"x{n}p", anim={"kind": build, "order": 1, "ms": 500})]})
    deck["slides"] += extra
    out = Path(home) / "talk.pptx"
    huginn_pptx.write(deck, out)
    z = zipfile.ZipFile(out)
    names = z.namelist()
    media = [n for n in names if n.startswith("ppt/media/")]
    ok("in the PowerPoint file the GIF is a GIF, said to be one", any(n.endswith(".gif") and z.read(n) == GIF for n in media)
       and 'Extension="gif" ContentType="image/gif"' in z.read("[Content_Types].xml").decode(), media)
    s2 = z.read("ppt/slides/slide2.xml").decode()
    s4 = z.read("ppt/slides/slide4.xml").decode()
    ok("…uncover as PowerPoint's pull, flip as its own with a fade for older ones",
       '<p:pull dir="l"/>' in s2 and "<p14:flip" in s4 and "<mc:Fallback><p:transition" in s4 and "<p:fade/>" in s4.split("<mc:Fallback>")[1])
    ok("…the builds as PowerPoint's entrances (fly in, wipe, grow and turn, bounce)",
       'presetID="2" presetClass="entr" presetSubtype="8"' in s2 and 'filter="wipe(left)"' in z.read("ppt/slides/slide3.xml").decode()
       and 'presetID="31"' in s4 and 'presetID="26"' in z.read("ppt/slides/slide1.xml").decode())
    back, dropped = huginn_pptx.read(out)
    pics = [i for sl in back["slides"] for i in sl["items"] if i["kind"] == "picture"]
    ok("back from PowerPoint: the GIF is still a GIF", pics and all(p["src"].startswith("data:image/gif") for p in pics), [p["src"][:22] for p in pics])
    ok("…and the transitions are theirs", [sl["transition"]["kind"] for sl in back["slides"]] == ["flip", "uncover", "split", "flip"],
       [sl["transition"]["kind"] for sl in back["slides"]])
    built = [next(((i.get("anim") or {}).get("kind") for i in sl["items"] if i["kind"] == "picture"), None) for sl in back["slides"]]
    ok("…and the builds", built == ["bounce", "fly", "wipe", "spin"], built)
    ok("…with nothing said to be left out", not any("transition" in d for d in (dropped or [])), dropped)


# ---------------------------------------------------------------- the window
import huginn_app as ha  # noqa: E402
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtQml import QQmlExpression, qmlContext  # noqa: E402


def settle(ms=200):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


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
        return [k for k in items(root.contentItem()) if k.objectName() == name]
    settle(600)
    if not ev("Backend.current"):
        ev("Backend.create()")
        settle(400)
    ev(f"openDropped([{json.dumps(str(gif))}])")
    settle(400)
    iid = ev("sel[0] || ''")
    ok("a picture dropped on the window goes on the slide", iid != "" and ev(f"item('{iid}').kind") == "picture")
    ok("…the window says so while it's dragged over", ev(f"(function () {{ dropPaths = [{json.dumps(str(gif))}]; var t = dropLabel; dropPaths = []; return t }})()")
       == "Drop to put on the slide")
    moving = [k for k in find("gif-" + iid) if k.property("visible")]
    ok("the GIF moves on the slide being edited", len(moving) == 1 and moving[0].property("playing") is True and moving[0].property("frameCount") == 2,
       [(k.property("visible"), k.property("playing"), k.property("frameCount")) for k in find("gif-" + iid)])
    ok("…and is still in the slide list (its first frame)", len(find("gif-" + iid)) >= 2)
    ev(f"Backend.setItems(['{iid}'], 'w', 640)")
    ev(f"Backend.setItems(['{iid}'], 'h', 480)")
    ev(f"Backend.setItems(['{iid}'], 'anim', {{ kind: 'wipe', ms: 300 }})")
    ev("Backend.setTransition('split', 300, false)")
    ev("newSlide()")
    settle(200)
    ev("Backend.setTransition('flip', 300, false)")
    ev("present()")
    settle(300)
    hidden = [k for k in find("wipe-" + iid) if k.property("width") < 1]
    ok("presenting: a wipe build waits, nothing of it shown", len(hidden) >= 1)
    ev("next()")
    settle(700)
    shown = [k for k in find("wipe-" + iid) if k.property("width") > 639]
    ok("…a click wipes it in", len(shown) >= 1, [k.property("width") for k in find("wipe-" + iid)])
    ev("next()")
    settle(150)
    fronts = find("showFront")
    turning = [f for f in fronts if f.property("visible")]
    ok("the flip is under way between slides", ev("showIndex") == 1)
    settle(700)
    ok("…and ends with the new slide square on", all(abs(f.property("x")) < 0.5 and f.property("opacity") == 1 for f in turning))
    ev("prev()")
    settle(100)
    ev("stop()")
    settle(100)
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
    sys.exit(1 if failed or passed < 26 else 0)
ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", "slides", "--demo", "--shot", os.path.join(home, "shot.png")]
os.environ["HUGINN_SHOT_DELAY"] = "600000"
try:
    ha.main()
except SystemExit:
    pass
print(f"{passed} passed, {failed} failed")
