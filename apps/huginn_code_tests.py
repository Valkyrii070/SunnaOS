"""Forge's Tests panel, for every kind of test it runs: finding the tests, the command that runs some or all of them,
and reading what they report.

Godot:  GUT (addons/gut) and gdUnit4 (addons/gdUnit4), run by the project's own Godot without a window. Both write
        JUnit XML, which is read here.
.NET:   dotnet test, in each test project (one that references Microsoft.NET.Test.Sdk); its TRX report is read.
CMake:  CTest, in the build folder the project was built into; JUnit XML again.
(pytest, cargo test and go test are in huginn_code.py, where they started.)

A test is {id, name, file, line, group, kind}; a result {status: passed|failed|skipped, message, seconds}."""
import json, re, shlex, subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

NAMES = {"gut": "GUT", "gdunit": "gdUnit4", "dotnet": "dotnet test", "ctest": "CTest", "pytest": "pytest", "cargo": "cargo test", "go": "go test",
         "budgets": "frame budgets"}
SKIP = {".git", ".godot", ".import", "node_modules", "bin", "obj", "target", "addons", ".venv", "venv", "__pycache__", "Intermediate", "Binaries",
        "DerivedDataCache", "Saved", "Packaged", ".vs", "packages"}
LIMIT = 4000                                            # files looked at, at most


def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _files(top: Path, suffix: str, deep: bool = True, depth: int = 8):
    """Files under `top` ending in `suffix`, without the folders nobody writes tests in."""
    seen = 0
    stack = [(top, 0)]
    while stack:
        d, level = stack.pop()
        try:
            kids = sorted(d.iterdir())
        except OSError:
            continue
        for k in kids:
            if k.is_dir():
                if deep and level < depth and k.name not in SKIP and not k.name.startswith("."):
                    stack.append((k, level + 1))
            elif k.name.endswith(suffix):
                seen += 1
                if seen > LIMIT:
                    return
                yield k


def res(root: Path, f: Path) -> str:
    return "res://" + f.relative_to(root).as_posix()


def rel(root: Path, f: Path) -> str:
    return f.relative_to(root).as_posix()


# ------------------------------------------------------------------------------------------- GDScript test files
def gd_tests(text: str, prefix: str = "test", inner_prefix: str = "Test") -> list:
    """[(inner class or "", test name, line)] in a GDScript test file: top-level `func test_…`, and those inside an
    inner class (GUT runs `class TestSomething extends GutTest:` as its own script)."""
    out, inner, inner_indent = [], "", -1
    for n, line in enumerate(text.split("\n")):
        stripped = line.lstrip("\t ")
        indent = len(line) - len(stripped)
        if not stripped or stripped.startswith("#"):
            continue
        if inner and indent <= inner_indent:
            inner = ""
        m = re.match(r"class\s+(\w+)\s+extends\s+(\w+|\"[^\"]+\")\s*:", stripped)
        if m:
            inner, inner_indent = (m.group(1), indent) if m.group(1).startswith(inner_prefix) else ("", -1)
            continue
        m = re.match(rf"(?:static\s+)?func\s+({re.escape(prefix)}\w*)\s*\(", stripped)
        if m and (indent == 0 or (inner and indent > inner_indent)):
            out.append((inner if indent > 0 else "", m.group(1), n))
    return out


# ------------------------------------------------------------------------------------------- GUT
def gut_config(root: Path) -> dict:
    try:
        cfg = json.loads(_read(root / ".gutconfig.json") or "{}")
        return cfg if isinstance(cfg, dict) else {}
    except ValueError:
        return {}


def gut_dirs(root: Path) -> list:
    cfg = gut_config(root)
    dirs = [d for d in (cfg.get("dirs") or []) if isinstance(d, str)]
    return dirs or [d for d in ("res://test", "res://tests") if (root / d[6:]).is_dir()]


def find_gut(root: Path) -> list:
    cfg = gut_config(root)
    prefix, suffix = cfg.get("prefix", "test_"), cfg.get("suffix", ".gd")
    inner_prefix = cfg.get("inner_class_prefix", "Test")
    deep = cfg.get("include_subdirs", True)
    found, seen = [], set()
    for d in gut_dirs(root):
        top = root / d.replace("res://", "", 1)
        if not top.is_dir():
            continue
        for f in _files(top, suffix, deep):
            if f in seen or not f.name.startswith(prefix):
                continue
            seen.add(f)
            text = _read(f)
            if not re.search(r'^extends\s+(GutTest|"res://addons/gut/test\.gd")', text, re.M):
                continue
            for inner, name, line in gd_tests(text, "test", inner_prefix):
                found.append({"id": res(root, f) + "::" + (inner + "::" if inner else "") + name, "name": (inner + " › " if inner else "") + name,
                              "file": rel(root, f), "line": line, "group": rel(root, f), "kind": "gut"})
    return found


