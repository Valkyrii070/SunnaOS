"""Windows builds of a game, tested on this computer through Proton: what Steam Deck and Linux players will run.

    windows_builds(root)       the Windows builds a project has: Godot's Windows export presets (exported or not
                               yet), Unreal's staged and packaged Windows builds, and .exe files in the usual build
                               folders (not installers, crash reporters or helpers)
    test_plan(exe, …)          the command, environment, prefix and log folder of a test run (runs nothing)
    scan_log(text)             what went wrong, in plain words with what to do about it, from Proton's log and the
                               game's own output: missing DLLs, crashes, graphics that wouldn't start, Steamworks
    history() / record(…)      the runs so far (~/.local/share/huginn/proton-tests/history.json)

    huginn_protontest.py run EXE [--proton NAME] [--fresh] [--seconds N]
    huginn_protontest.py every EXE [--seconds N]        a short run in each Proton installed, one after another
    huginn_protontest.py protons                        the Protons it can use

Each build keeps a Wine prefix for each Proton (~/.local/share/huginn/proton-tests/<build>/prefixes/<proton>), so a
save or a setting carries over the way it does for a player, and one Proton's prefix doesn't change what another
sees. --fresh starts from an empty prefix instead, as a first-time player would, and throws it away afterwards.

Proton writes its log (PROTON_LOG=1) into the run's own folder, beside the game's output; the last ten runs of a
build are kept. With --seconds the game is closed after that long and the run passes if it was still going: a
smoke test that it starts, loads and doesn't fall over. Without, it runs until you close it. Forge's Build menu has
"Test in Proton" for each Windows build it finds; Valhalla › Testing › Windows Builds lists the runs.

Proton comes with Steam (or GE-Proton from Valhalla); umu-run is used when it's installed, as Valhalla does.
"""
from __future__ import annotations

import configparser
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

DATA_HOME = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "huginn"
HOME = DATA_HOME / "proton-tests"
KEEP_RUNS = 10
NOT_GAMES = re.compile(r"(crashreport|crashhandler|unitycrashhandler|cefsubprocess|prereqsetup|redist|vc_redist|vcredist|dxsetup|directx|"
                       r"setup|install|uninst|unins\d*|launcherhelper|easyanticheat|battleye|epiconlineservices|ue4prereq|ueprereq|"
                       r"dotnet|ndp\d|oalinst|physx|quicksfv|notification_helper)", re.I)
BUILD_FOLDERS = ("build", "builds", "Build", "Builds", "export", "exports", "Export", "dist", "Packaged", "Binaries/Win64", "Saved/StagedBuilds", "out")


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:40] or "game"


def build_id(exe: str) -> str:
    p = str(Path(exe).expanduser())
    return f"{slug(Path(p).stem)}-{hashlib.sha1(p.encode('utf-8', 'replace')).hexdigest()[:8]}"


# ------------------------------------------------------------------------------------------- what can be tested
def _godot_windows(root: Path) -> list:
    cfg = configparser.ConfigParser(strict=False, interpolation=None)
    try:
        cfg.read(root / "export_presets.cfg", encoding="utf-8")
    except (configparser.Error, OSError):
        return []
    out = []
    for sec in cfg.sections():
        if not re.fullmatch(r"preset\.\d+", sec):
            continue
        get = lambda k: cfg.get(sec, k, fallback="").strip().strip('"')     # noqa: E731
        if get("platform").lower().startswith("windows") and get("name"):
            dest = get("export_path") or f"build/{re.sub(r'[^A-Za-z0-9_.-]+', '-', get('name'))}.exe"
            if dest.startswith("res://"):
                dest = dest[6:]
            path = (root / dest).resolve() if not os.path.isabs(dest) else Path(dest)
            if path.suffix.lower() != ".exe":
                path = path.with_suffix(".exe")
            out.append({"exe": str(path), "name": get("name"), "from": "Godot export preset", "ready": path.is_file(), "preset": get("name")})
    return out


def _exe_ok(p: Path) -> bool:
    return p.suffix.lower() == ".exe" and not NOT_GAMES.search(p.stem) and p.is_file()


