"""Corsair headsets in Devices (apps/huginn_corsair.py): the reports Huginn sends are byte for byte the ones iCUE sent
in the recordings of the Virtuoso Max Wireless (2026-11-29); nothing else can be sent; the headset's settings, its
lights, its mute button and its battery, against a pretend headset; the link's reading over a real socket; the
service, the access rule and the app's headset page.

    python3 scripts/tests/corsair_test.py [kit]"""
import json
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[2])
sys.path.insert(0, str(KIT / "apps"))
os.environ.setdefault("XDG_RUNTIME_DIR", tempfile.mkdtemp(prefix="cs-run-"))
home = Path(tempfile.mkdtemp(prefix="cs-home-"))
os.environ["XDG_CONFIG_HOME"] = str(home / "config")

import huginn_corsair as cs          # noqa: E402
import huginn_devices as hd          # noqa: E402
import huginn_razer as rz            # noqa: E402

ok = bad = 0


def check(name, cond, info=""):
    global ok, bad
    if cond:
        ok += 1
        print(f"ok   {name}")
    else:
        bad += 1
        print(f"FAIL {name}  {str(info)[:300]}")


def rec(h: str) -> bytes:
    """A report as the recording shows it (the rest of its 64 bytes are zero)."""
    b = bytes.fromhex(h)
    return b + bytes(64 - len(b))


def wait_for(cond, secs=5.0):
    end = time.time() + secs
    while time.time() < end and not cond():
        time.sleep(0.02)
    return cond()


# ================================================================================ the reports, as recorded
dev = cs.fake_device()
fake = dev.link


def last(n=1):
    return fake.sent[-n:]


dev.still_here()
check("still here: to the receiver, then the headset (iCUE's every 24 s)", last(2) == [rec("020812"), rec("020912")])
dev.set_sleep(10)
check("sleep after 10 min: sleep on, then 600 000 ms", last(2) == [rec("0209010d000100"), rec("0209010e00c02709")])
dev.set_sleep(5)
check("…5 min", last(1) == [rec("0209010e00e09304")])
dev.set_sleep(0)
check("…never: sleep off", last(1) == [rec("0209010d000000")])
dev.set_prompts(False)
dev.set_prompts(True)
check("voice prompts off and on (d4: 0, 2)", last(2) == [rec("020901d4000000"), rec("020901d4000200")])
dev.set_sidetone(7)
dev.set_sidetone(95)
dev.set_sidetone(50)
check("sidetone 7, 95 and 50% (47: tenths)", last(3) == [rec("020901470046"), rec("0209014700b603"), rec("0209014700f401")])
dev.set_brightness(0)
dev.set_brightness(50)
check("brightness 0 and 50% (02: tenths)", last(2) == [rec("020901020000"), rec("0209010200f401")])
dev.set_anc("on")
dev.set_anc("off")
check("noise cancelling on and off (d1: 1, 0)", last(2) == [rec("020901d1000100"), rec("020901d1000000")])
check("…transparency is 2 (read from the pattern)", (dev.set_anc("transparency"), fake.props[cs.ANC])[1] == 2 and dev.anc() == "transparency")
fake.sent.clear()
check("battery: 650 tenths is 65%, on battery", dev.battery() == (65, False) and fake.sent == [rec("0209020f00"), rec("0209021000")])
fake.props[cs.BATTERY_STATE] = 1
check("…charging when its state is 1", dev.battery()[1] is True)
dev.set_effect("static", ["#FF3D41"])
check("a colour: the lights taken as iCUE takes them when the headset comes on (03 = 2, handle 0 opened for 22), then 12 00 and six lots of R G B",
      fake.props[cs.MODE] == cs.SOFTWARE and 0 in fake.handles
      and last(3) == [rec("02090103000200"), rec("02090d0022"), rec("02090600140000001200" + "ff3d41" * 6)]
      and fake.lights == ["#FF3D41"] * 6, [r[:12].hex() for r in last(3)])
