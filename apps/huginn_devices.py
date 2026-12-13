"""Devices: Huginn's own app for gaming mice, keyboards and their docks (Razer, huginn_razer.py) and wireless
headsets (Corsair, huginn_corsair.py), and the background service that keeps them as you set them.

  the app       python3 huginn_app.py devices        (Devices.qml; this module's Devices object)
  the service   huginn_devices.py service             (huginn-devices.service, a user service)

Settings live in ~/.config/huginn/devices.json, by device family (the same mouse by cable or by its receiver is
one device). The service puts them back whenever a device appears (a receiver plugged in, a mouse woken up),
reads batteries every minute into $XDG_RUNTIME_DIR/huginn/devices.json for the top bar and the Control Centre,
and warns once when one runs low. Lighting that moves (games, the screen, sound) is huginn_lighting.py, run by the
same service.

A headset is set only in what the person has changed here (its own settings stay as they were until then), and its
lights stay its own until a colour is picked. While Huginn has them, the service also answers the headset's mute
button (the headset leaves that to whoever has its lights) and tells it every 20 s that it's still there. A headset
turned off and on comes back driving its own lights; the receiver says so, and its settings go back in."""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

import huginn_corsair as cs
import huginn_razer as rz

CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "huginn" / "devices.json"
RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "huginn" / "devices.json"
PALETTE = ["#3DD68C", "#22B8CF", "#4C8BF5", "#8B5CF6", "#E07AC8", "#E5484D", "#F59E0B", "#FFFFFF"]
DEFAULT_LIGHT = {"effect": "spectrum", "colours": ["#3DD68C", "#4C8BF5"], "speed": 2, "direction": 1, "brightness": 80}
CORSAIR = 0x1B1C
HEADSET_KEYS = ("sidetone", "anc", "sleep", "prompts")


def defaults(model) -> dict:
    if model.kind == "headset":
        return {"light": {"effect": "own", "colours": ["#FFFFFF"]}}
    d = {"light": dict(DEFAULT_LIGHT)}
    if model.kind == "keyboard":
        d["light"]["effect"] = "wave"
    if "dpi" in model.has:
        d.update(stages=[[400, 400], [800, 800], [1600, 1600], [3200, 3200]], active=2, polling=1000)
    if "idle" in model.has:
        d.update(idle=300, low=15)
    return d


