"""Corsair wireless headsets, spoken to through their USB receiver: no Corsair software, no kernel driver.

The receiver's control interface (USB interface 4) takes 64-byte reports for itself or for the headset, and answers
each one. The headset also says when a button is pressed or something changes (the cable, the battery).

What the reports mean comes from Huginn's own recordings of iCUE setting a Virtuoso Max Wireless (2026-11-29). Their
shape is the one Corsair's other recent devices use, which liquidctl documents for the Commander Core.

  report     02 <who> <command> <args…>              who: 08 the receiver, 09 the headset
  answer     01 <who - 8> <command> <status> <data…>   status 0: done
  news       03 01 01 <property> 00 <value>          a property changed by itself (the cable, charging)
             03 01 02 <buttons>                      a button, pressed (bit set) or let go: 01 the mic's mute
             03 00 01 36 00 <0 or 2>                 the receiver: the headset went away (0), or came (2)

  01 set a property    01 <property> 00 <value: 4 bytes, little-endian>
  02 read one          02 <property> 00                answer: the value, little-endian
  0d open a handle     0d <handle> <what>                         lights: handle 0, what 22
  06 write to it       06 <handle> <length: 4 bytes> <data>      lights: 12 00, then R G B for each of 6
  05 close it          05 01 <handle>
  12 still here        12                              iCUE sends one to each every 24 s

Properties: 02 brightness (0–1000), 03 who drives it (1 the headset, 2 the computer), 0d sleep on, 0e sleep after
(ms), 0f battery (tenths of a percent), 10 battery state (1 charging, 2 on battery), 47 sidetone (0–1000), 48 the
charging cable (1 in), d1 noise cancelling (0 off, 1 on, 2 transparency), d4 voice prompts (0 off, 2 on).

The fourth recording, the headset turned off and on, has iCUE's start-up: it finds the headset driving itself
(03 = 1), sets 03 = 2, opens handle 0 for what 22 and writes the lights. A headset turned off and on comes back
driving itself, so the computer has to do that again; the receiver's news (36 = 2) says when. Only Transparency's
number (2) is a reading of the pattern, not a recording.

Lighting is taken over only when the person picks a colour. Until then the headset runs its own lights and its own
mute button, as it does with no software. While Huginn has the lights, the mute button is Huginn's to answer
(iCUE does the same): the service mutes the headset's microphone in PipeWire.

Only the commands report() allows are ever sent: reading and setting the properties above, the lights' handle,
and "still here". Nothing that pairs, updates firmware or writes the headset's own stored lighting."""
from __future__ import annotations

import errno
import fcntl
import os
import select
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from huginn_razer import Asleep, Unsupported, rgb

VID = 0x1B1C
LEN = 64
RECEIVER, HEADSET = 0x08, 0x09
SET, GET, CLOSE, WRITE, OPEN, PING = 0x01, 0x02, 0x05, 0x06, 0x0D, 0x12

BRIGHTNESS, MODE, SLEEP_ON, SLEEP_AFTER = 0x02, 0x03, 0x0D, 0x0E
BATTERY, BATTERY_STATE, SIDETONE, CABLE, ANC, PROMPTS = 0x0F, 0x10, 0x47, 0x48, 0xD1, 0xD4
HARDWARE, SOFTWARE = 1, 2
LIGHT_HANDLE, LIGHTING, COLOURS = 0x00, 0x22, b"\x12\x00"
MUTE_BUTTON, CONNECTED, WORN = 0x01, 0x36, 0xD0

SETTABLE = {BRIGHTNESS, MODE, SLEEP_ON, SLEEP_AFTER, SIDETONE, ANC, PROMPTS}
READABLE = SETTABLE | {BATTERY, BATTERY_STATE, CABLE}
ANC_MODES = {"off": 0, "on": 1, "transparency": 2}


