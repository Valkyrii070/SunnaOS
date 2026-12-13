"""Razer mice, keyboards and docks, spoken to directly: no kernel driver, no Razer software.

Each setting is one 90-byte feature report sent to one USB interface through the kernel's hidraw node, and a
90-byte answer read back. The layout of those reports and the numbers in them are what the OpenRazer project
worked out (GPL-2.0, github.com/openrazer/openrazer); this is Huginn's own code for them, in user space, so
nothing has to be signed for Secure Boot.

Only the commands in ALLOWED are ever sent: reading the device, and the settings Huginn offers (DPI, polling
rate, sleep, the low-battery warning, lighting). Nothing that writes firmware, pairs a receiver or changes what
the keys send.

  find()                  the supported devices plugged in now: [Found]
  Device(found).battery() …and the other methods below
  Fake(pid)               a pretend device that answers the same reports (tests, demo mode)

Access: /usr/lib/udev/rules.d/70-huginn-razer.rules gives the person at the computer the one interface each
model's settings go through, and nothing else of the device."""
from __future__ import annotations

import errno
import fcntl
import os
import struct
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

VID = 0x1532
LEN = 90                                   # a report, without the report number hidraw puts in front
NOSTORE, VARSTORE = 0x00, 0x01
LED_ZERO, LED_LOGO, LED_BACKLIGHT = 0x00, 0x04, 0x05
OK, BUSY, FAILED, TIMEOUT, UNSUPPORTED = 0x02, 0x01, 0x03, 0x04, 0x05

# (class, id): every command this module may send. Reads have the top bit of the id set.
ALLOWED = {
    (0x00, 0x81), (0x00, 0x82),            # firmware version, serial number
    (0x00, 0x85), (0x00, 0x05),            # polling rate
    (0x04, 0x85), (0x04, 0x05),            # DPI
    (0x04, 0x86), (0x04, 0x06),            # DPI stages
    (0x07, 0x80), (0x07, 0x84),            # battery level, charging
    (0x07, 0x83), (0x07, 0x03),            # sleep after
    (0x07, 0x81), (0x07, 0x01),            # low-battery warning
    (0x0F, 0x84), (0x0F, 0x04),            # brightness
    (0x0F, 0x02),                          # an effect
    (0x0F, 0x03),                          # one row of a custom frame
}

EFFECTS = {"none": 0x00, "static": 0x01, "breath": 0x02, "spectrum": 0x03, "wave": 0x04, "reactive": 0x05,
           "starlight": 0x07, "custom": 0x08}
POLLING = {1000: 0x01, 500: 0x02, 125: 0x08}


@dataclass(frozen=True)
class Model:
    name: str
    kind: str                     # mouse, keyboard, dock
    family: str                   # the same device by cable and by its receiver
    wireless: bool
    iface: int                    # the USB interface its settings go through
    wait: float                   # seconds between asking and reading the answer
    tid: int                      # transaction id for settings
    fx: int                       # …and for lighting
    led: int
    rows: int = 1
    cols: int = 1
    dpi_max: int = 0
    effects: tuple = ("none", "static", "spectrum", "breath", "reactive")
    has: frozenset = field(default_factory=frozenset)   # battery, dpi, polling, idle, low, brightness
    fw_tid: int = 0xFF            # transaction id for the firmware version (the serial number is always 0xFF)


MOUSE = frozenset({"dpi", "polling", "brightness"})
WIRELESS_MOUSE = MOUSE | {"battery", "idle", "low"}
KEYBOARD_FX = ("none", "static", "spectrum", "wave", "breath", "reactive", "starlight")

MODELS = {
    0x007A: Model("Razer Viper Ultimate", "mouse", "viper-ultimate", False, 0, 0.06, 0xFF, 0x3F, LED_LOGO, dpi_max=20000,
                  has=WIRELESS_MOUSE),
    0x007B: Model("Razer Viper Ultimate", "mouse", "viper-ultimate", True, 0, 0.06, 0xFF, 0x3F, LED_LOGO, dpi_max=20000,
                  has=WIRELESS_MOUSE),
    0x007E: Model("Razer Mouse Dock", "dock", "mouse-dock", False, 0, 0.031, 0xFF, 0x3F, LED_ZERO,
                  effects=("none", "static", "spectrum", "breath"), has=frozenset({"brightness"}), fw_tid=0x3F),
    0x0290: Model("Razer DeathStalker V2 Pro", "keyboard", "deathstalker-v2-pro", True, 2, 0.005, 0x9F, 0x9F, LED_BACKLIGHT,
                  6, 22, effects=KEYBOARD_FX, has=frozenset({"battery", "brightness"})),
    0x0292: Model("Razer DeathStalker V2 Pro", "keyboard", "deathstalker-v2-pro", False, 3, 0.0008, 0x1F, 0x3F, LED_BACKLIGHT,
                  6, 22, effects=KEYBOARD_FX, has=frozenset({"battery", "brightness"})),
    0x0296: Model("Razer DeathStalker V2 Pro TKL", "keyboard", "deathstalker-v2-pro-tkl", True, 2, 0.005, 0x9F, 0x9F,
                  LED_BACKLIGHT, 6, 17, effects=KEYBOARD_FX, has=frozenset({"battery", "brightness"})),
    0x0298: Model("Razer DeathStalker V2 Pro TKL", "keyboard", "deathstalker-v2-pro-tkl", False, 3, 0.0008, 0x1F, 0x3F,
                  LED_BACKLIGHT, 6, 17, effects=KEYBOARD_FX, has=frozenset({"battery", "brightness"})),
}


