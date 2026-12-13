"""Frame times: how long each of a game's frames took (ms), summed up, drawn and kept as test runs.

The shell records them (Super+Alt+R, or the game bar): every frame of the game in front, as Huginn's compositor
counted it, with the graphics card's and processor's readings once a second. A run is a .csv in Documents › Game
Tests, in MangoHud's columns (a line about the computer, then a line a frame), and Valhalla's Testing page reads it
back, and MangoHud's own logs too.

    summary(ms)              what a run comes to: frames, seconds, frames a second on average, the 1% and 0.1%
                             lows, the usual and the longest frame, and the hitches
    graph(ms, points)        frame times thinned for drawing, by time: each point the longest frame of its share, so
                             no hitch is lost however long the run
    compare(a, b)            two summaries side by side: what changed, and whether that's better
    RunWriter                a run being recorded (.part until it's finished)
    read_run(path)           a run back: its frame times, readings and the line about the computer

The lows are the usual ones: "1% low" is the frame rate the slowest 1% of frames ran at (1000 over the 99th
percentile frame time). A hitch is a frame that took more than twice as long as the usual one (the median) and at
least 5 ms longer: what's felt as a stutter.
"""
from __future__ import annotations

import csv
import io
import json
import math
import os
import platform
import re
import time
from pathlib import Path

COLUMNS = ["fps", "frametime", "cpu_load", "gpu_load", "cpu_temp", "gpu_temp", "gpu_core_clock", "gpu_mem_clock",
           "gpu_vram_used", "gpu_power", "ram_used", "swap_used", "process_rss", "elapsed"]
SYSTEM = ["os", "cpu", "gpu", "ram", "kernel", "driver", "cpuscheduler"]
BREAK_MS = 2000.0              # a longer gap is the game paused or hidden, not a frame: it isn't counted


def testing_on(setting: str = "auto", home: Path = None) -> bool:
    """Whether the game testing tools show (the game bar's Record a Test Run, Capture a Bug and Keep the Last 30
    Seconds, Valhalla's Testing page): Settings › Desktop › Game testing tools says on or off; automatic (the
    default) means on for someone who makes games here, and off for everyone else, so players aren't shown studio
    tools. Making games: Godot from Godot Manager, Godot's own project list (made the first time Godot is opened, so
    a Godot that's merely installed says nothing), Unreal found by Forge, a game project among Forge's recent ones,
    or anything these tools have already made. The keys work regardless, unless it's Off."""
    if setting in ("on", "true"):
        return True
    if setting in ("off", "false"):
        return False
    if home is not None:                                  # (someone else's home: its own folders, not this session's)
        home = Path(home)
        data, conf, docs = home / ".local/share", home / ".config", home / "Documents"
    else:
        home = Path.home()
        data = Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share")
        conf = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
        docs = documents()
    try:
        if any((data / "huginn/godot").glob("*/")) or (conf / "godot/projects.cfg").is_file():
            return True
        try:
            if json.loads((conf / "huginn/code-build.json").read_text(encoding="utf-8")).get("unreal"):
                return True
        except (OSError, ValueError, AttributeError):
            pass
        try:
            for r in (json.loads((data / "huginn/code.json").read_text(encoding="utf-8")).get("recent") or [])[:20]:
                d = Path(r)
                if (d / "project.godot").is_file() or (d / ".huginn-ship.json").is_file() or any(d.glob("*.uproject")):
                    return True
        except (OSError, ValueError, AttributeError, TypeError):
            pass
        made = [docs / "Game Tests", docs / "Bug Reports", data / "huginn/proton-tests", data / "huginn/deck"]
        return any(d.is_dir() and any(d.iterdir()) for d in made)
    except OSError:
        return False


def runs_dir() -> Path:
    return documents() / "Game Tests"


def documents() -> Path:
    try:
        for line in (Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "user-dirs.dirs").read_text().splitlines():
            if line.startswith("XDG_DOCUMENTS_DIR="):
                return Path(line.split("=", 1)[1].strip().strip('"').replace("$HOME", str(Path.home())))
    except OSError:
        pass
    return Path.home() / "Documents"


# ------------------------------------------------------------------------------------------------ the figures
def _pct(sorted_ms: list, p: float) -> float:
    """The p-th percentile (nearest rank) of frame times already sorted."""
    if not sorted_ms:
        return 0.0
    k = max(0, min(len(sorted_ms) - 1, math.ceil(p / 100.0 * len(sorted_ms) - 1e-9) - 1))
    return sorted_ms[k]


def hitch_line(median: float) -> float:
    return max(2 * median, median + 5)


