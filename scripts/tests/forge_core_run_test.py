"""Build, run and Studio project choices through a headless workspace."""
import json
from unittest.mock import patch
import os
import sys
import tempfile
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
apps = Path(sys.argv[1]).resolve() / "apps"
sys.path.insert(0, str(apps))
for name in ("PySide6", "shiboken6", "gi", "huginn_app", "forge_qml"):
    sys.modules[name] = None
home = tempfile.TemporaryDirectory()
os.environ.update(HOME=home.name, XDG_DATA_HOME=home.name, XDG_CONFIG_HOME=home.name)
from forge_core.loop_headless import HeadlessLoop
from forge_core.workspace import Workspace

loop = HeadlessLoop()
w = Workspace(loop)

root = Path(home.name) / "build"
root.mkdir()
(root / "test.c").touch()
(root / ".huginn-tasks.json").write_text(json.dumps([{"name": "Sample", "command": "echo 'test.c:3:2: error: bad'; exit 2"}]))
(root / ".huginn-run").write_text("echo hello")
w.openFolder(str(root))
assert w.runCommand() == "echo hello"
asked, completed, opened = [], [], []
w.askTrust.connect(asked.append)
w.build.finished.connect(lambda *result: completed.append(result))
w.fileRequested.connect(lambda *where: opened.append(where))
w.build.run("own:0")
assert asked and not w.build.running
w.trustAnswer(True)
assert loop.run_until(lambda: bool(completed), 10)
assert completed == [("own:0", 2)] and w.build.errors == 1
assert "test.c:3:2" in w.build.output()
w.build.openProblem(0)
assert opened[0][0].endswith("test.c")
w.build.clear()
assert not w.build.lines.rows and not w.build.errors
w.run("")
assert asked[-1]["command"] == "echo hello"
w.trustAnswer(False)
assert w.studio.saveGit("", "bad")
# All Git writes stay in the test home, including on hosts with a global config override.
os.environ["GIT_CONFIG_GLOBAL"] = str(root / "identity")
answers = []
with patch("forge_core.studio.shutil.which", return_value=None):
    assert w.studio.saveGit("Ada", "ada@example.org") == ""
    w.studio.saveGit_async("Lin", "lin@example.org", answers.append)
    assert loop.run_until(lambda: bool(answers), 10) and answers == [""]
assert "lin@example.org" in (root / "identity").read_text()
with patch("forge_core.studio.Studio._open_project") as show:
    assert w.studio.newProject("Sample", home.name) == ""
    w.studio.newProject_async("Other", home.name, answers.append)
    assert loop.run_until(lambda: len(answers) == 2, 10)
    assert answers[-1] == "" and show.call_count == 2
for name in ("Sample", "Other"):
    project = Path(home.name) / name
    assert (project / "project.godot").is_file() and (project / ".git").is_dir()
w.studio.dispose()
print("Headless build trust, output, diagnostics, Run and Studio passed.")