class Asleep(Exception):
    """A wireless device that didn't answer: off, asleep, or out of reach of its receiver."""


class Unsupported(Exception):
    """The device said it doesn't do that."""


# ---------------------------------------------------------------------------------------------- reports
def crc(rep) -> int:
    c = 0
    for b in rep[2:88]:
        c ^= b
    return c


def report(cls: int, cid: int, size: int, args=b"", tid: int = 0xFF) -> bytes:
    if (cls, cid) not in ALLOWED:
        raise ValueError(f"not a command Sunna sends: {cls:#04x} {cid:#04x}")
    args = bytes(args)[:80]
    rep = bytearray(LEN)
    rep[1] = tid
    rep[5] = size
    rep[6] = cls
    rep[7] = cid
    rep[8:8 + len(args)] = args
    rep[88] = crc(rep)
    return bytes(rep)


def parse(raw) -> dict:
    raw = bytes(raw)
    return {"status": raw[0], "tid": raw[1], "left": struct.unpack(">H", raw[2:4])[0], "size": raw[5], "cls": raw[6],
            "cid": raw[7], "args": raw[8:88], "crc": raw[88]}


def rgb(colour) -> bytes:
    """'#RRGGBB', (r, g, b) or [r, g, b] -> 3 bytes."""
    if isinstance(colour, str):
        c = colour.lstrip("#")
        return bytes(int(c[i:i + 2], 16) for i in (0, 2, 4)) if len(c) == 6 else b"\0\0\0"
    return bytes(max(0, min(255, int(v))) for v in list(colour)[:3])


def effect_args(model: Model, name: str, colours=(), speed: int = 2, direction: int = 1) -> tuple:
    """(size, args) of an effect report for this model's light."""
    if name not in model.effects and name != "custom":
        raise ValueError(f"{model.name} has no {name} effect")
    cols = [rgb(c) for c in colours][:2]
    head = bytes([VARSTORE, model.led, EFFECTS[name]])
    if name == "custom":
        return 0x0C, bytes([0x00, 0x00, EFFECTS["custom"]])
    if name in ("none", "spectrum"):
        return 0x06, head
    if name == "static":
        return 0x09, head + bytes([0x00, 0x00, 0x01]) + (cols[0] if cols else b"\xff\xff\xff")
    if name == "wave":
        return 0x06, head + bytes([max(0, min(2, direction)), 0x28])
    if name == "reactive":
        return 0x09, head + bytes([0x00, max(1, min(4, speed)), 0x01]) + (cols[0] if cols else b"\xff\xff\xff")
    if name == "breath":
        if len(cols) >= 2:
            return 0x0C, head + bytes([0x02, 0x00, 0x02]) + cols[0] + cols[1]
        if cols:
            return 0x09, head + bytes([0x01, 0x00, 0x01]) + cols[0]
        return 0x06, head
    if name == "starlight":
        s = max(1, min(3, speed))
        if len(cols) >= 2:
            return 0x0C, head + bytes([0x00, s, 0x02]) + cols[0] + cols[1]
        if cols:
            return 0x09, head + bytes([0x00, s, 0x01]) + cols[0]
        return 0x06, head + bytes([0x00, s])
    raise ValueError(name)


# ---------------------------------------------------------------------------------------------- talking to it
def _ioc(nr: int, size: int) -> int:
    return (3 << 30) | (size << 16) | (ord("H") << 8) | nr      # _IOC(_IOC_READ|_IOC_WRITE, 'H', nr, size)


HIDIOCSFEATURE, HIDIOCGFEATURE = _ioc(0x06, LEN + 1), _ioc(0x07, LEN + 1)


