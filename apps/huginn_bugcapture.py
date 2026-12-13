"""A bug report, from one key (Super+Alt+B, or Capture a Bug in the game bar): a folder in Documents › Bug Reports
with what a developer needs to see the bug, and a .zip of it beside it to attach to the report.

    clip.mp4           the screen's last 30 seconds, when Keep the Last 30 Seconds was on (huginn_screencast --ring):
                       H.264, so it plays in any bug tracker (clip.webm on a computer that can't make one)
    screen.png         the game's screen as it was
    frame-times.csv    the game's frames over the last half minute (MangoHud's columns, huginn_frametimes)
    logs/              the game's own logs that it wrote to since it started: Godot's, Unreal's, Unity's, Proton's
                       and Wine's, Valhalla's record of its output; the last 2 MB of each
    system.txt         the game (its program, how long it had run, Proton and its prefix) and this computer: Huginn
                       OS, the kernel, processor, memory, graphics card and driver, Vulkan, the screens
    note.txt           what you write about it, in Valhalla › Testing › Bug Reports
    report.json        the same, for Valhalla

As in a problem report, your name, user name and computer's name, network names, addresses and e-mail addresses are
replaced in the text files (huginn_report.Scrubber); nothing else of yours is copied.

    huginn_bugcapture.py --app NAME [--pid N] [--screen NAME] [--frames FILE] [--ring DIR --seconds 30]

prints one line of JSON: {"folder", "zip", "app", "clip", "seconds", "picture", "logs"} (or "ERROR: …"). It runs at
a low priority, apart from the shell, so the game doesn't stutter while it's put together.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import huginn_frametimes as ft  # noqa: E402

LOG_TAIL = 2_000_000
MAX_LOGS = 12
LOG_NAMES = re.compile(r"(\.log|\.txt)$|^Player\.log$|^output$", re.I)


def reports_dir() -> Path:
    return ft.documents() / "Bug Reports"


# ------------------------------------------------------------------------------------------- the game's process
def process_info(pid: int, proc: Path = Path("/proc")) -> dict:
    """What the window's process says about itself: its program, command line, folder, when it started, and the
    environment that tells Proton and Steam apart (WINEPREFIX, STEAM_COMPAT_DATA_PATH, PROTONPATH, the app's ID)."""
    out = {"pid": pid, "exe": "", "cmdline": [], "cwd": "", "started": 0.0, "env": {}}
    if pid <= 0:
        return out
    d = proc / str(pid)
    try:
        out["exe"] = os.readlink(d / "exe")
    except OSError:
        pass
    try:
        out["cmdline"] = [a for a in (d / "cmdline").read_bytes().decode("utf-8", "replace").split("\0") if a]
    except OSError:
        pass
    try:
        out["cwd"] = os.readlink(d / "cwd")
    except OSError:
        pass
    try:
        ticks = int((d / "stat").read_text().rsplit(")", 1)[1].split()[19])
        boot = next(float(line.split()[1]) for line in (proc / "stat").read_text().splitlines() if line.startswith("btime"))
        out["started"] = boot + ticks / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError, StopIteration):
        pass
    try:
        for item in (d / "environ").read_bytes().decode("utf-8", "replace").split("\0"):
            k, _, v = item.partition("=")
            if k in ("WINEPREFIX", "STEAM_COMPAT_DATA_PATH", "PROTONPATH", "PROTON_LOG_DIR", "SteamAppId", "SteamGameId", "STEAM_COMPAT_TOOL_PATHS", "GAMEID"):
                out["env"][k] = v
    except OSError:
        pass
    return out


def prefix_of(info: dict) -> Path | None:
    env = info.get("env") or {}
    if env.get("WINEPREFIX"):
        return Path(env["WINEPREFIX"])
    if env.get("STEAM_COMPAT_DATA_PATH"):
        return Path(env["STEAM_COMPAT_DATA_PATH"]) / "pfx"
    return None


def proton_of(info: dict) -> str:
    env = info.get("env") or {}
    for key in ("PROTONPATH", "STEAM_COMPAT_TOOL_PATHS"):
        if env.get(key):
            return Path(env[key].split(":")[0]).name.replace("_", " ")
    for word in [info.get("exe", "")] + list(info.get("cmdline") or [])[:3]:
        m = re.search(r"/(Proton[^/]*|GE-Proton[^/]*)/", word)
        if m:
            return m.group(1).replace("_", " ")
    return ""


