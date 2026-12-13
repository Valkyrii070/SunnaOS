"""Devices: Razer mice, keyboards and docks spoken to directly (apps/huginn_razer.py), the app and service that keep
them as set (apps/huginn_devices.py), and game lighting (apps/huginn_lighting.py).
Covered here, without a device:
- the reports, byte for byte as OpenRazer's driver builds them, and nothing outside the allowed commands;
- a pretend device answering them: battery, DPI and its stages, polling, sleep, the warning, brightness, effects,
  custom frames, a device asleep;
- finding devices in a made-up /sys, by the one interface each model's settings go through;
- hidraw's buffers (the report number in front), with the kernel's ioctls stood in for;
- the settings: defaults, per device, the same lighting on everything, put back on connect and when one wakes;
- the service: batteries for the top bar, one warning when low;
- game lighting: the keys of a game, Chroma's REST API for real over HTTP, Counter-Strike 2's and Dota 2's game state,
  which game is running, and the engine drawing on devices then handing them back;
- the udev rule, and the app in demo mode.
Usage: devices_test.py <kit root>   (never as root)"""
import json, os, sys, tempfile, threading, time, urllib.request
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root")
home = Path(tempfile.mkdtemp(prefix="devices-"))
os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "config"), XDG_RUNTIME_DIR=str(home / "run"), QT_QPA_PLATFORM="offscreen")
(home / "run").mkdir()
sys.path[:0] = [str(KIT / "apps")]
import huginn_razer as rz
import huginn_devices as hd
import huginn_lighting as hl

ok = bad = 0
def check(name, cond, extra=""):
    global ok, bad
    if cond:
        ok += 1
    else:
        bad += 1
        print("FAIL", name, extra, flush=True)

# ================================================================================ reports
r = rz.report(0x04, 0x05, 0x07, bytes([1, 0x03, 0x20, 0x03, 0x20, 0, 0]), 0xFF)
check("a report: 90 bytes, transaction id, size, class, command, arguments, and the XOR of bytes 2-87",
      len(r) == 90 and r[1] == 0xFF and r[5] == 0x07 and r[6] == 0x04 and r[7] == 0x05 and r[8:13] == bytes([1, 3, 0x20, 3, 0x20])
      and r[88] == rz.crc(r) and r[89] == 0)
try:
    rz.report(0x00, 0x46, 0x01)                                   # (a receiver's pairing step)
    check("anything outside the allowed commands is refused", False)
except ValueError:
    check("anything outside the allowed commands is refused", True)
check("nothing allowed changes the device's mode, pairs a receiver or writes firmware",
      not rz.ALLOWED & {(0x00, 0x04), (0x00, 0x40), (0x00, 0x41), (0x00, 0x42), (0x00, 0x46), (0x07, 0x10)} and {c for c, _ in rz.ALLOWED} == {0x00, 0x04, 0x07, 0x0F})
vu, ds = rz.MODELS[0x007B], rz.MODELS[0x0290]
# what OpenRazer's razer_chroma_extended_matrix_effect_* put in the arguments
expect = {("static", ("#112233",)): (0x09, [1, 5, 1, 0, 0, 1, 0x11, 0x22, 0x33]),
          ("spectrum", ()): (0x06, [1, 5, 3]), ("none", ()): (0x06, [1, 5, 0]),
          ("wave", ()): (0x06, [1, 5, 4, 1, 0x28]),
          ("breath", ()): (0x06, [1, 5, 2]), ("breath", ("#FF0000",)): (0x09, [1, 5, 2, 1, 0, 1, 255, 0, 0]),
          ("breath", ("#FF0000", "#0000FF")): (0x0C, [1, 5, 2, 2, 0, 2, 255, 0, 0, 0, 0, 255]),
          ("reactive", ("#00FF00",)): (0x09, [1, 5, 5, 0, 2, 1, 0, 255, 0]),
          ("starlight", ()): (0x06, [1, 5, 7, 0, 2]), ("starlight", ("#010203",)): (0x09, [1, 5, 7, 0, 2, 1, 1, 2, 3])}
check("effects, argument for argument as OpenRazer's driver builds them (keyboard backlight)",
      all(rz.effect_args(ds, n, c) == (size, bytes(a)) for (n, c), (size, a) in expect.items()),
      [(n, rz.effect_args(ds, n, c)) for (n, c), _ in expect.items() if rz.effect_args(ds, n, c) != (_[0], bytes(_[1]))])
