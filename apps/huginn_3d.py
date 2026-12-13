"""3D sound for headphones (Settings › Sound, and the Control Centre). It's a 7.1.4 sink in which each speaker is
heard through a dummy head's ears from where it would stand (SADIE's KU100: /usr/share/huginn/spatial). It's only
ever in front of headphones. This follows which output is in use, and tells WirePlumber (through the "filters"
metadata) to put the filter in front of it when it's headphones and to leave it out otherwise.

    huginn_3d.py run       the service (huginn-3d.service, the person's own): the filter chain, and following the output
    huginn_3d.py on|off    switch it on (enable and start the service) or off
    huginn_3d.py status    as JSON: on, active (heard now), headphones (the output in use is), output (its name)
"""
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

CONF = "/usr/share/huginn/spatial/huginn-3d.conf"
NODE = "huginn_3d"                                       # the filter's sink (capture.props in CONF)
UNIT = "huginn-3d.service"
HEADPHONE_FORMS = ("headphone", "headphones", "headset", "hands-free", "handsfree", "earbuds")
HEADPHONE_PORTS = ("headphones", "headset")


def runtime_file() -> Path:
    return Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "huginn-3d.json"


def run(argv: list, timeout: float = 5) -> tuple:
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout
    except (OSError, subprocess.TimeoutExpired) as err:
        return 1, str(err)


RUN = run                                                # tests put a stand-in here


# ---------------------------------------------------------------------------------------------- which output, is it headphones
def is_headphones(sink: dict) -> bool:
    """Headphones or a headset: by the device's form, its icon, or (one sound card's jack) the port in use."""
    props = sink.get("properties") or {}
    form = (props.get("device.form_factor") or props.get("device.form-factor") or "").lower()
    if form in HEADPHONE_FORMS:
        return True
    if form in ("speaker", "tv", "car", "hifi", "computer", "internal") and props.get("device.api") == "bluez5":
        return False
    icon = (props.get("device.icon_name") or props.get("device.icon-name") or "").lower()
    if any(w in icon for w in ("headphone", "headset")):
        return True
    port = next((p for p in sink.get("ports") or [] if p.get("name") == sink.get("active_port")), None)
    if port:
        kind = (port.get("type") or "").lower()
        if kind in HEADPHONE_PORTS or any(w in (port.get("name") or "").lower() for w in HEADPHONE_PORTS):
            return True
    return False


def real_target(sink: dict, sinks: list) -> str:
    """The node the filter goes in front of. WirePlumber's own Bluetooth loopback (headsets that also have a
    microphone) is a filter itself, which can't be a target: then it's the device node behind it."""
    props = sink.get("properties") or {}
    if str(props.get("bluez5.sink-loopback", "")).lower() == "true":
        for other in sinks:
            p = other.get("properties") or {}
            if p.get("device.id") == props.get("device.id") and str(p.get("bluez5.sink-loopback", "")).lower() != "true" and other.get("name") != NODE:
                return other.get("name", "")
    return sink.get("name", "")


def choose(default: str, sinks: list) -> dict:
    """What 3D sound should do for the output in use: {"target": node name or "", "headphones", "output"}."""
    sink = next((s for s in sinks if s.get("name") == default), None)
    if sink is None or sink.get("name") == NODE:
        return {"target": "", "headphones": False, "output": ""}
    phones = is_headphones(sink)
    return {"target": real_target(sink, sinks) if phones else "", "headphones": phones, "output": sink.get("description") or sink.get("name", "")}


def read_output() -> dict:
    _code, default = RUN(["pactl", "get-default-sink"])
    _code, text = RUN(["pactl", "-f", "json", "list", "sinks"])
    try:
        sinks = json.loads(text or "[]")
    except ValueError:
        sinks = []
    return choose(default.strip(), sinks if isinstance(sinks, list) else [])


def filter_id() -> int:
    """PipeWire's id of the filter's sink, or -1 while it isn't there."""
    code, text = RUN(["pw-dump", "-N"], 10)
    try:
        objects = json.loads(text) if code == 0 else []
    except ValueError:
        return -1
    for o in objects:
        props = ((o.get("info") or {}).get("props") or {}) if isinstance(o, dict) else {}
        if o.get("type") == "PipeWire:Interface:Node" and props.get("node.name") == NODE:
            return int(o["id"])
    return -1


