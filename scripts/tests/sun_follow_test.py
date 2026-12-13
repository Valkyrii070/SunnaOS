#!/usr/bin/env python3
"""Settings › Appearance › Follow the sun (the shell's SunFollower):

  * its settings: on or off, the time zone's sunrise and sunset or set times (on the half hour), Gradually or At once,
    the scene following the sun, waiting while something is full screen; anything else is refused;
  * light from sunrise, dark from sunset, through a day and into the next, and set times past midnight;
  * Light or Dark picked by hand holds until the sun next turns; turning Follow the sun on acts at once;
  * a turn that comes while a game or video is full screen waits until it isn't (unless told not to wait);
  * Gradually asks the compositor to fade (when it can), At once or Reduce Motion just switch;
  * the painted scenes take the set times; Settings › Appearance shows the choice and today's times.

    sun_follow_test.py <kit root>        (QT_QPA_PLATFORM=offscreen; not as root)

Not seen from here: the compositor's fade itself (a picture of the screen fading over the new look), which needs Sunna's
own compositor running on a graphics card.
"""
import json
import os
import sys
import tempfile
import time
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


from PySide6.QtGui import QGuiApplication  # noqa: E402

app = QGuiApplication(sys.argv)
import huginn_shell as hs  # noqa: E402

folder = Path(tempfile.mkdtemp(prefix="sun-"))


def fresh(values=None):
    path = folder / f"settings-{time.monotonic_ns()}.json"
    if values:
        path.write_text(json.dumps(values), encoding="utf-8")
    return hs.Settings(path, ["aurora", "bifrost", "muspelheim", "niflheim"])


# ---- the settings
s = fresh()
check("off at first, and following the time zone's city", not s.followSun and s.sunTimes == "place")
check("by default it fades, the scene follows, and it waits for full screen", s.sunSwitch == "gradual" and s.sunScene and s.sunWait)
for key, value, ok in [("sunUp", "07:30", True), ("sunUp", "07:15", False), ("sunUp", "24:00", False), ("sunDown", "23:00", True),
                       ("sunDown", "7:00", False), ("sunTimes", "set", True), ("sunTimes", "gps", False), ("sunSwitch", "once", True),
                       ("sunSwitch", "slowly", False), ("followSun", "true", True), ("followSun", "yes", False)]:
    check(f"{key}={value!r} {'taken' if ok else 'refused'}", s._allowed(key, value) == ok)
s2 = fresh({"followSun": "true", "sunTimes": "set", "sunUp": "06:30", "sunDown": "21:00", "sunSwitch": "nope"})
check("saved choices are read back, a bad one falls back", s2.followSun and s2.sunUp == "06:30" and s2.sunDown == "21:00" and s2.sunSwitch == "gradual")


# ---- the follower, on a clock of our own
class Clock:
    def __init__(self):
        self.at = (12, 0)

    def __call__(self):
        h, m = self.at
        return time.struct_time((2026, 12, 11, h, m, 0, 4, 345, 0))


def follower(values, sun=(480, 960)):
    st = fresh(values)
    clock = Clock()
    f = hs.SunFollower(st, run=False, times=lambda: sun, clock=clock)
    fades = []
    f.switching.connect(lambda dark: fades.append(dark))
    return st, f, clock, fades


st, f, clock, fades = follower({"dark": "true", "sunSwitch": "once"})
f.check()
check("off: nothing changes", st.dark)
st.set("followSun", "true")                       # turned on at noon: light at once
check("turned on at noon: light at once", not st.dark)
clock.at = (15, 59); f.check()
check("still light before sunset", not st.dark)
clock.at = (16, 0); f.check()
check("dark from sunset", st.dark)
st.set("dark", "false")                           # picked Light by hand in the evening
clock.at = (20, 0); f.check()
check("Light picked by hand holds through the evening", not st.dark)
clock.at = (7, 59); f.check()
check("…and the night (no new turn)", not st.dark)
clock.at = (8, 0); f.check()
check("the sun rises: still light, and that's the new turn", not st.dark and f._seen is False)
clock.at = (16, 30); f.check()
check("next sunset: dark again", st.dark)
st.set("followSun", "false")
clock.at = (9, 0); f.check()
check("turned off: stays as it was", st.dark)