def summary(ms: list) -> dict:
    """Frames, seconds, fps (on average), low1 and low01 (fps), median and worst (ms), hitches (and a minute's
    worth), steady (the share of frames within half again of the usual one, %)."""
    ms = [float(m) for m in ms if 0 < float(m) < BREAK_MS]
    if not ms:
        return {"frames": 0, "seconds": 0.0, "fps": 0.0, "low1": 0.0, "low01": 0.0, "median": 0.0, "worst": 0.0, "hitches": 0, "hitchesPerMin": 0.0, "steady": 0}
    total = sum(ms)
    order = sorted(ms)
    median = _pct(order, 50)
    line = hitch_line(median)
    hitches = sum(1 for m in ms if m > line)
    steady = sum(1 for m in ms if m <= median * 1.5)
    seconds = total / 1000.0
    return {
        "frames": len(ms), "seconds": round(seconds, 1), "fps": round(len(ms) / seconds, 1) if seconds else 0.0,
        "low1": round(1000.0 / _pct(order, 99), 1), "low01": round(1000.0 / _pct(order, 99.9), 1),
        "median": round(median, 2), "worst": round(order[-1], 1), "hitches": hitches,
        "hitchesPerMin": round(hitches / (seconds / 60.0), 1) if seconds >= 1 else float(hitches),
        "steady": round(100.0 * steady / len(ms)),
    }


def graph(ms: list, points: int = 300) -> list:
    """Frame times for a chart: `points` values evenly spread over the run's time, each the longest frame that ended
    in its share (a share no frame ended in carries the one before)."""
    ms = [float(m) for m in ms if 0 < float(m) < BREAK_MS]
    if not ms or points <= 0:
        return []
    if len(ms) <= points:
        return [round(m, 2) for m in ms]
    total = sum(ms)
    out = [0.0] * points
    at = 0.0
    for m in ms:
        at += m
        k = min(points - 1, int(at / total * points))
        if m > out[k]:
            out[k] = m
    for k in range(points):
        if out[k] == 0.0:
            out[k] = out[k - 1] if k else ms[0]
    return [round(v, 2) for v in out]


def compare(a: dict, b: dict) -> list:
    """Run b against run a: [{key, name, a, b, change (%, for rates; ms for times; count for hitches), better}]."""
    rows = []
    for key, name, higher_better in (("fps", "Average", True), ("low1", "1% low", True), ("low01", "0.1% low", True),
                                     ("median", "Usual frame", False), ("worst", "Longest frame", False), ("hitchesPerMin", "Hitches a minute", False)):
        va, vb = float(a.get(key) or 0), float(b.get(key) or 0)
        if key in ("fps", "low1", "low01"):
            change = round(100.0 * (vb - va) / va, 1) if va else 0.0
        else:
            change = round(vb - va, 2)
        same = abs(change) < (1.0 if key in ("fps", "low1", "low01") else 0.05)
        rows.append({"key": key, "name": name, "a": va, "b": vb, "change": change,
                     "better": None if same else ((vb > va) == higher_better)})
    return rows


# ------------------------------------------------------------------------------------------------ keeping a run
def system_line(gpu_name: str = "", driver: str = "") -> dict:
    """The line about the computer at the top of a run (MangoHud's first two lines)."""
    os_name = ""
    try:
        for line in Path("/etc/os-release").read_text().splitlines():
            if line.startswith("PRETTY_NAME="):
                os_name = line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    cpu = ""
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                cpu = line.split(":", 1)[1].strip()
                break
    except OSError:
        pass
    ram = 0
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                ram = int(line.split()[1])
    except (OSError, ValueError, IndexError):
        pass
    return {"os": os_name, "cpu": cpu, "gpu": gpu_name, "ram": str(ram), "kernel": platform.release(), "driver": driver, "cpuscheduler": ""}


def safe_name(text: str) -> str:
    text = re.sub(r"[\x00-\x1f/\\:*?\"<>|]+", " ", text or "").strip(" .")
    return re.sub(r"\s+", " ", text)[:60] or "Game"


def run_path(app: str, when: float | None = None, folder: Path | None = None) -> Path:
    folder = folder or runs_dir()
    stamp = time.strftime("%Y-%m-%d %H.%M.%S", time.localtime(when or time.time()))
    path = folder / f"{safe_name(app)} {stamp}.csv"
    n = 2
    while path.exists():
        path = folder / f"{safe_name(app)} {stamp} ({n}).csv"
        n += 1
    return path