# ------------------------------------------------------------------------------------------- its logs
def _walk(folder: Path, depth: int, budget: list, since: float, found: list) -> None:
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return
    for e in entries:
        budget[0] -= 1
        if budget[0] <= 0 or len(found) >= MAX_LOGS * 3:
            return
        try:
            if e.is_symlink():
                continue
            if e.is_dir():
                if depth > 0 and not e.name.startswith(".") and e.name not in ("node_modules", "shadercache", "compatdata", "Intermediate", "DerivedDataCache", "Content", "Paks"):
                    _walk(Path(e.path), depth - 1, budget, since, found)
            elif LOG_NAMES.search(e.name):
                st = e.stat()
                if st.st_mtime >= since and st.st_size > 0:
                    found.append(Path(e.path))
        except OSError:
            continue


def find_logs(info: dict, home: Path = None, now: float = None) -> list:
    """The log files the game wrote to while it ran: newest first, at most MAX_LOGS."""
    home = Path(home or Path.home())
    now = now or time.time()
    since = (info.get("started") or (now - 3600)) - 5
    places = []                                          # (folder, how deep)
    for p in (info.get("cwd"), os.path.dirname(info.get("exe") or "")):
        if p and p not in ("/", str(home)) and not p.startswith(("/usr", "/proc")):
            places.append((Path(p), 4))
    for arg in (info.get("cmdline") or [])[:4]:          # a Windows game's own .exe (Z:\\…), or a Linux game's path
        a = arg.replace("\\", "/")
        if a.lower().startswith("z:/"):
            a = a[2:]
        if a.startswith("/") and os.path.isfile(a) and os.path.dirname(a) not in ("/usr/bin", "/bin"):
            places.append((Path(a).parent, 4))
    places += [(home / ".local/share/godot/app_userdata", 3), (home / ".config/unity3d", 3), (home / ".local/share/huginn/games/logs", 0)]
    pfx = prefix_of(info)
    if pfx:
        user = pfx / "drive_c/users/steamuser"
        places += [(user / "AppData/Local", 4), (user / "AppData/LocalLow", 4), (user / "AppData/Roaming", 3), (user / "Documents", 3)]
    found, budget = [], [20000]
    for folder, depth in places:
        if folder.is_dir():
            _walk(folder, depth, budget, since, found)
    # Proton's own log (PROTON_LOG=1): steam-<id>.log in PROTON_LOG_DIR, else the home folder
    log_dir = Path((info.get("env") or {}).get("PROTON_LOG_DIR") or home)
    try:
        found += [f for f in log_dir.glob("steam-*.log") if f.is_file() and f.stat().st_mtime >= since]
    except OSError:
        pass
    keep = []
    for f in set(found):
        try:
            keep.append((f.stat().st_mtime, f))
        except OSError:
            continue
    keep.sort(key=lambda t: -t[0])
    return [f for _t, f in keep if f.suffix.lower() == ".log" or "log" in f.name.lower()][:MAX_LOGS]


def tail(path: Path, size: int = LOG_TAIL) -> str:
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            end = f.tell()
            f.seek(max(0, end - size))
            data = f.read()
        text = data.decode("utf-8", "replace")
        return ("[the start is left out: this is the last part]\n" + text.split("\n", 1)[-1]) if end > size else text
    except OSError:
        return ""


# ------------------------------------------------------------------------------------------- the clip
def ffmpeg_has(encoder: str, run=subprocess.run) -> bool:
    try:
        return f" {encoder} " in run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False