for colour in ("5DDD32", "3C4BFF", "FFFFFF"):
    dev.set_effect("static", ["#" + colour])
    check(f"…#{colour} as recorded, without opening again", last(1) == [rec("02090600140000001200" + colour.lower() * 6)])
dev.set_effect("none")
check("…off: dark", fake.lights == ["#000000"] * 6)
dev.set_effect("own")
check("its own lights again: the handle closed, 03 = 1", fake.props[cs.MODE] == cs.HARDWARE and not fake.handles and not dev.software
      and last(2) == [rec("0209050100"), rec("02090103000100")])
d2 = cs.fake_device()
d2.link.props[cs.MODE], d2.link.handles = cs.SOFTWARE, {0}         # another program left the handle open
d2.set_effect("static", ["#22B8CF"])
check("a handle left open from before: closed and opened again", d2.link.lights == ["#22B8CF"] * 6)

# ================================================================================ nothing else
refused = []
for who, cmd, args in [(cs.HEADSET, cs.SET, bytes([cs.BATTERY, 0, 0, 0, 0, 0])), (cs.HEADSET, cs.SET, bytes([0x13, 0, 1, 0, 0, 0])),
                       (cs.HEADSET, cs.GET, bytes([0x13, 0])), (cs.RECEIVER, cs.SET, bytes([cs.MODE, 0, 2, 0, 0, 0])),
                       (cs.HEADSET, cs.OPEN, bytes([1, 2])), (cs.HEADSET, cs.OPEN, bytes([0, 0x01])), (cs.HEADSET, cs.OPEN, bytes([0, 0x35])),
                       (cs.HEADSET, cs.CLOSE, bytes([1, 1])), (cs.HEADSET, 0x07, b""),
                       (cs.HEADSET, cs.WRITE, bytes([1, 2, 0, 0, 0, 1, 1])), (cs.HEADSET, cs.WRITE, bytes([0, 3, 0, 0, 0, 0x13, 0, 0])),
                       (0x07, cs.PING, b""), (cs.HEADSET, 0x08, bytes([0]))]:
    try:
        cs.report(who, cmd, args)
    except ValueError:
        refused.append(cmd)
check("refused: setting the battery, unknown properties, the receiver's own settings, other handles and what's behind them, "
      "reads of data, firmware and pairing commands", len(refused) == 13, refused)

# ================================================================================ off, no, buttons
off = cs.fake_device(asleep=True)
try:
    off.battery()
    check("a headset that's off: Asleep", False)
except rz.Asleep:
    check("a headset that's off: Asleep", True)
try:
    dev.set(cs.ANC, 7)
    check("a value it refuses while it's on: Unsupported, not Asleep", False)
except rz.Unsupported:
    check("a value it refuses while it's on: Unsupported, not Asleep", True)
except rz.Asleep:
    check("a value it refuses while it's on: Unsupported, not Asleep", False, "Asleep")
pressed = []
dev.on_button = pressed.append
fake.press(0x01)
fake.press(0x00)
fake.press(0x02)
fake.press(0x03)
check("the mute button: once each time it goes down (not when let go, not for another button)", pressed == ["mute", "mute"], pressed)
changes = []
dev.on_change = lambda p, v: changes.append((p, v))
fake.on_news(rec("030101480001"))
fake.on_news(rec("030101100002"))
check("news of a property: the cable in, on battery", changes == [(0x48, 1), (0x10, 2)], changes)
check("report descriptors: numbered or not", cs.has_report_ids(bytes.fromhex("0601ff0901a1018501")) and not cs.has_report_ids(bytes.fromhex("0601ff0901a101150026ff00c0"))
      and cs.has_report_ids(bytes.fromhex("fe0200aabb8502")))

# ================================================================================ the link, over a real socket
a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
heard = []


