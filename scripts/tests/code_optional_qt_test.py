"""Pure Forge helpers must load on Linux without Qt or the QML adapter package."""
import os
import sys
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
for blocked in ("PySide6", "shiboken6", "forge_qml", "huginn_app"):
    sys.modules[blocked] = None
import huginn_code_ai
import huginn_code_studio
import huginn_notebook

assert huginn_code_ai.commands_in("READ project.godot")
assert huginn_code_studio.repo_name("https://example.invalid/game.git") == "game"
assert huginn_notebook.parse("")["cells"]
print("Project AI, Studio Setup and notebook helpers loaded without Qt.")