def join_clip(ring: Path, seconds: int, folder: Path, run=subprocess.run) -> str:
    """The newest pieces of the kept screen, joined, their last `seconds` in `folder` as clip.mp4 (H.264 and AAC,
    which plays anywhere a bug tracker shows video): copied when the pieces are H.264 already, else made from the
    VP8 ones with x264 (FFmpeg has it, Ubuntu's or the one built at installation), at a low priority on two threads
    so the game hardly notices. When it can't be an MP4, clip.webm as recorded. The newest piece is still being
    written: it's copied first, and what's there so far is used. Returns the clip's name, or ""."""
    if not shutil.which("ffmpeg"):
        return ""
    try:                                                 # (splitmuxsink reuses its few names in turn: newest by time, not name)
        parts = [p for _t, p in sorted((p.stat().st_mtime, p) for p in Path(ring).glob("part*") if p.suffix in (".mkv", ".webm") and p.stat().st_size > 0)]
    except OSError:
        return ""
    if not parts:
        return ""
    ext = parts[-1].suffix
    parts = [p for p in parts if p.suffix == ext][-(-(-seconds // 5) + 1):]
    ff = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]
    with tempfile.TemporaryDirectory(dir=str(folder)) as t:
        copies = []
        for i, p in enumerate(parts):
            c = Path(t) / f"{i:03d}{ext}"
            try:
                shutil.copyfile(p, c)
            except OSError:
                continue
            copies.append(c)
        if not copies:
            return ""
        (Path(t) / "list.txt").write_text("".join(f"file '{c.name}'\n" for c in copies), encoding="utf-8")
        joined = Path(t) / f"joined{ext}"
        r = run(ff + ["-f", "concat", "-safe", "0", "-i", str(Path(t) / "list.txt"), "-c", "copy", str(joined)], capture_output=True, timeout=120)
        if r.returncode != 0 or not joined.is_file():
            return ""
        took = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(joined)], capture_output=True, text=True, timeout=30)
        try:
            length = float((took.stdout or "0").strip() or 0)
        except ValueError:
            length = 0.0
        start = ["-ss", f"{max(0.0, length - seconds):.2f}"]
        mp4 = folder / "clip.mp4"
        audio = ["-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(mp4)]
        if ext == ".mkv":                                 # H.264 already: only the sound becomes AAC
            r = run(ff + start + ["-i", str(joined), "-c:v", "copy"] + audio, capture_output=True, timeout=120)
        elif ffmpeg_has("libx264", run):
            r = run(["nice", "-n", "9"] + ff + start + ["-i", str(joined), "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
                                                        "-threads", "2"] + audio, capture_output=True, timeout=600)
        else:
            r = None
        if r is not None and r.returncode == 0 and mp4.is_file() and mp4.stat().st_size > 0:
            return mp4.name
        mp4.unlink(missing_ok=True)
        webm = folder / f"clip{ext}"
        r = run(ff + start + ["-i", str(joined), "-c", "copy", str(webm)], capture_output=True, timeout=120)
        return webm.name if r.returncode == 0 and webm.is_file() and webm.stat().st_size > 0 else ""


# ------------------------------------------------------------------------------------------- this computer
def graphics_devices(lspci: str) -> list:
    """The graphics cards in `lspci -nnk`, each with its driver lines."""
    out, cur = [], []
    for line in lspci.splitlines():
        if line[:1].strip():
            if cur:
                out.append("\n".join(cur))
            cur = [line] if re.search(r"VGA|3D controller|Display controller", line) else []
        elif cur:
            cur.append(line)
    if cur:
        out.append("\n".join(cur))
    return out


def compositor_displays() -> str:
    try:
        from gi.repository import Gio
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        return bus.call_sync("org.huginn.Compositor", "/org/huginn/Compositor", "org.huginn.Compositor", "Displays", None, None, 0, 3000, None).unpack()[0]
    except Exception:                                    # noqa: BLE001  (KWin's session, or none)
        return ""


def system_text(info: dict, app: str, frames: dict, now: float = None) -> str:
    import huginn_report as hr
    now = now or time.time()
    started = info.get("started") or 0
    game = [f"Window: {app}"]
    if info.get("pid"):
        game.append(f"Process: {info['pid']}  {' '.join(info.get('cmdline') or [])[:400]}")
        if info.get("exe"):
            game.append(f"Program: {info['exe']}")
        if info.get("cwd"):
            game.append(f"Folder: {info['cwd']}")
    if started:
        secs = int(now - started)
        game.append(f"Running for: {secs // 3600} h {secs % 3600 // 60} min {secs % 60} s" if secs >= 3600 else f"Running for: {secs // 60} min {secs % 60} s")
    proton, pfx = proton_of(info), prefix_of(info)
    if proton or pfx:
        game.append(f"Windows game, through {proton or 'Proton or Wine'}" + (f"; prefix {pfx}" if pfx else ""))
    env = info.get("env") or {}
    if env.get("SteamAppId") or env.get("SteamGameId"):
        game.append(f"Steam app: {env.get('SteamAppId') or env.get('SteamGameId')}")
    ms = frames.get("ms") or []
    if len(ms) >= 30:
        s = ft.summary(ms)
        game.append(f"Frames over the last {s['seconds']:g} s: {s['fps']:g} a second on average, 1% low {s['low1']:g}, longest {s['worst']:g} ms, "
                    f"{s['hitches']} hitch" + ("" if s["hitches"] == 1 else "es"))
    readings = []
    gpu, cpu = frames.get("gpu") or {}, frames.get("cpu") or {}
    if gpu:
        readings.append("Graphics card: " + ", ".join(x for x in [f"{gpu['load']}% busy" if "load" in gpu else "", f"{gpu['temp']}°C" if "temp" in gpu else "",
                                                                   f"{gpu['memUsed']} of {gpu['memTotal']} GB" if "memTotal" in gpu else "",
                                                                   f"{gpu['watts']} W" if "watts" in gpu else ""] if x))
    if cpu:
        readings.append("Processor: " + ", ".join(x for x in [f"{cpu['load']}% busy" if "load" in cpu else "", f"{cpu['temp']}°C" if "temp" in cpu else "",
                                                              f"memory {cpu['memUsed']} of {cpu['memTotal']} GB" if "memTotal" in cpu else ""] if x))
    gl = hr.run(["glxinfo", "-B"], 10) if shutil.which("glxinfo") else hr.run(["eglinfo", "-B"], 10)
    gl = "\n".join(line for line in gl.splitlines() if re.search(r"(renderer|version|vendor|Device|Video memory)", line))[:2000]
    gpus = "\n".join(graphics_devices(hr.run(["lspci", "-nnk"], 10)))
    screens = []
    try:
        for out in json.loads(compositor_displays() or "{}").get("outputs", []):
            if out.get("enabled"):
                mode = next((m for m in out.get("modes", []) if m.get("id") == out.get("currentModeId")), {})
                screens.append(f"{out.get('name')}: {mode.get('size', {}).get('width')}×{mode.get('size', {}).get('height')} at {round(mode.get('refreshRate', 0), 1)} Hz, scale {out.get('scale', 1)}")
    except (ValueError, AttributeError, TypeError):
        pass
    os_line = ""
    for line in hr.read("/etc/os-release").splitlines():
        if line.startswith("PRETTY_NAME="):
            os_line = line.split("=", 1)[1].strip('"')
    cpu_name = next((line.split(":", 1)[1].strip() for line in hr.read("/proc/cpuinfo").splitlines() if line.startswith("model name")), "")
    return "".join([
        hr.section("The game", "\n".join(game) + "\n"),
        hr.section("When it was captured", "\n".join(readings + [time.strftime("%Y-%m-%d %H:%M:%S %Z", time.localtime(now))]) + "\n"),
        hr.section("Sunna OS", os_line + "\n" + hr.run(["uname", "-r"], 5)),
        hr.section("Processor and memory", cpu_name + "\n" + hr.run(["free", "-h"], 5)),
        hr.section("Graphics", gpus + "\n" + gl + "\n"),
        hr.section("Vulkan", "\n".join(hr.run(["vulkaninfo", "--summary"], 15).splitlines()[:60]) + "\n"),
        hr.section("Screens", ("\n".join(screens) or "(only Sunna's own desktop says)") + "\n"),
    ])


# ------------------------------------------------------------------------------------------- putting it together
def project_of(start: str, up: int = 6) -> tuple:
    """The game project a folder is in (a Godot or Unreal one): (its folder, engine, name), or ("", "", "")."""
    try:
        d = Path(start).resolve()
    except (OSError, RuntimeError):
        return "", "", ""
    for _ in range(up):
        if (d / "project.godot").is_file():
            m = re.search(r'^config/name\s*=\s*"([^"]*)"', (d / "project.godot").read_text(encoding="utf-8", errors="replace"), re.M)
            return str(d), "godot", m.group(1) if m else d.name
        u = next(iter(sorted(d.glob("*.uproject"))), None)
        if u is not None:
            return str(d), "unreal", u.stem
        if d.parent == d:
            break
        d = d.parent
    return "", "", ""



def folder_for(app: str, when: float, base: Path = None) -> Path:
    base = base or reports_dir()
    stamp = time.strftime("%Y-%m-%d %H.%M.%S", time.localtime(when))
    path = base / f"{ft.safe_name(app)} {stamp}"
    n = 2
    while path.exists() or path.with_suffix(path.suffix + ".zip").exists():
        path = base / f"{ft.safe_name(app)} {stamp} ({n})"
        n += 1
    return path


def zip_folder(folder: Path) -> Path:
    """`folder`.zip beside it, made again whenever the folder changes (a note added)."""
    out = folder.parent / (folder.name + ".zip")
    part = folder.parent / (folder.name + ".zip.part")
    with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(folder.rglob("*")):
            if f.is_file():
                z.write(f, f"{folder.name}/{f.relative_to(folder)}", compress_type=zipfile.ZIP_STORED if f.suffix in (".mp4", ".webm", ".mkv", ".png") else zipfile.ZIP_DEFLATED)
    os.replace(part, out)
    return out


def capture(app: str, pid: int = 0, screen: str = "", frames: dict = None, ring: str = "", seconds: int = 30, base: Path = None,
            grab=None, now: float = None, scrub=None) -> dict:
    now = now or time.time()
    frames = frames or {}
    folder = folder_for(app, now, base)
    folder.mkdir(parents=True)
    info = process_info(pid)
    got = {"folder": str(folder), "app": app, "clip": False, "seconds": seconds, "picture": False, "logs": 0}
    if scrub is None:
        import huginn_report as hr
        scrub = hr.Scrubber(hr.private_names())
    # the picture first: the screen is as it was a moment ago
    if grab is None:
        import huginn_capture as hc

        def grab(png, where):
            own = hc.own_grab(png, where)
            return hc.kwin_grab(png, where) if own is None else own
    try:
        got["picture"] = grab(str(folder / "screen.png"), screen) == "" and (folder / "screen.png").is_file()
    except Exception:                                    # noqa: BLE001  (a report without its picture is still a report)
        got["picture"] = False
    clip = join_clip(Path(ring), seconds, folder) if ring else ""
    got["clip"] = bool(clip)
    ms = frames.get("ms") or []
    if ms:
        w = ft.RunWriter(folder / "frame-times.csv", ft.system_line())
        w.add(ms, frames)
        w.finish()
    logs = find_logs(info, now=now)
    if logs:
        (folder / "logs").mkdir()
        used = set()
        for f in logs:
            name = f.name
            if name in used:
                name = f"{f.parent.name}-{name}"
            used.add(name)
            (folder / "logs" / name).write_text(scrub(tail(f)), encoding="utf-8")
        got["logs"] = len(logs)
    (folder / "system.txt").write_text(scrub(system_text(info, app, frames, now)), encoding="utf-8")
    where, engine, project = project_of(info.get("cwd") or "") if info.get("cwd") else ("", "", "")
    if where:                                            # (a game run from its project: Forge can open the report beside its code)
        got["project"] = where
    report = {"app": app, "when": int(now), "clip": clip, "seconds": seconds if clip else 0,
              "project": {"engine": engine, "name": project} if project else {},
              "picture": "screen.png" if got["picture"] else "", "logs": sorted(p.name for p in (folder / "logs").glob("*")) if logs else [],
              "frames": ft.summary(ms) if len(ms) >= 30 else {}, "proton": proton_of(info), "note": ""}
    (folder / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    got["zip"] = str(zip_folder(folder))
    return got


def main(argv: list = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Capture a bug report of the game in front.")
    ap.add_argument("--app", default="Game")
    ap.add_argument("--pid", type=int, default=0)
    ap.add_argument("--screen", default="")
    ap.add_argument("--frames", default="")
    ap.add_argument("--ring", default="")
    ap.add_argument("--seconds", type=int, default=30)
    a = ap.parse_args(argv)
    try:
        os.nice(10)
    except OSError:
        pass
    frames = {}
    if a.frames:
        try:
            frames = json.loads(Path(a.frames).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            frames = {}
    try:
        got = capture(a.app, a.pid, a.screen, frames, a.ring, max(5, min(300, a.seconds)))
    except OSError as err:
        print(f"ERROR: Documents › Bug Reports couldn't be written to ({err.strerror or err}).", flush=True)
        return 1
    print(json.dumps(got), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
