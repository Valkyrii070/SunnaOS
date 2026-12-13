"""Huginn Settings: the system's own settings.

Each page talks to the tool the system already uses for that job, so a change made here is the same change any other
tool would make, and a change made elsewhere shows up here:

    Wi-Fi & Network      NetworkManager (nmcli)              Bluetooth          BlueZ (bluetoothctl)
    Displays             kscreen-doctor, or Huginn's compositor   Night light        kwinrc (KWin, or huginn_sessiond)
                         monitors' brightness over the cable: ddcutil (DDC/CI)
    Sound                PipeWire through pactl; the alert sound: ~/.config/huginn/sound.json (huginn_sounds.py)
    Battery & Power      UPower, power-profiles-daemon, Huginn's session daemon
    Keyboard & Mouse     KWin's input devices or Huginn's compositor (D-Bus), kcminputrc, kxkbrc
    Date & Time          systemd's timedated (timedatectl)
    Language             plasma-localerc (your account; huginn-session reads it), languages made with locale-gen
    Users                AccountsService (D-Bus); signing in by itself: the sign-in service's [Autologin]
    Default Apps         mimeapps.list, ~/.config/autostart
    Printers & Scanners  CUPS (lpstat, lpadmin, lpoptions) and SANE, as Print & Scan
    Privacy & Security   ufw, Flatpak's permission store, kscreenlockerrc, ktrashrc, recently-used files (kdeglobals)
    Notifications        ~/.config/huginn-shell/notifications.json, which the session daemon reads
    About                systemd's hostnamed (hostnamectl) for the computer's name

Nothing here asks for the administrator password itself. Where the system guards a change (the firewall, the time
zone, other people's accounts, the computer's name, signing in by itself) the system asks for it in its own window
(polkit), never this app. The two changes no system service makes go through /usr/libexec/huginn-system-settings.
With --demo, or where a tool is missing, a page shows sample values or says what's missing.
"""
import json
import os
import pty
import re
import select
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent

from PySide6.QtCore import Property, QDateTime, QLocale, QObject, Signal, Slot

HOME = Path.home()
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config")
DATA = Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local/share")
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or HOME / ".cache")
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b[()][AB012]|[\x01\x02]")


# ---------------------------------------------------------------------------------------------- running the tools

MAC = re.compile(r"[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}")


def run(argv: list, stdin: str = None, timeout: float = 25) -> tuple:
    """(exit code, output, errors) of a tool. A tool that isn't installed gives 127, one that hangs 124."""
    try:
        done = subprocess.run(argv, input=stdin, capture_output=True, text=True, timeout=timeout,
                              env={**os.environ, "LC_ALL": "C.UTF-8", "LANG": "C.UTF-8"})
        return done.returncode, done.stdout, done.stderr
    except FileNotFoundError:
        return 127, "", f"{argv[0]} isn't installed"
    except subprocess.TimeoutExpired:
        return 124, "", f"{argv[0]} took too long to answer"
    except OSError as err:
        return 126, "", str(err)


RUN = run                       # tests put a stand-in here
HAVE = shutil.which


class Failed(Exception):
    """A change the system refused; the text is fit to show."""


def must(argv: list, stdin: str = None, timeout: float = 40, what: str = "") -> bool:
    """Run a tool that changes something: True, or Failed with words fit to show."""
    code, out, err = RUN(argv, stdin, timeout)
    if code != 0:
        text = (ANSI.sub("", err or out).strip().splitlines() or [""])[-1]
        if code == 127:
            raise Failed(f"{argv[0]} isn't installed, so this can't be changed here.")
        if "not authorized" in text.lower() or "authentication" in text.lower() and "fail" in text.lower() or code == 126 and argv[0] == "pkexec":
            raise Failed("The system said no: the administrator password wasn't given.")
        raise Failed(f"{what or 'That'} didn't work: {text[:180] or 'no reason given'}")
    return True


# ---------------------------------------------------------------------------------------------- KDE-style config files
def _group_header(groups) -> str:
    return "".join(f"[{g}]" for g in groups)


def kconfig_read(path: Path, groups, key: str, default: str = "") -> str:
    """One value from an INI file in KDE's style, where nested groups are written [A][B]."""
    want, inside = _group_header(groups), False
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.strip()
            if s.startswith("["):
                inside = s == want
            elif inside and "=" in s:
                k, _, v = s.partition("=")
                if k.strip() == key:
                    return v.strip()
    except OSError:
        pass
    return default


def kconfig_write(path: Path, groups, key: str, value) -> None:
    """Change (or add) one value in an INI-style settings file (the compositor's kwinrc, kxkbrc and the rest keep the
    names they had), leaving everything else in the file as it was."""
    value = "true" if value is True else "false" if value is False else str(value)
    want = _group_header(groups)
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    start = next((i for i, line in enumerate(lines) if line.strip() == want), -1)
    if start < 0:
        if lines and lines[-1].strip():
            lines.append("")
        lines += [want, f"{key}={value}"]
    else:
        end = next((i for i in range(start + 1, len(lines)) if lines[i].strip().startswith("[")), len(lines))
        hit = next((i for i in range(start + 1, end) if "=" in lines[i] and lines[i].split("=", 1)[0].strip() == key), -1)
        if hit >= 0:
            lines[hit] = f"{key}={value}"
        else:
            at = end
            while at > start + 1 and not lines[at - 1].strip():
                at -= 1
            lines.insert(at, f"{key}={value}")
    import huginn_store
    huginn_store.write_text(path, "\n".join(lines) + "\n", mode=None)


def dbus_call(bus: str, dest: str, path: str, method: str, *args) -> None:
    """A fire-and-forget D-Bus call (telling a program to read its settings again). Never fails loudly."""
    RUN(["dbus-send", f"--{bus}", "--type=method_call", f"--dest={dest}", path, method, *args], None, 5)


def busctl(bus: str, *args, timeout: float = 15, interactive: bool = False):
    """Run busctl and give back its --json=short answers (one per line); None when it failed."""
    argv = ["busctl", f"--{bus}", "--json=short"] + (["--allow-interactive-authorization=yes", "--timeout=120"] if interactive else []) + list(args)
    code, out, err = RUN(argv, None, 130 if interactive else timeout)
    if code != 0:
        busctl.last = ANSI.sub("", err).strip()
        return None
    rows = []
    for line in out.splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass
    return rows


busctl.last = ""


def plain(variant):
    """{"type": "s", "data": x} as busctl writes a D-Bus value → x (also inside dicts)."""
    if isinstance(variant, dict) and set(variant) == {"type", "data"}:
        return plain(variant["data"])
    if isinstance(variant, dict):
        return {k: plain(v) for k, v in variant.items()}
    return variant


# ---------------------------------------------------------------------------------------------- network (nmcli)
def terse(line: str) -> list:
    """Split one line of `nmcli -t` output on its colons (a colon inside a value comes as \\:)."""
    out, cur, esc = [], [], False
    for ch in line:
        if esc:
            cur.append(ch)
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            out.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    out.append("".join(cur))
    return out


def parse_wifi(text: str) -> list:
    """`nmcli -t -f IN-USE,SSID,SIGNAL,SECURITY,CHAN dev wifi list` → one entry per name, strongest first."""
    best = {}
    for line in text.splitlines():
        f = terse(line)
        if len(f) < 4 or not f[1].strip():
            continue                                     # a hidden network has no name to show
        sig = int(f[2]) if f[2].strip().isdigit() else 0
        sec = "" if f[3].strip() in ("", "--") else f[3].strip()
        item = {"ssid": f[1], "signal": sig, "secure": bool(sec), "security": sec, "inUse": f[0].strip() == "*",
                "band": ("5 GHz" if len(f) > 4 and f[4].isdigit() and int(f[4]) > 14 else "2.4 GHz") if len(f) > 4 and f[4].isdigit() else ""}
        old = best.get(f[1])
        if old is None:
            best[f[1]] = item
        else:
            old["inUse"] = old["inUse"] or item["inUse"]
            if sig > old["signal"]:
                old.update({k: v for k, v in item.items() if k != "inUse"})
    for w in best.values():
        w["bars"] = 1 + (w["signal"] >= 30) + (w["signal"] >= 55) + (w["signal"] >= 75)
    return sorted(best.values(), key=lambda w: (not w["inUse"], -w["signal"], w["ssid"].lower()))


def parse_devices(text: str) -> list:
    out = []
    for line in text.splitlines():
        f = terse(line)
        if len(f) >= 4 and f[1] in ("wifi", "ethernet", "gsm", "bt"):
            out.append({"device": f[0], "type": f[1], "state": f[2].split(" ")[0], "connection": f[3]})
    return out


def parse_connections(text: str) -> list:
    out = []
    for line in text.splitlines():
        f = terse(line)
        if len(f) >= 5:
            kind = {"802-11-wireless": "wifi", "802-3-ethernet": "ethernet", "vpn": "vpn", "wireguard": "vpn"}.get(f[2], f[2])
            out.append({"name": f[0], "uuid": f[1], "type": kind, "device": f[3], "active": f[4] == "yes", "wireguard": f[2] == "wireguard"})
    return out


def parse_details(text: str) -> dict:
    d = {"mac": "", "ip": "", "gateway": "", "dns": [], "ip6": ""}
    for line in text.splitlines():
        key, _, value = line.partition(":")
        value = value.replace("\\:", ":")
        if key == "GENERAL.HWADDR":
            d["mac"] = value
        elif key == "GENERAL.CON-UUID":
            d["uuid"] = value
        elif key.startswith("IP4.ADDRESS") and not d["ip"]:
            d["ip"] = value.split("/")[0]
        elif key == "IP4.GATEWAY":
            d["gateway"] = value
        elif key.startswith("IP4.DNS") and value:
            d["dns"].append(value)
        elif key.startswith("IP6.ADDRESS") and not d["ip6"] and not value.startswith("fe80"):
            d["ip6"] = value.split("/")[0]
    d["dns"] = ", ".join(d["dns"])
    return d