check("…the mouse's on its logo, the dock's on its one light; custom frames as 0x0C 0 0 8",
      rz.effect_args(vu, "static", ["#FFFFFF"])[1][:3] == bytes([1, 4, 1]) and rz.effect_args(rz.MODELS[0x007E], "spectrum")[1][:3] == bytes([1, 0, 3])
      and rz.effect_args(vu, "custom") == (0x0C, bytes([0, 0, 8])))
try:
    rz.effect_args(vu, "wave")
    check("an effect the model hasn't got is refused before anything is sent", False)
except ValueError:
    check("an effect the model hasn't got is refused before anything is sent", True)
check("models: the interface and transaction ids OpenRazer uses (Viper Ultimate 0/0xFF/0x3F, DeathStalker V2 Pro by receiver 2/0x9F, by cable 3/0x1F/0x3F)",
      (vu.iface, vu.tid, vu.fx) == (0, 0xFF, 0x3F) and (ds.iface, ds.tid, ds.fx) == (2, 0x9F, 0x9F)
      and (rz.MODELS[0x0292].iface, rz.MODELS[0x0292].tid, rz.MODELS[0x0292].fx) == (3, 0x1F, 0x3F) and (ds.rows, ds.cols) == (6, 22)
      and (rz.MODELS[0x0296].rows, rz.MODELS[0x0296].cols) == (6, 17) and vu.dpi_max == 20000)

# ================================================================================ a pretend device
m = rz.fake_device(0x007B, battery=163, charging=False)
check("battery: 0-255 as a percent, and charging", m.battery() == (64, False))
m.set_dpi(1600)
check("DPI: set and read back (X and Y)", m.dpi() == (1600, 1600))
m.set_dpi(99999)
check("…kept within the sensor's 100 to 20000", m.dpi() == (20000, 20000))
m.set_dpi_stages(3, [(400, 400), (800, 800), (1600, 1600), (6400, 6400)])
check("DPI stages: four, the third in use, read back", m.dpi_stages() == (3, [(400, 400), (800, 800), (1600, 1600), (6400, 6400)]), m.dpi_stages())
sent = [q for q in m.link.sent if (q["cls"], q["cid"]) == (0x04, 0x06)][-1]
check("…as OpenRazer lays them out: varstore, active, count, then index (from 0), X, Y, 0, 0 each",
      list(sent["args"][:17]) == [1, 3, 4, 0, 1, 0x90, 1, 0x90, 0, 0, 1, 3, 0x20, 3, 0x20, 0, 0], list(sent["args"][:17]))
for hz in (125, 500, 1000):
    m.set_polling(hz)
    check(f"polling {hz} Hz", m.polling() == hz)
m.set_idle(30)
check("sleep after: at least a minute", m.idle() == 60)
m.set_idle(600)
check("…ten minutes", m.idle() == 600)
m.set_low_battery(15)
check("the low-battery warning, as a percent", m.low_battery() == 15)
m.set_brightness(50)
check("brightness", m.brightness() == 50)
m.set_effect("breath", ["#FF0000", "#00FF00"])
check("an effect, as the device keeps it", m.link.state["effect"] == {"name": "breath", "colours": ["#FF0000", "#00FF00"], "speed": 0, "direction": 2})
check("serial and firmware", m.serial() == "PM2041H12345678" and m.firmware() == "1.3")
k = rz.fake_device(0x0290)
k.frame([[(r * 40, c * 10, 7) for c in range(22)] for r in range(6)])
check("a custom frame: six rows of 22, then shown", len(k.link.state["rows"]) == 6 and k.link.state["rows"][5][21] == "#C8D207" and k.link.state["effect"] == {"name": "custom"})
check("…rows go without waiting for an answer, the switch to showing them with one",
      [q["cid"] for q in k.link.sent[-7:]] == [3, 3, 3, 3, 3, 3, 2])
sleepy = rz.fake_device(0x007B, asleep=True)
try:
    sleepy.battery()
    check("a wireless mouse that doesn't answer is asleep", False)
except rz.Asleep:
    check("a wireless mouse that doesn't answer is asleep", True)
try:
    rz.fake_device(0x007E).dpi()
    check("the dock has no sensor: it says so", False)
except rz.Unsupported:
    check("the dock has no sensor: it says so", True)