def _walk_exes(folder: Path, depth: int, budget: list) -> list:
    out = []
    try:
        entries = sorted(folder.iterdir())
    except OSError:
        return out
    for e in entries:
        budget[0] -= 1
        if budget[0] <= 0:
            break
        if e.is_symlink():
            continue
        if e.is_dir() and depth > 0 and not e.name.startswith(".") and e.name not in ("node_modules", "Intermediate", "DerivedDataCache", ".godot", ".import"):
            out += _walk_exes(e, depth - 1, budget)
        elif _exe_ok(e):
            out.append(e)
    return out


def windows_builds(root) -> list:
    """[{exe, name, from, ready}] for a project folder, the likeliest first."""
    root = Path(root)
    found, seen = [], set()

    def add(item):
        key = str(Path(item["exe"]))
        if key not in seen:
            seen.add(key)
            found.append(item)
    if (root / "project.godot").is_file():
        for item in _godot_windows(root):
            add(item)
    budget = [6000]
    for sub in BUILD_FOLDERS:
        d = root / sub
        if d.is_dir():
            for exe in _walk_exes(d, 4, budget):
                where = "Unreal staged build" if "StagedBuilds" in str(exe) else "Unreal packaged build" if "Packaged" in exe.parts else f"in {sub}/"
                add({"exe": str(exe), "name": exe.stem, "from": where, "ready": True})
    for exe in root.glob("*.exe"):
        if _exe_ok(exe):
            add({"exe": str(exe), "name": exe.stem, "from": "in the project folder", "ready": True})
    return found[:12]


# ------------------------------------------------------------------------------------------- a run
def protons(roots: list = None) -> list:
    import huginn_games as hg
    return hg.find_protons(roots if roots is not None else hg.steam_roots())


def tools() -> dict:
    return {t: shutil.which(t) for t in ("umu-run", "mangohud", "gamemoderun") if shutil.which(t)}


def pick_proton(found: list, want: str = "") -> dict | None:
    if not found:
        return None
    if want:
        w = want.lower()
        hit = next((p for p in found if p["name"].lower() == w or p["id"] == want or p["path"] == want), None) \
            or next((p for p in found if w in p["name"].lower()), None)
        if hit:
            return hit
    return found[0]


def test_plan(exe: str, proton: dict, have: dict = None, steam_root: str = "", fresh: bool = False, home: Path = HOME, now: float = None) -> dict:
    """{"argv", "env", "cwd", "prefix", "logdir", "build", "fresh"} for one run of `exe` in `proton`."""
    import huginn_games as hg
    if not proton:
        raise ValueError("Proton isn't installed. It comes with Steam (install a game's Proton there), or get GE-Proton in Valhalla.")
    build = build_id(exe)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now or time.time()))
    base = Path(home) / build
    prefix = base / ("fresh-" + stamp if fresh else "prefixes/" + slug(proton["name"]))
    logdir = base / "runs" / stamp
    game = dict(hg.DEFAULTS, id=build, exe=str(exe), runner=proton["id"], prefix=str(prefix))
    plan = hg.build_launch(game, [proton], dict(have or {}), steam_root)
    if plan["runner"]["kind"] != "proton":
        raise ValueError("That Proton couldn't be used.")
    env = dict(plan["env"], PROTON_LOG="1", PROTON_LOG_DIR=str(logdir))
    return {"argv": plan["argv"], "env": env, "cwd": plan["cwd"], "prefix": str(prefix), "logdir": str(logdir), "build": build,
            "fresh": fresh, "proton": proton["name"], "protonPath": proton["path"]}


# ------------------------------------------------------------------------------------------- what went wrong
VCRUN = re.compile(r"^(msvcp|vcruntime|msvcr|concrt|vcomp|ucrtbase|api-ms-win-crt)", re.I)
DX = re.compile(r"^(d3dx9|d3dx10|d3dx11|d3dcompiler_4[0-3]|xinput1_[0-3]|xaudio2_[0-7]|x3daudio|xapofx|d3dcsx)", re.I)


