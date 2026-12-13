#!/usr/bin/env python3
"""The painted scene wallpapers (Haust, Myrkviðr, Yggdrasil, Sunna, Hvergelmir, Draupnir, Sköll, Miðgarðr, Ginnungagap):

  * every scene's sources, its two compiled shaders and its two stills are in the kit (scripts/make-scene-wallpapers.py);
  * SceneWallpaper.qml: which layers each scene paints, each scene's own move (in range, and the same at both ends of a
    round, so it never jumps), where the sun is through a day, and the still it shows without a graphics card;
  * Settings › Appearance: useScene puts one on the desktop and refuses anything else; the shell takes the scene's
    still for the top bar and the accent.

    scenes_test.py <kit root>        (QT_QPA_PLATFORM=offscreen; not as root)

Not seen from here: the layers painted on a graphics card and slid each frame (offscreen Qt draws in software, so the
scene rests on its still). That was compared under Xvfb with Mesa's OpenGL, against the scenes' own compositor
(within 1/255 for Sunna, Ginnungagap and Hvergelmir), not on real hardware.
"""
import json
import os
import sys
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("not as root")
KIT = Path(sys.argv[1]).resolve()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(KIT / "apps"))
sys.path.insert(0, str(KIT / "shell"))

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print("ok  ", name)
    else:
        failed += 1
        print("FAIL", name, detail)


SCENES = ["haust", "myrkvidr", "yggdrasil", "sunna", "hvergelmir", "draupnir", "skoll", "midgard", "ginnungagap"]
LIVE = KIT / "config/overlay/usr/share/huginn-os/live"
SRC = KIT / "shaders/scenes"

# ------------------------------------------------------------------------------------- what's in the kit
missing = [f"{s}: {p}" for s in SCENES for p in (SRC / f"{s}.frag", SRC / f"{s}.particles.frag", LIVE / f"scenes/{s}.frag.qsb",
           LIVE / f"scenes/{s}.particles.frag.qsb", LIVE / f"scenes/stills/{s}.jpg", LIVE / f"scenes/stills/{s}-day.jpg") if not p.is_file()]
check("every scene's sources, shaders and stills are in the kit", not missing, missing)
check("…and the pieces they're put together with", all((SRC / n).is_file() for n in ("head.glsl", "sky.glsl", "main.glsl", "particles_common.glsl", "particles_main.glsl")))
small = [s for s in SCENES if (LIVE / f"scenes/stills/{s}.jpg").stat().st_size < 20_000]
check("the stills are pictures, not blanks", not small, small)
import importlib.util  # noqa: E402
spec = importlib.util.spec_from_file_location("mksw", KIT / "scripts/make-scene-wallpapers.py")
mksw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mksw)
check("the build script knows the same nine scenes", mksw.SCENES == SCENES, mksw.SCENES)
check("…and finds where common.glsl's helpers start", mksw.MARK in (KIT / "shaders/live/common.glsl").read_text())

# ------------------------------------------------------------------------------------- SceneWallpaper.qml
import tempfile  # noqa: E402
from PySide6.QtCore import QMetaObject, Q_RETURN_ARG, QUrl  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlComponent, QQmlEngine  # noqa: E402

app = QGuiApplication(sys.argv)
engine = QQmlEngine()
QML = """import QtQuick
import "%s"
Item { width: 1440; height: 900
    SceneWallpaper { id: sw; anchors.fill: parent; scene: "%s"; moving: false; followSun: %s; dark: %s; sunrise: 420; sunset: 1140 }
    function moves() { var out = {}, k = ["walk", "truck", "crane", "float", "spiral", "orbit", "drift", "swing", "breathe"]
        for (var i = 0; i < k.length; i++) { var a = [], b
            for (var j = 0; j <= 40; j++) a.push(sw.moveAt(k[i], j / 40))
            out[k[i]] = a }
        return JSON.stringify(out) }
    function suns() { var out = {}; [300, 380, 420, 500, 780, 1100, 1140, 1170, 1300].forEach(function (m) { out[m] = sw.sunAt(m) }); return JSON.stringify(out) }
    property string facts: JSON.stringify({ painted: sw.painted, still: sw.still, stillSource: String(sw.stillSource), motion: sw.preset.motion, zoom: sw.zoom, day: sw.day,
        sun: [sw.sun.x, sw.sun.y, sw.sun.z] }) }
"""
TMP = Path(tempfile.mkdtemp())
KEEP = []


def load(scene, follow="false", dark="true"):
    path = Path(tempfile.mkdtemp(dir=TMP)) / "Scene.qml"       # (a folder each: Qt remembers what a folder held)
    path.write_text(QML % (LIVE.as_uri(), scene, follow, dark))
    comp = QQmlComponent(engine, QUrl.fromLocalFile(str(path)))
    obj = comp.create()
    KEEP.append((comp, obj))                         # (or Python lets them go, and Qt with them)
    if obj is None:
        print("\n".join(e.toString() for e in comp.errors()))
    return obj


