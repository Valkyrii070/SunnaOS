"""Steam Deck readiness: a game run the way a Steam Deck shows it, and Valve's Deck Verified checklist kept for each
build (partner.steamgames.com/doc/steamhardware/compat, as of December 2026).

    deck_command(...)        the game inside gamescope at the Deck's 1280×800: its frame rate held to the Deck's
                             (60, 40 or 30 on the LCD model; 90, 60, 45 or 30 on the OLED), optionally drawn at
                             960×600 and scaled up with FSR as many players choose, and SteamDeck=1 set as Steam
                             sets it on a Deck, for games that look for it
    true_size(model, screen) the window size that's as big as a Deck's screen on this monitor (from the size the
                             monitor reports in millimetres), so text looks as big as it will in the hand
    fit_of(png)              what the game drew on the Deck's screen: all of it, 16:9 with bars above and below
                             (allowed), or narrower with bars at the sides
    CHECKS                   Valve's Verified criteria, each said plainly with what to do about it
    checklist(state, …)      each check's answer: the one you gave, else the one worked out (the Proton runs,
                             anti-cheat, the fit); verdict(...) and markdown(...) sum it up and share it

    huginn_deck.py run [--model lcd|oled] [--fps N] [--fsr] [--true-size] [--proton NAME] [--seconds N] EXE
    huginn_deck.py run [same] --name NAME -- COMMAND…     a game from its engine (Forge's "Run as a Steam Deck")

It shows how the game looks on the Deck's screen and how it reads at that size; it can't say how fast it runs on a
Deck (this computer isn't one), so Performance stays a check to make on one. A picture of the game is taken a while
after it starts (on Huginn's own desktop) for the fit and for checking text against 9- and 12-pixel guides.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import huginn_protontest as pt  # noqa: E402

DECK_HOME = pt.DATA_HOME / "deck"
DECKS = {
    "lcd": {"name": "Steam Deck LCD", "w": 1280, "h": 800, "hz": 60, "fps": [60, 40, 30], "mm": (150.8, 94.2)},      # 7.0", 16:10
    "oled": {"name": "Steam Deck OLED", "w": 1280, "h": 800, "hz": 90, "fps": [90, 60, 45, 30], "mm": (159.4, 99.6)},  # 7.4"
}
FSR_SIZE = (960, 600)
KEEP_RUNS = 10

# Valve's criteria for Verified: (id, group, the check, what it means and what to do, how it's answered)
CHECKS = [
    ("input.controller", "Input", "Everything works with the Deck's controls, as it starts",
     "The default controls reach all of the game. Nobody should have to change a setting to play with a controller.", "you"),
    ("input.glyphs", "Input", "On-screen buttons are the controller's, not keys",
     "Prompts match the controller in use (Deck, Steam Controller or Xbox), and no keyboard or mouse prompts show while a controller is "
     "in use. Steam Input's API gives the right ones.", "you"),
    ("input.text", "Input", "Typing works without a keyboard",
     "Where the game asks for text, it opens Steam's on-screen keyboard (ShowFloatingGamepadTextInput or ShowGamepadTextInput), "
     "or has its own that works with a controller in the player's language.", "you"),
    ("display.resolution", "Display", "It runs at 1280×800, or 1280×720",
     "1280×800 fills the Deck's 16:10 screen; 1280×720 (16:9, with bars above and below) is allowed.", "picture"),
    ("display.text", "Display", "The smallest text is at least 9 pixels tall at 1280×800",
     "12 pixels is better, and a setting for text size (and contrast) better still. Compare with the guides beside the picture.", "you"),
    ("seamless.warnings", "Seamlessness", "No warnings that the computer or its system isn't supported",
     "The game mustn't tell players their graphics card or Linux is unsupported.", "you"),
    ("seamless.launcher", "Seamlessness", "No launcher, or one that works with a controller",
     "A launcher has to meet all of the above too, and Valve strongly discourages making players go through one.", "you"),
    ("system.proton", "System support", "It runs on the Deck's system",
     "A game without a Linux build runs through Proton there. A bug in Proton that stops it, or makes it unplayable, makes it Unsupported.", "runs"),
    ("system.middleware", "System support", "Its anti-cheat and video play there",
     "Anti-cheat or video formats that don't work under Proton make it Unsupported.", "runs"),
    ("perf.default", "Performance", "30 frames a second at 800p, as it starts",
     "Its default settings on a Deck must give a playable frame rate. Only a Deck can say: this computer is faster than one, so "
     "check it on one (Sunna's game bar records test runs on any PC, and MangoHud's logs from a Deck open in Valhalla).", "you"),
]
GROUP_ORDER = ["Input", "Display", "Seamlessness", "System support", "Performance"]


# ------------------------------------------------------------------------------------------- the Deck's screen
def deck_command(cmd: list, env: dict = None, model: str = "lcd", fps: int = 0, fsr: bool = False, window: tuple = None,
                 gamescope: str = "gamescope", deck_env: bool = True) -> dict:
    """{"argv", "env"}: `cmd` inside gamescope as a Deck shows it. `window`: the window's own size (the Deck's real
    size on this monitor), else 1280×800."""
    d = DECKS.get(model) or DECKS["lcd"]
    fps = int(fps) if int(fps or 0) in d["fps"] else d["hz"]
    gw, gh = FSR_SIZE if fsr else (d["w"], d["h"])
    ow, oh = window or (d["w"], d["h"])
    argv = [gamescope, "-W", str(ow), "-H", str(oh), "-w", str(gw), "-h", str(gh), "-r", str(fps), "-S", "fit", "--force-windows-fullscreen"]
    if fsr:
        argv += ["-F", "fsr"]
    env = dict(env or {})
    if deck_env:
        env["SteamDeck"] = "1"
    return {"argv": argv + ["--"] + list(cmd), "env": env, "fps": fps, "game": (gw, gh), "window": (ow, oh)}


def true_size(model: str, displays: dict) -> tuple | None:
    """The window (w, h) that's as big as the Deck's screen on the main screen, or None when it doesn't say how big
    it is (a projector, a virtual machine) or says something unlikely."""
    outs = [o for o in (displays or {}).get("outputs", []) if o.get("enabled")]
    if not outs:
        return None
    o = next((o for o in outs if o.get("priority") == 1), outs[0])
    mm = o.get("sizeMM") or {}
    mode = next((m for m in o.get("modes", []) if m.get("id") == o.get("currentModeId")), None)
    if not mode or not mm.get("width") or not mm.get("height"):
        return None
    w = mode["size"]["width"]                             # (the mode and the millimetres are both the panel's own way up,
    scale = float(o.get("scale") or 1)                    #  turned or not)
    per_mm = (w / scale) / float(mm["width"])
    if not 1.2 <= per_mm <= 20:                           # (between about 30 and 500 pixels an inch)
        return None
    dw, dh = DECKS.get(model, DECKS["lcd"])["mm"]
    return round(dw * per_mm), round(dh * per_mm)


def fit_of(png: str) -> dict:
    """What the game drew in the window: the black bars round it (in the Deck's pixels), and in words."""
    from PySide6.QtGui import QImage
    img = QImage(png)
    if img.isNull():
        return {}
    img = img.convertToFormat(QImage.Format.Format_RGB32)
    w, h = img.width(), img.height()

    def dark(x, y):
        c = img.pixel(x, y)
        return (((c >> 16) & 255) * 30 + ((c >> 8) & 255) * 59 + (c & 255) * 11) / 100 < 14

    def row_dark(y):
        xs = range(0, w, max(1, w // 160))
        return sum(dark(x, y) for x in xs) >= 0.985 * len(xs)

    def col_dark(x):
        ys = range(0, h, max(1, h // 100))
        return sum(dark(x, y) for y in ys) >= 0.985 * len(ys)
    top = next((y for y in range(h // 2) if not row_dark(y)), h // 2)
    bottom = next((y for y in range(h // 2) if not row_dark(h - 1 - y)), h // 2)
    left = next((x for x in range(w // 2) if not col_dark(x)), w // 2)
    right = next((x for x in range(w // 2) if not col_dark(w - 1 - x)), w // 2)
    k = 1280.0 / w if w else 1
    cw, ch = round((w - left - right) * k), round((h - top - bottom) * k)
    out = {"w": w, "h": h, "top": round(top * k), "bottom": round(bottom * k), "left": round(left * k), "right": round(right * k), "contentW": cw, "contentH": ch}
    edge = max(2, round(h * 0.01))
    if cw <= 0 or ch <= 0 or ch < 200:
        out.update(fits="unknown", words="The picture is almost all black: the game hadn't drawn yet, or it's a dark scene. Take another look.")
    elif max(top, bottom, left, right) <= edge:
        out.update(fits="fills", words="It fills the Deck's 16:10 screen.")
    elif left <= edge and right <= edge and abs(top - bottom) <= edge + 1 and 1.70 <= cw / ch <= 1.82:
        out.update(fits="letterbox", words=f"16:9 ({cw}×{ch}) with bars above and below. That's allowed; 16:10 fills the Deck's screen.")
    else:
        out.update(fits="other", words=f"It draws {cw}×{ch} with bars round it. The Deck wants 1280×800, or 1280×720 at least. "
                                       "(A dark scene can look like bars: check the picture.)")
    return out


# ------------------------------------------------------------------------------------------- the checklist
def state_path(build: str, home: Path = DECK_HOME) -> Path:
    return Path(home) / f"{build}.json"


def load(build: str, home: Path = DECK_HOME) -> dict:
    try:
        got = json.loads(state_path(build, home).read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def save(build: str, state: dict, home: Path = DECK_HOME) -> None:
    import huginn_store
    huginn_store.write_json(state_path(build, home), state, mode=None, indent=1)


def worked_out(state: dict, proton_runs: list) -> dict:
    """The answers that can be worked out: {check id: {"v": "yes"|"no"|"", "why"}}."""
    out = {}
    if state.get("kind") == "linux":
        out["system.proton"] = {"v": "yes", "why": "A Linux build: it runs on the Deck's system without Proton."}
    else:
        done = [r for r in proton_runs if r.get("outcome") in ("passed", "closed", "crashed", "ended", "failed")]
        if done:
            last = max(done, key=lambda r: r.get("started") or 0)
            ok = last["outcome"] in ("passed", "closed")
            first = (last.get("findings") or [{}])[0].get("text", "")
            out["system.proton"] = {"v": "yes" if ok else "no", "why": f"{pt.outcome_words(last)} in {last.get('proton') or 'Proton'}" + ("" if ok or not first else f": {first}")}
    cheat = [f for r in proton_runs for f in (r.get("findings") or []) if f.get("kind") == "anticheat"]
    if cheat:
        out["system.middleware"] = {"v": "no", "why": cheat[0]["text"]}
    runs = [r for r in state.get("runs") or [] if (r.get("fit") or {}).get("fits") in ("fills", "letterbox", "other")]
    if runs:
        fit = runs[-1]["fit"]
        out["display.resolution"] = {"v": "yes" if fit["fits"] in ("fills", "letterbox") else "no", "why": fit["words"]}
    return out


def checklist(state: dict, proton_runs: list = ()) -> list:
    """Each check, with its answer: yours where you gave one, else the worked-out one, else none yet."""
    auto = worked_out(state, list(proton_runs))
    answers = state.get("answers") or {}
    rows = []
    for cid, group, title, hint, how in CHECKS:
        mine = answers.get(cid) or {}
        a = auto.get(cid) or {}
        v = mine.get("v") or a.get("v") or ""
        rows.append({"id": cid, "group": group, "title": title, "hint": hint, "how": how, "value": v, "mine": bool(mine.get("v")),
                     "why": a.get("why", ""), "note": mine.get("note", "")})
    return rows


def verdict(rows: list) -> dict:
    """{"words", "kind": verified|playable|unsupported|open, "done", "of"}: what the answers so far would come to."""
    done = sum(1 for r in rows if r["value"])
    if any(r["value"] == "no" and r["group"] == "System support" for r in rows):
        return {"kind": "unsupported", "done": done, "of": len(rows), "words": "As it stands it would be Unsupported: it has to run on the Deck's system first."}
    fails = [r for r in rows if r["value"] == "no"]
    if fails:
        return {"kind": "playable", "done": done, "of": len(rows),
                "words": f"As it stands it would be Playable at best: {len(fails)} " + ("check doesn't" if len(fails) == 1 else "checks don't") + " pass yet."}
    if done == len(rows):
        return {"kind": "verified", "done": done, "of": len(rows), "words": "Every check passes: ready to ask Valve for a review."}
    return {"kind": "open", "done": done, "of": len(rows), "words": f"{done} of {len(rows)} checked, none failing."}


def markdown(name: str, rows: list, when: float = None) -> str:
    v = verdict(rows)
    lines = [f"# Steam Deck checklist: {name}", "", f"Checked on {time.strftime('%Y-%m-%d', time.localtime(when or time.time()))} with Sunna OS. {v['words']}", ""]
    for group in GROUP_ORDER:
        lines.append(f"## {group}")
        for r in (r for r in rows if r["group"] == group):
            box = {"yes": "[x]", "no": "[ ] ✗", "": "[ ]"}[r["value"]]
            extra = r["note"] or ("" if r["mine"] else r["why"])
            lines.append(f"- {box} {r['title']}" + (f" — {extra}" if extra else ""))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# ------------------------------------------------------------------------------------------- a run as a Deck
def target_id(target: str, name: str = "", cwd: str = "") -> str:
    if name and not target:
        import hashlib
        return f"{pt.slug(name)}-{hashlib.sha1((cwd or os.getcwd()).encode('utf-8', 'replace')).hexdigest()[:8]}"
    return pt.build_id(target)


def compositor(method: str) -> str:
    try:
        from gi.repository import Gio
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        return bus.call_sync("org.huginn.Compositor", "/org/huginn/Compositor", "org.huginn.Compositor", method, None, None, 0, 3000, None).unpack()[0]
    except Exception:                                    # noqa: BLE001  (KWin's session, or none)
        return ""


def window_of(pids: set, windows: dict) -> dict | None:
    """The window of any of `pids` (gamescope's own, as it shows the game), from the compositor's window list."""
    for w in (windows or {}).get("windows") or []:
        if int(w.get("pid") or 0) in pids and not w.get("minimised") and w.get("w", 0) > 100:
            return w
    return None


def family(pid: int, proc: Path = Path("/proc")) -> set:
    """`pid` and everything it started."""
    kids, out = {}, {pid}
    for d in proc.iterdir():
        if d.name.isdigit():
            try:
                kids.setdefault(int((d / "stat").read_text().rsplit(")", 1)[1].split()[1]), []).append(int(d.name))
            except (OSError, ValueError, IndexError):
                continue
    todo = [pid]
    while todo:
        for k in kids.get(todo.pop(), []):
            if k not in out:
                out.add(k)
                todo.append(k)
    return out


def picture_of(pid: int, out_png: Path) -> bool:
    try:
        wins = json.loads(compositor("Windows") or "{}")
    except ValueError:
        return False
    w = window_of(family(pid), wins)
    if not w:
        return False
    import huginn_capture as hc
    return hc.own_grab(str(out_png), "", (w["x"], w["y"], w["w"], w["h"])) == "" and out_png.is_file()


def run(target: str = "", cmd: list = (), name: str = "", model: str = "lcd", fps: int = 0, fsr: bool = False, real_size: bool = False,
        proton: str = "", seconds: int = 0, shot_after: int = 15, say=print, stop_flag=None, home: Path = DECK_HOME,
        gamescope: str = None, displays: dict = None, grab=picture_of) -> dict:
    """Run a build (an .exe through Proton, a Linux program) or a command as a Deck shows it; record the run."""
    started = time.time()
    exe = str(Path(target).expanduser()) if target else ""
    windows = exe.lower().endswith(".exe")
    build = target_id(exe, name, os.getcwd())
    state = load(build, home)
    state.setdefault("name", name or (Path(exe).stem if exe else "Game"))
    state.setdefault("target", exe)
    state["kind"] = "windows" if windows else "linux"
    if not exe:                                           # a game run from its engine: how to run it again
        state.update(command=list(cmd), cwd=os.getcwd())
    entry = {"when": int(started), "model": model, "fps": 0, "fsr": fsr, "realSize": False, "outcome": "failed", "seconds": 0, "picture": "", "fit": {}, "note": ""}

    def finish(note=""):
        entry["note"] = note or entry["note"]
        state["runs"] = (state.get("runs") or [])[-(KEEP_RUNS - 1):] + [entry]
        save(build, state, home)
        if note:
            say(note)
        return dict(entry, build=build)
    gamescope = gamescope or shutil.which("gamescope") or shutil.which("gamescope", path="/usr/games")
    if not gamescope:
        return finish("gamescope isn't installed: it comes with Sunna OS for Game Mode. Software Update can put it back.")
    env, cwd, plan = {}, None, None
    if windows:
        if not Path(exe).is_file():
            return finish(f"{exe} isn't there. Export or package the Windows build first.")
        import huginn_games
        try:
            plan = pt.test_plan(exe, pt.pick_proton(pt.protons(), proton), pt.tools(), next((str(r) for r in huginn_games.steam_roots()), ""))
        except ValueError as err:
            return finish(str(err))
        command, env, cwd = plan["argv"], plan["env"], plan["cwd"]
        Path(plan["prefix"]).mkdir(parents=True, exist_ok=True)
    elif exe:
        if not os.path.isfile(exe):
            return finish(f"{exe} isn't there. Build it first.")
        command, cwd = [exe] + list(cmd), os.path.dirname(exe)
    else:
        command = list(cmd)
        if not command:
            return finish("Nothing to run.")
    window = None
    if real_size:
        if displays is None:
            try:
                displays = json.loads(compositor("Displays") or "{}")
            except ValueError:
                displays = {}
        window = true_size(model, displays)
        if not window:
            say("This screen doesn't say how big it is, so the game shows at 1280×800 pixels instead of the Deck's real size.")
    dc = deck_command(command, env, model, fps, fsr, window, gamescope)
    entry.update(fps=dc["fps"], realSize=bool(window))
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(started))
    rundir = Path(home) / build / "runs" / stamp
    rundir.mkdir(parents=True, exist_ok=True)
    if plan:
        dc["env"]["PROTON_LOG_DIR"] = str(rundir)
    d = DECKS.get(model) or DECKS["lcd"]
    say(f"{state['name']} as a {d['name']}: 1280×800, {dc['fps']} frames a second" + (", drawn at 960×600 and scaled up with FSR" if fsr else "")
        + (f", at the Deck's real size ({window[0]}×{window[1]} here)" if window else "") + ".")
    try:
        log = open(rundir / "output.log", "wb")
        proc = subprocess.Popen(dc["argv"], cwd=cwd, env=dict(os.environ, **dc["env"]), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, start_new_session=True)
    except OSError as err:
        return finish(f"gamescope didn't start: {err.strerror or err}")

    def pump():
        for line in iter(proc.stdout.readline, b""):
            log.write(line)
            try:
                say(line.decode("utf-8", "replace").rstrip("\n"))
            except (OSError, ValueError):
                pass
    reader = threading.Thread(target=pump, daemon=True)
    reader.start()
    shot_done = stopped = passed = False
    while proc.poll() is None:
        now = time.time() - started
        if not shot_done and now >= shot_after:
            shot_done = True
            png = rundir / "deck.png"
            try:
                got = grab(proc.pid, png)
            except Exception:                            # noqa: BLE001  (a run without its picture is still a run)
                got = False
            if got:
                entry["picture"] = str(png)
                entry["fit"] = fit_of(str(png))
                say("Picture taken: " + entry["fit"].get("words", ""))
            else:
                say("No picture of it: that needs Sunna's own desktop, with the game's window showing.")
        if stop_flag is not None and stop_flag.is_set():
            stopped = True
            break
        if seconds and now >= seconds:
            passed = True
            break
        time.sleep(0.25)
    if stopped or passed:
        if plan:
            pt._stop_tree(proc, plan)
        else:
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(proc.pid, sig)
                    proc.wait(timeout=2)
                    break
                except (ProcessLookupError, PermissionError):
                    break
                except subprocess.TimeoutExpired:
                    continue
    reader.join(timeout=5)
    log.close()
    took = int(time.time() - started)
    code = proc.returncode
    entry.update(seconds=took, outcome="stopped" if stopped else "passed" if passed else "closed" if code == 0 else "ended")
    for old in sorted(p for p in (Path(home) / build / "runs").iterdir() if p.is_dir())[:-KEEP_RUNS]:
        shutil.rmtree(old, ignore_errors=True)
    return finish({"stopped": f"Stopped after {took} s.", "passed": f"Still running after {took} s, so it was closed.",
                   "closed": f"Closed after {took} s.", "ended": f"It ended by itself after {took} s (code {code})."}[entry["outcome"]])


def main(argv: list = None) -> int:
    import argparse
    argv = list(sys.argv[1:] if argv is None else argv)
    tail = []
    if "--" in argv:
        at = argv.index("--")
        argv, tail = argv[:at], argv[at + 1:]
    ap = argparse.ArgumentParser(description="Run a game as a Steam Deck shows it.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("target", nargs="?", default="")
    r.add_argument("--name", default="")
    r.add_argument("--model", choices=sorted(DECKS), default="lcd")
    r.add_argument("--fps", type=int, default=0)
    r.add_argument("--fsr", action="store_true")
    r.add_argument("--true-size", action="store_true")
    r.add_argument("--proton", default="")
    r.add_argument("--seconds", type=int, default=0)
    a = ap.parse_args(argv)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    entry = run(a.target, tail, a.name, a.model, a.fps, a.fsr, a.true_size, a.proton, max(0, a.seconds), say=lambda s: print(s, flush=True), stop_flag=stop)
    return 0 if entry["outcome"] in ("passed", "closed", "stopped") else 1


if __name__ == "__main__":
    sys.exit(main())
