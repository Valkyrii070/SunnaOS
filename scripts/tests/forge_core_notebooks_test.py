"""Notebook edits, a real Python cell, output and restart work without Qt."""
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

import json
from forge_core.file_content import FileContent

path = Path(home.name) / "test.ipynb"
path.write_text('{"cells":[],"metadata":{},"nbformat":4,"nbformat_minor":5}')
doc = FileContent(str(path))
doc.load()
w._docs = [doc]
changes = []
w.nbChanged.connect(changes.append)
cell = w.nbAdd(0, 0, "code")
w.nbSetSource(0, cell, "print(6 * 7)")
assert loop.run_until(lambda: doc.dirty and changes, 3)
assert json.loads(doc.text)["cells"][0]["source"] == ["print(6 * 7)"]
try:
    w.nbRun(0, cell)
    assert loop.run_until(lambda: w.notebook(0)["cells"][0]["count"] == 1, 15)
    w.nbFlush(0)
    assert "42" in str(json.loads(doc.text)["cells"][0]["outputs"])
    w.nbClear(0)
    assert not w.notebook(0)["cells"][0]["outputs"]
finally:
    w.nbRestart(0)
    w._nb_quit()
assert not w._kernels
loop.close()
home.cleanup()
print("Notebook edits, a real Python cell, output and restart work without Qt.")
