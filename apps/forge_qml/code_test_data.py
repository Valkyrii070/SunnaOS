"""Forge: test discovery and result parsing."""
import json
import re
import shutil
from pathlib import Path
from forge_core import build as hb
import huginn_budgets as hbud
import huginn_code_tests as ct

from forge_core.files import as_float


# ------------------------------------------------------------------------------------------- tests
def test_frameworks(root: Path) -> list:
    """Every kind of test the project has that can be run here, in the order they're shown."""
    if root is None:
        return []
    kinds = []
    if (root / "project.godot").is_file() and hb.godot_command(root):
        if (root / "addons/gut/gut_cmdln.gd").is_file():
            kinds.append("gut")
        if (root / "addons/gdUnit4/bin/GdUnitCmdTool.gd").is_file():
            kinds.append("gdunit")
    if shutil.which("dotnet") and ct.dotnet_projects(root):
        kinds.append("dotnet")
    if (root / "Cargo.toml").exists() and shutil.which("cargo"):
        kinds.append("cargo")
    if (root / "go.mod").exists() and shutil.which("go"):
        kinds.append("go")
    py_tests = any(root.glob("test_*.py")) or any(root.glob("tests/**/test_*.py")) or any(root.glob("**/*_test.py"))
    if py_tests or (root / "pytest.ini").exists() or "[tool.pytest" in _read(root / "pyproject.toml"):
        kinds.append("pytest")
    if shutil.which("ctest") and ct.uses_ctest(root):
        kinds.append("ctest")
    if (root / hbud.FILE).is_file() and (root / "project.godot").is_file() and hb.godot_command(root):
        kinds.append("budgets")
    return kinds


def budget_results(text: str) -> dict:
    """huginn_budgets.py's results file → {id: a test result, with the numbers the Tests panel draws}."""
    try:
        rows = json.loads(text or "[]")
    except ValueError:
        return {}
    out = {}
    for r in rows if isinstance(rows, list) else []:
        if isinstance(r, dict) and r.get("id"):
            out[r["id"]] = {"status": r.get("status", "failed"), "message": r.get("message", ""), "seconds": r.get("seconds", 0), "detail": r.get("detail", ""),
                            "graph": r.get("graph", []), "budgetMs": r.get("budgetMs", 0), "culprits": [
                                dict(c, rel=c["file"][6:] if str(c.get("file", "")).startswith("res://") else "") for c in r.get("culprits", [])]}
    return out


def test_framework(root: Path) -> str:
    kinds = test_frameworks(root)
    return kinds[0] if kinds else ""


def test_wants(root: Path) -> list:
    """Tests the project has that can't be run yet, and what they need."""
    if root is None:
        return []
    out = []
    godot = (root / "project.godot").is_file() and bool(hb.godot_command(root))
    for addon, name in (("addons/gut/gut_cmdln.gd", "GUT"), ("addons/gdUnit4/bin/GdUnitCmdTool.gd", "gdUnit4")):
        if (root / addon).is_file() and not godot:
            out.append(f"{name} tests need Godot: add it under Build.")
    if not shutil.which("dotnet") and (any(root.glob("*.sln")) or any(root.glob("*.csproj")) or any(root.glob("*/*.csproj"))) and ct.dotnet_projects(root):
        out.append("C# tests need .NET: Languages › C# adds it.")
    return out


def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def test_line(root: Path, file: str, name: str) -> int:
    base = name.split("[")[0].split("::")[-1]
    text = _read(root / file)
    m = re.search(rf"^[ \t]*(?:async[ \t]+)?(?:def|fn|func)[ \t]+{re.escape(base)}\b", text, re.M)
    return text[:m.start()].count("\n") if m else 0


def parse_pytest_collect(out: str, root: Path) -> list:
    tests = []
    for line in out.splitlines():
        line = line.strip()
        if "::" not in line or line.startswith(("=", "<")) or " " in line.split("::")[0]:
            continue
        file = line.split("::")[0]
        name = line.split("::", 1)[1]
        tests.append({"id": line, "name": name.replace("::", " › "), "file": file, "line": test_line(root, file, name), "group": file})
    return tests


def parse_junit(xml: str) -> dict:
    """pytest's JUnit XML -> {test id: {status, message, seconds}}."""
    import xml.etree.ElementTree as ET
    out = {}
    try:
        tree = ET.fromstring(xml)
    except ET.ParseError:
        return out
    for case in tree.iter("testcase"):
        cls, name = case.get("classname", ""), case.get("name", "")
        status, msg = "passed", ""
        for child in case:
            if child.tag in ("failure", "error"):
                status, msg = "failed", (child.get("message") or "") + "\n" + (child.text or "")
            elif child.tag == "skipped":
                status, msg = "skipped", child.get("message") or ""
        out[(cls, name)] = {"status": status, "message": msg.strip()[:4000], "seconds": as_float(case.get("time"))}
    return out


def junit_for(results: dict, test_id: str) -> dict:
    """Find a pytest id (path/to/test_x.py::Class::test_y) among JUnit results keyed (classname, name)."""
    file, _, rest = test_id.partition("::")
    mod = file[:-3].replace("/", ".") if file.endswith(".py") else file
    parts = rest.split("::")
    name = parts[-1]
    cls = ".".join([mod] + parts[:-1])
    return results.get((cls, name)) or next((v for (c, n), v in results.items() if n == name and c.endswith(".".join(parts[:-1]) if parts[:-1] else mod.split(".")[-1])), None)


def parse_cargo(out: str) -> dict:
    res = {}
    for m in re.finditer(r"^test (\S+) \.\.\. (ok|FAILED|ignored)", out, re.M):
        res[m.group(1)] = {"status": {"ok": "passed", "FAILED": "failed", "ignored": "skipped"}[m.group(2)], "message": "", "seconds": 0.0}
    for m in re.finditer(r"^---- (\S+) stdout ----\n(.*?)(?=^---- |\Z|^failures:)", out, re.M | re.S):
        if m.group(1) in res:
            res[m.group(1)]["message"] = m.group(2).strip()[:4000]
    return res


def parse_go(out: str) -> dict:
    res = {}
    last = {}
    for line in out.splitlines():
        m = re.match(r"\s*--- (PASS|FAIL|SKIP): (\S+) \(([\d.]+)s\)", line)
        if m:
            res[m.group(2)] = {"status": {"PASS": "passed", "FAIL": "failed", "SKIP": "skipped"}[m.group(1)], "message": "\n".join(last.get(m.group(2), []))[:4000], "seconds": float(m.group(3))}
            continue
        m = re.match(r"=== RUN\s+(\S+)", line)
        if m:
            cur = m.group(1)
            last[cur] = []
        elif last:
            last[list(last)[-1]].append(line.strip())
    return res