# ================================================================================ finding them
sysfs, dev = home / "sys", home / "dev"
def plug(n, pid, iface, port="1-4", vid=0x1532):
    usbif = home / "usb" / port / f"{port}:1.{iface}" / f"0003:{vid:04X}:{pid:04X}.{n:04d}"
    usbif.mkdir(parents=True)
    (usbif / "uevent").write_text(f"DRIVER=hid-generic\nHID_ID=0003:{vid:08X}:{pid:08X}\nHID_NAME=Razer\n")
    (sysfs / f"hidraw{n}").mkdir(parents=True)
    (sysfs / f"hidraw{n}" / "device").symlink_to(usbif)
for i in range(4):
    plug(i, 0x007B, i, "1-4")                                     # the Viper's receiver: interfaces 0-3
for i in range(4):
    plug(10 + i, 0x0290, i, "1-5.2")                              # the keyboard's
plug(20, 0x007E, 0, "1-6")
plug(21, 0x0BDA, 0, "1-7", vid=0x046D)                            # someone else's
found = rz.find(str(sysfs), str(dev))
check("found: each device once, by the interface its settings go through, with the USB port it's in",
      sorted((f.pid, f.node, f.port) for f in found) == [(0x007B, str(dev / "hidraw0"), "1-4"), (0x007E, str(dev / "hidraw20"), "1-6"), (0x0290, str(dev / "hidraw12"), "1-5.2")],
      [(hex(f.pid), f.node, f.port) for f in found])
check("nothing found where there's no /sys", rz.find(str(home / "nothing")) == [])

# ================================================================================ hidraw's buffers
import fcntl
calls = []
real_ioctl, real_flock = fcntl.ioctl, fcntl.flock
def fake_ioctl(fd, req, buf):
    calls.append((req, bytes(buf)))
    if req == rz.HIDIOCGFEATURE:
        ans = bytearray(calls[-2][1][1:])
        ans[0], ans[8:10] = rz.OK, bytes([0, 200])
        buf[1:] = ans                                             # the kernel keeps the report number in front
    return 0
fcntl.ioctl, fcntl.flock = fake_ioctl, lambda fd, op: None
try:
    (home / "node").write_bytes(b"")
    link = rz.Hidraw(str(home / "node"))
    d = rz.Device(rz.Found(0x007B, vu, str(home / "node"), "1-4"), link)
    lvl = d.ask(0x07, 0x80, 0x02)[1]
finally:
    fcntl.ioctl, fcntl.flock = real_ioctl, real_flock
check("hidraw: a 91-byte feature report with report number 0 in front, then the answer read the same way",
      [c[0] for c in calls] == [rz.HIDIOCSFEATURE, rz.HIDIOCGFEATURE] and len(calls[0][1]) == 91 and calls[0][1][0] == 0
      and calls[0][1][7:9] == bytes([0x07, 0x80]) and lvl == 200)
check("the ioctl numbers: _IOC(read|write, 'H', 6 and 7, 91)", rz.HIDIOCSFEATURE == 0xC05B4806 and rz.HIDIOCGFEATURE == 0xC05B4807,
      (hex(rz.HIDIOCSFEATURE), hex(rz.HIDIOCGFEATURE)))

# ================================================================================ settings
cfgp = home / "config" / "huginn" / "devices.json"
mgr = hd.demo_manager(cfgp)
added, gone = mgr.scan()
check("four pretend devices (with the headset)", len(added) == 4 and not gone)
for n in added:
    mgr.apply(n)
viper = mgr.devices["fake-viper"]
check("defaults put in: four stages with 800 in use, 1000 Hz, five minutes' sleep, colour cycle on the mouse, wave on the keyboard",
      viper.dpi_stages() == (2, [(400, 400), (800, 800), (1600, 1600), (3200, 3200)]) and viper.polling() == 1000 and viper.idle() == 300
      and viper.link.state["effect"]["name"] == "spectrum" and mgr.devices["fake-dsv2"].link.state["effect"]["name"] == "wave")
mgr.change("viper-ultimate", "stages", [[800, 800], [2400, 2400]])
mgr.change("viper-ultimate", "active", 2)
check("a change is saved and goes in at once", viper.dpi_stages() == (2, [(800, 800), (2400, 2400)])
      and json.loads(cfgp.read_text())["devices"]["viper-ultimate"]["active"] == 2)
