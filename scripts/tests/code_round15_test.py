#!/usr/bin/env python3
"""Forge, round fifteen: the studio's tests in the Tests panel (GUT and gdUnit4 for Godot, dotnet test for C#, CTest,
with pytest), several of them in one project; several terminals; Go to Symbol in the Project (Ctrl+T); the symbols of
GDScript, C# and shaders; C#'s helper (csharp-ls).

GUT, gdUnit4 and .NET aren't in the sandbox: stand-ins speak for them the way they speak (a Godot that runs GUT's
gut_cmdln.gd and gdUnit4's GdUnitCmdTool.gd from their real options and writes their JUnit reports; a dotnet that
lists tests, writes TRX and installs a tool). CTest and pytest are the real ones.
Usage: code_round15_test.py <kit root>   (not as root)"""
import json, os, subprocess, sys, tempfile, textwrap, time
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("not as root")
home = tempfile.mkdtemp(prefix="code15-")
BIN = Path(home) / "standins"
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache", XDG_DATA_HOME=home + "/data", QT_QPA_PLATFORM="offscreen",
                  HUGINN_SHOT_DELAY="900000", PATH=str(BIN) + os.pathsep + os.environ.get("PATH", ""), HUGINN_GODOT=str(BIN / "godot"),
                  STANDIN_LOG=home + "/standin.log", GIT_TERMINAL_PROMPT="0")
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


def runs_logged() -> list:
    try:
        return [json.loads(line) for line in Path(os.environ["STANDIN_LOG"]).read_text().splitlines()]
    except OSError:
        return []


# ------------------------------------------------------------------------------------------- the stand-ins
GODOT = r'''#!/usr/bin/env python3
"""Godot, as far as GUT's and gdUnit4's command line tools go: it reads the test scripts the way they do and writes
the JUnit reports they write. A test whose body has assert_eq(1, 2) or is_equal(2) fails; pending() is pending."""
import json, os, re, sys, time
from pathlib import Path
args = sys.argv[1:]
with open(os.environ["STANDIN_LOG"], "a") as log:
    log.write(json.dumps({"godot": args}) + "\n")
if os.environ.get("STANDIN_SLOW"):
    time.sleep(float(os.environ["STANDIN_SLOW"]))
if os.environ.get("STANDIN_CRASH"):
    print("handle_crash: Program crashed with signal 11")
    sys.exit(139)
root = Path(args[args.index("--path") + 1]) if "--path" in args else Path.cwd()

def scripts_tests(text, inner_prefix="Test"):
    out, inner, inner_ind, cur = [], "", -1, None
    for line in text.split("\n"):
        s = line.lstrip("\t ")
        ind = len(line) - len(s)
        if cur is not None and s and ind <= cur[3]:
            cur = None
        if inner and s and ind <= inner_ind:
            inner = ""
        m = re.match(r"class\s+(\w+)\s+extends\s+\w+\s*:", s)
        if m and m.group(1).startswith(inner_prefix):
            inner, inner_ind = m.group(1), ind
            continue
        m = re.match(r"func\s+(test_\w*)\s*\(", s)
        if m and (ind == 0 or inner):
            cur = [inner if ind else "", m.group(1), [], ind]
            out.append(cur)
            continue
        if cur is not None:
            cur[2].append(s)
    return [(a, b, "\n".join(c)) for a, b, c, _ in out]

def outcome(body):
    if "assert_eq(1, 2)" in body or "is_equal(2)" in body:
        return "fail", "[Failed]:  [1] expected to equal [2]"
    if "pending(" in body:
        return "pending", "not written yet"
    return "pass", ""

def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")

if "addons/gut/gut_cmdln.gd" in args:
    opts = {}
    for a in args:
        if a.startswith("-g"):
            k, _, v = a.partition("=")
            opts[k] = v if "=" in a else True
    cfg = json.loads((root / ".gutconfig.json").read_text()) if (root / ".gutconfig.json").is_file() else {}
    picked = [t for t in str(opts.get("-gtest", "")).split(",") if t] if "-gtest" in opts else []
    dirs = [d for d in str(opts["-gdir"]).split(",") if d] if "-gdir" in opts else cfg.get("dirs", [])
    deep = "-ginclude_subdirs" in opts or cfg.get("include_subdirs", False)
    scripts = list(picked)
    for d in dirs:
        top = root / d.replace("res://", "")
        for f in sorted(top.rglob("*.gd") if deep else top.glob("*.gd")):
            if f.name.startswith(cfg.get("prefix", "test_")):
                scripts.append("res://" + f.relative_to(root).as_posix())
    name_f, inner_f = opts.get("-gunit_test_name"), opts.get("-ginner_class")
    suites, fails, total = [], 0, 0
    for sc in scripts:
        rows = {}
        for inner, name, body in scripts_tests((root / sc.replace("res://", "")).read_text()):
            if name_f and name_f not in name:
                continue
            if inner_f and inner != inner_f:
                continue
            rows.setdefault(inner, []).append((name, outcome(body)))
        for inner, cases in rows.items():
            where = sc + ("." + inner if inner else "")
            xml = []
            for name, (st, msg) in cases:
                total += 1
                inside = ""
                if st == "fail":
                    fails += 1
                    inside = f'<failure message="failed">{esc(msg)}\n\t  at line 12</failure>'
                elif st == "pending":
                    inside = f'<skipped message="pending">{esc(msg)}</skipped>'
                xml.append(f'<testcase name="{name}" assertions="1" status="{st}" classname="{where}" time="0.001">{inside}</testcase>')
            suites.append(f'<testsuite name="{where}" tests="{len(cases)}" failures="0" skipped="0">' + "".join(xml) + "</testsuite>")
    report = opts.get("-gjunit_xml_file")
    if report:
        Path(report).write_text(f'<?xml version="1.0" encoding="UTF-8"?>\n<testsuites name="GutTests" failures="{fails}" tests="{total}">' + "".join(suites) + "</testsuites>")
    print(f"---- {total} tests, {fails} failing ----")
    sys.exit(1 if fails else 0)

if "res://addons/gdUnit4/bin/GdUnitCmdTool.gd" in args:
    adds = [args[i + 1] for i, a in enumerate(args) if a in ("-a", "--add")]
    ignores = {args[i + 1] for i, a in enumerate(args) if a in ("-i", "--ignore")}
    rd = Path(args[args.index("-rd") + 1]) if "-rd" in args else root / "reports"
    files = []
    for a in adds:
        p = root / a.replace("res://", "")
        files += sorted(p.rglob("*.gd")) if p.is_dir() else [p]
    suites, fails, total = [], 0, 0
    for f in files:
        text = f.read_text()
        if "extends GdUnitTestSuite" not in text:
            continue
        m = re.search(r"^class_name\s+(\w+)", text, re.M)
        suite = m.group(1) if m else f.stem
        xml = []
        for _inner, name, body in scripts_tests(text, "\0"):
            if f"{suite}:{name}" in ignores:
                continue
            total += 1
            st, msg = outcome(body)
            inside = ""
            if st == "fail":
                fails += 1
                inside = f'<failure message="FAILED: res://{f.relative_to(root).as_posix()}:9" type="FAILURE"><![CDATA[Expecting: 2 but was 1]]></failure>'
            xml.append(f'<testcase name="{name}" classname="{suite}" time="0.010">{inside}</testcase>')
        suites.append(f'<testsuite id="0" name="{suite}" package="res://test" tests="{len(xml)}">' + "".join(xml) + "</testsuite>")
    out = rd / "report_1"
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.xml").write_text(f'<?xml version="1.0" encoding="UTF-8" ?>\n<testsuites id="x" name="report_1" tests="{total}" failures="{fails}">' + "".join(suites) + "</testsuites>")
    print(f"Overall Summary: {total} test cases | {fails} failures")
    sys.exit(100 if fails else 0)
sys.exit(0)
'''