@dataclass(frozen=True)
class Model:
    name: str
    family: str
    leds: int = 6
    kind: str = "headset"
    wireless: bool = True
    iface: int = 4
    effects: tuple = ("own", "static", "none")
    has: frozenset = field(default_factory=lambda: frozenset({"battery", "brightness", "sidetone", "anc", "sleep", "prompts"}))
    rows: int = 1
    cols: int = 1
    dpi_max: int = 0


MODELS = {
    0x2A02: Model("Corsair Virtuoso Max Wireless", "virtuoso-max"),
}


# ---------------------------------------------------------------------------------------------- reports
def report(who: int, cmd: int, args=b"") -> bytes:
    """A report, refused unless it's one of the few Huginn sends."""
    args = bytes(args)
    ok = who in (RECEIVER, HEADSET) and (
        (cmd == PING and not args)
        or (who == HEADSET and cmd == SET and len(args) == 6 and args[0] in SETTABLE and args[1] == 0)
        or (who == HEADSET and cmd == GET and len(args) == 2 and args[0] in READABLE and args[1] == 0)
        or (who == HEADSET and cmd == OPEN and args == bytes([LIGHT_HANDLE, LIGHTING]))
        or (who == HEADSET and cmd == CLOSE and args == bytes([0x01, LIGHT_HANDLE]))
        or (who == HEADSET and cmd == WRITE and args[:1] == bytes([LIGHT_HANDLE]) and args[5:7] == COLOURS
            and int.from_bytes(args[1:5], "little") == len(args) - 5 <= LEN - 8))
    if not ok:
        raise ValueError(f"not a report Sunna sends: {who:#04x} {cmd:#04x} {args.hex()}")
    rep = bytearray(LEN)
    rep[0], rep[1], rep[2] = 0x02, who, cmd
    rep[3:3 + len(args)] = args
    return bytes(rep)


def has_report_ids(desc: bytes) -> bool:
    """Whether a HID report descriptor numbers its reports (then hidraw wants the number first, and it's our 02)."""
    i = 0
    while i < len(desc):
        b = desc[i]
        if b == 0xFE:                                                 # a long item
            i += 3 + (desc[i + 1] if i + 1 < len(desc) else 0)
            continue
        if b & 0xFC == 0x84:                                          # Report ID
            return True
        i += 1 + (0, 1, 2, 4)[b & 0x03]
    return False


# ---------------------------------------------------------------------------------------------- talking to it
class Link:
    """The receiver's control interface. One thread reads everything that comes in: an answer goes to whoever is
    waiting for it, news to on_news. Exchanges are made under an flock on the node, so the Devices app and the
    background service never cross (the answer to a read doesn't say which property it was)."""

    def __init__(self, path: str, numbered: bool = True, fd: int = None):
        self.path, self.numbered = path, numbered
        self.fd = os.open(path, os.O_RDWR | os.O_CLOEXEC) if fd is None else fd
        self.cv = threading.Condition()
        self.answers, self.waiting, self.alive = [], False, True
        self.on_news = None
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        while self.alive:
            try:
                ready, _, _ = select.select([self.fd], [], [], 0.5)
                if not ready:
                    continue
                data = os.read(self.fd, LEN + 1)
            except (OSError, ValueError):
                break
            if not data:                                              # (unplugged)
                break
            if data[:1] == b"\x03":
                cb = self.on_news
                if cb:
                    try:
                        cb(data)
                    except Exception:                                  # noqa: BLE001  (a bad handler mustn't stop the reading)
                        pass
            elif data[:1] == b"\x01":
                with self.cv:
                    if self.waiting:
                        self.answers.append(data)
                        self.cv.notify_all()
        with self.cv:
            self.alive = False
            self.cv.notify_all()

    def exchange(self, rep: bytes, timeout: float = 0.6):
        """The answer to rep, or None when none came."""
        if not self.alive:
            raise OSError(errno.ENODEV, "the receiver is gone")
        fcntl.flock(self.fd, fcntl.LOCK_EX)
        try:
            with self.cv:
                self.answers.clear()
                self.waiting = True
            os.write(self.fd, rep if self.numbered else b"\0" + rep)
            end = time.monotonic() + timeout
            with self.cv:
                try:
                    while True:
                        for a in self.answers:
                            if len(a) > 3 and a[1] == rep[1] - 8 and a[2] == rep[2]:
                                return bytes(a)
                        left = end - time.monotonic()
                        if left <= 0:
                            return None
                        if not self.alive:
                            raise OSError(errno.ENODEV, "the receiver is gone")
                        self.cv.wait(left)
                finally:
                    self.waiting = False
                    self.answers.clear()
        finally:
            fcntl.flock(self.fd, fcntl.LOCK_UN)

    def close(self) -> None:
        self.alive = False
        try:
            os.close(self.fd)
        except OSError:
            pass


