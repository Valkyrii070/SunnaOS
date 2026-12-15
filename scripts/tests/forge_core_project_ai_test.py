"""The headless assistant reviews a demo answer and applies a proposed edit."""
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

from forge_core.file_content import FileContent

root = Path(home.name)
path = root / "game.py"
path.write_text("points = 3\n")
doc = FileContent(str(path))
doc.load()
w._demo = True
w._root, w._roots, w._docs = root, [root], [doc]
panel = w.project
panel.ask_async("Explain the project", {"tab": 0})
assert loop.run_until(lambda: bool(panel.entries) and not panel.busy, 10), panel.entries
assert any(row["kind"] == "answer" for row in panel.entries), panel.entries
panel._offer([("game.py", "points = 3", "points = 4")])
assert panel.reviewRows(0) and panel.proposals[0]["state"] == "waiting"
assert panel.apply(0) == ""
assert "points = 4" in doc.text and path.read_text() == "points = 3\n"
assert panel.checkRedactionEdit("x", "x = '[redacted]'")
panel.clear()
assert not panel.entries
loop.close()
home.cleanup()
print("The headless assistant reviews a demo answer and applies a proposed edit.")