# full screen
st, f, clock, fades = follower({"dark": "false", "sunSwitch": "once", "followSun": "true"})
f.check()
f.held = True
clock.at = (17, 0); f.check()
check("a turn while a game is full screen waits", not st.dark)
f.held = False
check("…and happens when full screen ends", st.dark)
st, f, clock, fades = follower({"dark": "false", "sunSwitch": "once", "followSun": "true", "sunWait": "false"})
f.check()
f.held = True
clock.at = (17, 0); f.check()
check("told not to wait: it switches anyway", st.dark)

# gradually
st, f, clock, fades = follower({"dark": "false", "followSun": "true"})
f.check()
clock.at = (17, 0); f.check()
check("Gradually without a compositor to fade: just switches", st.dark and not fades)
st, f, clock, fades = follower({"dark": "false", "followSun": "true"})
f.canFade = True
f.check()
clock.at = (17, 0); f.check()
check("Gradually on Sunna's compositor: asks it to fade (it switches under the picture)", fades == [True] and not st.dark)
f.apply(True)
check("…which then switches", st.dark)
st, f, clock, fades = follower({"dark": "false", "followSun": "true", "reduceMotion": "true"})
f.canFade = True
f.check()
clock.at = (17, 0); f.check()
check("Reduce Motion: no fade, just the switch", st.dark and not fades)

# set times, and past midnight
st, f, clock, fades = follower({"dark": "true", "sunSwitch": "once", "followSun": "true", "sunTimes": "set", "sunUp": "06:30", "sunDown": "21:00"})
clock.at = (6, 29); f.check()
check("set times: dark before 06:30", st.dark)
clock.at = (6, 30); f.check()
check("set times: light from 06:30", not st.dark)
st, f, clock, fades = follower({"dark": "true", "sunSwitch": "once", "followSun": "true", "sunTimes": "set", "sunUp": "22:00", "sunDown": "06:00"})
clock.at = (23, 0); f.check()
check("light at night when the times say so (22:00 to 06:00)", not st.dark)
clock.at = (12, 0); f.check()
check("…and dark at noon", st.dark)

# the scenes' sun
check("the scenes take the set times", hs.theme_sun(fresh({"followSun": "true", "sunTimes": "set", "sunUp": "06:30", "sunDown": "21:00"})) == (390, 1260))
check("…but not times past midnight", hs.theme_sun(fresh({"followSun": "true", "sunTimes": "set", "sunUp": "22:00", "sunDown": "06:00"})) == hs.sun_today())
check("…nor when not following", hs.theme_sun(fresh({"sunTimes": "set", "sunUp": "06:30"})) == hs.sun_today())

# ---- the pages
page = (KIT / "apps/qml/SetAppearance.qml").read_text(encoding="utf-8")
check("Appearance offers Light, Dark and Follow the sun", '["sun", "Follow the sun"' in page and 'Settings.set("followSun", "true")' in page)
check("picking Light or Dark stops following", 'Settings.set("followSun", "false")' in page)
for key in ("sunTimes", "sunUp", "sunDown", "sunSwitch", "sunScene", "sunWait"):
    check(f"Appearance sets {key}", f'Settings.set("{key}"' in page)
import huginn_settings as hset  # noqa: E402
sun = hset.sun_here()
check("Settings has today's sunrise and sunset for the page", set(sun) == {"sunrise", "sunset", "place"})
comp = (KIT / "shell/qml/Compositor.qml").read_text(encoding="utf-8")
check("the compositor fades, says when something is full screen, and says it can fade",
      "function onSwitching(dark)" in comp and 'property: "held"; value: !!comp.fullscreenWindow' in comp and "Sun.canFade = true" in comp)
wall = (KIT / "shell/qml/Wallpaper.qml").read_text(encoding="utf-8")
check("the painted scene follows the sun only when asked", "item.followSun = Qt.binding(function () { return Settings.sunScene })" in wall)
check("…and takes a sunrise at midnight as midnight (0 isn't \"no time\")", "Theme.t.sunrise || " not in wall and "Theme.t.sunrise !== undefined" in wall)

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