@dataclass
class Found:
    pid: int
    model: Model
    node: str                     # /dev/hidrawN
    port: str                     # the USB port path
    numbered: bool = True


def find(sysfs: str = "/sys/class/hidraw", dev: str = "/dev") -> list:
    """The supported headsets' receivers plugged in now, each by its control interface."""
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
        port, _, conf = real.parent.name.partition(":")
        try:
            iface = int(conf.split(".")[1])
        except (IndexError, ValueError):
            continue
        if iface != MODELS[pid].iface:
            continue
        try:
            numbered = has_report_ids((base / "report_descriptor").read_bytes())
        except OSError:
            numbered = True
        out.append(Found(pid, MODELS[pid], str(Path(dev) / name), port, numbered))
    return out


class Device:
    """One headset, by its receiver. Methods raise Asleep when the headset is off or out of reach, Unsupported
    when it says no, and OSError when the receiver has been unplugged."""

    def __init__(self, found: Found, link=None):
        self.found, self.model = found, found.model
        self.link = link or Link(found.node, found.numbered)
        self.lock = threading.Lock()
        self.software = False                       # this process has the lights (see take_lights)
        self.lights_open = False
        self.buttons = 0
        self.redo = set()                           # what the service should put in again: "all" (it came back), "light"
        self.on_button = None                       # fn(name): "mute" when the mute button goes down
        self.on_change = None                       # fn(property, value): the headset changed something itself
        self.link.on_news = self._news

    def close(self) -> None:
        self.link.close()

    def _news(self, data: bytes) -> None:
        """(On the link's reading thread: nothing here may talk to the headset.)"""
        if len(data) >= 6 and data[1] == 0x00 and data[2] == 0x01 and data[3] == CONNECTED:
            self.software = self.lights_open = False                  # gone, or back driving itself
            if data[5]:
                self.redo.add("all")
            return
        if len(data) < 4 or data[1] != 0x01:
            return
        if data[2] == 0x01 and len(data) >= 6 and data[3] == WORN:  # (iCUE writes the lights again)
            self.redo.add("light")
        if data[2] == 0x02:
            down = data[3] & ~self.buttons
            self.buttons = data[3]
            if down & MUTE_BUTTON and self.on_button:
                self.on_button("mute")
        elif data[2] == 0x01 and len(data) >= 9 and self.on_change:
            self.on_change(data[3], int.from_bytes(data[5:9], "little"))

    def ask(self, who: int, cmd: int, args=b"") -> bytes:
        rep = report(who, cmd, args)
        with self.lock:
            got = self.link.exchange(rep)
        if got is None:
            self.software = self.lights_open = False
            raise Asleep(self.model.name)
        if got[3] != 0:
            if cmd != PING and self.here():
                raise Unsupported(f"{cmd:#04x} {bytes(args).hex()}: {got[3]:#04x}")
            self.software = self.lights_open = False
            raise Asleep(self.model.name)
        return got[4:]

    def here(self) -> bool:
        """The headset is on and in reach."""
        try:
            self.ask(HEADSET, PING)
            return True
        except Asleep:
            return False

    def still_here(self) -> None:
        """What iCUE sends every 24 s, to the receiver and the headset."""
        self.ask(RECEIVER, PING)
        self.ask(HEADSET, PING)

    def get(self, prop: int) -> int:
        return int.from_bytes(self.ask(HEADSET, GET, bytes([prop, 0]))[:4], "little")

    def set(self, prop: int, value: int) -> None:
        self.ask(HEADSET, SET, bytes([prop, 0]) + int(value).to_bytes(4, "little"))

    # ---------------- what it is (not asked: its serial and firmware weren't in the recordings)
    def serial(self) -> str:
        raise Unsupported("serial")

    def firmware(self) -> str:
        raise Unsupported("firmware")

    # ---------------- battery and sleep
    def battery(self) -> tuple:
        """(percent, charging)."""
        level = max(0, min(100, round(self.get(BATTERY) / 10)))
        return level, self.get(BATTERY_STATE) == 1

    def sleep(self) -> int:
        """Minutes without sound before it sleeps; 0 for never."""
        if not self.get(SLEEP_ON):
            return 0
        return max(1, round(self.get(SLEEP_AFTER) / 60000))

    def set_sleep(self, minutes: int) -> None:
        minutes = int(minutes)
        if minutes <= 0:
            self.set(SLEEP_ON, 0)
            return
        self.set(SLEEP_ON, 1)                                         # (iCUE's order)
        self.set(SLEEP_AFTER, max(1, min(120, minutes)) * 60000)

    # ---------------- sound
    def sidetone(self) -> int:
        return round(self.get(SIDETONE) / 10)

    def set_sidetone(self, percent: int) -> None:
        self.set(SIDETONE, max(0, min(100, int(percent))) * 10)

    def anc(self) -> str:
        v = self.get(ANC)
        return next((k for k, n in ANC_MODES.items() if n == v), "off")

    def set_anc(self, mode: str) -> None:
        if mode not in ANC_MODES:
            raise ValueError("off, on or transparency")
        self.set(ANC, ANC_MODES[mode])

    def prompts(self) -> bool:
        return self.get(PROMPTS) != 0

    def set_prompts(self, on: bool) -> None:
        self.set(PROMPTS, 2 if on else 0)

    # ---------------- lighting
    def brightness(self) -> int:
        return round(self.get(BRIGHTNESS) / 10)

    def set_brightness(self, percent: int) -> None:
        self.set(BRIGHTNESS, max(0, min(100, int(percent))) * 10)

    def driven(self) -> bool:
        """The computer has the lights (whichever program took them)."""
        return self.get(MODE) == SOFTWARE

    def take_lights(self) -> None:
        if not self.software:
            self.set(MODE, SOFTWARE)
            self.software = True
        if not self.lights_open:
            try:
                self.ask(HEADSET, OPEN, bytes([LIGHT_HANDLE, LIGHTING]))
            except Unsupported:                                       # still open from before: close it, open it again
                self.ask(HEADSET, CLOSE, bytes([0x01, LIGHT_HANDLE]))
                self.ask(HEADSET, OPEN, bytes([LIGHT_HANDLE, LIGHTING]))
            self.lights_open = True

    def give_back(self) -> None:
        """The headset runs its own lights (and its own mute button) again."""
        if self.lights_open:
            try:
                self.ask(HEADSET, CLOSE, bytes([0x01, LIGHT_HANDLE]))
            except Unsupported:
                pass
            self.lights_open = False
        self.set(MODE, HARDWARE)
        self.software = False

    def colours(self, cols) -> None:
        data = COLOURS + b"".join(rgb(c) for c in (list(cols) + [(0, 0, 0)] * self.model.leds)[:self.model.leds])
        self.ask(HEADSET, WRITE, bytes([LIGHT_HANDLE]) + len(data).to_bytes(4, "little") + data)

    def set_effect(self, name: str, colours=(), speed: int = 2, direction: int = 1) -> None:
        """own: the headset's own lighting. static: one colour. none: dark."""
        if name not in self.model.effects:
            raise ValueError(f"{self.model.name} has no {name} lighting")
        if name == "own":
            if self.software or self.driven():
                self.give_back()
            return
        self.take_lights()
        c = (colours[0] if colours else "#FFFFFF") if name == "static" else (0, 0, 0)
        self.colours([c] * self.model.leds)

    def frame(self, rows, show: bool = True) -> None:
        raise Unsupported("frames")