def receiver(sock, numbered):
    pretend = cs.Fake()
    while True:
        try:
            got = sock.recv(128)
        except OSError:
            return
        if not got:
            return
        heard.append(got)
        rep = got if numbered else got[1:]
        try:
            if rep[2] == cs.GET:                                      # a stale answer to something else first
                sock.send(rec("010112"))
            sock.send(rec("030102" + "01"))                           # and the mute button, in between
            sock.send(pretend.exchange(rep))
        except OSError:
            return


threading.Thread(target=receiver, args=(b, True), daemon=True).start()
link = cs.Link("socket", True, fd=os.dup(a.fileno()))
real = cs.Device(cs.Found(0x2A02, cs.MODELS[0x2A02], "socket", "1-4"), link)
seen = []
real.on_button = seen.append
check("the link: an answer found among news and a stale answer", real.battery() == (65, False) and wait_for(lambda: seen))
check("…the report written as is (numbered: our 02 is its number)", heard[0] == rec("0209020f00"))
real.close()
a2, b2 = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
threading.Thread(target=receiver, args=(b2, False), daemon=True).start()
heard.clear()
link2 = cs.Link("socket", False, fd=os.dup(a2.fileno()))
check("…unnumbered: a 0 in front", cs.Device(cs.Found(0x2A02, cs.MODELS[0x2A02], "s", "1-4"), link2).sidetone() == 50 and heard[0] == b"\0" + rec("0209024700"))
b2.close()
time.sleep(0.6)
try:
    link2.exchange(rec("020912"))
    check("…the receiver unplugged: OSError", False)
except OSError:
    check("…the receiver unplugged: OSError", True)

# finding it
sysfs = home / "sys/class/hidraw"
for name, iface, desc in (("hidraw3", 4, "0601ff0901a1018501"), ("hidraw2", 3, "050c0901a101")):
    d = home / f"sys/devices/usb1/1-4/1-4:1.{iface}/0003:1B1C:2A02.000{iface}"
    d.mkdir(parents=True)
    (d / "uevent").write_text("DRIVER=hid-generic\nHID_ID=0003:00001B1C:00002A02\nHID_NAME=Corsair\n")
    (d / "report_descriptor").write_bytes(bytes.fromhex(desc))
    (sysfs / name).mkdir(parents=True)
    os.symlink(d, sysfs / name / "device")
found = cs.find(str(sysfs), "/dev")
check("found: the receiver by its interface 4 only, numbered", [(f.node, f.port, f.numbered) for f in found] == [("/dev/hidraw3", "1-4", True)], found)

# ================================================================================ the manager and the service
cfgp = home / "devices.json"
mgr = hd.demo_manager(cfgp)
mgr.scan()
hs = mgr.devices["fake-virtuoso"]
for n in mgr.devices:
    mgr.apply(n)
hf = hs.link
check("the manager: the headset is one of the devices; nothing set that the person hasn't (its lights its own)",
      hs.model.kind == "headset" and not [r for r in hf.sent if r[2] == cs.SET] and hf.props[cs.MODE] == cs.HARDWARE)
st = mgr.read("fake-virtuoso")
check("…read: battery, sidetone, noise cancelling, sleep, prompts", st["battery"] == 72 and st["sidetone"] == 50 and st["anc"] == "off"
      and st["sleep"] == 5 and st["prompts"] is True and st["driven"] is False and st["serial"] == "", st)
mgr.change("virtuoso-max", "anc", "on")
mgr.change("virtuoso-max", "sidetone", 30)
mgr.change("virtuoso-max", "sleep", 30)
mgr.change("virtuoso-max", "light", {"effect": "static", "colours": ["#8B5CF6"]})
check("…changes go in: noise cancelling, sidetone, sleep, a colour", hf.props[cs.ANC] == 1 and hf.props[cs.SIDETONE] == 300
      and hf.props[cs.SLEEP_AFTER] == 1800000 and hf.lights == ["#8B5CF6"] * 6)