mgr.change("viper-ultimate", "light", {"effect": "static", "colours": ["#E5484D"]})
check("…lighting on one device only", viper.link.state["effect"]["colours"] == ["#E5484D"] and mgr.devices["fake-dsv2"].link.state["effect"]["name"] == "wave")
mgr.change("viper-ultimate", "light", {"effect": "static", "colours": ["#4C8BF5"]}, shared=True)
check("Same lighting on every device: all three steady blue", all(d.link.state["effect"] == {"name": "static", "colours": ["#4C8BF5"], "speed": 0, "direction": 0}
                                                                   for d in mgr.devices.values() if d.model.kind != "headset"), [getattr(d.link, "state", {}).get("effect") for d in mgr.devices.values()])
mgr.change("deathstalker-v2-pro", "light", {"effect": "wave"})
check("…and a keyboard-only effect becomes the nearest on the mouse (colour cycle)", viper.link.state["effect"]["name"] == "spectrum"
      and mgr.devices["fake-dsv2"].link.state["effect"]["name"] == "wave")
viper.link.asleep = True
check("asleep when it came: left pending", not mgr.apply("fake-viper") and "fake-viper" in mgr.pending)
viper.link.asleep = False
check("…and put in once it answers", mgr.apply("fake-viper") and "fake-viper" not in mgr.pending)

# ================================================================================ the service
warned = []
st_mgr = hd.demo_manager(home / "svc.json")
st_mgr.scan()
st_mgr.devices["fake-viper"].link.state["battery"] = 20               # 8%
hd.RUNTIME = home / "run" / "huginn" / "devices.json"
hd.service(st_mgr, once=True, warn=lambda t, b: warned.append(t))
st = json.loads(hd.RUNTIME.read_text())
check("batteries for the top bar: the mouse, the keyboard and the headset (the dock has none), with each one's warning level",
      sorted((d["name"], d["battery"], d["charging"], d["low"]) for d in st["devices"] if d["battery"] >= 0)
      == [("Corsair Virtuoso Max Wireless", 72, False, 15), ("Razer DeathStalker V2 Pro", 81, True, 15), ("Razer Viper Ultimate", 8, False, 15)], st)
check("one warning for the low mouse, none for the charging keyboard", warned == ["Razer Viper Ultimate is low"], warned)

# ================================================================================ game lighting
g = hl.draw_keys(6, 22, {"base": "#101010", "pick": "#3DD68C", "keys": "wasd"})
check("keys: W, A, S and D picked out on Chroma's grid, the rest the base colour",
      g[2][3] == (0x3D, 0xD6, 0x8C) and g[3][2] == g[3][3] == g[3][4] == (0x3D, 0xD6, 0x8C) and g[0][0] == (16, 16, 16)
      and sum(1 for row in g for c in row if c == (0x3D, 0xD6, 0x8C)) == 4)
check("…a TKL has no number pad to light", len(hl.draw_keys(6, 17, {"base": "#000000", "pick": "#FFFFFF", "keys": "shooter"})[0]) == 17)
s1 = hl.draw_sound(6, 22, 0.5, [1.0] + [0.0] * 11, 0)
check("sound: the bass end of the keyboard full, the treble end dark", s1[0][0] != (4, 6, 10) and s1[0][21] == (4, 6, 10) and s1[5][0] != (4, 6, 10))
custom = [[(r << 16) | (c << 8) | 0x10 for c in range(22)] for r in range(6)]
check("Chroma: a keyboard's custom grid, its colours as BGR", hl.draw_chroma(6, 22, "keyboard", {"keyboard": {"effect": "CHROMA_CUSTOM", "param": custom}}, 0)[2][5] == (0x10, 5, 2))
check("…a static colour on the mouse; the mouse grid's logo (row 7, column 3)",
      hl.draw_chroma(1, 1, "mouse", {"mouse": {"effect": "CHROMA_STATIC", "param": {"color": 0xFF0000}}}, 0) == [[(0, 0, 255)]]
      and hl.draw_chroma(1, 1, "mouse", {"mouse": {"effect": "CHROMA_CUSTOM2", "param": [[0] * 7] * 7 + [[0, 0, 0, 0x00FF00, 0, 0, 0]] + [[0] * 7]}}, 0) == [[(0, 255, 0)]])
ck = [[0] * 22 for _ in range(6)]
ck[2][3] = 0x01000000 | 0x0000FF
check("…custom keys over a base", hl.draw_chroma(6, 22, "keyboard", {"keyboard": {"effect": "CHROMA_CUSTOM_KEY", "param": {"color": [[0x00FF00] * 22] * 6, "key": ck}}}, 0)[2][3] == (255, 0, 0))

