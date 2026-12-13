#!/usr/bin/env python3
"""Forge's debugger, round 20 (VS Code's debugging): breakpoints with a condition, a hit count or a message to log;
turned off and on; on a function by name; on exceptions; the watch list; a value under the pointer; values beside
the code; threads; run to a line; changing a variable; LLDB and C# (netcoredbg, fetched when asked), all against
the real debugpy and GDB, and the window's side of it.
Usage: code_debug_test.py <kit root>   (QT_QPA_PLATFORM=offscreen; not as root)"""
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
WINDOW = "--window" in sys.argv
if os.geteuid() == 0:
    sys.exit("not as root: this test writes and removes files")
home = tempfile.mkdtemp(prefix="codedbg-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/data", XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache",
                  QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"))
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
app = None if WINDOW else QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
import huginn_code as hc  # noqa: E402
import huginn_debug as hd  # noqa: E402
import huginn_vscode as vsc  # noqa: E402

passed = failed = 0


def ok(what, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok  ", what)
    else:
        failed += 1
        print("FAIL", what, extra, flush=True)


def spin(ms):
    lp = QEventLoop()
    QTimer.singleShot(ms, lp.quit)
    lp.exec()


def wait(cond, secs=10):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        spin(40)
    return bool(cond())


proj = Path(home) / "proj"
proj.mkdir()
LOOP = '''import threading
import time

def work(n):
    total = 0
    for i in range(n):
        total += i
    return total

def boom():
    try:
        raise ValueError("bad level file")
    except ValueError:
        pass

helper = threading.Thread(target=time.sleep, args=(8,), daemon=True, name="loader")
helper.start()
print("result", work(10))
boom()
print("end")
'''
script = proj / "loop.py"
script.write_text(LOOP)
S = str(script)
ADD, RET = 6, 7                                                     # (0-based: "total += i", "return total")

if not WINDOW:
    # ================================================================ the breakpoints as kept
    d = hd.Debugger()
    d.set_all({S: [3, {"line": ADD, "condition": "i == 7"}, {"line": 9, "log": "boom {n}", "on": False}, "junk", {"nope": 1}]})
    marks = {m["line"]: m for m in d.marks_for(S)}
    ok("kept breakpoints come back, the old plain lines and the new with more to them (junk left out)", sorted(marks) == [3, ADD, 9], marks)
    ok("…each drawn as what it is: plain, with a condition, a logpoint turned off", (marks[3]["kind"], marks[ADD]["kind"], marks[9]["kind"]) == ("stop", "condition", "off"))
    ok("…and kept again the same way (a plain one stays a number)", d.all_breakpoints()[S] == [3, {"line": ADD, "condition": "i == 7", "hit": "", "log": "", "on": True},
                                                                                              {"line": 9, "condition": "", "hit": "", "log": "boom {n}", "on": False}], d.all_breakpoints())
    d.shift(S, 4, 2)
    ok("lines added above: the breakpoints below move with their code, keeping what they had", [m["line"] for m in d.marks_for(S)] == [3, ADD + 2, 11]
       and d.marks_for(S)[1]["condition"] == "i == 7")
    d.shift(S, 4, -2)
    d.edit(S, 3, "", "3", "")
    d.enable(S, 9, True)
    ok("a hit count makes it a counted one; turned on, a logpoint is a diamond again", [m["kind"] for m in d.marks_for(S)] == ["condition", "condition", "log"]
       and d.marks_for(S)[0]["hit"] == "3")
    d.remove(S, 3)
    d.toggle(S, 3)
    ok("removed, and clicked back as a plain one", d.marks_for(S)[0]["kind"] == "stop" and d.marks_for(S)[0]["hit"] == "")
    d.addWatch("total * 2"); d.addWatch("total * 2"); d.addWatch("  "); d.addFunction("boom"); d.chooseException("raised", True)
    kept = d.saved()
    ok("the watch list, function breakpoints and exception choices are kept with the project (no repeats or blanks)",
       kept == {"watch": ["total * 2"], "exceptions": {"raised": True}, "functions": [{"name": "boom", "condition": "", "on": True}]}, kept)
    d2 = hd.Debugger()
    d2.restore(json.loads(json.dumps(kept)))
    ok("…and come back", d2.saved() == kept and [w["expr"] for w in d2.watches] == ["total * 2"])
    d2.restore({"watch": [7, "", "a" * 900], "functions": [{"name": ""}, "x"], "exceptions": "all"})
    ok("…a kept set-up that isn't right is taken carefully", d2.saved()["watch"] == ["a" * 300] and d2.saved()["functions"] == [] and d2.saved()["exceptions"] == {})
    d.enableAll(False)
    ok("all off: every breakpoint and function breakpoint", all(m["kind"] == "off" for m in d.marks_for(S)) and not d.functionBreakpoints[0]["on"])
    d.removeAll()
    ok("remove all: none left", d.marks_for(S) == [] and d.functionBreakpoints == [])

    # ================================================================ helpers
    vals = {"total": "21", "i": "7", "n": "10", "helper": "<Thread(loader, started daemon 1)>"}
    got = hc.inline_values(LOOP.split("\n"), ADD, vals)
    ok("values beside the code: the stopped function's lines up to the stop, each with the names it uses",
       got == [{"line": 3, "text": "n = 10"}, {"line": 4, "text": "total = 21"}, {"line": 5, "text": "i = 7, n = 10"}, {"line": 6, "text": "total = 21, i = 7"}], got)
    c_src = ["int add(int a, int b)", "{", "    int s = a + b;", "    return s;", "}"]
    ok("…in C too (the signature on its own line)", hc.inline_values(c_src, 3, {"a": "1", "b": "2", "s": "3"})[0] == {"line": 0, "text": "a = 1, b = 2"})
    ok("…an object is shown by its class, not where it is in memory", hc.inline_values(["self.hp -= dealt"], 0, {"self": "<game.enemy.Enemy object at 0x7f19189ff390>", "dealt": "5"})[0]["text"]
       == "self = Enemy, dealt = 5")
    ok("…long values are cut short, and nothing without values", "…" in hc.inline_values(["x = f()"], 0, {"x": "y" * 90})[0]["text"] and hc.inline_values(LOOP.split("\n"), ADD, {}) == [])
    for text, col, want in (("    self.speed += 1", 10, "self.speed"), ("    self.speed += 1", 5, "self"), ("hp = player->hp", 12, "player->hp"),
                            ("x = Game::state", 9, "Game::state"), ("a = b + c", 4, "b"), ("a = b + c", 3, ""), ("", 0, "")):
        ok(f"the expression under the pointer in {text!r} at {col}: {want!r}", hc.debug_expression(text, col) == want, hc.debug_expression(text, col))

    # ================================================================ LLDB and launch.json
    real_lldb = hd.lldb_dap
    hd.lldb_dap = lambda: "/usr/bin/lldb-dap-21"
    real_gdb = hd.gdb_has_dap
    argv, launch, name = hd.native_for("/p/game", Path("/p"), "lldb", ["-x"], {"A": "1"})
    ok("LLDB when asked for: lldb-dap, its own way of saying where to stop and the environment",
       name == "LLDB" and argv == ["/usr/bin/lldb-dap-21"] and launch == {"program": "/p/game", "args": ["-x"], "cwd": "/p", "stopOnEntry": False, "env": ["A=1"]}, launch)
    hd.gdb_has_dap = lambda: True
    ok("…GDB otherwise", hd.native_for("/p/game", Path("/p"))[2] == "GDB")
    hd.gdb_has_dap = lambda: False
    ok("…and LLDB when it's the only one there", hd.native_for("/p/game", Path("/p"), "gdb")[2] == "LLDB")
    hd.lldb_dap = lambda: ""
    try:
        hd.native_for("/p/game", Path("/p")); said = ""
    except ValueError as err:
        said = str(err)
    ok("…neither: says which packages", "gdb package" in said and "lldb package" in said, said)
    hd.lldb_dap, hd.gdb_has_dap = real_lldb, real_gdb
    (proj / ".vscode").mkdir()
    (proj / ".vscode/launch.json").write_text(json.dumps({"configurations": [
        {"name": "Game (LLDB)", "type": "lldb", "request": "launch", "program": "${workspaceFolder}/build/game", "args": ["--fast"]},
        {"name": "Game (gdb)", "type": "cppdbg", "request": "launch", "program": "${workspaceFolder}/build/game"},
        {"name": "Play (Godot C#)", "type": "coreclr", "request": "launch", "program": "/opt/godot/Godot_mono", "args": ["--path", "${workspaceFolder}"]},
        {"name": "No program", "type": "coreclr", "request": "launch"}]}))
    rows = {r["name"]: r for r in vsc.launches(proj)}
    ok("launch.json: an lldb entry debugs with LLDB, a cppdbg one with GDB", rows["Game (LLDB)"]["kind"] == "lldb" and rows["Game (gdb)"]["kind"] == "gdb"
       and rows["Game (LLDB)"]["launch"]["args"] == ["--fast"])
    ok("…a coreclr entry (VS Code's C#, Godot's documentation) with netcoredbg; one with no program says so",
       rows["Play (Godot C#)"]["kind"] == "csharp" and rows["Play (Godot C#)"]["launch"]["program"] == "/opt/godot/Godot_mono"
       and rows["Play (Godot C#)"]["launch"]["args"] == ["--path", str(proj)] and rows["No program"]["kind"] == "" and "program" in rows["No program"]["why"], rows["Play (Godot C#)"])
    ok("the debugger for compiled code is a setting (GDB or LLDB), and the values beside the code can be turned off",
       vsc.DEFAULTS["huginn.debug.native"] == "GDB" and vsc.clean("huginn.debug.native", "LLDB") == "LLDB" and vsc.clean("huginn.debug.native", "x") is None
       and vsc.DEFAULTS["debug.inlineValues"] is True)

    # ================================================================ C#: netcoredbg
    tools = Path(home) / "tools"

    def pack(files: dict) -> bytes:
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as t:
            for name, (data, mode) in files.items():
                info = tarfile.TarInfo(name)
                info.size, info.mode = len(data), mode
                t.addfile(info, io.BytesIO(data))
        return buf.getvalue()
    fake_dbg = b"#!/bin/sh\necho 'NET Core debugger 3.1.2-1054 (fake)'\n"
    asked = []
    from hashlib import sha256
    from unittest.mock import patch

    archive = pack({"netcoredbg/netcoredbg": (fake_dbg, 0o755), "netcoredbg/libdbgshim.so": (b"x", 0o644)})
    with patch.object(subprocess, "Popen") as launched:
        ver = hd.get_netcoredbg("https://example.invalid/n.tar.gz", tools / "netcoredbg",
                               fetch=lambda u: asked.append(u) or archive, sha256=sha256(archive).hexdigest())
        launched.assert_not_called()
    ok("a verified netcoredbg is installed into Sunna's tools folder", ver.startswith("NET Core debugger")
       and os.access(tools / "netcoredbg/netcoredbg", os.X_OK)
       and (tools / "netcoredbg/libdbgshim.so").is_file() and asked == ["https://example.invalid/n.tar.gz"], ver)
    for what, files in (("a package with a file outside its folder", {"netcoredbg/netcoredbg": (fake_dbg, 0o755), "../evil": (b"x", 0o644)}),
                        ("one without netcoredbg in it", {"other/thing": (b"x", 0o755)})):
        archive = pack(files)
        try:
            hd.get_netcoredbg("u", Path(home) / "t2" / "netcoredbg", fetch=lambda u: archive, sha256=sha256(archive).hexdigest()); refused = ""
        except OSError as err:
            refused = str(err)
        ok(f"…{what} is refused, and nothing is left", refused and not (Path(home) / "t2/netcoredbg").exists() and not (Path(home) / "t2/netcoredbg.part").exists(), refused)
    try:
        hd.get_netcoredbg("u", Path(home) / "t3/netcoredbg", fetch=lambda u: b"not a tarball", sha256=sha256(b"not a tarball").hexdigest()); refused = ""
    except OSError as err:
        refused = str(err)
    ok("…as is something that isn't a package at all", "isn't netcoredbg" in refused, refused)
    ok("the right package for this computer's processor", hd.netcoredbg_url().endswith("netcoredbg-linux-amd64.tar.gz") or hd.netcoredbg_url().endswith("-arm64.tar.gz"))
    real_tools = hd._tools
    hd._tools = lambda: Path(home) / "none"
    real_which = shutil.which
    shutil.which = lambda n, *a, **k: None if n == "netcoredbg" else real_which(n, *a, **k)
    try:
        hd.csharp_for(proj); why = ""
    except LookupError as err:
        why = str(err)
    ok("C# without netcoredbg: Forge asks to fetch it", why == "netcoredbg", why)
    hd._tools = lambda: tools
    gproj = Path(home) / "gproj"
    gproj.mkdir()
    (gproj / "project.godot").write_text('config_version=5\n[dotnet]\nproject/assembly_name="Sky"\n')
    (gproj / "Sky.csproj").write_text("<Project Sdk=\"Godot.NET.Sdk/4.4.0\"></Project>")
    argv, launch, name = hd.csharp_for(gproj, godot="/opt/godot/Godot_v4.4-stable_mono_linux.x86_64")
    ok("a Godot C# game: netcoredbg runs the game with its Godot (.NET), in the project",
       name == "netcoredbg" and argv == [str(tools / "netcoredbg/netcoredbg"), "--interpreter=vscode"] and launch["program"] == "/opt/godot/Godot_v4.4-stable_mono_linux.x86_64"
       and launch["args"] == ["--path", str(gproj)] and launch["type"] == "coreclr", launch)
    for godot, want in (("flatpak run org.godotengine.GodotSharp", "Flathub"), ("", "Godot Manager")):
        try:
            hd.csharp_for(gproj, godot=godot or " "); why = ""
        except ValueError as err:
            why = str(err)
        ok(f"…a Godot that can't be debugged that way says why ({want})", want in why, why)
    nproj = Path(home) / "nproj"
    (nproj / "src/App").mkdir(parents=True)
    (nproj / "src/App/App.csproj").write_text("<Project Sdk=\"Microsoft.NET.Sdk\"></Project>")
    try:
        hd.csharp_for(nproj); why = ""
    except ValueError as err:
        why = str(err)
    ok("a .NET program not built yet: build first", "Build" in why, why)
    old = nproj / "src/App/bin/Debug/net8.0/App.dll"
    new = nproj / "src/App/bin/Debug/net10.0/App.dll"
    for p, t in ((old, 1000), (new, 2000)):
        p.parent.mkdir(parents=True)
        p.write_bytes(b"MZ")
        os.utime(p, (t, t))
    (nproj / "src/App/obj").mkdir()
    ok("…built: the newest App.dll under bin/Debug is what's debugged", hd.csharp_for(nproj)[1]["program"] == str(new), hd.csharp_for(nproj)[1])
    shutil.which = real_which
    hd._tools = real_tools

# ================================================================ a real session: debugpy
if not WINDOW and hd.has_debugpy():
    def session(setup, until=lambda d: d.state == "stopped" and d.whereLine >= 0, secs=40):
        dbg = hd.Debugger()
        setup(dbg)
        argv, launch, name = hd.adapter_for("Python", S, proj)
        dbg.start(argv, launch, name, str(proj))
        wait(lambda: until(dbg), secs)
        return dbg

    def finish(dbg):
        for _ in range(20):
            if dbg.state == "idle":
                break
            if dbg.state == "stopped":
                dbg.resume()
            spin(150)
        dbg.stop(quiet=True)

    dbg = session(lambda d: d.edit(S, ADD, "i == 7", "", ""))
    ok("debugpy: a breakpoint with a condition stops only when it's true", dbg.state == "stopped" and dbg.whereLine == ADD and wait(lambda: dbg.local_values().get("i") == "7", 10),
       (dbg.state, dbg.whereLine, dbg.local_values()))
    ok("…the breakpoint was placed (drawn solid)", all(m["verified"] for m in dbg.marks_for(S)), dbg.marks_for(S))
    ok("…the values beside the code are what the frame holds", hc.inline_values(LOOP.split("\n"), dbg.whereLine, dbg.local_values())[-1] == {"line": ADD, "text": "total = 21, i = 7"},
       hc.inline_values(LOOP.split("\n"), dbg.whereLine, dbg.local_values()))
    ok("…with more than one thread running, each is listed (the program's own names)", wait(lambda: len(dbg.threads) >= 2, 10) and any(t["name"] == "loader" for t in dbg.threads), dbg.threads)
    dbg.addWatch("total * 2")
    dbg.addWatch("nonsense_name + 1")
    ok("the watch list is worked out in the paused frame; what can't be is said", wait(lambda: [w.get("value") for w in dbg.watches if w["depth"] == 0][:1] == ["42"], 10)
       and wait(lambda: bool(dbg.watches[1]["error"]), 10), dbg.watches)
    dbg.hover("total")
    ok("the value under the pointer", wait(lambda: dbg.hoverValue == "21", 10) and dbg.hoverExpression == "total", (dbg.hoverExpression, dbg.hoverValue))
    total_row = next(r for r in dbg.variables if r["name"] == "total")
    ok("a variable can be given another value (debugpy can)", dbg.canSetValue and total_row.get("parent", 0) > 0, total_row)
    dbg.setValue(total_row["parent"], "total", "100")
    ok("…and holds it, and the watch list sees it", wait(lambda: next(r for r in dbg.variables if r["name"] == "total")["value"] == "100", 10)
       and wait(lambda: dbg.watches[0]["value"] == "200", 10), (total_row, dbg.watches[0]))
    ok("run to a line: carries on and stops there", dbg.run_to(S, RET) and wait(lambda: dbg.state == "stopped" and dbg.whereLine == RET, 15), (dbg.state, dbg.whereLine))
    ok("…with what the changed value made of it, and the one-time breakpoint gone again", wait(lambda: dbg.local_values().get("total") == "124", 10)
       and [m["line"] for m in dbg.marks_for(S)] == [ADD] and dbg._temp is None, (dbg.local_values(), dbg.marks_for(S)))
    finish(dbg)

    dbg = session(lambda d: d.edit(S, ADD, "", "3", ""))
    ok("a hit count: stops on the third time through", dbg.state == "stopped" and wait(lambda: dbg.local_values().get("i") == "2", 10), dbg.local_values())
    finish(dbg)

    dbg = session(lambda d: d.edit(S, ADD, "", "", "i is {i}, total {total}"), until=lambda d: d.state == "idle" and any("end" == x["text"].strip() for x in d.output))
    logged = [x["text"] for x in dbg.output if x["text"].startswith("i is ")]
    ok("a logpoint: prints its message, the {expressions} worked out, and never stops", logged[:2] == ["i is 0, total 0", "i is 1, total 0"] and len(logged) == 10
       and dbg.state == "idle", dbg.output[-14:])
    finish(dbg)

    dbg = session(lambda d: (d.edit(S, ADD, "i == 3", "", ""), d.enable(S, ADD, False)), until=lambda d: d.state == "idle" and any("end" == x["text"].strip() for x in d.output))
    ok("a breakpoint turned off isn't stopped at", dbg.state == "idle" and "result 45" in " ".join(" ".join(x["text"] for x in dbg.output).split()), dbg.output[-5:])
    finish(dbg)

    def exc(d):
        d.restore({"exceptions": {"raised": True}})
    dbg = session(exc)
    ok("debugpy offers its exceptions to stop on (raised, uncaught…), the kept choice taken", {"raised", "uncaught"} <= {f["filter"] for f in dbg.exceptionFilters}
       and next(f for f in dbg.exceptionFilters if f["filter"] == "raised")["on"], dbg.exceptionFilters)
    ok("stopping on raised exceptions: paused where it was raised, even though it's caught", dbg.state == "stopped" and wait(lambda: dbg.whereLine == 11, 10), (dbg.state, dbg.whereLine))
    ok("…and what it was is said", wait(lambda: "ValueError" in dbg.exception and "bad level file" in dbg.exception, 10), dbg.exception)
    dbg.resume()
    ok("…which goes once it carries on", wait(lambda: dbg.exception == "", 5))
    finish(dbg)

    def fn(d):
        d.addFunction("boom")
    dbg = session(fn, until=lambda d: d.state in ("stopped", "idle") and d.whereLine >= 0 or any("end" == x["text"].strip() for x in d.output))
    if dbg._caps.get("supportsFunctionBreakpoints"):
        ok("a function breakpoint: stops as boom() starts", dbg.state == "stopped" and dbg.whereLine in (9, 10), (dbg.state, dbg.whereLine))
    else:
        ok("a debugger without function breakpoints says so, once, and runs on", any("can't stop at a function" in x["text"] for x in dbg.output), dbg.output[-6:])
    finish(dbg)
else:
    if not WINDOW:
        print("(no debugpy here: the Python session checks are skipped)")

# ================================================================ a real session: GDB
if not WINDOW and shutil.which("gcc") and hd.gdb_has_dap():
    csrc = proj / "sum.c"
    csrc.write_text('#include <stdio.h>\n\nint main(void)\n{\n    int total = 0;\n    for (int i = 0; i < 10; i++) {\n        total += i;\n    }\n    printf("%d\\n", total);\n    return 0;\n}\n')
    exe = proj / "sum"
    subprocess.run(["gcc", "-g", "-O0", "-o", str(exe), str(csrc)], check=True)
    CADD = 6

    def gsession(setup, until=lambda d: d.state == "stopped" and d.whereLine >= 0, secs=40):
        dbg = hd.Debugger()
        setup(dbg)
        argv, launch, name = hd.adapter_for("C", str(csrc), proj, str(exe), prefer="gdb")
        dbg.start(argv, launch, name, str(proj))
        wait(lambda: until(dbg), secs)
        return dbg

    dbg = gsession(lambda d: d.edit(str(csrc), CADD, "i == 5", "", ""))
    ok("GDB: a breakpoint with a condition stops only when it's true", dbg.state == "stopped" and dbg.whereLine == CADD and wait(lambda: dbg.local_values().get("i") == "5", 10),
       (dbg.state, dbg.whereLine, dbg.local_values()))
    ok("…values beside the C code, from the signature down", [r["line"] for r in hc.inline_values(csrc.read_text().split("\n"), CADD, dbg.local_values())] == [4, 5, 6],
       hc.inline_values(csrc.read_text().split("\n"), CADD, dbg.local_values()))
    dbg.addWatch("total + 1000")
    ok("…the watch list", wait(lambda: dbg.watches and dbg.watches[0]["value"] == "1010", 10), dbg.watches)
    ok("…run to a line", dbg.run_to(str(csrc), 8) and wait(lambda: dbg.state == "stopped" and dbg.whereLine == 8, 15) and wait(lambda: dbg.local_values().get("total") == "45", 10),
       (dbg.whereLine, dbg.local_values()))
    for _ in range(10):
        if dbg.state == "stopped":
            dbg.resume()
        spin(200)
    dbg.stop(quiet=True)
    dbg = gsession(lambda d: d.edit(str(csrc), CADD, "", "", "at {i}"), until=lambda d: d.state == "idle" and any(x["text"].strip() == "45" for x in d.output))
    ok("…a logpoint (GDB: prints and carries on)", sum(1 for x in dbg.output if x["text"].strip().startswith("at ")) == 10, [x["text"] for x in dbg.output][-14:])
    dbg.stop(quiet=True)
    dbg = gsession(lambda d: d.edit(str(csrc), CADD, "", "4", ""))
    ok("…a hit count, counted as VS Code does (4: the fourth time)", dbg.state == "stopped" and wait(lambda: dbg.local_values().get("i") == "3", 10), dbg.local_values())
    dbg.stop(quiet=True)
elif not WINDOW:
    print("(no gcc or GDB 14 here: the GDB session checks are skipped)")

# ================================================================ Forge: keeping it, F5 for C#, the paused file
if not WINDOW:
    shutil.rmtree(proj / ".vscode", ignore_errors=True)            # (F5 starts launch.json's first entry when there is one)
    be = hc.Code()
    be.openFolder(str(proj))
    be.openFile(S, True, -1, 0)
    i = next(n for n, x in enumerate(be._docs) if x.path == S)
    be.editBreakpoint(i, ADD, "i == 7", "", "")
    be._dbg.addWatch("total")
    be.keepDebug()
    ok("Forge: the gutter's breakpoints, with what they are", be.breakpointMarks(i) == [{"line": ADD, "kind": "condition", "verified": True, "condition": "i == 7", "hit": "", "log": ""}],
       be.breakpointMarks(i))
    ok("…the Debug panel's list names each by file and line", be.breakpointList == [{"line": ADD, "kind": "condition", "verified": True, "condition": "i == 7", "hit": "", "log": "",
                                                                                  "path": S, "on": True, "rel": "loop.py"}], be.breakpointList)
    be.leaving()
    be2 = hc.Code()
    be2.openFolder(str(proj))
    ok("…kept with the project: breakpoints and the watch list come back with it", be2._dbg.marks_for(S)[0]["condition"] == "i == 7" and be2._dbg.saved()["watch"] == ["total"],
       (be2._dbg.marks_for(S), be2._dbg.saved()))
    be2.openFile(S, True, -1, 0)
    j = next(n for n, x in enumerate(be2._docs) if x.path == S)
    tips = []
    be2.hoverText.connect(lambda tab, text: tips.append((tab, text)))
    if hd.has_debugpy():
        be2.startDebug()
        ok("F5: paused at the condition's breakpoint", wait(lambda: be2._dbg.state == "stopped" and be2._dbg.local_values().get("i") == "7", 40), be2._dbg.state)
        rows = be2.inlineValuesOf(j)
        ok("…the values beside the code for the open file", {"line": ADD, "text": "total = 21, i = 7"} in rows, rows)
        be2.restAt(j, ADD, 9)
        ok("…the pointer resting on a name shows what it holds", wait(lambda: tips, 10) and tips[-1] == (j, "**total**\n\n```\n21\n```"), tips)
        be2.runToCursor(j, RET)
        ok("…Ctrl+F10 runs to the cursor's line", wait(lambda: be2._dbg.state == "stopped" and be2._dbg.whereLine == RET, 15), be2._dbg.whereLine)
        be2._dbg.stop(quiet=True)
        ok("…and nothing beside the code once it's stopped", be2.inlineValuesOf(j) == [])
    tips.clear()
    be2._docs[j].problems = [{"line": 4, "col": 4, "endLine": 4, "endCol": 9, "severity": 2, "message": "'total' is reassigned", "source": "demo"}]
    be2.restAt(j, 4, 6)
    ok("not debugging: resting on a problem says what it is", wait(lambda: tips, 5) and tips[-1][1].startswith("**Warning:** 'total' is reassigned (demo)"), tips)
    be2.restAt(j, 2, 0)
    spin(300)
    ok("…and on an empty line, nothing", len(tips) == 1, tips)
    cs = proj / "Thing.cs"
    cs.write_text("class Thing {}\n")
    be2.openFile(str(cs), True, -1, 0)
    asked = []
    be2.askNetcoredbg.connect(lambda: asked.append(1))
    real_tools2, real_which2 = hd._tools, shutil.which
    hd._tools = lambda: Path(home) / "none"
    shutil.which = lambda n, *a, **k: None if n == "netcoredbg" else real_which2(n, *a, **k)
    be2.startDebug()
    ok("F5 in a C# file without netcoredbg: Forge offers to fetch it", asked == [1])
    hd._tools, shutil.which = real_tools2, real_which2
    be2.leaving()

# ================================================================ the window
if WINDOW:
    import huginn_app as ha
    from PySide6.QtCore import QPointF, Qt  # noqa: E402
    from PySide6.QtGui import QMouseEvent  # noqa: E402
    wproj = Path(home) / "win"
    wproj.mkdir()
    wfile = wproj / "loop.py"
    wfile.write_text(LOOP)

    def walk(item):
        yield item
        for k in item.childItems():
            yield from walk(k)

    def checks(engine):
        root = engine.rootObjects()[0]
        be = engine.rootContext().contextProperty("Backend")
        be.openFile(str(wfile), True, -1, 0)
        spin(500)

        def find(name, shown=True):
            return next((it for it in walk(root.contentItem()) if it.objectName() == name and (it.isVisible() or not shown)), None)
        k = next(n for n, d in enumerate(be._docs) if d.path == str(wfile))
        gutter = find("gutterBreak")
        ok("window: the gutter takes clicks for breakpoints", gutter is not None)
        ed = find("editor")
        line_h = ed.property("height") / max(1, LOOP.count("\n") + 1)
        p = gutter.mapToScene(QPointF(4, (ADD + 0.5) * line_h))
        for t in (QMouseEvent.Type.MouseButtonPress, QMouseEvent.Type.MouseButtonRelease):
            QGuiApplication.sendEvent(root, QMouseEvent(t, p, p, Qt.MouseButton.RightButton, Qt.MouseButton.RightButton if t == QMouseEvent.Type.MouseButtonPress else Qt.MouseButton.NoButton,
                                                        Qt.KeyboardModifier.NoModifier))
        spin(200)
        menu = root.property("menuFor")
        menu = menu.toVariant() if hasattr(menu, "toVariant") else menu
        texts = [x["text"] for x in menu["items"]] if menu and "items" in menu else []
        ok("window: right-click beside a line offers a breakpoint, a conditional one and a logpoint", texts == ["Add Breakpoint", "Add Conditional Breakpoint…", "Add Logpoint…"], (menu, texts))
        row = next((it for it in walk(root.contentItem()) if it.isVisible() and hasattr(it, "property") and it.property("modelData") == "Add Conditional Breakpoint…"), None)
        if row is not None:
            from PySide6.QtCore import QMetaObject
            QMetaObject.invokeMethod(row, "clicked")
        spin(300)
        box = find("bpEditor")
        ok("window: …choosing it opens the editor under the line, on Condition", box is not None and find("bpCondition").property("on") is True)
        text = find("bpText")
        if text is not None:
            text.setProperty("text", "i == 7")
            text.metaObject().invokeMethod(text, "accepted")
        spin(300)
        ok("window: …Enter puts the condition on the breakpoint", be.breakpointMarks(k) == [{"line": ADD, "kind": "condition", "verified": True, "condition": "i == 7", "hit": "", "log": ""}]
           and find("bpEditor") is None, be.breakpointMarks(k))
        root.setProperty("bottom", "debug")
        root.setProperty("term", True)
        spin(300)
        ok("window: the Debug panel lists it, by file and line", find("breakpointList") is not None and find("breakpointList").property("count") == 1)
        wb = find("watchTab")
        if wb is not None:
            wb.metaObject().invokeMethod(wb, "clicked")
        spin(200)
        box = find("watchBox")
        if box is not None:
            box.setProperty("text", "total * 2")
            box.metaObject().invokeMethod(box, "accepted")
        spin(200)
        ok("window: an expression typed into Watch is watched", [w["expr"] for w in be._dbg.watches] == ["total * 2"], be._dbg.watches)
        if hd.has_debugpy():
            be.startDebug()
            ok("window: F5 pauses at it", wait(lambda: be._dbg.state == "stopped" and be._dbg.local_values().get("i") == "7", 40),
               (be._dbg.state, be._dbg.output[-6:], be.breakpointMarks(k)))
            ok("window: the watched value is shown", wait(lambda: be._dbg.watches and be._dbg.watches[0]["value"] == "42", 10))
            inline = lambda: [it.property("text") for it in walk(root.contentItem()) if it.isVisible() and it.objectName() == "" and str(it.property("text") or "").startswith("total = 21, i = 7")]   # noqa: E731
            ok("window: the values beside the code are drawn", wait(lambda: inline(), 10))
            be.restAt(k, ADD, 9)
            ok("window: resting on a name shows its value in the tip", wait(lambda: str(root.property("tip")) == "**total**\n\n```\n21\n```", 10), root.property("tip"))
            be._dbg.stop(quiet=True)
        QGuiApplication.instance().quit()

    def run(engine):
        global failed
        try:
            checks(engine)
        except Exception:                                          # noqa: BLE001
            import traceback
            traceback.print_exc()
            failed += 1
            QGuiApplication.instance().quit()

    class Engine(ha.QQmlApplicationEngine):
        def load(self, *a):
            super().load(*a)
            QTimer.singleShot(900, lambda: run(self))
    ha.QQmlApplicationEngine = Engine
    sys.argv = ["huginn_app.py", "code", str(wproj), "--shot", os.path.join(home, "shot.png")]
    try:
        ha.main()
    except SystemExit:
        pass
    print(f"{passed} passed, {failed} failed")
    sys.exit(1 if failed or passed < 5 else 0)

# the window, in a process of its own (one QGuiApplication each)
# (--shot takes its picture and quits after HUGINN_SHOT_DELAY; once quitting, Qt's nested loops stop turning, so the
# picture waits until the checks are done)
w = subprocess.run([sys.executable, "-u", "-W", "ignore", __file__, str(KIT), "--window"], capture_output=True, text=True, timeout=600,
                   env=dict(os.environ, HUGINN_SHOT_DELAY="60000"))
for line in w.stdout.splitlines():
    if line.startswith(("ok  ", "FAIL")):
        print(line)
        if line.startswith("ok  "):
            passed += 1
        else:
            failed += 1
if w.returncode != 0 and "FAIL" not in w.stdout:
    failed += 1
    print("FAIL the window's checks didn't run:", (w.stdout + w.stderr)[-2500:])
print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