def gut_runs(godot: list, major: int, root: Path, tests: list, report: str) -> list:
    """The runs that do these GUT tests ([] = all): [argv]. Godot 4 runs it --headless, Godot 3 --no-window."""
    base = godot + (["--headless"] if major >= 4 else ["--no-window"]) + ["-d", "-s", "--path", str(root), "addons/gut/gut_cmdln.gd", "-gexit",
                                                                         f"-gjunit_xml_file={report}"]
    if not tests:
        own = (root / ".gutconfig.json").is_file()
        return [base + ([] if own else ["-gdir=" + ",".join(gut_dirs(root)), "-ginclude_subdirs"])]
    files = list(dict.fromkeys(t["id"].split("::")[0] for t in tests))
    argv = base + ["-gdir=", "-gtest=" + ",".join(files)]
    if len(tests) == 1:                                     # one test: just it (and its inner class)
        parts = tests[0]["id"].split("::")
        argv.append(f"-gunit_test_name={parts[-1]}")
        if len(parts) == 3:
            argv.append(f"-ginner_class={parts[1]}")
    return [argv]


def gut_result(cases: list, test: dict):
    path, *rest = test["id"].split("::")
    name, inner = rest[-1], rest[0] if len(rest) == 2 else ""
    def tail(w: str) -> str:                                 # (the last part of a classname: "res://x.gd.TestDash" → "TestDash")
        return re.split(r"[./:]", w)[-1] if w else ""
    pick = None
    for c in cases:
        where = c["classname"] or c["suite"]
        if c["name"] != name or not where.startswith(path):
            continue
        if inner:                                            # an inner class: its name exactly, not as part of another's
            if inner in (tail(c["classname"] or ""), tail(c["suite"] or "")):
                return c["result"]
        elif pick is None or tail(where) in (Path(path).stem, Path(path).name, ""):
            pick = pick or c["result"]
    return pick


# ------------------------------------------------------------------------------------------- gdUnit4
def suite_name(text: str, f: Path) -> str:
    m = re.search(r"^class_name\s+(\w+)", text, re.M)
    return m.group(1) if m else f.stem


def find_gdunit(root: Path) -> list:
    found = []
    for f in _files(root, ".gd"):
        text = _read(f)
        if not re.search(r'^extends\s+(GdUnitTestSuite|"res://addons/gdUnit4/src/GdUnitTestSuite\.gd")', text, re.M):
            continue
        for inner, name, line in gd_tests(text, "test", "\0"):
            if not inner:
                found.append({"id": res(root, f) + "::" + name, "name": name, "file": rel(root, f), "line": line, "group": rel(root, f),
                              "kind": "gdunit", "suite": suite_name(text, f)})
    return found


def gdunit_runs(godot: list, root: Path, tests: list, every: list, report_dir: str) -> list:
    """gdUnit4's command line tool: -a adds a folder or suite, -i leaves a suite's test out, -rd is where the report goes."""
    base = godot + ["--headless", "--path", str(root), "-s", "-d", "res://addons/gdUnit4/bin/GdUnitCmdTool.gd", "--ignoreHeadlessMode",
                    "-rd", report_dir, "-rc", "1"]
    if not tests:
        tops = list(dict.fromkeys("res://" + t["file"].split("/")[0] if "/" in t["file"] else "res://" + t["file"] for t in every))
        return [base + [a for top in tops for a in ("-a", top)]]
    files = list(dict.fromkeys(t["id"].split("::")[0] for t in tests))
    wanted = {t["id"] for t in tests}
    argv = base + [a for f in files for a in ("-a", f)]
    for t in every:                                         # the other tests in those suites stay out
        if t["id"].split("::")[0] in files and t["id"] not in wanted:
            argv += ["-i", f"{t.get('suite') or Path(t['file']).stem}:{t['id'].split('::')[-1]}"]
    return [argv]


def gdunit_report(report_dir: Path) -> str:
    found = sorted(report_dir.glob("**/results.xml"), key=lambda p: p.stat().st_mtime)
    return _read(found[-1]) if found else ""


def gdunit_result(cases: list, test: dict):
    name, suite = test["id"].split("::")[-1], test.get("suite") or Path(test["file"]).stem
    path = test["id"].split("::")[0]
    for c in cases:
        if c["name"] == name and (c["classname"] in (suite, path) or c["suite"] in (suite, path) or c["classname"].endswith("." + suite)):
            return c["result"]
    return None


