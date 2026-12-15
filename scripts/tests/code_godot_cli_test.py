"""The isolated installer command must find the installed helpers from an unrelated directory."""
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
script = Path(sys.argv[1]).resolve() / "apps/forge_core/godot.py"
with TemporaryDirectory() as folder:
    work = Path(folder)
    # An existing stable editor exercises the store import without downloading or running anything.
    tag = "4.4-stable"
    editor = work / "huginn/godot" / tag
    editor.mkdir(parents=True)
    (editor / "godot").touch()
    (editor / "huginn-godot.json").write_text(json.dumps({"tag": tag, "bin": "godot"}))
    (work / "huginn_store.py").write_text("raise RuntimeError('loaded a helper from the working directory')")
    subprocess.run(
        [sys.executable, "-I", str(script), "--fetch-newest", "--into", folder],
        cwd=work, env=dict(os.environ, HOME=folder, PYTHONPATH=folder), check=True, timeout=10,
    )
print("The isolated installer found the packaged helper and ignored the working directory.")
