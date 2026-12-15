#!/usr/bin/env python3
"""Frame budgets, checked like tests: a Godot 4 scene run for a while at the Steam Deck's settings, every frame timed
by Godot's own profiler, and the test failing when the scene is too slow. Forge lists them in its Tests panel beside
the project's other tests; on a build machine, `huginn_budgets.py run .` is the same check (JUnit XML for CI).

budgets.toml, beside project.godot:

    # Frame budgets: Forge › Tests runs these like the other tests.
    [[budget]]
    scene = "res://levels/forest.tscn"   # (leave it out for the main scene)
    fps = 60                             # each frame within 1000/60 ms…
    slack = 1                            # …but for this many percent of them (default 1)
    seconds = 10                         # measured for this long (default 10)…
    warmup = 2                           # …after this long to settle (default 2)
    stutters = 0                         # at most this many stutters (a slow frame twice the usual), if given
    memory_mb = 1500                     # the most memory the game may use, if given
    draw_calls = 3000                    # the most draw calls in a frame, if given
    nodes = 20000                        # the most nodes, if given
    where = "deck"                       # "deck", "here" or "auto" (default: the paired Deck when it's ready, else here)
    args = ["--fly-through"]             # given to the game (OS.get_cmdline_user_args), for a scene that tours a level

What's measured is Godot's frame time (the whole frame's work on the main thread, drawing included, with V-Sync off
so a fast frame isn't padded to the screen's rate), from the moment the warmup is over. On the Steam Deck paired in
Forge (huginn_remote_deck.py) the game runs full screen at the Deck's 1280×800; here it runs in a 1280×800 window,
with SteamDeck=1 set either way. A failed budget says by how much, and which script functions took the time in the
slow frames, with their file and line.

    huginn_budgets.py list ROOT                                 the budgets, as JSON
    huginn_budgets.py run ROOT [--only ID…] [--where auto|here|deck] [--headless] [--godot CMD] [--junit FILE] [--json FILE]
                                                                exit code 1 when a budget fails
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shlex
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from forge_core import godot_link as gl  # noqa: E402
import huginn_store  # noqa: E402

FILE = "budgets.toml"
DECK_SIZE = "1280x800"
MONITORS = ("TIME_FPS", "MEMORY_STATIC", "OBJECT_COUNT", "OBJECT_NODE_COUNT", "RENDER_TOTAL_DRAW_CALLS_IN_FRAME", "RENDER_VIDEO_MEM_USED")
START_WAIT = 90                                         # seconds a game may take to start (shaders compiled on a Deck's first run)
KEYS = {"scene", "name", "fps", "slack", "seconds", "warmup", "stutters", "memory_mb", "draw_calls", "nodes", "where", "args"}
TEMPLATE = '''# Frame budgets: Forge › Tests runs these like the project's other tests.
# Each one runs a scene for a while at the Steam Deck's settings and fails when it's too slow.
# (scene, fps, slack %, seconds, warmup, stutters, memory_mb, draw_calls, nodes, where = "deck" | "here" | "auto", args)
'''


# ------------------------------------------------------------------------------------------- the budgets file
def read(root: Path) -> list:
    """The budgets in budgets.toml, each {id, name, scene, line, fps, budgetMs, …, problem} (problem: what's wrong with
    it, so the test fails saying so without running)."""
    root = Path(root)
    try:
        text = (root / FILE).read_text(encoding="utf-8")
    except OSError:
        return []
    lines = [i for i, line in enumerate(text.split("\n")) if re.match(r"\s*\[\[\s*budget\s*\]\]", line)]
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        return [{"id": "budgets", "name": FILE, "scene": "", "line": getattr(e, "lineno", 1) - 1 if getattr(e, "lineno", 0) else 0,
                 "problem": f"{FILE} can't be read: {e}"}]
    out = []
    for n, b in enumerate(data.get("budget") or []):
        line = lines[n] if n < len(lines) else 0
        if not isinstance(b, dict):
            continue
        scene = str(b.get("scene") or "").strip()
        problem = ""
        unknown = sorted(set(b) - KEYS)
        if unknown:
            problem = f"Unknown setting: {', '.join(unknown)} (the settings are {', '.join(sorted(KEYS))})."
        try:
            fps = float(b.get("fps", 60))
            slack = float(b.get("slack", 1))
            seconds = float(b.get("seconds", 10))
            warmup = float(b.get("warmup", 2))
            if fps <= 0 or seconds <= 0 or warmup < 0 or not 0 <= slack < 100 or seconds > 600 or warmup > 120:
                raise ValueError
        except (TypeError, ValueError):
            problem = problem or "fps and seconds are numbers above 0 (seconds up to 600), warmup 0 to 120, and slack a percentage below 100."
            fps, slack, seconds, warmup = 60.0, 1.0, 10.0, 2.0
        if scene and scene != "main":
            if not scene.startswith("res://"):
                scene = "res://" + scene.lstrip("/")
            if not (root / scene[6:]).is_file():
                problem = problem or f"{scene} isn't in the project."
        else:
            scene = ""
        where = str(b.get("where") or "auto")
        if where not in ("auto", "here", "deck"):
            problem = problem or 'where is "deck", "here" or "auto".'
        args = b.get("args") or []
        if not isinstance(args, list):
            problem, args = problem or "args is a list: args = [\"--fly-through\"]", []
        short = scene.rsplit("/", 1)[-1] if scene else "the main scene"
        caps = {k: b[k] for k in ("stutters", "memory_mb", "draw_calls", "nodes") if isinstance(b.get(k), (int, float)) and not isinstance(b.get(k), bool)}
        if any(v < 0 for v in caps.values()):
            problem = problem or "stutters, memory_mb, draw_calls and nodes are numbers of 0 or more."
            caps = {k: v for k, v in caps.items() if v >= 0}
        out.append({"id": f"{n + 1}:{scene or 'main'}", "name": str(b.get("name") or f"{short} · {fps:g} fps"), "scene": scene, "line": line,
                    "fps": fps, "budgetMs": 1000.0 / fps, "slack": slack, "seconds": seconds, "warmup": warmup, "where": where,
                    "args": [str(a) for a in args], "caps": caps, "problem": problem})
    return out


def add(root: Path, scene: str, fps: float = 60) -> int:
    """A budget for this scene at the end of budgets.toml (made when there's none): the line it starts on."""
    path = (Path(root) / FILE).resolve()
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    lock = cache / "huginn" / "budget-locks" / hashlib.sha256(os.fsencode(path)).hexdigest()
    with huginn_store.locked(lock, wait=0):
        return _append_budget(path, scene, fps)


def _append_budget(path: Path, scene: str, fps: float) -> int:
    try:
        original = path.read_bytes()
    except FileNotFoundError:
        original = None
    data = TEMPLATE.encode("utf-8") if original is None else original
    newline = b"\r\n" if b"\r\n" in data else b"\n"
    if data and not data.endswith(b"\n"):
        data += newline
    start = data.count(b"\n") + 1
    addition = f'\n[[budget]]\nscene = {json.dumps(scene, ensure_ascii=False)}\nfps = {fps:g}\nseconds = 10\n'
    data += addition.encode("utf-8").replace(b"\n", newline)
    if original is None:
        with tempfile.TemporaryDirectory(prefix="forge-budget-") as scratch:
            source = Path(scratch) / FILE
            huginn_store.write_bytes(source, data)
            huginn_store.copy_file(source, path, overwrite=False, verify=False)
    else:
        with huginn_store.staged_write(path, mode=None, preserve_mode=True) as staged:
            staged.write_bytes(data)
            if path.read_bytes() != original:
                raise OSError(f"{FILE} changed on disk. Try adding the budget again.")
    return start


# ------------------------------------------------------------------------------------------- numbers
def percentile(values: list, pct: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = max(0, min(len(s) - 1, math.ceil(pct / 100 * len(s)) - 1))       # (nearest rank)
    return s[k]


def thin(values: list, count: int = 120) -> list:
    """A graph's points: the worst of each stretch, so a stutter isn't smoothed away."""
    if len(values) <= count:
        return [round(v, 2) for v in values]
    step = len(values) / count
    return [round(max(values[int(i * step):max(int(i * step) + 1, int((i + 1) * step))]), 2) for i in range(count)]


def func_line(root: Path, res: str, line: int, name: str) -> int:
    """Godot names a profiled function by a line at or just after its `func`: the `func` line itself (from 1)."""
    if not res.startswith("res://"):
        return line
    try:
        lines = (Path(root) / res[6:]).read_text(encoding="utf-8", errors="replace").split("\n")
    except OSError:
        return line
    short = name.split(".")[-1].split(":")[-1]
    for k in range(min(len(lines) - 1, line - 1), max(-1, line - 8), -1):
        if re.match(rf"\s*(static\s+)?func\s+{re.escape(short)}\b", lines[k]):
            return k + 1
    return line


def judge(b: dict, frames: list, monitors: dict, seconds: float, root: Path = None) -> dict:
    """Frames ([{ms, functions}]) against the budget: {status, message, numbers…, culprits}."""
    ms = [f["ms"] for f in frames]
    budget = b["budgetMs"]
    if len(ms) < 10:
        return {"status": "failed", "message": f"Only {len(ms)} frames came in {seconds:.0f} s, too few to measure."}
    median = percentile(ms, 50)
    keep = percentile(ms, 100 - b["slack"])
    over = [f for f in frames if f["ms"] > budget]
    stutters = 0
    usual = []
    for x in ms:
        if len(usual) >= 30 and x > budget and x >= 2 * percentile(usual[-120:], 50):
            stutters += 1
        usual.append(x)
    out = {"frames": len(ms), "medianMs": round(median, 2), "p95Ms": round(percentile(ms, 95), 2), "p99Ms": round(percentile(ms, 99), 2),
           "worstMs": round(max(ms), 2), "overPct": round(100 * len(over) / len(ms), 1), "stutters": stutters, "budgetMs": round(budget, 2),
           "fps": round(len(ms) / seconds, 1) if seconds else 0, "graph": thin(ms)}
    totals = {}
    for f in over or frames:
        for fn in f["functions"]:
            key = (fn["file"], fn["line"], fn["name"])
            totals[key] = totals.get(key, 0.0) + fn["selfMs"]
    out["culprits"] = [{"file": k[0], "line": k[1], "name": k[2], "ms": round(v / max(1, len(over or frames)), 2)}
                       for k, v in sorted(totals.items(), key=lambda kv: -kv[1])[:3] if v > 0]
    if root is not None:
        for c in out["culprits"]:
            c["line"] = func_line(root, c["file"], c["line"], c["name"])
    for name in ("memoryMb", "drawCalls", "nodes"):
        if name in monitors:
            out[name] = monitors[name]
    wrong = []
    if keep > budget:
        wrong.append(f"{100 - b['slack']:g}% of frames should take {budget:.1f} ms or less ({b['fps']:g} fps), and they took up to {keep:.1f} ms "
                     f"({out['overPct']:g}% over; the slowest {out['worstMs']:.1f} ms)")
    caps = b.get("caps") or {}
    if "stutters" in caps and stutters > caps["stutters"]:
        wrong.append(f"{stutters} stutters, {caps['stutters']:g} allowed")
    for cap, key, unit in (("memory_mb", "memoryMb", "MB of memory"), ("draw_calls", "drawCalls", "draw calls in a frame"), ("nodes", "nodes", "nodes")):
        if cap in caps and key not in monitors:               # (a cap with nothing measured fails, rather than passing unchecked)
            wrong.append(f"no {unit.split(' in ')[0]} were reported by this Godot, so the {cap} cap couldn't be checked")
        elif cap in caps and monitors.get(key, 0) > caps[cap]:
            wrong.append(f"{monitors[key]:.0f} {unit}, {caps[cap]:g} allowed")
    out["status"] = "failed" if wrong else "passed"
    out["message"] = ""
    if wrong:
        out["message"] = "; ".join(wrong) + "."
        if out["culprits"]:
            c = out["culprits"][0]
            out["message"] += f" In the slow frames, {c['name'].split('.')[-1]} ({c['file'].rsplit('/', 1)[-1]}:{c['line']}) took {c['ms']:.1f} ms a frame."
    out["detail"] = f"median {median:.1f} ms, {100 - b['slack']:g}% within {keep:.1f} ms, slowest {out['worstMs']:.1f} ms" + (
        f", {stutters} stutter{'s' if stutters != 1 else ''}" if stutters else "")
    return out


# ------------------------------------------------------------------------------------------- Godot's monitors
MONITOR_SCRIPT = '''extends SceneTree
func _init():
\tvar out = {}
\tfor n in %s:
\t\tout[n] = ClassDB.class_get_integer_constant("Performance", n)
\tprint("HUGINN-MONITORS " + JSON.stringify(out))
\tquit()
'''


def monitor_ids(godot: list) -> dict:
    """Where each of Godot's monitors is in what its debugger sends (it differs between versions): asked of this very
    Godot once, and remembered."""
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "huginn" / "godot-monitors.json"
    exe = Path(os.path.realpath(__import__("shutil").which(godot[0]) or godot[0]))
    try:
        key = f"{exe}|{exe.stat().st_size}|{int(exe.stat().st_mtime)}"
    except OSError:
        key = " ".join(godot)
    try:
        known = json.loads(cache.read_text())
    except (OSError, ValueError):
        known = {}
    if key in known:
        return known[key]
    found = {}
    with tempfile.TemporaryDirectory(prefix="huginn-monitors-") as tmp:
        Path(tmp, "project.godot").write_text("config_version=5\n")
        Path(tmp, "monitors.gd").write_text(MONITOR_SCRIPT % json.dumps(list(MONITORS)))
        try:
            r = subprocess.run(godot + ["--headless", "--path", tmp, "-s", "res://monitors.gd"], capture_output=True, text=True, timeout=60)
            m = re.search(r"HUGINN-MONITORS (\{.*\})", r.stdout)
            found = json.loads(m.group(1)) if m else {}
            # a monitor this Godot doesn't have comes back as 0 (which is the frame rate's): left out, and so are two
            # that land on one index, rather than one read as the other
            found = {k: v for k, v in found.items() if isinstance(v, int) and (v > 0 or k == "TIME_FPS")}    # (the frame rate is 0)
            vals = list(found.values())
            found = {k: v for k, v in found.items() if vals.count(v) == 1}
        except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
            found = {}
    if found:
        known[key] = found
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(known))
        except OSError:
            pass
    return found


def read_monitors(values: list, ids: dict) -> dict:
    def at(name):
        i = ids.get(name)
        try:
            return float(values[i]) if i is not None and i < len(values) and values[i] is not None else None
        except (TypeError, ValueError):
            return None
    out = {}
    if at("MEMORY_STATIC") is not None:
        out["memoryMb"] = round(at("MEMORY_STATIC") / (1024 * 1024), 1)
    if at("RENDER_TOTAL_DRAW_CALLS_IN_FRAME") is not None:
        out["drawCalls"] = int(at("RENDER_TOTAL_DRAW_CALLS_IN_FRAME"))
    if at("OBJECT_NODE_COUNT") is not None:
        out["nodes"] = int(at("OBJECT_NODE_COUNT"))
    return out


# ------------------------------------------------------------------------------------------- one budget, measured
class Listener:
    """Forge's game link for one run, without Qt: the game connects, frames are counted."""

    def __init__(self):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


def measure(b: dict, listener: Listener, alive, ids: dict, say=print) -> dict:
    """Read the game's frames until warmup + seconds have passed (or it ends): {frames, monitors, errors, ended, took}."""
    listener.sock.settimeout(1.0)
    conn, waited = None, time.monotonic()
    while conn is None:
        try:
            conn, _ = listener.sock.accept()
        except socket.timeout:
            if not alive():
                return {"ended": True, "frames": [], "monitors": {}, "errors": [], "took": 0}
            if time.monotonic() - waited > START_WAIT:
                return {"ended": False, "late": True, "frames": [], "monitors": {}, "errors": [], "took": 0}
    unframe, sigs, frames, errors, monitors = gl.Unframer(), {}, [], [], {}
    thread = gl.MAIN_THREAD

    def send(name, data):
        try:
            conn.sendall(gl.frame(name, data, thread))
        except OSError:
            pass
    send("set_skip_breakpoints", [True])
    send("set_ignore_error_breaks", [True])
    send("profiler:servers", [True, [32, False]])
    conn.settimeout(1.0)
    first = None
    ended = False
    while True:
        now = time.monotonic()
        if first is not None and now - first >= b["warmup"] + b["seconds"]:
            break
        try:
            data = conn.recv(1 << 16)
        except socket.timeout:
            if not alive():
                ended = True
                break
            continue
        except OSError:
            ended = True
            break
        if not data:
            ended = True
            break
        try:
            msgs = unframe.feed(data)
        except gl.LinkError:
            ended = True
            break
        for name, th, d in msgs:
            try:
                if name == "servers:profile_frame":
                    if first is None:
                        first = time.monotonic()
                    f = gl.read_profile_frame(d, sigs)
                    if time.monotonic() - first >= b["warmup"]:
                        frames.append(f)
                elif name == "servers:function_signature":
                    sigs[int(d[1])] = str(d[0])
                elif name == "performance:profile_frame" and first is not None and time.monotonic() - first >= b["warmup"]:
                    for k, v in read_monitors(d, ids).items():
                        monitors[k] = max(monitors.get(k, v), v)
                elif name == "error" and len(errors) < 20:
                    errors.append(gl.read_error(d))
                elif name == "set_pid" and isinstance(th, int) and th:
                    thread = th
            except (gl.LinkError, ValueError, TypeError, IndexError, KeyError):
                continue
    took = time.monotonic() - first - b["warmup"] if first is not None else 0
    try:
        conn.close()
    except OSError:
        pass
    return {"ended": ended, "frames": frames, "monitors": monitors, "errors": errors, "took": max(0.0, took)}


def stop_process(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except OSError:
        proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            proc.kill()
        proc.wait()


def game_args(godot: list, root: Path, b: dict, port: int, headless: bool) -> list:
    argv = list(godot) + ["--path", str(root)] + ([b["scene"]] if b["scene"] else [])
    argv += ["--resolution", DECK_SIZE, "--disable-vsync", "--max-fps", "0"] + (["--headless"] if headless else [])
    argv += ["--remote-debug", f"tcp://127.0.0.1:{port}"]
    return argv + (["--"] + b["args"] if b["args"] else [])


def crash_words(output: str) -> str:
    try:
        import huginn_crash
        c = huginn_crash.read(output)
        return huginn_crash.headline(c) if c else ""
    except Exception:                                  # noqa: BLE001  (the crash reader is a nicety here)
        return ""


def run_one(root: Path, b: dict, godot: list, where: str, headless: bool, ids: dict, say=print) -> dict:
    """Measure one budget: {status, message, where, …numbers}."""
    started = time.monotonic()
    if b.get("problem"):
        return {"status": "failed", "message": b["problem"], "seconds": 0, "where": ""}
    want = b["where"] if b["where"] != "auto" else where
    deck, why_not = None, ""
    if want in ("auto", "deck"):
        import huginn_remote_deck as rd
        deck = rd.find()
        if deck is None:
            why_not = "no Steam Deck is paired (Build › Steam Deck… in Forge)"
        elif not rd.reachable(deck["host"], deck.get("port", 22), 3):
            why_not, deck = f"{deck['name']} isn't on the network", None
        if deck is None and want == "deck":
            return {"status": "skipped", "message": f"Not measured: {why_not}.", "seconds": 0, "where": ""}
    listener = Listener()
    out_lines = []
    plan = None
    headless = headless or "--headless" in godot                       # (a Godot without a window needs no screen on the Deck either)
    try:
        if deck is not None:
            import huginn_remote_deck as rd
            try:
                plan = rd.prepare(deck, root, game_args(godot, root, b, listener.port, headless), no_screen=headless, say=lambda s: say("  " + s))
            except rd.DeckError as e:
                if want == "deck":
                    return {"status": "skipped", "message": f"Not measured: {e}", "seconds": 0, "where": ""}
                why_not, deck = str(e), None
        if deck is not None:
            proc = rd.launch(deck, plan)
            place = f"on {plan['who']}" + (f" ({plan['what']})" if plan.get("what") else "")
        else:
            env = dict(os.environ, SteamDeck="1")
            proc = subprocess.Popen(game_args(godot, root, b, listener.port, headless), cwd=str(root), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, env=env, start_new_session=True)
            place = "here, at 1280×800" + (" without drawing" if headless else "") + (f" ({why_not})" if why_not else "")

        def drain():
            for raw in iter(proc.stdout.readline, b""):
                out_lines.append(raw.decode(errors="replace").rstrip("\n"))
                if len(out_lines) > 4000:
                    del out_lines[:1000]
        t = threading.Thread(target=drain, daemon=True)
        t.start()
        got = measure(b, listener, lambda: proc.poll() is None, ids, say)
        if deck is not None:
            try:
                proc.stdin.close()
            except OSError:
                pass
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        else:
            stop_process(proc)
        t.join(3)
    finally:
        listener.close()
        if plan is not None:
            import huginn_remote_deck as rd
            rd.finish(plan)
    output = "\n".join(out_lines)
    res = {"where": place, "seconds": round(time.monotonic() - started, 1)}
    if got.get("late"):
        return dict(res, status="failed", message=f"The game didn't reach Forge within {START_WAIT} s of starting {place}.")
    if got["ended"] and got["took"] < b["seconds"] * 0.9:
        crashed = crash_words(output)
        last = "\n".join(line for line in out_lines[-8:] if line.strip())
        return dict(res, status="failed", message=(f"The game ended after {got['took']:.0f} s of the {b['seconds']:g} measured {place}"
                                                   + (f": {crashed}" if crashed else (f". It printed:\n{last}" if last else "")) + "."))
    verdict = judge(b, got["frames"], got["monitors"], got["took"] or b["seconds"], root)
    if got["errors"]:
        e = got["errors"][0]
        verdict["detail"] = verdict.get("detail", "") + f"; {len(got['errors'])} error{'s' if len(got['errors']) != 1 else ''} while it ran ({e['message'][:80]})"
    verdict["errors"] = [{"message": e["message"], "file": e["file"], "line": e["line"]} for e in got["errors"][:5]]
    verdict["detail"] = (verdict.get("detail") or "") + f", {place}"
    return dict(res, **verdict)


# ------------------------------------------------------------------------------------------- reports
def junit(results: list, budgets: list) -> str:
    suite = ET.Element("testsuite", name="Frame budgets", tests=str(len(results)), failures=str(sum(1 for r in results if r["status"] == "failed")),
                       skipped=str(sum(1 for r in results if r["status"] == "skipped")))
    names = {b["id"]: b["name"] for b in budgets}
    for r in results:
        case = ET.SubElement(suite, "testcase", name=names.get(r["id"], r["id"]), classname=FILE, time=str(r.get("seconds", 0)))
        if r["status"] == "failed":
            ET.SubElement(case, "failure", message=r.get("message", "")[:500]).text = r.get("message", "")
        elif r["status"] == "skipped":
            ET.SubElement(case, "skipped", message=r.get("message", ""))
        if r.get("detail"):
            ET.SubElement(case, "system-out").text = r["detail"]
    return ET.tostring(suite, encoding="unicode")


def godot_of(root: Path, given: str = "") -> list:
    if given:
        return shlex.split(given)
    try:
        from forge_core import build as huginn_build
        cmd = huginn_build.godot_command(root)
    except Exception:                                  # noqa: BLE001  (no Qt, say on a build machine: Godot from the PATH)
        cmd = ""
    if not cmd:
        import shutil
        cmd = next((n for n in ("godot4", "godot") if shutil.which(n)), "")
    return shlex.split(cmd) if cmd else []


def main(argv: list = None) -> int:
    p = argparse.ArgumentParser(prog="huginn_budgets.py")
    sub = p.add_subparsers(dest="what", required=True)
    ls = sub.add_parser("list")
    ls.add_argument("root")
    r = sub.add_parser("run")
    r.add_argument("root")
    r.add_argument("--only", nargs="*", default=[])
    r.add_argument("--where", choices=("auto", "here", "deck"), default="auto")
    r.add_argument("--headless", action="store_true")
    r.add_argument("--godot", default="")
    r.add_argument("--junit", default="")
    r.add_argument("--json", default="")
    a = p.parse_args(argv)
    root = Path(a.root).resolve()
    budgets = read(root)
    if a.what == "list":
        print(json.dumps(budgets, indent=1))
        return 0

    def say(text):
        print(text, flush=True)
    chosen = [b for b in budgets if not a.only or b["id"] in a.only]
    if not chosen:
        say(f"No budgets to run ({FILE} has none{' of those' if a.only else ''}).")
        return 0
    godot = godot_of(root, a.godot)
    if not godot:
        say("Godot isn't installed here, so the budgets can't be measured.")
        return 2
    ids = monitor_ids(godot)
    results = []
    for b in chosen:
        if not b.get("problem"):
            say(f"{b['name']}: measuring for {b['seconds']:g} s…")
        try:
            res = dict(run_one(root, b, godot, a.where, a.headless, ids, say), id=b["id"])
        except OSError as e:
            res = {"id": b["id"], "status": "failed", "message": f"The game couldn't be started: {e.strerror or e}", "seconds": 0, "where": ""}
        say(f"  {res['status']}: " + (res.get("message") or res.get("detail") or "") + (f" ({res['where']})" if res.get("message") and res.get("where") else ""))
        results.append(res)
        if a.json:                                      # (written as each one finishes: a run that's stopped keeps what it had)
            Path(a.json).write_text(json.dumps(results))
    if a.junit:
        Path(a.junit).write_text(junit(results, budgets))
    failed = sum(1 for r in results if r["status"] == "failed")
    say(f"{len(results) - failed} of {len(results)} within budget.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
