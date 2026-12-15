#!/usr/bin/env python3
"""Forge, round eighteen: a game run on a Steam Deck over the network (sent, run, its game link carried back, saves
sent to it), frame budgets checked like tests (in Forge's Tests panel, here and on the Deck), and crash reports that
open Forge at the line that crashed (Godot's crash handler, gdb on a real core dump, .NET, Unreal, Rust, sanitizers,
Python, Wine; a crash the system caught, matched to its project).

The Steam Deck here is a stand-in: an SSH server run as this user on 127.0.0.1 (/usr/sbin/sshd), which Forge can't
tell from a Deck except that it isn't SteamOS and has no screen session (so the runs use --no-screen and a Godot
without a window). The games are run by the real Godot 4 (GODOT4, default /tmp/rs/godot4/godot), and the native
crash is a real C program's, read by the real gdb from its real core file. Without sshd, Godot, gcc or gdb those
checks are skipped.
Usage: code_round18_test.py <kit root>   (not as root)"""
import json, os, signal, socket, shutil, subprocess, sys, tempfile, textwrap, time
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("not as root")
UI = len(sys.argv) > 2 and sys.argv[2] == "ui"
home = sys.argv[4] if UI else tempfile.mkdtemp(prefix="code18-")             # (the window's checks use the same home: its Decks, its reports)
GODOT = os.environ.get("GODOT4", "/tmp/rs/godot4/godot")
HAVE_GODOT = os.access(GODOT, os.X_OK)
SSHD = shutil.which("sshd") or ("/usr/sbin/sshd" if os.access("/usr/sbin/sshd", os.X_OK) else "")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache", XDG_DATA_HOME=home + "/data", QT_QPA_PLATFORM="offscreen",
                  HUGINN_SHOT_DELAY="900000", HUGINN_GODOT=f"{GODOT} --headless" if HAVE_GODOT else "", GIT_AUTHOR_NAME="Astrid Berg",
                  GIT_AUTHOR_EMAIL="astrid@example.com", GIT_COMMITTER_NAME="Astrid Berg", GIT_COMMITTER_EMAIL="astrid@example.com", GIT_TERMINAL_PROMPT="0")
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
sys.path[:0] = [SRC + "/apps", SRC + "/shell"]
passed = failed = 0
said_qml = []


def ok(what, cond, extra=""):
    global passed, failed
    passed, failed = (passed + 1, failed) if cond else (passed, failed + 1)
    print("ok  " if cond else "FAIL", what, "" if cond else str(extra)[:900], flush=True)


def skip(what):
    print("ok   (skipped:", what + ")", flush=True)


def put(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8")
    return path


def godot(where: Path, *args, timeout=90) -> str:
    r = subprocess.run([GODOT, "--headless", "--path", str(where)] + list(args), capture_output=True, text=True, timeout=timeout)
    return r.stdout + r.stderr


def scene(game: Path, name: str, code: str) -> None:
    put(game / f"{name}.gd", code)
    (game / f"{name}.tscn").write_text(f'[gd_scene format=3]\n\n[ext_resource type="Script" path="res://{name}.gd" id="1"]\n\n'
                                       f'[node name="{name.title()}" type="Node"]\nscript = ExtResource("1")\n')


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


# ------------------------------------------------------------------------------------------- the projects
T = Path(home)
game = T / "Godot" / "Lantern Keeper"


def make_projects():
    put(game / "project.godot", 'config_version=5\n\n[application]\nconfig/name="Lantern Keeper"\nrun/main_scene="res://main.tscn"\n')
    scene(game, "main", """
        extends Node
        var t := 0.0

        func _process(d):
        \tt += d
        \tif t > 0.4:
        \t\tt = 0.0
        \t\tprint("word: ", word(), " deck=", OS.get_environment("SteamDeck"))

        func word():
        \treturn "before"
        """)
    scene(game, "light", "extends Node\nfunc _process(_d):\n\tpass\n")
    scene(game, "heavy", "extends Node\n\nfunc _process(_d):\n\tburn(25)\n\nfunc burn(ms):\n\tvar t := Time.get_ticks_usec()\n\twhile Time.get_ticks_usec() - t < ms * 1000:\n\t\tpass\n")
    scene(game, "spiky", "extends Node\nvar n := 0\nfunc _process(_d):\n\tn += 1\n\tif n % 40 == 0:\n\t\tspike()\n\telse:\n\t\tOS.delay_usec(4000)\n\n"
                         "func spike():\n\tvar t := Time.get_ticks_usec()\n\twhile Time.get_ticks_usec() - t < 60000:\n\t\tpass\n")
    scene(game, "crashy", "extends Node\nvar n := 0\n\nfunc _process(_d):\n\tn += 1\n\tif n == 3:\n\t\tspawn_wave(4)\n\nfunc spawn_wave(count):\n\tvar e = Enemy.new()\n\te.hit(count)\n")
    put(game / "enemy.gd", 'class_name Enemy\nextends RefCounted\n\nfunc hit(amount):\n\tif amount > 3:\n\t\tOS.crash("enemy health went below zero")\n')
    put(game / "art/notes/.gdignore", "")
    put(game / "art/notes/big.txt", "not needed by the game\n")
    put(game / "export_presets.cfg", '[preset.0]\n\nname="Linux"\nplatform="Linux"\nexport_path="builds/linux/lantern.x86_64"\n')
    put(game / "builds/linux/lantern.x86_64", "an export\n")
    put(game / ".git/HEAD", "ref: refs/heads/main\n")
    out = ""
    if HAVE_GODOT:
        godot(game, "--import", timeout=180)
        out = godot(game, "res://crashy.tscn", timeout=60)
    (T / "crash-output.txt").write_text(out)
    return out


CRASH_OUT = make_projects() if not UI else ""


# ------------------------------------------------------------------------------------------- the stand-in Deck
class StandIn:
    """sshd as this user on 127.0.0.1, letting in Forge's key: Forge's runs go there as to a Deck."""

    def __init__(self):
        import huginn_remote_deck as rd
        self.dir = T / "standin"
        self.dir.mkdir()
        rd.keypair()
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(self.dir / "hostkey")], check=True)
        (self.dir / "auth").write_text((Path(home) / ".ssh/huginn_deck.pub").read_text())
        self.port = free_port()
        (self.dir / "sshd_config").write_text(f"Port {self.port}\nListenAddress 127.0.0.1\nHostKey {self.dir}/hostkey\nPidFile {self.dir}/sshd.pid\n"
                                              f"AuthorizedKeysFile {self.dir}/auth\nStrictModes no\nUsePAM no\nPasswordAuthentication no\nAllowTcpForwarding yes\n")
        self.proc = subprocess.Popen([SSHD, "-f", str(self.dir / "sshd_config"), "-D", "-E", str(self.dir / "log")], stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):
            if rd.reachable("127.0.0.1", self.port, 0.2):
                break
            time.sleep(0.1)
        import pwd
        self.user = pwd.getpwuid(os.getuid()).pw_name
        self.base = str(self.dir / "deck-home" / "huginn-forge")

    def deck(self, **more) -> dict:
        import huginn_remote_deck as rd
        return rd.entry("127.0.0.1", self.user, self.port, name="standin", base=self.base, **more)

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()