def load_config(path: Path = None) -> dict:
    try:
        cfg = json.loads((path or CONFIG).read_text())
        return cfg if isinstance(cfg, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config(cfg: dict, path: Path = None) -> None:
    import huginn_store
    huginn_store.write_json(path or CONFIG, cfg, mode=None, indent=1, sort_keys=True)


def own_settings(cfg: dict, model) -> dict:
    """Only what the person has set for this family."""
    return (cfg.get("devices") or {}).get(model.family) or {}


def settings_for(cfg: dict, model) -> dict:
    """This family's settings over its defaults; with Same lighting on everything, the shared lighting (a headset
    keeps its own)."""
    d = defaults(model)
    own = own_settings(cfg, model)
    d.update({k: v for k, v in own.items() if k != "light"})
    d["light"].update(own.get("light") or {})
    if cfg.get("sync") and cfg.get("light") and model.kind != "headset":
        d["light"].update(cfg["light"])
    if d["light"].get("effect") not in model.effects:            # (a keyboard's wave on a mouse: its nearest)
        d["light"]["effect"] = "spectrum" if "spectrum" in model.effects else "static"
    return d


def headset_values(cfg: dict, model, state: dict) -> dict:
    """What the headset page shows: what the person set here, else what the headset says, else iCUE's defaults."""
    own, light = own_settings(cfg, model), settings_for(cfg, model)["light"]
    d = {"sidetone": 50, "anc": "off", "sleep": 5, "prompts": True, "brightness": 50}
    for k in d:
        if k in state:
            d[k] = state[k]
    d.update({k: own[k] for k in HEADSET_KEYS if k in own})
    if "brightness" in light:
        d["brightness"] = light["brightness"]
    d["effect"], d["colour"] = light.get("effect", "own"), (light.get("colours") or ["#FFFFFF"])[0]
    return d


def corsair_headsets(sysfs: str = "/sys/bus/usb/devices") -> list:
    """Corsair headsets plugged in (by their receiver), set here or not: recognised, so the app can say what works
    with them."""
    out = []
    try:
        names = os.listdir(sysfs)
    except OSError:
        return out
    for n in sorted(names):
        base = Path(sysfs) / n
        try:
            if int((base / "idVendor").read_text(), 16) != CORSAIR:
                continue
            product = (base / "product").read_text().strip()
            pid = int((base / "idProduct").read_text(), 16)
        except (OSError, ValueError):
            continue
        if any(w in product.upper() for w in ("VIRTUOSO", "HS80", "HS70", "VOID", "HS65", "HS55")):
            out.append({"name": product.title().strip(), "port": n, "supported": pid in cs.MODELS})
    return out


def find_all() -> list:
    return rz.find() + cs.find()


def open_any(found):
    return cs.Device(found) if isinstance(found, cs.Found) else rz.Device(found)


class Manager:
    """The devices plugged in now, and their settings. Used by the app and by the service; every exchange with a
    device is locked on its hidraw node, so the two never cross."""

    def __init__(self, finder=find_all, opener=open_any, config: Path = None):
        self.finder, self.opener, self.config = finder, opener, config or CONFIG
        self.devices = {}             # node -> Device
        self.pending = set()          # nodes whose settings haven't gone in yet (asleep when they came)
        self.info = {}                # node -> {serial, firmware}

    def scan(self) -> tuple:
        found = {f.node: f for f in self.finder()}
        added = [n for n in found if n not in self.devices]
        gone = [n for n in self.devices if n not in found]
        for n in gone:
            self.devices.pop(n).close()
            self.pending.discard(n)
            self.info.pop(n, None)
        for n in added:
            try:
                self.devices[n] = self.opener(found[n])
            except OSError:
                continue
            self.pending.add(n)
        return [n for n in added if n in self.devices], gone

    def apply(self, node: str, what=("dpi", "polling", "idle", "low", "light") + HEADSET_KEYS) -> bool:
        """Put this device's settings in. False when it didn't answer (it stays pending)."""
        dev = self.devices.get(node)
        if dev is None:
            return False
        cfg = load_config(self.config)
        m, s = dev.model, settings_for(cfg, dev.model)
        try:
            if m.kind == "headset":
                own = own_settings(cfg, m)
                for key in HEADSET_KEYS:
                    if key in what and key in own:
                        try:
                            getattr(dev, "set_" + key)(own[key])
                        except (rz.Unsupported, ValueError):
                            pass
            if "dpi" in what and "dpi" in m.has:
                dev.set_dpi_stages(s["active"], s["stages"])
            if "polling" in what and "polling" in m.has:
                dev.set_polling(int(s["polling"]))
            if "idle" in what and "idle" in m.has:
                dev.set_idle(int(s["idle"]))
            if "low" in what and "low" in m.has:
                dev.set_low_battery(int(s["low"]))
            if "light" in what:
                self.light(dev, s["light"])
        except (rz.Asleep, OSError):
            self.pending.add(node)
            return False
        except rz.Unsupported:
            pass
        self.pending.discard(node)
        return True

    @staticmethod
    def light(dev, light: dict) -> None:
        name = light.get("effect", "static")
        if "brightness" in dev.model.has and (dev.model.kind != "headset" or "brightness" in light):
            dev.set_brightness(int(light.get("brightness", 80)))
        dev.set_effect(name, light.get("colours") or [], int(light.get("speed", 2)), int(light.get("direction", 1)))

    def read(self, node: str) -> dict:
        """What the device says now: battery, DPI, polling, sleep, warning, brightness. asleep=True when it didn't
        answer."""
        dev = self.devices[node]
        m, out = dev.model, {"asleep": False}
        try:
            if node not in self.info:
                info = {}
                for key, fn in (("serial", dev.serial), ("firmware", dev.firmware)):
                    try:
                        info[key] = fn()
                    except rz.Unsupported:
                        info[key] = ""
                self.info[node] = info
            out.update(self.info[node])
            if "battery" in m.has:
                out["battery"], out["charging"] = dev.battery()
            if "dpi" in m.has:
                out["active"], out["stages"] = dev.dpi_stages()
                out["dpi"] = dev.dpi()
            if "polling" in m.has:
                out["polling"] = dev.polling()
            if "idle" in m.has:
                out["idle"], out["low"] = dev.idle(), dev.low_battery()
            if "brightness" in m.has:
                out["brightness"] = dev.brightness()
            if m.kind == "headset":
                for key in HEADSET_KEYS + ("driven",):
                    try:
                        out[key] = getattr(dev, key)()
                    except rz.Unsupported:
                        pass
        except rz.Asleep:
            out["asleep"] = True
        except rz.Unsupported:
            pass
        return out

    def change(self, family: str, key: str, value, shared: bool = None) -> None:
        """Save one setting for a family (key "light" takes a dict merged into its lighting) and put it in."""
        cfg = load_config(self.config)
        if shared is not None:
            cfg["sync"] = bool(shared)
        if key == "light" and cfg.get("sync"):
            cfg["light"] = {**(cfg.get("light") or {}), **value}
        fam = cfg.setdefault("devices", {}).setdefault(family, {})
        if key == "light":
            fam["light"] = {**(fam.get("light") or {}), **value}
        elif key is not None:
            fam[key] = value
        save_config(cfg, self.config)
        what = {"stages": "dpi", "active": "dpi", "polling": "polling", "idle": "idle", "low": "low", "light": "light",
                **{k: k for k in HEADSET_KEYS}}.get(key)
        for node, dev in list(self.devices.items()):
            if what and (dev.model.family == family or (what == "light" and cfg.get("sync") and dev.model.kind != "headset")):
                self.apply(node, (what,))

    def close(self) -> None:
        for d in self.devices.values():
            d.close()
        self.devices.clear()


def demo_manager(config: Path) -> Manager:
    fakes = {"fake-viper": (0x007B, {"battery": 163}), "fake-dock": (0x007E, {}), "fake-dsv2": (0x0290, {"battery": 206, "charging": True})}

    def finder():
        return ([rz.Found(pid, rz.MODELS[pid], node, node) for node, (pid, _) in fakes.items()]
                + [cs.Found(0x2A02, cs.MODELS[0x2A02], "fake-virtuoso", "fake-virtuoso")])

    def opener(found):
        if isinstance(found, cs.Found):
            return cs.Device(found, cs.Fake(battery=720))
        return rz.Device(found, rz.Fake(found.pid, **fakes[found.node][1]))
    return Manager(finder, opener, config)


# ---------------------------------------------------------------------------------------------- the service
def status_of(mgr: Manager, batteries: dict) -> dict:
    out = []
    seen = set()
    for node, dev in mgr.devices.items():
        m = dev.model
        if m.family in seen:
            continue
        seen.add(m.family)
        b = batteries.get(node, {})
        out.append({"family": m.family, "name": m.name, "kind": m.kind, "wireless": m.wireless, "battery": b.get("battery", -1),
                    "charging": b.get("charging", False), "asleep": b.get("asleep", False),
                    "low": settings_for(load_config(mgr.config), m).get("low", 15)})
    return {"devices": out, "when": int(time.time())}


def write_status(status: dict, path: Path = None) -> None:
    import huginn_store
    try:
        huginn_store.write_json(path or RUNTIME, status, mode=None)
    except OSError:
        pass


def notify(title: str, body: str) -> None:
    try:
        subprocess.run(["notify-send", "--app-name=Devices", "--icon=huginn-devices", title, body], timeout=5,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        pass


def headset_sources(dump: list, vendor: int, product: int) -> list:
    """PipeWire's microphone nodes for this USB headset (pw-dump's list): their ids."""
    want = (f"0x{vendor:04x}", f"0x{product:04x}")
    devs = set()
    for o in dump:
        props = ((o.get("info") or {}).get("props") or {}) if isinstance(o, dict) else {}
        if o.get("type") == "PipeWire:Interface:Device" and (str(props.get("device.vendor.id", "")).lower(),
                                                              str(props.get("device.product.id", "")).lower()) == want:
            devs.add(o.get("id"))
    out = []
    for o in dump:
        props = ((o.get("info") or {}).get("props") or {}) if isinstance(o, dict) else {}
        if o.get("type") == "PipeWire:Interface:Node" and props.get("media.class") == "Audio/Source" and props.get("device.id") in devs:
            out.append(o.get("id"))
    return out


def mute_headset(product: int, run=subprocess.run) -> bool:
    """The headset's microphone muted, or unmuted, in PipeWire: what iCUE does for the mute button."""
    try:
        dump = json.loads(run(["pw-dump", "-N"], capture_output=True, text=True, timeout=5).stdout or "[]")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False
    done = False
    for node in headset_sources(dump if isinstance(dump, list) else [], CORSAIR, product):
        try:
            run(["wpctl", "set-mute", str(node), "toggle"], timeout=5, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            done = True
        except (OSError, subprocess.TimeoutExpired):
            pass
    return done


def custom_lights(mgr: Manager, dev) -> bool:
    return settings_for(load_config(mgr.config), dev.model)["light"].get("effect", "own") != "own"


def service(mgr: Manager = None, once: bool = False, clock=time.monotonic, sleep=time.sleep, warn=notify,
            mute=mute_headset) -> None:
    """Every 2 s: devices that came or went; their settings put in (again every 10 s while one sleeps). Every
    minute: batteries, for the top bar, and a warning once a device is low. Every 20 s, to a headset whose lights
    Huginn has: still here (and its lights again, if it was turned off and on)."""
    mgr = mgr or Manager()

    def button(dev, what: str) -> None:
        if what == "mute" and custom_lights(mgr, dev):                 # (with its own lights, it mutes itself)
            threading.Thread(target=mute, args=(dev.found.pid,), daemon=True).start()
    lighting = None
    if not once:
        try:
            import huginn_lighting
            lighting = huginn_lighting.Engine(mgr)
            lighting.start()
        except Exception as e:                                         # noqa: BLE001  (lighting is extra; batteries still matter)
            print(f"huginn-devices: lighting didn't start: {e}", file=sys.stderr, flush=True)
    batteries, warned, last_battery, last_retry, last_alive = {}, set(), -1e9, -1e9, -1e9
    try:
        _serve(mgr, once, clock, sleep, warn, lighting, button, batteries, warned, last_battery, last_retry, last_alive)
    finally:
        if not once:
            for dev in list(mgr.devices.values()):
                if dev.model.kind == "headset" and (dev.software or custom_lights(mgr, dev)):
                    try:
                        dev.give_back()                                # its own lights and mute button again
                    except Exception:                                  # noqa: BLE001
                        pass


def _serve(mgr, once, clock, sleep, warn, lighting, button, batteries, warned, last_battery, last_retry, last_alive) -> None:
    while True:
        added, gone = mgr.scan()
        now = clock()
        for node in added:
            dev = mgr.devices.get(node)
            if dev is not None and dev.model.kind == "headset":
                dev.on_button = lambda what, dev=dev: button(dev, what)
            mgr.apply(node)
        if mgr.pending and now - last_retry >= 10:
            last_retry = now
            for node in list(mgr.pending):
                mgr.apply(node)
        for node in gone:
            batteries.pop(node, None)
        for node, dev in list(mgr.devices.items()):                    # a headset back on, or put on: its settings again
            redo = getattr(dev, "redo", None)
            if redo:
                what = ("light",) if redo == {"light"} else None
                redo.clear()
                if what is None:
                    mgr.apply(node)
                elif custom_lights(mgr, dev):
                    mgr.apply(node, what)
        if now - last_alive >= 20:
            last_alive = now
            for node, dev in list(mgr.devices.items()):
                if dev.model.kind != "headset" or node in mgr.pending or not custom_lights(mgr, dev):
                    continue
                try:
                    dev.still_here()
                    if not dev.driven():                               # turned off and on: its own lights again
                        dev.software = dev.lights_open = False
                        mgr.apply(node, ("light",))
                except (rz.Asleep, rz.Unsupported, OSError):
                    mgr.pending.add(node)
        if added or gone or now - last_battery >= 60:
            last_battery = now
            for node, dev in list(mgr.devices.items()):
                if "battery" not in dev.model.has:
                    continue
                try:
                    pct, charging = dev.battery()
                    batteries[node] = {"battery": pct, "charging": charging, "asleep": False}
                except (rz.Asleep, rz.Unsupported, OSError):
                    batteries[node] = {**batteries.get(node, {}), "asleep": True}
                    continue
                key = dev.model.family
                low = settings_for(load_config(mgr.config), dev.model).get("low", 15)
                if pct <= max(5, low) and not charging and key not in warned:
                    warned.add(key)
                    warn(f"{dev.model.name} is low", f"{pct}% left. Plug it in" + (" or put it on its dock." if dev.model.kind == "mouse" else "."))
                elif charging or pct > max(5, low) + 5:
                    warned.discard(key)
            write_status(status_of(mgr, batteries))
            if lighting:
                lighting.devices_changed()
        if once:
            return
        sleep(2)


# ---------------------------------------------------------------------------------------------- the app
try:
    from PySide6.QtCore import Property, QObject, Signal, Slot
except ImportError:                                                    # (the service runs without Qt)
    QObject = object


if QObject is not object:
    class Devices(QObject):
        """The Devices app's backend. Hardware is spoken to on a worker thread (a wireless mouse takes 60 ms an
        answer); what it reads comes back through _back."""
        changed = Signal()
        said = Signal(str, bool)
        _back = Signal(object)

        def __init__(self, demo: bool = False, config: Path = None):
            super().__init__()
            self._demo = demo
            if demo:
                import tempfile
                config = Path(tempfile.mkdtemp(prefix="huginn-devices-")) / "devices.json"
            self.mgr = demo_manager(config) if demo else Manager(config=config)
            self._list, self._state, self._sel, self._busy = [], {}, "", False
            self._headsets = []
            self._jobs = queue.Queue()
            self._back.connect(lambda fn: fn())
            threading.Thread(target=self._worker, daemon=True).start()
            self.refresh()
            if not demo and load_config(self.mgr.config).get("lighting", {}).get("gsi"):
                self._run(lambda: self._gsi_files(True))     # files written before they carried the token get it

        def _gsi_files(self, on: bool) -> list:
            """The games' own config files for Game State Integration: written (with this computer's token) or taken out."""
            import huginn_lighting as hl
            done = []
            for kind, path in hl.gsi_places(self._games()).items():
                try:
                    if on:
                        path.parent.mkdir(parents=True, exist_ok=True)
                        text = hl.gsi_config(kind)
                        if not path.is_file() or path.read_text(encoding="utf-8", errors="replace") != text:
                            path.write_text(text)
                    else:
                        path.unlink(missing_ok=True)
                    done.append({"cs2": "Counter-Strike 2", "dota2": "Dota 2"}[kind])
                except OSError:
                    pass
            return done

        def _worker(self) -> None:
            while True:
                fn = self._jobs.get()
                try:
                    fn()
                except Exception as e:                                 # noqa: BLE001
                    self._back.emit(lambda e=e: self.said.emit(f"The device didn't take that: {e}", True))

        def _run(self, fn) -> None:
            self._jobs.put(fn)

        def _family_nodes(self, family: str) -> list:
            return [n for n, d in self.mgr.devices.items() if d.model.family == family]

        @Slot()
        def refresh(self) -> None:
            def job():
                self.mgr.scan()
                cfg = load_config(self.mgr.config)
                rows, seen = [], set()
                gear = [kv for kv in self.mgr.devices.items() if kv[1].model.kind != "headset"]
                for node, dev in sorted(gear, key=lambda kv: ("mouse", "keyboard", "dock").index(kv[1].model.kind)):
                    m = dev.model
                    if m.family in seen:
                        continue
                    seen.add(m.family)
                    st = self.mgr.read(node)
                    if node in self.mgr.pending and not st.get("asleep"):
                        self.mgr.apply(node)
                    rows.append({"family": m.family, "name": m.name, "kind": m.kind, "wireless": m.wireless, "node": node,
                                 "effects": list(m.effects), "has": sorted(m.has), "dpiMax": m.dpi_max, "keys": [m.rows, m.cols],
                                 "state": st, "settings": settings_for(cfg, m)})
                heads, ports = [], set()
                for node, dev in self.mgr.devices.items():
                    m = dev.model
                    if m.kind != "headset" or m.family in seen:
                        continue
                    seen.add(m.family)
                    st = self.mgr.read(node)
                    if node in self.mgr.pending and not st.get("asleep"):
                        self.mgr.apply(node)
                    ports.add(dev.found.port)
                    heads.append({"family": m.family, "name": m.name, "kind": "headset", "node": node, "supported": True,
                                  "has": sorted(m.has), "state": st, "settings": settings_for(cfg, m), "values": headset_values(cfg, m, st)})
                if not self._demo:
                    heads += [{**h, "family": "", "state": {}, "values": {}} for h in corsair_headsets() if not h["supported"] and h["port"] not in ports]

                def done():
                    self._list, self._headsets = rows, heads
                    if self._sel not in [r["family"] for r in rows] + ["lighting"] + (["headset"] if heads else []):
                        self._sel = rows[0]["family"] if rows else "headset" if heads else ""
                    self._sync = bool(cfg.get("sync"))
                    self.changed.emit()
                self._back.emit(done)
            self._run(job)

        def _row(self) -> dict:
            return next((r for r in self._list if r["family"] == self._sel), {})

        def _headset_row(self) -> dict:
            return next((h for h in self._headsets if h.get("supported")), self._headsets[0] if self._headsets else {})

        devices = Property("QVariantList", lambda self: self._list, notify=changed)
        headsets = Property("QVariantList", lambda self: self._headsets, notify=changed)
        headset = Property("QVariantMap", lambda self: self._headset_row(), notify=changed)
        current = Property("QVariantMap", lambda self: self._row(), notify=changed)
        selected = Property(str, lambda self: self._sel, notify=changed)
        sync = Property(bool, lambda self: getattr(self, "_sync", False), notify=changed)
        palette = Property("QVariantList", lambda self: PALETTE, constant=True)
        demo = Property(bool, lambda self: self._demo, constant=True)

        @Slot(str)
        def select(self, family: str) -> None:
            self._sel = family
            self.changed.emit()

        def _set(self, key: str, value, shared=None) -> None:
            fam = self._sel
            row = self._row()
            if not row:
                return
            if key == "light":                                          # the picture changes at once; the device follows
                row["settings"]["light"] = {**row["settings"]["light"], **value}
            elif key is not None:
                row["settings"][key] = value
            if shared is not None:
                self._sync = shared
            self.changed.emit()

            def job():
                self.mgr.change(fam, key, value, shared)
                asleep = [n for n in self._family_nodes(fam) if n in self.mgr.pending]
                if asleep:
                    self._back.emit(lambda: self.said.emit("It's asleep: the change goes in when it wakes.", False))
            self._run(job)

        # ---------------- performance
        @Slot(int, int)
        def setStage(self, index: int, dpi: int) -> None:
            st = [list(s) for s in self._row().get("settings", {}).get("stages", [])]
            if 0 <= index < len(st):
                dpi = max(100, min(self._row().get("dpiMax") or 45000, int(round(dpi / 50) * 50)))
                st[index] = [dpi, dpi]
                self._set("stages", st)

        @Slot()
        def addStage(self) -> None:
            st = [list(s) for s in self._row().get("settings", {}).get("stages", [])]
            if len(st) < 5:
                st.append([min((st[-1][0] * 2) if st else 800, self._row().get("dpiMax") or 45000)] * 2)
                self._set("stages", st)

        @Slot(int)
        def removeStage(self, index: int) -> None:
            s = self._row().get("settings", {})
            st = [list(x) for x in s.get("stages", [])]
            if len(st) > 1 and 0 <= index < len(st):
                st.pop(index)
                active = min(s.get("active", 1), len(st))
                self._set("stages", st)
                self._set("active", active)

        @Slot(int)
        def setActive(self, stage: int) -> None:
            # (each kept only within what the mouse takes: the service writes these to it at every plug-in and wake)
            count = len(self._row().get("settings", {}).get("stages", [])) or 5
            self._set("active", max(1, min(count, int(stage))))

        @Slot(int)
        def setPolling(self, hz: int) -> None:
            if int(hz) in (125, 250, 500, 1000, 2000, 4000, 8000):
                self._set("polling", int(hz))

        @Slot(int)
        def setIdle(self, seconds: int) -> None:
            self._set("idle", max(60, min(900, int(seconds))))

        @Slot(int)
        def setLow(self, percent: int) -> None:
            self._set("low", max(5, min(25, int(percent))))

        # ---------------- lighting
        @Slot(str)
        def setEffect(self, name: str) -> None:
            self._set("light", {"effect": name})

        @Slot(int, str)
        def setColour(self, index: int, colour: str) -> None:
            cols = list(self._row().get("settings", {}).get("light", {}).get("colours", []))
            while len(cols) <= index:
                cols.append(PALETTE[len(cols) % len(PALETTE)])
            cols[index] = colour
            self._set("light", {"colours": cols[:2]})

        @Slot(int)
        def setColours(self, count: int) -> None:
            cols = list(self._row().get("settings", {}).get("light", {}).get("colours", []))[:max(0, count)]
            while len(cols) < count:
                cols.append(PALETTE[len(cols) % len(PALETTE)])
            self._set("light", {"colours": cols})

        @Slot(int)
        def setSpeed(self, speed: int) -> None:
            self._set("light", {"speed": int(speed)})

        @Slot(int)
        def setBrightness(self, percent: int) -> None:
            self._set("light", {"brightness": int(percent)})

        @Slot(bool)
        def setSync(self, on: bool) -> None:
            light = self._row().get("settings", {}).get("light", {})
            self._set("light", dict(light), shared=bool(on))

        # ---------------- a headset
        def _set_headset(self, key: str, value) -> None:
            row = self._headset_row()
            if not row.get("supported"):
                return
            fam = row["family"]
            if key == "light":
                row["settings"]["light"] = {**row["settings"]["light"], **value}
                row["values"].update({k: v for k, v in value.items() if k in ("effect", "brightness")})
                if value.get("colours"):
                    row["values"]["colour"] = value["colours"][0]
            else:
                row["values"][key] = value
            self.changed.emit()

            def job():
                self.mgr.change(fam, key, value)
                if [n for n in self._family_nodes(fam) if n in self.mgr.pending]:
                    self._back.emit(lambda: self.said.emit("The headset is off or out of reach: the change goes in when it's back.", False))
            self._run(job)

        @Slot(int)
        def setSidetone(self, percent: int) -> None:
            self._set_headset("sidetone", max(0, min(100, int(percent))))

        @Slot(str)
        def setAnc(self, mode: str) -> None:
            if mode in cs.ANC_MODES:
                self._set_headset("anc", mode)

        @Slot(int)
        def setHeadsetSleep(self, minutes: int) -> None:
            self._set_headset("sleep", max(0, min(120, int(minutes))))

        @Slot(bool)
        def setPrompts(self, on: bool) -> None:
            self._set_headset("prompts", bool(on))

        @Slot(str, str)
        def setHeadsetLight(self, effect: str, colour: str) -> None:
            """own: the headset's own lights. static with a colour. none: dark."""
            if effect in ("own", "static", "none"):
                self._set_headset("light", {"effect": effect, **({"colours": [colour]} if effect == "static" and colour else {})})

        @Slot(int)
        def setHeadsetBrightness(self, percent: int) -> None:
            self._set_headset("light", {"brightness": max(0, min(100, int(percent)))})

        # ---------------- game lighting (huginn_lighting.py, in the service)
        def _games(self) -> list:
            if getattr(self, "_game_list", None) is None:
                try:
                    import huginn_games
                    found = []
                    for root in huginn_games.steam_roots():
                        found += huginn_games.steam_games(root)
                    self._game_list = sorted({g["id"]: g for g in found}.values(), key=lambda g: g["name"].lower())
                except Exception:                                      # noqa: BLE001
                    self._game_list = []
                if self._demo:
                    self._game_list = [{"id": "steam:730", "appid": "730", "name": "Counter-Strike 2", "folder": ""},
                                       {"id": "steam:570", "appid": "570", "name": "Dota 2", "folder": ""},
                                       {"id": "steam:1086940", "appid": "1086940", "name": "Baldur's Gate 3", "folder": ""}]
            return self._game_list

        def _lighting(self) -> dict:
            import huginn_lighting as hl
            lt = hl.lighting_config(load_config(self.mgr.config))
            games = []
            for g in self._games():
                own = lt["games"].get(g["id"]) or {}
                games.append({"id": g["id"], "name": g["name"], "mode": own.get("mode", ""), "keys": own.get("keys", hl.DEFAULT_SET.get(g.get("appid", ""), "wasd")),
                              "events": g.get("appid", "") in hl.GSI_GAMES})
            return {**{k: lt[k] for k in ("mode", "chroma", "gsi", "base", "pick")}, "games": games}

        lighting = Property("QVariantMap", lambda self: self._lighting(), notify=changed)

        def _lt_change(self, fn) -> None:
            cfg = load_config(self.mgr.config)
            fn(cfg.setdefault("lighting", {}))
            save_config(cfg, self.mgr.config)
            self.changed.emit()

        @Slot(str, str)
        def setLightingMode(self, game: str, mode: str) -> None:
            """game "" is the desktop; a game's mode "" follows the desktop's."""
            import huginn_lighting as hl
            if mode not in hl.MODES and not (game and mode == ""):
                return

            def fn(lt):
                if not game:
                    lt["mode"] = mode
                else:
                    g = lt.setdefault("games", {}).setdefault(game, {})
                    if mode:
                        g["mode"] = mode
                    else:
                        g.pop("mode", None)
            self._lt_change(fn)

        @Slot(str, str)
        def setGameKeys(self, game: str, keys: str) -> None:
            import huginn_lighting as hl
            if keys in hl.KEY_SETS:
                self._lt_change(lambda lt: lt.setdefault("games", {}).setdefault(game, {}).__setitem__("keys", keys))

        @Slot(str, str)
        def setKeyColour(self, which: str, colour: str) -> None:
            if which in ("base", "pick"):
                self._lt_change(lambda lt: lt.__setitem__(which, colour))

        @Slot(bool)
        def setChroma(self, on: bool) -> None:
            self._lt_change(lambda lt: lt.__setitem__("chroma", bool(on)))

        @Slot(bool)
        def setGameEvents(self, on: bool) -> None:
            """Counter-Strike 2 and Dota 2 send their game state to Huginn: a small file in each game's own cfg folder,
            taken out again when this is turned off."""
            done = self._gsi_files(on)
            self._lt_change(lambda lt: lt.__setitem__("gsi", bool(on)))
            if on:
                self.said.emit(("Set up for " + " and ".join(done) + ": it starts with the next match.") if done
                               else "Counter-Strike 2 or Dota 2 isn't installed here yet: turn this on again once one is.", not done)

        def leaving(self) -> None:
            self.mgr.close()


def main(argv) -> int:
    if argv[1:2] == ["service"]:
        import fcntl
        import signal
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))       # (so a headset gets its own lights back)
        RUNTIME.parent.mkdir(parents=True, exist_ok=True)
        lock = open(RUNTIME.parent / "devices.lock", "w")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)            # one copy a session: another is already at it
        except OSError:
            return 0
        service()
        return 0
    if argv[1:2] == ["list"]:
        mgr = Manager()
        mgr.scan()
        for node, dev in mgr.devices.items():
            print(node, dev.model.name, "wireless" if dev.model.wireless else "cable", mgr.read(node))
        return 0
    print("usage: huginn_devices.py service | list", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