class Hidraw:
    """One hidraw node. Reports are exchanged under an flock on it, so the Devices app and the background service
    never interleave theirs."""

    def __init__(self, path: str):
        self.path = path
        self.fd = os.open(path, os.O_RDWR | os.O_CLOEXEC)

    def exchange(self, rep: bytes, wait: float, reply: bool = True):
        out = bytearray(LEN + 1)
        fcntl.flock(self.fd, fcntl.LOCK_EX)
        try:
            buf = bytearray(1) + bytearray(rep)
            fcntl.ioctl(self.fd, HIDIOCSFEATURE, buf)
            time.sleep(wait)
            if not reply:
                return None
            for _ in range(8):
                out = bytearray(LEN + 1)
                fcntl.ioctl(self.fd, HIDIOCGFEATURE, out)
                if out[1] != BUSY:
                    break
                time.sleep(max(wait, 0.002))
        finally:
            fcntl.flock(self.fd, fcntl.LOCK_UN)
        return bytes(out[1:LEN + 1])

    def close(self) -> None:
        try:
            os.close(self.fd)
        except OSError:
            pass


@dataclass
class Found:
    pid: int
    model: Model
    node: str                     # /dev/hidrawN
    port: str                     # the USB port path (1-4.2): which socket it's in


def find(sysfs: str = "/sys/class/hidraw", dev: str = "/dev") -> list:
    """The supported devices plugged in now, each by the one interface its settings go through."""
    out = []
    try:
        names = sorted(os.listdir(sysfs))
    except OSError:
        return out
    for name in names:
        base = Path(sysfs) / name / "device"
        try:
            uevent = (base / "uevent").read_text()
            real = base.resolve()
        except OSError:
            continue
        hid = next((ln.split("=", 1)[1] for ln in uevent.splitlines() if ln.startswith("HID_ID=")), "")
        try:
            bus, vid, pid = (int(x, 16) for x in hid.split(":"))
        except ValueError:
            continue
        if bus != 0x03 or vid != VID or pid not in MODELS:
            continue
        usbif = real.parent.name                          # e.g. 1-4.2:1.0
        port, _, conf = usbif.partition(":")
        try:
            iface = int(conf.split(".")[1])
        except (IndexError, ValueError):
            continue
        model = MODELS[pid]
        if iface != model.iface:
            continue
        out.append(Found(pid, model, str(Path(dev) / name), port))
    return out