root = load("haust")
check("SceneWallpaper.qml loads", root is not None)
facts = json.loads(root.property("facts")) if root is not None else {}
check("without a graphics card it rests on its still", facts.get("still") is True, facts)
still_src = facts.get("stillSource", "")
check("…the night one in the dark appearance (the sun not following the clock)", still_src.endswith("scenes/stills/haust.jpg"), still_src)
check("…Haust walks in along its path, toward the opening", facts.get("motion") == "walk" and abs(facts.get("zoom", 0) - 0.09) < 1e-6, facts)
light = load("sunna", dark="false")
lf = json.loads(light.property("facts"))
check("the light appearance is the day, with its still", lf["day"] == 1 and lf["sun"][1] > 0.4 and lf["stillSource"].endswith("sunna-day.jpg"), lf)
painted = {s: json.loads(load(s).property("facts"))["painted"] for s in SCENES}
check("the forests and Sunna paint three layers, the space scenes one (Ginnungagap's nebula two)",
      painted == {"haust": 3, "myrkvidr": 3, "yggdrasil": 3, "sunna": 3, "hvergelmir": 1, "draupnir": 1, "skoll": 1, "midgard": 1, "ginnungagap": 2}, painted)
motions = {s: json.loads(load(s).property("facts"))["motion"] for s in SCENES}
check("each scene has a move of its own; only Sköll keeps the figure of eight", len(set(motions.values())) == 9 and motions["skoll"] == "drift", motions)
moves = json.loads(QMetaObject.invokeMethod(root, "moves", Q_RETURN_ARG("QVariant")))
inrange = all(-1.0001 <= v[0] <= 1.0001 and -1.0001 <= v[1] <= 1.0001 and -0.0001 <= v[2] <= 1.0001 for k in moves for v in moves[k])
check("every move stays within the room the layers have (slide -1 … 1, in 0 … 1)", inrange)
ends = [k for k in moves if max(abs(a - b) for a, b in zip(moves[k][0], moves[k][-1])) > 1e-6]
check("…and ends a round where it began, so it never jumps", not ends, ends)
steps = {k: max(max(abs(a - b) for a, b in zip(moves[k][j], moves[k][j + 1])) for j in range(40)) for k in moves}
check("…in small steps (a fortieth of a round, about a second, moves it at most a quarter of its room)", max(steps.values()) < 0.25, steps)
suns = json.loads(QMetaObject.invokeMethod(load("sunna", follow="true"), "suns", Q_RETURN_ARG("QVariant")))
night, dawn, day, dusk = [-0.30, -0.30, 1.0], [0.24, 0.16, 0.0], [0.34, 0.50, 0.5], [-0.27, 0.15, 1.0]
near = lambda a, b: max(abs(x - y) for x, y in zip(a, b)) < 1e-6
check("following the sun: night before dawn's hour", near(suns["300"], night), suns["300"])
check("…rising from night to dawn in the hour before sunrise", suns["380"][1] < dawn[1] and suns["380"][1] > night[1], suns["380"])
check("…dawn at sunrise", near(suns["420"], dawn), suns["420"])
check("…full day through the middle of the day", near(suns["780"], day), suns["780"])
check("…toward dusk late in the day, and dusk at sunset", day[1] > suns["1100"][1] > dusk[1] and near(suns["1140"], dusk), (suns["1100"], suns["1140"]))
check("…down into night in the hour after, and night later on", night[1] < suns["1170"][1] < dusk[1] and near(suns["1300"], night), (suns["1170"], suns["1300"]))

# ------------------------------------------------------------------------------------- Settings and the shell
import huginn_settings  # noqa: E402


class Shell:
    def __init__(self):
        self.got = {}

    def set(self, key, value):
        self.got[key] = value


sh = Shell()
ss = huginn_settings.SystemSettings(demo=True, shell_settings=sh)
ss.useScene("myrkvidr")
check("Settings › Appearance puts a scene on the desktop, moving", sh.got == {"wallpaper": "scene:myrkvidr", "liveWallpaper": "true"}, sh.got)
sh.got.clear()
ss.useScene("../../etc/passwd")
ss.useScene("aurora")
check("…and nothing that isn't one of the nine", sh.got == {}, sh.got)
src = (KIT / "shell/huginn_shell.py").read_text()
check("the shell takes a scene's still for the top bar and the accent", src.count('wp.startswith("scene:")') == 2 and "def _scene_still" in src)
wp = (KIT / "shell/qml/Wallpaper.qml").read_text()
check("the desktop loads SceneWallpaper.qml for a scene, and the pointer over it", "SceneWallpaper.qml" in wp and "HoverHandler" in wp)

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