def _dll_hint(dll: str) -> str:
    if VCRUN.match(dll):
        return "Part of Microsoft's Visual C++ runtime. Players get it when Steam installs your game's redistributables; " \
               "for this test, put the DLLs beside the .exe, or add it to the prefix with protontricks (vcrun2022)."
    if DX.match(dll):
        return "One of DirectX's extra libraries (the June 2010 redistributable). Ship it with the game, or switch to the " \
               "D3DCompiler/XAudio that come with Windows 10 and later."
    if dll.lower() in ("mscoree.dll", "mscorwks.dll", "clr.dll"):
        return "The .NET Framework. Proton has Wine Mono for most of it; if the game needs Microsoft's own, add it with protontricks."
    if dll.lower().startswith("steam_api"):
        return "Steamworks' library: it belongs next to the .exe in the build."
    return "It isn't in the build's folder or in Proton. Ship it with the game, beside the .exe."


def scan_log(text: str, exe_name: str = "") -> list:
    """[{"kind": dll|crash|graphics|steam|engine|anticheat, "text", "hint"}], each said once."""
    out, seen = [], set()

    def add(kind, line, hint=""):
        line = re.sub(r"\s+", " ", line).strip()[:200]
        if line and (kind, line) not in seen and len(out) < 12:
            seen.add((kind, line))
            out.append({"kind": kind, "text": line, "hint": hint})
    for m in re.finditer(r"import_dll Library ([\w.+-]+\.dll) \(which is needed by L?\"?([^\"\)]+)\"?\) not found", text, re.I):
        dll, by = m.group(1), Path(m.group(2).replace("\\", "/")).name
        add("dll", f"A DLL it needs isn't there: {dll} (needed by {by})", _dll_hint(dll))
    for m in re.finditer(r"wine: Unhandled (page fault on \w+ access to [0-9A-Fa-fx]+ at address [0-9A-Fa-fx]+|exception [0-9A-Fa-fx]+ at address [0-9A-Fa-fx]+|stack overflow)", text):
        add("crash", "It crashed: " + m.group(1), "The game's own crash handling (or the debug build's call stack) says where. Run it again with --fresh to rule out the prefix.")
    for m in re.finditer(r"Unhandled exception: ([^\n]+)", text):
        add("crash", "It crashed: " + m.group(1).strip(), "")
    for m in re.finditer(r"^.*(err:\s*(?:vulkan|dxgi|d3d11|d3d12)[^\n]*|vkd3d[^\n]*err[^\n]*|DXVK:[^\n]*(?:Failed|failed)[^\n]*|err:\s*DxvkInstance[^\n]*)$", text, re.M):
        add("graphics", m.group(1), "Graphics went through Vulkan (DXVK or VKD3D-Proton) and that failed. `vulkaninfo --summary` should list the card; "
                                    "an old card or driver can lack what DirectX 12 needs.")
    if re.search(r"SteamAPI_Init(?:\(\))? failed|\[S_API FAIL\] SteamAPI_Init", text):
        add("steam", "Steamworks didn't start (SteamAPI_Init failed)", "For tests outside Steam, put steam_appid.txt with your app's ID beside the .exe and keep Steam running, "
                                                                        "or let the game carry on without Steam.")
    for m in re.finditer(r"(Fatal error!?[^\n]*|LowLevelFatalError[^\n]*|Assertion failed:[^\n]*)", text):
        add("engine", "Unreal: " + m.group(1), "The game's own log (Saved/Logs, in the prefix's AppData) has the call stack.")
    if re.search(r"Crash!!!", text):
        add("engine", "Unity crashed", "Player.log, in the prefix's AppData/LocalLow, has the call stack.")
    if re.search(r"EasyAntiCheat|EAC (?:launcher|error)", text, re.I) and re.search(r"(error|fail|not installed|untrusted)", text, re.I):
        add("anticheat", "Easy Anti-Cheat didn't start", "Easy Anti-Cheat runs under Proton once Linux and Steam Deck support is switched on for your game in its developer portal.")
    if re.search(r"BEService|BattlEye", text) and re.search(r"(error|fail|not installed)", text, re.I):
        add("anticheat", "BattlEye didn't start", "BattlEye runs under Proton once you've asked BattlEye to turn on Proton support for your game.")
    return out


# ------------------------------------------------------------------------------------------- what's been run
def history(home: Path = HOME) -> list:
    try:
        rows = json.loads((Path(home) / "history.json").read_text(encoding="utf-8"))
        return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
    except (OSError, ValueError):
        return []


