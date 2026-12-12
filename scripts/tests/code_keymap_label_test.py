"""The saved Forge keymap value still selects its new display label."""
import os
import sys
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("Run this test as a regular user.")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
import huginn_vscode as settings

key = "huginn.keymap"
saved = settings.value(key, {key: "Huginn"}, {})
assert saved == "Huginn"
assert settings.CHOICE_LABELS[key][saved] == "Forge"
assert settings.clean(key, "VS Code") == "VS Code"
print("The saved Forge shortcut style selects the Forge label.")
