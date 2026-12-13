"""Dock moves refuse collisions, including a destination created during the move."""
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "shell"))
from huginn_stacks import move_without_replace


def refuses(source, target):
    try:
        move_without_replace(source, target)
    except FileExistsError:
        assert source.read_text() == "incoming"
    else:
        raise AssertionError("move accepted a clash")


if os.geteuid() == 0:
    raise SystemExit("Run as an ordinary user")

with TemporaryDirectory() as tmp:
    root = Path(tmp)
    source = root / "report.txt"
    source.write_text("incoming")
    folder = root / "destination"
    folder.mkdir()
    target = folder / source.name
    existing = folder / "Report.TXT"
    existing.write_text("existing")
    refuses(source, target)
    assert existing.read_text() == "existing"
    existing.unlink()

    def late_entry(_folder):
        target.symlink_to(folder / "missing")
        return iter(())

    with patch.object(Path, "iterdir", late_entry):
        refuses(source, target)
    assert target.is_symlink()
    target.unlink()
    move_without_replace(source, target)
    assert target.read_text() == "incoming"
    assert not source.exists()

print("3 of 3 stack move checks passed")
