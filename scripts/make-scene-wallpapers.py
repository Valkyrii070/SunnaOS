#!/usr/bin/env python3
"""Builds Sunna OS's scene wallpapers (Haust, Myrkviðr, Yggdrasil, Sunna, Hvergelmir, Draupnir, Sköll, Miðgarðr and
Ginnungagap), the layered ones SceneWallpaper.qml shows:

  each scene    shaders/scenes/head.glsl + the helpers of shaders/live/common.glsl + sky.glsl + <scene>.frag + main.glsl,
                compiled by Qt's shader baker (qsb) into config/overlay/usr/share/huginn-os/live/scenes/<scene>.frag.qsb.
                SceneWallpaper paints its layers with it on the graphics card, as the sun moves.
  its moving    particles_common.glsl + <scene>.particles.frag + particles_main.glsl, into <scene>.particles.frag.qsb:
  layer         drawn every frame over the painted layers.
  two stills    the whole scene at night and by day (an X server with OpenGL is needed: Xvfb with Mesa will do), into
                scenes/stills/<scene>.jpg and <scene>-day.jpg. They show where there is no graphics card, while the
                layers are first painted, in Settings, and give the top bar its idea of how light the wallpaper is.

    scripts/make-scene-wallpapers.py [--size 1920x1200] [--only haust] [--no-stills]
"""
import argparse, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
SRC = KIT / "shaders" / "scenes"
OUT = KIT / "config" / "overlay" / "usr" / "share" / "huginn-os" / "live" / "scenes"
SCENES = ["haust", "myrkvidr", "yggdrasil", "sunna", "hvergelmir", "draupnir", "skoll", "midgard", "ginnungagap"]
MARK = "// smoothstep, defined"            # where common.glsl's helpers start (before it: its own header)


def qsb() -> str:
    for name in ("qsb", "pyside6-qsb", "/usr/lib/qt6/bin/qsb"):
        if shutil.which(name):
            return shutil.which(name)
    sys.exit("make-scene-wallpapers: Qt's qsb isn't here (qt6-shader-baker, or pip install PySide6)")


def bake(source: str, out: Path) -> Path:
    with tempfile.TemporaryDirectory() as tmp:
        frag = Path(tmp) / out.name.replace(".qsb", "")
        frag.write_text(source)
        r = subprocess.run([qsb(), "--glsl", "100 es,120,150", "--hlsl", "50", "--msl", "12", "-o", str(out), str(frag)],
                           capture_output=True, text=True, env=dict(os.environ, LC_ALL="C.UTF-8"))
        if r.returncode:
            sys.exit(f"{out.name}: {r.stderr or r.stdout}")
    return out


def build(scene: str) -> list:
    OUT.mkdir(parents=True, exist_ok=True)
    common = (KIT / "shaders" / "live" / "common.glsl").read_text()
    helpers = common[common.index(MARK):]
    read = lambda name: (SRC / name).read_text()
    painted = read("head.glsl") + "\n" + helpers + "\n" + read("sky.glsl") + "\n" + read(f"{scene}.frag") + "\n" + read("main.glsl")
    moving = read("particles_common.glsl") + "\n" + read(f"{scene}.particles.frag") + "\n" + read("particles_main.glsl")
    return [bake(painted, OUT / f"{scene}.frag.qsb"), bake(moving, OUT / f"{scene}.particles.frag.qsb")]


# the whole scene (layerSel 0) at one of SceneWallpaper's tuned moments, painted by Qt as the desktop does
STILL_QML = """import QtQuick
Item { width: %d; height: %d
    ShaderEffect { anchors.fill: parent; fragmentShader: "%s"
        property real time: 40.0; property real day: %s; property size res: Qt.size(width, height)
        property color tintA: "#2A1C14"; property color tintB: "#24161C"; property color glowA: "#FFB547"; property color glowB: "#FF6F7D"
        property vector3d sun: Qt.vector3d(%s); property real overscan: 1.0; property int layerSel: 0 } }
"""
MOMENTS = {"": ("-0.30, -0.30, 1.0", "0.0"), "-day": ("0.34, 0.50, 0.5", "1.0")}    # night, and full day


def stills(scenes: list, size: tuple) -> None:
    display = os.environ.get("DISPLAY")
    xvfb = None
    if not display:
        display = ":88"
        xvfb = subprocess.Popen(["Xvfb", display, "-screen", "0", f"{size[0] + 16}x{size[1] + 16}x24"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(1)
    (OUT / "stills").mkdir(parents=True, exist_ok=True)
    try:
        for scene in scenes:
            for suffix, (sun, day) in MOMENTS.items():
                name = scene + suffix
                qml = OUT / f".still-{name}.qml"
                qml.write_text(STILL_QML % (size[0], size[1], (OUT / f"{scene}.frag.qsb").as_uri(), day, sun))
                code = ("import sys\nfrom PySide6.QtCore import QUrl, QTimer\nfrom PySide6.QtGui import QGuiApplication\nfrom PySide6.QtQuick import QQuickView\n"
                        "app = QGuiApplication(sys.argv); v = QQuickView(); v.setSource(QUrl.fromLocalFile(sys.argv[1])); v.show()\n"
                        "def go():\n    assert v.rendererInterface().graphicsApi().name != 'Software', 'no graphics card: nothing would be painted'\n"
                        "    v.grabWindow().save(sys.argv[2], quality=84); app.quit()\n"
                        "QTimer.singleShot(4000, go); app.exec()\n")
                env = dict(os.environ, DISPLAY=display, QT_QPA_PLATFORM="xcb")
                r = subprocess.run([sys.executable, "-c", code, str(qml), str(OUT / "stills" / f"{name}.jpg")], env=env,
                                   capture_output=True, text=True, timeout=600)
                qml.unlink()
                if r.returncode:
                    sys.exit(f"{name} still: {r.stderr[-800:]}")
                print(f"  {name}: stills/{name}.jpg ({(OUT / 'stills' / f'{name}.jpg').stat().st_size // 1024} KB)")
    finally:
        if xvfb:
            xvfb.terminate()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--size", default="1920x1200")
    ap.add_argument("--only", default="")
    ap.add_argument("--no-stills", action="store_true")
    a = ap.parse_args()
    scenes = [a.only] if a.only else SCENES
    for scene in scenes:
        print(f"  {scene}: " + ", ".join(str(p.relative_to(KIT)) for p in build(scene)))
    if not a.no_stills:
        w, h = (int(x) for x in a.size.split("x"))
        stills(scenes, (w, h))
    return 0


if __name__ == "__main__":
    sys.exit(main())