# ------------------------------------------------------------------------------------------- JUnit XML
def read_junit(text: str) -> list:
    """Every testcase: [{suite, classname, name, result}]."""
    try:
        tree = ET.fromstring(text)
    except ET.ParseError:
        return []
    out = []
    for suite in ([tree] if tree.tag == "testsuite" else tree.iter("testsuite")):
        for case in suite.iter("testcase"):
            status, msg = "passed", ""
            for child in case:
                if child.tag in ("failure", "error"):
                    word, said = (child.get("message") or "").strip(), (child.text or "").strip()
                    if said and word.lower() in ("failed", "failure", "fail", "error"):
                        word = ""                           # (GUT's and CTest's word for every failure: the text says more)
                    status, msg = "failed", (word + "\n" + said).strip()
                elif child.tag == "skipped":
                    status, msg = "skipped", child.get("message") or (child.text or "")
            if case.get("status") in ("disabled", "notrun") and status == "passed":
                status = "skipped"
            if status == "failed":                          # what it printed (CTest keeps it beside the failure)
                said = "\n".join((c.text or "").strip() for c in case if c.tag in ("system-out", "system-err") and (c.text or "").strip())
                if said and said not in msg:
                    msg = (msg + "\n" + said).strip()
            try:
                secs = float(case.get("time") or 0)
            except ValueError:
                secs = 0.0
            out.append({"suite": suite.get("name", ""), "classname": case.get("classname", ""), "name": case.get("name", ""),
                        "result": {"status": status, "message": msg.strip()[:4000], "seconds": secs}})
    return out


# ------------------------------------------------------------------------------------------- dotnet test
TEST_SDK = re.compile(r'Include="(Microsoft\.NET\.Test\.Sdk|xunit(\.v3)?|NUnit|MSTest(\.TestFramework)?|gdUnit4\.api)"|<IsTestProject>\s*true', re.I)


def dotnet_projects(root: Path) -> list:
    """The test projects in the folder (.csproj, .fsproj): those that reference a test SDK."""
    out = []
    for suffix in (".csproj", ".fsproj"):
        for f in _files(root, suffix, depth=4):
            if TEST_SDK.search(_read(f)):
                out.append(f)
    return sorted(out)


def parse_dotnet_list(out: str) -> list:
    """`dotnet test --list-tests`: the names after "The following Tests are available:"."""
    names, on = [], False
    for line in out.splitlines():
        if "The following Tests are available" in line:
            on = True
            continue
        if on:
            if not line.startswith((" ", "\t")) or not line.strip():
                if names:
                    on = False
                continue
            names.append(line.strip())
    return list(dict.fromkeys(names))


def find_dotnet(root: Path, project: Path, listed: list) -> list:
    """Tests from `dotnet test --list-tests`, with the file and line of each method found in the project's .cs files."""
    sources = [(f, _read(f)) for f in _files(project.parent, ".cs", depth=6)][:800]
    found = []
    for name in listed:
        bare = name.split("(")[0]
        method = bare.split(".")[-1]
        cls = bare.split(".")[-2] if "." in bare else ""
        file, line = "", 0
        for f, text in sources:
            if cls and not re.search(rf"\bclass\s+{re.escape(cls)}\b", text):
                continue
            m = re.search(rf"^[ \t]*(?:\[[^\]]*\]\s*)*(?:public|internal|private|protected)?[\w<>\[\],\s]*?\b(?:void|Task(?:<\w+>)?)\s+{re.escape(method)}\s*\(", text, re.M)
            if m:
                file, line = rel(root, f), text[:m.start()].count("\n") + text[m.start():m.end()].count("\n")
                break
        group = ".".join(bare.split(".")[:-1]) or project.stem
        found.append({"id": f"{rel(root, project)}::{name}", "name": name[len(group) + 1:] if name.startswith(group + ".") else name, "file": file, "line": line,
                      "group": group, "kind": "dotnet", "project": rel(root, project)})
    return found


def dotnet_filter(names: list) -> str:
    """--filter for these tests: a full name exactly (xUnit lists them so), a bare method name by Name; a test with
    arguments by what comes before them."""
    parts = []
    for n in names:
        bare = n.split("(")[0]
        key = "FullyQualifiedName" if "." in bare else "Name"
        parts.append(f"{key}={bare}" if bare == n else f"{key}~{bare}")
    return "|".join(dict.fromkeys(parts))


def dotnet_runs(root: Path, tests: list, every: list, report_for) -> list:
    """[(argv, project rel path, report path)]: one `dotnet test` for each test project with tests to run."""
    projects = list(dict.fromkeys(t["project"] for t in (tests or every)))
    out = []
    for p in projects:
        report = report_for(p)
        argv = ["dotnet", "test", p, "--nologo", "--logger", f"trx;LogFileName={report}"]
        if tests:
            argv += ["--filter", dotnet_filter([t["id"].split("::", 1)[1] for t in tests if t["project"] == p])]
        out.append((argv, p, report))
    return out


