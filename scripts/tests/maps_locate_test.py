"""Maps: Find my location (GeoClue, asked once, only when pressed) against a stand-in for GeoClue on D-Bus; the
middle button drags the map; GeoClue's settings for it.

    python3 scripts/tests/maps_locate_test.py [kit]"""
import os
import sys
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]).resolve()
sys.path.insert(0, str(KIT / "apps"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from gi.repository import GLib  # noqa: E402
from PySide6.QtCore import QCoreApplication  # noqa: E402

import huginn_extra as hx  # noqa: E402

ok = bad = 0


def check(name, cond, info=""):
    global ok, bad
    if cond:
        ok += 1
        print(f"ok   {name}")
    else:
        bad += 1
        print(f"FAIL {name}  {str(info)[:300]}")


class FakeGeoClue:
    """GeoClue's manager, a client and a location, as call_sync sees them."""

    def __init__(self, after=2, start_ok=True, running=True):
        self.after, self.start_ok, self.running = after, start_ok, running
        self.calls, self.props, self.polls = [], {}, 0

    def call_sync(self, name, path, iface, method, params, reply, flags, timeout, cancel):
        self.calls.append((path, iface, method, params.unpack() if params is not None else None))
        if not self.running:
            raise GLib.Error("org.freedesktop.DBus.Error.ServiceUnknown")
        if method == "GetClient":
            return GLib.Variant("(o)", ("/org/freedesktop/GeoClue2/Client/1",))
        if method == "Set":
            self.props[params.unpack()[1]] = params.unpack()[2]
            return None
        if method == "Start":
            if not self.start_ok:
                raise GLib.Error("org.freedesktop.DBus.Error.AccessDenied: 'huginn-maps' disallowed, no agent for UID 1000")
            return None
        if method == "Stop":
            self.props["stopped"] = True
            return None
        if method == "Get":
            iface_name, prop = params.unpack()
            if prop == "Location":
                self.polls += 1
                return GLib.Variant("(v)", (GLib.Variant("o", "/org/freedesktop/GeoClue2/Client/1/Location/0" if self.polls > self.after else "/"),))
            return GLib.Variant("(v)", (GLib.Variant("d", {"Latitude": 64.1466, "Longitude": -21.9426, "Accuracy": 42.0}[prop]),))
        raise AssertionError(method)


g = FakeGeoClue()
got = hx.locate_here(bus=g, sleep=lambda s: None)
check("found: latitude, longitude and how sure, once GeoClue has it", got == (64.1466, -21.9426, 42.0), got)
check("…asked as huginn-maps, for the most exact it has; stopped after", g.props.get("DesktopId") == "huginn-maps"
      and g.props.get("RequestedAccuracyLevel") == 8 and g.props.get("stopped"), g.props)
t = [0.0]
slow = FakeGeoClue(after=10 ** 9)
try:
    hx.locate_here(timeout=5, bus=slow, sleep=lambda s: t.__setitem__(0, t[0] + s), clock=lambda: t[0])
    check("nothing found in time: said why, and stopped", False)
except hx.LocateError as e:
    check("nothing found in time: said why, and stopped", "no Wi-Fi or GPS" in str(e) and slow.props.get("stopped"), str(e))
for fake, words in ((FakeGeoClue(start_ok=False), "said no"), (FakeGeoClue(running=False), "isn't running")):
    try:
        hx.locate_here(bus=fake, sleep=lambda s: None)
        check(f"…{words}", False)
    except hx.LocateError as e:
        check(f"GeoClue {words}: said plainly", words in str(e), str(e))
check("the map shows the circle it could be in", hx.zoom_for(40) == 17 and hx.zoom_for(800) == 14 and hx.zoom_for(30000) == 8)

app = QCoreApplication.instance() or QCoreApplication([])
m = hx.Maps(demo=True)
seen = []
m.moved.connect(lambda lat, lon, z: seen.append((lat, lon, z)))
m.locate()
check("Find my location (demo): the map goes there, a result to start a trip from", seen and seen[-1][2] == 17 and m.here["name"] == "Where you are"
      and m.results[0]["detail"] == "Within about 35 m", (seen, m.here))

pane = (KIT / "apps/qml/MapPane.qml").read_text()
maps = (KIT / "apps/qml/Maps.qml").read_text()
check("the middle button drags the map too", "acceptedButtons: Qt.LeftButton | Qt.MiddleButton" in pane)
check("Maps has the button, and says when location is looked up", 'objectName: "locate"' in maps and "only looked up when you press Find my location" in maps)
conf = (KIT / "config/overlay/etc/geoclue/conf.d/90-huginn.conf").read_text()
check("GeoClue: beaconDB for Wi-Fi, nothing sent to it, Maps allowed without an agent",
      "url=https://api.beacondb.net/v1/geolocate" in conf and "submit-data=false" in conf and "[huginn-maps]" in conf and "system=true" in conf)
print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
