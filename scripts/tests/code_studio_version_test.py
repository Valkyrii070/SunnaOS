"""The checklist and Run agree even when the default is older."""
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
import huginn_code_studio as studio
import huginn_godot as godot

versions = [dict(id=name, name=name, bin="/opt/godot-" + name, major=4, minor=minor, edition="standard", stable=True)
            for minor, name in [(7, "4.7.2"), (8, "4.8")]]
with tempfile.TemporaryDirectory() as folder, patch.object(godot, "installed", return_value=versions), \
        patch.object(godot, "load_config", return_value={"default": "4.7.2"}), patch.object(studio.hb, "load_config", return_value={}):
    root = Path(folder)
    (root / "project.godot").write_text('config_version=5\n[application]\nconfig/features=PackedStringArray("4.8")\n')
    assert studio.godot_found()["version"] == "4.7.2"
    found = studio.godot_found(root)
    assert found["version"] == "4.8" and found["cmd"] == studio.hb.godot_command(root), found
print("The 4.8 project overrides the 4.7.2 default in the checklist.")