def load_network() -> dict:
    if not HAVE("nmcli"):
        return {"available": False}
    _, radio, _ = RUN(["nmcli", "-t", "radio", "wifi"])
    _, devs, _ = RUN(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device"])
    _, cons, _ = RUN(["nmcli", "-t", "-f", "NAME,UUID,TYPE,DEVICE,ACTIVE", "connection", "show"])
    devices, connections = parse_devices(devs), parse_connections(cons)
    wifi_on = radio.strip() == "enabled"
    networks = []
    if wifi_on and any(d["type"] == "wifi" for d in devices):
        _, scan, _ = RUN(["nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY,CHAN", "device", "wifi", "list", "--rescan", "auto"], None, 30)
        networks = parse_wifi(scan)
    saved = {c["name"] for c in connections if c["type"] == "wifi"}
    for w in networks:
        w["saved"] = w["ssid"] in saved
    wifi_dev = next((d for d in devices if d["type"] == "wifi"), None)
    wired = next((d for d in devices if d["type"] == "ethernet"), None)
    details = {}
    for d in (wifi_dev, wired):
        if d and d["state"] == "connected":
            _, info, _ = RUN(["nmcli", "-t", "-f", "GENERAL.HWADDR,GENERAL.CON-UUID,IP4.ADDRESS,IP4.GATEWAY,IP4.DNS,IP6.ADDRESS", "device", "show", d["device"]])
            details[d["device"]] = parse_details(info)
            uuid = details[d["device"]].get("uuid", "")
            if uuid:
                _, own, _ = RUN(["nmcli", "-g", "ipv4.ignore-auto-dns,ipv4.dns", "connection", "show", uuid])
                lines = own.splitlines() + ["", ""]
                details[d["device"]]["customDns"] = lines[1].replace("\\,", ",").replace(",", ", ") if lines[0].strip() == "yes" else ""
    code, rf, _ = RUN(["rfkill", "-J"])
    airplane = False
    if code == 0:
        try:
            blocks = [x for x in json.loads(rf).get("rfkilldevices", []) if x.get("type") in ("wlan", "bluetooth")]
            airplane = bool(blocks) and all(x.get("soft") == "blocked" for x in blocks)
        except (ValueError, AttributeError):
            pass
    hotspot = next((c for c in connections if c["name"] == "Huginn Hotspot" and c["active"]), None)
    return {"available": True, "wifiOn": wifi_on, "airplane": airplane, "hasWifi": wifi_dev is not None, "wifiDevice": (wifi_dev or {}).get("device", ""),
            "current": (wifi_dev or {}).get("connection", "") if (wifi_dev or {}).get("state") == "connected" else "",
            "networks": networks, "wired": wired, "details": details, "hotspot": hotspot is not None,
            "vpns": [c for c in connections if c["type"] == "vpn"], "saved": [c for c in connections if c["type"] == "wifi"]}


# ---------------------------------------------------------------------------------------------- bluetooth (bluetoothctl)
BT_KIND = {"audio-headset": "headphones", "audio-headphones": "headphones", "audio-card": "speaker", "input-keyboard": "keyboard",
           "input-mouse": "mouse", "input-gaming": "gamepad", "input-tablet": "pen", "phone": "phone", "computer": "computer"}


def _yes(text: str, key: str) -> bool:
    m = re.search(rf"^\s*{key}:\s*(\w+)", text, re.M)
    return bool(m) and m.group(1) == "yes"


def parse_bt_show(text: str) -> dict:
    text = ANSI.sub("", text)
    name = re.search(r"^\s*Alias:\s*(.+)$", text, re.M) or re.search(r"^\s*Name:\s*(.+)$", text, re.M)
    return {"present": "Controller" in text, "powered": _yes(text, "Powered"), "discoverable": _yes(text, "Discoverable"),
            "name": name.group(1).strip() if name else ""}


def parse_bt_devices(text: str) -> list:
    out = []
    for line in ANSI.sub("", text).splitlines():
        m = re.match(r"^\s*Device\s+([0-9A-F]{2}(?::[0-9A-F]{2}){5})\s+(.*)$", line.strip(), re.I)
        if m:
            out.append((m.group(1).upper(), m.group(2).strip()))
    return out


def parse_bt_info(text: str) -> dict:
    text = ANSI.sub("", text)
    icon = re.search(r"^\s*Icon:\s*(\S+)", text, re.M)
    battery = re.search(r"Battery Percentage:\s*0x[0-9a-f]+\s*\((\d+)\)", text, re.I)
    name = re.search(r"^\s*Alias:\s*(.+)$", text, re.M) or re.search(r"^\s*Name:\s*(.+)$", text, re.M)
    return {"name": name.group(1).strip() if name else "", "kind": BT_KIND.get(icon.group(1) if icon else "", "device"),
            "paired": _yes(text, "Paired"), "trusted": _yes(text, "Trusted"), "connected": _yes(text, "Connected"),
            "battery": int(battery.group(1)) if battery else -1}


LHDC = "/usr/libexec/huginn-lhdc"                       # LHDC built on this computer, when asked (Huginn ships none)


def load_lhdc() -> dict:
    """Bluetooth › LHDC: whether it's built here (huginn-lhdc status), and whether sound has started since, so it's used."""
    if not os.access(LHDC, os.X_OK):
        return {"state": "unavailable"}
    code, out, _ = RUN([LHDC, "status"])
    try:
        st = json.loads(out) if code == 0 else {}
    except ValueError:
        st = {}
    if not isinstance(st, dict) or not st.get("state"):
        return {"state": "unavailable"}
    st["canChange"] = os.access(SYSTEM_HELPER, os.X_OK) and bool(HAVE("pkexec"))
    st["needsRestart"] = False
    if st["state"] == "ready" and st.get("when"):
        _, show, _ = RUN(["systemctl", "--user", "show", "wireplumber.service", "-p", "ExecMainStartTimestamp", "--timestamp=unix"])
        m = re.search(r"=@(\d+)", show or "")
        st["needsRestart"] = bool(m) and int(m.group(1)) < int(st["when"])
    return st


def load_bluetooth(scan: bool = False) -> dict:
    if not HAVE("bluetoothctl"):
        return {"available": False}
    _, show, _ = RUN(["bluetoothctl", "show"])
    state = parse_bt_show(show)
    state["available"] = True
    devices = []
    if state["present"] and state["powered"]:
        if scan:
            RUN(["bluetoothctl", "--timeout", "10", "scan", "on"], None, 20)
        _, listing, _ = RUN(["bluetoothctl", "devices"])
        for mac, name in parse_bt_devices(listing):
            _, info, _ = RUN(["bluetoothctl", "info", mac])
            d = parse_bt_info(info)
            d.update({"mac": mac, "name": d["name"] or name})
            if d["paired"] or scan or d["connected"]:
                devices.append(d)
    state["devices"] = sorted(devices, key=lambda d: (not d["connected"], not d["paired"], d["name"].lower()))
    state["lhdc"] = load_lhdc()
    return state


# ---------------------------------------------------------------------------------------------- displays (kscreen-doctor)
ROTATIONS = {1: "normal", 2: "left", 4: "inverted", 8: "right"}


def parse_screens(text: str) -> list:
    try:
        data = json.loads(text)
    except ValueError:
        return []
    out = []
    for o in data.get("outputs", []):
        if not o.get("connected"):
            continue
        modes = []
        for m in o.get("modes", []):
            size = m.get("size") or {}
            modes.append({"id": str(m.get("id")), "w": int(size.get("width", 0)), "h": int(size.get("height", 0)), "hz": round(float(m.get("refreshRate", 0)), 2)})
        cur = next((m for m in modes if m["id"] == str(o.get("currentModeId"))), modes[0] if modes else {"id": "", "w": 0, "h": 0, "hz": 0})
        sizes = sorted({(m["w"], m["h"]) for m in modes}, key=lambda s: (-s[0] * s[1], -s[0]))
        rates = sorted({m["hz"] for m in modes if (m["w"], m["h"]) == (cur["w"], cur["h"])}, reverse=True)
        name = o.get("name", "")
        rot = ROTATIONS.get(int(o.get("rotation", 1) or 1), "normal")
        pos = o.get("pos") or {}
        out.append({"name": name, "builtIn": name.startswith(("eDP", "LVDS", "DSI")), "enabled": bool(o.get("enabled")),
                    "primary": int(o.get("priority", 0) or 0) == 1 or bool(o.get("primary")), "scale": float(o.get("scale", 1) or 1),
                    "rotation": rot, "x": int(pos.get("x", 0)), "y": int(pos.get("y", 0)), "w": cur["w"], "h": cur["h"], "hz": cur["hz"],
                    "modeId": cur["id"], "resolution": f"{cur['w']}x{cur['h']}",
                    # HDR: KWin's kscreen-doctor says so in its capabilities (8: high dynamic range), Huginn's in hdrCapable
                    "hdrCapable": bool(o.get("hdrCapable")) or bool(int(o.get("capabilities", 0) or 0) & 8),
                    "hdr": bool(o.get("hdr")), "sdr": int(o.get("sdr-brightness", 203) or 203),
                    "resolutions": [{"id": f"{w}x{h}", "label": f"{w} × {h}"} for w, h in sizes],
                    "rates": [{"id": str(r), "label": f"{r:g} Hz"} for r in rates], "modes": modes,
                    "model": str(o.get("model") or "").strip(), "key": str(o.get("key") or name), "mirror": str(o.get("mirror") or ""),
                    # colour (Huginn's own compositor): the screen's profile, its colours, its bits a channel
                    "colour": colour_state(o.get("colour")),
                    "label": "Built-in screen" if name.startswith(("eDP", "LVDS", "DSI")) else name.replace("-", " ")})
    # a screen's model names it better than its socket ("DELL U2723QE"); two of the same model keep the socket too
    models = [s["model"] for s in out]
    for s in out:
        if s["model"] and not s["builtIn"]:
            s["label"] = s["model"] if models.count(s["model"]) == 1 else f"{s['model']} ({s['name'].replace('-', ' ')})"
    return out


def colour_state(c) -> dict:
    """A screen's colour as Settings shows it, from the compositor's answer (displays.rs: colour_json)."""
    c = c if isinstance(c, dict) else {}
    gamut = c.get("gamut") if isinstance(c.get("gamut"), dict) else None
    src = str(c.get("profile") or "")
    return {"available": bool(c), "profile": src, "name": str(c.get("name") or ""), "calibrated": bool(c.get("calibrated")),
            "edid": bool(c.get("edid")), "hardware": bool(c.get("hardware")), "bits": int(c.get("bits") or 8),
            "wide": bool(gamut and gamut.get("wide")), "ofSrgb": int(gamut.get("ofSrgb") or 0) if gamut else 0,
            "pauseNightLight": c.get("pauseNightLight", True) is not False, "judging": bool(c.get("judging")),
            "label": ("Off: its own colours" if not src else "From the display" if src == "edid" else (c.get("name") or Path(src[5:]).stem))}


def display_profiles() -> list:
    """Screen profiles on the computer (a calibration's, a maker's), for Settings › Displays › Colour profile."""
    try:
        import huginn_colour
        return [{"id": "file:" + p["id"], "label": p["name"], "sub": p["id"].replace(str(Path.home()), "~")}
                for p in huginn_colour.installed() if p["space"] == "RGB" and p["class"] == "display"]
    except Exception:                                          # noqa: BLE001
        return []


def best_mode(modes: list, w: int, h: int, hz: float = None) -> str:
    fit = [m for m in modes if m["w"] == w and m["h"] == h]
    if not fit:
        return ""
    if hz is not None:
        fit.sort(key=lambda m: abs(m["hz"] - hz))
        return fit[0]["id"]
    return max(fit, key=lambda m: m["hz"])["id"]


def own_compositor(method: str, args: tuple = (), sig: str = ""):
    """Ask Huginn's own compositor (org.huginn.Compositor): its answer, or None when it isn't the one running."""
    try:
        from gi.repository import Gio, GLib
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        res = bus.call_sync("org.huginn.Compositor", "/org/huginn/Compositor", "org.huginn.Compositor", method,
                            GLib.Variant(sig, args) if sig else None, None, 0, 6000, None)
        return res.unpack()[0] if res and res.n_children() else ""
    except Exception:                                      # noqa: BLE001  (KWin's session, or no bus)
        return None


def load_displays() -> dict:
    kwinrc = CONFIG / "kwinrc"
    night = {"on": kconfig_read(kwinrc, ["NightColor"], "Active", "false") == "true",
             "mode": kconfig_read(kwinrc, ["NightColor"], "Mode", "Automatic"),
             "temp": int(kconfig_read(kwinrc, ["NightColor"], "NightTemperature", "4500") or 4500),
             "from": _hhmm(kconfig_read(kwinrc, ["NightColor"], "EveningBeginFixed", "2000")),
             "to": _hhmm(kconfig_read(kwinrc, ["NightColor"], "MorningBeginFixed", "0600"))}
    screens, own = [], own_compositor("Displays")     # Huginn's own compositor lists them as kscreen-doctor does
    if own:
        screens = parse_screens(own)
    elif HAVE("kscreen-doctor"):
        _, out, _ = RUN(["kscreen-doctor", "-j"])
        screens = parse_screens(out)
    if night["mode"] == "Automatic":
        try:
            import huginn_sun
            sun = huginn_sun.today()
            if sun:
                night["sunrise"], night["sunset"] = huginn_sun.hhmm(sun[0]), huginn_sun.hhmm(sun[1])
            night["place"] = huginn_sun.local_zone().rsplit("/", 1)[-1].replace("_", " ")
        except Exception:                                        # noqa: BLE001
            pass
    brightness = -1
    if HAVE("brightnessctl"):
        code, out, _ = RUN(["brightnessctl", "-m", "-c", "backlight"])
        if code == 0 and out.count(",") >= 4:
            try:
                brightness = int(out.split(",")[3].rstrip("%"))
            except ValueError:
                pass
    monitors = ddc_monitors()
    for m in monitors:
        sc = next((x for x in screens if x["name"] == m["name"]), None)
        m["label"] = sc["label"] if sc else m["model"] or m["name"].replace("-", " ")
    return {"available": bool(own) or HAVE("kscreen-doctor") is not None, "screens": screens, "night": night, "brightness": brightness,
            "monitors": monitors, "profiles": display_profiles() if own else [], "ownCompositor": bool(own),
            "calibrator": bool(HAVE("displaycal") or HAVE("flatpak") and RUN(["flatpak", "info", "net.displaycal.DisplayCAL"])[0] == 0)}


# Monitors' brightness over the cable (DDC/CI, VCP code 10), with ddcutil. Finding them is slow (a second or more),
# so what was found is kept a minute; each monitor answers by its i2c bus.
_DDC = {"at": 0.0, "found": []}


def parse_ddc_detect(text: str) -> list:
    out = []
    for block in re.split(r"\n(?=Display \d+|Invalid display)", "\n" + text):
        if not block.strip().startswith("Display"):
            continue                                             # "Invalid display": no DDC/CI (or it's turned off)
        bus = re.search(r"I2C bus:\s*/dev/i2c-(\d+)", block)
        conn = re.search(r"DRM[_ ]connector:\s*card\d+-(\S+)", block)
        model = re.search(r"Model:\s*(.+)", block)
        if bus:
            out.append({"bus": int(bus.group(1)), "name": conn.group(1) if conn else f"i2c-{bus.group(1)}", "model": model.group(1).strip() if model else ""})
    return out


def parse_ddc_brightness(text: str) -> int:
    """'VCP 10 C 50 100' (ddcutil --brief): the brightness as a percentage of the monitor's most; -1 if it didn't say."""
    m = re.search(r"VCP\s+10\s+C\s+(\d+)\s+(\d+)", text)
    if not m or int(m.group(2)) <= 0:
        return -1
    return round(100 * int(m.group(1)) / int(m.group(2)))


def ddc_monitors() -> list:
    if not HAVE("ddcutil"):
        return []
    if time.monotonic() - _DDC["at"] > 60 or not _DDC["found"]:
        code, out, _ = RUN(["ddcutil", "detect", "--sleep-multiplier", "0.5"], None, 20)
        _DDC["found"], _DDC["at"] = (parse_ddc_detect(out) if code == 0 else []), time.monotonic()
    rows = []
    for m in _DDC["found"]:
        code, out, _ = RUN(["ddcutil", "getvcp", "10", "--brief", "--bus", str(m["bus"]), "--sleep-multiplier", "0.5"], None, 8)
        level = parse_ddc_brightness(out) if code == 0 else -1
        if level >= 0:
            rows.append(dict(m, brightness=level))
    return rows


def _hhmm(text: str) -> str:
    text = re.sub(r"\D", "", text).zfill(4)[:4]
    return f"{text[:2]}:{text[2:]}"


# ---------------------------------------------------------------------------------------------- sound (pactl)
def _percent(volume: dict) -> int:
    vals = []
    for ch in (volume or {}).values():
        try:
            vals.append(int(str(ch.get("value_percent", "0")).rstrip("%")))
        except (ValueError, AttributeError):
            pass
    return round(sum(vals) / len(vals)) if vals else 0


def parse_endpoints(text: str, default: str, monitors: bool = False) -> list:
    try:
        items = json.loads(text or "[]")
    except ValueError:
        return []
    out = []
    for s in items:
        name = s.get("name", "")
        if not monitors and (name.endswith(".monitor") or (s.get("properties") or {}).get("device.class") == "monitor"):
            continue
        if name == "huginn_3d":
            continue                                          # (3D sound: in front of headphones, not an output to pick)
        port = next((p.get("description", "") for p in s.get("ports", []) if p.get("name") == s.get("active_port")), "")
        out.append({"name": name, "label": s.get("description") or name, "port": port, "volume": _percent(s.get("volume")),
                    "mute": bool(s.get("mute")), "default": name == default})
    return sorted(out, key=lambda e: (not e["default"], e["label"].lower()))


def parse_streams(text: str) -> list:
    try:
        items = json.loads(text or "[]")
    except ValueError:
        return []
    out = []
    for s in items:
        props = s.get("properties") or {}
        app = props.get("application.name") or props.get("application.process.binary") or "Something"
        if props.get("media.role") == "event" or not s.get("has_volume", True) or props.get("node.link-group"):
            continue                                          # (a filter's own stream isn't an app)
        out.append({"index": int(s.get("index", -1)), "app": app, "icon": props.get("application.icon_name", ""),
                    "what": props.get("media.name", ""), "volume": _percent(s.get("volume")), "mute": bool(s.get("mute"))})
    return out


def load_sound() -> dict:
    if not HAVE("pactl"):
        return {"available": False, **load_effects()}
    _, dsink, _ = RUN(["pactl", "get-default-sink"])
    _, dsource, _ = RUN(["pactl", "get-default-source"])
    _, sinks, _ = RUN(["pactl", "-f", "json", "list", "sinks"])
    _, sources, _ = RUN(["pactl", "-f", "json", "list", "sources"])
    _, streams, _ = RUN(["pactl", "-f", "json", "list", "sink-inputs"])
    _, cards, _ = RUN(["pactl", "-f", "json", "list", "cards"])
    return {"available": True, "outputs": parse_endpoints(sinks, dsink.strip()), "inputs": parse_endpoints(sources, dsource.strip()),
            "apps": parse_streams(streams), "speakers": parse_speakers(sinks, cards, dsink.strip()), "upmix": upmix_on(),
            "spatial": load_spatial(), **load_effects()}


# ---------------------------------------------------------------------------------------------- speakers: layout, test, upmix, passthrough
# PulseAudio's channel names (pactl) → PipeWire's, and what each speaker is called here
CHANNELS = {"front-left": "FL", "front-right": "FR", "front-center": "FC", "lfe": "LFE", "rear-left": "RL", "rear-right": "RR",
            "side-left": "SL", "side-right": "SR", "rear-center": "RC", "front-left-of-center": "FLC", "front-right-of-center": "FRC",
            "top-center": "TC", "top-front-left": "TFL", "top-front-center": "TFC", "top-front-right": "TFR", "top-rear-left": "TRL",
            "top-rear-center": "TRC", "top-rear-right": "TRR", "mono": "MONO"}
SPEAKER_NAMES = {"FL": "Front left", "FR": "Front right", "FC": "Centre", "LFE": "Subwoofer", "RL": "Back left", "RR": "Back right",
                 "SL": "Side left", "SR": "Side right", "RC": "Back centre", "FLC": "Front left of centre", "FRC": "Front right of centre",
                 "TC": "Top", "TFL": "Top front left", "TFC": "Top front centre", "TFR": "Top front right", "TRL": "Top back left",
                 "TRC": "Top back centre", "TRR": "Top back right", "MONO": "Mono"}
SPEAKER_VOICES = {"FL": "Front_Left", "FR": "Front_Right", "FC": "Front_Center", "RL": "Rear_Left", "RR": "Rear_Right", "SL": "Side_Left",
                  "SR": "Side_Right", "RC": "Rear_Center"}         # alsa-utils' recordings ("Front left"); the rest hear noise
VOICES = "/usr/share/sounds/alsa"
# a card profile's output part: its kind (kept when the layout changes) and its layout
LAYOUTS = {"mono": ("Mono", 1), "stereo": ("Stereo", 2), "surround-21": ("2.1", 3), "surround-40": ("4.0", 4), "surround-41": ("4.1", 5),
           "surround-50": ("5.0", 5), "surround-51": ("5.1", 6), "surround-71": ("7.1", 8), "surround": ("5.1", 6), "surround71": ("7.1", 8)}
PROFILE = re.compile(r"^(?P<kind>[a-z0-9]+(?:-[a-z]+)?)-(?P<layout>mono|stereo|surround-\d\d|surround71|surround)(?P<extra>-extra\d+)?$")
# what a receiver can be sent untouched over HDMI or S/PDIF (it decodes it, so nothing here needs a licence)
PASSTHROUGH = [("ac3", "Dolby Digital"), ("eac3", "Dolby Digital Plus, with Atmos in it"), ("truehd", "Dolby TrueHD, with Atmos in it"),
               ("dts", "DTS"), ("dtshd", "DTS-HD Master Audio")]
UPMIX_FILES = ("pipewire-pulse.conf.d", "client.conf.d")
UPMIX_NAME = "50-huginn-upmix.conf"


def _profile_parts(name: str) -> tuple:
    out = next((p[7:] for p in name.split("+") if p.startswith("output:")), "")
    inp = next((p[6:] for p in name.split("+") if p.startswith("input:")), "")
    return out, inp


def parse_speakers(sinks_text: str, cards_text: str, default: str) -> dict:
    """The output in use as speakers: its channels (to test one by one), the layouts its card can switch to (the same
    connector, another number of speakers), and what it can pass to a receiver untouched."""
    try:
        sinks, cards = json.loads(sinks_text or "[]"), json.loads(cards_text or "[]")
    except ValueError:
        return {}
    sink = next((s for s in sinks if s.get("name") == default), None)
    if not sink or sink.get("name") == "huginn_3d":
        return {}
    props = sink.get("properties") or {}
    channels = [CHANNELS.get(c.strip(), c.strip().upper()) for c in str(sink.get("channel_map", "")).split(",") if c.strip()]
    out = {"sink": sink.get("name", ""), "index": int(sink.get("index", -1)), "channels": [{"pos": c, "label": SPEAKER_NAMES.get(c, c)} for c in channels],
           "layouts": [], "layout": "", "card": "", "passthrough": None}
    card = next((c for c in cards if c.get("name") and c.get("name") == props.get("device.name")), None) or \
        next((c for c in cards if str((c.get("properties") or {}).get("object.id", "")) == str(props.get("device.id", "-")) and props.get("device.id")), None)
    if card:
        active = card.get("active_profile", "")
        now_out, now_in = _profile_parts(active)
        m = PROFILE.match(now_out)
        if m:
            options = {}                                          # layout → [(profile, its input part, channels)]
            for name, info in (card.get("profiles") or {}).items():
                o, i = _profile_parts(name)
                mo = PROFILE.match(o)
                if not mo or mo["kind"] != m["kind"] or mo["extra"] != m["extra"] or not (info or {}).get("available", True) or not (info or {}).get("sinks", 1):
                    continue
                label, count = LAYOUTS[mo["layout"]]
                options.setdefault(label, []).append((name, i, count))
            picked = {}
            for label, opts in options.items():                    # keeping the microphone as it is, if that layout can
                picked[label] = next((o for o in opts if o[1] == now_in), None) or next((o for o in opts if not o[1]), None) or opts[0]
            out["layouts"] = [{"id": v[0], "label": k, "speakers": v[2]} for k, v in sorted(picked.items(), key=lambda kv: (kv[1][2], kv[0]))]
            out["layout"] = LAYOUTS[m["layout"]][0]
            out["card"] = card.get("name", "")
    port = next((p for p in sink.get("ports") or [] if p.get("name") == sink.get("active_port")), {})
    digital = (port.get("type") or "").lower() in ("hdmi", "spdif", "displayport") or any(w in (props.get("device.profile.name") or "") + sink.get("name", "")
                                                                                         for w in ("hdmi", "iec958", "spdif"))
    if digital:
        have = {f.split("-iec61937")[0].split(",")[0].strip() for f in sink.get("formats") or [] if "iec61937" in f}
        out["passthrough"] = [{"id": k, "label": label, "on": k in have} for k, label in PASSTHROUGH]
    return out


def speaker_pcm(voice: Path, positions: list, pos: str) -> bytes:
    """A mono 16-bit recording put in one channel of the output's layout, the rest silent (48 kHz, interleaved)."""
    import wave
    with wave.open(str(voice)) as w:
        if (w.getnchannels(), w.getsampwidth()) != (1, 2):
            raise ValueError("not a mono 16-bit recording")
        mono = w.readframes(w.getnframes())
    n, k = len(positions), positions.index(pos)
    out = bytearray(len(mono) * n)
    for i in range(0, len(mono) - 1, 2):
        o = (i // 2) * n * 2 + k * 2
        out[o:o + 2] = mono[i:i + 2]
    return bytes(out)


def upmix_on() -> bool:
    """Stereo spread over every speaker there is (on unless turned off: the person's file, else the system's)."""
    for base in (Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "pipewire", Path("/etc/pipewire")):
        f = base / UPMIX_FILES[0] / UPMIX_NAME
        try:
            return bool(re.search(r"^\s*channelmix\.upmix\s*=\s*true", f.read_text(), re.M))
        except OSError:
            continue
    return False


def upmix_conf(on: bool) -> str:
    return ("# Sunna OS: Settings › Sound › Fill every speaker. " + ("Stereo is spread over all the speakers there are (voices in the\n"
            "# centre, the low end to the subwoofer)." if on else "Off: stereo stays in the front two.") + "\n"
            "stream.properties = {\n"
            f"    channelmix.upmix        = {'true' if on else 'false'}\n"
            "    channelmix.upmix-method = psd\n"
            "    channelmix.lfe-cutoff   = 150\n"
            "    channelmix.fc-cutoff    = 12000\n"
            "    channelmix.rear-delay   = 12.0\n"
            "}\n")


def load_spatial() -> dict:
    """3D sound for headphones (huginn_3d): on, heard now, and whether the output in use is headphones."""
    try:
        import huginn_3d
        return dict(huginn_3d.status(), available=os.path.isfile(huginn_3d.CONF))
    except Exception:                                            # noqa: BLE001
        return {"available": False}


def load_effects() -> dict:
    import huginn_sounds
    prefs = huginn_sounds.settings()
    return {"effects": prefs, "alerts": [{"id": i, "label": l} for i, l, f in huginn_sounds.ALERTS if not f or huginn_sounds.find(f)]}


# ---------------------------------------------------------------------------------------------- battery and power
def parse_upower(text: str) -> dict:
    def get(key):
        m = re.search(rf"^\s*{re.escape(key)}:\s*(.+)$", text, re.M)
        return m.group(1).strip() if m else ""
    def num(key):
        m = re.match(r"[\d.]+", get(key))
        return float(m.group(0)) if m else 0.0
    left = get("time to empty") or get("time to full")
    full, design = num("energy-full"), num("energy-full-design")
    return {"percent": round(num("percentage")), "state": get("state") or "unknown", "timeLeft": left,
            "charging": get("state") in ("charging", "fully-charged", "pending-charge"),
            "health": round(100 * full / design) if full and design else round(num("capacity")) if get("capacity") else -1,
            "cycles": int(num("charge-cycles")) if get("charge-cycles") and get("charge-cycles") != "N/A" else -1,
            "rate": num("energy-rate"), "model": get("model")}


def parse_profiles(text: str) -> tuple:
    current, names = "", []
    for line in text.splitlines():
        m = re.match(r"^(\*?)\s*([a-z][a-z-]*):\s*$", line)
        if m:
            names.append(m.group(2))
            if m.group(1):
                current = m.group(2)
    return current, names


POWER_GROUPS = {"ac": "AC", "battery": "Battery"}


def load_power(shell_settings=None) -> dict:
    out = {"battery": None, "profile": "", "profiles": []}
    if HAVE("upower"):
        _, paths, _ = RUN(["upower", "-e"])
        for path in paths.split():
            if "battery_" in path:
                _, info, _ = RUN(["upower", "-i", path])
                if re.search(r"power supply:\s*yes", info):
                    out["battery"] = parse_upower(info)
                    break
    if HAVE("powerprofilesctl"):
        _, text, _ = RUN(["powerprofilesctl", "list"])
        out["profile"], out["profiles"] = parse_profiles(text)
    rules = power_rules()
    out["idle"] = {key: {"screenOff": int(rules[key].get("screenOff") or 0), "sleep": int(rules[key].get("sleep") or 0)} for key in POWER_GROUPS}
    out["lid"], out["button"] = str(rules.get("lid", "1")), str(rules.get("button", "16"))
    return out


# Battery & Power is carried out by Huginn's session daemon (huginn_sessiond.py), which reads this file and notices
# when it changes. The actions keep PowerDevil's numbers (1 sleep, 2 hibernate, 8 shut down, 16 ask, 32 lock, 64 screen off).
POWER_FILE = CONFIG / "huginn" / "power.json"
POWER_DEFAULTS = {"ac": {"screenOff": 600, "sleep": 900}, "battery": {"screenOff": 300, "sleep": 600}, "lid": "1", "button": "16"}


def power_rules() -> dict:
    out = json.loads(json.dumps(POWER_DEFAULTS))
    try:
        saved = json.loads(POWER_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    for k, v in saved.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k].update(v)
        else:
            out[k] = v
    return out


def save_power(change) -> None:
    rules = power_rules()
    change(rules)
    import huginn_store
    huginn_store.write_json(POWER_FILE, rules, mode=None, indent=2)  # (written in place: a crash mid-write broke it)
    dbus_call("session", "org.huginn.Session", "/org/huginn/Session", "org.huginn.Session.Reload")


# ---------------------------------------------------------------------------------------------- keyboard and pointing devices
POINTER_PROPS = ("name", "touchpad", "pointer", "keyboard", "tapToClick", "naturalScroll", "pointerAcceleration", "leftHanded",
                 "disableWhileTyping", "supportsDisableWhileTyping", "tapFingerCount", "scrollFactor")


def pointer_devices() -> list:
    """The mice and touchpads, as Huginn's compositor lists them (touchpads first)."""
    own = own_compositor("Pointers")
    if own:
        try:
            return sorted(json.loads(own), key=lambda p: (not p["touchpad"], p["name"].lower()))
        except (ValueError, KeyError, TypeError):
            return []
    return []


def xkb_layouts(path: Path = Path("/usr/share/X11/xkb/rules/evdev.lst")) -> list:
    out, inside = [], False
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("!"):
                inside = line.strip() == "! layout"
                continue
            if inside and line.strip():
                code, _, label = line.strip().partition(" ")
                out.append({"id": code, "label": label.strip()})
    except OSError:
        out = [{"id": c, "label": n} for c, n in (("us", "English (US)"), ("gb", "English (UK)"), ("de", "German"), ("fr", "French"),
                                                 ("es", "Spanish"), ("it", "Italian"), ("se", "Swedish"), ("no", "Norwegian"),
                                                 ("dk", "Danish"), ("nl", "Dutch"), ("pt", "Portuguese"), ("ru", "Russian"), ("jp", "Japanese"))]
    return sorted(out, key=lambda l: l["label"].lower())


CAPS = [("", "Caps Lock"), ("caps:ctrl_modifier", "Another Control key"), ("caps:escape", "Escape"), ("caps:none", "Nothing")]


# Keyboard shortcuts: the same names and keys as the compositor's (compositor/src/shortcuts.rs, DEFAULTS); kept in
# ~/.config/huginn/shortcuts.json and read again by the compositor when they change.
SHORTCUTS_FILE = CONFIG / "huginn" / "shortcuts.json"
SHORTCUTS = [  # id, what it does, group, default keys ("|" between more than one)
    ("search", "Search everything", "Finding and opening", "Super+Space"),
    ("files", "Open Files", "Finding and opening", "Super+E"),
    ("settings", "Open Settings", "Finding and opening", "Super+I"),
    ("terminal", "Open Terminal", "Finding and opening", "Ctrl+Alt+T"),
    ("emoji", "Emoji and symbols", "Finding and opening", "Super+period"),
    ("clipboard", "Clipboard history", "Finding and opening", "Super+V"),
    ("dictate", "Dictation: talk, and it types (again: done)", "Finding and opening", "Super+H"),
    ("lookup", "Look Up: circle anything on the screen", "Finding and opening", "Super+A"),
    ("today", "Today", "Finding and opening", "Super+T"),
    ("snap-left", "Snap to the left (again: a third, two-thirds)", "Windows", "Super+Left"),
    ("snap-right", "Snap to the right (again: a third, two-thirds)", "Windows", "Super+Right"),
    ("snap-up", "Fill the screen", "Windows", "Super+Up"),
    ("snap-down", "Back to its size, then hide it", "Windows", "Super+Down"),
    ("layouts", "Layouts and window sets", "Windows", "Super+Z"),
    ("screen-left", "Move to the screen on the left", "Windows", "Super+Alt+Left"),
    ("screen-right", "Move to the screen on the right", "Windows", "Super+Alt+Right"),
    ("desktop", "Show the desktop (again: bring them back)", "Windows", "Super+D"),
    ("ontop", "Keep the window on top of the others (again: stop)", "Windows", "Super+Ctrl+T"),
    ("close", "Close the window", "Windows", "Alt+F4"),
    ("overview", "Overview of windows and spaces", "Windows", "Super+Tab"),
    ("space-left", "The space on the left", "Spaces", "Super+Ctrl+Left"),
    ("space-right", "The space on the right", "Spaces", "Super+Ctrl+Right"),
    ("take-left", "Take the window to the space on the left", "Spaces", "Super+Shift+Left"),
    ("take-right", "Take the window to the space on the right", "Spaces", "Super+Shift+Right"),
    ("screenshot", "Screenshot of the screen", "Screen", "Print"),
    ("screenshot-choose", "Screenshot of a part, or a window", "Screen", "Super+Shift+S|Shift+Print"),
    ("zoom-in", "Zoom in", "Screen", "Super+equal|Super+plus|Super+KP_Add"),
    ("zoom-out", "Zoom out", "Screen", "Super+minus|Super+KP_Subtract"),
    ("zoom-reset", "Zoom back to the whole screen", "Screen", "Super+0|Super+KP_0"),
    ("lock", "Lock the screen", "Screen", "Super+L"),
    ("frames", "Show frame times (again: hide them)", "Screen", "Super+Alt+F"),
    ("gamestats", "Show game stats: frame rate, graphics card, processor (again: hide them)", "Screen", "Super+Alt+G"),
    ("gamebar", "Game bar: stats, Do Not Disturb, microphone, volume, a screenshot (again: close it)", "Screen", "Super+G"),
    ("gamerecord", "Record a test run of a game's frame times (again: stop and save it)", "Screen", "Super+Alt+R"),
    ("bugcapture", "Capture a bug: the last half minute, the game's log and this computer, in one folder", "Screen", "Super+Alt+B"),
    ("layout", "The next keyboard layout", "Typing and reading", "Super+Ctrl+Space"),
    ("reader", "Screen reader on or off", "Typing and reading", "Super+Alt+S"),
    ("captions", "Live captions on or off", "Typing and reading", "Super+Ctrl+L"),
]
FIXED_SHORTCUTS = [("Start menu", "Super"), ("The app's menu", "Alt"), ("Go to space 1 to 9", "Super+1…9"), ("Switch between windows", "Alt+Tab")]
MOD_ORDER = ("Super", "Ctrl", "Alt", "Shift")


def combo_norm(text: str) -> str:
    """'super+shift+s' -> 'Shift+Super+S' (one spelling, so two can be compared); '' when it isn't a key."""
    parts = [p.strip() for p in (text or "").split("+")]
    if len(parts) >= 3 and parts[-1] == "" and parts[-2] == "":
        parts = parts[:-2] + ["plus"]
    if not parts or not parts[-1]:
        return ""
    names = {"ctrl": "Ctrl", "control": "Ctrl", "alt": "Alt", "shift": "Shift", "super": "Super", "meta": "Super", "win": "Super", "logo": "Super"}
    mods = set()
    for m in parts[:-1]:
        if m.lower() not in names:
            return ""
        mods.add(names[m.lower()])
    key = parts[-1]
    key = {".": "period", ",": "comma", "-": "minus", "=": "equal", "/": "slash", ";": "semicolon", "'": "apostrophe", "`": "grave",
           "[": "bracketleft", "]": "bracketright", "\\": "backslash", " ": "space"}.get(key, key)
    key = key.upper() if len(key) == 1 else key[:1].upper() + key[1:]
    return "+".join([m for m in MOD_ORDER if m in mods] + [key])


def read_shortcuts_file() -> dict:
    try:
        data = json.loads(SHORTCUTS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def load_keys(apps: dict) -> dict:
    saved = read_shortcuts_file()
    keys = saved.get("keys") if isinstance(saved.get("keys"), dict) else {}
    items = []
    for ident, label, group, default in SHORTCUTS:
        now = keys.get(ident, default) if isinstance(keys.get(ident, default), str) else default
        items.append({"id": ident, "label": label, "group": group, "keys": [combo_norm(k) for k in now.split("|") if combo_norm(k)],
                      "changed": now != default, "default": [combo_norm(k) for k in default.split("|")]})
    own = []
    for o in saved.get("own") or []:
        if isinstance(o, dict) and o.get("run"):
            run = str(o["run"])
            app = apps.get(run[4:]) if run.startswith("app:") else None
            own.append({"keys": combo_norm(str(o.get("keys", ""))), "run": run, "name": str(o.get("name") or (app or {}).get("name") or run),
                        "icon": icon_url(app) if app else ""})
    choices = [{"id": a["id"], "name": a["name"], "icon": icon_url(a)} for a in sorted(apps.values(), key=lambda a: a["name"].lower()) if not a["nodisplay"]]
    return {"items": items, "own": own, "fixed": [{"label": l, "keys": k} for l, k in FIXED_SHORTCUTS], "apps": choices}


def write_shortcuts_file(data: dict) -> None:
    import huginn_store
    huginn_store.write_json(SHORTCUTS_FILE, data, mode=None, indent=1)
    own_compositor("ReloadShortcuts")


def load_input() -> dict:
    rc, xkb = CONFIG / "kcminputrc", CONFIG / "kxkbrc"
    options = [o for o in kconfig_read(xkb, ["Layout"], "Options", "").split(",") if o]
    layouts = [l for l in kconfig_read(xkb, ["Layout"], "LayoutList", "").split(",") if l] or ["us"]
    names = {l["id"]: l["label"] for l in xkb_layouts()}
    return {"pointers": pointer_devices(), "repeat": kconfig_read(rc, ["Keyboard"], "KeyRepeat", "repeat") != "nothing",
            "delay": int(kconfig_read(rc, ["Keyboard"], "RepeatDelay", "600") or 600), "rate": float(kconfig_read(rc, ["Keyboard"], "RepeatRate", "25") or 25),
            "layouts": [{"id": l, "label": names.get(l, l)} for l in layouts],
            "caps": next((o for o in options if o.startswith("caps:")), ""), "compose": "compose:ralt" in options,
            "capsChoices": [{"id": i, "label": n} for i, n in CAPS],
            # Num Lock when signing in, as KDE keeps it (0 on, 1 off, 2 as it was)
            "numlock": kconfig_read(rc, ["Keyboard"], "NumLock", "2") or "2"}


# ---------------------------------------------------------------------------------------------- accessibility
OSK_FILES = ("/usr/share/applications/sm.puri.Squeekboard.desktop", "/usr/share/applications/com.github.maliit.keyboard.desktop")
FILTERS = [("", "None"), ("0", "Red weak (protanopia)"), ("1", "Green weak (deuteranopia)"), ("2", "Blue weak (tritanopia)"), ("invert", "Inverted colours")]


def osk_desktop() -> str:
    return next((f for f in OSK_FILES if os.path.isfile(f)), "")


def load_a11y() -> dict:
    """What the accessibility settings say (kaccessrc, kwinrc, kcminputrc, kdeglobals: the names they had under KDE):
    Huginn's compositor acts on these, so zoom, colour filters and keyboard helps work everywhere, not only in
    Huginn's apps."""
    acc, kwin, inp, glob = CONFIG / "kaccessrc", CONFIG / "kwinrc", CONFIG / "kcminputrc", CONFIG / "kdeglobals"

    def yes(path, groups, key, default="false"):
        return kconfig_read(path, groups, key, default) == "true"

    def num(path, groups, key, default):
        try:
            return float(kconfig_read(path, groups, key, str(default)) or default)
        except ValueError:
            return float(default)
    cb = yes(kwin, ["Plugins"], "colorblindnesscorrectionEnabled")
    return {"reader": yes(acc, ["ScreenReader"], "Enabled"), "hasReader": bool(HAVE("orca")),
            "zoom": yes(kwin, ["Plugins"], "zoomEnabled", "true"), "zoomStep": num(kwin, ["Effect-zoom"], "ZoomFactor", 1.2),
            "zoomFollow": kconfig_read(kwin, ["Effect-zoom"], "MouseTracking", "0") or "0",
            "filter": "invert" if yes(acc, ["Huginn"], "Invert") else (kconfig_read(kwin, ["Effect-colorblindnesscorrection"], "Mode", "0") or "0") if cb else "",
            "filterStrength": num(kwin, ["Effect-colorblindnesscorrection"], "Intensity", 1.0),
            "filters": [{"id": i, "label": l} for i, l in FILTERS],
            "cursor": int(num(inp, ["Mouse"], "cursorSize", 24)),
            "sticky": yes(acc, ["Keyboard"], "StickyKeys"), "stickyLock": yes(acc, ["Keyboard"], "StickyKeysLatch", "true"),
            "slow": yes(acc, ["Keyboard"], "SlowKeys"), "slowDelay": int(num(acc, ["Keyboard"], "SlowKeysDelay", 300)),
            "bounce": yes(acc, ["Keyboard"], "BounceKeys"), "bounceDelay": int(num(acc, ["Keyboard"], "BounceKeysDelay", 500)),
            "mouseKeys": yes(acc, ["Mouse"], "MouseKeys"), "flash": yes(acc, ["Bell"], "VisibleBell"),
            "osk": kconfig_read(kwin, ["Wayland"], "InputMethod", "") != "", "hasOsk": bool(osk_desktop() or HAVE("squeekboard")),
            "animations": num(glob, ["KDE"], "AnimationDurationFactor", 1.0) > 0.01}




# ---------------------------------------------------------------------------------------------- date, time, language
def parse_kv(text: str) -> dict:
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)


def zones() -> list:
    try:
        import zoneinfo
        names = sorted(z for z in zoneinfo.available_timezones() if "/" in z and not z.startswith(("Etc/", "SystemV/", "US/", "posix/", "right/")))
    except Exception:                                            # noqa: BLE001  (no tz data at all)
        names = ["UTC"]
    return names


def zone_label(zone: str) -> str:
    city = zone.rsplit("/", 1)[-1].replace("_", " ")
    region = zone.split("/", 1)[0].replace("_", " ")
    return f"{city} ({region})"


def load_time(shell_settings=None) -> dict:
    info = {}
    if HAVE("timedatectl"):
        _, out, _ = RUN(["timedatectl", "show"])
        info = parse_kv(out)
    zone = info.get("Timezone") or _local_zone()
    local = info.get("LocalRTC", "no") == "yes"
    return {"zone": zone, "zoneLabel": zone_label(zone), "ntp": info.get("NTP", "yes") == "yes", "synced": info.get("NTPSynchronized", "no") == "yes",
            "canNtp": info.get("CanNTP", "yes") == "yes", "available": bool(info), "localRtc": local, "windows": local or windows_here()}


def windows_here() -> bool:
    """Windows on this computer (an NTFS partition, or Microsoft's reserved one): Date & Time then offers to keep the
    clock as Windows does. lsblk reads it without root."""
    if not HAVE("lsblk"):
        return False
    _, out, _ = RUN(["lsblk", "-J", "-o", "FSTYPE,PARTTYPE"])
    try:
        rows = []

        def walk(nodes):
            for n in nodes or []:
                rows.append(n)
                walk(n.get("children"))
        walk(json.loads(out).get("blockdevices"))
    except (ValueError, AttributeError):
        return False
    return any((r.get("fstype") or "") in ("ntfs", "BitLocker") or (r.get("parttype") or "").lower() == "e3c9e316-0b5c-4db8-817d-f92df00215ae"
               for r in rows if isinstance(r, dict))


def _local_zone() -> str:
    try:
        return os.path.realpath("/etc/localtime").split("zoneinfo/", 1)[1]
    except (IndexError, OSError):
        return "UTC"


LANGUAGES = ["en_US", "en_GB", "en_CA", "en_AU", "de_DE", "fr_FR", "fr_CA", "es_ES", "es_MX", "it_IT", "pt_BR", "pt_PT", "nl_NL",
             "sv_SE", "nb_NO", "da_DK", "fi_FI", "is_IS", "pl_PL", "cs_CZ", "uk_UA", "ru_RU", "tr_TR", "el_GR", "ar_SA", "he_IL",
             "hi_IN", "ja_JP", "ko_KR", "zh_CN", "zh_TW", "id_ID", "vi_VN", "th_TH"]


def locale_label(code: str) -> str:
    q = QLocale(code)
    lang = q.nativeLanguageName() or code
    region = q.nativeTerritoryName() if hasattr(q, "nativeTerritoryName") else q.nativeCountryName()
    return f"{lang[:1].upper()}{lang[1:]} ({region})" if region else lang


def format_preview(code: str) -> dict:
    q = QLocale(code)
    now = QDateTime.currentDateTime()
    return {"date": q.toString(now.date(), QLocale.FormatType.LongFormat), "short": q.toString(now.date(), QLocale.FormatType.ShortFormat),
            "time": q.toString(now.time(), QLocale.FormatType.ShortFormat), "number": q.toString(1234567.89, "f", 2),
            "money": q.toCurrencyString(1234.5), "week": ["", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"][int(q.firstDayOfWeek().value if hasattr(q.firstDayOfWeek(), "value") else q.firstDayOfWeek())]}


def load_language() -> dict:
    rc = CONFIG / "plasma-localerc"
    env = (os.environ.get("LANG") or "en_US.UTF-8").split(".")[0]
    lang = kconfig_read(rc, ["Translations"], "LANGUAGE", "").split(":")[0] or env
    if "_" not in lang:
        lang = next((c for c in LANGUAGES if c.startswith(lang + "_")), lang)
    formats = kconfig_read(rc, ["Formats"], "LANG", "").split(".")[0] or env
    installed = set()
    code, out, _ = RUN(["locale", "-a"])
    if code == 0:
        installed = {l.split(".")[0] for l in out.split()}
    choices = sorted(({"id": c, "label": locale_label(c), "installed": c in installed} for c in set(LANGUAGES) | {lang, formats}), key=lambda c: c["label"].lower())
    return {"language": lang, "languageLabel": locale_label(lang), "formats": formats, "formatsLabel": locale_label(formats),
            "preview": format_preview(formats), "choices": choices}


# ---------------------------------------------------------------------------------------------- people (AccountsService)
ACCOUNTS = "org.freedesktop.Accounts"


def account_props(path: str) -> dict:
    got = busctl("system", "call", ACCOUNTS, path, "org.freedesktop.DBus.Properties", "GetAll", "s", "org.freedesktop.Accounts.User")
    if not got:
        return {}
    props = plain(got[0])
    props = props[0] if isinstance(props, list) and props else props
    if not isinstance(props, dict):
        return {}
    icon = props.get("IconFile", "")
    return {"path": path, "uid": int(props.get("Uid", 0)), "name": props.get("UserName", ""), "full": props.get("RealName", "") or props.get("UserName", ""),
            "admin": int(props.get("AccountType", 0)) == 1, "picture": f"file://{icon}" if icon and os.path.isfile(icon) else "",
            "locked": bool(props.get("Locked")), "system": bool(props.get("SystemAccount"))}


def load_users() -> dict:
    if not HAVE("busctl"):
        return {"available": False, "me": {"name": os.environ.get("USER", ""), "full": os.environ.get("USER", ""), "admin": False, "picture": ""}, "others": []}
    rows = busctl("system", "call", ACCOUNTS, "/org/freedesktop/Accounts", ACCOUNTS, "ListCachedUsers")
    paths = (plain(rows[0]) or [[]])[0] if rows else []
    people = [p for p in (account_props(path) for path in paths) if p and not p["system"]]
    me_uid = os.getuid()
    me = next((p for p in people if p["uid"] == me_uid), None)
    if me is None:
        found = busctl("system", "call", ACCOUNTS, "/org/freedesktop/Accounts", ACCOUNTS, "FindUserById", "x", str(me_uid))
        me = account_props((plain(found[0]) or [""])[0]) if found else {}
    return {"available": rows is not None, "me": me or {"name": os.environ.get("USER", ""), "full": "", "admin": False, "picture": ""},
            "others": [p for p in people if p["uid"] != me_uid], "autologin": autologin_user(),
            "canAutologin": os.access(SYSTEM_HELPER, os.X_OK) and bool(HAVE("pkexec"))}


AUTOLOGIN = Path("/etc/huginn/signin.conf.d/20-autologin.conf")
SYSTEM_HELPER = "/usr/libexec/huginn-system-settings"       # the few system-wide changes no service makes (as root, through pkexec)


def autologin_user() -> str:
    """Who signs in by itself when the computer starts (the sign-in service's [Autologin], as the installer writes it), or ""."""
    try:
        text = AUTOLOGIN.read_text(encoding="utf-8")
    except OSError:
        return ""
    m = re.search(r"^\s*User\s*=\s*(\S+)", text, re.M)
    return m.group(1) if m and "[Autologin]" in text else ""


def change_password(old: str, new: str, timeout: float = 25) -> str:
    """Change this account's password with the system's own `passwd`, answering its questions on a pseudo-terminal
    (it only talks to a terminal). Returns "" when it worked, otherwise what passwd said."""
    pid, fd = pty.fork()
    if pid == 0:                                                 # the child: become passwd, in plain English
        try:
            os.execvpe("passwd", ["passwd"], {**os.environ, "LC_ALL": "C", "LANG": "C"})
        finally:
            os._exit(127)
    said, answers, sent, until = "", [old, new, new], 0, time.monotonic() + timeout
    try:
        while time.monotonic() < until:
            ready, _, _ = select.select([fd], [], [], 0.3)
            if not ready:
                continue
            try:
                chunk = os.read(fd, 4096).decode("utf-8", "replace")
            except OSError:
                break
            if not chunk:
                break
            said += chunk
            tail = said.rsplit("\n", 1)[-1].lower()
            if "bad password" in said.lower() or "password unchanged" in said.lower() or "authentication token manipulation" in said.lower():
                break
            if tail.rstrip().endswith(":") and "password" in tail and sent < len(answers):
                if sent == 0 and "new" in tail:                  # some systems don't ask for the old one
                    answers = [new, new]
                os.write(fd, (answers[sent] + "\n").encode("utf-8"))
                sent += 1
    finally:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
        try:
            _, status = os.waitpid(pid, 0)
        except ChildProcessError:
            status = 1
        os.close(fd)
    if "successfully" in said.lower():
        return ""
    for line in said.splitlines():
        low = line.lower()
        if "bad password" in low:
            return "That password is too easy to guess: " + line.split(":", 1)[-1].strip()
        if "authentication" in low and ("failure" in low or "manipulation" in low):
            return "The current password isn't right."
    return "The password wasn't changed." + (" passwd isn't installed." if os.WEXITSTATUS(status) == 127 else "")


AVATAR_COLOURS = [("#FF7A59", "#C2185B"), ("#5B8CFF", "#3A1FB8"), ("#27C281", "#0E7A5A"), ("#FFB547", "#E8590C"),
                  ("#B26BFF", "#5B2BB8"), ("#3CC8E8", "#1565C0"), ("#FF6FA8", "#8E24AA"), ("#9AA4B2", "#3C4554")]


def make_avatars(initials: str, folder: Path = None) -> list:
    """A set of pictures to choose from: the person's initials on each of Huginn's gradients (drawn here, so nothing
    is fetched from anywhere)."""
    from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter
    from PySide6.QtCore import Qt
    folder = folder or CACHE / "huginn" / "avatars"
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for i, (a, b) in enumerate(AVATAR_COLOURS):
        path = folder / f"{re.sub(r'[^A-Za-z0-9]', '', initials) or 'me'}-{i}.png"
        if not path.exists():
            img = QImage(256, 256, QImage.Format.Format_ARGB32_Premultiplied)
            img.fill(QColor(a))
            p = QPainter(img)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            g = QLinearGradient(0, 0, 256, 256)
            g.setColorAt(0, QColor(a))
            g.setColorAt(1, QColor(b))
            p.fillRect(0, 0, 256, 256, g)
            f = QFont("Inter")
            f.setPixelSize(104)
            f.setWeight(QFont.Weight.DemiBold)
            p.setFont(f)
            p.setPen(QColor("#FFFFFF"))
            p.drawText(img.rect(), int(Qt.AlignmentFlag.AlignCenter), initials[:2].upper())
            p.end()
            img.save(str(path))
        out.append(str(path))
    return out


def initials_of(name: str) -> str:
    parts = [p for p in re.split(r"\s+", name.strip()) if p]
    return ("".join(p[0] for p in parts[:2]) or "?").upper()


# ---------------------------------------------------------------------------------------------- apps: defaults and start-up
CATEGORIES = [("browser", "Web browser", "globe", ["x-scheme-handler/http", "x-scheme-handler/https", "text/html", "application/xhtml+xml"]),
              ("mail", "Mail", "mail", ["x-scheme-handler/mailto"]),
              ("calendar", "Calendar", "calendar", ["text/calendar"]),
              ("photos", "Photos", "image", ["image/jpeg", "image/png", "image/gif", "image/webp", "image/heic", "image/tiff", "image/bmp"]),
              ("music", "Music", "music", ["audio/mpeg", "audio/flac", "audio/ogg", "audio/x-wav", "audio/mp4", "audio/x-opus+ogg"]),
              ("video", "Videos", "video", ["video/mp4", "video/x-matroska", "video/webm", "video/quicktime", "video/x-msvideo"]),
              ("pdf", "PDF documents", "doc", ["application/pdf"]),
              ("text", "Text and code", "code", ["text/plain", "text/markdown", "text/x-python", "application/json"]),
              ("folders", "Folders", "folder", ["inode/directory"]),
              ("terminal", "Terminal", "terminal", [])]


def app_dirs() -> list:
    dirs = [DATA / "applications", DATA / "flatpak/exports/share/applications", Path("/var/lib/flatpak/exports/share/applications")]
    for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":"):
        if d:
            dirs.append(Path(d) / "applications")
    return dirs


def read_desktop(path: Path) -> dict:
    out, inside = {}, False
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.strip()
            if s.startswith("["):
                inside = s == "[Desktop Entry]"
            elif inside and "=" in s and not s.startswith("#"):
                k, _, v = s.partition("=")
                out.setdefault(k.strip(), v.strip())
    except OSError:
        pass
    return out


def all_apps(dirs: list = None) -> dict:
    """Every app the menus would show: {desktop id: {name, icon, mimes, terminal}} (the first place found wins)."""
    seen = {}
    for d in dirs or app_dirs():
        try:
            files = sorted(d.glob("*.desktop"))
        except OSError:
            continue
        for f in files:
            if f.name in seen:
                continue
            e = read_desktop(f)
            seen[f.name] = None if (e.get("Type", "Application") != "Application" or e.get("Hidden") == "true") else {
                "id": f.name, "name": e.get("Name", f.stem), "icon": e.get("Icon", ""), "path": str(f),
                "mimes": [m for m in e.get("MimeType", "").split(";") if m], "nodisplay": e.get("NoDisplay") == "true",
                "ownIcon": e.get("X-Huginn-Own-Icon") == "true",                # Settings › Appearance gave it an icon of your own
                "terminal": "TerminalEmulator" in e.get("Categories", "") or e.get("X-Huginn-Terminal") == "true"}
    return {k: v for k, v in seen.items() if v}


def icon_url(app: dict) -> str:
    icon = (app or {}).get("icon", "")
    if app and app.get("ownIcon") and icon.startswith("/"):
        return "file://" + icon
    if app and app["id"].startswith("huginn-"):
        try:
            from huginn_shell import own_icon
            own = own_icon(app["id"][len("huginn-"):-len(".desktop")])
            if own:
                return own
        except ImportError:
            pass
    if icon.startswith("/"):
        return "file://" + icon
    return "image://sysicon/" + icon if icon else ""


def mime_files() -> list:
    out = [CONFIG / "mimeapps.list"]
    out += [Path(d) / "mimeapps.list" for d in (os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":") if d]
    out += [d / "mimeapps.list" for d in app_dirs()]
    return out


def mime_default(mime: str, files: list = None) -> str:
    for f in files or mime_files():
        value = kconfig_read(f, ["Default Applications"], mime, "")
        if value:
            return value.split(";")[0]
    return ""


def load_defaults(apps: dict = None) -> dict:
    apps = apps if apps is not None else all_apps()
    rows = []
    for key, label, glyph, mimes in CATEGORIES:
        if key == "terminal":
            choices = [a for a in apps.values() if a["terminal"]]
            current = kconfig_read(CONFIG / "kdeglobals", ["General"], "TerminalService", "") or "huginn-terminal.desktop"
        else:
            choices = [a for a in apps.values() if any(m in a["mimes"] for m in mimes)]
            current = mime_default(mimes[0])
        if current and current in apps and apps[current] not in choices:
            choices.append(apps[current])
        choices.sort(key=lambda a: (not a["id"].startswith("huginn"), a["name"].lower()))
        rows.append({"id": key, "label": label, "glyph": glyph, "current": current,
                     "currentName": apps[current]["name"] if current in apps else "Not set",
                     "currentIcon": icon_url(apps.get(current)),
                     "choices": [{"id": a["id"], "name": a["name"], "icon": icon_url(a)} for a in choices]})
    autostart = CONFIG / "autostart"
    startup = []
    for f in sorted(autostart.glob("*.desktop")) if autostart.is_dir() else []:
        e = read_desktop(f)
        startup.append({"file": str(f), "name": e.get("Name", f.stem), "on": e.get("Hidden") != "true" and e.get("X-GNOME-Autostart-enabled", "true") != "false",
                        "icon": icon_url({"id": f.name, "icon": e.get("Icon", "")})})
    addable = [{"id": a["id"], "name": a["name"], "icon": icon_url(a)} for a in sorted(apps.values(), key=lambda a: a["name"].lower())
               if not a["nodisplay"] and not any(s["file"].endswith("/" + a["id"]) for s in startup)]
    return {"categories": rows, "startup": startup, "addable": addable}


def set_default(category: str, app_id: str) -> None:
    for key, _, _, mimes in CATEGORIES:
        if key != category:
            continue
        if key == "terminal":
            kconfig_write(CONFIG / "kdeglobals", ["General"], "TerminalService", app_id)
            kconfig_write(CONFIG / "kdeglobals", ["General"], "TerminalApplication", app_id[:-len(".desktop")])
            return
        for m in mimes:
            kconfig_write(CONFIG / "mimeapps.list", ["Default Applications"], m, app_id + ";")
        if key == "browser":
            kconfig_write(CONFIG / "kdeglobals", ["General"], "BrowserApplication", app_id)
        return
    raise Failed("There's no such kind of file.")


# ---------------------------------------------------------------------------------------------- privacy and security
PERMISSION_NAMES = {("devices", "camera"): "Camera", ("devices", "microphone"): "Microphone", ("devices", "speakers"): "Speakers",
                    ("location", "location"): "Location", ("screenshot", "screenshot"): "Screenshots", ("background", "background"): "Running in the background",
                    ("notifications", "notification"): "Notifications", ("inhibit", "inhibit"): "Keeping the screen awake"}


def parse_permissions(text: str, apps: dict = None) -> list:
    out = []
    names = {k[:-len(".desktop")]: v["name"] for k, v in (apps or {}).items()}
    for line in text.splitlines():
        f = line.split()
        if len(f) < 4 or f[0] == "Table" or (f[0], f[1]) not in PERMISSION_NAMES:
            continue
        perm = f[3].lower()
        out.append({"table": f[0], "object": f[1], "app": f[2], "appName": names.get(f[2], f[2].rsplit(".", 1)[-1]),
                    "what": PERMISSION_NAMES[(f[0], f[1])], "allow": perm not in ("no", "none", "0")})
    return sorted(out, key=lambda p: (p["what"], p["appName"].lower()))


def load_privacy(apps: dict = None) -> dict:
    perms = []
    if HAVE("flatpak"):
        code, out, _ = RUN(["flatpak", "permissions"])
        if code == 0:
            perms = parse_permissions(out, apps if apps is not None else all_apps())
    ufw = _plain_kv(Path("/etc/ufw/ufw.conf")).get("ENABLED", "")
    lock = CONFIG / "kscreenlockerrc"
    trash = CONFIG / "ktrashrc"
    group = [str(DATA / "Trash")]
    remember = "2" if kconfig_read(CONFIG / "kdeglobals", ["RecentDocuments"], "UseRecent", "true") == "false" else "0"
    return {"firewall": ufw.lower() == "yes", "hasFirewall": bool(ufw), "permissions": perms,
            "lockOn": kconfig_read(lock, ["Daemon"], "Autolock", "true") == "true", "lockAfter": int(kconfig_read(lock, ["Daemon"], "Timeout", "5") or 5),
            "lockOnWake": kconfig_read(lock, ["Daemon"], "LockOnResume", "true") == "true",
            "trashDays": int(kconfig_read(trash, group, "Days", "30") or 30) if kconfig_read(trash, group, "UseTimeLimit", "false") == "true" else 0,
            "remember": remember != "2", "recent": _recent_count(), **_clipboard_state()}


def _clipboard_state() -> dict:
    try:
        import huginn_clipboard
        return {"clipboard": huginn_clipboard.enabled(), "clipboardCount": len(huginn_clipboard.entries()), "hasClipboard": bool(HAVE("wl-paste"))}
    except Exception:                                            # noqa: BLE001
        return {"clipboard": False, "clipboardCount": 0, "hasClipboard": False}


def _plain_kv(path: Path) -> dict:
    try:
        return {k.strip(): v.strip().strip('"') for k, _, v in (l.partition("=") for l in path.read_text().splitlines()) if k and not k.startswith("#")}
    except OSError:
        return {}


def _recent_count() -> int:
    try:
        return (DATA / "recently-used.xbel").read_text(encoding="utf-8", errors="replace").count("<bookmark ")
    except OSError:
        return 0


# ---------------------------------------------------------------------------------------------- printers and scanners
def load_printers() -> dict:
    """The printers CUPS knows (network printers that need no driver appear by themselves) and the scanners SANE
    finds, as Print & Scan shows them."""
    from huginn_extra import PrintScan
    if not HAVE("lpstat"):
        return {"available": False, "printers": [], "scanners": []}
    _, dests, _ = RUN(["lpstat", "-e"], None, 8)
    _, states, _ = RUN(["lpstat", "-p"], None, 8)
    _, default, _ = RUN(["lpstat", "-d"], None, 8)
    printers = PrintScan.read_printers(dests, states, default)
    scanners = []
    if HAVE("scanimage"):
        code, out, _ = RUN(["scanimage", "-L"], None, 20)
        scanners = PrintScan.read_scanners(out) if code == 0 else []
    _, jobs, _ = RUN(["lpstat", "-o"], None, 8)
    return {"available": True, "printers": printers, "scanners": scanners, "jobs": len(PrintScan.read_jobs(jobs))}


# ---------------------------------------------------------------------------------------------- notifications (Huginn's own)
NOTIFY_FILE = CONFIG / "huginn-shell" / "notifications.json"
NOTIFYING_APPS = ["mail", "messages", "calendar", "reminders", "clock", "phone", "feeds", "podcasts", "settings", "store", "backup",
                  "authenticator", "money", "screenshot", "recorder"]


def load_notifications(apps: dict = None) -> dict:
    try:
        saved = json.loads(NOTIFY_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    apps = apps if apps is not None else all_apps()
    rows = []
    per = saved.get("apps") or {}
    names = {"settings": "Software Update"}
    for key in NOTIFYING_APPS:
        a = apps.get(f"huginn-{key}.desktop") or {"id": f"huginn-{key}.desktop", "name": key.title(), "icon": ""}
        mine = per.get(key) or {}
        rows.append({"id": key, "name": names.get(key, a["name"]), "icon": icon_url(a), "allow": mine.get("allow", True),
                     "sound": mine.get("sound", True), "banner": mine.get("banner", True)})
    for a in sorted(apps.values(), key=lambda a: a["name"].lower()):
        key = a["id"][:-len(".desktop")]
        if key.startswith("huginn") or a["nodisplay"] or key not in per:
            continue
        mine = per[key]
        rows.append({"id": key, "name": a["name"], "icon": icon_url(a), "allow": mine.get("allow", True), "sound": mine.get("sound", True), "banner": mine.get("banner", True)})
    return {"dnd": bool(saved.get("dnd")), "focus": bool(saved.get("focus")), "from": saved.get("from", "22:00"), "to": saved.get("to", "07:00"),
            "previews": saved.get("previews", "always"), "sounds": saved.get("sounds", True), "apps": rows}


def save_notifications(change) -> None:
    try:
        saved = json.loads(NOTIFY_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    change(saved)
    import huginn_store
    huginn_store.write_json(NOTIFY_FILE, saved, mode=None, indent=1)


# ---------------------------------------------------------------------------------------------- about
def card_name() -> str:
    """The graphics card's name as Mesa's Vulkan driver gives it ("AMD Radeon RX 9070 XT"), else lspci's."""
    if HAVE("vulkaninfo"):
        try:
            out = subprocess.run(["vulkaninfo", "--summary"], capture_output=True, text=True, timeout=8).stdout
        except (OSError, subprocess.TimeoutExpired):
            out = ""
        names, kinds = re.findall(r"deviceName\s*=\s*(.+)", out), re.findall(r"deviceType\s*=\s*(\S+)", out)
        for name, kind in zip(names, kinds):
            if "DISCRETE" in kind:
                return re.sub(r"\s*\((RADV|LLVM)[^)]*\)\s*$", "", name.strip())
        for name, kind in zip(names, kinds):
            if "CPU" not in kind:
                return re.sub(r"\s*\((RADV|LLVM)[^)]*\)\s*$", "", name.strip())
    if HAVE("lspci"):
        try:
            out = subprocess.run(["lspci", "-mm"], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.TimeoutExpired):
            out = ""
        for line in out.splitlines():
            if '"VGA compatible controller"' in line or '"Display controller"' in line:
                parts = re.findall(r'"([^"]*)"', line)
                if len(parts) >= 3:
                    return f"{parts[1]} {parts[2]}".replace("Advanced Micro Devices, Inc. [AMD/ATI]", "AMD")
    return ""


def load_storage() -> dict:
    """Settings › Storage: the drive, and the apps and games on it with what each takes (huginn_storage.py)."""
    import huginn_storage
    return huginn_storage.load()


def load_controllers() -> dict:
    """Settings › Controllers: the game controllers connected now (huginn_pads.py)."""
    import huginn_pads
    return {"pads": huginn_pads.list_controllers()}


def load_graphics() -> dict:
    """Settings › Graphics: the card (its name, driver, video memory) and, for AMD cards, the performance level.
    Its live readings come from gpuNow(), once a second while the page shows."""
    sys.path.insert(0, str(HERE.parent / "shell"))
    sys.path.insert(0, "/usr/share/huginn-shell")
    import huginn_hwstats
    card = huginn_hwstats.Readings().card()
    mesa = ""
    for f in Path("/usr/share/doc").glob("mesa-vulkan-drivers/changelog.Debian.gz"):
        try:
            import gzip
            mesa = re.search(r"\(([^)]+)\)", gzip.open(f, "rt").readline() or "").group(1).split("-")[0]
        except (OSError, AttributeError):
            mesa = ""
    return {"available": bool(card), "name": card_name(), "driver": card.get("driver", ""), "amd": card.get("vendor") == "0x1002",
            "memTotal": card.get("memTotal"), "level": card.get("level", ""), "mesa": mesa,
            "capWatts": card.get("capWatts"), "capMaxWatts": card.get("capMaxWatts")}


def load_about() -> dict:
    info = _plain_kv(Path("/etc/os-release"))
    mem = ""
    try:
        kb = int(Path("/proc/meminfo").read_text().split()[1])
        mem = f"{round(kb / 1048576)} GB"
    except (OSError, ValueError, IndexError):
        pass
    cpu = ""
    try:
        cpu = next((l.split(":", 1)[1].strip() for l in Path("/proc/cpuinfo").read_text().splitlines() if l.startswith("model name")), "")
    except OSError:
        pass
    gpu = ""
    code, out, _ = RUN(["lspci"]) if HAVE("lspci") else (1, "", "")
    if code == 0:
        gpu = next((re.sub(r"^.*?: ", "", l).split(" (rev")[0] for l in out.splitlines() if re.search(r"VGA|3D controller|Display controller", l)), "")
    disk = shutil.disk_usage(HOME)
    uname = os.uname()
    model = ""
    for f in ("/sys/class/dmi/id/product_name", "/sys/class/dmi/id/product_version"):
        try:
            v = Path(f).read_text().strip()
            if v and v.lower() not in ("to be filled by o.e.m.", "system product name", "default string", "none"):
                model = f"{model} {v}".strip()
        except OSError:
            pass
    def gb(n):
        return f"{n / 1e9:.0f} GB"
    pretty = _plain_kv(Path("/etc/machine-info")).get("PRETTY_HOSTNAME", "") or uname.nodename
    rows = [("Computer", model), ("Processor", re.sub(r"\s+", " ", cpu)), ("Graphics", gpu), ("Memory", mem),
            ("Storage", f"{gb(disk.free)} free of {gb(disk.total)}"), ("System", info.get("PRETTY_NAME", "")), ("Kernel", uname.release)]
    return {"rows": [{"name": k, "value": v} for k, v in rows if v], "used": round(1 - disk.free / disk.total, 3) if disk.total else 0,
            "name": pretty, "hostname": uname.nodename, "canRename": bool(HAVE("hostnamectl"))}


def hostname_of(name: str) -> str:
    """A computer's name as the network sees it: 'Astrid's Desk' -> 'astrids-desk'."""
    import unicodedata
    name = name.translate(str.maketrans({"Ø": "O", "ø": "o", "Æ": "AE", "æ": "ae", "ß": "ss", "Þ": "Th", "þ": "th", "Ð": "D", "ð": "d", "Ł": "L", "ł": "l"}))
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    plain = re.sub(r"['’]", "", plain)
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:63] or "huginn"


# ---------------------------------------------------------------------------------------------- sample values
def demo_state() -> dict:
    nets = [("Raven Nest", 88, "WPA2", True), ("Raven Nest 5G", 74, "WPA3", False), ("Corner Café", 52, "", False),
            ("Library Guest", 40, "WPA2", False), ("DIRECT-4F Printer", 31, "WPA2", False), ("Neighbour's Wi‑Fi", 18, "WPA2", False)]
    networks = [{"ssid": n, "signal": s, "secure": bool(sec), "security": sec, "inUse": u, "saved": u or n == "Library Guest",
                 "bars": 1 + (s >= 30) + (s >= 55) + (s >= 75), "band": "5 GHz" if "5G" in n else "2.4 GHz"} for n, s, sec, u in nets]
    lp = format_preview("en_US")
    return {
        "network": {"available": True, "wifiOn": True, "airplane": False, "hasWifi": True, "wifiDevice": "wlp2s0", "current": "Raven Nest",
                    "networks": networks, "wired": {"device": "enp3s0", "type": "ethernet", "state": "unavailable", "connection": ""},
                    "details": {"wlp2s0": {"mac": "7C:B2:7D:41:0E:9A", "ip": "192.168.1.42", "gateway": "192.168.1.1", "dns": "192.168.1.1", "ip6": "fd00::42"}},
                    "hotspot": False, "vpns": [{"name": "Work VPN", "uuid": "v1", "type": "vpn", "device": "", "active": False, "wireguard": True},
                                               {"name": "Home (OpenVPN)", "uuid": "v2", "type": "vpn", "device": "", "active": False, "wireguard": False}],
                    "saved": [{"name": "Raven Nest", "uuid": "s1", "type": "wifi", "device": "wlp2s0", "active": True, "wireguard": False},
                              {"name": "Library Guest", "uuid": "s2", "type": "wifi", "device": "", "active": False, "wireguard": False}]},
        "bluetooth": {"available": True, "present": True, "powered": True, "discoverable": False, "name": "huginn-desk",
                      "devices": [{"mac": "AC:12:2F:00:11:22", "name": "Studio Headphones", "kind": "headphones", "paired": True, "trusted": True, "connected": True, "battery": 72},
                                  {"mac": "D4:22:CD:33:44:55", "name": "Raven Keyboard", "kind": "keyboard", "paired": True, "trusted": True, "connected": True, "battery": 41},
                                  {"mac": "F0:99:B6:66:77:88", "name": "Travel Mouse", "kind": "mouse", "paired": True, "trusted": True, "connected": False, "battery": -1},
                                  {"mac": "00:1A:7D:99:88:77", "name": "Living Room Speaker", "kind": "speaker", "paired": False, "trusted": False, "connected": False, "battery": -1}],
                      "lhdc": {"state": "none", "canChange": True, "needsRestart": False}},
        "displays": {"available": True, "brightness": 70, "night": {"on": True, "mode": "Automatic", "temp": 4200, "from": "20:00", "to": "06:00",
                                                                   "sunset": "16:28", "sunrise": "06:44", "place": "Oslo"},
                     "monitors": [{"name": "DP-2", "bus": 5, "model": "DELL U2723QE", "label": "DP 2", "brightness": 60}],
                     "screens": [{"name": "eDP-1", "builtIn": True, "enabled": True, "primary": False, "scale": 1.5, "rotation": "normal", "x": 0, "y": 360,
                                  "w": 2880, "h": 1800, "hz": 120, "modeId": "1", "resolution": "2880x1800", "label": "Built-in screen",
                                  "resolutions": [{"id": "2880x1800", "label": "2880 × 1800"}, {"id": "1920x1200", "label": "1920 × 1200"}, {"id": "1440x900", "label": "1440 × 900"}],
                                  "rates": [{"id": "120", "label": "120 Hz"}, {"id": "60", "label": "60 Hz"}], "modes": []},
                                 {"name": "DP-2", "builtIn": False, "enabled": True, "primary": True, "scale": 1.25, "rotation": "normal", "x": 1920, "y": 0,
                                  "w": 3840, "h": 2160, "hz": 60, "modeId": "4", "resolution": "3840x2160", "label": "DP 2",
                                  "resolutions": [{"id": "3840x2160", "label": "3840 × 2160"}, {"id": "2560x1440", "label": "2560 × 1440"}, {"id": "1920x1080", "label": "1920 × 1080"}],
                                  "rates": [{"id": "60", "label": "60 Hz"}, {"id": "30", "label": "30 Hz"}], "modes": [],
                                  "colour": {"available": True, "profile": "file:/home/demo/.local/share/icc/DELL U2723QE 2026-12-03.icc", "name": "DELL U2723QE 2026-12-03",
                                             "calibrated": True, "edid": True, "hardware": True, "bits": 10, "wide": True, "ofSrgb": 135,
                                             "pauseNightLight": True, "judging": False, "label": "DELL U2723QE 2026-12-03"}}],
                     "profiles": [{"id": "file:/home/demo/.local/share/icc/DELL U2723QE 2026-12-03.icc", "label": "DELL U2723QE 2026-12-03", "sub": "~/.local/share/icc"}],
                     "ownCompositor": True, "calibrator": False},
        "sound": {"available": True, "effects": {"alert": "bell", "alertVolume": 0.7, "volumeFeedback": True},
                  "alerts": [{"id": i, "label": l} for i, l in (("bell", "Bell"), ("chime", "Chime"), ("soft", "Soft"), ("knock", "Knock"), ("none", "None"))],
                  "speakers": {"sink": "hp", "index": 3, "channels": [{"pos": "FL", "label": "Front left"}, {"pos": "FR", "label": "Front right"}],
                               "layouts": [], "layout": "", "card": "", "passthrough": None},
                  "upmix": True, "spatial": {"available": True, "on": False, "active": False, "headphones": True, "output": "Studio Headphones"},
                  "outputs": [{"name": "hp", "label": "Studio Headphones", "port": "Bluetooth", "volume": 46, "mute": False, "default": True},
                              {"name": "spk", "label": "Built-in Speakers", "port": "Speakers", "volume": 70, "mute": False, "default": False},
                              {"name": "hdmi", "label": "DP 2 (monitor)", "port": "DisplayPort", "volume": 100, "mute": False, "default": False}],
                  "inputs": [{"name": "mic", "label": "Built-in Microphone", "port": "Internal mic", "volume": 64, "mute": False, "default": True},
                             {"name": "usbmic", "label": "Podcast Mic (USB)", "port": "Microphone", "volume": 80, "mute": False, "default": False}],
                  "apps": [{"index": 1, "app": "Music", "icon": "", "what": "Night Drive", "volume": 80, "mute": False},
                           {"index": 2, "app": "Huginn", "icon": "", "what": "A video", "volume": 55, "mute": False},
                           {"index": 3, "app": "Messages", "icon": "", "what": "Alerts", "volume": 100, "mute": True}]},
        "notifications": {"dnd": False, "focus": True, "from": "22:00", "to": "07:00", "previews": "unlocked", "sounds": True,
                          "apps": [{"id": k, "name": {"settings": "Software Update"}.get(k, k.title()), "icon": "", "allow": k not in ("feeds", "money"),
                                    "sound": k in ("mail", "messages", "phone", "clock", "reminders"), "banner": True} for k in NOTIFYING_APPS]},
        "power": {"battery": {"percent": 78, "state": "discharging", "timeLeft": "5.2 hours", "charging": False, "health": 91, "cycles": 212, "rate": 7.4, "model": "5B10W13930"},
                  "profile": "balanced", "profiles": ["performance", "balanced", "power-saver"],
                  "idle": {"ac": {"screenOff": 600, "sleep": 1800}, "battery": {"screenOff": 300, "sleep": 900}}, "lid": "1", "button": "16"},
        "input": {"pointers": [{"sys": "event7", "name": "Built-in Touchpad", "touchpad": True, "tap": True, "natural": True, "left": False, "speed": 0.2, "dwt": True, "canDwt": True, "canTap": True},
                               {"sys": "event9", "name": "Travel Mouse", "touchpad": False, "tap": False, "natural": False, "left": False, "speed": 0.0, "dwt": False, "canDwt": False, "canTap": False}],
                  "repeat": True, "delay": 450, "rate": 30, "layouts": [{"id": "us", "label": "English (US)"}, {"id": "de", "label": "German"}],
                  "caps": "caps:ctrl_modifier", "compose": True, "capsChoices": [{"id": i, "label": n} for i, n in CAPS]},
        "time": {"zone": "America/New_York", "zoneLabel": "New York (America)", "ntp": True, "synced": True, "canNtp": True, "available": True,
                 "localRtc": True, "windows": True},
        "language": {"language": "en_US", "languageLabel": locale_label("en_US"), "formats": "en_US", "formatsLabel": locale_label("en_US"), "preview": lp,
                     "choices": [{"id": c, "label": locale_label(c), "installed": c in ("en_US", "de_DE", "en_GB")} for c in LANGUAGES[:14]]},
        "users": {"available": True, "me": {"uid": 1000, "name": "astrid", "full": "Astrid Berg", "admin": True, "picture": "", "path": "/u/1000"},
                  "others": [{"uid": 1001, "name": "sam", "full": "Sam", "admin": False, "picture": "", "path": "/u/1001", "locked": False},
                             {"uid": 1002, "name": "kids", "full": "Kids", "admin": False, "picture": "", "path": "/u/1002", "locked": False}]},
        "defaults": {"categories": [{"id": k, "label": l, "glyph": g, "current": f"huginn-{a}.desktop", "currentName": n, "currentIcon": "",
                                     "choices": [{"id": f"huginn-{a}.desktop", "name": n, "icon": ""}] + ([{"id": "org.mozilla.firefox.desktop", "name": "Firefox", "icon": ""}] if k == "browser" else [])}
                                    for (k, l, g, _), (a, n) in zip(CATEGORIES, [("", "Huginn"), ("mail", "Mail"), ("calendar", "Calendar"), ("photos", "Photos"), ("music", "Music"),
                                                                                  ("video", "Media Player"), ("documents", "Documents"), ("code", "Forge"), ("files", "Files"), ("terminal", "Terminal")])],
                     "startup": [{"file": "/a/huginn-mail.desktop", "name": "Mail (watch the inbox)", "on": True, "icon": ""},
                                 {"file": "/a/syncthing.desktop", "name": "Syncthing", "on": False, "icon": ""}],
                     "addable": [{"id": "huginn-notes.desktop", "name": "Notes", "icon": ""}, {"id": "huginn-music.desktop", "name": "Music", "icon": ""}]},
        "privacy": {"firewall": True, "hasFirewall": True, "lockOn": True, "lockAfter": 5, "lockOnWake": True, "trashDays": 30, "remember": True, "recent": 128,
                    "permissions": [{"table": "devices", "object": "camera", "app": "us.zoom.Zoom", "appName": "Zoom", "what": "Camera", "allow": True},
                                    {"table": "devices", "object": "microphone", "app": "us.zoom.Zoom", "appName": "Zoom", "what": "Microphone", "allow": True},
                                    {"table": "location", "object": "location", "app": "org.gnome.Maps", "appName": "Maps", "what": "Location", "allow": False},
                                    {"table": "background", "object": "background", "app": "com.discordapp.Discord", "appName": "Discord", "what": "Running in the background", "allow": True}]},
        "a11y": {"reader": False, "hasReader": True, "zoom": True, "zoomStep": 1.2, "zoomFollow": "0", "filter": "", "filterStrength": 1.0,
                 "filters": [{"id": i, "label": l} for i, l in FILTERS], "cursor": 24, "sticky": False, "stickyLock": True, "slow": False,
                 "slowDelay": 300, "bounce": False, "bounceDelay": 500, "mouseKeys": False, "flash": False, "osk": False, "hasOsk": True, "animations": True},
        "look": {"loginRealm": "own", "canChange": True, "sun": {"sunrise": "07:42", "sunset": "16:05", "place": "Oslo"}},
        "signin": {"widgets": [{"kind": "today", "size": "wide", "before": False}, {"kind": "weather", "size": "small", "before": True},
                               {"kind": "pc", "size": "small", "before": True}, {"kind": "music", "size": "wide", "before": False}],
                   "catalog": [{"id": "today", "label": "Today", "sub": "Your next events, from Calendar", "sizes": ["small", "wide", "tall"], "size": "wide", "before": False},
                               {"id": "weather", "label": "Weather", "sub": "Your first place in Weather", "sizes": ["small", "wide"], "size": "small", "before": True},
                               {"id": "pc", "label": "This PC", "sub": "Updates, finished downloads and the battery", "sizes": ["small", "wide"], "size": "small", "before": True},
                               {"id": "music", "label": "Now Playing", "sub": "What last played", "sizes": ["small", "wide"], "size": "wide", "before": False},
                               {"id": "app:huginn.code.build", "label": "Forge · Last Build", "sub": "From Forge · Passed or failed, which project, and when",
                                "sizes": ["small", "wide"], "size": "small", "before": False, "app": True},
                               {"id": "app:huginn.tempo.song", "label": "Tempo · Current Song", "sub": "From Tempo · The song you were last working on",
                                "sizes": ["small", "wide"], "size": "wide", "before": False, "app": True}],
                   "preview": {"today": {"events": [{"title": "Stand-up", "date": "2026-11-27", "time": "10:30"}, {"title": "Build review", "date": "2026-11-27", "time": "13:00"}]},
                               "weather": {"place": "Reykjavík", "temp": "4°", "words": "Clear", "high": "9°"}, "pc": {"downloads": 3, "update": "Updated today"},
                               "music": {"title": "Northern Line", "sub": "Vega Hall"}},
                   "most": 6, "realm": "own", "canChangeRealm": True,
                   "options": {"greet": False, "clock": "centre", "wake": True}, "people": "all", "light": False,
                   "me": "Astrid", "others": ["Leif", "Guest"], "still": False},
        "printers": {"available": True, "jobs": 0, "printers": [{"name": "Office_LaserJet", "label": "Office LaserJet", "state": "Ready", "ok": True, "default": True},
                                                                {"name": "Canon_TS3300", "label": "Canon TS3300", "state": "Paused", "ok": False, "default": False}],
                     "scanners": [{"id": "airscan:e0:Canon TS3300", "name": "Canon TS3300 flatbed"}]},
        "graphics": {"available": True, "name": "AMD Radeon RX 9070 XT", "driver": "amdgpu", "amd": True, "memTotal": 15.9, "level": "auto", "mesa": "26.0.8",
                     "capWatts": 304, "capMaxWatts": 334},
        "storage": {"disk": {"total": 1000204886016, "used": 412316860416, "free": 587888025600}, "flatpak": True, "shared": 3221225472,
                    "apps": [{"id": "com.valvesoftware.Steam", "name": "Steam", "size": 1288490188, "data": 2147483648, "where": "system", "icon": "image://sysicon/com.valvesoftware.Steam"},
                             {"id": "org.kde.krita", "name": "Krita", "size": 943718400, "data": 52428800, "where": "system", "icon": "image://sysicon/org.kde.krita"},
                             {"id": "com.discordapp.Discord", "name": "Discord", "size": 377487360, "data": 419430400, "where": "user", "icon": "image://sysicon/com.discordapp.Discord"},
                             {"id": "org.videolan.VLC", "name": "VLC", "size": 104857600, "data": 1048576, "where": "system", "icon": "image://sysicon/org.videolan.VLC"}],
                    "games": [{"appid": "1091500", "name": "Cyberpunk 2077", "size": 70866960384, "library": ""},
                              {"appid": "1145360", "name": "Hades", "size": 15569256448, "library": ""}]},
        "controllers": {"pads": [{"id": "event21", "name": "DualSense Wireless Controller", "kind": "sony", "conn": "Bluetooth", "battery": 70,
                                  "charging": False, "path": "/dev/input/event21"},
                                 {"id": "event24", "name": "Xbox Wireless Controller", "kind": "xbox", "conn": "USB", "battery": -1, "charging": False,
                                  "path": "/dev/input/event24"}]},
        "about": {"name": "Astrid's Desk", "hostname": "astrids-desk", "canRename": True,
                  "rows": [{"name": "Computer", "value": "Framework Laptop 13"},
                           {"name": "Processor", "value": "AMD Ryzen 7 7840U"}, {"name": "Graphics", "value": "Radeon 780M"},
                           {"name": "Memory", "value": "32 GB"}, {"name": "Storage", "value": "612 GB free of 1 TB"},
                           {"name": "System", "value": "Sunna OS 0.1 (Ubuntu 26.04 LTS)"}, {"name": "Kernel", "value": "6.17.0-8-generic"}], "used": 0.39},
    }


# ---------------------------------------------------------------------------------------------- the sign-in screen's look
LOGIN_CONF = Path("/etc/huginn/signin.conf.d")
LOGIN_LOOK = "/usr/libexec/huginn-login-look"            # writes signin.conf.d/10-look.conf as root (through Huginn's password prompt)


def login_look() -> dict:
    """How the sign-in screen looks for everyone ([Look] in the sign-in service's files, later files win):
    {realm (own: each person's own wallpaper, or one realm for everyone), people (all | last | none), light (by day)}. (huginn_signind.look reads the same.)"""
    found = {"realm": "own", "people": "all", "light": "false"}
    keys = {"Realm": "realm", "People": "people", "LightByDay": "light"}
    for f in [LOGIN_CONF.parent / "signin.conf"] + sorted(LOGIN_CONF.glob("*.conf")):
        try:
            text = f.read_text(encoding="utf-8")
        except OSError:
            continue
        for section in re.findall(r"^\[Look\]\s*$(.*?)(?=^\[|\Z)", text, re.M | re.S):
            for key, value in re.findall(r"^\s*(Realm|People|LightByDay)\s*=\s*(\w+)\s*$", section, re.M):
                found[keys[key]] = value.lower()
    return {"realm": found["realm"] if found["realm"] in ("own", "aurora", "bifrost", "muspelheim", "niflheim") else "own",
            "people": found["people"] if found["people"] in ("all", "last", "none") else "all", "light": found["light"] == "true"}


def login_realm() -> str:
    """Which realm the sign-in screen wears."""
    return login_look()["realm"]


def load_signin() -> dict:
    """Settings › Sign-In Screen: your widgets there (huginn_signin_widgets.py), what each would show now, and the realm."""
    import huginn_signin_widgets as sw
    home = Path.home()
    widgets = sw.read_layout(home)
    try:
        snap = json.loads(sw.snapshot_path(home).read_text(encoding="utf-8")).get("data", {})
    except (OSError, ValueError, AttributeError):
        snap = {}
    # (read here in the background: Calendar's events and what last played come from what the desktop last kept)
    preview = sw.collect(home, [w["kind"] for w in widgets if w["kind"] not in ("music", "today")])       # (apps' widgets: their own files)
    for kind in ("music", "today"):
        if isinstance(snap, dict) and isinstance(snap.get(kind), dict):
            preview[kind] = snap[kind]
    if "pc" in preview:
        preview["pc"].update(sw.system_status())
    catalog = [{"id": k, "label": v["name"], "sub": v["about"], "sizes": v["sizes"], "size": v["size"], "before": v["before"]} for k, v in sw.CATALOG.items()]
    # and the ones apps bring (/usr/share/huginn/signin-widgets, ~/.local/share/huginn/signin-widgets)
    for wid, m in sw.app_widgets(home).items():
        catalog.append({"id": "app:" + wid, "label": sw.display_name(m), "sub": (("From " + m["app"] + " · ") if m["app"] else "From an app · ") + (m["about"] or m["template"]),
                        "sizes": m["sizes"], "size": m["size"], "before": m["before"], "app": True})
    look = login_look()
    # who else can sign in (first names, for "Show other people"), and your own first name for the greeting
    try:
        import huginn_signind
        import pwd
        me = pwd.getpwuid(os.getuid()).pw_name
        everyone = huginn_signind.people()
    except Exception:                                            # noqa: BLE001
        me, everyone = "", []
    first = lambda full: (full.split() or [""])[0]  # noqa: E731
    mine = [p for p in everyone if p["name"] == me]
    try:
        still = str(json.loads((CONFIG / "huginn-shell/settings.json").read_text(encoding="utf-8")).get("reduceMotion", "")).lower() == "true"
    except (OSError, ValueError, AttributeError):
        still = False
    return {"widgets": widgets, "catalog": catalog, "preview": preview, "most": sw.MOST, "realm": look["realm"],
            "canChangeRealm": os.access(LOGIN_LOOK, os.X_OK) and bool(HAVE("pkexec")),
            "options": sw.read_options(home), "people": look["people"], "light": look["light"],
            "me": first(mine[0]["full"]) if mine else "", "others": [first(p["full"]) for p in everyone if p["name"] != me][:4], "still": still}


def pointer_choice(theme: str) -> str:
    """What Settings shows as chosen: any realm's Huginn pointers are "Huginn", any realm's plain ones "Huginn-Plain"."""
    if theme.startswith("Huginn"):
        return "Huginn-Plain" if theme.endswith("-Plain") else "Huginn"
    return theme


def load_look() -> dict:
    """Which realm the sign-in screen wears, the icon and pointer themes, the live wallpapers."""
    realm = login_realm()
    import huginn_looks as hl
    pointers = hl.list_pointer_themes()
    for p in pointers:
        try:
            p["previews"] = hl.pointer_previews(p)
        except Exception:                                        # noqa: BLE001  (a theme that can't be read: no pictures)
            p["previews"] = []
    apps = all_apps()
    changed = []
    for row in hl.changed_app_icons():
        a = apps.get(row["id"]) or {"id": row["id"], "name": row["id"][:-len(".desktop")], "icon": row["icon"], "ownIcon": True}
        changed.append({"id": row["id"], "name": a["name"], "icon": "file://" + row["icon"] if row["icon"].startswith("/") else icon_url(a)})
    try:
        size = int(kconfig_read(CONFIG / "kcminputrc", ["Mouse"], "cursorSize", "24") or 24)
    except ValueError:
        size = 24
    return {"loginRealm": realm, "canChange": os.access(LOGIN_LOOK, os.X_OK) and bool(HAVE("pkexec")),
            "iconThemes": hl.list_icon_themes(), "iconTheme": current_icon_theme(),
            "pointerThemes": pointers, "pointerTheme": pointer_choice(kconfig_read(CONFIG / "kcminputrc", ["Mouse"], "cursorTheme", "") or "Huginn"),
            "pointerSize": size, "live": hl.list_live(), "appIcons": sorted(changed, key=lambda a: a["name"].lower()), "sun": sun_here()}


def sun_here() -> dict:
    """Today's sunrise and sunset where the time zone's city is, for Appearance › Follow the sun (as night light)."""
    out = {"sunrise": "", "sunset": "", "place": ""}
    try:
        import huginn_sun
        sun = huginn_sun.today()
        if sun:
            out["sunrise"], out["sunset"] = huginn_sun.hhmm(sun[0]), huginn_sun.hhmm(sun[1])
        out["place"] = huginn_sun.local_zone().rsplit("/", 1)[-1].replace("_", " ")
    except Exception:                                            # noqa: BLE001
        pass
    return out


def current_icon_theme() -> str:
    """The icon theme in use: yours (kdeglobals), else the system's (Huginn's)."""
    return (kconfig_read(CONFIG / "kdeglobals", ["Icons"], "Theme", "") or kconfig_read(Path("/etc/xdg/kdeglobals"), ["Icons"], "Theme", "")
            or "Huginn")


# ---------------------------------------------------------------------------------------------- the backend Settings talks to
PAGES = ("network", "bluetooth", "displays", "sound", "notifications", "power", "input", "keys", "time", "language", "users", "defaults", "privacy", "about", "a11y", "look",
         "printers", "graphics", "controllers", "storage", "signin")


class SystemSettings(QObject):
    """Settings' pages: each loads in the background when it's opened, and again after anything on it changes."""
    changed = Signal()
    said = Signal(str, bool)
    _back = Signal(str, object)

    def __init__(self, demo: bool = False, shell_settings=None):
        super().__init__()
        self._demo, self._shell = demo, shell_settings
        self._state = demo_state() if demo else {}
        self._busy = set()
        self._zones = None
        self._apps = None
        self._report = {}
        self._wallpaper_request = 0
        self._back.connect(self._take)

    def _page(name, sig):                                       # noqa: N805  (a helper for the class body)
        return Property("QVariantMap", lambda self: self._state.get(name, {}), notify=sig)

    network, bluetooth, displays, sound = _page("network", changed), _page("bluetooth", changed), _page("displays", changed), _page("sound", changed)
    notifications, power, input, time = _page("notifications", changed), _page("power", changed), _page("input", changed), _page("time", changed)
    language, users, defaults, privacy, about = _page("language", changed), _page("users", changed), _page("defaults", changed), _page("privacy", changed), _page("about", changed)
    a11y, look, keys, printers = _page("a11y", changed), _page("look", changed), _page("keys", changed), _page("printers", changed)
    graphics, controllers, storage = _page("graphics", changed), _page("controllers", changed), _page("storage", changed)
    signin = _page("signin", changed)
    del _page
    busy = Property("QVariantList", lambda self: sorted(self._busy), notify=changed)
    reportChanged = Signal()
    report = Property("QVariantMap", lambda self: self._report, notify=reportChanged)
    demo = Property(bool, lambda self: self._demo, constant=True)

    # -------------------------------------------------------------- loading
    def _known_apps(self) -> dict:
        if self._apps is None:
            self._apps = all_apps()
        return self._apps

    def _loader(self, page: str, **kw):
        return {"network": load_network, "bluetooth": lambda: load_bluetooth(kw.get("scan", False)), "displays": load_displays,
                "sound": load_sound, "notifications": lambda: load_notifications(self._known_apps()), "power": load_power,
                "input": load_input, "time": load_time, "language": load_language, "users": load_users,
                "defaults": lambda: load_defaults(self._known_apps()), "privacy": lambda: load_privacy(self._known_apps()), "about": load_about,
                "a11y": load_a11y, "look": load_look, "keys": lambda: load_keys(self._known_apps()), "printers": load_printers,
                "graphics": load_graphics, "controllers": load_controllers, "storage": load_storage, "signin": load_signin}[page]

    @Slot(str)
    def load(self, page: str) -> None:
        self._load(page)

    def _load(self, page: str, **kw) -> None:
        if self._demo and page == "keys" and "keys" not in self._state:     # the preview: Huginn's shortcuts as they come
            self._state["keys"] = dict(load_keys({}), own=[{"keys": "Super+G", "run": "steam", "name": "Steam", "icon": ""}])
            for row in self._state["keys"]["items"]:
                row["keys"], row["changed"] = row["default"], False
            self.changed.emit()
        if self._demo or page not in PAGES or page in self._busy:
            return
        self._busy.add(page)
        self.changed.emit()
        loader = self._loader(page, **kw)

        def work():
            try:
                data = loader()
            except Exception as err:                             # noqa: BLE001  (a page should never take the app down)
                data = {"error": f"Couldn't read these settings: {err}"}
            self._back.emit(page, data)
        threading.Thread(target=work, daemon=True).start()

    @Slot(str, object)
    def _take(self, page: str, data) -> None:
        if page == "!wallpaper":
            request, dest, older, problem = data
            if request != self._wallpaper_request:
                if dest:
                    threading.Thread(target=self._discard_wallpapers, args=((dest,),), name="wallpaper cleanup").start()
                return
            if problem:
                self.said.emit(problem, True)
                return
            self._shell.set("wallpaper", str(dest))
            queued = getattr(self._shell, "_later", None)
            if queued is not None:
                threading.Thread(target=self._discard_wallpapers, args=(older, queued), name="wallpaper cleanup").start()
            return
        if page == "!said":
            self.said.emit(data[0], data[1])
            return
        if page == "!apps":
            self._apps = None
            return
        if page == "!report":
            self._report = data
            self.reportChanged.emit()
            return
        if page == "!lhdc":                                      # Bluetooth › LHDC, followed while it builds
            self._state.setdefault("bluetooth", {})["lhdc"] = data
            self.changed.emit()
            return
        if page == "!live":                                      # a live wallpaper saved or added
            if data.get("use"):
                self.useLiveWallpaper(data["id"])
            if data.get("said"):
                self.said.emit(f"“{data.get('name', '')}” is saved.", False)
            self._load("look")
            return
        self._busy.discard(page)
        if isinstance(data, dict):
            self._state[page] = data
        self.changed.emit()

    def _act(self, page: str, fn, ok: str = "", reload: bool = True, demo_change=None) -> None:
        """Make a change in the background; say what happened; read the page again so it shows the truth."""
        if self._demo:
            if demo_change:
                demo_change(self._state.setdefault(page, {}))
                self.changed.emit()
            if ok:
                self.said.emit(ok, False)
            return

        def work():
            try:
                note = fn()
                if note or ok:
                    self._back.emit("!said", (note or ok, False))
            except Failed as err:
                self._back.emit("!said", (str(err), True))
            except Exception as err:                             # noqa: BLE001
                self._back.emit("!said", (f"That didn't work: {err}", True))
            if reload:
                self._busy.discard(page)
                try:
                    self._back.emit(page, self._loader(page)())
                except Exception:                                # noqa: BLE001
                    pass
        threading.Thread(target=work, daemon=True).start()

    # -------------------------------------------------------------- a problem report (About)
    @Slot()
    def makeReport(self) -> None:
        """Logs, hardware and crashes in one .zip in Documents (huginn_report.py), with names and addresses left out."""
        if self._report.get("busy"):
            return
        self._report = {"busy": True, "step": "Starting", "path": "", "error": ""}
        self.reportChanged.emit()
        if self._demo:
            self._report = {"busy": False, "step": "", "path": str(Path.home() / "Documents" / "Sunna OS report.zip"), "error": ""}
            self.reportChanged.emit()
            return

        def work():
            import huginn_report
            try:
                path = huginn_report.make(say=lambda step: self._back.emit("!report", {"busy": True, "step": step, "path": "", "error": ""}))
                self._back.emit("!report", {"busy": False, "step": "", "path": str(path), "error": ""})
            except Exception as err:                             # noqa: BLE001
                self._back.emit("!report", {"busy": False, "step": "", "path": "", "error": f"The report couldn't be made: {err}"})
        threading.Thread(target=work, daemon=True).start()

    @Slot(str)
    def revealFile(self, path: str) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))

    # -------------------------------------------------------------- the sign-in screen
    @Slot(str)
    def setSigninWidgets(self, rows: str) -> None:
        """Your widgets on the sign-in screen, in order: [{kind, size, before}] as JSON. Yours alone (in your own
        folder), so no password is asked; the sign-in screen shows them from its next start."""
        try:
            want = json.loads(rows)
        except ValueError:
            return
        import huginn_signin_widgets as sw

        def demo(st):
            st["widgets"] = sw.clean_layout({"widgets": want})
        self._act("signin", lambda: sw.write_layout(Path.home(), want, sw.app_widgets(Path.home())) and "", demo_change=demo)

    @Slot(str, str)
    def setSigninOption(self, key: str, value: str) -> None:
        """One of your own ways for the sign-in screen (greet by name, where the time sits, the wake): yours, so no
        password is asked."""
        import huginn_signin_widgets as sw
        changes = {"greet": {"greet": value == "true"}, "wake": {"wake": value == "true"},
                   "clock": {"clock": value if value in ("centre", "left") else "centre"}}.get(key)
        if changes is None:
            return

        def demo(st):
            st["options"] = sw.clean_options(dict(st.get("options") or {}) | changes)
        self._act("signin", lambda: sw.write_options(Path.home(), **changes) and "", demo_change=demo)

    @Slot(str, str)
    def setSigninShared(self, key: str, value: str) -> None:
        """Something about the sign-in screen that's everyone's (who the dock shows, light by day): as an administrator."""
        if (key, value) not in {("people", "all"), ("people", "last"), ("people", "none"), ("day", "on"), ("day", "off")}:
            return
        said = {"people": {"all": "The sign-in screen shows everyone.", "last": "The sign-in screen shows only whoever signed in last.",
                           "none": "The sign-in screen asks for a name."}, "day": {"on": "The sign-in screen is light by day.",
                                                                                   "off": "The sign-in screen stays dark."}}[key][value]

        def demo(st):
            st.update({"people": value} if key == "people" else {"light": value == "on"})
        self._act("signin", lambda: must(["pkexec", LOGIN_LOOK, key, value], None, 130, "Changing the sign-in screen") and "",
                  ok=said, demo_change=demo)

    @Slot(str)
    def setSigninRealm(self, realm: str) -> None:
        if realm not in ("own", "aurora", "bifrost", "muspelheim", "niflheim"):
            return
        said = "The sign-in screen now wears each person's own wallpaper." if realm == "own" else f"The sign-in screen now wears {realm.capitalize().replace('Bifrost', 'Bifröst')}."
        self._act("signin", lambda: must(["pkexec", LOGIN_LOOK, "realm", realm], None, 130, "Changing the sign-in screen") and "",
                  ok=said, demo_change=lambda st: st.update(realm=realm))

    @Slot(str)
    def setLoginRealm(self, realm: str) -> None:
        if realm not in ("own", "aurora", "bifrost", "muspelheim", "niflheim"):
            return
        said = "The sign-in screen now wears each person's own wallpaper." if realm == "own" else f"The sign-in screen now wears {realm.capitalize().replace('Bifrost', 'Bifröst')}."
        self._act("look", lambda: must(["pkexec", LOGIN_LOOK, "realm", realm], None, 130, "Changing the sign-in screen") and "",
                  ok=said, demo_change=lambda st: st.update(loginRealm=realm))

    # -------------------------------------------------------------- Wi-Fi and network
    @Slot(bool)
    def setWifi(self, on: bool) -> None:
        self._act("network", lambda: must(["nmcli", "radio", "wifi", "on" if on else "off"], what="Turning Wi‑Fi " + ("on" if on else "off")) and "",
                  demo_change=lambda s: s.update(wifiOn=on))

    @Slot(bool)
    def setAirplane(self, on: bool) -> None:
        self._act("network", lambda: must(["rfkill", "block" if on else "unblock", "all"], what="Airplane mode") and "",
                  ok="Airplane mode is on: Wi‑Fi and Bluetooth are off." if on else "", demo_change=lambda s: s.update(airplane=on, wifiOn=not on))

    @Slot()
    def scanWifi(self) -> None:
        self._load("network")

    @Slot(str, str)
    def joinWifi(self, ssid: str, password: str) -> None:
        if not ssid or ssid.startswith("-") or len(ssid.encode()) > 32 or "\0" in ssid:
            # (a name starting with "-" was read by nmcli as an option of its own)
            self.said.emit("That isn't a Wi-Fi network's name.", True)
            return

        def work():
            argv = ["nmcli"] + (["--ask"] if password else []) + ["device", "wifi", "connect", ssid]
            code, out, err = RUN(argv, (password + "\n") if password else None, 60)
            if code != 0:
                text = ANSI.sub("", err or out)
                if "Secrets were required" in text or "802-1x" in text or "password" in text.lower():
                    raise Failed(f"Couldn't join “{ssid}”: the password wasn't right.")
                raise Failed(f"Couldn't join “{ssid}”: {text.strip().splitlines()[-1] if text.strip() else 'no reason given'}")
            return f"Joined “{ssid}”."
        self._act("network", work, demo_change=lambda s: [n.update(inUse=n["ssid"] == ssid, saved=n["saved"] or n["ssid"] == ssid) for n in s["networks"]] and s.update(current=ssid))

    @Slot(str)
    def joinSaved(self, name: str) -> None:
        self._act("network", lambda: must(["nmcli", "connection", "up", "id", name], None, 60, f"Joining “{name}”") and f"Joined “{name}”.")

    @Slot(str)
    def forget(self, uuid: str) -> None:
        self._act("network", lambda: must(["nmcli", "connection", "delete", "uuid", uuid], what="Forgetting it") and "Forgotten: it won't join by itself any more.",
                  demo_change=lambda s: s.update(saved=[c for c in s["saved"] if c["uuid"] != uuid]))

    @Slot(str)
    def forgetNetwork(self, ssid: str) -> None:
        self._act("network", lambda: must(["nmcli", "connection", "delete", "id", ssid], what="Forgetting it") and f"Forgot “{ssid}”.",
                  demo_change=lambda s: [n.update(saved=False, inUse=False) for n in s["networks"] if n["ssid"] == ssid])

    @Slot(str)
    def disconnect(self, device: str) -> None:
        self._act("network", lambda: must(["nmcli", "device", "disconnect", device], what="Disconnecting") and "",
                  demo_change=lambda s: [n.update(inUse=False) for n in s["networks"]] and s.update(current=""))

    @Slot(str, bool)
    def setVpn(self, uuid: str, on: bool) -> None:
        self._act("network", lambda: must(["nmcli", "connection", "up" if on else "down", "uuid", uuid], None, 60, "The VPN") and ("VPN connected." if on else "VPN disconnected."),
                  demo_change=lambda s: [v.update(active=on if v["uuid"] == uuid else v["active"]) for v in s["vpns"]])

    @Slot(str)
    def importVpn(self, path: str) -> None:
        path = path.replace("file://", "")
        kind = "wireguard" if path.endswith(".conf") and "[Peer]" in _peek(path) else "openvpn"
        self._act("network", lambda: must(["nmcli", "connection", "import", "type", kind, "file", path], what="Adding the VPN") and "The VPN was added. Switch it on below.")

    @Slot(bool)
    def setHotspot(self, on: bool) -> None:
        if not on:
            self._act("network", lambda: must(["nmcli", "connection", "down", "id", "Huginn Hotspot"], what="Stopping the hotspot") and "", demo_change=lambda s: s.update(hotspot=False))
            return
        import secrets
        # three groups of four from 31 letters and digits that can't be mistaken for one another: about 60 bits (two
        # words from ten and a number were 9,000 tries, quickly found by anyone in range)
        letters = "abcdefghjkmnpqrstuvwxyz23456789"
        word = "-".join("".join(secrets.choice(letters) for _ in range(4)) for _ in range(3))
        self._act("network", lambda: must(["nmcli", "device", "wifi", "hotspot", "con-name", "Huginn Hotspot", "ssid", f"{os.uname().nodename} hotspot", "password", word], None, 30, "Starting the hotspot")
                  and f"Hotspot on: “{os.uname().nodename} hotspot”, password {word}.", demo_change=lambda s: s.update(hotspot=True))

    # -------------------------------------------------------------- Bluetooth
    @Slot(bool)
    def setBluetooth(self, on: bool) -> None:
        self._act("bluetooth", lambda: (RUN(["rfkill", "unblock", "bluetooth"]) if on else None, must(["bluetoothctl", "power", "on" if on else "off"], what="Bluetooth"))[1] and "",
                  demo_change=lambda s: s.update(powered=on))

    @Slot()
    def scanBluetooth(self) -> None:
        if self._demo:
            self.said.emit("Looking for devices nearby…", False)
            return
        self._load("bluetooth", scan=True)

    @Slot(bool)
    def setDiscoverable(self, on: bool) -> None:
        self._act("bluetooth", lambda: must(["bluetoothctl", "discoverable", "on" if on else "off"], what="Being visible") and "", demo_change=lambda s: s.update(discoverable=on))

    @Slot(str)
    def pair(self, mac: str) -> None:
        if not MAC.fullmatch(mac or ""):
            return                                          # (straight to bluetoothctl otherwise: only an address goes)
        def work():
            must(["bluetoothctl", "pair", mac], None, 60, "Pairing")
            RUN(["bluetoothctl", "trust", mac])                    # (trusted: it reconnects by itself, as GNOME's does)
            must(["bluetoothctl", "connect", mac], None, 30, "Connecting")
            return "Paired and connected. It connects by itself from now on; Forget it to stop that."
        self._act("bluetooth", work, demo_change=lambda s: [d.update(paired=True, trusted=True, connected=True) for d in s["devices"] if d["mac"] == mac])

    @Slot(str, bool)
    def setConnected(self, mac: str, on: bool) -> None:
        if not MAC.fullmatch(mac or ""):
            return                                          # (straight to bluetoothctl otherwise: only an address goes)
        self._act("bluetooth", lambda: must(["bluetoothctl", "connect" if on else "disconnect", mac], None, 30, "Connecting" if on else "Disconnecting") and "",
                  demo_change=lambda s: [d.update(connected=on) for d in s["devices"] if d["mac"] == mac])

    @Slot(str)
    def unpair(self, mac: str) -> None:
        if not MAC.fullmatch(mac or ""):
            return                                          # (straight to bluetoothctl otherwise: only an address goes)
        self._act("bluetooth", lambda: must(["bluetoothctl", "remove", mac], what="Forgetting the device") and "Forgotten.",
                  demo_change=lambda s: s.update(devices=[d for d in s["devices"] if d["mac"] != mac]))

    @Slot()
    def addLhdc(self) -> None:
        """Build LHDC here (huginn-lhdc, as a background job: Settings can close)."""
        self._act("bluetooth", lambda: must(["pkexec", SYSTEM_HELPER, "lhdc", "add"], None, 130, "Starting LHDC's build") and "",
                  ok="Building LHDC in the background. It takes a few minutes, and carries on if Settings is closed.",
                  demo_change=lambda s: s.update(lhdc=dict(s.get("lhdc") or {}, state="ready", when=int(time.time()), source="Google's Android source",
                                                           needsRestart=True, outdated=False)))

    @Slot()
    def removeLhdc(self) -> None:
        self._act("bluetooth", lambda: must(["pkexec", SYSTEM_HELPER, "lhdc", "remove"], None, 130, "Taking LHDC out") and "",
                  ok="Taking LHDC out and putting Ubuntu's Bluetooth plugin back.",
                  demo_change=lambda s: s.update(lhdc=dict(s.get("lhdc") or {}, state="none", when=0, needsRestart=False)))

    @Slot()
    def refreshLhdc(self) -> None:
        if self._demo:
            return
        threading.Thread(target=lambda: self._back.emit("!lhdc", load_lhdc()), daemon=True).start()

    @Slot()
    def restartSound(self) -> None:
        """So a new Bluetooth plugin is used: PipeWire and WirePlumber start again (a second of silence)."""
        self._act("bluetooth", lambda: must(["systemctl", "--user", "restart", "pipewire.service", "pipewire-pulse.service", "wireplumber.service"],
                                            None, 60, "Restarting sound") and "",
                  ok="Sound restarted. If your headphones don't come back by themselves, connect them again.",
                  demo_change=lambda s: s.update(lhdc=dict(s.get("lhdc") or {}, needsRestart=False)))

    # -------------------------------------------------------------- displays
    def _screen(self, name: str) -> dict:
        return next((s for s in self._state.get("displays", {}).get("screens", []) if s["name"] == name), {})

    def _kscreen(self, *changes, what="The display") -> str:
        if own_compositor("Displays"):                  # Huginn's own compositor: the same changes over the bus
            for change in changes:
                _, name, rest = change.split(".", 2)
                why = own_compositor("ConfigureDisplay", (name, rest), "(ss)")
                if why:
                    raise Failed(why)
            return ""
        must(["kscreen-doctor", *changes], None, 30, what)
        return ""

    @Slot(str, str)
    def setResolution(self, name: str, size: str) -> None:
        if not re.fullmatch(r"\d{2,5}x\d{2,5}", size or ""):       # "1920x1080", as the list gives it
            return
        w, h = (int(x) for x in size.split("x"))
        mode = best_mode(self._screen(name).get("modes", []), w, h)
        self._act("displays", lambda: self._kscreen(f"output.{name}.mode.{mode or size}", what="Changing the resolution"),
                  demo_change=lambda s: [x.update(resolution=size, w=w, h=h) for x in s["screens"] if x["name"] == name])

    @Slot(str, str)
    def setRate(self, name: str, hz: str) -> None:
        scr = self._screen(name)
        try:
            if not 1 <= float(hz) <= 1000:
                return
        except (TypeError, ValueError):
            return
        mode = best_mode(scr.get("modes", []), scr.get("w", 0), scr.get("h", 0), float(hz))
        self._act("displays", lambda: self._kscreen(f"output.{name}.mode.{mode}", what="Changing the refresh rate"),
                  demo_change=lambda s: [x.update(hz=float(hz)) for x in s["screens"] if x["name"] == name])

    @Slot(str, float)
    def setScale(self, name: str, scale: float) -> None:
        self._act("displays", lambda: self._kscreen(f"output.{name}.scale.{scale:g}", what="Changing the size of things"),
                  demo_change=lambda s: [x.update(scale=scale) for x in s["screens"] if x["name"] == name])

    @Slot(str, str)
    def setRotation(self, name: str, rotation: str) -> None:
        self._act("displays", lambda: self._kscreen(f"output.{name}.rotation.{rotation}", what="Turning the picture"),
                  demo_change=lambda s: [x.update(rotation=rotation) for x in s["screens"] if x["name"] == name])

    @Slot(str, bool)
    def setHdr(self, name: str, on: bool) -> None:
        self._act("displays", lambda: self._kscreen(f"output.{name}.hdr.{'enable' if on else 'disable'}", what="Turning HDR " + ("on" if on else "off")),
                  demo_change=lambda s: [x.update(hdr=on) for x in s["screens"] if x["name"] == name])

    @Slot(str, int)
    def setSdr(self, name: str, nits: int) -> None:
        self._act("displays", lambda: self._kscreen(f"output.{name}.sdr-brightness.{max(80, min(500, nits))}", what="Changing SDR brightness"),
                  demo_change=lambda s: [x.update(sdr=nits) for x in s["screens"] if x["name"] == name])

    @Slot(str, bool)
    def setScreenOn(self, name: str, on: bool) -> None:
        if not on and sum(1 for s in self._state.get("displays", {}).get("screens", []) if s["enabled"]) <= 1:
            self.said.emit("That's the only screen that's on, so it stays on.", True)
            return
        self._act("displays", lambda: self._kscreen(f"output.{name}.{'enable' if on else 'disable'}"),
                  demo_change=lambda s: [x.update(enabled=on) for x in s["screens"] if x["name"] == name])

    @Slot(str)
    def setMain(self, name: str) -> None:
        self._act("displays", lambda: self._kscreen(f"output.{name}.priority.1", what="Choosing the main screen") or "The dock and top bar move to that screen.",
                  demo_change=lambda s: [x.update(primary=x["name"] == name) for x in s["screens"]])

    @Slot(str, str)
    def setMirror(self, name: str, source: str) -> None:
        """A screen shows the same as another (source), or its own desktop again ('')."""
        self._act("displays", lambda: self._kscreen(f"output.{name}.mirror.{source}", what="Showing the same on both screens")
                  or ("Both screens show the same now." if source else "It has its own desktop again."),
                  demo_change=lambda s: [x.update(mirror=source) for x in s["screens"] if x["name"] == name])

    # -------------------------------------------------------------- displays: colour
    @Slot(str, str)
    def setColourProfile(self, name: str, source: str) -> None:
        """A screen's colour profile: "none" (its own colours), "edid" (what it says its colours are), or "file:"
        and an ICC profile's path."""
        if not (source in ("none", "edid") or source.startswith("file:/")):
            return
        label = "Off" if source == "none" else "From the display" if source == "edid" else Path(source[5:]).stem
        self._act("displays", lambda: self._kscreen(f"output.{name}.colour-profile.{source}", what="Setting the colour profile")
                  or ("The screen shows its own colours again." if source == "none" else "Colours are now shown as they're meant to look on this screen."),
                  demo_change=lambda s: [x.update(colour=dict(x.get("colour") or {}, profile="" if source == "none" else source, label=label))
                                         for x in s["screens"] if x["name"] == name])

    @Slot(str, str)
    def addColourProfile(self, name: str, path: str) -> None:
        """A profile from a file (a calibration done elsewhere, or the screen maker's): kept in ~/.local/share/icc and
        used for this screen."""
        def work():
            import huginn_colour
            try:
                kept = huginn_colour.add(path)
            except (OSError, ValueError) as err:
                raise Failed(str(err) or "That profile can't be read.")
            self._kscreen(f"output.{name}.colour-profile.file:{kept}", what="Setting the colour profile")
            return "Added, and used for this screen."
        self._act("displays", work, demo_change=lambda s: None)

    @Slot()
    def calibrate(self) -> None:
        """Measure the screens with a colour sensor: DisplayCAL (ArgyllCMS) makes a profile, with calibration, that
        then shows up under Colour profile."""
        if self._demo:
            self.said.emit("DisplayCAL opens to measure the screen.", False)
            return
        if HAVE("displaycal"):
            subprocess.Popen(["displaycal"], start_new_session=True)
        elif HAVE("flatpak") and RUN(["flatpak", "info", "net.displaycal.DisplayCAL"])[0] == 0:
            subprocess.Popen(["flatpak", "run", "net.displaycal.DisplayCAL"], start_new_session=True)
        else:
            self.said.emit("Calibrating needs DisplayCAL (free, in the App Store) and a colour sensor, such as a Calibrite or a Datacolor Spyder. "
                           "When it has made a profile, choose it here.", True)
            return
        self.said.emit("DisplayCAL is opening. When it has made a profile, choose it here under Colour profile.", False)

    @Slot(bool)
    def setJudgingPause(self, on: bool) -> None:
        """Night light steps aside while colour is judged (Easel's Curves and proofing, Clips' grading)."""
        screens = self._state.get("displays", {}).get("screens", [])
        name = next((x["name"] for x in screens if x.get("enabled")), screens[0]["name"] if screens else "")
        self._act("displays", lambda: self._kscreen(f"output.{name}.judging-pause.{'on' if on else 'off'}", what="Changing night light"),
                  demo_change=lambda s: [x.update(colour=dict(x.get("colour") or {}, pauseNightLight=on)) for x in s["screens"]])

    # ---------------------------------------------------------------- where apps open (window rules)
    def _rules_file(self):
        return CONFIG / "huginn" / "window-rules.json"

    def _read_rules(self) -> list:
        try:
            data = json.loads(self._rules_file().read_text(encoding="utf-8"))
            return [r for r in data if isinstance(r, dict) and r.get("app")] if isinstance(data, list) else []
        except (OSError, ValueError):
            return []

    rulesChanged = Signal()

    @Property("QVariantList", notify=rulesChanged)
    def windowRules(self) -> list:
        apps = self._known_apps()
        out = []
        for r in self._read_rules():
            a = apps.get(r["app"]) or apps.get(r["app"] + ".desktop") or next((x for k, x in apps.items() if k.lower().removesuffix(".desktop") == r["app"].lower()), None)
            out.append({"app": r["app"], "name": (a or {}).get("name") or r["app"], "icon": icon_url(a) if a else "", "screen": r.get("screen", ""),
                        "space": int(r.get("space", 0) or 0), "maximise": bool(r.get("maximise")), "ontop": bool(r.get("ontop")), "title": r.get("title", "")})
        return out

    @Slot(result="QVariantList")
    def appChoices(self) -> list:
        """Apps to choose from, by name: [{id (without .desktop), name, icon}]."""
        apps = self._known_apps()
        return [{"id": a["id"].removesuffix(".desktop"), "name": a["name"], "icon": icon_url(a)}
                for a in sorted(apps.values(), key=lambda a: a["name"].lower()) if not a["nodisplay"]]

    @Slot(str, "QVariant")
    def setWindowRule(self, app: str, rule) -> None:
        """An app's rule: {screen, space, maximise, ontop} (what else it says by hand, size or position, is kept)."""
        rule = rule.toVariant() if hasattr(rule, "toVariant") else rule
        if not isinstance(rule, dict):
            return
        app = app.strip().removesuffix(".desktop")
        if not app:
            return
        rules = self._read_rules()
        old = next((r for r in rules if r["app"].lower() == app.lower() and not r.get("title")), None)
        new = dict(old or {}, app=app)
        for k in ("screen", "space", "maximise", "ontop"):
            v = rule.get(k)
            if v in (None, "", 0, False):
                new.pop(k, None)
            else:
                new[k] = int(v) if k == "space" else v
        rules = [r for r in rules if r is not old] + ([new] if len(new) > 1 else [])
        try:
            import huginn_store
            huginn_store.write_json(self._rules_file(), rules, mode=None, indent=1)
        except OSError as err:
            self.said.emit(f"Couldn't keep that: {err.strerror or err}", True)
        self.rulesChanged.emit()

    @Slot(str)
    def removeWindowRule(self, app: str) -> None:
        rules = [r for r in self._read_rules() if not (r["app"].lower() == app.lower() and not r.get("title"))]
        try:
            import huginn_store
            huginn_store.write_json(self._rules_file(), rules, mode=None, indent=1)
        except OSError:
            pass
        self.rulesChanged.emit()

    @Slot()
    def identifyScreens(self) -> None:
        """Each screen's name over it for a few seconds (the shell shows them)."""
        screens = self._state.get("displays", {}).get("screens", [])
        names = {s["name"]: {"label": s["label"], "size": f"{s['w']} × {s['h']}" if s.get("w") else ""} for s in screens if s.get("enabled")}
        try:
            from gi.repository import Gio, GLib
            Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync("org.huginn.Shell", "/org/huginn/Shell", "org.huginn.Shell", "Key",
                                                                 GLib.Variant("(s)", ("identify:" + json.dumps(names),)), None, 0, 3000, None)
        except Exception:                                      # noqa: BLE001  (no shell of ours to show them)
            self.said.emit("The names can't be shown on the screens here.", True)

    @Slot()
    def previewSaver(self) -> None:
        """Settings › Appearance › Screen saver › Preview: the shell shows it now (any key or movement ends it)."""
        try:
            from gi.repository import Gio, GLib
            Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync("org.huginn.Shell", "/org/huginn/Shell", "org.huginn.Shell", "Key",
                                                                 GLib.Variant("(s)", ("saver-now",)), None, 0, 3000, None)
        except Exception:                                      # noqa: BLE001
            self.said.emit("The screen saver can be previewed in Sunna's own session.", True)

    @Slot(str, int, int)
    def placeScreen(self, name: str, x: int, y: int) -> None:
        self._act("displays", lambda: self._kscreen(f"output.{name}.position.{max(0, x)},{max(0, y)}", what="Arranging the screens"),
                  demo_change=lambda s: [o.update(x=max(0, x), y=max(0, y)) for o in s["screens"] if o["name"] == name])

    @Slot(str, "QVariant")
    def setNight(self, key: str, value) -> None:
        keys = {"on": "Active", "mode": "Mode", "temp": "NightTemperature", "from": "EveningBeginFixed", "to": "MorningBeginFixed"}
        if key not in keys:
            return
        stored = value.replace(":", "") if key in ("from", "to") else value

        def work():
            kconfig_write(CONFIG / "kwinrc", ["NightColor"], keys[key], stored)   # (the compositor follows the file)
            return ""
        self._act("displays", work, demo_change=lambda s: s["night"].update({key: value}))

    @Slot(int)
    def setBrightness(self, percent: int) -> None:
        percent = max(1, min(100, int(percent)))
        self._act("displays", lambda: must(["brightnessctl", "-q", "-c", "backlight", "set", f"{percent}%"], what="Brightness") and "",
                  reload=False, demo_change=lambda s: s.update(brightness=percent))
        if not self._demo:
            self._state.setdefault("displays", {})["brightness"] = percent
            self.changed.emit()

    @Slot(str, int)
    def setMonitorBrightness(self, name: str, percent: int) -> None:
        """A monitor's own brightness, over the cable (ddcutil). A slider sends many: only the last one waiting goes,
        since a monitor takes a moment to answer each."""
        percent = max(0, min(100, int(percent)))
        mon = next((m for m in self._state.get("displays", {}).get("monitors", []) if m["name"] == name), None)
        if mon is None:
            return
        mon["brightness"] = percent
        self.changed.emit()
        if self._demo:
            return
        waiting = self.__dict__.setdefault("_ddc_waiting", {})
        first = mon["bus"] not in waiting
        waiting[mon["bus"]] = percent
        if not first:
            return

        def work(bus=mon["bus"]):
            while bus in waiting:
                want = waiting[bus]
                code, _, err = RUN(["ddcutil", "setvcp", "10", str(want), "--bus", str(bus), "--noverify", "--sleep-multiplier", "0.5"], None, 10)
                if waiting.get(bus) == want:
                    waiting.pop(bus, None)
                if code != 0:
                    self._back.emit("!said", ("That monitor didn't take the change: " + ((err or "").strip().splitlines() or ["it may have DDC/CI turned off in its own menu"])[-1][:140], True))
                    waiting.pop(bus, None)
        threading.Thread(target=work, daemon=True).start()

    # -------------------------------------------------------------- sound
    @Slot(str, "QVariant")
    def setSoundEffect(self, key: str, value) -> None:
        """Settings › Sound › Alerts: which alert sound, how loud, and the volume keys' click (huginn_sounds.py)."""
        import huginn_sounds
        if key not in huginn_sounds.DEFAULTS:
            return
        value = value.toVariant() if hasattr(value, "toVariant") else value
        if key == "alertVolume":
            value = max(0.0, min(1.0, float(value)))
        elif key == "volumeFeedback":
            value = bool(value)
        elif key == "alert" and value not in {i for i, _l, _f in huginn_sounds.ALERTS}:
            return
        self._state.setdefault("sound", {}).setdefault("effects", dict(huginn_sounds.DEFAULTS))[key] = value
        self.changed.emit()
        if not self._demo:
            huginn_sounds.save({key: value})
            if key in ("alert", "alertVolume"):
                huginn_sounds.play("alert")

    @Slot(str)
    def tryAlert(self, ident: str) -> None:
        if not self._demo:
            import huginn_sounds
            huginn_sounds.play("alert:" + ident)

    def _sound_now(self, kind: str, name: str, **change) -> None:
        for e in self._state.get("sound", {}).get(kind, []):
            if e.get("name") == name or e.get("index") == name:
                e.update(change)
        self.changed.emit()

    @Slot(str, str)
    def setDefaultDevice(self, kind: str, name: str) -> None:
        tool = "set-default-sink" if kind == "outputs" else "set-default-source"
        self._act("sound", lambda: must(["pactl", tool, name], what="Switching") and "",
                  demo_change=lambda s: [e.update(default=e["name"] == name) for e in s[kind]])

    @Slot(str, str, int)
    def setVolume(self, kind: str, name: str, percent: int) -> None:
        tool = "set-sink-volume" if kind == "outputs" else "set-source-volume"
        if not self._demo:
            self._sound_now(kind, name, volume=percent)
            threading.Thread(target=RUN, args=(["pactl", tool, name, f"{max(0, min(150, percent))}%"],), daemon=True).start()
        else:
            self._sound_now(kind, name, volume=percent)

    @Slot(str, str, bool)
    def setMute(self, kind: str, name: str, mute: bool) -> None:
        tool = "set-sink-mute" if kind == "outputs" else "set-source-mute"
        self._sound_now(kind, name, mute=mute)
        if not self._demo:
            threading.Thread(target=RUN, args=(["pactl", tool, name, "1" if mute else "0"],), daemon=True).start()

    @Slot(int, int)
    def setAppVolume(self, index: int, percent: int) -> None:
        self._sound_now("apps", index, volume=percent)
        if not self._demo:
            threading.Thread(target=RUN, args=(["pactl", "set-sink-input-volume", str(index), f"{max(0, min(150, percent))}%"],), daemon=True).start()

    @Slot(int, bool)
    def setAppMute(self, index: int, mute: bool) -> None:
        self._sound_now("apps", index, mute=mute)
        if not self._demo:
            threading.Thread(target=RUN, args=(["pactl", "set-sink-input-mute", str(index), "1" if mute else "0"],), daemon=True).start()

    @Slot(str)
    def setSpeakerLayout(self, profile: str) -> None:
        card = ((self._state.get("sound") or {}).get("speakers") or {}).get("card", "")
        self._act("sound", lambda: must(["pactl", "set-card-profile", card, profile], what="Changing the speakers") and "",
                  demo_change=lambda s: s["speakers"].update(layout=next((x["label"] for x in s["speakers"].get("layouts", []) if x["id"] == profile), "")))

    @Slot(str)
    def testSpeaker(self, pos: str) -> None:
        """One speaker says where it is (alsa-utils' recordings; noise for those without one), on the output in use.
        It's sent in the output's own layout with silence in the other channels: a one-channel sound would be spread
        over the others too (stereo fill, and the centre's own mixing)."""
        sp = (self._state.get("sound") or {}).get("speakers") or {}
        positions = [c["pos"] for c in sp.get("channels") or []]
        if self._demo or not sp.get("sink") or pos not in positions:
            return
        voice = Path(VOICES) / f"{SPEAKER_VOICES.get(pos, 'Noise')}.wav"
        if not voice.is_file():
            return

        def play():
            try:
                pcm = speaker_pcm(voice, positions, pos)
                subprocess.run(["pw-play", "--target", sp["sink"], "--raw", "--rate", "48000", "--channels", str(len(positions)),
                                "--channel-map", ",".join(positions), "--format", "s16", "-"], input=pcm, capture_output=True, timeout=20)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                pass
        threading.Thread(target=play, daemon=True).start()

    @Slot(bool)
    def setUpmix(self, on: bool) -> None:
        """The person's own file (it wins over the system's of the same name), then the sound server again."""
        def work():
            base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "pipewire"
            for d in UPMIX_FILES:
                (base / d).mkdir(parents=True, exist_ok=True)
                (base / d / UPMIX_NAME).write_text(upmix_conf(on))
            must(["systemctl", "--user", "restart", "pipewire-pulse.service"], None, 30, "Restarting sound")
            return ""
        self._act("sound", work, ok="Stereo now fills every speaker." if on else "Stereo stays in the front two speakers now.",
                  demo_change=lambda s: s.update(upmix=on))

    @Slot("QVariantList")
    def setPassthrough(self, codecs) -> None:
        sp = (self._state.get("sound") or {}).get("speakers") or {}
        codecs = [c for c in (codecs.toVariant() if hasattr(codecs, "toVariant") else codecs) if c in dict(PASSTHROUGH)]
        formats = "; ".join(["pcm"] + [f"{c}-iec61937" for c in codecs])
        self._act("sound", lambda: must(["pactl", "set-sink-formats", str(sp.get("index", -1)), formats], what="Changing what goes to the receiver") and "",
                  demo_change=lambda s: [p.update(on=p["id"] in codecs) for p in (s["speakers"].get("passthrough") or [])])

    @Slot(bool)
    def setSpatial(self, on: bool) -> None:
        def work():
            import huginn_3d
            if huginn_3d.switch(on) != 0:
                raise Failed("3D sound couldn't be switched " + ("on" if on else "off"))
            time.sleep(1.5)                                     # (so the page reads it heard, or waiting for headphones)
            return ""
        self._act("sound", work, ok="3D sound is on: it's used whenever headphones are." if on else "3D sound is off.",
                  demo_change=lambda s: s["spatial"].update(on=on, active=on and s["spatial"].get("headphones", False)))

    @Slot()
    def testSound(self) -> None:
        if self._demo:
            return
        for f in ("/usr/share/sounds/freedesktop/stereo/audio-volume-change.oga", "/usr/share/sounds/ocean/stereo/audio-volume-change.oga"):
            if os.path.isfile(f):
                threading.Thread(target=RUN, args=(["pw-play", f],), daemon=True).start()
                return

    # -------------------------------------------------------------- notifications
    @Slot(str, "QVariant")
    def setNotify(self, key: str, value) -> None:
        if key not in ("dnd", "focus", "from", "to", "previews", "sounds"):
            return
        self._act("notifications", lambda: save_notifications(lambda d: d.update({key: value})) or "", demo_change=lambda s: s.update({key: value}))

    @Slot(str, str, bool)
    def setAppNotify(self, app: str, field: str, on: bool) -> None:
        if field not in ("allow", "sound", "banner"):
            return
        self._act("notifications", lambda: save_notifications(lambda d: d.setdefault("apps", {}).setdefault(app, {}).update({field: on})) or "",
                  demo_change=lambda s: [a.update({field: on}) for a in s["apps"] if a["id"] == app])

    # -------------------------------------------------------------- battery and power
    @Slot(str)
    def setProfile(self, name: str) -> None:
        self._act("power", lambda: must(["powerprofilesctl", "set", name], what="Changing the power mode") and "", demo_change=lambda s: s.update(profile=name))

    @Slot(str, str, int)
    def setIdle(self, source: str, what: str, seconds: int) -> None:
        group = POWER_GROUPS.get(source)
        if not group or what not in ("screenOff", "sleep"):
            return

        def work():
            save_power(lambda r: r[source].update({what: max(0, int(seconds))}))
            return ""
        self._act("power", work, demo_change=lambda s: s["idle"][source].update({what: seconds}))

    @Slot(str, str)
    def setPowerAction(self, which: str, action: str) -> None:
        key = {"lid": "LidAction", "button": "PowerButtonAction"}.get(which)
        if not key:
            return

        def work():
            save_power(lambda r: r.update({which: str(action)}))
            return ""
        self._act("power", work, demo_change=lambda s: s.update({which: action}))

    # -------------------------------------------------------------- keyboard, mouse, touchpad
    @Slot(str, str, "QVariant")
    def setPointer(self, sysname: str, prop: str, value) -> None:
        if prop not in ("tap", "natural", "left", "speed", "dwt", "flat", "clickfinger", "scroll"):
            return
        if prop == "scroll":
            value = max(0.2, min(5.0, float(value)))

        def work():
            own = own_compositor("SetPointer", (sysname, prop, json.dumps(value)), "(sss)")
            if own is not None:                         # Huginn's own compositor
                if own:
                    raise Failed(own)
                return ""
            raise Failed("The compositor isn't running, so the change couldn't be made.")
        for p in self._state.get("input", {}).get("pointers", []):
            if p["sys"] == sysname:
                p[prop] = value
        self.changed.emit()
        self._act("input", work, reload=False)

    @Slot(str, "QVariant")
    def setKeyboard(self, key: str, value) -> None:
        if hasattr(value, "toVariant"):                 # (a list from QML arrives wrapped)
            value = value.toVariant()
        def work():
            rc, xkb = CONFIG / "kcminputrc", CONFIG / "kxkbrc"
            if key == "repeat":
                kconfig_write(rc, ["Keyboard"], "KeyRepeat", "repeat" if value else "nothing")
            elif key == "delay":
                kconfig_write(rc, ["Keyboard"], "RepeatDelay", int(value))
            elif key == "rate":
                kconfig_write(rc, ["Keyboard"], "RepeatRate", f"{float(value):g}")
            elif key == "numlock":
                if str(value) not in ("0", "1", "2"):
                    return ""
                kconfig_write(rc, ["Keyboard"], "NumLock", str(value))
            elif key in ("layouts", "caps", "compose"):
                options = [o for o in kconfig_read(xkb, ["Layout"], "Options", "").split(",") if o]
                if key == "caps":
                    options = [o for o in options if not o.startswith("caps:")] + ([value] if value else [])
                elif key == "compose":
                    options = [o for o in options if not o.startswith("compose:")] + (["compose:ralt"] if value else [])
                else:
                    layouts = [l for l in value if re.fullmatch(r"[a-z]{2,8}", l)][:4] or ["us"]
                    kconfig_write(xkb, ["Layout"], "LayoutList", ",".join(layouts))
                    kconfig_write(xkb, ["Layout"], "VariantList", ",".join("" for _ in layouts))
                    kconfig_write(xkb, ["Layout"], "Use", "true")
                kconfig_write(xkb, ["Layout"], "Options", ",".join(options))
                kconfig_write(xkb, ["Layout"], "ResetOldOptions", "true")
            own_compositor("ReloadInput")                  # Huginn's compositor reads the same files
            return ""

        def demo(s):
            if key == "layouts":
                names = {l["id"]: l["label"] for l in xkb_layouts()}
                s["layouts"] = [{"id": l, "label": names.get(l, l)} for l in value]
            else:
                s[key] = value
        self._act("input", work, demo_change=demo)

    # -------------------------------------------------------------- accessibility
    @Slot(str, "QVariant")
    def setA11y(self, key: str, value) -> None:
        value = value.toVariant() if hasattr(value, "toVariant") else value

        def work():
            acc, kwin = CONFIG / "kaccessrc", CONFIG / "kwinrc"
            note = ""
            if key == "reader":
                kconfig_write(acc, ["ScreenReader"], "Enabled", bool(value))
                if HAVE("gsettings"):
                    RUN(["gsettings", "set", "org.gnome.desktop.a11y.applications", "screen-reader-enabled", "true" if value else "false"], None, 5)
                if value and HAVE("orca"):
                    subprocess.Popen(["orca", "--replace"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                    note = "The screen reader is on. Super+Alt+S turns it on and off from anywhere."
                elif not value:
                    RUN(["pkill", "-x", "orca"], None, 5)
            elif key == "zoom":
                kconfig_write(kwin, ["Plugins"], "zoomEnabled", bool(value))
            elif key in ("zoomStep", "zoomFollow"):
                kconfig_write(kwin, ["Effect-zoom"], {"zoomStep": "ZoomFactor", "zoomFollow": "MouseTracking"}[key], value)
            elif key == "filter":
                was_inverted = kconfig_read(acc, ["Huginn"], "Invert", "false") == "true"
                cb = value not in ("", "invert")
                kconfig_write(kwin, ["Plugins"], "colorblindnesscorrectionEnabled", cb)
                if cb:
                    kconfig_write(kwin, ["Effect-colorblindnesscorrection"], "Mode", value)
                if (value == "invert") != was_inverted:
                    kconfig_write(acc, ["Huginn"], "Invert", value == "invert")
            elif key == "filterStrength":
                kconfig_write(kwin, ["Effect-colorblindnesscorrection"], "Intensity", f"{float(value):.2f}")
            elif key == "cursor":
                size = int(value)
                kconfig_write(CONFIG / "kcminputrc", ["Mouse"], "cursorSize", size)
                if HAVE("gsettings"):                                   # GTK apps
                    RUN(["gsettings", "set", "org.gnome.desktop.interface", "cursor-size", str(size)], None, 5)
                note = "Some apps show the new pointer size over their windows after they're opened again."
            elif key in ("sticky", "stickyLock", "slow", "slowDelay", "bounce", "bounceDelay"):
                names = {"sticky": "StickyKeys", "stickyLock": "StickyKeysLatch", "slow": "SlowKeys", "slowDelay": "SlowKeysDelay",
                         "bounce": "BounceKeys", "bounceDelay": "BounceKeysDelay"}
                kconfig_write(acc, ["Keyboard"], names[key], int(value) if key.endswith("Delay") else bool(value))
            elif key == "mouseKeys":
                kconfig_write(acc, ["Mouse"], "MouseKeys", bool(value))
            elif key == "flash":
                kconfig_write(acc, ["Bell"], "VisibleBell", bool(value))
                kconfig_write(acc, ["Bell"], "SystemBell", not value)
            elif key == "osk":
                kconfig_write(kwin, ["Wayland"], "InputMethod", (osk_desktop() or "squeekboard") if value else "")
                if own_compositor("ReloadAccess") is not None and HAVE("squeekboard"):
                    # Huginn's own compositor: Squeekboard (input-method-v2), shown whenever text is typed into
                    RUN(["gsettings", "set", "org.gnome.desktop.a11y.applications", "screen-keyboard-enabled", "true" if value else "false"], None, 5)
                    if value:
                        subprocess.Popen(["squeekboard"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                    else:
                        RUN(["pkill", "-x", "squeekboard"], None, 5)
            elif key == "animations":
                kconfig_write(CONFIG / "kdeglobals", ["KDE"], "AnimationDurationFactor", "1" if value else "0")
            # Huginn's own compositor reads the same files: colour filters, zoom, sticky and bounce keys, the bell,
            # the pointer's size, Reduce Motion
            own_compositor("ReloadAccess")
            return note

        def demo(st):
            st[key] = value
        self._act("a11y", work, demo_change=demo)

    @Property("QVariantList", constant=True)
    def layoutChoices(self):
        return xkb_layouts()

    # -------------------------------------------------------------- date, time and language
    @Property("QVariantList", constant=True)
    def zoneChoices(self):
        if self._zones is None:
            self._zones = [{"id": z, "label": zone_label(z)} for z in zones()]
        return self._zones

    @Slot(str)
    def setZone(self, zone: str) -> None:
        if zone not in zones():
            return
        self._act("time", lambda: must(["timedatectl", "set-timezone", zone], None, 130, "Changing the time zone") and "",
                  ok=f"The time zone is now {zone_label(zone)}.", demo_change=lambda s: s.update(zone=zone, zoneLabel=zone_label(zone)))

    @Slot(bool)
    def setNtp(self, on: bool) -> None:
        self._act("time", lambda: must(["timedatectl", "set-ntp", "true" if on else "false"], None, 130, "Setting the clock") and "", demo_change=lambda s: s.update(ntp=on))

    @Slot(bool)
    def setLocalRtc(self, on: bool) -> None:
        """Keep the computer's own clock in local time, as Windows does, or in UTC (Linux's way). With both on one
        computer and different ways, each start moves the other's clock by the time zone's offset."""
        self._act("time", lambda: must(["timedatectl", "set-local-rtc", "1" if on else "0"], None, 130, "Changing how the clock is kept") and "",
                  demo_change=lambda s: s.update(localRtc=on))

    @Slot(str)
    def setClock(self, when: str) -> None:
        if not re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d", when.strip()):
            self.said.emit("Write the time as 2026-11-14 09:30.", True)
            return
        self._act("time", lambda: must(["timedatectl", "set-time", when.strip() + ":00"], None, 130, "Setting the clock") and "The clock is set.", ok="The clock is set." if self._demo else "")

    @Slot(str, str)
    def setLocale(self, what: str, code: str) -> None:
        if not re.fullmatch(r"[a-z]{2,3}_[A-Z]{2}", code):
            return
        rc = CONFIG / "plasma-localerc"

        def work():
            code_, have, _ = RUN(["locale", "-a"])
            if code_ == 0 and f"{code}.utf8" not in have.split() and f"{code}.UTF-8" not in have.split():
                if not os.access(SYSTEM_HELPER, os.X_OK) or not HAVE("pkexec"):
                    raise Failed(f"This system doesn't have {locale_label(code)} yet, and can't add it here.")
                self._back.emit("!said", (f"Adding {locale_label(code)} to the system…", False))
                must(["pkexec", SYSTEM_HELPER, "locale", code], None, 300, "Adding the language")
            if what == "language":
                kconfig_write(rc, ["Translations"], "LANGUAGE", f"{code}:{code.split('_')[0]}")
            else:
                kconfig_write(rc, ["Formats"], "LANG", f"{code}.UTF-8")
            return "This takes effect the next time you sign in."

        def demo(s):
            if what == "language":
                s.update(language=code, languageLabel=locale_label(code))
            else:
                s.update(formats=code, formatsLabel=locale_label(code), preview=format_preview(code))
        self._act("language", work, demo_change=demo)

    @Slot(str, result="QVariantMap")
    def preview(self, code: str):
        return format_preview(code)

    # -------------------------------------------------------------- people
    def _user_call(self, path: str, method: str, *args, what: str = "") -> None:
        if busctl("system", "call", ACCOUNTS, path, "org.freedesktop.Accounts.User", method, *args, interactive=True) is None:
            raise Failed(f"{what or 'That'} didn't work" + (": " + busctl.last.splitlines()[-1] if busctl.last else "."))

    @Slot(str)
    def setFullName(self, name: str) -> None:
        name = name.strip()[:80]
        if not name:
            return
        me = self._state.get("users", {}).get("me", {})
        self._act("users", lambda: self._user_call(me.get("path", ""), "SetRealName", "s", name, what="Changing your name") or "",
                  demo_change=lambda s: s["me"].update(full=name))

    @Slot(result="QVariantList")
    def pictureChoices(self):
        me = self._state.get("users", {}).get("me", {})
        drawn = make_avatars(initials_of(me.get("full") or me.get("name") or "?"))
        pics = Path(os.environ.get("XDG_PICTURES_DIR") or HOME / "Pictures")
        photos = []
        try:
            photos = sorted((p for p in pics.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")), key=lambda p: -p.stat().st_mtime)[:12]
        except OSError:
            pass
        return [{"path": p, "url": "file://" + p, "photo": False} for p in drawn] + [{"path": str(p), "url": "file://" + str(p), "photo": True} for p in photos]

    @Slot(str)
    def setPicture(self, path: str) -> None:
        path = path.replace("file://", "")
        if not os.path.isfile(path):
            return
        me = self._state.get("users", {}).get("me", {})

        def work():
            from PySide6.QtGui import QImage
            from PySide6.QtCore import Qt
            img = QImage(path)
            if img.isNull():
                raise Failed("That picture couldn't be read.")
            side = min(img.width(), img.height())
            square = img.copy((img.width() - side) // 2, (img.height() - side) // 2, side, side).scaled(512, 512, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
            out = HOME / ".face"
            square.save(str(out), "PNG")
            self._user_call(me.get("path", ""), "SetIconFile", "s", str(out), what="Changing your picture")
            return ""
        self._act("users", work, demo_change=lambda s: s["me"].update(picture="file://" + path))

    @Slot(str, str, str)
    def changePassword(self, old: str, new: str, again: str) -> None:
        if new != again:
            self.said.emit("The two new passwords aren't the same.", True)
            return
        if len(new) < 8:
            self.said.emit("Use at least 8 characters.", True)
            return

        def work():
            problem = change_password(old, new)
            if problem:
                raise Failed(problem)
            return "Your password is changed. Use the new one next time you sign in or unlock."
        self._act("users", work, reload=False, ok="Your password is changed." if self._demo else "")

    @Slot(str, str, bool)
    def addUser(self, full: str, login: str, admin: bool) -> None:
        login = login.strip().lower()
        if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,30}", login):
            self.said.emit("A sign-in name is lower-case letters and numbers, starting with a letter.", True)
            return

        def work():
            got = busctl("system", "call", ACCOUNTS, "/org/freedesktop/Accounts", ACCOUNTS, "CreateUser", "ssi", login, full.strip() or login, "1" if admin else "0", interactive=True)
            if got is None:
                raise Failed("The account wasn't made" + (": " + busctl.last.splitlines()[-1] if busctl.last else "."))
            path = (plain(got[0]) or [""])[0]
            if path:
                busctl("system", "call", ACCOUNTS, path, "org.freedesktop.Accounts.User", "SetPasswordMode", "i", "1", interactive=True)
            return f"Made an account for {full or login}. They choose their own password the first time they sign in."
        self._act("users", work, demo_change=lambda s: s["others"].append({"uid": 1003, "name": login, "full": full or login, "admin": admin, "picture": "", "path": "", "locked": False}))

    @Slot(int, bool)
    def removeUser(self, uid: int, files: bool) -> None:
        if uid == os.getuid() and not self._demo:
            return

        def work():
            if busctl("system", "call", ACCOUNTS, "/org/freedesktop/Accounts", ACCOUNTS, "DeleteUser", "xb", str(uid), "true" if files else "false", interactive=True) is None:
                raise Failed("The account wasn't removed" + (": " + busctl.last.splitlines()[-1] if busctl.last else "."))
            return "The account is gone" + (", with its files." if files else "; its files are still in /home.")
        self._act("users", work, demo_change=lambda s: s.update(others=[o for o in s["others"] if o["uid"] != uid]))

    @Slot(int, bool)
    def setAdmin(self, uid: int, admin: bool) -> None:
        person = next((o for o in self._state.get("users", {}).get("others", []) if o["uid"] == uid), None)
        if not person:
            return
        self._act("users", lambda: self._user_call(person["path"], "SetAccountType", "i", "1" if admin else "0", what="Changing what they can do") or "",
                  demo_change=lambda s: [o.update(admin=admin) for o in s["others"] if o["uid"] == uid])

    # -------------------------------------------------------------- default apps and start-up
    # -------------------------------------------------------------- storage
    @Slot(str, bool)
    def uninstallApp(self, app_id: str, drop_data: bool) -> None:
        """Settings › Storage › Uninstall: take an app off (and what it keeps in your home, if asked)."""
        app = next((a for a in self._state.get("storage", {}).get("apps", []) if a["id"] == app_id), None)
        if app is None:
            return
        import huginn_storage

        def do():
            why = huginn_storage.uninstall(dict(app, dropData=drop_data))
            if why:
                raise Failed(why)
            return f"{app['name']} was uninstalled."
        self._act("storage", do, demo_change=lambda st: st.update(apps=[a for a in st.get("apps", []) if a["id"] != app_id]))

    @Slot()
    def removeUnused(self) -> None:
        """Settings › Storage: the shared parts no app uses any more."""
        import huginn_storage

        def do():
            why = huginn_storage.remove_unused()
            if why:
                raise Failed(f"Some weren't removed ({why}).")
            return "What no app used is gone."
        self._act("storage", do)

    @Slot(str)
    def uninstallGame(self, appid: str) -> None:
        """Settings › Storage › a Steam game: Steam asks, then takes it off itself."""
        if self._demo:
            self.said.emit("Steam would ask about uninstalling it now.", False)
            return
        import huginn_storage
        if not str(appid).isdigit():                              # Steam's games go by number
            return
        why = huginn_storage.steam_uninstall(appid)
        self.said.emit(why or "Steam is asking about it: answer there, then come back here.", bool(why))

    # -------------------------------------------------------------- controllers
    def _tester(self):
        if getattr(self, "_pad", None) is None:
            import huginn_pads
            self._pad = huginn_pads.PadTester(self)
        return self._pad

    padTester = Property(QObject, _tester, constant=True)

    @Slot(str)
    def testPad(self, path: str) -> None:
        """Settings › Controllers › Test: show this controller's buttons, sticks and triggers as they move."""
        if self._demo:
            self._tester().pretend()
        else:
            self._tester().start(path)

    # -------------------------------------------------------------- graphics
    @Slot(result="QVariantMap")
    def gpuNow(self) -> dict:
        """The graphics card's readings now (Settings › Graphics asks once a second while it shows)."""
        if self._demo:
            import random
            return {"load": random.randint(88, 99), "temp": 63, "hot": 79, "memTemp": 72, "watts": random.randint(285, 300), "capWatts": 304,
                    "coreMhz": random.choice([2950, 2970, 2990]), "memMhz": 1258, "memUsed": 9.4, "memTotal": 15.9, "fan": 1640, "fanPercent": 48}
        if getattr(self, "_hw", None) is None:
            sys.path.insert(0, str(HERE.parent / "shell"))
            sys.path.insert(0, "/usr/share/huginn-shell")
            import huginn_hwstats
            self._hw = huginn_hwstats.Readings()
        return self._hw.card()

    @Slot(str)
    def setGpuLevel(self, level: str) -> None:
        """Automatic, highest clocks, or lowest: AMD's performance level, kept for the next start (as root)."""
        if level not in ("auto", "high", "low"):
            return
        words = {"auto": "The card chooses its clocks itself again.", "high": "The card stays at its highest clocks: the most speed, more heat and power.",
                 "low": "The card stays at its lowest clocks: quiet and cool, slower in games."}[level]
        self._act("graphics", lambda: must(["pkexec", SYSTEM_HELPER, "gpu-level", level], None, 60, "Changing the graphics card's performance") and "",
                  ok=words, demo_change=lambda st: st.update(level=level))

    @Slot(bool)
    def setAutoLogin(self, on: bool) -> None:
        """Sign in by itself when the computer starts: this account, or nobody (the system asks for the password)."""
        me = (self._state.get("users", {}).get("me") or {}).get("name") or os.environ.get("USER", "")
        self._act("users", lambda: must(["pkexec", SYSTEM_HELPER, "autologin", me if on else "off"], None, 130, "Changing how this computer signs in") and "",
                  ok=("This computer signs you in by itself when it starts. The screen still locks when you leave it." if on else
                      "The computer asks who's signing in when it starts."),
                  demo_change=lambda st: st.update(autologin=me if on else ""))

    @Slot(str, str)
    def setDefault(self, category: str, app_id: str) -> None:
        def demo(s):
            for c in s["categories"]:
                if c["id"] == category:
                    pick = next((a for a in c["choices"] if a["id"] == app_id), None)
                    if pick:
                        c.update(current=app_id, currentName=pick["name"], currentIcon=pick["icon"])
        self._act("defaults", lambda: set_default(category, app_id) or "", demo_change=demo)

    @Slot(str)
    def addStartup(self, app_id: str) -> None:
        def work():
            app = self._known_apps().get(app_id)
            if not app:
                raise Failed("That app isn't installed.")
            (CONFIG / "autostart").mkdir(parents=True, exist_ok=True)
            shutil.copyfile(app["path"], CONFIG / "autostart" / app_id)
            return f"{app['name']} will open when you sign in."
        self._act("defaults", work)

    @Slot(str, bool)
    def setStartup(self, file: str, on: bool) -> None:
        path = Path(file)
        if path.parent != CONFIG / "autostart" and not self._demo:
            return
        self._act("defaults", lambda: kconfig_write(path, ["Desktop Entry"], "Hidden", "false" if on else "true") or "",
                  demo_change=lambda s: [x.update(on=on) for x in s["startup"] if x["file"] == file])

    @Slot(str)
    def removeStartup(self, file: str) -> None:
        path = Path(file)
        if path.parent != CONFIG / "autostart" and not self._demo:
            return
        self._act("defaults", lambda: path.unlink() or "", demo_change=lambda s: s.update(startup=[x for x in s["startup"] if x["file"] != file]))

    # -------------------------------------------------------------- keyboard shortcuts
    @Slot(bool)
    def listenForKeys(self, on: bool) -> None:
        """While a shortcut's new keys are being pressed, the compositor's shortcuts wait (so Super+E reaches us)."""
        if not self._demo:
            threading.Thread(target=own_compositor, args=("PauseShortcuts", (bool(on),), "(b)"), daemon=True).start()

    def _shortcut_change(self, change) -> None:
        """change(data) edits the file's {"keys": {...}, "own": [...]} and returns what to say."""
        def work():
            data = read_shortcuts_file()
            data["keys"] = data.get("keys") if isinstance(data.get("keys"), dict) else {}
            data["own"] = [o for o in data.get("own") or [] if isinstance(o, dict)]
            note = change(data)
            write_shortcuts_file(data)
            return note
        self._act("keys", work)

    def _free(self, data: dict, combo: str, keep: str) -> str:
        """Take a key away from whatever else had it (Huginn's or one's own); say which."""
        taken = []
        for ident, label, _, default in SHORTCUTS:
            if ident == keep:
                continue
            now = data["keys"].get(ident, default)
            parts = [k for k in now.split("|") if k.strip()]
            left = [k for k in parts if combo_norm(k) != combo]
            if len(left) != len(parts):
                data["keys"][ident] = "|".join(left)
                taken.append(label)
        before = len(data["own"])
        data["own"] = [o for o in data["own"] if combo_norm(str(o.get("keys", ""))) != combo or o.get("run") == keep]
        if len(data["own"]) != before:
            taken.append("your own shortcut")
        return f" ({', '.join(taken)} no longer has it)" if taken else ""

    @Slot(str, str)
    def setShortcut(self, ident: str, combo: str) -> None:
        """Huginn's shortcut `ident` gets these keys ("" turns it off)."""
        row = next((r for r in SHORTCUTS if r[0] == ident), None)
        if row is None:
            return
        if combo and not combo_norm(combo):
            self.said.emit("Those keys can't be a shortcut.", True)
            return
        combo = combo_norm(combo) if combo else ""

        def change(data):
            freed = self._free(data, combo, ident) if combo else ""
            data["keys"][ident] = combo
            return f"{row[1]}: {combo.replace('+', ' + ') if combo else 'off'}{freed}."
        self._shortcut_change(change)

    @Slot(str)
    def resetShortcut(self, ident: str) -> None:
        row = next((r for r in SHORTCUTS if r[0] == ident), None)
        if row is None:
            return

        def change(data):
            data["keys"].pop(ident, None)
            freed = "".join(self._free(data, combo_norm(k), ident) for k in row[3].split("|"))
            return f"{row[1]}: back to {combo_norm(row[3].split('|')[0]).replace('+', ' + ')}{freed}."
        self._shortcut_change(change)

    @Slot()
    def resetAllShortcuts(self) -> None:
        self._shortcut_change(lambda data: data.update(keys={}) or "Sunna's shortcuts are as they came.")

    @Slot(str, str, str)
    def addOwnShortcut(self, run: str, name: str, combo: str) -> None:
        """A shortcut of one's own: "app:<desktop id>" opens that app; anything else is run as a command."""
        combo = combo_norm(combo)
        if not combo or not run.strip():
            self.said.emit("Choose what it opens and press its keys.", True)
            return

        def change(data):
            freed = self._free(data, combo, run.strip())
            data["own"] = [o for o in data["own"] if o.get("run") != run.strip()]
            data["own"].append({"keys": combo, "run": run.strip(), "name": name.strip()[:80]})
            return f"{name.strip() or run.strip()}: {combo.replace('+', ' + ')}{freed}."
        self._shortcut_change(change)

    @Slot(str)
    def removeOwnShortcut(self, run: str) -> None:
        self._shortcut_change(lambda data: data.update(own=[o for o in data["own"] if o.get("run") != run]) or "")

    # -------------------------------------------------------------- privacy and security
    @Slot(bool)
    def setFirewall(self, on: bool) -> None:
        self._act("privacy", lambda: must(["pkexec", SYSTEM_HELPER, "firewall", "on" if on else "off"], None, 130, "The firewall") and
                  ("The firewall is on: nothing from outside can reach this computer unless you allow it." if on else "The firewall is off."),
                  demo_change=lambda s: s.update(firewall=on))

    @Slot(str, str, str, bool)
    def setPermission(self, table: str, obj: str, app: str, allow: bool) -> None:
        value = {"location": "EXACT" if allow else "NONE"}.get(table, "yes" if allow else "no")
        argv = ["flatpak", "permission-set", table, obj, app, value]
        if table == "location":
            argv.append("0")
        self._act("privacy", lambda: must(argv, what="Changing the permission") and "",
                  demo_change=lambda s: [p.update(allow=allow) for p in s["permissions"] if (p["table"], p["object"], p["app"]) == (table, obj, app)])

    @Slot(str, str, str)
    def forgetPermission(self, table: str, obj: str, app: str) -> None:
        self._act("privacy", lambda: must(["flatpak", "permission-remove", table, obj, app], what="Resetting the permission") and "The app will ask again next time.",
                  demo_change=lambda s: s.update(permissions=[p for p in s["permissions"] if (p["table"], p["object"], p["app"]) != (table, obj, app)]))

    @Slot(str, "QVariant")
    def setPrivacy(self, key: str, value) -> None:
        def work():
            lock = CONFIG / "kscreenlockerrc"
            if key == "lockOn":
                kconfig_write(lock, ["Daemon"], "Autolock", bool(value))
            elif key == "lockAfter":
                kconfig_write(lock, ["Daemon"], "Timeout", int(value))
            elif key == "lockOnWake":
                kconfig_write(lock, ["Daemon"], "LockOnResume", bool(value))
            elif key == "trashDays":
                group = [str(DATA / "Trash")]
                kconfig_write(CONFIG / "ktrashrc", group, "UseTimeLimit", int(value) > 0)
                if int(value) > 0:
                    kconfig_write(CONFIG / "ktrashrc", group, "Days", int(value))
            elif key == "clipboard":
                import huginn_clipboard
                huginn_clipboard.set_enabled(bool(value))
            elif key == "clipboardClear":
                import huginn_clipboard
                huginn_clipboard.clear()
            elif key == "remember":
                # Huginn's apps (and App Store apps built on KDE's libraries) read kdeglobals' UseRecent; GTK apps GNOME's own
                kconfig_write(CONFIG / "kdeglobals", ["RecentDocuments"], "UseRecent", bool(value))
                if HAVE("gsettings"):
                    RUN(["gsettings", "set", "org.gnome.desktop.privacy", "remember-recent-files", "true" if value else "false"], None, 5)
                if not value:
                    return clear_history()
            return ""
        self._act("privacy", work, demo_change=lambda s: s.update({key: value}))

    @Slot(str)
    def setComputerName(self, name: str) -> None:
        """The computer's name: as shown here and to other devices (its "pretty" name), and on the network (its host
        name, made from it). systemd's hostnamed asks for the administrator password itself."""
        name = re.sub(r"\s+", " ", (name or "").strip())[:64]
        if not name:
            return
        host = hostname_of(name)

        def work():
            must(["hostnamectl", "set-hostname", "--pretty", name], None, 130, "Renaming the computer")
            must(["hostnamectl", "set-hostname", "--static", host], None, 130, "Renaming the computer")
            return f"This computer is now “{name}” ({host} on the network)."
        self._act("about", work, demo_change=lambda st: st.update(name=name, hostname=host))

    @Slot(str, str)
    def setDns(self, uuid: str, servers: str) -> None:
        """The DNS servers for one network: "" goes back to the network's own; else addresses, by commas or spaces."""
        if not re.fullmatch(r"[0-9a-f-]{36}", uuid or ""):
            return
        found = [a for a in re.split(r"[\s,;]+", servers or "") if a]
        import ipaddress
        try:
            addrs = [ipaddress.ip_address(a) for a in found]
        except ValueError:
            self.said.emit("Type DNS servers as addresses, like 9.9.9.9, 149.112.112.112.", True)
            return
        v4 = ",".join(str(a) for a in addrs if a.version == 4)
        v6 = ",".join(str(a) for a in addrs if a.version == 6)

        def work():
            own = bool(addrs)
            must(["nmcli", "connection", "modify", uuid, "ipv4.ignore-auto-dns", "yes" if own and v4 else "no", "ipv4.dns", v4,
                  "ipv6.ignore-auto-dns", "yes" if own and v6 else "no", "ipv6.dns", v6], what="Changing the DNS servers")
            _, devs, _ = RUN(["nmcli", "-g", "GENERAL.DEVICES", "connection", "show", uuid])
            for dev in devs.split():
                RUN(["nmcli", "device", "reapply", dev], None, 20)
            return "This network now looks names up with " + ", ".join(found) + "." if own else "This network looks names up as it says."
        self._act("network", work)

    @Slot(str)
    def makeDefaultPrinter(self, printer: str) -> None:
        if not re.fullmatch(r"[\w.\-]+", printer or ""):
            return
        self._act("printers", lambda: must(["lpoptions", "-d", printer], what="Choosing the printer") and "",
                  ok=f"{printer.replace('_', ' ')} is the printer apps use first.",
                  demo_change=lambda st: [p.update(default=p["name"] == printer) for p in st.get("printers", [])])

    @Slot(str)
    def removePrinter(self, printer: str) -> None:
        if not re.fullmatch(r"[\w.\-]+", printer or ""):
            return

        def work():
            code, out, err = RUN(["lpadmin", "-x", printer], None, 20)
            if code != 0:
                text = (err or out).strip()
                raise Failed("Your account isn't allowed to remove printers." if "Forbidden" in text or "authoriz" in text.lower() else
                             f"The printer couldn't be removed: {(text.splitlines() or [''])[-1][:140]}")
            return f"{printer.replace('_', ' ')} is gone. A printer on the network may come back by itself while it's switched on."
        self._act("printers", work, demo_change=lambda st: st.update(printers=[p for p in st.get("printers", []) if p["name"] != printer]))

    @Slot(str, str)
    def addPrinter(self, address: str, label: str) -> None:
        """A printer that doesn't appear by itself, by its address (driverless printers: nearly all made since 2015)."""
        from huginn_extra import PrintScan
        uri = PrintScan.printer_uri(address)
        if not uri:
            self.said.emit("Type the printer's address, like 192.168.1.40 or printer.local.", True)
            return
        name = PrintScan.queue_name(label, uri, {p["name"] for p in self._state.get("printers", {}).get("printers", [])})

        def work():
            self._back.emit("!said", ("Asking the printer what it can do…", False))
            code, out, err = RUN(["lpadmin", "-p", name, "-E", "-v", uri, "-m", "everywhere", "-D", name.replace("_", " ")], None, 60)
            text = (err or out).strip()
            if code == 0:
                return f"{name.replace('_', ' ')} is ready."
            if "Forbidden" in text or "authoriz" in text.lower() or "permission" in text.lower():
                raise Failed("Your account isn't allowed to add printers. Ask whoever set up this computer.")
            raise Failed("No printer answered at that address. Check it's switched on and on this network." if code == 124 or "connect" in text.lower() or "unable" in text.lower()
                         else (text.splitlines() or ["The printer couldn't be added."])[-1][:160])
        self._act("printers", work)

    SCENES = ("haust", "myrkvidr", "yggdrasil", "sunna", "hvergelmir", "draupnir", "skoll", "midgard", "ginnungagap")

    @Slot(str)
    def useScene(self, scene: str) -> None:
        """Settings › Appearance › Wallpaper: one of the painted scenes, which moves on its own and follows the pointer."""
        if self._shell is None or scene not in self.SCENES:
            return
        self._shell_set("wallpaper", "scene:" + scene)
        self._shell_set("liveWallpaper", "true")

    @Slot(str)
    def setWallpaper(self, path: str) -> None:
        """Settings › Appearance: a picture of your own on the desktop ("" for the realm's scene again). It's copied
        into Huginn's own folder first, so moving or deleting the original doesn't take it off the desktop."""
        if self._shell is None:
            return
        self._wallpaper_request += 1
        request = self._wallpaper_request
        if not path:
            self._shell.set("wallpaper", "")
            return
        src = Path(path)
        if not src.name.lower().endswith(self._shell.PICTURES):
            self.said.emit("That isn't a picture Sunna can show.", True)
            return
        if self._demo:
            self._shell.set("wallpaper", str(src))
            return
        folder = DATA / "huginn" / "wallpapers"

        def work():
            from huginn_store import copy_file
            dest = folder / (uuid.uuid4().hex + src.suffix.lower())
            try:
                folder.mkdir(parents=True, exist_ok=True)
                older = tuple(p for p in folder.iterdir() if not p.name.startswith(".") and p.is_file())
                copy_file(src, dest, mode=0o600, preserve_times=True, overwrite=False)
            except OSError as err:
                self._back.emit("!wallpaper", (request, None, (), f"The picture couldn't be copied: {err.strerror or err}"))
                return
            self._back.emit("!wallpaper", (request, dest, older, ""))

        threading.Thread(target=work, name="wallpaper copy").start()

    @staticmethod
    def _discard_wallpapers(paths, queued=None) -> None:
        if queued is None or queued.settle():
            for path in paths:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass

    # -------------------------------------------------------------- Appearance: live wallpapers you make
    def _shell_set(self, key: str, value: str) -> None:
        if self._shell is not None:
            if key == "wallpaper":
                self._wallpaper_request += 1
            self._shell.set(key, value)

    @Slot(str, "QVariant", str, bool, result=str)
    def saveLiveWallpaper(self, ident: str, spec, media: str, use: bool) -> str:
        """Save a live wallpaper made in Settings (ident "" for a new one), copying in its picture or video; use it on
        the desktop too if `use`. Returns its id at once (the copying goes on in the background)."""
        import huginn_looks as hl
        spec = spec.toVariant() if hasattr(spec, "toVariant") else spec
        if not isinstance(spec, dict):
            return ""
        try:
            ident = ident or hl._slug(hl.clean_spec(spec)["name"])
            folder = hl.live_folder(ident)
        except hl.Refused as err:
            self.said.emit(str(err), True)
            return ""
        folder.mkdir(parents=True, exist_ok=True)
        in_use = self._shell is not None and self._shell.wallpaper == str(folder / "wallpaper.json")

        def work():
            try:
                hl.save_live(ident, spec, media)
            except (hl.Refused, OSError) as err:
                self._back.emit("!said", (str(err) if isinstance(err, hl.Refused) else f"It couldn't be saved: {err}", True))
                return
            self._back.emit("!live", {"id": ident, "use": use or in_use, "name": hl.clean_spec(spec)["name"], "said": not use})
        if self._demo:
            return ident
        threading.Thread(target=work, daemon=True).start()
        return ident

    @Slot(str, result=str)
    def liveStillPath(self, ident: str) -> str:
        """Where the picture of a live wallpaper goes (Settings takes it from its preview)."""
        import huginn_looks as hl
        try:
            folder = hl.live_folder(ident)
        except hl.Refused:
            return ""
        folder.mkdir(parents=True, exist_ok=True)
        return str(folder / "still.jpg")

    @Slot(str)
    def useLiveWallpaper(self, ident: str) -> None:
        import huginn_looks as hl
        try:
            path = hl.live_folder(ident) / "wallpaper.json"
        except hl.Refused:
            return
        if path.is_file():
            self._shell_set("wallpaperStamp", str(int(time.time() * 1000)))
            self._shell_set("wallpaper", str(path))
            self._shell_set("liveWallpaper", "true")

    @Slot(str)
    def deleteLiveWallpaper(self, ident: str) -> None:
        import huginn_looks as hl
        try:
            path = hl.live_folder(ident) / "wallpaper.json"
        except hl.Refused:
            return
        if self._shell is not None and self._shell.wallpaper == str(path):
            self._shell_set("wallpaper", "")
        self._act("look", lambda: hl.delete_live(ident) or "", ok="The live wallpaper is gone.")

    @Slot(str)
    def shareLiveWallpaper(self, ident: str) -> None:
        import huginn_looks as hl
        self._act("look", lambda: f"Saved in Documents as “{hl.export_live(ident).name}”. Whoever gets it adds it in Settings › Appearance.", reload=False)

    @Slot(str)
    def addLiveWallpaper(self, path: str) -> None:
        import huginn_looks as hl

        def work():
            ident = hl.import_live(path)
            self._back.emit("!live", {"id": ident, "use": False, "name": hl.list_live()[0]["name"] if hl.list_live() else "", "said": True})
            return ""
        self._act("look", work)

    # -------------------------------------------------------------- Appearance: icons and pointers
    @Slot(str)
    def setIconTheme(self, ident: str) -> None:
        """An icon theme for everything: Huginn's own apps and shell (at once), Qt's apps (Huginn's Qt look, at once)
        and those built on KDE's libraries (kdeglobals), GTK's (GNOME's setting)."""
        import huginn_looks as hl
        if not hl.theme_folders(ident):
            return

        def work():
            kconfig_write(CONFIG / "kdeglobals", ["Icons"], "Theme", ident)
            try:                                                 # Qt apps (Huginn's platform theme: they follow it)
                import huginn_look
                huginn_look.write_qt(icons=ident)
            except Exception:                                    # noqa: BLE001
                pass
            if HAVE("gsettings"):
                RUN(["gsettings", "set", "org.gnome.desktop.interface", "icon-theme", ident], None, 5)
            return "Some apps show the new icons after they're opened again."
        self._shell_set("iconTheme", ident)
        self._state.setdefault("look", {})["iconTheme"] = ident
        self.changed.emit()
        self._act("look", work, reload=False, demo_change=lambda st: st.update(iconTheme=ident))

    @Slot(str)
    def setPointerTheme(self, ident: str) -> None:
        """A pointer theme: the compositor's own pointer (at once), KDE's and Qt's apps, GTK's, and X11 apps' (the
        next time they open; all of them after signing in again)."""
        import huginn_looks as hl
        if not any(t["id"] == ident for t in hl.list_pointer_themes()):
            return

        def work():
            nonlocal ident
            if ident in ("Huginn", "Huginn-Plain"):             # Huginn's pointers come in the realm's colours
                try:
                    import huginn_look
                    ident = huginn_look.pointer_theme_for(huginn_look.read_settings()[0], ident == "Huginn-Plain")
                except Exception:                                # noqa: BLE001
                    pass
            kconfig_write(CONFIG / "kcminputrc", ["Mouse"], "cursorTheme", ident)
            if HAVE("gsettings"):
                RUN(["gsettings", "set", "org.gnome.desktop.interface", "cursor-theme", ident], None, 5)
            default = HOME / ".icons" / "default" / "index.theme"           # X11's own way to a default pointer theme
            try:
                default.parent.mkdir(parents=True, exist_ok=True)
                default.write_text(f"[Icon Theme]\nName=Default\nComment=Set by Settings › Appearance\nInherits={ident}\n", encoding="utf-8")
            except OSError:
                pass
            own_compositor("ReloadAccess")
            return ""
        self._state.setdefault("look", {})["pointerTheme"] = ident
        self.changed.emit()
        self._act("look", work, reload=False, demo_change=lambda st: st.update(pointerTheme=ident))

    @Slot(int)
    def setPointerSize(self, size: int) -> None:
        self._state.setdefault("look", {})["pointerSize"] = int(size)
        self.setA11y("cursor", int(size))

    @Slot(str)
    def addTheme(self, path: str) -> None:
        """Icons or pointers from a downloaded file (gnome-look.org, store.kde.org): put in, then shown to choose."""
        import huginn_looks as hl

        def work():
            self._back.emit("!said", ("Adding it…", False))
            try:
                added = hl.add_theme(path)
            except hl.Refused as err:
                raise Failed(str(err))
            kinds = {"icons": "Icons", "pointers": "Pointer", "both": "Icons and Pointer"}
            names = ", ".join(i for i, _k in added)
            return f"Added {names}: choose it under {kinds[added[0][1]]}."
        self._act("look", work)

    @Slot(str)
    def removeTheme(self, ident: str) -> None:
        import huginn_looks as hl
        look = self._state.get("look", {})
        if look.get("iconTheme") == ident:
            self.setIconTheme("Huginn")
        if look.get("pointerTheme") == ident:
            self.setPointerTheme("Huginn")
        self._act("look", lambda: hl.remove_theme(ident) or f"{ident} is gone.")

    @Slot(str)
    def findThemes(self, kind: str) -> None:
        """gnome-look.org's icon or pointer themes, in the browser (what's downloaded there is added with Add from a file)."""
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        url = {"icons": "https://www.gnome-look.org/browse?cat=132&ord=rating", "pointers": "https://www.gnome-look.org/browse?cat=107&ord=rating"}.get(kind)
        if url and not self._demo:
            QDesktopServices.openUrl(QUrl(url))

    @Slot(str, str, bool)
    def setAppIcon(self, desktop_id: str, picture: str, glass: bool) -> None:
        """One app's icon, from a picture of yours (on Huginn's glass, or as it is)."""
        import huginn_looks as hl
        original = next((d / desktop_id for d in app_dirs() if d != DATA / "applications" and (d / desktop_id).is_file()), None)

        def work():
            try:
                hl.set_app_icon(desktop_id, picture, original, glass)
            except hl.Refused as err:
                raise Failed(str(err))
            self._apps = None
            return ""
        self._act("look", work, ok="It has its new icon.")

    @Slot(str)
    def resetAppIcon(self, desktop_id: str) -> None:
        import huginn_looks as hl

        def work():
            hl.reset_app_icon(desktop_id)
            self._apps = None
            return ""
        self._act("look", work, ok="It has its own icon again.")

    @Slot(result="QVariantList")
    def iconAppChoices(self) -> list:
        return [{"id": a["id"], "label": a["name"], "icon": icon_url(a)} for a in sorted(self._known_apps().values(), key=lambda a: a["name"].lower())
                if not a["nodisplay"]]

    @Slot(result="QVariantList")
    def recentPictures(self):
        """The newest pictures in Pictures (and a folder down), for Appearance's wallpaper choices."""
        if self._demo:
            return []
        exts = (".jpg", ".jpeg", ".png", ".webp")
        found = []
        root = HOME / "Pictures"
        try:
            for p in root.iterdir():
                if p.is_dir() and not p.name.startswith("."):
                    try:
                        found += [q for q in p.iterdir() if q.suffix.lower() in exts and q.is_file()][:200]
                    except OSError:
                        pass
                elif p.suffix.lower() in exts and p.is_file():
                    found.append(p)
        except OSError:
            return []
        found.sort(key=lambda q: -q.stat().st_mtime)
        return [{"path": str(q), "url": q.as_uri()} for q in found[:12]]

    @Slot(result="QVariantList")
    def vpnFiles(self):
        """VPN files a provider would have you download: WireGuard .conf (with a [Peer]) and OpenVPN .ovpn."""
        out = []
        for folder in (HOME / "Downloads", HOME / "Documents", HOME):
            try:
                for f in sorted(folder.iterdir(), key=lambda p: -p.stat().st_mtime)[:400]:
                    if f.suffix.lower() == ".ovpn" or (f.suffix.lower() == ".conf" and "[Peer]" in _peek(str(f))):
                        out.append({"id": str(f), "label": f.name, "sub": ("WireGuard" if f.suffix.lower() == ".conf" else "OpenVPN") + " · " + str(folder).replace(str(HOME), "~")})
            except OSError:
                continue
        return out[:40]

    @Slot(str)
    def openApp(self, key: str) -> None:
        if self._demo or not re.fullmatch(r"[a-z]+", key):
            return
        import sys
        subprocess.Popen([sys.executable, str(Path(__file__).resolve().parent / "huginn_app.py"), key], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    @Slot()
    def clearHistory(self) -> None:
        self._act("privacy", clear_history, demo_change=lambda s: s.update(recent=0))


def _kde_activity_available() -> bool | None:
    """Whether the session bus can reach KDE's activity service, or None if it couldn't tell us."""
    bus = "org.freedesktop.DBus"
    service = "org.kde.ActivityManager"

    def ask(method, signature, *args):
        code, out, _err = RUN(["busctl", "--user", "--json=short", "--timeout=10s",
                               "call", bus, "/org/freedesktop/DBus", bus, method, *args], None, 12)
        if code:
            return None
        try:
            reply = json.loads(out)
            data = reply["data"]
            if reply["type"] == signature and isinstance(data, list) and len(data) == 1:
                return data[0]
        except (ValueError, KeyError, TypeError):
            pass
        return None

    owned = ask("NameHasOwner", "b", "s", service)
    if owned is not False:
        return True if owned is True else None
    names = ask("ListActivatableNames", "as")
    if isinstance(names, list) and all(isinstance(name, str) for name in names):
        if service in names:
            return True
        # Check again in case KDE started while the bus was listing activatable services.
        owned = ask("NameHasOwner", "b", "s", service)
        if isinstance(owned, bool):
            return owned
    return None


def clear_history() -> str:
    """Forget which files were opened lately (the list apps show under Recent), and nothing else."""
    from huginn_store import write_text
    failures = []
    try:
        write_text(DATA / "recently-used.xbel",
                   '<?xml version="1.0" encoding="UTF-8"?>\n<xbel version="1.0" xmlns:bookmark="http://www.freedesktop.org/standards/desktop-bookmarks" '
                   'xmlns:mime="http://www.freedesktop.org/standards/shared-mime-info">\n</xbel>\n', preserve_mode=True)
    except OSError as err:
        failures.append(f"The recent-files list couldn't be cleared: {err.strerror or err}.")

    db = DATA / "kactivitymanagerd" / "resources"
    pieces = [db / name for name in ("database", "database-wal", "database-shm")]
    available = _kde_activity_available()
    if available is False:
        for path in pieces:
            try:
                path.unlink(missing_ok=True)
            except OSError as err:
                failures.append(f"Couldn't remove KDE's {path.name}: {err.strerror or err}.")
    elif available:
        # Plasma uses an empty activity for all activities and ignores the count for "everything".
        code, _out, _err = RUN(["busctl", "--user", "--timeout=10s", "call", "org.kde.ActivityManager",
                               "/ActivityManager/Resources/Scoring", "org.kde.ActivityManager.ResourcesScoring",
                               "DeleteRecentStats", "sis", "", "0", "everything"], None, 12)
        if code and any(os.path.lexists(path) for path in pieces):
            failures.append("KDE's activity service couldn't clear its history. Its history was left in place.")
    elif any(os.path.lexists(path) for path in pieces):
        failures.append("Couldn't check whether KDE's activity service is available. Its history was left in place.")
    if failures:
        raise Failed(" ".join(failures))
    return "Recent files are forgotten."


def _peek(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")[:4000]
    except OSError:
        return ""
