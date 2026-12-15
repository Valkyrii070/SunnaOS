"""Check that Games opens a bug report beside the right Forge project."""
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
root = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(root / "apps"), str(root / "shell")]
import huginn_gametesting as testing

with TemporaryDirectory() as folder, patch.dict(os.environ, XDG_DATA_HOME=folder):
    home = Path(folder)
    project = home / "game"
    project.mkdir()
    (project / "project.godot").write_text('[application]\nconfig/name="Harbour"\n')
    state = home / "huginn"
    state.mkdir()
    (state / "code.json").write_text(json.dumps({"recent": [str(project)]}))
    report = home / "report"
    report.mkdir()
    (report / "report.json").write_text(json.dumps({"project": {"name": "Harbour"}}))

    # Let Games resolve the report through Forge. Only intercept the final process launch.
    with patch.object(testing.subprocess, "Popen") as launch:
        testing.Testing.openInForge(SimpleNamespace(_demo=False), str(report))
    launch.assert_called_once()
    assert launch.call_args.args[0] == [
        sys.executable, str(root / "apps/huginn_app.py"), "code", str(project), "--page", f"bug:{report}",
    ]
print("Games opens the report beside the matching recent Godot project.")
