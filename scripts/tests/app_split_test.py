#!/usr/bin/env python3
"""huginn_app.py split into one file per app (huginn_app_<name>.py): what has to stay true while code moves out of it.

  - every name the other programs and the tests take from huginn_app is still there, and is the moved thing itself;
  - main() still opens its window with whatever huginn_app.QQmlApplicationEngine and QGuiApplication are (tests put
    their own there);
  - no huginn_app_* file imports huginn_app (it would load the whole program, and twice in an app), loads huginn_shell
    as it's imported, shares its name with a file of the shell's, or takes its own path for huginn_app.py's;
  - the light ones stay light: huginn_app_core loads no Qt, huginn_app_calendar no more of it than QtCore, and huginn_app
    none of the backends until one is asked for.

A test that changes a moved name changes it in the file it lives in now: changing huginn_app's own only changes huginn_app's.
Usage: QT_QPA_PLATFORM=offscreen app_split_test.py <kit root>   (not as root)"""
import ast
import os
import subprocess
import sys
import tempfile
from pathlib import Path

if hasattr(os, "geteuid") and os.geteuid() == 0:
    sys.exit("not as root")
KIT = Path(sys.argv[1] if len(sys.argv) > 1 else "/src").resolve()
APPS = KIT / "apps"
home = tempfile.TemporaryDirectory(prefix="huginn-split-")
os.environ.update(HOME=home.name, XDG_CONFIG_HOME=home.name + "/c", XDG_DATA_HOME=home.name + "/d", XDG_STATE_HOME=home.name + "/s",
                  QT_QPA_PLATFORM="offscreen")
sys.path.insert(0, str(APPS))
passed = failed = 0


def check(what, cond, extra=""):
    global passed, failed
    passed, failed = (passed + 1, failed) if cond else (passed, failed + 1)
    print("ok  " if cond else "FAIL", what, "" if cond else str(extra)[:800], flush=True)


# ---------------------------------------------------------------- the names others use
# (grep -rhoE '\b(ha|happ|huginn_app)\.[A-Za-z_]+|from huginn_app import .*' apps shell scripts/tests)
USED = ["APPS", "AUDIO", "Archives", "CTRL_PUNCT", "Calculator", "Calendar", "Capture", "DATA_HOME", "Files", "Library", "NAMED_APPS", "Notes",
        "Photos", "QGuiApplication", "QQmlApplicationEngine", "Shell", "ShellRows", "Store", "free_name", "main", "media_tags", "move_to_trash",
        "plain_title", "subprocess", "without_place"]
import huginn_app as ha  # noqa: E402

missing = [n for n in USED if getattr(ha, n, None) is None]
check(f"all {len(USED)} names that are taken from huginn_app are there", not missing, missing)

parts = sorted(APPS.glob("huginn_app_*.py"))
twice = []
for part in parts:
    mod = __import__(part.stem)
    for node in ast.parse(part.read_text(encoding="utf-8")).body:
        names = [node.name] if hasattr(node, "name") else [t.id for t in node.targets if isinstance(t, ast.Name)] if isinstance(node, ast.Assign) else []
        twice += [f"{part.stem}.{name}" for name in names if name != "HERE" and getattr(ha, name, None) is not getattr(mod, name)]
check(f"huginn_app has what moved to {len(parts)} other files as the very same things", not twice, twice)
check("…and a name nobody has is still an error", not hasattr(ha, "Nothing"))


# ---------------------------------------------------------------- main() opens with the engine it's given
class Opened(Exception):
    pass


class Engine(ha.QQmlApplicationEngine):
    def load(self, *page):
        raise Opened(str(page[0].toString() if hasattr(page[0], "toString") else page[0]))


class App(ha.QGuiApplication):
    made = 0

    def __init__(self, *args):
        super().__init__(*args)
        App.made += 1


ha.QQmlApplicationEngine, ha.QGuiApplication, argv = Engine, App, sys.argv
sys.argv = ["huginn_app.py", "calculator", "--demo"]
try:
    ha.main()
    opened = "nothing"
except Opened as page:
    opened = str(page)
sys.argv = argv
check("main() uses the engine put in huginn_app's place, and opens the app's page with it", opened.endswith("/qml/Calculator.qml"), opened)
check("…and the application put there", App.made == 1, App.made)

# ---------------------------------------------------------------- what the new files may import
back, heavy, self_path = [], [], []
for part in parts:
    tree = ast.parse(part.read_text(encoding="utf-8"))
    self_path += [f"{part.name}:{n}" for n, line in enumerate(part.read_text(encoding="utf-8").split("\n"), 1)
                  if "__file__" in line and line != "HERE = Path(__file__).resolve().parent"]
    for node in ast.walk(tree):
        asked = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module] if isinstance(node, ast.ImportFrom) else []
        if "huginn_app" in asked:
            back.append(f"{part.name}:{node.lineno}")
        if "huginn_shell" in asked and node in tree.body:
            heavy.append(f"{part.name}:{node.lineno}")
check("none of them imports huginn_app, not even inside a function", not back, back)
check("none of them loads huginn_shell as it's imported", not heavy, heavy)
check("none of them starts itself where it means huginn_app.py (__file__ is only for HERE)", not self_path, self_path)
shared = [p.name for p in parts if (KIT / "shell" / p.name).exists()]
check("none of them has the name of a file in shell/", not shared, shared)


# ---------------------------------------------------------------- the light ones, each in a Python of its own
def loads(module: str) -> set:
    run = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(APPS)!r}); import {module}; print('\\n'.join(sys.modules))"],
                         capture_output=True, text=True, cwd=home.name, timeout=60)
    if run.returncode != 0:
        return {"it didn't load: " + run.stderr[-600:]}
    return set(run.stdout.split())


if (APPS / "huginn_app_core.py").exists():
    got = {m for m in loads("huginn_app_core") if m.startswith(("PySide6", "shiboken", "huginn_", "it didn't")) and m != "huginn_app_core"}
    check("huginn_app_core loads no Qt and nothing else of ours", not got, sorted(got))
else:
    print("(huginn_app_core isn't split out yet)")
if (APPS / "huginn_app_calendar.py").exists():
    got = loads("huginn_app_calendar")
    extra = {m for m in got if m.startswith(("PySide6.", "huginn_", "it didn't")) and not m.startswith("PySide6.support")} - {"PySide6.QtCore", "huginn_app_core", "huginn_app_calendar"}
    check("huginn_app_calendar loads QtCore, huginn_app_core and no more", "PySide6.QtCore" in got and not extra, sorted(extra))
else:
    print("(huginn_app_calendar isn't split out yet)")

got = {m for m in loads("huginn_app") if m.startswith(("huginn_app_", "it didn't"))} - {"huginn_app_core"}
check("huginn_app loads no app's backend until it's asked for", not got, sorted(got))

print(f"{passed} passed, {failed} failed")
sys.stdout.flush()
os._exit(1 if failed else 0)                            # (the window that never opened isn't worth waiting for)
