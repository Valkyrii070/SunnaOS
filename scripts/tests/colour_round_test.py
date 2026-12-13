"""Colour round: Easel's colour profiles and proofing, and judging colour (the window going neutral), in the window
(the demo); and huginn_colour's working spaces, conversions and soft proofing on their own.

    python3 scripts/tests/colour_round_test.py [path to the source]

Proofing needs a print (CMYK) profile; colord-data ships FOGRA39L and others in /usr/share/color/icc/colord."""
import os, sys, tempfile, zipfile
home = tempfile.mkdtemp(prefix="colour-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache", XDG_DATA_HOME=home + "/data",
                  QT_QPA_PLATFORM="offscreen", HUGINN_SHOT_DELAY="600000")
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
sys.path.insert(0, SRC + "/apps"); sys.path.insert(0, SRC + "/shell")
from PySide6.QtCore import QTimer, QEventLoop, QRectF, qInstallMessageHandler
from PySide6.QtGui import QGuiApplication, QImage, QColor
import huginn_app as ha
import huginn_colour as colour
import huginn_easel as ez

ok = bad = 0
said = []
def check(name, cond, extra=""):
    global ok, bad
    if cond:
        ok += 1
        print("ok  ", name)
    else:
        bad += 1
        print("FAIL", name, extra, flush=True)

def heard(kind, ctx, msg):
    if "qml" in msg.lower() and ("Error" in msg or "TypeError" in msg or "ReferenceError" in msg or "Unable to assign" in msg):
        said.append(msg)
qInstallMessageHandler(heard)

def settle(ms=200):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()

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

FOGRA = "/usr/share/color/icc/colord/FOGRA39L_coated.icc"

def engine_checks():
    # the working spaces
    for sid in colour.SPACES:
        icc = colour.standard(sid)
        check(f"{colour.SPACES[sid][0]} is a profile Little CMS reads", colour.info(icc).get("space") == "RGB" and colour.name_of(icc) == colour.SPACES[sid][0])
    red = QImage(2, 1, QImage.Format.Format_ARGB32_Premultiplied)
    red.fill(QColor(255, 0, 0))
    p3 = colour.convert_qimage(red, None, colour.standard("display-p3"), "relative")
    r, g, b, _ = QColor(p3.pixel(0, 0)).getRgb()
    check("sRGB red in Display P3's numbers is about (234, 51, 35)", abs(r - 234) <= 2 and abs(g - 51) <= 3 and abs(b - 35) <= 3, (r, g, b))
    back = colour.convert_qimage(p3, colour.standard("display-p3"), None, "relative")
    check("…and back is red again", QColor(back.pixel(0, 0)).getRgb()[:3] == (255, 0, 0), QColor(back.pixel(0, 0)).getRgb())
    if os.path.isfile(FOGRA):
        fogra = open(FOGRA, "rb").read()
        cyan = QImage(64, 64, QImage.Format.Format_ARGB32_Premultiplied)
        cyan.fill(QColor(0, 200, 255))
        check("a vivid sRGB cyan doesn't all print on coated paper", colour.gamut_share(cyan, None, fogra) > 0.9)
        grey = QImage(64, 64, QImage.Format.Format_ARGB32_Premultiplied)
        grey.fill(QColor(128, 128, 128))
        check("a mid grey prints", colour.gamut_share(grey, None, fogra) == 0)
        warned = colour.apply_qimage(cyan, colour.proof_transform(colour.standard("srgb"), fogra, "perceptual", True))
        c = QColor(warned.pixel(3, 3)).getRgb()
        check("the gamut warning shows it grey", abs(c[0] - c[1]) <= 2 and abs(c[1] - c[2]) <= 2, c)
    # a document keeps its profile: an embedded one from a PNG, through .easel, out through export
    d = tempfile.mkdtemp(prefix="colourdoc-")
    src = os.path.join(d, "p3.png")
    from PIL import Image
    Image.new("RGB", (40, 30), (200, 60, 40)).save(src, "PNG", icc_profile=colour.standard("display-p3"))
    doc = ez.open_any(src)
    check("a P3 photo opens as Display P3", doc.icc is not None and colour.name_of(doc.icc) == "Display P3", colour.name_of(doc.icc))
    plain = os.path.join(d, "plain.png")
    Image.new("RGB", (8, 8), (1, 2, 3)).save(plain, "PNG")
    check("a picture without a profile is sRGB", ez.open_any(plain).icc is None)
    path = os.path.join(d, "kept.easel")
    doc.save_easel(path)
    with zipfile.ZipFile(path) as z:
        check(".easel keeps profile.icc", "profile.icc" in z.namelist() and "Display P3" in z.read("manifest.json").decode())
    again = ez.open_any(path)
    check("…and reads it back", again.icc == doc.icc)
    for ext in (".png", ".jpg", ".webp", ".tif"):
        out = os.path.join(d, "out" + ext)
        doc.export(out)
        icc = Image.open(out).info.get("icc_profile")
        check(f"export {ext} carries the profile", icc is not None and colour.name_of(icc) == "Display P3")
    snap = doc.snapshot()
    doc.icc = None
    doc.restore(snap)
    check("undo brings the profile back", doc.icc is not None)