DOTNET = r'''#!/usr/bin/env python3
"""dotnet, as far as `dotnet test` (listing tests, running them with a filter, a TRX report) and `dotnet tool install
--tool-path` go. xUnit's way: tests are named Namespace.Class.Method; Assert.Equal(1, 2) fails."""
import json, os, re, sys, uuid
from pathlib import Path
args = sys.argv[1:]
with open(os.environ["STANDIN_LOG"], "a") as log:
    log.write(json.dumps({"dotnet": args}) + "\n")
if args[:2] == ["tool", "install"]:
    where = Path(args[args.index("--tool-path") + 1])
    where.mkdir(parents=True, exist_ok=True)
    (where / args[-1]).write_text("#!/bin/sh\nexit 0\n")
    os.chmod(where / args[-1], 0o755)
    print(f"You can invoke the tool using the following command: {args[-1]}\nTool '{args[-1]}' (version '0.16.0') was successfully installed.")
    sys.exit(0)
if args[:1] != ["test"]:
    sys.exit(0)
proj = Path(args[1])
tests = []
for f in sorted(proj.parent.rglob("*.cs")):
    text = f.read_text()
    ns = re.search(r"^namespace\s+([\w.]+)", text, re.M)
    cls = re.search(r"class\s+(\w+)", text)
    for m in re.finditer(r"\[(?:Fact|Theory)\][\s\S]*?public\s+void\s+(\w+)\s*\(\)\s*\{([^}]*)\}", text):
        tests.append((f"{ns.group(1)}.{cls.group(1)}.{m.group(1)}", f"{ns.group(1)}.{cls.group(1)}", m.group(1), m.group(2)))
print("  Determining projects to restore...\n  " + proj.stem + " -> bin/Debug/net10.0/" + proj.stem + ".dll")
print("Test run for bin/Debug/net10.0/" + proj.stem + ".dll (.NETCoreApp,Version=v10.0)\nVSTest version 17.14.0 (x64)\n")
if "--list-tests" in args:
    print("The following Tests are available:")
    for full, *_ in tests:
        print("    " + full)
    sys.exit(0)
flt = args[args.index("--filter") + 1] if "--filter" in args else ""
def wanted(full, method):
    if not flt:
        return True
    for part in flt.split("|"):
        k, op, v = re.match(r"(\w+)(=|~)(.*)", part).groups()
        have = full if k == "FullyQualifiedName" else method
        if (op == "=" and have == v) or (op == "~" and v in have):
            return True
    return False
logger = next(a for a in args if a.startswith("trx;"))
report = Path(logger.split("LogFileName=", 1)[1])
defs, results, failed = [], [], 0
for full, cls, method, body in tests:
    if not wanted(full, method):
        continue
    tid = str(uuid.uuid4())
    bad = "Assert.Equal(1, 2)" in body
    failed += bad
    defs.append(f'<UnitTest name="{full}" id="{tid}"><TestMethod codeBase="x.dll" className="{cls}, Game.Tests" name="{method}" /></UnitTest>')
    info = ('<Output><ErrorInfo><Message>Assert.Equal() Failure: Values differ\nExpected: 1\nActual:   2</Message>'
            '<StackTrace>at Game.Tests.PlayerTests.Breaks() in PlayerTests.cs:line 15</StackTrace></ErrorInfo></Output>') if bad else ""
    results.append(f'<UnitTestResult executionId="{uuid.uuid4()}" testId="{tid}" testName="{full}" duration="00:00:00.0123000" outcome="{"Failed" if bad else "Passed"}">{info}</UnitTestResult>')
report.write_text('<?xml version="1.0" encoding="utf-8"?><TestRun xmlns="http://microsoft.com/schemas/VisualStudio/TeamTest/2010"><Results>'
                  + "".join(results) + "</Results><TestDefinitions>" + "".join(defs) + "</TestDefinitions></TestRun>")
print(("Failed!" if failed else "Passed!") + f" - Failed: {failed}, Passed: {len(results) - failed}, Total: {len(results)}")
sys.exit(1 if failed else 0)
'''