class RunWriter:
    """A run being written: `add(ms_list, readings)` as frames arrive, `finish()` puts it in place (the file reads
    "….csv.part" until then, so a run cut short by a crash isn't mistaken for a whole one)."""

    def __init__(self, path: Path, system: dict):
        self.path = Path(path)
        self.part = self.path.with_name(self.path.name + ".part")
        self.part.parent.mkdir(parents=True, exist_ok=True)
        self._f = open(self.part, "w", encoding="utf-8", newline="")
        self._w = csv.writer(self._f, lineterminator="\n")
        self._w.writerow(SYSTEM)
        self._w.writerow([system.get(k, "") for k in SYSTEM])
        self._w.writerow(COLUMNS)
        self.elapsed_ns = 0
        self.ms = []

    def add(self, gaps: list, readings: dict | None = None) -> None:
        r = readings or {}
        gpu, cpu = r.get("gpu") or {}, r.get("cpu") or {}

        def v(x):
            return "" if x is None else x
        tail = [v(cpu.get("load")), v(gpu.get("load")), v(cpu.get("temp")), v(gpu.get("temp")),
                v(round(gpu["ghz"] * 1000) if gpu.get("ghz") else None), "", v(gpu.get("memUsed")), v(gpu.get("watts")),
                v(cpu.get("memUsed")), "", ""]
        for m in gaps:
            m = float(m)
            if not 0 < m < BREAK_MS:
                continue
            self.elapsed_ns += int(m * 1e6)
            self.ms.append(m)
            self._w.writerow([round(1000.0 / m, 1), round(m, 3)] + tail + [self.elapsed_ns])
        self._f.flush()                                  # (once a second: a run cut short by a crash keeps what it had)

    def finish(self) -> Path:
        self._f.close()
        if not self.ms:
            self.part.unlink(missing_ok=True)
            return Path()
        os.replace(self.part, self.path)
        return self.path

    def drop(self) -> None:
        try:
            self._f.close()
        finally:
            self.part.unlink(missing_ok=True)


def read_run(path) -> dict:
    """A run (ours, or MangoHud's log): {"ms": [...], "system": {...}, "gpuLoad", "gpuTemp", "cpuLoad", "vram"
    (averages and highs of the readings, where it has them)}. Raises ValueError when it isn't a run."""
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    head = next((i for i, line in enumerate(lines[:40]) if line.replace(" ", "").lower().startswith("fps,frametime")), -1)
    if head < 0:
        raise ValueError("This isn't a record of frame times.")
    system = {}
    for i in range(max(0, head - 3), head):            # "os,cpu,…" and its values, just above
        if lines[i].lower().startswith("os,") and i + 1 < head:
            keys = next(csv.reader([lines[i]]))
            vals = next(csv.reader([lines[i + 1]]))
            system = {k.strip(): (vals[n].strip() if n < len(vals) else "") for n, k in enumerate(keys)}
    reader = csv.reader(io.StringIO("\n".join(lines[head:])))
    cols = [c.strip().lower() for c in next(reader)]
    at = {c: n for n, c in enumerate(cols)}
    ms, gload, gtemp, cload, vram = [], [], [], [], []

    def num(row, key):
        n = at.get(key)
        if n is None or n >= len(row) or not row[n].strip():
            return None
        try:
            return float(row[n])
        except ValueError:
            return None
    for row in reader:
        m = num(row, "frametime")
        if m is None:
            continue
        ms.append(m)
        for key, into in (("gpu_load", gload), ("gpu_temp", gtemp), ("cpu_load", cload), ("gpu_vram_used", vram)):
            x = num(row, key)
            if x is not None:
                into.append(x)
    if not ms:
        raise ValueError("There are no frames in it.")

    def avg(x):
        return round(sum(x) / len(x)) if x else None
    return {"ms": ms, "system": system, "gpuLoad": avg(gload), "gpuTemp": round(max(gtemp)) if gtemp else None,
            "cpuLoad": avg(cload), "vram": round(max(vram), 1) if vram else None}


def describe(s: dict) -> str:
    """A run in a line: "2 min 14 s · 87 fps on average · 1% low 61"."""
    secs = int(s.get("seconds") or 0)
    took = (f"{secs // 60} min" + (f" {secs % 60} s" if secs % 60 else "")) if secs >= 60 else f"{secs} s"
    bits = [took, f"{s.get('fps', 0):g} fps on average", f"1% low {s.get('low1', 0):g}"]
    if s.get("hitches"):
        bits.append(f"{s['hitches']} hitch" + ("" if s["hitches"] == 1 else "es"))
    return " · ".join(bits)
