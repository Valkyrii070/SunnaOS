"""Exercise the preference page, shortcuts, palette and saved state without Qt."""
import json
import re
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

from forge_core.commands import BY_ID, COMMANDS

qml = (apps / "qml/Code.qml").read_text().split("readonly property var commands: [")[1].split("\n    ]")[0]
entries = re.findall(r'^        { name: (.*?), key: "(.*?)", (ai: true, )?run:', qml, re.M)
assert len(entries) == len(COMMANDS) == len(BY_ID)
for command, (title, key, ai) in zip(COMMANDS, entries, strict=True):
    assert command.title in title and command.active_title in title
    assert command.keys == json.loads(f'"{key}"') and bool(command.when) == bool(ai)
    assert callable(getattr(w, command.handler))
actions = []
w.commandRequested.connect(actions.append)
w.run_command("save")
assert actions == ["save"]
before = w.options()["guides"]
w.run_command("show-indent-guides")
assert w.options()["guides"] != before
w.setSetting("editor.fontSize", "19")
assert w._size == 19
w._proj = {"editor.fontSize": 22}
w._apply_settings()
assert w._size == 22
w.setKey("Save", "Ctrl+Alt+S")
w._recent = [home.name]
w._keep()
again = Workspace(loop)
assert again._recent == [home.name] and again._size == 19
assert again._get_keys()["Save"] == "Ctrl+Alt+S"
again.resetKey("Save")
again.resetSetting("editor.fontSize")
assert "editor.fontSize" not in again._user and "huginn.keys" not in again._user
loop.close()
print(len(COMMANDS), "commands, preferences, project overrides, shortcuts and state passed.")