mgr.change("viper-ultimate", "light", {"effect": "spectrum"}, shared=True)
check("…Same lighting on every device leaves the headset alone", hf.lights == ["#8B5CF6"] * 6
      and mgr.devices["fake-viper"].link.state["effect"]["name"] == "spectrum" and mgr.devices["fake-dsv2"].link.state["effect"]["name"] == "spectrum")
vals = hd.headset_values(hd.load_config(cfgp), hs.model, {"sidetone": 80, "anc": "off", "sleep": 10, "prompts": False, "brightness": 70})
check("the page shows what was set here over what the headset says", vals["anc"] == "on" and vals["sidetone"] == 30 and vals["sleep"] == 30
      and vals["prompts"] is False and vals["brightness"] == 70 and vals["effect"] == "static" and vals["colour"] == "#8B5CF6", vals)
status = hd.status_of(mgr, {"fake-virtuoso": {"battery": 72, "charging": False}})
check("…its battery goes to the top bar, as a headset", any(d["kind"] == "headset" and d["battery"] == 72 for d in status["devices"]))

muted = []
smgr = hd.demo_manager(home / "service.json")
hd.save_config({"devices": {"virtuoso-max": {"light": {"effect": "static", "colours": ["#E5484D"]}}}}, smgr.config)
hd.service(smgr, once=True, clock=lambda: 1000.0, warn=lambda *a: None, mute=lambda pid: muted.append(pid))
sh = smgr.devices["fake-virtuoso"].link
check("the service: the headset's colour put in when it appears", sh.lights == ["#E5484D"] * 6 and sh.props[cs.MODE] == cs.SOFTWARE)
sh.press(0x01)
check("…its mute button, with Sunna's lights: PipeWire mutes it", wait_for(lambda: muted == [0x2A02]), muted)
sh.sent.clear()
sh.props[cs.MODE], sh.handles, sh.lights = cs.HARDWARE, set(), []                       # turned off and on
smgr.devices["fake-virtuoso"].software = True
t = [1000.0]
hd.service(smgr, once=True, clock=lambda: t[0] + 25, warn=lambda *a: None, mute=lambda pid: muted.append(pid))
check("…every 20 s: still here; turned off and on, its colour again", rec("020812") in sh.sent and sh.lights == ["#E5484D"] * 6)
sh.power_cycle()
check("…the receiver says it went and came back: the headset is driving itself again", smgr.devices["fake-virtuoso"].redo == {"all"}
      and sh.props[cs.MODE] == cs.HARDWARE and sh.lights == [])
hd.service(smgr, once=True, clock=lambda: t[0] + 26, warn=lambda *a: None, mute=lambda pid: muted.append(pid))
check("…so the service puts its settings and colour back at once", sh.lights == ["#E5484D"] * 6 and sh.props[cs.MODE] == cs.SOFTWARE
      and not smgr.devices["fake-virtuoso"].redo)
sh.lights = []
sh.on_news(rec("030101d00001"))
hd.service(smgr, once=True, clock=lambda: t[0] + 27, warn=lambda *a: None, mute=lambda pid: muted.append(pid))
check("…and its lights again when it's put on (d0), as iCUE does", sh.lights == ["#E5484D"] * 6)
hd.save_config({}, smgr.config)
smgr.apply("fake-virtuoso")
muted.clear()
sh.press(0x00)
sh.press(0x01)
time.sleep(0.3)
check("…with its own lights, the button is the headset's: nothing muted here", muted == [] and sh.props[cs.MODE] == cs.HARDWARE)

import huginn_lighting as hl          # noqa: E402


class NoLights:
    def __init__(self, mgr):
        pass

    def start(self):
        pass

    def devices_changed(self):
        pass


real_engine, hl.Engine = hl.Engine, NoLights
emgr = hd.demo_manager(home / "exit.json")
hd.save_config({"devices": {"virtuoso-max": {"light": {"effect": "static", "colours": ["#3DD68C"]}}}}, emgr.config)