# ---------------------------------------------------------------------------------------------- a pretend one
class Fake:
    """Answers reports the way the Virtuoso Max did in the recordings, with state of its own. For tests and demo
    mode: Device(Found(pid, MODELS[pid], "fake", "fake"), Fake())."""

    def __init__(self, battery: int = 650, charging: bool = False, asleep: bool = False):
        self.props = {BRIGHTNESS: 500, MODE: HARDWARE, SLEEP_ON: 1, SLEEP_AFTER: 300000, BATTERY: battery,
                      BATTERY_STATE: 1 if charging else 2, SIDETONE: 500, CABLE: 1 if charging else 0, ANC: 0, PROMPTS: 2}
        self.asleep = asleep
        self.handles = set()
        self.lights = []
        self.sent = []
        self.on_news = None
        self.alive = True

    def close(self) -> None:
        self.alive = False

    def press(self, buttons: int) -> None:
        if self.on_news:
            self.on_news(bytes([0x03, 0x01, 0x02, buttons]) + bytes(LEN - 4))

    def power_cycle(self) -> None:
        """Off and on again: it comes back driving its own lights, as the Virtuoso Max did."""
        self.props[MODE], self.handles, self.lights = HARDWARE, set(), []
        if self.on_news:
            self.on_news(bytes([0x03, 0x00, 0x01, CONNECTED, 0x00, 0x00]) + bytes(LEN - 6))
            self.on_news(bytes([0x03, 0x00, 0x01, CONNECTED, 0x00, 0x02]) + bytes(LEN - 6))

    def exchange(self, rep: bytes, timeout: float = 0.6):
        if not self.alive:
            raise OSError(errno.ENODEV, "unplugged")
        if len(rep) != LEN or rep[0] != 0x02:
            raise OSError(errno.EIO, "bad report")
        self.sent.append(rep)
        who, cmd, a = rep[1], rep[2], rep[3:]
        status, data = 0, b""
        if who == HEADSET and self.asleep:
            status = 0x03
        elif cmd == PING:
            pass
        elif cmd == GET:
            if a[0] in self.props:
                data = self.props[a[0]].to_bytes(4, "little")
            else:
                status = 0x05
        elif cmd == SET:
            v = int.from_bytes(a[2:6], "little")
            ok = {MODE: (1, 2), ANC: (0, 1, 2), SLEEP_ON: (0, 1), PROMPTS: (0, 1, 2)}.get(a[0])
            if a[0] not in self.props or a[0] in (BATTERY, BATTERY_STATE, CABLE) or (ok and v not in ok) or v > 3600000:
                status = 0x05
            else:
                self.props[a[0]] = v
                if a[0] == MODE and v == HARDWARE:
                    self.handles.clear()
        elif cmd == OPEN:
            if a[1] != LIGHTING:
                status = 0x01
            elif self.props[MODE] != SOFTWARE or a[0] in self.handles:
                status = 0x03
            else:
                self.handles.add(a[0])
        elif cmd == CLOSE:
            if a[1] in self.handles:
                self.handles.discard(a[1])
            else:
                status = 0x03
        elif cmd == WRITE:
            n = int.from_bytes(a[1:5], "little")
            body = a[5:5 + n]
            if a[0] not in self.handles or body[:2] != COLOURS:
                status = 0x03
            else:
                self.lights = ["#%02X%02X%02X" % tuple(body[2 + 3 * i:5 + 3 * i]) for i in range((n - 2) // 3)]
        else:
            status = 0x05
        out = bytearray(LEN)
        out[0], out[1], out[2], out[3] = 0x01, who - 8, cmd, status
        out[4:4 + len(data)] = data
        return bytes(out)


def fake_device(pid: int = 0x2A02, **kw) -> Device:
    return Device(Found(pid, MODELS[pid], "fake", "fake"), Fake(**kw))