BIN.mkdir(parents=True)
for name, body in (("godot", GODOT), ("dotnet", DOTNET)):
    (BIN / name).write_text(body)
    (BIN / name).chmod(0o755)

# ------------------------------------------------------------------------------------------- the projects
tide = Path(home) / "Godot" / "Tide Pool"                # Godot .NET: GUT, gdUnit4 and C# tests in one project
put(tide / "project.godot", """
    config_version=5

    [application]
    config/name="Tide Pool"
    config/features=PackedStringArray("4.4", "C#")

    [dotnet]
    project/assembly_name="TidePool"
    """)
put(tide / "TidePool.csproj", '<Project Sdk="Godot.NET.Sdk/4.4.0"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>\n')
put(tide / "addons/gut/gut_cmdln.gd", "extends SceneTree\n")
put(tide / "addons/gdUnit4/bin/GdUnitCmdTool.gd", "extends SceneTree\n")
put(tide / "addons/gut/test_inside_the_addon.gd", "extends GutTest\nfunc test_not_ours():\n\tpass\n")
put(tide / "test/unit/test_player.gd", """
    extends GutTest
    # the player's movement

    func test_jumps():
    \tassert_true(true)

    func test_falls():
    \tassert_eq(1, 2)

    func test_later():
    \tpending("not written yet")

    class TestDash extends GutTest:
    \tfunc test_dash():
    \t\tassert_true(true)
    """)
put(tide / "test/player_test.gd", """
    class_name PlayerTest
    extends GdUnitTestSuite

    func test_health() -> void:
    \tassert_int(1).is_equal(1)

    func test_armor() -> void:
    \tassert_int(1).is_equal(2)
    """)
put(tide / "Game.Tests/Game.Tests.csproj", """
    <Project Sdk="Microsoft.NET.Sdk">
      <ItemGroup>
        <PackageReference Include="Microsoft.NET.Test.Sdk" Version="17.14.0" />
        <PackageReference Include="xunit" Version="2.9.3" />
      </ItemGroup>
    </Project>
    """)
put(tide / "Game.Tests/PlayerTests.cs", """
    using Xunit;
    namespace Game.Tests;

    public class PlayerTests
    {
        [Fact]
        public void Jumps() { Assert.True(true); }

        [Fact]
        public void Breaks() { Assert.Equal(1, 2); }
    }
    """)
put(tide / "scripts/player.gd", """
    class_name Player
    extends CharacterBody2D

    signal died(reason)
    enum State { IDLE, RUN, JUMP }
    var jump_height := 4.0

    func jump() -> void:
    \tvelocity.y = -jump_height

    func can_jump() -> bool:
    \treturn is_on_floor()

    func _physics_process(delta):
    \tmove_and_slide()
    """)
put(tide / "scripts/Health.cs", """
    using Godot;
    namespace Game;

    public partial class Health : Node
    {
        [Export] public int Max { get; set; } = 100;
        public void Hurt(int amount) { }
        private static int Clamp(int v) => v;
    }
    """)