# Chroma's REST API, for real over HTTP
from http.server import ThreadingHTTPServer
chroma = hl.Chroma()
hl.Handler.chroma = chroma
srv = ThreadingHTTPServer(("127.0.0.1", 0), hl.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_address[1]}"
def call(method, url, body=None):
    req = urllib.request.Request(url if url.startswith("http") else base + url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=5).read())
info = call("GET", "/razer/chromasdk")
sess = call("POST", "/razer/chromasdk", {"title": "A Game", "description": "", "author": {"name": "x", "contact": "y"}, "device_supported": ["keyboard", "mouse"], "category": "game"})
uri = sess["uri"].replace(f"localhost:{hl.PORT}", f"127.0.0.1:{srv.server_address[1]}")
check("Chroma: the version, and a session with its own address, as Razer's server answers",
      "version" in info and isinstance(sess["sessionid"], int) and sess["uri"].endswith(f"/sessions/{sess['sessionid']}/chromasdk"))
check("…an effect put straight on", call("PUT", uri + "/keyboard", {"effect": "CHROMA_STATIC", "param": {"color": 255}}) == {"result": 0}
      and chroma.active()["keyboard"]["param"]["color"] == 255)
made = call("POST", uri + "/mouse", {"effect": "CHROMA_STATIC", "param": {"color": 0x00FF00}})
check("…one made first and used later by its id", made["result"] == 0 and "mouse" not in chroma.active()
      and call("PUT", uri + "/effect", {"id": made["id"]}) == {"result": 0} and chroma.active()["mouse"]["param"]["color"] == 0x00FF00)
check("…a heartbeat", "tick" in call("PUT", uri + "/heartbeat"))
call("DELETE", uri)
check("…and ended: nothing active", chroma.active() == {})
s2 = chroma.open({"title": "Quiet"})
chroma.sessions[s2["sessionid"]]["seen"] -= 30
chroma.sessions[s2["sessionid"]]["current"]["keyboard"] = {"effect": "CHROMA_NONE"}
check("…a session not heard from for 15 s has gone", chroma.active() == {} and not chroma.sessions)
try:
    call("GET", "/nothing")
    check("unknown paths: not found", False)
except urllib.error.HTTPError as e:
    check("unknown paths: not found", e.code == 404)

# game state
cfg_text = hl.gsi_config("cs2")
check("Counter-Strike 2's file: Sunna's address, health, flashes and the bomb asked for",
      f'"uri" "http://127.0.0.1:{hl.PORT}/gsi/cs2"' in cfg_text and '"player_state" "1"' in cfg_text and '"bomb" "1"' in cfg_text)
cs = hl.gsi_state("cs2", {"player": {"state": {"health": 40, "flashed": 0, "burning": 0}}, "round": {"bomb": "planted"}}, {})
check("…its message read: 40 health, the bomb planted", cs["health"] == 40 and cs["bomb"] == "planted")
red = hl.draw_game(6, 22, {**cs, "bomb": ""}, 0)
check("…drawn: the function row a health bar (5 of 12 lit)", sum(1 for c in red[0][3:15] if c != (20, 4, 4)) == 5)
flash = hl.draw_game(1, 1, {**cs, "flashed": 255}, 0)
check("…flashed: white", flash == [[(255, 255, 255)]])
dota = hl.gsi_state("dota2", {"hero": {"health_percent": 70, "mana_percent": 50, "alive": True}}, {})
check("Dota 2: health and mana; mana on the number row", dota["health"] == 70 and sum(1 for c in hl.draw_game(6, 22, dota, 0)[1][2:12] if c == (40, 90, 255)) == 5)
games_dir = home / "steam" / "Counter-Strike Global Offensive"
(games_dir / "game" / "csgo").mkdir(parents=True)
places = hl.gsi_places([{"appid": "730", "folder": str(games_dir)}, {"appid": "570", "folder": str(home / "nope")}])
check("…the file goes in the game's own cfg folder, only for games installed", places == {"cs2": games_dir / "game/csgo/cfg/gamestate_integration_huginn.cfg"})

