#!/usr/bin/env python3
"""Forge, round sixteen: the game Forge runs. Stutters traced to the code that ran long, the slowest functions and the
game's errors (the Running Game panel); saved scripts and resources reach the running game; a number dragged in the
editor changes in the game, member variables on its live objects too; bug reports from the game bar open beside the
code (the clip, the logs' places in the code as links, a note, text for the issue tracker).

The game parts run a real Godot 4 (GODOT4, default /tmp/rs/godot4/godot) headless, as Forge would; without one they
are skipped, and the rest still runs.
Usage: code_round16_test.py <kit root>   (not as root)"""
import json, os, struct, subprocess, sys, tempfile, textwrap, time
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("not as root")
home = tempfile.mkdtemp(prefix="code16-")
GODOT = os.environ.get("GODOT4", "/tmp/rs/godot4/godot")
HAVE_GODOT = os.access(GODOT, os.X_OK)
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache", XDG_DATA_HOME=home + "/data", QT_QPA_PLATFORM="offscreen",
                  HUGINN_SHOT_DELAY="900000", HUGINN_GODOT=GODOT if HAVE_GODOT else "", XDG_DOCUMENTS_DIR=home + "/Documents")
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
sys.path[:0] = [SRC + "/apps", SRC + "/shell"]
UI = len(sys.argv) > 2 and sys.argv[2] == "ui"
passed = failed = 0
said_qml = []


def ok(what, cond, extra=""):
    global passed, failed
    passed, failed = (passed + 1, failed) if cond else (passed, failed + 1)
    print("ok  " if cond else "FAIL", what, "" if cond else str(extra)[:700], flush=True)