class Device:
    """One plugged-in device. Methods raise Asleep when a wireless one doesn't answer, Unsupported when it says no,
    and OSError when it's been unplugged."""

    def __init__(self, found: Found, link=None):
        self.found = found
        self.model = found.model
        self.link = link or Hidraw(found.node)
        self.lock = threading.Lock()

    def close(self) -> None:
        self.link.close()

    def ask(self, cls: int, cid: int, size: int, args=b"", tid: int = None, reply: bool = True) -> bytes:
        rep = report(cls, cid, size, args, self.model.tid if tid is None else tid)
        with self.lock:
            got = self.link.exchange(rep, self.model.wait, reply)
        if not reply:
            return b""
        ans = parse(got)
        if ans["status"] == UNSUPPORTED:
            raise Unsupported(f"{cls:#04x} {cid:#04x}")
        if ans["status"] in (FAILED, TIMEOUT, BUSY) or ans["cls"] != cls or ans["cid"] != cid:
            raise Asleep(self.model.name)
        return ans["args"]

    # ---------------- what it is
    def serial(self) -> str:
        a = self.ask(0x00, 0x82, 0x16, tid=0xFF)
        return a[:22].split(b"\0")[0].decode("ascii", "replace").strip()

    def firmware(self) -> str:
        a = self.ask(0x00, 0x81, 0x02, tid=self.model.fw_tid)
        return f"{a[0]}.{a[1]}"

    # ---------------- battery
    def battery(self) -> tuple:
        """(percent, charging)."""
        level = self.ask(0x07, 0x80, 0x02)[1]
        charging = self.ask(0x07, 0x84, 0x02)[1] == 1
        return round(level * 100 / 255), charging

    def idle(self) -> int:
        a = self.ask(0x07, 0x83, 0x02)
        return a[0] << 8 | a[1]

    def set_idle(self, seconds: int) -> None:
        s = max(60, min(900, int(seconds)))
        self.ask(0x07, 0x03, 0x02, bytes([s >> 8, s & 0xFF]))

    def low_battery(self) -> int:
        return round(self.ask(0x07, 0x81, 0x01)[0] * 100 / 255)

    def set_low_battery(self, percent: int) -> None:
        self.ask(0x07, 0x01, 0x01, bytes([max(0x0C, min(0x3F, round(percent * 255 / 100)))]))

    # ---------------- performance
    def dpi(self) -> tuple:
        a = self.ask(0x04, 0x85, 0x07, bytes([NOSTORE]))
        return a[1] << 8 | a[2], a[3] << 8 | a[4]

    def set_dpi(self, x: int, y: int = None) -> None:
        top = self.model.dpi_max or 45000
        x = max(100, min(top, int(x)))
        y = max(100, min(top, int(x if y is None else y)))
        self.ask(0x04, 0x05, 0x07, bytes([VARSTORE, x >> 8, x & 0xFF, y >> 8, y & 0xFF, 0, 0]))

    def dpi_stages(self) -> tuple:
        """(active stage, counted from 1; [(x, y), …])."""
        a = self.ask(0x04, 0x86, 0x26, bytes([VARSTORE]))
        active, count, stages = a[1], a[2], []
        for i in range(min(count, 5)):
            o = 3 + i * 7
            stages.append((a[o + 1] << 8 | a[o + 2], a[o + 3] << 8 | a[o + 4]))
        return active, stages

    def set_dpi_stages(self, active: int, stages) -> None:
        stages = [(int(x), int(y)) for x, y in list(stages)[:5]]
        if not stages:
            raise ValueError("at least one stage")
        top = self.model.dpi_max or 45000
        args = bytearray([VARSTORE, max(1, min(len(stages), int(active))), len(stages)])
        for i, (x, y) in enumerate(stages):
            x, y = max(100, min(top, x)), max(100, min(top, y))
            args += bytes([i, x >> 8, x & 0xFF, y >> 8, y & 0xFF, 0, 0])
        self.ask(0x04, 0x06, 0x26, bytes(args))

    def polling(self) -> int:
        code = self.ask(0x00, 0x85, 0x01)[0]
        return next((hz for hz, c in POLLING.items() if c == code), 0)

    def set_polling(self, hz: int) -> None:
        if hz not in POLLING:
            raise ValueError("1000, 500 or 125")
        self.ask(0x00, 0x05, 0x01, bytes([POLLING[hz]]))

    # ---------------- lighting
    def brightness(self) -> int:
        return round(self.ask(0x0F, 0x84, 0x03, bytes([VARSTORE, self.model.led]), self.model.fx)[2] * 100 / 255)

    def set_brightness(self, percent: int) -> None:
        b = max(0, min(255, round(percent * 255 / 100)))
        self.ask(0x0F, 0x04, 0x03, bytes([VARSTORE, self.model.led, b]), self.model.fx)

    def set_effect(self, name: str, colours=(), speed: int = 2, direction: int = 1) -> None:
        size, args = effect_args(self.model, name, colours, speed, direction)
        self.ask(0x0F, 0x02, size, args, self.model.fx)

    def frame(self, rows, show: bool = True) -> None:
        """Every light at once: rows[r][c] = (r, g, b). The device keeps the picture until told otherwise; `show`
        switches it to showing it (needed once, after another effect)."""
        m = self.model
        for r in range(m.rows):
            row = list(rows[r]) if r < len(rows) else []
            data = b"".join(rgb(row[c]) if c < len(row) else b"\0\0\0" for c in range(m.cols))
            self.ask(0x0F, 0x03, 0x47, bytes([0, 0, r, 0, m.cols - 1]) + data, m.fx, reply=False)
        if show:
            self.set_effect("custom")