def record(entry: dict, home: Path = HOME) -> None:
    home = Path(home)
    home.mkdir(parents=True, exist_ok=True)
    rows = [r for r in history(home) if r.get("id") != entry.get("id")] + [entry]
    rows = rows[-300:]
    import huginn_store
    huginn_store.write_json(home / "history.json", rows, mode=None, indent=1)


def tidy(build: str, home: Path = HOME, keep: int = KEEP_RUNS) -> None:
    """Only the last `keep` runs of a build keep their folders (logs can be large)."""
    runs = Path(home) / build / "runs"
    try:
        old = sorted(d for d in runs.iterdir() if d.is_dir() and re.fullmatch(r"\d{8}-\d{6}", d.name))[:-keep]
    except OSError:
        return
    for d in old:
        shutil.rmtree(d, ignore_errors=True)


def outcome_words(entry: dict) -> str:
    secs = int(entry.get("seconds") or 0)
    took = (f"{secs // 60} min" + (f" {secs % 60} s" if secs % 60 else "")) if secs >= 60 else f"{secs} s"
    o = entry.get("outcome")
    return {"passed": f"Passed: still running after {took}",
            "closed": f"Ran {took} and closed normally",
            "crashed": f"Crashed after {took}",
            "ended": f"Ended by itself after {took} (code {entry.get('code')})",
            "stopped": f"Stopped after {took}",
            "failed": "Couldn't start",
            "running": "Running…"}.get(o, o or "")


# ------------------------------------------------------------------------------------------- running it
def _stop_tree(proc: subprocess.Popen, plan: dict) -> None:
    for sig, wait in ((signal.SIGTERM, 2), (signal.SIGKILL, 2)):     # (inside Forge's three seconds)
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            break
        try:
            proc.wait(timeout=wait)
            break
        except subprocess.TimeoutExpired:
            continue
    server = Path(plan.get("protonPath", "")) / "files/bin/wineserver"
    pfx = Path(plan["prefix"]) / "pfx" if (Path(plan["prefix"]) / "pfx").is_dir() else Path(plan["prefix"])
    if server.is_file():
        subprocess.run([str(server), "-k"], env=dict(os.environ, WINEPREFIX=str(pfx)), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15, check=False)


