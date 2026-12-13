#!/usr/bin/env python3
"""Handing the screen from the sign-in screen to the desktop without a flash (backlog item 33):

  * the sign-in screen's compositor drives the screens as the last person had them (apps/huginn_signind.py,
    screens_for_greeter / give_greeter_screens), so the desktop taking over needs no change of mode;
  * the sign-in screen's moving wallpaper holds still once its last picture is taken (shell/huginn_greeter.py, done;
    GreeterView.qml), so the screen stays at the picture the desktop starts from.

    signin_handover_test.py <kit root>        (QT_QPA_PLATFORM=offscreen; not as root)

Not seen from here: the real handover between two compositors on a graphics card (the mode kept, the picture over the
desktop's first frames fading, render.rs: its size check has a unit test there), and the desktop's pieces coming in
behind that picture before it's shown (Shell.qml, `overlaid`: only under Huginn's compositor, signed in for real).
"""
import json
import os
import pwd
import sys
import tempfile
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("not as root")
KIT = Path(sys.argv[1]).resolve()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["HUGINN_GREETER_LEAVE_SLOWLY"] = "1"
sys.path.insert(0, str(KIT / "apps"))
sys.path.insert(0, str(KIT / "shell"))
import huginn_signind as sd  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print("ok  ", name)
    else:
        failed += 1
        print("FAIL", name, detail)


# ------------------------------------------------------------------------------------- the screens, as the person had them
saved = {
    "_main": "DP-1",
    "Dell U2720Q 1234": {"w": 3840, "h": 2160, "mhz": 59997, "scale": 1.5, "rotation": "normal", "x": 0, "y": 0,
                         "hdr": True, "sdr": 240, "colourProfile": "/home/astrid/.local/share/icc/mine.icc", "mirror": "x"},
    "LG 27GP850 99": {"w": 2560, "h": 1440, "mhz": 165000, "scale": True, "rotation": "sideways", "x": "far"},
    "junk": "not a screen",
}
got = sd.screens_for_greeter(json.dumps(saved))
check("the main screen is kept", got.get("_main") == "DP-1", got)
check("each screen's mode, size of things, rotation and place are kept",
      got.get("Dell U2720Q 1234") == {"w": 3840, "h": 2160, "mhz": 59997, "scale": 1.5, "rotation": "normal", "x": 0, "y": 0}, got)
check("…not HDR, a colour profile or mirroring (the desktop can't set those from behind the sign-in screen)",
      not {"hdr", "sdr", "colourProfile", "mirror"} & set(got.get("Dell U2720Q 1234", {})), got)
check("…and nothing that isn't what it should be", got.get("LG 27GP850 99") == {"w": 2560, "h": 1440, "mhz": 165000} and "junk" not in got, got)
check("nothing saved, or not JSON: nothing", sd.screens_for_greeter("") == {} and sd.screens_for_greeter("{oops") == {}
      and sd.screens_for_greeter("[1, 2]") == {})

me = pwd.getpwuid(os.getuid())
with tempfile.TemporaryDirectory() as tmp:
    home, greeter_home = Path(tmp) / "astrid", Path(tmp) / "greeter"
    (home / ".config/huginn").mkdir(parents=True)
    greeter_home.mkdir()
    greeter =pwd.struct_passwd((*me[:5], str(greeter_home), me[6]))
    person = pwd.struct_passwd((*me[:5], str(home), me[6]))
    (home / ".config/huginn/displays.json").write_text(json.dumps(saved), encoding="utf-8")
    mine = greeter_home / ".config/huginn/displays.json"
    check("the sign-in screen is given them", sd.give_greeter_screens(person, greeter) and mine.is_file())
    check("…as the person had them", json.loads(mine.read_text(encoding="utf-8")) == got if mine.is_file() else False)
    check("…readable by the sign-in screen's account alone", mine.is_file() and mine.stat().st_mode & 0o077 == 0)
    (home / ".config/huginn/displays.json").write_text("{}", encoding="utf-8")
    check("someone who never set their screens: the sign-in screen's go", sd.give_greeter_screens(person, greeter) and not mine.exists())
    (home / ".config/huginn/displays.json").unlink()
    secret = Path(tmp) / "secret.json"
    secret.write_text(json.dumps({"Dell U2720Q 1234": {"w": 1, "h": 1}}), encoding="utf-8")
    (home / ".config/huginn/displays.json").symlink_to(secret)
    sd.give_greeter_screens(person, greeter)
    check("a link in their place isn't followed", not mine.exists())
    mine.parent.mkdir(parents=True, exist_ok=True)
    mine.write_text("{}", encoding="utf-8")
    check("nobody signed in before: none", sd.give_greeter_screens(None, greeter) and not mine.exists())

# ---------------------------------------------------------------------------------------- the scene holds still at its end
from PySide6.QtCore import QUrl  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlComponent, QQmlEngine  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402
import huginn_greeter as hg  # noqa: E402

app = QGuiApplication(sys.argv)
frames = tempfile.mkdtemp()
os.environ["HUGINN_SIGNIN_FRAMES"] = frames
os.environ["HUGINN_SIGNIN_SOCK"] = str(Path(frames) / "nobody.sock")
hg.SOCK = os.environ["HUGINN_SIGNIN_SOCK"]
host = hg.Greeter(app)
engine = QQmlEngine()
engine.rootContext().setContextProperty("Host", host)
wrap = QQmlComponent(engine)
wrap.setData(b'import QtQuick\nimport QtQuick.Window\nWindow { width: 800; height: 500; visible: true; color: "black"\n'
             b' GreeterView { objectName: "view"; anchors.fill: parent; main: true; focus: true } }\n',
             QUrl.fromLocalFile(str(KIT / "shell/qml/wrap.qml")))
win = wrap.create()
check("the sign-in screen loads", win is not None, [e.toString() for e in wrap.errors()])
for _ in range(20):
    app.processEvents()


def scene():
    for item in win.findChildren(QQuickItem):
        if item.property("pace") is not None and item.property("realm") is not None:
            return item
    return None


lw = scene()
check("its moving wallpaper is there", lw is not None, "(LiveWallpaper.qml from config/overlay/usr/share/huginn-os/live)")
if lw is not None:
    check("…moving while someone signs in", lw.property("pace") == 1)
    at_picture = []
    keep = hg.keep_last_pictures
    hg.keep_last_pictures = lambda folder: at_picture.append(lw.property("pace")) or keep(folder)
    host.done()
    hg.keep_last_pictures = keep
    check("the wake's end: it holds still", lw.property("pace") == 0 and host.property("frozen") is True)
    check("…before its last picture is taken (so the screen stays at that picture)", at_picture == [0], at_picture)
    check("…and the picture is kept", any(Path(frames).glob("last-*.png")), os.listdir(frames))

print(f"{passed} passed, {failed} failed", flush=True)
os._exit(1 if failed else 0)