def stop(_):
    raise SystemExit(0)


try:
    hd.service(emgr, once=False, warn=lambda *a: None, sleep=stop, mute=lambda pid: None)
except SystemExit:
    pass
hl.Engine = real_engine
check("…when the service stops (logging out): the headset gets its own lights and mute button back",
      emgr.devices["fake-virtuoso"].link.props[cs.MODE] == cs.HARDWARE)

dump = [{"id": 40, "type": "PipeWire:Interface:Device", "info": {"props": {"device.vendor.id": "0x1b1c", "device.product.id": "0x2a02"}}},
        {"id": 41, "type": "PipeWire:Interface:Device", "info": {"props": {"device.vendor.id": "0x1532", "device.product.id": "0x007b"}}},
        {"id": 52, "type": "PipeWire:Interface:Node", "info": {"props": {"media.class": "Audio/Sink", "device.id": 40}}},
        {"id": 53, "type": "PipeWire:Interface:Node", "info": {"props": {"media.class": "Audio/Source", "device.id": 40}}},
        {"id": 54, "type": "PipeWire:Interface:Node", "info": {"props": {"media.class": "Audio/Source", "device.id": 41}}}]
ran = []


class Done:
    def __init__(self, out=""):
        self.stdout = out


def run(cmd, **kw):
    ran.append(cmd)
    return Done(json.dumps(dump) if cmd[0] == "pw-dump" else "")


check("PipeWire: the headset's microphone, not its speakers or another device's", hd.headset_sources(dump, 0x1B1C, 0x2A02) == [53])
check("…muted with wpctl, toggled", hd.mute_headset(0x2A02, run) and ran[-1] == ["wpctl", "set-mute", "53", "toggle"])
check("…a game's lighting never draws on it", "if dev.model.kind == \"headset\"" in (KIT / "apps/huginn_lighting.py").read_text())

# ================================================================================ access, the app
rule = (KIT / "config/overlay/etc/udev/rules.d/70-huginn-corsair.rules").read_text()
line = next((ln for ln in rule.splitlines() if "2a02" in ln and "uaccess" in ln), "")
check("udev: the Virtuoso Max's receiver, interface 4 only", 'ENV{ID_USB_INTERFACE_NUM}=="04"' in line and 'ATTRS{idVendor}!="1b1c"' in rule
      and 'IMPORT{builtin}="usb_id"' in rule)

from PySide6.QtGui import QGuiApplication          # noqa: E402
qapp = QGuiApplication.instance() or QGuiApplication(["devices"])
back = hd.Devices(demo=True)
end = time.time() + 10
while time.time() < end and not back.headset.get("values"):
    qapp.processEvents()
    time.sleep(0.02)
h = back.headset
check("the app (demo): the headset, set here, with what it says", h.get("supported") and h["name"] == "Corsair Virtuoso Max Wireless"
      and h["state"]["battery"] == 72 and h["values"]["anc"] == "off" and h["values"]["effect"] == "own"
      and "headset" not in [d["kind"] for d in back.devices], h)
back.setAnc("transparency")
back.setHeadsetLight("static", "#F59E0B")
back.setHeadsetSleep(60)
hfake = back.mgr.devices["fake-virtuoso"].link
end = time.time() + 5
while time.time() < end and (hfake.lights != ["#F59E0B"] * 6 or hfake.props.get(cs.SLEEP_AFTER) != 3600000):
    qapp.processEvents()
    time.sleep(0.02)
check("…its page's changes reach it: transparency, a colour, sleep after an hour",
      hfake.props[cs.ANC] == 2 and hfake.lights == ["#F59E0B"] * 6 and hfake.props[cs.SLEEP_AFTER] == 3600000
      and back.headset["values"]["anc"] == "transparency" and back.headset["values"]["colour"] == "#F59E0B")
print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
