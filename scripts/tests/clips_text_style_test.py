"""Clips titles: the font (an installed family, or Inter when the one asked for isn't here), the colours (the swatches
and any #RRGGBB, for the letters, the band and the outline) and the outline, through the calls the title inspector
makes: kept in the project, read back, undone, and what the film is made with (the drawtext settings).
Usage: clips_text_style_test.py <kit>   (QT_QPA_PLATFORM=offscreen; not as root)"""
import json
import os
import sys
import tempfile

home = tempfile.mkdtemp(prefix="clipstext-")
if os.geteuid() == 0:
    sys.exit("not as root: this test writes and removes files")
os.environ["HOME"] = home
os.environ["XDG_DATA_HOME"] = home + "/data"
os.environ["XDG_CACHE_HOME"] = home + "/cache"
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
sys.path.insert(0, SRC + "/apps")
sys.path.insert(0, SRC + "/shell")
from PySide6.QtGui import QGuiApplication  # noqa: E402
app = QGuiApplication(["x", "-platform", "offscreen"])
import huginn_clips as hc  # noqa: E402

ok = bad = 0


def check(name, cond, extra=""):
    global ok, bad
    if cond:
        ok += 1
        print("ok  ", name)
    else:
        bad += 1
        print("FAIL", name, extra, flush=True)


said = []
c = hc.Clips(demo=False)
c.said.connect(lambda t, b: said.append(t))
P = hc.new_project()
c._p = c._root = P
c._path, c._picked = [], []
tid = c.addTitle("lower", 0.0)
t = lambda: c._c(tid)                                     # noqa: E731


def drawtext():
    """The title's drawtext settings in the film as it's exported (the viewer is made by the same Builder)."""
    return None, hc.Builder(c._root, 1920, 1080, proxies={}, has_cairo=False).title_filter(t())[0]


def prop(xml, name):
    key = f'<property name="{name}">'
    if key not in xml:
        return None
    return xml.split(key, 1)[1].split("</property>", 1)[0]


# ================================================================ what the inspector offers
fams = c.property("allFonts")
picks = c.property("titleFonts")
check("every installed font family is offered (fontconfig's list)", isinstance(fams, list) and len(fams) > 0, fams[:5] if fams else fams)
check("the short list holds only fonts that are installed", picks and all(f in fams for f in picks), picks)
cols = c.property("titleColours")
check("more than six colours, black, white and greys among them", len(cols) >= 12 and {"#FFFFFF", "#000000", "#6B7280"} <= set(cols), cols)
check("…the six of before still there (old titles keep their swatch marked)", {"#FFFFFF", "#111111", "#F5C542", "#FF5A36", "#43D9B8", "#7C9CFF"} <= set(cols))
check("a new title: Inter, white, no outline, a black outline colour ready", t()["style"]["font"] == "Inter" and t()["style"]["outline"] == 0
      and t()["style"].get("outlineColour") == "#000000", t()["style"])

# ================================================================ the font
other = next((f for f in ("DejaVu Serif", "Noto Serif", "DejaVu Sans Mono", "Noto Sans") if f in fams), fams[0])
before = len(c._undo)
c.set(tid, "style.font", other)
check("a font chosen is kept with the title", t()["style"]["font"] == other, t()["style"])
check("…as one undo step", len(c._undo) == before + 1)
_, xml = drawtext()
want = hc.font_file(other)
check("the film draws it in that font's file", want and prop(xml, "av.fontfile") == want, (prop(xml, "av.fontfile"), want))
fam = os.popen(f"fc-scan --format '%{{family}}' '{want}'").read().lower()
check("…a file of that family, not fontconfig's favourite", other.lower() in fam, fam)
check("a font that isn't installed: Inter's file (or the nearest sans), not fontconfig's guess", hc.font_file("No Such Font Here") == hc.font_file("Inter"),
      (hc.font_file("No Such Font Here"), hc.font_file("Inter")))