# which game, and the mode
proc = home / "proc"
(proc / "1234").mkdir(parents=True)
(proc / "1234" / "environ").write_bytes(b"HOME=/x\0SteamAppId=730\0")
(proc / "99").mkdir()
(proc / "99" / "environ").write_bytes(b"SteamAppId=0\0")
check("the running game, from its environment", hl.running_game(str(proc)) == "steam:730")
cfg = {"lighting": {"mode": "sound", "games": {"steam:730": {"mode": "game"}}, "gsi": True}}
check("modes: a game's own, else the desktop's; game events only for the games that send them",
      hl.scope_for(cfg, "steam:730")["mode"] == "game" and hl.scope_for(cfg, "steam:730")["gsi"] == "cs2" and hl.scope_for(cfg, "steam:1086940")["mode"] == "sound"
      and hl.scope_for(cfg, "")["mode"] == "sound" and hl.scope_for(cfg, "steam:1086940")["gsi"] == "" and hl.scope_for({}, "")["mode"] == "device")

# the engine: draws on devices, then hands them back
emgr = hd.demo_manager(home / "engine.json")
emgr.scan()
for n in emgr.devices:
    emgr.apply(n)
eng = hl.Engine(emgr)
hd.save_config({"lighting": {"mode": "keys", "base": "#000000", "pick": "#FFFFFF"}}, emgr.config)
eng.tick(0.0)
deadline = time.time() + 5
kb = emgr.devices["fake-dsv2"].link
while time.time() < deadline and kb.state["effect"] != {"name": "custom"}:
    time.sleep(0.05)
check("the engine: keys drawn on the keyboard as a custom frame (W white)", kb.state["effect"] == {"name": "custom"} and kb.state["rows"].get(2, [""] * 4)[3] == "#FFFFFF")
hd.save_config({"lighting": {"mode": "device"}}, emgr.config)
eng.tick(0.1)
deadline = time.time() + 5
while time.time() < deadline and kb.state["effect"]["name"] != "wave":
    time.sleep(0.05)
check("…and handed back to its own effect when the mode is", kb.state["effect"]["name"] == "wave" and not eng.taken)

# ================================================================================ access, the app
rule = (KIT / "config/overlay/etc/udev/rules.d/70-huginn-razer.rules").read_text()
for pid, mdl in rz.MODELS.items():
    line = next((ln for ln in rule.splitlines() if f"{pid:04x}" in ln and "uaccess" in ln), "")
    check(f"udev: {mdl.name} ({pid:04x}) only on interface {mdl.iface}", f'ENV{{ID_USB_INTERFACE_NUM}}=="{mdl.iface:02d}"' in line, line)
check("…by usb_id's interface number, before uaccess is turned into access", 'IMPORT{builtin}="usb_id"' in rule and 'ATTRS{idVendor}!="1532"' in rule)
check("the session starts the service; the app is in the launcher with its own icon",
      "huginn_devices.py service" in (KIT / "config/overlay/usr/libexec/huginn-session-apps").read_text()
      and "huginn_app.py devices" in (KIT / "config/overlay/usr/share/applications/huginn-devices.desktop").read_text()
      and (KIT / "config/overlay/usr/share/icons/hicolor/scalable/apps/huginn-devices.svg").exists())

from PySide6.QtGui import QGuiApplication
qapp = QGuiApplication.instance() or QGuiApplication(["devices"])
back = hd.Devices(demo=True)
deadline = time.time() + 10
while time.time() < deadline and len(back.devices) < 3:
    qapp.processEvents()
    time.sleep(0.02)
check("the app (demo): mouse, keyboard and dock, the mouse first; the headset recognised",
      [d["kind"] for d in back.devices] == ["mouse", "keyboard", "dock"] and back.headsets and back.current["family"] == "viper-ultimate"
      and back.current["state"]["battery"] == 64, [d["kind"] for d in back.devices])
back.setStage(1, 1234)
check("…a stage set from the slider, rounded to 50", back.current["settings"]["stages"][1] == [1250, 1250])
back.setEffect("breath")
deadline = time.time() + 5
while time.time() < deadline and back.mgr.devices["fake-viper"].link.state["effect"]["name"] != "breath":
    qapp.processEvents()
    time.sleep(0.02)
check("…an effect, on the device", back.mgr.devices["fake-viper"].link.state["effect"]["name"] == "breath")
back.setLightingMode("steam:730", "keys")
back.setGameKeys("steam:730", "moba")
lt = back.lighting
byid = {g["id"]: g for g in lt["games"]}
check("…game lighting: Counter-Strike 2 on keys, its keys changed; game events offered for it and Dota 2 only",
      byid["steam:730"]["mode"] == "keys" and byid["steam:730"]["keys"] == "moba" and byid["steam:730"]["events"] and byid["steam:570"]["events"]
      and not byid["steam:1086940"]["events"] and byid["steam:1086940"]["mode"] == "", lt["games"])
print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