def checks(engine):
    root = engine.rootObjects()[0]
    b = engine.rootContext().contextProperty("Backend")
    theme = engine.rootContext().contextProperty("Theme")
    t = theme.property("t")
    settle(300)
    check("a picture is open in the demo", b.property("hasDoc"))
    check("it's sRGB to start with", b.property("colour")["profile"] == "sRGB")
    glow = t.property("glowStrength")
    check("Easel has its light to start with", glow and glow > 0, glow)
    # proofing: judging colour, the window goes neutral
    b.setProof("on", True)
    settle(400)
    col = b.property("colour")
    check("proofing is on, for a profile", col["proofing"] and col["proofProfile"] != "", col)
    if os.path.isfile(FOGRA):
        check("it picks FOGRA39 to start with", "FOGRA39" in col["proofName"].replace(" ", ""), col["proofName"])
    check("Easel is judging colour", root.property("judgingColour") is True)
    check("…so the theme is", theme.property("judging") is True)
    check("…its light is off", t.property("glowStrength") == 0, t.property("glowStrength"))
    check("…and its accent is grey", t.property("accent") in ("#E6E6E6", "#3A3A3A"), t.property("accent"))
    root.setProperty("proofOpen", True)
    settle(300)
    words = visible_text(root.contentItem())
    check("the proofing island shows", "PROOF COLOURS" in words and "Proof for" in words, [w for w in words if w.isupper()][:12])
    check("…with the intents", all(w in words for w in ("Perceptual", "Relative", "Saturation", "Absolute")))
    check("the bottom island says what it proofs for", any(w.startswith("Proof: ") for w in words))
    img, rect, k = b.render_view(QRectF(0, 0, b.property("docW"), b.property("docH")), 1.0)
    check("the canvas is drawn while proofing", not img.isNull())
    b.setProof("gamut", True)
    settle(800)
    check("gamut warning on", b.property("colour")["gamut"])
    b.setProof("intent", "relative")
    check("intent changes", b.property("colour")["intent"] == "relative")
    b.setProof("intent", "nonsense")
    check("…not to nonsense", b.property("colour")["intent"] == "relative")
    b.setProof("on", False)
    settle(400)
    check("proofing off: no longer judging", root.property("judgingColour") is False and theme.property("judging") is False)
    check("…the light is back", t.property("glowStrength") == glow, t.property("glowStrength"))
    # an adjustment layer's controls: judging too
    b.addAdjustment("curves")
    settle(300)
    check("Curves open: judging colour", root.property("judgingColour") is True and t.property("glowStrength") == 0)
    b.undo()
    settle(300)
    check("Curves gone: not judging", root.property("judgingColour") is False)
    # the picture's profile
    root.setProperty("sheet", "profile")
    root.setProperty("sheetData", {"how": "convert"})
    settle(300)
    words = visible_text(root.contentItem())
    check("the Colour profile sheet lists the working spaces", all(w in " ".join(words) for w in ("Display P3", "Adobe RGB (1998)", "ProPhoto RGB", "Rec. 2020")))
    check("…and Convert and Assign", "Convert" in words and "Assign" in words)
    root.setProperty("sheet", "")
    before = b.property("colour")["profile"]
    b.setDocProfile("display-p3", True)
    settle(300)
    check("convert to Display P3", b.property("colour")["profile"] == "Display P3", b.property("colour"))
    b.undo()
    settle(300)
    check("undo: sRGB again", b.property("colour")["profile"] == before)
    b.setDocProfile("adobe-rgb", False)
    check("assign Adobe RGB", b.property("colour")["profile"] == "Adobe RGB (1998)")
    img2, _, _ = b.render_view(QRectF(0, 0, b.property("docW"), b.property("docH")), 1.0)
    check("the canvas is drawn through the profile", not img2.isNull())
    b.setDocProfile("/no/such/profile.icc", False)
    check("a missing profile changes nothing", b.property("colour")["profile"] == "Adobe RGB (1998)")
    # the setting: a window that doesn't go quiet
    settings = engine.rootContext().contextProperty("Settings")
    settings.set("quietWhileJudging", "false")
    settle(300)
    b.setProof("on", True)
    settle(300)
    check("with the setting off, the light stays while judging", t.property("glowStrength") == glow, t.property("glowStrength"))
    b.setProof("on", False)
    settings.set("quietWhileJudging", "true")
    settle(200)
    check("no QML complaints", not said, said[:5])
    QGuiApplication.instance().quit()


engine_checks()


class Engine(ha.QQmlApplicationEngine):
    def load(self, *a):
        super().load(*a)
        QTimer.singleShot(600, lambda: checks(self))


ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", "easel", "--demo", "--shot", os.path.join(home, "shot.png")]
try:
    ha.main()
except SystemExit:
    pass
print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad or ok < 30 else 0)