def run_one(exe: str, proton: dict, seconds: int = 0, fresh: bool = False, say=print, have: dict = None, steam_root: str = "", stop_flag=None) -> dict:
    exe = str(Path(exe).expanduser())
    started = time.time()
    entry = {"id": f"{build_id(exe)}-{int(started * 1000)}", "build": build_id(exe), "exe": exe, "name": Path(exe).stem,
             "proton": proton["name"] if proton else "", "fresh": fresh, "smoke": seconds, "started": int(started), "outcome": "failed",
             "seconds": 0, "code": None, "findings": [], "dir": ""}
    if not Path(exe).is_file():
        entry["findings"] = [{"kind": "missing", "text": "The build isn't there. Export or package it first.", "hint": ""}]
        record(entry)
        say(f"Can't test it: {exe} isn't there. Export or package the Windows build first.")
        return entry
    try:
        import huginn_games as hg
        plan = test_plan(exe, proton, have if have is not None else tools(), steam_root or next((str(r) for r in hg.steam_roots()), ""), fresh)
    except ValueError as err:
        entry["findings"] = [{"kind": "proton", "text": str(err), "hint": ""}]
        record(entry)
        say(str(err))
        return entry
    Path(plan["logdir"]).mkdir(parents=True, exist_ok=True)
    Path(plan["prefix"]).mkdir(parents=True, exist_ok=True)
    entry["dir"] = plan["logdir"]
    entry["outcome"] = "running"
    record(entry)
    say(f"Testing {Path(exe).name} in {proton['name']}, " + ("in a new, empty prefix (a first-time player)." if fresh else "in its own prefix (kept between runs)."))
    say(f"The logs go in {plan['logdir']}")
    if seconds:
        say(f"It will be closed after {seconds} s; it passes if it's still running then.")
    out_path = Path(plan["logdir"]) / "output.log"
    try:
        log = open(out_path, "wb")
        proc = subprocess.Popen(plan["argv"], cwd=plan["cwd"], env=dict(os.environ, **plan["env"]), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    except OSError as err:
        entry.update(outcome="failed", findings=[{"kind": "proton", "text": f"Proton didn't start: {err.strerror or err}", "hint": ""}])
        record(entry)
        say(entry["findings"][0]["text"])
        return entry

    def pump():
        for line in iter(proc.stdout.readline, b""):
            log.write(line)
            try:
                say(line.decode("utf-8", "replace").rstrip("\n"))
            except (OSError, ValueError):
                pass
        log.flush()
    reader = threading.Thread(target=pump, daemon=True)
    reader.start()
    stopped = passed = False
    while proc.poll() is None:
        if stop_flag and stop_flag.is_set():
            stopped = True
            break
        if seconds and time.time() - started >= seconds:
            passed = True
            break
        time.sleep(0.25)
    if stopped or passed:
        _stop_tree(proc, plan)
    reader.join(timeout=5)
    log.close()
    took = time.time() - started
    code = proc.returncode
    text = ""
    for f in sorted(Path(plan["logdir"]).glob("*.log")):
        try:
            with open(f, "rb") as fh:
                fh.seek(max(0, f.stat().st_size - 8_000_000))
                text += fh.read().decode("utf-8", "replace") + "\n"
        except OSError:
            pass
    findings = scan_log(text, Path(exe).name)
    crashed = any(f["kind"] == "crash" for f in findings) or (code is not None and code < 0 and not (stopped or passed))
    outcome = "stopped" if stopped else "passed" if passed and not crashed else "crashed" if crashed else "closed" if code == 0 else "ended"
    entry.update(outcome=outcome, seconds=int(took), code=code, findings=findings)
    record(entry)
    tidy(plan["build"])
    if fresh and Path(plan["prefix"]).name.startswith("fresh-") and Path(plan["prefix"]).parent == HOME / plan["build"]:
        shutil.rmtree(plan["prefix"], ignore_errors=True)            # a first-time player's prefix, made for this run only
    say("")
    say(outcome_words(entry) + ".")
    if findings:
        say("Found in the logs:")
        for f in findings:
            say(f"  • {f['text']}")
            if f["hint"]:
                say(f"    {f['hint']}")
    elif outcome in ("passed", "closed"):
        say("Nothing went wrong in Proton's log.")
    return entry


def main(argv: list = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Test a Windows build of a game through Proton.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("exe")
    r.add_argument("--proton", default="")
    r.add_argument("--fresh", action="store_true")
    r.add_argument("--seconds", type=int, default=0)
    e = sub.add_parser("every")
    e.add_argument("exe")
    e.add_argument("--seconds", type=int, default=60)
    sub.add_parser("protons")
    a = ap.parse_args(argv)

    def say(line):
        print(line, flush=True)
    found = protons()
    if a.cmd == "protons":
        for p in found:
            say(f"{p['name']}\t{p['path']}")
        if not found:
            say("No Proton is installed. It comes with Steam, or get GE-Proton in Valhalla.")
        return 0
    stop = threading.Event()

    def ask_stop(*_):
        stop.set()
    signal.signal(signal.SIGTERM, ask_stop)
    signal.signal(signal.SIGINT, ask_stop)
    if a.cmd == "run":
        entry = run_one(a.exe, pick_proton(found, a.proton), max(0, a.seconds), a.fresh, say, stop_flag=stop)
        return 0 if entry["outcome"] in ("passed", "closed", "stopped") else 1
    if not found:
        say("No Proton is installed. It comes with Steam, or get GE-Proton in Valhalla.")
        return 1
    results = []
    for p in found:
        if stop.is_set():
            break
        say(f"———— {p['name']}")
        results.append((p["name"], run_one(a.exe, p, max(10, a.seconds), False, say, stop_flag=stop)))
    say("")
    say("In each Proton:")
    for name, entry in results:
        say(f"  {name}: {outcome_words(entry)}" + (f" — {entry['findings'][0]['text']}" if entry["findings"] else ""))
    return 0 if all(en["outcome"] == "passed" for _, en in results) else 1


if __name__ == "__main__":
    sys.exit(main())