def read_trx(text: str) -> dict:
    """A TRX report: {name: result}, under the name it was run as and under Class.Method."""
    try:
        tree = ET.fromstring(text)
    except ET.ParseError:
        return {}

    def tag(e):
        return e.tag.split("}")[-1]
    methods = {}
    for e in tree.iter():
        if tag(e) == "UnitTest":
            tm = next((c for c in e if tag(c) == "TestMethod"), None)
            if tm is not None:
                methods[e.get("id")] = f"{tm.get('className', '').split(',')[0]}.{tm.get('name', '')}"
    out = {}
    for e in tree.iter():
        if tag(e) != "UnitTestResult":
            continue
        outcome = (e.get("outcome") or "").lower()
        status = "passed" if outcome == "passed" else "failed" if outcome in ("failed", "error", "timeout", "aborted") else "skipped"
        msg = " ".join((m.text or "").strip() for m in e.iter() if tag(m) in ("Message", "StackTrace"))
        try:                                                  # hh:mm:ss.fffffff; anything else counts as no time
            h, m_, s = (e.get("duration") or "0:0:0").split(":")
            secs = int(h) * 3600 + int(m_) * 60 + float(s)
        except ValueError:
            secs = 0.0
        result = {"status": status, "message": msg.strip()[:4000], "seconds": secs}
        out[e.get("testName", "")] = result
        if e.get("testId") in methods:
            out.setdefault(methods[e.get("testId")], result)
    return out


def dotnet_result(results: dict, test: dict):
    name = test["id"].split("::", 1)[1]
    if name in results:
        return results[name]
    bare = name.split("(")[0]
    return results.get(bare) or next((v for k, v in results.items() if k.endswith("." + bare) or bare.endswith("." + k)), None)


# ------------------------------------------------------------------------------------------- CTest
def uses_ctest(root: Path) -> bool:
    return bool(re.search(r"^\s*(enable_testing\s*\(|add_test\s*\(|include\s*\(\s*CTest\s*\))", _read(root / "CMakeLists.txt"), re.M | re.I))


def ctest_build_dir(root: Path):
    """The folder the project was built in (where CTestTestfile.cmake is), newest first."""
    seen = []
    for pattern in ("build", "_build", "builddir", "cmake-build-*", "out/build/*", "build/*"):
        for d in root.glob(pattern):
            if (d / "CTestTestfile.cmake").is_file():
                seen.append(d)
    return max(seen, key=lambda d: (d / "CTestTestfile.cmake").stat().st_mtime) if seen else None


def parse_ctest_json(text: str, root: Path) -> list:
    """`ctest --show-only=json-v1`: each test, and where in the CMake files it was added."""
    try:
        data = json.loads(text)
    except ValueError:
        return []
    graph = data.get("backtraceGraph") or {}
    files, nodes = graph.get("files") or [], graph.get("nodes") or []
    found = []
    for t in data.get("tests") or []:
        file, line = "", 0
        node = t.get("backtrace")
        if isinstance(node, int) and 0 <= node < len(nodes) and isinstance(nodes[node], dict):
            n = nodes[node]
            fi = n.get("file", 0)
            f = files[fi] if isinstance(fi, int) and 0 <= fi < len(files) else ""
            try:
                file = Path(f).resolve().relative_to(root.resolve()).as_posix() if f else ""
            except (ValueError, OSError, RuntimeError, TypeError):
                file = ""
            try:
                line = max(0, int(n.get("line", 1)) - 1)
            except (TypeError, ValueError):
                line = 0
        name = t.get("name", "")
        labels = next((p.get("value") for p in t.get("properties") or [] if p.get("name") == "LABELS"), None)
        found.append({"id": name, "name": name, "file": file, "line": line, "group": (labels[0] if isinstance(labels, list) and labels else "CTest"), "kind": "ctest"})
    return found


def ctest_runs(build: Path, tests: list, report: str) -> list:
    argv = ["ctest", "--test-dir", str(build), "--output-on-failure", "--output-junit", report]
    if tests:
        argv += ["-R", "^(" + "|".join(re.escape(t["id"]) for t in tests) + ")$"]
    return [argv]


def ctest_result(cases: list, test: dict):
    return next((c["result"] for c in cases if c["name"] == test["id"]), None)


def godot_argv(command: str) -> list:
    """The Godot command (as huginn_build gives it, a shell line) as an argument list."""
    try:
        return shlex.split(command)
    except ValueError:
        return []


def run_quietly(argv: list, cwd: Path, timeout: int):
    return subprocess.run(argv, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