def put(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8")
    return path


# ------------------------------------------------------------------------------------------- the game
game = Path(home) / "Godot" / "Lantern Keeper"
put(game / "project.godot", """
    config_version=5

    [application]
    config/name="Lantern Keeper"
    run/main_scene="res://main.tscn"
    """)
put(game / "main.tscn", """
    [gd_scene load_steps=2 format=3]

    [ext_resource type="Script" path="res://scripts/keeper.gd" id="1"]

    [node name="Keeper" type="Node2D"]
    script = ExtResource("1")
    """)
put(game / "scripts/keeper.gd", """
    class_name Keeper
    extends Node2D

    const SPIKE_EVERY = 20
    var speed := 300.0
    var t := 0

    func _process(_delta):
    \tt += 1
    \tif t % SPIKE_EVERY == 0:
    \t\tlight_every_lantern()
    \tif t % 15 == 0:
    \t\tprint("speed ", speed, " says ", word())
    \tif t == 30:
    \t\tpush_error("the lantern ran out of oil")

    func word():
    \treturn "before"

    func light_every_lantern():
    \tvar x = 0
    \tfor i in 2500000:
    \t\tx += i
    \treturn x
    """)
put(game / "shaders/glow.gdshader", "shader_type canvas_item;\nuniform float glow = 1.5;\nvoid fragment() {\n\tCOLOR = texture(TEXTURE, UV) * glow;\n}\n")

# a bug report, as the game bar writes one
reports = Path(home) / "Documents" / "Bug Reports"
bug = reports / "Lantern Keeper 2026-12-05 00.40.12"
put(bug / "logs" / "godot.log", """
    Godot Engine v4.7.2.stable.official
    speed 300.0 says before
    SCRIPT ERROR: Invalid access to property or key 'oil' on a base object of type 'Nil'.
       at: Keeper.refill (res://scripts/keeper.gd:18)
       GDScript backtrace (most recent call first):
           [0] refill (res://scripts/keeper.gd:18)
           [1] _process (res://scripts/keeper.gd:9)
    WARNING: The lantern flickered.
       at: push_warning (core/variant/variant_utility.cpp:1034)
    ERROR: Condition "!is_inside_tree()" is true.
       at: get_global_transform (scene/2d/node_2d.cpp:404)
    """)
put(bug / "logs" / "dotnet.log", "Unhandled exception. System.NullReferenceException: Object reference not set to an instance of an object.\n"
    "   at Lantern.Rope.Pull() in /home/user/Godot/Lantern Keeper/Source/Rope.cs:line 42\n   at Game.Tests.PlayerTests.Breaks() in /build/PlayerTests.cs:line 15\n")
put(game / "Source/Rope.cs", "class Rope { void Pull() { } }\n")
put(bug / "system.txt", "Sunna OS 1.0 (Ubuntu 26.04)\nKernel 6.17\nProcessor: AMD Ryzen 7 7840U\nGraphics: Radeon 780M, Mesa 26.0\n")
(bug / "clip.mp4").write_bytes(b"\0\0\0\x18ftypmp42")


def png(w: int, h: int) -> bytes:
    """A small real picture (the screen as it was), made here."""
    import zlib

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = b"".join(b"\0" + b"".join(bytes((20 + (x * 3) % 200, 40 + (y * 2) % 150, 120)) for x in range(w)) for y in range(h))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


(bug / "screen.png").write_bytes(png(64, 36))
(bug / "report.json").write_text(json.dumps({"app": "Lantern Keeper", "when": 1764916812, "clip": "clip.mp4", "seconds": 30, "picture": "screen.png",
                                             "logs": ["dotnet.log", "godot.log"], "frames": {"fps": 58.4, "low1": 31.0}, "proton": {}, "note": "",
                                             "project": {"engine": "godot", "name": "Lantern Keeper"}}))
other = reports / "Hollow Fjord 2026-12-04 10.00.00"
put(other / "report.json", json.dumps({"app": "Hollow Fjord", "when": 1764842400, "clip": "", "note": "falls through the floor", "project": {}}))

if not UI:
    from forge_core import godot_link as gl
    from forge_core import game as hg
    import huginn_bugcapture as bc

    # ---- Godot's encoding, both ways
    for v in (None, True, False, 7, -7, 1 << 40, -(1 << 40), 2.5, "", "lantern", "ålesund ✦", [1, "a", [2.0, None]], {"k": [1, 2], "n": None}):
        back = gl.decode(gl.encode(v))
        ok(f"a {type(v).__name__} goes to Godot and back: {str(v)[:24]}", back == v, back)
    ok("…a string's padding to four bytes", len(gl.encode("abc")) == 4 + 4 + 4 and len(gl.encode("abcd")) == 4 + 4 + 4)
    ok("…a list sent as Godot's PackedStringArray", gl.decode(gl.encode(gl.Packed(["res://a.gd", "res://b.tres"]))) == ["res://a.gd", "res://b.tres"]
       and struct.unpack("<I", gl.encode(gl.Packed([]))[:4])[0] == gl.PACKED_STRING)
    vec2 = struct.pack("<I2f", gl.VECTOR2, 1.5, -2.0)
    vec3 = struct.pack("<I3d", gl.VECTOR3 | gl.FLAG_64, 1.0, 2.0, 3.0)
    col = struct.pack("<I4f", gl.COLOR, 1.0, 0.5, 0.0, 1.0)
    oid = struct.pack("<IQ", gl.OBJECT | gl.OBJECT_AS_ID, 123456789012)
    typed = struct.pack("<III", gl.ARRAY | (1 << 16), gl.INT, 2) + gl.encode(4) + gl.encode(5)        # Array[int]
    np = struct.pack("<IIII", gl.NODE_PATH, 0x80000000 | 2, 1, 1) + gl._enc_str("root") + gl._enc_str("Keeper") + gl._enc_str("speed")
    ok("…what Godot sends: vectors (single and double), a colour, an object by id, a typed array, a node path",
       gl.decode(vec2) == (1.5, -2.0) and gl.decode(vec3) == (1.0, 2.0, 3.0) and gl.decode(col) == (1.0, 0.5, 0.0, 1.0)
       and gl.decode(oid) == 123456789012 and isinstance(gl.decode(oid), gl.ObjectId) and gl.decode(typed) == [4, 5] and gl.decode(np) == "/root/Keeper:speed",
       [gl.decode(x) for x in (vec2, vec3, col, oid, typed, np)])
    u = gl.Unframer()
    wire = gl.frame("output", [["hello\n"], [0]], 1) + gl.frame("set_pid", [42], 1)
    got = u.feed(wire[:7]) + u.feed(wire[7:30]) + u.feed(wire[30:])
    ok("messages come off the wire whole however the bytes arrive", got == [("output", 1, [["hello\n"], [0]]), ("set_pid", 1, [42])], got)
    for bad, why in ((struct.pack("<I", 9 << 20), "too big"), (struct.pack("<I", 4) + b"\xff\0\0\0", "unknown type")):
        try:
            gl.Unframer().feed(bad)
            ok(f"…something that isn't Godot is refused ({why})", False)
        except gl.LinkError:
            ok(f"…something that isn't Godot is refused ({why})", True)

    # ---- what the game says, read
    ok("a profiled function's name: file, line, name", gl.place_of("res://scripts/keeper.gd::19::Keeper.light_every_lantern") ==
       {"file": "res://scripts/keeper.gd", "line": 19, "name": "Keeper.light_every_lantern"})
    sigs = {0: "res://a.gd::3::A._process", 1: "res://a.gd::9::A.slow"}
    f = gl.read_profile_frame([7, 0.05, 0.049, 0.001, 0.0166, 0.048, 1, "audio", 2, "mix", 0.0001, 10, 0, 1, 0.001, 0.049, 0.0, 1, 1, 0.047, 0.047, 0.0], sigs)
    ok("a profiler frame: its times in ms, the servers' skipped, the functions slowest first",
       f["n"] == 7 and abs(f["ms"] - 50) < 1e-6 and f["functions"][0]["name"] == "A.slow" and abs(f["functions"][0]["selfMs"] - 47) < 1e-6 and f["functions"][1]["calls"] == 1, f)
    e = gl.read_error([0, 0, 1, 5, "res://a.gd", "A._process", 12, "push_error", "the lantern ran out", False, 6, "res://a.gd", "_process", 12, "res://b.gd", "tick", 3])
    ok("an error: what, where, and the calls that led there", e["message"] == "the lantern ran out" and e["file"] == "res://a.gd" and e["line"] == 12
       and [s["func"] for s in e["stack"]] == ["_process", "tick"] and not e["warning"], e)
    tree = gl.read_tree([2, "root", "Window", 1, "", 0, 1, "Keeper", "Keeper", 2, "res://main.tscn", 3, 0, "Lamp", "Sprite2D", 3, "", 3, 0, "HUD", "res://hud.gd", 4, "", 3])
    ok("the scene tree: each node's path, and a script's class (or its path)", [(n["path"], n["type"]) for n in tree] ==
       [("/root", "Window"), ("/root/Keeper", "Keeper"), ("/root/Keeper/Lamp", "Sprite2D"), ("/root/HUD", "res://hud.gd")], tree)
    h = gl.Hitches(1000 / 60)
    quiet = [h.add({"n": i, "ms": 5.0, "processMs": 5, "physicsMs": 0, "scriptMs": 1, "functions": []}, at=i / 60) for i in range(40)]
    big = h.add({"n": 40, "ms": 48.0, "processMs": 48, "physicsMs": 0, "scriptMs": 45, "functions": [{"file": "res://a.gd", "line": 9, "name": "A.slow", "selfMs": 44.0,
                                                                                                    "totalMs": 44.0, "calls": 1}]}, at=40 / 60)
    slow_all = gl.Hitches(1000 / 60)
    alw = [slow_all.add({"n": i, "ms": 25.0, "processMs": 25, "physicsMs": 0, "scriptMs": 1, "functions": []}) for i in range(60)]
    ok("a stutter: a frame over the budget that took twice the usual, with what took the time", not any(quiet) and big and big["usualMs"] == 5.0
       and big["blame"] == "slow (a.gd) took 44 ms", big)
    ok("…a game that's slow all the time isn't one long list of stutters", not any(alw))
    ok("…the slowest functions add up over the frames", h.slowest()[0]["name"] == "A.slow" and h.slowest()[0]["selfMs"] == 44.0)

    # ---- Forge's side: which runs reach it, where the code is, numbers
    G = "/home/astrid/.local/share/huginn/godot/4.7.2/godot"
    ok("Forge's runs of the game reach it (Run, Run the Game, Run as a Steam Deck); the editor, exports, imports and checks don't",
       hg.godot_run(f"{G} --path .", G) and hg.godot_run(f"gamescope -W 1280 -H 800 -r 60 -- {G} --path .", G)
       and not any(hg.godot_run(c, G) for c in (f"{G} --editor --path .", f"{G} --headless --path . --export-release Linux out", f"{G} --headless --path . --import",
                                                 f"{G} --headless --path . --quit", f"{G} -s --path . addons/gut/gut_cmdln.gd", f"{G} --path . --remote-debug tcp://x:1")))
    ok("res:// paths are the project's", hg.res_to_rel("res://scripts/keeper.gd", game) == "scripts/keeper.gd" and hg.res_to_rel(str(game / "a/b.gd"), game) == "a/b.gd"
       and hg.res_to_rel("/usr/share/x.gd", game) == "")
    text = (game / "scripts/keeper.gd").read_text()
    ok("a profiled function opens at its `func` line (Godot names it by the line after)", hg.func_line(text, 20, "Keeper.light_every_lantern") == 19
       and hg.func_line(text, 9, "Keeper._process") == 7, (hg.func_line(text, 20, "Keeper.light_every_lantern"), hg.func_line(text, 9, "Keeper._process")))
    ok("a member variable given a plain number is one to set live", hg.member_of("var speed := 300.0") == ("speed", 300.0) and hg.member_of("@export var jump: float = 4") == ("jump", 4.0)
       and hg.member_of("@export_range(0, 10) var lives = 3") == ("lives", 3) and hg.member_of("var t := 0  # frames") == ("t", 0)
       and hg.member_of("const SPIKE_EVERY = 20") is None and hg.member_of("var pos := Vector2(1, 2)") is None and hg.member_of('var name: String = "4"') is None)
    ok("dragging a number keeps its shape", [hg.step_number("300", 1), hg.step_number("300.0", 3), hg.step_number("4.25", -1), hg.step_number("-1", 2), hg.step_number("0.5", -6)]
       == ["301", "300.3", "4.24", "1", "-0.1"], [hg.step_number("300", 1), hg.step_number("300.0", 3), hg.step_number("4.25", -1), hg.step_number("-1", 2), hg.step_number("0.5", -6)])

    # ---- a bug report knows its game
    old_cwd = os.getcwd()
    os.chdir(game / "scripts")
    where, engine, name = bc.project_of(os.getcwd())
    ok("a bug report's game: the project the game ran from (looking up from where it ran)", (where, engine, name) == (str(game), "godot", "Lantern Keeper"))
    got = bc.capture("Lantern Keeper", pid=os.getpid(), grab=lambda png, where: "no", base=Path(home) / "captures", scrub=lambda s: s, now=1764916900)
    os.chdir(old_cwd)
    rep = json.loads((Path(got["folder"]) / "report.json").read_text())
    ok("…kept in its report by name (not where it is on this computer); the game bar is told where", rep.get("project") == {"engine": "godot", "name": "Lantern Keeper"}
       and got.get("project") == str(game) and str(game) not in (Path(got["folder"]) / "report.json").read_text(), (rep.get("project"), got.get("project")))

    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])

    def spin(ms=80):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def until(cond, ms=15000):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            if cond():
                return True
            spin(60)
        return cond()

    import huginn_code as hcode
    said = []
    c = hcode.Code()
    c._client_for = lambda *a, **k: None
    c.said.connect(lambda t, b: said.append((t, b)))
    c.openFolder(str(game))
    spin(300)

    # ---- bug reports beside the code
    bugs = c.bugs
    rows = bugs.reports
    ok("Bug Reports: newest first, this game's marked", [r["app"] for r in rows] == ["Lantern Keeper", "Hollow Fjord"] and rows[0]["mine"] and not rows[1]["mine"]
       and rows[0]["clip"] and rows[1]["note"] == "falls through the floor", rows)
    r = bugs.read(str(bug))
    where = [(p["rel"], p["line0"]) for p in r["places"]]
    ok("a report's logs point into the code: GDScript errors and their backtrace, C# and .NET's file:line (found in the project)",
       ("scripts/keeper.gd", 17) in where and ("scripts/keeper.gd", 8) in where and ("Source/Rope.cs", 41) in where
       and not any("variant_utility" in p["rel"] or "node_2d" in p["rel"] for p in r["places"]), r["places"])
    first = next(p for p in r["places"] if p["line0"] == 17)
    ok("…each with what went wrong there", "Invalid access to property or key 'oil'" in first["what"], first)
    glog = next(lg for lg in r["logs"] if lg["name"] == "godot.log")
    kinds = {row["text"].strip()[:14]: row["kind"] for row in glog["rows"] if row["text"].strip()}
    ok("…the log's lines: errors and warnings marked, the places links", kinds.get("SCRIPT ERROR: ") == "bad" and kinds.get("WARNING: The l") == "warn"
       and any(row["rel"] == "scripts/keeper.gd" for row in glog["rows"]), kinds)
    ok("…the clip and the screen as files to show, the computer's details", r["clip"].startswith("file://") and r["clip"].endswith("clip.mp4")
       and r["picture"].endswith("screen.png") and "Radeon 780M" in r["system"])
    issue = bugs.issueText(str(bug))
    ok("Copy for the Issue Tracker: the places in the code, the frames, the computer, the .zip", "`scripts/keeper.gd:18`" in issue and "58.4 fps" in issue
       and "Radeon 780M" in issue and ".zip" in issue, issue)
    bugs.setNote(str(bug), "The lantern goes out when you refill it twice.")
    rep = json.loads((bug / "report.json").read_text())
    ok("a note goes in the report (and note.txt, and the .zip again), as Valhalla's does", rep["note"].startswith("The lantern goes out") and (bug / "note.txt").is_file()
       and (reports / (bug.name + ".zip")).is_file() and "The lantern goes out" in bugs.issueText(str(bug)))
    c._keep()
    state = Path(home) / "data/huginn/code.json"
    ok("a report alone finds its project among Forge's recent ones", hg.project_for_report(str(bug)) == str(game),
       (hg.project_for_report(str(bug)), state.read_text()[:300] if state.is_file() else None))

    # ---- the ways in: Valhalla's Open in Forge, the game bar's notification, a Forge that's already open
    import huginn_gametesting as hgt
    launched = []
    real_popen = subprocess.Popen

    class FakePopen:
        def __init__(self, argv, **kw):
            launched.append(argv)
    hgt.subprocess.Popen = FakePopen
    t = hgt.Testing(False, bugs=reports)
    t.refresh()
    row = next((b for b in t.property("bugs") if b["app"] == "Lantern Keeper"), {})
    t.openInForge(str(bug))
    hgt.subprocess.Popen = real_popen
    ok("Valhalla's bug report: its game known, Open in Forge opens the project with the report",
       row.get("project") == "Lantern Keeper" and launched and launched[-1][-4:] == ["code", str(game), "--page", f"bug:{bug}"], (row.get("project"), launched))
    import huginn_gametest as ggt
    launched.clear()
    ggt.subprocess = __import__("subprocess")
    sp = __import__("subprocess")
    sp.Popen, keep_popen = FakePopen, sp.Popen
    ggt.GameTest._open_forge(str(game), bug)
    sp.Popen = keep_popen
    ok("the game bar's Bug captured: Open in Forge, with the game's project", launched and launched[-1][-4:] == ["code", str(game), "--page", f"bug:{bug}"], launched)
    first, second = hcode.Code(), hcode.Code()
    first._client_for = second._client_for = lambda *a, **k: None
    asked = []
    first.bugAsked.connect(asked.append)
    ok("one Forge: the first listens", first.listen(""))
    first.openFolder(str(game))
    handed = not second.listen(str(game), str(bug))
    until(lambda: asked, 4000)
    ok("…a second start hands the bug report to it, and stops (its project kept)", handed and asked == [str(bug)] and first._root.resolve() == game.resolve(), (handed, asked, first._root))
    first._door.close()

    # ---- the game Forge runs (the real Godot 4)
    if not HAVE_GODOT:
        print("ok   (the running game's checks were skipped: no Godot 4 at", GODOT + ")")
    else:
        gs = c.game
        ok("a Godot 4 project: Forge listens for the game it runs", gs.state["on"] and not gs.state["running"])
        run_cmd = gs.decorate(f"{GODOT} --path .")
        ok("…Run gives the game the way to reach Forge; the editor isn't", "--remote-debug tcp://127.0.0.1:" in run_cmd and gs.decorate(f"{GODOT} --editor --path .") == f"{GODOT} --editor --path .")
        task = next(t for t in c.build.property("tasks") if t["id"] == "godot:run")
        ok("…Build's Run the Game too", "--remote-debug" in c._build._decorate(task["command"]), task)
        link = c._game._link
        printed, sent = [], []
        link.printed.connect(printed.append)
        real_send = link.send
        link.send = lambda m, d, th=None: (sent.append((m, d)), real_send(m, d, th))[1]
        g = subprocess.Popen(["bash", "-c", gs.decorate(f"{GODOT} --headless --path . --max-fps 60")], cwd=str(game), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        until(lambda: gs.state["running"] and gs.state["name"], 20000)
        ok("the game reaches Forge: its name, its frames", gs.state["running"] and gs.state["name"] == "Lantern Keeper", gs.state)
        until(lambda: len(gs.hitches) >= 2 and len(gs.errors) >= 1, 20000)
        hs = gs.hitches
        top = hs[0]["functions"][0] if hs and hs[0]["functions"] else {}
        ok("a stutter is traced to the function that ran long, opening at its `func` line", hs and top.get("short") == "light_every_lantern" and top.get("rel") == "scripts/keeper.gd"
           and top.get("line0") == 19 and top.get("where") == "keeper.gd:20" and hs[0]["ms"] > 16.7 and "light_every_lantern" in hs[0]["blame"], hs[:1])
        ok("…the slowest functions over the run", gs.slowest and gs.slowest[0]["short"] == "light_every_lantern" and gs.slowest[0]["calls"] >= 2, gs.slowest[:2])
        ok("…the frame graph has the stutters marked", any(x["hitch"] for x in gs.graph) and len(gs.graph) > 30)
        errs = [x for x in gs.errors if "oil" in x["message"]]
        ok("the game's errors: what and where, with the calls that led there", errs and errs[0]["rel"] == "scripts/keeper.gd" and errs[0]["line0"] == 14
           and errs[0]["stack"] and errs[0]["stack"][0]["func"] == "_process", gs.errors[:2])
        c.openFile(str(game / "scripts/keeper.gd"))
        spin(200)
        i = c.current
        c.edit(i, c.textOf(i).replace('return "before"', 'return "after"'))
        c.save(i)
        until(lambda: any("says after" in p for p in printed), 8000)
        ok("a saved script runs in the game straight away (what it holds is kept)", any("says after" in p for p in printed) and ("reload_scripts", ["res://scripts/keeper.gd"]) in sent,
           (printed[-3:], sent[-3:]))
        lines = c.textOf(i).split("\n")
        ln = next(k for k, s in enumerate(lines) if s.startswith("var speed"))
        c.edit(i, c.textOf(i).replace("var speed := 300.0", "var speed := 450.5"))
        said.clear()
        got = c.game.tweak(i, ln)
        until(lambda: any("speed 450.5" in p for p in printed), 8000)
        ok("a member variable tweaked: set on the live object, the file saved", got == "speed" and any("speed 450.5" in p for p in printed) and not c._docs[i].dirty
           and any("speed = 450.5 on 1 object" in t for t, _b in said), (got, printed[-2:], said[-2:]))
        c.openFile(str(game / "shaders/glow.gdshader"))
        spin(200)
        j = c.current
        c.edit(j, c.textOf(j).replace("glow = 1.5", "glow = 2.0"))
        c.save(j)
        spin(300)
        ok("a saved shader is loaded again in the game", ("scene:reload_cached_files", [["res://shaders/glow.gdshader"]]) in sent, sent[-2:])
        c.game.watch(False)
        spin(500)
        before = c._game._link.hitches.frames
        spin(700)
        ok("Watch for stutters off: the game stops profiling", c._game._link.hitches.frames == before and ("profiler:servers", [False]) in sent)
        c.game.setSendSaves(False)
        sent.clear()
        c.edit(i, c.textOf(i).replace('return "after"', 'return "again"'))
        c.save(i)
        spin(300)
        ok("Send saved changes off: a save stays on disk", not any(m == "reload_scripts" for m, _d in sent))
        c.game.setSendSaves(True)
        g.kill()
        g.wait()
        until(lambda: not c.game.state["running"], 5000)
        ok("the game closed: Forge says so, and keeps what it found", not c.game.state["running"] and len(c.game.hitches) >= 2)

    # ---- the window (with the real game, when there is one)
    proc = subprocess.run([sys.executable, __file__, SRC, "ui", str(game), str(bug)], capture_output=True, text=True, timeout=300, env=dict(os.environ))
    for line in proc.stdout.splitlines():
        if line.startswith(("ok  ", "FAIL")):
            print(line, flush=True)
            passed, failed = (passed + 1, failed) if line.startswith("ok") else (passed, failed + 1)
    if "passed," not in proc.stdout:
        failed += 1
        print("FAIL the window's checks didn't finish:", proc.stderr[-1500:])
    print(f"{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)


def ui(engine):
    global failed
    from PySide6.QtCore import Q_ARG, QEventLoop, QMetaObject, QTimer
    from PySide6.QtGui import QGuiApplication

    def call(obj, fn, *args):
        QMetaObject.invokeMethod(obj, fn, *[Q_ARG("QVariant", a) for a in args])

    def spin(ms=80):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def walk(item):
        yield item
        for k in item.childItems():
            yield from walk(k)

    def find(root, name):
        return next((it for it in walk(root.contentItem()) if it.objectName() == name), None)

    def texts(item):
        return [str(it.property("text")) for it in walk(item) if it.isVisible() and it.property("text") is not None]
    g = None
    try:
        root = engine.rootObjects()[0]
        be = engine.rootContext().contextProperty("Backend")
        where, bug_folder = UI_WHERE, UI_BUG
        spin(600)
        # the bug report view
        call(root, "openBug", bug_folder)
        spin(400)
        view = find(root, "bugView")
        ok("a bug report opens beside the code: its game, where the logs point, the log", view is not None and view.isVisible() and str(find(root, "bugTitle").property("text")) == "Lantern Keeper"
           and find(root, "bugPlaces").property("count") >= 3 and find(root, "logRows").property("count") >= 3,
           (find(root, "bugPlaces").property("count") if find(root, "bugPlaces") else None))
        if os.environ.get("SHOT_DIR"):
            root.grabWindow().save(os.path.join(os.environ["SHOT_DIR"], "forge-bug.png"))
        root.setProperty("bug", None)
        spin(200)
        rail = find(root, "rail-game")
        ok("the rail has the Running Game and Bug Reports in a Godot project", rail is not None and rail.isVisible() and find(root, "rail-bugs").isVisible())
        if not HAVE_GODOT:
            ok("no QML complaints", not said_qml, said_qml[:4])
            raise SystemExit
        gs = be.property("game")
        g = subprocess.Popen(["bash", "-c", gs.decorate(f"{GODOT} --headless --path . --max-fps 60")], cwd=where, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(200):
            spin(100)
            if gs.property("state")["running"] and len(gs.property("hitches")) >= 2:
                break
        call(root, "showPanel", "game")
        spin(500)
        panel = find(root, "gamePanel")
        ok("the Running Game panel: the game and its frame rate, the graph, its stutters", panel is not None and panel.isVisible()
           and str(find(root, "gameSays").property("text")).startswith("Lantern Keeper") and find(root, "frameGraph").isVisible()
           and find(root, "hitchList").property("count") >= 2, texts(panel)[:8] if panel else None)
        pill = find(root, "gamePill")
        ok("…the status bar shows it running, with its stutters", pill is not None and pill.isVisible() and any("stutter" in t for t in texts(pill)), texts(pill) if pill else None)
        if os.environ.get("SHOT_DIR"):
            root.grabWindow().save(os.path.join(os.environ["SHOT_DIR"], "forge-game.png"))
        be.openFile(str(Path(where) / "scripts/keeper.gd"))
        spin(600)
        view = next((it for it in walk(root.contentItem()) if it.objectName() == "editor" and it.isVisible()), None)
        text = str(view.property("text"))
        view.setProperty("cursorPosition", text.index("450.5") + 2 if "450.5" in text else text.index("300.0") + 2)
        spin(500)
        tp = find(root, "tweakPill")
        ok("a number under the cursor while the game runs: the handle to change it live", tp is not None and tp.isVisible())
        if os.environ.get("SHOT_DIR"):
            root.grabWindow().save(os.path.join(os.environ["SHOT_DIR"], "forge-tweak.png"))
        larger = next((it for it in walk(tp) if str(it.property("name") or "").startswith("Larger, in the running game")), None)
        QMetaObject.invokeMethod(larger, "clicked")
        spin(1500)
        now = str(view.property("text"))
        doc = next(d for d in be._docs if d.path.endswith("keeper.gd"))
        ok("…Larger: the number in the code goes up, saved, and on its way to the game", ("var speed := 450.6" in now or "var speed := 300.1" in now) and not doc.dirty
           and ("var speed := 450.6" in Path(doc.path).read_text() or "var speed := 300.1" in Path(doc.path).read_text()), now[:200])
        ok("no QML complaints", not said_qml, said_qml[:4])
    except SystemExit:
        pass
    except Exception:
        import traceback
        traceback.print_exc()
        failed += 1
    if g is not None:
        g.kill()
        g.wait()
    QGuiApplication.instance().quit()


if UI:
    import huginn_app as ha
    from PySide6.QtCore import QTimer as _QTimer, qInstallMessageHandler
    qInstallMessageHandler(lambda kind, ctx, msg: said_qml.append(msg) if "qml" in msg.lower() and ("Error" in msg or "TypeError" in msg or "ReferenceError" in msg
                                                                                                     or "binding loop" in msg.lower()) else None)

    class Engine(ha.QQmlApplicationEngine):
        def load(self, *a):
            super().load(*a)
            _QTimer.singleShot(900, lambda: ui(self))
    ha.QQmlApplicationEngine = Engine
    where = UI_WHERE = sys.argv[3]
    UI_BUG = sys.argv[4]
    keep = sys.argv[:]
    sys.argv = ["huginn_app.py", "code", where, "--shot", os.path.join(home, "shot.png")]
    try:
        ha.main()
    except SystemExit:
        pass
    sys.argv = keep
    if passed + failed == 0:
        print("FAIL the window didn't load")
        failed += 1
    print(f"{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)