put(tide / "shaders/water.gdshader", """
    shader_type canvas_item;
    uniform float wave = 1.0;

    vec2 ripple(vec2 uv, float t) {
    \treturn uv;
    }

    void fragment() {
    \tCOLOR = texture(TEXTURE, ripple(UV, TIME));
    }
    """)

tools = Path(home) / "tools"                           # CMake with CTest, and Python with pytest (both the real ones)
put(tools / "CMakeLists.txt", """
    cmake_minimum_required(VERSION 3.20)
    project(LevelTools LANGUAGES NONE)
    enable_testing()
    add_test(NAME adds_up COMMAND sh -c "exit 0")
    add_test(NAME breaks COMMAND sh -c "echo the level file is broken; exit 1")
    set_tests_properties(breaks PROPERTIES LABELS "levels")
    """)
put(tools / "tests/test_levels.py", """
    def test_loads():
        assert True


    def test_counts():
        assert 1 == 2
    """)

if not UI:
    import huginn_code_tests as ct
    import huginn_code as hcode

    # ---- reading what the tools say
    gd = (tide / "test/unit/test_player.gd").read_text()
    ok("GDScript tests: top-level ones, and an inner class's (with their lines)", ct.gd_tests(gd) == [("", "test_jumps", 3), ("", "test_falls", 6), ("", "test_later", 9),
                                                                                                    ("TestDash", "test_dash", 13)], ct.gd_tests(gd))
    ok("…an inner class not named for tests is passed over", ct.gd_tests("class Helper extends Node:\n\tfunc test_x():\n\t\tpass\nfunc test_y():\n\tpass\n") == [("", "test_y", 3)])
    cases = ct.read_junit('<testsuites><testsuite name="t"><testcase name="a" classname="t" time="0.5"/><testcase name="b" classname="t">'
                          '<failure message="Failed"/><system-out>the level file is broken</system-out></testcase>'
                          '<testcase name="c" classname="t" status="disabled"/></testsuite></testsuites>')
    ok("JUnit: passed, failed (with what it printed), and a disabled test as skipped",
       [(c["name"], c["result"]["status"]) for c in cases] == [("a", "passed"), ("b", "failed"), ("c", "skipped")] and "broken" in cases[1]["result"]["message"]
       and cases[0]["result"]["seconds"] == 0.5, cases)
    listed = ct.parse_dotnet_list("Test run for x.dll\nVSTest version 17\n\nThe following Tests are available:\n    A.B.One\n    A.B.Two(n: 2)\n\nsomething else\n")
    ok("dotnet test --list-tests: the names", listed == ["A.B.One", "A.B.Two(n: 2)"], listed)
    flt = ct.dotnet_filter(["A.B.One", "Two", "A.B.Three(x: 1)"])
    ok("dotnet's --filter: a full name exactly, a bare name by Name, one with arguments by what comes before them",
       flt == "FullyQualifiedName=A.B.One|Name=Two|FullyQualifiedName~A.B.Three", flt)
    trx = ('<TestRun xmlns="http://microsoft.com/schemas/VisualStudio/TeamTest/2010"><Results>'
           '<UnitTestResult testId="1" testName="One" duration="00:00:01.5000000" outcome="Passed"/>'
           '<UnitTestResult testId="2" testName="Two" duration="00:00:00.1" outcome="Failed"><Output><ErrorInfo><Message>no</Message></ErrorInfo></Output></UnitTestResult>'
           '<UnitTestResult testId="3" testName="Three" outcome="NotExecuted"/></Results><TestDefinitions>'
           '<UnitTest id="1" name="One"><TestMethod className="A.B, Asm" name="One"/></UnitTest></TestDefinitions></TestRun>')
    r = ct.read_trx(trx)
    ok("TRX: outcomes, times, the message, and NUnit's bare names under Class.Method too",
       r["One"]["status"] == "passed" and r["One"]["seconds"] == 1.5 and r["Two"]["status"] == "failed" and r["Two"]["message"] == "no"
       and r["Three"]["status"] == "skipped" and r["A.B.One"]["status"] == "passed", r)
    syms = [{"name": n, "kind": "func", "rel": "a.gd", "path": "/a.gd", "line": 0} for n in ("can_jump", "jump_height", "Jump", "_jump_now", "get_jmp", "run")]
    ranked = [x["name"] for x in hcode.rank_symbols("jump", syms)]
    ok("Ctrl+T ranks: the name, then names starting with it, then with it inside; letters in order last",
       ranked[:3] == ["Jump", "_jump_now", "jump_height"] and ranked[3] == "can_jump" and "run" not in ranked, ranked)
    ok("…and its letters in order find a name (jmp → get_jmp, jump_height)", {"get_jmp", "jump_height"} <= {x["name"] for x in hcode.rank_symbols("jmp", syms)})

    # ---- the symbols of the game engines' languages
    S = hcode.Code._symbols_of
    got = [(x["kind"], x["name"]) for x in S((tide / "scripts/player.gd").read_text(), "GDScript")]
    ok("GDScript's symbols: class_name, signal, enum and funcs", got == [("class_name", "Player"), ("signal", "died"), ("enum", "State"), ("func", "jump"),
                                                                        ("func", "can_jump"), ("func", "_physics_process")], got)
    got = [(x["kind"], x["name"]) for x in S((tide / "scripts/Health.cs").read_text(), "C#")]
    ok("C#'s: the class, a property, methods (not `return` or a call)", got == [("class", "Health"), ("property", "Max"), ("function", "Hurt"), ("function", "Clamp")], got)
    got = [(x["kind"], x["name"]) for x in S((tide / "shaders/water.gdshader").read_text(), "Godot Shader")]
    ok("a Godot shader's functions", got == [("function", "ripple"), ("function", "fragment")], got)

    from PySide6.QtCore import QEventLoop, QObject, QTimer, Signal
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

    said = []
    c = hcode.Code()
    c._client_for = lambda *a, **k: None
    c.said.connect(lambda t, bad: said.append((t, bad)))
    c.openFolder(str(tide))
    spin(300)

    def status():
        return {t["id"]: t["status"] for t in c.tests}

    # ---- the Tests panel in a Godot .NET project with three kinds of test
    c.discoverTests()
    until(lambda: c.testBusy == "")
    kinds = sorted({t["kind"] for t in c.tests})
    ok("three kinds of test found in one project: GUT, gdUnit4 and C#'s", kinds == ["dotnet", "gdunit", "gut"] and c.testKinds == "GUT, gdUnit4, dotnet test", (kinds, c.testKinds))
    ids = {t["id"]: t for t in c.tests}
    gut_ids = ["res://test/unit/test_player.gd::test_jumps", "res://test/unit/test_player.gd::test_falls", "res://test/unit/test_player.gd::test_later",
               "res://test/unit/test_player.gd::TestDash::test_dash"]
    ok("GUT's tests, the inner class's too, with their files and lines; not the add-on's own", all(i in ids for i in gut_ids) and ids[gut_ids[1]]["line"] == 6
       and ids[gut_ids[1]]["file"] == "test/unit/test_player.gd" and not any("addons" in i for i in ids), sorted(ids))
    ok("gdUnit4's suite, under its class_name", ids.get("res://test/player_test.gd::test_armor", {}).get("suite") == "PlayerTest", sorted(ids))
    jumps = ids.get("Game.Tests/Game.Tests.csproj::Game.Tests.PlayerTests.Jumps")
    ok("C#'s tests from dotnet test --list-tests, found in their .cs file (not the game's own .csproj)", jumps is not None and jumps["file"] == "Game.Tests/PlayerTests.cs"
       and jumps["line"] == 6 and jumps["group"] == "Game.Tests.PlayerTests" and jumps["name"] == "Jumps"
       and not any(d.get("dotnet", [""])[1:2] == ["TidePool.csproj"] for d in runs_logged()), (jumps, sorted(ids)))

    Path(os.environ["STANDIN_LOG"]).write_text("")
    c.runTests([])
    until(lambda: c.testBusy == "" and all(v != "running" for v in status().values()), 30000)
    st = status()
    ok("Run All: each kind in turn, each test's own result",
       st[gut_ids[0]] == "passed" and st[gut_ids[1]] == "failed" and st[gut_ids[2]] == "skipped" and st[gut_ids[3]] == "passed"
       and st["res://test/player_test.gd::test_health"] == "passed" and st["res://test/player_test.gd::test_armor"] == "failed"
       and st["Game.Tests/Game.Tests.csproj::Game.Tests.PlayerTests.Jumps"] == "passed" and st["Game.Tests/Game.Tests.csproj::Game.Tests.PlayerTests.Breaks"] == "failed", st)
    fails = {t["id"]: t["message"] for t in c.tests if t["status"] == "failed"}
    ok("…with why each failed", "expected to equal [2]" in fails.get(gut_ids[1], "") and "Expecting: 2" in fails.get("res://test/player_test.gd::test_armor", "")
       and "Values differ" in fails.get("Game.Tests/Game.Tests.csproj::Game.Tests.PlayerTests.Breaks", ""), fails)
    log = runs_logged()
    gut_run = next((d["godot"] for d in log if "godot" in d and "addons/gut/gut_cmdln.gd" in d["godot"]), [])
    gdu_run = next((d["godot"] for d in log if "godot" in d and "res://addons/gdUnit4/bin/GdUnitCmdTool.gd" in d["godot"]), [])
    net_run = next((d["dotnet"] for d in log if "dotnet" in d), [])
    ok("GUT runs in the project's Godot without a window, with its JUnit report and the test folders",
       gut_run[:1] == ["--headless"] and "-gexit" in gut_run and any(a.startswith("-gjunit_xml_file=/") for a in gut_run) and "-gdir=res://test" in gut_run
       and "-ginclude_subdirs" in gut_run and gut_run[gut_run.index("--path") + 1] == str(tide), gut_run)
    ok("gdUnit4's tool: headless (and told that's fine), its report folder, the test folder added",
       gdu_run[:1] == ["--headless"] and "--ignoreHeadlessMode" in gdu_run and "-rd" in gdu_run and gdu_run[gdu_run.index("-a") + 1] == "res://test", gdu_run)
    ok("dotnet test runs the test project with a TRX report", net_run[:2] == ["test", "Game.Tests/Game.Tests.csproj"] and any(a.startswith("trx;LogFileName=/") for a in net_run)
       and "--filter" not in net_run, net_run)
    ok("what each run printed is kept, a line saying what ran before each", c.testOutput.count("$ ") == 3 and "Overall Summary" in c.testOutput and "Failed!" in c.testOutput,
       c.testOutput[-600:])
    ok("the count is said when it's done", any("passed" in t and "failed" in t and bad for t, bad in said), said[-3:])

    # ---- one test at a time
    Path(os.environ["STANDIN_LOG"]).write_text("")
    before = status()
    c.runTests([gut_ids[3]])
    until(lambda: c.testBusy == "", 15000)
    gut_run = next((d["godot"] for d in runs_logged() if "godot" in d), [])
    ok("one GUT test: just its script, the test, and its inner class", "-gtest=res://test/unit/test_player.gd" in gut_run and "-gdir=" in gut_run
       and "-gunit_test_name=test_dash" in gut_run and "-ginner_class=TestDash" in gut_run and status()[gut_ids[3]] == "passed", gut_run)
    ok("…and the other tests keep what they had", {k: v for k, v in status().items() if k != gut_ids[3]} == {k: v for k, v in before.items() if k != gut_ids[3]})
    Path(os.environ["STANDIN_LOG"]).write_text("")
    c.runTests(["res://test/player_test.gd::test_health"])
    until(lambda: c.testBusy == "", 15000)
    gdu_run = next((d["godot"] for d in runs_logged() if "godot" in d), [])
    ok("one gdUnit4 test: its suite added, the suite's other test left out by name", gdu_run[gdu_run.index("-a") + 1] == "res://test/player_test.gd"
       and "PlayerTest:test_armor" in gdu_run and status()["res://test/player_test.gd::test_health"] == "passed", gdu_run)
    Path(os.environ["STANDIN_LOG"]).write_text("")
    c.runTests(["Game.Tests/Game.Tests.csproj::Game.Tests.PlayerTests.Breaks"])
    until(lambda: c.testBusy == "", 15000)
    net_run = next((d["dotnet"] for d in runs_logged() if "dotnet" in d), [])
    ok("one C# test: dotnet test --filter on its full name", "--filter" in net_run and net_run[net_run.index("--filter") + 1] == "FullyQualifiedName=Game.Tests.PlayerTests.Breaks"
       and status()["Game.Tests/Game.Tests.csproj::Game.Tests.PlayerTests.Breaks"] == "failed", net_run)

    # ---- a run that breaks, and Stop
    os.environ["STANDIN_CRASH"] = "1"
    c.runTests([gut_ids[0]])
    until(lambda: c.testBusy == "", 15000)
    t0 = next(t for t in c.tests if t["id"] == gut_ids[0])
    ok("Godot crashing before its report: the test fails, saying so, with the last lines", t0["status"] == "failed" and "stopped before it reported" in t0["message"]
       and "signal 11" in t0["message"], t0)
    del os.environ["STANDIN_CRASH"]
    os.environ["STANDIN_SLOW"] = "3"
    Path(os.environ["STANDIN_LOG"]).write_text("")
    c.runTests([])
    spin(500)
    c.stopTests()
    until(lambda: c.testBusy == "", 15000)
    del os.environ["STANDIN_SLOW"]
    ok("Stop: the run ends, nothing left saying it's running, the kinds after it don't start", c.testBusy == "" and "running" not in status().values()
       and not any("dotnet" in d for d in runs_logged()), (c.testBusy, status(), runs_logged()))

    # ---- CTest (real) and pytest (real), in another project
    c.openFolder(str(tools))
    spin(300)
    c.discoverTests()
    until(lambda: c.testBusy == "")
    ok("CTest before a build: says to build first; pytest's tests are there meanwhile", "CTest: build the project first (Build), then look again." in c.testNotes
       and {t["kind"] for t in c.tests} == {"pytest"} and c.testKinds == "pytest, CTest", (c.testNotes, c.testKinds, [t["id"] for t in c.tests]))
    r = subprocess.run(["cmake", "-S", str(tools), "-B", str(tools / "build"), "-G", "Ninja"], capture_output=True, text=True)
    ok("(the CMake project configures)", r.returncode == 0, r.stderr[-400:])
    c.discoverTests()
    until(lambda: c.testBusy == "")
    ct_tests = {t["id"]: t for t in c.tests if t["kind"] == "ctest"}
    ok("CTest's tests, at the add_test lines that made them, grouped by label", set(ct_tests) == {"adds_up", "breaks"} and ct_tests["breaks"]["file"] == "CMakeLists.txt"
       and ct_tests["breaks"]["line"] == 4 and ct_tests["breaks"]["group"] == "levels" and not c.testNotes, (ct_tests, c.testNotes))
    c.runTests([])
    until(lambda: c.testBusy == "" and "running" not in status().values(), 60000)
    st = status()
    ok("CTest and pytest run, each result in place", st.get("adds_up") == "passed" and st.get("breaks") == "failed" and st.get("tests/test_levels.py::test_loads") == "passed"
       and st.get("tests/test_levels.py::test_counts") == "failed", st)
    brk = next(t for t in c.tests if t["id"] == "breaks")
    ok("…and CTest's failure shows what the test printed", "the level file is broken" in brk["message"], brk["message"])
    c.runTests(["breaks"])
    until(lambda: c.testBusy == "", 30000)
    ok("one CTest test: -R with just its name", "-R '^(breaks)$'" in c.testOutput, c.testOutput[-400:])

    # ---- Go to Symbol in the Project
    c.openFolder(str(tide))
    spin(300)
    got = []
    c.projectSymbolsReady.connect(lambda: got.append(1))
    first = c.projectSymbols("jump")
    until(lambda: got)
    rows = c.projectSymbols("jump")
    ok("Ctrl+T: the first time the list is made in the background, then it answers", (first == [] or c.symbolsBusy) and rows and rows[0]["name"] == "jump"
       and rows[0]["rel"] == "scripts/player.gd" and rows[0]["line"] == 7, rows[:3])
    names = [(r["name"], r["rel"]) for r in c.projectSymbols("")]
    mine = [n for n, (_s, r) in enumerate(names) if "addons/" not in r]
    theirs = [n for n, (_s, r) in enumerate(names) if "addons/" in r]
    ok("…across GDScript, C# and shaders; an add-on's after the project's own", ("Hurt", "scripts/Health.cs") in names and ("ripple", "shaders/water.gdshader") in names
       and ("PlayerTest", "test/player_test.gd") in names and theirs and max(mine) < min(theirs), names)
    ok("…typing narrows it: 'hea' → Health first; 'hrt' → Hurt (its letters in order)", [r["name"] for r in c.projectSymbols("hea")][:1] == ["Health"]
       and "Hurt" in [r["name"] for r in c.projectSymbols("hrt")], ([r["name"] for r in c.projectSymbols("hea")][:3], [r["name"] for r in c.projectSymbols("hrt")][:3]))
    c.openFile(str(tide / "scripts/player.gd"))
    spin(200)
    i = c.current
    c.edit(i, c.textOf(i) + "\nfunc dash_forward():\n\tpass\n")
    rows = c.projectSymbols("dash_forward")
    ok("…a function just typed in an open file, not saved yet, is found", rows and rows[0]["name"] == "dash_forward" and rows[0]["path"] == str(tide / "scripts/player.gd"), rows[:2])
    put(tide / "scripts/enemy.gd", "extends Node\nfunc chase():\n\tpass\n")
    c._psyms_at = 0                                         # (a minute later)
    got.clear()
    c.projectSymbols("chase")
    until(lambda: got)
    ok("…and a file made since is in the next list", any(r["name"] == "chase" for r in c.projectSymbols("chase")))

    # ---- several terminals (the list; the real terminal is tried in the window)
    class FakeTerm(QObject):
        closed = Signal()
        changed = Signal()

        def __init__(self, settings, root):
            super().__init__()
            self.title, self.stopped, self.sent = f"astrid@desk: {root}", False, []

        def stop(self):
            self.stopped = True

        def _send(self, data):
            self.sent.append(data)
    t = hcode.Code(shell_class=FakeTerm, settings=object())
    t._client_for = lambda *a, **k: None
    t.openFolder(str(tide))
    spin(200)
    lost = []
    t.lastTerminalClosed.connect(lambda: lost.append(1))
    first = t.terminal
    t.newTerminal()
    t.newTerminal()
    ok("New Terminal: another each time, the new one in front", len(t.terminals) == 3 and t.terminalIndex == 2 and t.terminal is t.terminals[2] and t.terminal is not first)
    t.pickTerminal(0)
    t.run("make")
    ok("Run types into the terminal in front", t.terminalIndex == 0 and any(b"make" in s for s in first.sent) and not t.terminals[2].sent)
    middle = t.terminals[1]
    t.closeTerminal(1)
    ok("closing one stops its shell; the one in front stays in front", middle.stopped and len(t.terminals) == 2 and t.terminal is first)
    t.terminals[1].closed.emit()                            # `exit` typed in it
    ok("a shell that exits takes its tab with it", len(t.terminals) == 1 and t.terminal is first and not lost)
    t.closeTerminal(0)
    ok("closing the last says so (the panel hides)", not t.terminals and first.stopped and lost == [1])

    # ---- C#'s helper
    from forge_core import build as hb
    hb.install_pack = lambda pack, installed=None: ""        # (Ubuntu's .NET is there: what's left is the helper)
    c.addLanguage("C#")
    until(lambda: any("C# is ready" in s or "wasn't fetched" in s for s, _b in said), 20000)
    tool = Path(home) / "data/huginn/code-tools/bin/csharp-ls"
    net = next((d["dotnet"] for d in runs_logged() if d.get("dotnet", [""])[:2] == ["tool", "install"]), [])
    ok("Languages › C#: csharp-ls, .NET's own tool, into Forge's tools folder, no password", tool.is_file() and net[2:4] == ["--tool-path", str(tool.parent)] and net[-1] == "csharp-ls",
       (net, said[-2:]))
    langs = {x["name"]: x for x in c.languages}
    ok("…and it's C#'s helper now (OmniSharp still works if that's what's there)", langs["C#"]["helper"] == "csharp-ls" and hcode.LANGS["C#"][5][1] == ["omnisharp", "-lsp"],
       langs["C#"])

    # ---- the window
    proc = subprocess.run([sys.executable, __file__, SRC, "ui", str(tide)], capture_output=True, text=True, timeout=300)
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

    def call(obj, fn, *args):                               # a function of the window's (QML), with its arguments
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
    try:
        root = engine.rootObjects()[0]
        be = engine.rootContext().contextProperty("Backend")
        spin(600)
        root.setProperty("side", True)
        call(root, "showPanel", "tests")
        for _ in range(100):
            spin(100)
            if be.testBusy == "" and len(be.tests) >= 8:
                break
        says = find(root, "testSays")
        lst = find(root, "testList")
        ok("the Tests panel: every kind named, every test listed", says is not None and str(says.property("text")).startswith(f"{len(be.tests)} tests (GUT, gdUnit4, dotnet test)")
           and lst is not None and lst.property("count") == len(be.tests), (str(says.property("text")) if says else None, len(be.tests)))
        be.runTests([])
        for _ in range(200):
            spin(100)
            if be.testBusy == "" and all(t["status"] not in ("", "running") for t in be.tests):
                break
        spin(300)
        ok("…after Run All it counts what passed and failed", says is not None and "passed, 3 failed" in str(says.property("text")), str(says.property("text")) if says else None)
        if os.environ.get("SHOT_DIR"):
            root.grabWindow().save(os.path.join(os.environ["SHOT_DIR"], "forge-tests.png"))

        # Ctrl+T
        call(root, "openPalette", "#jump")
        names = []
        for _ in range(60):
            spin(100)
            names = [str(it.property("text")) for it in walk(root.contentItem()) if it.isVisible() and it.metaObject().className().startswith("Label")]
            if "jump" in names and any("scripts/player.gd:" in n for n in names):
                break
        ok("Ctrl+T's palette lists the project's symbols with where they are", "jump" in names and any(n.startswith("func · scripts/player.gd:") for n in names), names[:20])
        if os.environ.get("SHOT_DIR"):
            root.grabWindow().save(os.path.join(os.environ["SHOT_DIR"], "forge-symbols.png"))
        call(root, "closeOverlays")

        # terminals
        root.setProperty("bottom", "terminal")
        root.setProperty("term", True)
        for _ in range(40):
            spin(100)
            if len(be.terminals) == 1:
                break
        call(root, "newTerm")
        spin(600)
        tabs = find(root, "termTabs")
        ok("New Terminal: two terminals, a tab each, the new one in front", len(be.terminals) == 2 and be.terminalIndex == 1 and tabs is not None and tabs.isVisible()
           and find(root, "termTab0") is not None and find(root, "termTab1") is not None, (len(be.terminals), be.terminalIndex))
        for _ in range(50):
            spin(100)
            if any(str(x).strip() for x in be.terminal.property("lines") or []):
                break
        ok("…a real shell in it", any(str(x).strip() for x in be.terminal.property("lines") or []))
        if os.environ.get("SHOT_DIR"):
            root.grabWindow().save(os.path.join(os.environ["SHOT_DIR"], "forge-terminals.png"))
        be.terminal.type_when_ready(b"exit\r")
        for _ in range(50):
            spin(100)
            if len(be.terminals) == 1:
                break
        ok("typing exit closes that terminal's tab", len(be.terminals) == 1 and be.terminalIndex == 0, len(be.terminals))
        be.closeTerminal(0)
        spin(400)
        ok("closing the last one hides the panel", not root.property("term") and not be.terminals)
        ok("no QML complaints", not said_qml, said_qml[:4])
    except Exception:
        import traceback
        traceback.print_exc()
        failed += 1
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
    where = sys.argv[3]
    sys.argv = ["huginn_app.py", "code", where, "--shot", os.path.join(home, "shot.png")]
    try:
        ha.main()
    except SystemExit:
        pass
    if passed + failed == 0:
        print("FAIL the window didn't load")
        failed += 1
    print(f"{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)