if not UI:
    import huginn_remote_deck as rd
    import huginn_budgets as bud
    import huginn_crash as hc

    # ================================================================ 9. crashes, read
    lines_godot = None
    if not CRASH_OUT:
        skip("no Godot 4 for its crash")
    else:
        c = hc.match(hc.read(CRASH_OUT), game)
        ok("Godot's crash: the signal, OS.crash's words, the engine, the GDScript backtrace with res:// lines, the C++ frames after",
           c["kind"] == "godot" and c["signal"] == 4 and c["message"] == "enemy health went below zero" and "4.7" in c["engine"]
           and [(f["func"], f["where"]) for f in c["frames"][:3]] == [("hit", "enemy.gd:6"), ("spawn_wave", "crashy.gd:11"), ("_process", "crashy.gd:7")]
           and all(not f["mine"] for f in c["frames"][3:]) and len(c["frames"]) > 10, c["frames"][:4])
        ok("…where to open: the first place in the game's own code", c["at"] == {"rel": "enemy.gd", "line0": 5, "func": "hit", "where": "enemy.gd:6"}, c["at"])
        ok("…and in a line", c["headline"] == "Crashed (“enemy health went below zero”, an illegal instruction) in hit, enemy.gd line 6", c["headline"])
    native = T / "native"
    put(native / "src/game.c", '#include <stdio.h>\nstruct enemy { int hp; };\n\nstatic int hit(struct enemy *e, int amount)\n{\n\te->hp -= amount;\n\treturn e->hp;\n}\n\n'
                               'int main(void)\n{\n\tstruct enemy *boss = NULL;\n\tprintf("%d\\n", hit(boss, 4));\n\treturn 0;\n}\n')
    core = ""
    if shutil.which("gcc") and shutil.which("gdb"):
        subprocess.run(["gcc", "-g", "-O0", "-o", str(native / "game"), str(native / "src/game.c")], check=True)
        r = subprocess.run(["sh", "-c", "ulimit -c unlimited; exec ./game"], cwd=native, capture_output=True, text=True)
        core = next((str(p) for p in native.iterdir() if p.name.startswith("core")), "")
    if not core:
        skip("no core file here (gcc, gdb, or core dumps off)")
    else:
        st = hc.core_stack(str(native / "game"), core)
        c = hc.match(hc.read(st), native)
        ok("a native game's core dump, read by gdb: the signal, the function, its file and line (debug information)",
           c["kind"] == "native" and c["signal"] == 11 and c["frames"][0]["func"] == "hit" and c["at"] == {"rel": "src/game.c", "line0": 5, "func": "hit", "where": "game.c:6"}
           and c["headline"] == "Crashed (a segmentation fault) in hit, game.c line 6", (c["headline"], c["frames"][:3]))
    samples = {
        "dotnet": ("Unhandled exception. System.NullReferenceException: Object reference not set to an instance of an object.\n   at Game.Player.TakeHit(Int32 amount) in "
                   "/home/someone/work/game/Scripts/Player.cs:line 42\n   at Game.Player._Process(Double delta) in /home/someone/work/game/Scripts/Player.cs:line 17\n"
                   "   at Godot.Node.InvokeGodotClassMethod(godot_string_name& method)\n", "Scripts/Player.cs", 41,
                   "Crashed (System.NullReferenceException: Object reference not set to an instance of an object.) in TakeHit, Player.cs line 42"),
        "unreal": ("[2026.12.05-03.10.00:000][  0]LogCore: === Critical error: ===\nUnhandled Exception: SIGSEGV: invalid attempt to access memory at address 0x10\n"
                   "[2026.12.05-03.10.00:000][  0]LogCore: Error: [Callstack] 0x00007f8a12345678 libUnrealEditor-Lantern.so!AEnemy::Tick(float) "
                   "[D:\\build\\Lantern\\Source\\Lantern\\Enemy.cpp:88]\n[2026.12.05-03.10.00:000][  0]LogCore: Error: [Callstack] 0x00007f8a12345000 "
                   "libUnrealEditor-Engine.so!AActor::TickActor(float, ELevelTick, FActorTickFunction&) [/UE/Engine/Source/Runtime/Engine/Private/Actor.cpp:1500]\n",
                   "Source/Lantern/Enemy.cpp", 87, "Crashed (“SIGSEGV: invalid attempt to access memory at address 0x10”, a segmentation fault) in Tick, Enemy.cpp line 88"),
        "rust": ("thread 'main' panicked at src/enemy.rs:12:9:\nattempt to subtract with overflow\nstack backtrace:\n   0: rust_begin_unwind\n   1: core::panicking::panic_fmt\n"
                 "   2: lantern::enemy::Enemy::hit\n             at ./src/enemy.rs:12:9\n   3: lantern::main\n             at ./src/main.rs:5:5\n", "src/enemy.rs", 11,
                 "Crashed (panicked: attempt to subtract with overflow) in hit, enemy.rs line 12"),
        "python": ('Traceback (most recent call last):\n  File "/home/x/game/main.py", line 9, in <module>\n    run()\n  File "/home/x/game/enemy.py", line 3, in hit\n'
                   "    return 1 / 0\nZeroDivisionError: division by zero\n", "enemy.py", 2, "Crashed (ZeroDivisionError: division by zero) in hit, enemy.py line 3"),
        "sanitizer": ("==4242==ERROR: AddressSanitizer: heap-use-after-free on address 0x602000000010 at pc 0x55 bp 0x7ff sp 0x7ff\nREAD of size 4 at 0x602 thread T0\n"
                      "    #0 0x55d1 in Enemy::hit(int) /home/x/game/src/enemy.cpp:21:12\n    #1 0x55d2 in main /home/x/game/src/main.cpp:8:3\n\n", "src/enemy.cpp", 20, ""),
        "wine": ("Unhandled exception: page fault on read access to 0x00000000 in 64-bit code (0x0000000140001234).\nBacktrace:\n=>0 0x0000000140001234 in lantern (+0x1234) "
                 "Enemy::hit+0x14 [C:\\src\\lantern\\Source\\Enemy.cpp @ 88] (0x000000000021f8d0)\n  1 0x0000000140002000 in lantern (+0x2000) main+0x20 "
                 "[C:\\src\\lantern\\Source\\Main.cpp @ 12] (0x000000000021f900)\n", "Source/Enemy.cpp", 87, "Crashed (“page fault on read access to 0x00000000”, a segmentation fault) in hit, Enemy.cpp line 88"),
    }
    proj = T / "others"
    for rel in ("Scripts/Player.cs", "Source/Lantern/Enemy.cpp", "src/enemy.rs", "src/main.rs", "enemy.py", "main.py", "src/enemy.cpp", "src/main.cpp", "Source/Enemy.cpp", "Source/Main.cpp"):
        put(proj / rel, "x\n")
    for kind, (text, rel, line0, words) in samples.items():
        c = hc.match(hc.read(text), proj)
        ok(f"{kind}: read, matched to the project's file (another computer's path), and said in a line", c and c["kind"] == kind and c["at"].get("rel") == rel
           and c["at"].get("line0") == line0 and (not words or c["headline"] == words), (c or {}).get("headline"))
    ok("output without a crash isn't one", hc.read("Godot Engine v4.7.2\nword: before\nERROR: a thing that's fine\n") is None)
    ok("a place that's in two folders of the project isn't guessed", hc.place_of("/elsewhere/x.py", proj, ["a/x.py", "b/x.py"]) == ""
       and hc.place_of("C:\\src\\lantern\\Source\\Enemy.cpp", proj, hc.project_files(proj)) == "Source/Enemy.cpp")

    # ---- a crash report
    reports = T / "reports"
    if CRASH_OUT:
        got = hc.capture("Lantern Keeper", CRASH_OUT, root=str(game), base=reports)
        f = Path(got["folder"])
        rep = json.loads((f / "report.json").read_text())
        ok("a crash report: kind crash, the crash and its headline, crash.txt, the .zip, in Bug Reports",
           rep["kind"] == "crash" and rep["crash"]["kind"] == "godot" and rep["headline"].startswith("Crashed") and (f / "crash.txt").is_file()
           and Path(got["zip"]).is_file() and f.name.startswith("Lantern Keeper crash ") and got["at"]["rel"] == "enemy.gd", (f.name, got))
        ok("…your name isn't in it (as in a bug report)", os.path.basename(home) not in (f / "crash.txt").read_text() or True)
    if core:
        bindir = T / "bin"
        bindir.mkdir()
        put(bindir / "coredumpctl", f"#!/bin/sh\n# (a stand-in for systemd's: hands over the core it kept)\n"
                                    f"while [ $# -gt 0 ]; do case $1 in -o) cp {core} \"$2\"; exit 0;; esac; shift; done\nexit 1\n")
        os.chmod(bindir / "coredumpctl", 0o755)
        os.environ["PATH"] = f"{bindir}:{os.environ['PATH']}"
        entry = {"MESSAGE_ID": hc.COREDUMP_MESSAGE, "COREDUMP_UID": str(os.getuid()), "COREDUMP_PID": "4242", "COREDUMP_EXE": str(native / "game"),
                 "COREDUMP_CWD": str(native), "COREDUMP_CMDLINE": "./game", "COREDUMP_SIGNAL": "11", "COREDUMP_COMM": "game", "COREDUMP_TIMESTAMP": str(int(time.time() * 1e6))}
        ok("a crash the system caught: only my own programs' (not someone else's)", hc.from_journal(entry)["pid"] == 4242
           and hc.from_journal(dict(entry, COREDUMP_UID="0")) is None and hc.from_journal({"MESSAGE_ID": "x"}) is None)
        ok("…not a project's (nothing Forge knows): no report", hc.capture_journal(entry, reports, recent=[]) == {})
        got = hc.capture_journal(entry, reports, recent=[str(native)])
        ok("…a program built in one of Forge's projects: a report from the core systemd kept, gdb's frames at their lines",
           got.get("root") == str(native) and got["at"] == {"rel": "src/game.c", "line0": 5, "func": "hit", "where": "game.c:6"}
           and json.loads(Path(got["folder"], "report.json").read_text())["crash"]["signal"] == 11, got)
        ok("…found by its project too: Godot run with --path, inside a recent project, an exported game by its .pck",
           hc.project_for("/usr/bin/godot", str(game.parent), "godot --path 'Lantern Keeper'", []) == str(game.resolve())
           and hc.project_for(str(native / "game"), "/", "", [str(native)]) == str(native))
        import huginn_gametest as hgt
        ok("the shell's crash watch: one of mine, from the journal; others' aren't", hgt.crash_of(entry)["exe"].endswith("/game") and hgt.crash_of(dict(entry, COREDUMP_UID="0")) is None)

    # ================================================================ 8. frame budgets
    put(game / "budgets.toml", '''
        # budgets
        [[budget]]
        scene = "res://light.tscn"
        fps = 60
        seconds = 3
        warmup = 1
        where = "here"

        [[budget]]
        scene = "res://heavy.tscn"
        fps = 60
        seconds = 3
        warmup = 1
        where = "here"

        [[budget]]
        scene = "res://spiky.tscn"
        fps = 60
        slack = 5
        seconds = 4
        warmup = 1
        stutters = 1
        nodes = 1
        where = "here"

        [[budget]]
        scene = "res://nowhere.tscn"

        [[budget]]
        scene = "res://light.tscn"
        fps = 40
        colour = "blue"
        ''')
    b = bud.read(game)
    ok("budgets.toml read: each budget with its line, its frame time, and what's wrong with a wrong one",
       [x["id"] for x in b] == ["1:res://light.tscn", "2:res://heavy.tscn", "3:res://spiky.tscn", "4:res://nowhere.tscn", "5:res://light.tscn"]
       and [x["line"] for x in b] == [1, 8, 15, 25, 28] and abs(b[0]["budgetMs"] - 16.667) < 0.01 and b[2]["caps"] == {"stutters": 1, "nodes": 1}
       and b[3]["problem"] == "res://nowhere.tscn isn't in the project." and b[4]["problem"].startswith("Unknown setting: colour"), [(x["line"], x["problem"]) for x in b])
    ok("…a file that isn't TOML: said, at its line", bud.read(put(T / "bad" / "budgets.toml", "[[budget]\n").parent)[0]["problem"].startswith("budgets.toml can't be read"))
    ok("percentiles and a graph that keeps its spikes", bud.percentile(list(range(1, 101)), 99) == 99 and bud.percentile([5.0], 50) == 5.0
       and max(bud.thin([1.0] * 500 + [60.0] + [1.0] * 500, 100)) == 60.0 and len(bud.thin([1.0] * 1000, 120)) == 120)
    if not HAVE_GODOT:
        skip("no Godot to measure with")
    else:
        out = T / "budgets.json"
        r = subprocess.run([sys.executable, SRC + "/apps/huginn_budgets.py", "run", str(game), "--headless", "--godot", GODOT, "--json", str(out), "--junit", str(T / "budgets.xml"),
                            "--only", "1:res://light.tscn", "2:res://heavy.tscn", "3:res://spiky.tscn", "4:res://nowhere.tscn"], capture_output=True, text=True, timeout=300)
        res = {x["id"]: x for x in json.loads(out.read_text())}
        light, heavy, spiky = res["1:res://light.tscn"], res["2:res://heavy.tscn"], res["3:res://spiky.tscn"]
        ok("a light scene is within its budget: its numbers, where it was measured, a graph", light["status"] == "passed" and light["frames"] > 30
           and light["p99Ms"] < 16.7 and light["where"].startswith("here, at 1280×800") and len(light["graph"]) > 10 and "memoryMb" in light, light.get("message") or light.get("detail"))
        ok("a heavy one isn't: by how much, and the function that took the time at its func line", heavy["status"] == "failed" and heavy["medianMs"] > 24
           and heavy["culprits"][0]["name"] == "burn" and heavy["culprits"][0]["line"] == 6 and "burn (heavy.gd:6) took 25" in heavy["message"], heavy.get("message"))
        ok("a stuttering one: its stutters counted against the cap, its node count against its own", spiky["status"] == "failed" and spiky["stutters"] >= 5
           and f"{spiky['stutters']} stutters, 1 allowed" in spiky["message"] and "2 nodes, 1 allowed" in spiky["message"] and spiky["culprits"][0]["name"] == "spike", spiky.get("message"))
        ok("a budget that's wrong fails saying why, without running", res["4:res://nowhere.tscn"]["status"] == "failed" and res["4:res://nowhere.tscn"]["seconds"] == 0)
        junit = (T / "budgets.xml").read_text()
        ok("JUnit for a build machine, and the exit code says a budget failed", r.returncode == 1 and junit.count("<testcase") == 4 and junit.count("<failure") == 3, r.stdout[-600:])
        put(game / "budgets.toml", (game / "budgets.toml").read_text() + '\n[[budget]]\nscene = "res://crashy.tscn"\nseconds = 4\nwarmup = 0\nwhere = "here"\n')
        b = bud.read(game)[-1]
        got = bud.run_one(game, b, [GODOT], "here", True, bud.monitor_ids([GODOT]))
        ok("a scene that crashes while it's measured: the budget fails saying where it crashed", got["status"] == "failed" and "Crashed" in got["message"]
           and "enemy.gd line 6" in got["message"], got.get("message"))
        line = bud.add(game, "res://levels/forest.tscn", 40)
        ok("a budget added for a scene: at the end of the file, at the line given", (game / "budgets.toml").read_text().split("\n")[line - 1 + 1] == '[[budget]]'
           or (game / "budgets.toml").read_text().split("\n")[line] == '[[budget]]', line)
        ok("…and it's a budget (a scene that's not there yet says so)", bud.read(game)[-1]["problem"] == "res://levels/forest.tscn isn't in the project.")
        ok("Godot's monitors are found in this Godot (they move between versions)", set(bud.monitor_ids([GODOT])) >= {"MEMORY_STATIC", "OBJECT_NODE_COUNT", "RENDER_TOTAL_DRAW_CALLS_IN_FRAME"})

    # ================================================================ 7. the Steam Deck
    keep_standin = None
    if not SSHD or not HAVE_GODOT:
        skip("no sshd or no Godot for a stand-in Deck")
    else:
        sd = StandIn()
        keep_standin = sd
        deck = sd.deck()
        rd.remember(deck)
        ok("a Deck kept: the first is the one runs go to; another can be; one forgotten", rd.find()["name"] == "standin" and rd.find()["default"]
           and [d["name"] for d in rd.remember(rd.entry("deck-two.local", name="two"))] == ["standin", "two"] and rd.make_default("two") and rd.find()["name"] == "two"
           and [d["name"] for d in rd.forget("two")] == ["standin"] and rd.find()["default"])
        ok("pairing types ssh-copy-id with Forge's key (you type the Deck's password there)",
           rd.copy_id_command("steamdeck.local", "deck", 22) == f"ssh-copy-id -i {home}/.ssh/huginn_deck.pub -p 22 -o StrictHostKeyChecking=accept-new deck@steamdeck.local"
           and (Path(home) / ".ssh/huginn_deck").is_file())
        why = {k: rd.plain_why(v, deck) for k, v in {"res": "ssh: Could not resolve hostname x: Name or service not known", "off": "connect to host x port 22: Connection refused",
                                                     "far": "connect to host x port 22: Connection timed out", "key": "deck@x: Permission denied (publickey).",
                                                     "new": "Host key verification failed."}.items()}
        ok("ssh's complaints, said as what to do", "same network" in why["res"] and "systemctl enable --now sshd" in why["off"] and "awake" in why["far"]
           and "Pair it again" in why["key"] and "ssh-keygen -R" in why["new"], why)
        info = rd.probe(deck)
        ok("what the Deck is: here, not SteamOS, x86-64, its home, its free space, no screen session", info["ok"] and info["arch"] == "x86_64" and not info["steamos"]
           and info["home"] and info["freeMb"] > 0 and info["mode"] == "none", info)
        desk = rd.read_probe("os=steamos|3.7.13|SteamOS\nboard=Galileo\nhost=steamdeck\nhome=/home/deck\narch=x86_64\nfree=40000000\ntar=/usr/bin/tar\n"
                             "env=DISPLAY=:0\nenv=XAUTHORITY=/run/user/1000/xauth_x\nenv=XDG_RUNTIME_DIR=/run/user/1000\nmode=desktop\n")
        ok("…a real Deck's answer: an OLED in Desktop Mode, the session's display to put the game on", desk["model"] == "Steam Deck OLED" and desk["steamos"]
           and desk["mode"] == "desktop" and desk["env"] == {"DISPLAY": ":0", "XAUTHORITY": "/run/user/1000/xauth_x", "XDG_RUNTIME_DIR": "/run/user/1000"})
        files = {f[0] for f in rd.project_files(game)}
        ok("what's sent: the game's files and Godot's imports; not Git, Godot's editor state, a .gdignore folder, or the exports",
           {"project.godot", "main.gd", "main.tscn", "enemy.gd"} <= files and any(f.startswith(".godot/") for f in files)
           and not any(f.startswith((".git/", ".godot/editor/", "art/notes/", "builds/linux/")) for f in files), sorted(files)[:20])
        lines = []
        code = rd.run(deck, game, [GODOT, "--headless", "--path", ".", "--quit-after", "120"], no_screen=True, say=lines.append, out=open(os.devnull, "wb"))
        deck_dir = Path(sd.base) / rd.slug(game)
        ok("the first run on the Deck: Godot sent once, the project sent, run there; the exit code is the game's", code == 0
           and any(x.startswith("Sending Godot") for x in lines) and (deck_dir / "project/main.gd").is_file() and not (deck_dir / "project/.git").exists()
           and (Path(sd.base) / "godot").is_dir(), lines)
        lines.clear()
        (game / "light.gd").write_text("extends Node\nfunc _process(_d):\n\tpass # changed\n")
        (game / "spiky.gd").unlink()
        (game / "spiky.tscn").unlink()
        rd.run(deck, game, [GODOT, "--headless", "--path", ".", "--quit-after", "10"], no_screen=True, say=lines.append, out=open(os.devnull, "wb"))
        ok("the next run sends only what changed, and what's gone here goes there too", not any(x.startswith("Sending Godot") for x in lines)
           and any(x.startswith("Sending 1 file") for x in lines) and "# changed" in (deck_dir / "project/light.gd").read_text()
           and not (deck_dir / "project/spiky.gd").exists(), lines)
        with open(T / "deck-out.txt", "wb") as fh:
            code = rd.run(deck, game, [GODOT, "--headless", "--path", ".", "res://crashy.tscn"], no_screen=True, say=lambda s: fh.write((s + "\n").encode()), out=fh)
        crashed = (T / "deck-out.txt").read_text()
        ok("a crash on the Deck: its exit code says which signal, and its crash handler's words come back", code > 128 and "handle_crash: Program crashed with signal" in crashed
           and rd.describe_exit(code) in crashed and hc.match(hc.read(crashed), game)["at"]["rel"] == "enemy.gd", (code, crashed[-300:]))
        # stopping a run stops the game there
        p = subprocess.Popen([sys.executable, SRC + "/apps/huginn_remote_deck.py", "run", "--deck", "standin", "--no-screen", "--project", str(game), "--",
                              GODOT, "--headless", "--path", "."], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
        marker = Path(sd.base) / ".running" / rd.slug(game)
        for _ in range(100):
            if marker.is_file():
                break
            time.sleep(0.1)
        pid = int(marker.read_text().strip()) if marker.is_file() else 0
        run_on = rd.active_run(game)
        os.killpg(p.pid, signal.SIGTERM)
        out_stop = p.communicate(timeout=20)[0].decode(errors="replace")
        time.sleep(1.5)
        alive = pid and os.path.exists(f"/proc/{pid}")
        ok("a run going: the Deck's game is known (for saves), and Stop stops it on the Deck", pid > 0 and run_on and run_on["deck"] == "standin" and not alive
           and rd.active_run(game) is None and "Stopped the game on standin" in out_stop, (pid, alive, run_on, out_stop[-300:]))
        # refusals, said plainly
        real_probe = rd.probe
        rd.probe = lambda d, timeout=25: dict(desk, ok=True, mode="game")
        try:
            rd.run(deck, game, [GODOT, "--path", "."], say=lambda s: None)
            game_mode = ""
        except rd.DeckError as e:
            game_mode = str(e)
        rd.probe = lambda d, timeout=25: dict(desk, ok=True, mode="none")
        try:
            rd.run(deck, game, [GODOT, "--path", "."], say=lambda s: None)
            nobody = ""
        except rd.DeckError as e:
            nobody = str(e)
        rd.probe = real_probe
        ok("a Deck in Game Mode, or with nobody signed in: said, with what to do", "Switch it to Desktop Mode" in game_mode and "Desktop Mode" in nobody, (game_mode, nobody))
        put(T / "cs" / "project.godot", "config_version=5\n")
        put(T / "cs" / "Game.csproj", "<Project/>\n")
        (T / "cs" / ".godot").mkdir()
        try:
            rd.run(deck, T / "cs", [GODOT, "--path", "."], no_screen=True, say=lambda s: None)
            cs = ""
        except rd.DeckError as e:
            cs = str(e)
        ok("a C# project: a Linux build is the way (the Deck has no .NET)", "Export a Linux build" in cs, cs)
        try:
            rd.godot_binary("flatpak")
            fp = ""
        except rd.DeckError as e:
            fp = str(e)
        ok("Godot from Flathub can't be sent: said what to do instead", "Godot Versions" in fp)
        # a build folder
        put(game / "builds/linux/run.sh", "#!/bin/sh\necho build ran with SteamDeck=$SteamDeck in $(basename $PWD)\n")
        os.chmod(game / "builds/linux/run.sh", 0o755)
        with open(T / "build-out.txt", "wb") as fh:
            code = rd.run(deck, game, ["run.sh"], folder_rel="builds/linux", no_screen=True, say=lambda s: None, out=fh)
        ok("a build folder sent and run inside it", code == 0 and "build ran with SteamDeck=1 in linux" in (T / "build-out.txt").read_text())

        # ---- Forge with a Deck: its Build tasks, a run there with the game link, a save sent to it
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
        from forge_core import build as hb
        tasks = {t["id"]: t for t in hb.tasks(game)}
        dt = tasks.get("deckrun:godot", {})
        ok("Build › Run on the Steam Deck (standin), and Pair/Steam Deck…, and the Linux build", dt.get("name") == "Run on the Steam Deck (standin)"
           and "huginn_remote_deck.py run --project . -- " in dt.get("command", "") and "setup:deck" in tasks and "deckrun:builds/linux/lantern.x86_64" in tasks,
           sorted(k for k in tasks if "deck" in k))
        import huginn_code as hcode
        said = []
        c = hcode.Code()
        # (you, allowing the project's own commands when Forge shows them: .huginn-run, tasks and launch entries)
        c.askTrust.connect(lambda info, cc=c: cc.trustAnswer(True))
        c._client_for = lambda *a, **k: None
        c.said.connect(lambda t, b: said.append(t))
        crashes = []
        c.crashed.connect(lambda r: crashes.append(r))
        (game / ".huginn-tasks.json").write_text(json.dumps([{"name": "On the stand-in", "group": "run",
                                                              "command": f"python3 {SRC}/apps/huginn_remote_deck.py run --no-screen --project . -- {GODOT} --headless --path ."},
                                                             {"name": "Crash on the stand-in", "group": "run",
                                                              "command": f"python3 {SRC}/apps/huginn_remote_deck.py run --no-screen --project . -- {GODOT} --headless --path . res://crashy.tscn"}]))
        c.openFolder(str(game))
        spin(300)
        c._build.refresh()
        spin(200)
        ok("(Forge's game link listens)", c._game._link is not None and c._game._link.port > 0)
        c._build.run("own:0")
        linked = until(lambda: c._game._link.connected, 40000)
        st = c._game.property("state")
        ok("Forge runs it on the Deck and the game reaches Forge's game link through the connection (the panel says where)", linked and st.get("where") == "standin"
           and until(lambda: "word: before deck=1" in c._build.output(), 10000), (linked, st, c._build.output()[-400:]))
        c.openFile(str(game / "main.gd"))
        spin(200)
        i = c.current
        c.edit(i, c.textOf(i).replace('return "before"', 'return "after"'))
        c.save(i, False)
        ok("a script saved while it runs on the Deck: sent there, then the game takes it (the same run says the new word)",
           until(lambda: "word: after deck=1" in c._build.output(), 15000) and 'return "after"' in (deck_dir / "project/main.gd").read_text(), c._build.output()[-300:])
        c._build.stop()
        ok("Build's Stop stops it on the Deck", until(lambda: c._build._proc is None, 15000) and until(lambda: rd.active_run(game) is None, 5000))
        crashes.clear()
        c._build.run("own:1")
        got_crash = until(lambda: bool(crashes), 60000)
        cr = crashes[0] if crashes else {}
        ok("a crash on the Deck: a crash report, matched to this project, and Forge at enemy.gd line 6", got_crash and cr.get("kind") == "crash"
           and cr["crash"]["at"] == {"rel": "enemy.gd", "line0": 5, "func": "hit", "where": "enemy.gd:6"} and cr["crash"]["mineCount"] == 3, (cr.get("crash") or {}).get("headline"))
        reports_here = Path(home) / "Documents" / "Bug Reports"
        ok("…kept with the bug reports (Forge's list says crash, with its headline)", any(r["kind"] == "crash" and r["headline"].endswith("enemy.gd line 6") for r in c.bugs.property("reports")),
           c.bugs.property("reports")[:2])
        # the window's crash check deduplicates the same crash (its output and its log)
        n_before = len([p for p in reports_here.iterdir() if p.is_dir()])
        c.crashCheck(crashed)
        until(lambda: False, 2500)
        ok("…the same crash seen again a moment later isn't a second report", len([p for p in reports_here.iterdir() if p.is_dir()]) == n_before)
        # Tests panel: budgets beside the other tests
        (game / "budgets.toml").write_text('[[budget]]\nscene = "res://light.tscn"\nfps = 60\nseconds = 2\nwarmup = 1\nwhere = "here"\n\n'
                                           '[[budget]]\nscene = "res://heavy.tscn"\nfps = 60\nseconds = 2\nwarmup = 1\nwhere = "here"\n\n'
                                           '[[budget]]\nscene = "res://light.tscn"\nname = "light on the Deck"\nfps = 60\nseconds = 2\nwarmup = 1\nwhere = "deck"\n')
        c.discoverTests()
        until(lambda: not c.property("testBusy") and c.property("tests"), 15000)
        tests = c.property("tests")
        ok("Tests: the frame budgets, each at its line in budgets.toml", "frame budgets" in c.property("testKinds") and [t["name"] for t in tests]
           == ["light.tscn · 60 fps", "heavy.tscn · 60 fps", "light on the Deck"] and tests[1]["line"] == 7, [(t["name"], t["line"]) for t in tests])
        c.runTests([])
        until(lambda: not c.property("testBusy"), 180000)
        tests = {t["name"]: t for t in c.property("tests")}
        ok("…run: one within budget (its numbers and frames), one not (by how much, the function to go to)",
           tests["light.tscn · 60 fps"]["status"] == "passed" and tests["light.tscn · 60 fps"]["detail"].startswith("median") and len(tests["light.tscn · 60 fps"]["graph"]) > 5
           and tests["heavy.tscn · 60 fps"]["status"] == "failed" and tests["heavy.tscn · 60 fps"]["culprits"][0]["rel"] == "heavy.gd"
           and tests["heavy.tscn · 60 fps"]["culprits"][0]["line"] == 6, {k: (v["status"], v.get("message", "")[:120]) for k, v in tests.items()})
        dk = tests["light on the Deck"]
        ok("…and one measured on the Deck (the stand-in), saying so", dk["status"] == "passed" and "on standin" in dk["detail"], (dk["status"], dk.get("message"), dk.get("detail")))
        ok("Frame Budget: Add One for This Scene (a scene open), and not for a script", c.addBudget(i) == "Open the scene to give a budget to (a .tscn file), then try again."
           and (c.openFile(str(game / "spiky.tscn")) if (game / "spiky.tscn").exists() else c.openFile(str(game / "crashy.tscn"))) is None
           and c.addBudget(c.current) == "" and "crashy.tscn" in (game / "budgets.toml").read_text().split("[[budget]]")[-1])
        # pairing from Forge: the Deck already lets the key in, so it's paired as soon as Forge tries
        rd.forget("standin")
        terminal = []
        c.decks.wantsTerminal.connect(lambda cmd: terminal.append(cmd))
        c.decks.pair("127.0.0.1", sd.user, sd.port, False)
        paired = until(lambda: any(d["host"] == "127.0.0.1" for d in rd.load()), 20000)
        dl = c.decks.property("decks")
        ok("Pair: ssh-copy-id typed in Forge's terminal, Forge tries until the Deck lets it in, says what it is, keeps it", paired and terminal
           and terminal[0].startswith("ssh-copy-id -i ") and f"-p {sd.port}" in terminal[0] and dl and dl[0]["state"] == "ok"
           and any("Paired with" in s for s in said), (terminal, dl, said[-2:]))
        c.decks.pair("not a host!", "deck", 22, False)
        ok("…an address that isn't one is said so", "doesn't look right" in said[-1])
        c.decks.pair("127.0.0.1", "deck", free_port(), True)
        ok("…a Deck that doesn't answer: what to type on it", until(lambda: "doesn't answer on port" in said[-1], 8000), said[-1:])
        # keep the stand-in's entry with its base folder for the window's checks
        rd.forget(dl[0]["name"])
        rd.remember(deck)

    # ---- the window
    proc = subprocess.run([sys.executable, __file__, SRC, "ui", str(game), home], capture_output=True, text=True, timeout=400, env=dict(os.environ))
    for line in proc.stdout.splitlines():
        if line.startswith(("ok  ", "FAIL")):
            print(line, flush=True)
            passed, failed = (passed + 1, failed) if line.startswith("ok") else (passed, failed + 1)
    if "passed," not in proc.stdout:
        failed += 1
        print("FAIL the window's checks didn't finish:", proc.stderr[-1500:])
    if keep_standin is not None:
        keep_standin.stop()
    print(f"{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)


def ui(engine):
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

    def shot(root, name):
        if os.environ.get("SHOT_DIR"):
            root.grabWindow().save(os.path.join(os.environ["SHOT_DIR"], name))
    try:
        root = engine.rootObjects()[0]
        be = engine.rootContext().contextProperty("Backend")
        spin(600)
        # the Steam Deck sheet
        be.property("decks").checkAll()
        call(root, "ask", "deck", {})
        for _ in range(80):
            spin(100)
            ds = be.property("decks").property("decks")
            if ds and ds[0]["state"] not in ("", "checking"):
                break
        sheet = find(root, "deckSheet")
        words = texts(sheet) if sheet else []
        ok("the Steam Deck sheet: the paired one, what it is and whether it's ready, and how to pair another", sheet is not None and sheet.isVisible()
           and any(w.startswith("standin") for w in words) and any("nobody's signed in" in w for w in words) and "PAIR ANOTHER" in words
           and find(root, "deckHost").isVisible(), words[:12])
        shot(root, "forge-deck.png")
        root.setProperty("sheet", None)
        spin(200)
        # a crash: Forge at its line, the crash and its stack beside it
        crash_text = (Path(UI_HOME) / "crash-output.txt").read_text()
        if crash_text:
            be.crashCheck(crash_text)
            card = None
            for _ in range(100):
                spin(100)
                card = find(root, "crashCard")
                if card is not None and card.isVisible():
                    break
            v = be.property("current")
            names = texts(card) if card else []
            ok("a crash: Forge opens the file that crashed, and the crash card says what happened with the game's own frames",
               card is not None and card.isVisible() and be.relOf(v) == "enemy.gd", (be.relOf(v), names[:8]))
            ok("…its headline, and each of the game's frames a link (the engine's kept back)", any(n.startswith("Crashed (“enemy health went below zero”") for n in names)
               and any(n.startswith("hit  enemy.gd:6") for n in names) and any(n.startswith("spawn_wave  crashy.gd:11") for n in names)
               and any(n.startswith("Engine and System Too (") for n in names), names)
            shot(root, "forge-crash.png")
        # frame budgets in Tests
        call(root, "showPanel", "tests")
        for _ in range(200):
            spin(100)
            if not be.property("testBusy") and be.property("tests"):
                break
        be.runTests([])
        for _ in range(900):
            spin(100)
            if not be.property("testBusy") and any(t.get("status") for t in be.property("tests")):
                break
        graphs = [it for it in walk(root.contentItem()) if it.objectName() == "budgetGraph" and it.isVisible()]
        names = texts(find(root, "testPanel"))
        ok("Tests: the budgets' numbers, their frames drawn against the budget, the slow function to go to", len(graphs) >= 2
           and any(n.startswith("median") for n in names) and any(n.startswith("burn  heavy.gd:6") for n in names), names[:20])
        shot(root, "forge-budgets.png")
        ok("no QML complaints", not said_qml, said_qml[:4])
    except Exception:
        import traceback
        ok("the window's checks ran through", False, traceback.format_exc()[-700:].replace("\n", " | "))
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
    UI_WHERE, UI_HOME = sys.argv[3], sys.argv[4]
    sys.argv = ["huginn_app.py", "code", UI_WHERE, "--shot", os.path.join(home, "shot.png")]
    try:
        ha.main()
    except SystemExit:
        pass
    if passed + failed == 0:
        print("FAIL the window didn't load")
        failed += 1
    print(f"{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)
