"""Easel, round seventeen, in its window (the demo): the layer styles sheet with its looks, Copy and Paste Style,
Fill, and every style's settings (bevel's kinds and blends, inner glow, the gradient overlay's gradients); a look
picked and a blend chosen by clicking; no QML complaints. Shots of the sheet go to $EASEL17_SHOTS when set.
Usage: easel_round17_ui.py <kit root>   (QT_QPA_PLATFORM=offscreen; not as root)"""
import os
import sys
import tempfile

if os.geteuid() == 0:
    sys.exit("not as root")
home = tempfile.mkdtemp(prefix="easel17ui-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache", XDG_DATA_HOME=home + "/data",
                  QT_QPA_PLATFORM="offscreen", HUGINN_SHOT_DELAY="600000")
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
SHOTS = os.environ.get("EASEL17_SHOTS", "")
sys.path.insert(0, SRC + "/apps")
sys.path.insert(0, SRC + "/shell")
from PySide6.QtCore import QEventLoop, QMetaObject, QTimer, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
import huginn_app as ha  # noqa: E402

ok = bad = 0
said = []


def check(name, cond, extra=""):
    global ok, bad
    if cond:
        ok += 1
        print("ok  ", name)
    else:
        bad += 1
        print("FAIL", name, str(extra)[:600], flush=True)


def heard(kind, ctx, msg):
    if "Easel.qml" in msg or ("qml" in msg.lower() and ("Error" in msg or "TypeError" in msg or "ReferenceError" in msg)):
        said.append(msg)


qInstallMessageHandler(heard)


def settle(ms=250):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def walk(item):
    yield item
    for k in item.childItems():
        yield from walk(k)


def visible_text(item, out=None):
    out = [] if out is None else out
    if item.property("visible") is False:
        return out
    t = item.property("text")
    if isinstance(t, str) and t:
        out.append(t)
    for k in item.childItems():
        visible_text(k, out)
    return out


def checks(engine):
    root = engine.rootObjects()[0]
    b = engine.rootContext().contextProperty("Backend")

    def find(name):
        return next((it for it in walk(root.contentItem()) if it.objectName() == name and it.property("visible") is not False), None)
    layer = next(l for l in reversed(b.doc.layers) if l["kind"] in ("pixel", "vector"))
    b.selectLayer(layer["id"])
    root.setProperty("sheet", "styles")
    settle()
    words = visible_text(root.contentItem())
    check("the sheet offers looks to start from, Copy Style and Fill",
          all(w in words for w in ("Soft shadow", "Sticker", "Neon", "Embossed", "Gold letters", "Copy Style", "Fill")), words[:40])
    check("…and every style, the new ones too", all(w in words for w in ("Drop shadow", "Outer glow", "Outline", "Bevel and emboss", "Inner glow", "Inner shadow",
                                                                         "Gradient overlay", "Colour overlay")))
    QMetaObject.invokeMethod(find("fxPreset_gold"), "clicked")
    settle()
    fx = b.doc.layer(layer["id"]).get("fx") or {}
    check("clicking Gold letters puts its styles on the layer", fx.get("gradient", {}).get("gradient") == "gold" and fx.get("bevel", {}).get("on"), fx)
    words = visible_text(root.contentItem())
    check("…its bevel's settings show: kinds, the light's and shade's blends", all(w in words for w in ("Inner", "Outer", "Emboss", "Pillow", "Light's blend", "Shade's blend",
                                                                                                  "Soften", "Light's height")))
    check("…and the gradient overlay's gradients and Reverse", find("fxGradient_sunset") is not None and "Reverse" in words)
    if SHOTS:
        root.grabWindow().save(os.path.join(SHOTS, "styles-gold.png"))
    QMetaObject.invokeMethod(find("fxBlend_bevel_hblend_overlay"), "clicked")
    b.setFx("bevel", "kind", "emboss")
    settle()
    fx = b.doc.layer(layer["id"]).get("fx") or {}
    check("a blend chosen by clicking (the bevel's light: Overlay)", fx.get("bevel", {}).get("hblend") == "overlay", fx.get("bevel"))
    QMetaObject.invokeMethod(find("fxCopy"), "clicked")
    settle()
    check("Copy Style: Paste Style appears", find("fxPaste") is not None)
    other = next(l for l in b.doc.layers if l["kind"] in ("pixel", "vector") and l["id"] != layer["id"])
    b.selectLayer(other["id"])
    settle()
    QMetaObject.invokeMethod(find("fxPaste"), "clicked")
    settle()
    check("Paste Style on another layer gives it the same styles", (b.doc.layer(other["id"]).get("fx") or {}) == fx, b.doc.layer(other["id"]).get("fx"))
    b.setFx("fill", "amount", 0.3)
    b.setFx("innerglow", "on", True)
    settle()
    words = visible_text(root.contentItem())
    check("Fill shows what it's at, and the inner glow its source", "30%" in words and "From the edge" in words and "From the centre" in words)
    if SHOTS:
        root.grabWindow().save(os.path.join(SHOTS, "styles-pasted.png"))
    root.setProperty("sheet", "")
    settle()
    check("no QML complaints", not said, said[:5])
    QGuiApplication.instance().quit()


def run(engine):
    global bad
    try:
        checks(engine)
    except Exception:                                          # noqa: BLE001  (a failure here is reported, not raised past Qt)
        import traceback
        traceback.print_exc()
        bad += 1
        QGuiApplication.instance().quit()


class Engine(ha.QQmlApplicationEngine):
    def load(self, *a):
        super().load(*a)
        QTimer.singleShot(1200, lambda: run(self))


ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", "easel", "--demo", "--shot", os.path.join(home, "shot.png")]
try:
    ha.main()
except SystemExit:
    pass
print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad or ok < 5 else 0)