# ---------------------------------------------------------------------------------------------- a pretend one
class Fake:
    """Answers reports the way the real devices do (as far as OpenRazer has seen them), with state of its own. For
    tests and demo mode: Device(Found(pid, MODELS[pid], "fake", "fake"), Fake(pid))."""

    def __init__(self, pid: int, battery: int = 200, charging: bool = False, asleep: bool = False):
        self.model = MODELS[pid]
        self.state = {"dpi": (800, 800), "stages": [(400, 400), (800, 800), (1600, 1600), (3200, 3200)], "active": 2,
                      "poll": 0x01, "battery": battery, "charging": charging, "idle": 300, "low": 0x26, "bright": 255,
                      "effect": None, "rows": {}, "serial": "PM2041H12345678", "fw": (1, 3)}
        self.asleep = asleep
        self.sent = []

    def close(self) -> None:
        pass

    def exchange(self, rep: bytes, wait: float, reply: bool = True):
        q = parse(rep)
        self.sent.append(q)
        if len(rep) != LEN or q["crc"] != crc(rep):
            raise OSError(errno.EIO, "bad report")
        a = bytearray(80)
        status = OK
        s, cls, cid, args = self.state, q["cls"], q["cid"], q["args"]
        want_tid = (self.model.fx if cls == 0x0F else 0xFF if (cls, cid) == (0x00, 0x82) else self.model.fw_tid if (cls, cid) == (0x00, 0x81)
                    else self.model.tid)
        if self.asleep:
            status = TIMEOUT
        elif q["tid"] != want_tid:
            status = FAILED
        elif (cls, cid) == (0x00, 0x82):
            a[:len(s["serial"])] = s["serial"].encode()
        elif (cls, cid) == (0x00, 0x81):
            a[0], a[1] = s["fw"]
        elif (cls, cid) == (0x07, 0x80) and "battery" in self.model.has:
            a[1] = s["battery"]
        elif (cls, cid) == (0x07, 0x84) and "battery" in self.model.has:
            a[1] = 1 if s["charging"] else 0
        elif (cls, cid) == (0x07, 0x83) and "idle" in self.model.has:
            a[0], a[1] = s["idle"] >> 8, s["idle"] & 0xFF
        elif (cls, cid) == (0x07, 0x03) and "idle" in self.model.has:
            s["idle"] = args[0] << 8 | args[1]
        elif (cls, cid) == (0x07, 0x81) and "low" in self.model.has:
            a[0] = s["low"]
        elif (cls, cid) == (0x07, 0x01) and "low" in self.model.has:
            s["low"] = args[0]
        elif (cls, cid) == (0x04, 0x85) and "dpi" in self.model.has:
            x, y = s["dpi"]
            a[:5] = bytes([args[0], x >> 8, x & 0xFF, y >> 8, y & 0xFF])
        elif (cls, cid) == (0x04, 0x05) and "dpi" in self.model.has:
            s["dpi"] = (args[1] << 8 | args[2], args[3] << 8 | args[4])
        elif (cls, cid) == (0x04, 0x86) and "dpi" in self.model.has:
            a[0], a[1], a[2] = VARSTORE, s["active"], len(s["stages"])
            for i, (x, y) in enumerate(s["stages"]):
                o = 3 + i * 7
                a[o:o + 7] = bytes([i + 1, x >> 8, x & 0xFF, y >> 8, y & 0xFF, 0, 0])
        elif (cls, cid) == (0x04, 0x06) and "dpi" in self.model.has:
            s["active"], n = args[1], args[2]
            s["stages"] = [(args[3 + i * 7 + 1] << 8 | args[3 + i * 7 + 2], args[3 + i * 7 + 3] << 8 | args[3 + i * 7 + 4]) for i in range(n)]
            s["dpi"] = s["stages"][s["active"] - 1]
        elif (cls, cid) == (0x00, 0x85) and "polling" in self.model.has:
            a[0] = s["poll"]
        elif (cls, cid) == (0x00, 0x05) and "polling" in self.model.has:
            s["poll"] = args[0]
        elif (cls, cid) == (0x0F, 0x84) and args[1] == self.model.led:
            a[:3] = bytes([args[0], args[1], s["bright"]])
        elif (cls, cid) == (0x0F, 0x04) and args[1] == self.model.led:
            s["bright"] = args[2]
        elif (cls, cid) == (0x0F, 0x02):
            names = {v: k for k, v in EFFECTS.items()}
            if args[2] == EFFECTS["custom"]:
                s["effect"] = {"name": "custom"}
            elif args[1] != self.model.led or names.get(args[2]) not in self.model.effects:
                status = UNSUPPORTED
            else:
                n = args[5] if args[2] in (0x01, 0x02, 0x05, 0x07) else 0
                cols = ["#%02X%02X%02X" % tuple(args[6 + 3 * i:9 + 3 * i]) for i in range(n)]
                s["effect"] = {"name": names[args[2]], "colours": cols, "speed": args[4], "direction": args[3]}
        elif (cls, cid) == (0x0F, 0x03):
            r, c0, c1 = args[2], args[3], args[4]
            if r >= self.model.rows or c1 >= self.model.cols:
                status = FAILED
            else:
                s["rows"][r] = ["#%02X%02X%02X" % tuple(args[5 + 3 * i:8 + 3 * i]) for i in range(c0, c1 + 1)]
        else:
            status = UNSUPPORTED
        if not reply:
            return None
        out = bytearray(rep)
        out[0] = status
        out[8:88] = a
        out[88] = crc(out)
        return bytes(out)


def fake_device(pid: int, **kw) -> Device:
    return Device(Found(pid, MODELS[pid], "fake", "fake"), Fake(pid, **kw))