c._setting = None                                          # (a new step, not the same drag)
c.set(tid, "style.font", "No Such Font Here")
_, xml = drawtext()
check("…and that's what the film uses", prop(xml, "av.fontfile") == hc.font_file("Inter"))
c.set(tid, "style.font", "   ")
check("an empty font name isn't stored", t()["style"]["font"] == "No Such Font Here")
c.undo()
check("undo gives the font before back", t()["style"]["font"] == other, t()["style"]["font"])

# ================================================================ the colours
c._setting = None
c.set(tid, "style.colour", "#E11D48")
_, xml = drawtext()
check("a swatch: the letters in it", t()["style"]["colour"] == "#E11D48" and prop(xml, "av.fontcolor") == "#E11D48", prop(xml, "av.fontcolor"))
c._setting = None
c.set(tid, "style.colour", "ff8800")
check("a colour written as hex (no #, small letters): kept as #FF8800", t()["style"]["colour"] == "#FF8800", t()["style"]["colour"])
c._setting = None
c.set(tid, "style.colour", "#0af")
check("…three digits too", t()["style"]["colour"] == "#00AAFF", t()["style"]["colour"])
said.clear()
c._setting = None
c.set(tid, "style.colour", "red; drop")
check("not a colour: not stored, and said", t()["style"]["colour"] == "#00AAFF" and any("colour" in s for s in said), said)
c.set(tid, "style.boxColour", "#2563EB")
_, xml = drawtext()
check("the band's colour, in the film", (prop(xml, "av.boxcolor") or "").startswith("#2563EB@"), prop(xml, "av.boxcolor"))
c.undo()
check("undo: the band as it was", t()["style"]["boxColour"] == "#000000")

# ================================================================ the outline
_, xml = drawtext()
check("no outline: no border in the film", prop(xml, "av.borderw") is None)
c.set(tid, "style.outline", 2)
_, xml = drawtext()
size = int(round(54 * 1080 / 1080))
check("Outline on: a border as thick as the setting asks", prop(xml, "av.borderw") == str(max(1, int(size * 2 / 20))) and prop(xml, "av.bordercolor") == "#000000",
      (prop(xml, "av.borderw"), prop(xml, "av.bordercolor")))
c._setting = None
c.set(tid, "style.outlineColour", "#F5C542")
_, xml = drawtext()
check("…in the outline colour chosen", prop(xml, "av.bordercolor") == "#F5C542", prop(xml, "av.bordercolor"))
c._setting = None
c.set(tid, "style.outline", 0)
_, xml = drawtext()
check("Outline off: no border", prop(xml, "av.borderw") is None)
c.undo()
check("undo turns it back on", t()["style"]["outline"] == 2)

# ================================================================ saved and read back; an old project unchanged
c._save_file()
saved = json.loads(c._file.read_text(encoding="utf-8"))
st = next(x for x in saved["clips"] if x["id"] == tid)["style"]
check("the font, colours and outline are saved in the project", st["font"] == other and st["colour"] == "#00AAFF" and st["outline"] == 2
      and st["outlineColour"] == "#F5C542", st)
d = hc.Clips(demo=False)
d.openProject(str(c._file.parent))
st2 = (d._c(tid) or {}).get("style") or {}
check("…and read back as they were", st2.get("font") == other and st2.get("outlineColour") == "#F5C542" and st2.get("outline") == 2, st2)
old = hc.blank_title("c9", "v1", 0.0, 4.0, "old", "lower")
for k in ("outlineColour",):
    old["style"].pop(k)
old["style"]["outline"] = 3
xml = hc.Builder({**hc.new_project(), "clips": [old]}, 1920, 1080, proxies={}, has_cairo=False).title_filter(old)[0]
check("an older title (no outline colour kept) still draws a black outline", prop(xml, "av.bordercolor") == "black", prop(xml, "av.bordercolor"))

print(f"\n{ok} ok, {bad} failed")
sys.exit(1 if bad else 0)