def steer(node: int, target: str) -> bool:
    """Tell WirePlumber: in front of `target`, or (no target) left out."""
    ok = True
    if target:
        ok = RUN(["pw-metadata", "-n", "filters", str(node), "filter.smart.target", json.dumps({"node.name": target}), "Spa:String:JSON"])[0] == 0
    return ok and RUN(["pw-metadata", "-n", "filters", str(node), "filter.smart.disabled", "false" if target else "true", "Spa:String:JSON"])[0] == 0


def write_runtime(state: dict) -> None:
    f = runtime_file()
    try:
        import huginn_store
        huginn_store.write_json(f, state, mode=None)
    except OSError:
        pass


# ---------------------------------------------------------------------------------------------- the service
class Service:
    def __init__(self):
        self.chain = None
        self.node = -1
        self.applied = None
        self.wake = threading.Event()
        self.stopping = False

    def start_chain(self) -> None:
        self.chain = subprocess.Popen(["pipewire", "-c", CONF], stdin=subprocess.DEVNULL)

    def follow(self) -> None:
        """pactl's events: anything about sinks or the server (the default changing) means a look again."""
        while not self.stopping:
            try:
                p = subprocess.Popen(["pactl", "subscribe"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            except OSError:
                time.sleep(5)
                continue
            for line in p.stdout:
                if re.search(r"on (sink|server|card) ", line):
                    self.wake.set()
            p.wait()
            time.sleep(1)                                # (PipeWire restarting: the service restarts with it anyway)

    def update(self) -> None:
        if self.node < 0:
            self.node = filter_id()
            self.applied = None
        if self.node < 0:
            return
        want = read_output()
        if want != self.applied:
            if steer(self.node, want["target"]):
                self.applied = want
            else:
                self.node = -1                           # (gone or not yet there: found again next time)
        write_runtime({"active": bool(want["target"]) and self.node >= 0, "headphones": want["headphones"], "output": want["output"]})

    def stop(self, *_a) -> None:
        self.stopping = True
        self.wake.set()

    def run(self) -> int:
        signal.signal(signal.SIGTERM, self.stop)
        signal.signal(signal.SIGINT, self.stop)
        self.start_chain()
        threading.Thread(target=self.follow, daemon=True).start()
        while not self.stopping:
            if self.chain.poll() is not None:
                print(f"huginn-3d: the filter chain stopped ({self.chain.returncode})", file=sys.stderr)
                write_runtime({"active": False, "headphones": False, "output": ""})
                return 1
            self.update()
            self.wake.wait(2 if self.node < 0 else 20)
            time.sleep(0.3)                              # (a burst of events is one look)
            self.wake.clear()
        self.chain.terminate()
        try:
            self.chain.wait(5)
        except subprocess.TimeoutExpired:
            self.chain.kill()
        write_runtime({"active": False, "headphones": False, "output": ""})
        return 0


# ---------------------------------------------------------------------------------------------- switching, and what it's doing
def is_on() -> bool:
    return RUN(["systemctl", "--user", "is-enabled", UNIT])[1].strip() == "enabled"


def status() -> dict:
    on = is_on()
    try:
        live = json.loads(runtime_file().read_text()) if on else {}
    except (OSError, ValueError):
        live = {}
    return {"on": on, "active": bool(live.get("active")), "headphones": bool(live.get("headphones")), "output": live.get("output", "")}


def switch(on: bool) -> int:
    code, text = RUN(["systemctl", "--user", "enable" if on else "disable", "--now", UNIT], 30)
    if code != 0:
        print(f"huginn-3d: {text.strip() or 'systemctl said no'}", file=sys.stderr)
    return code


def main(argv: list) -> int:
    if argv[1:] == ["run"]:
        return Service().run()
    if argv[1:] in (["on"], ["off"]):
        return switch(argv[1] == "on")
    if argv[1:] == ["status"]:
        print(json.dumps(status()))
        return 0
    print("usage: huginn_3d.py run | on | off | status", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
