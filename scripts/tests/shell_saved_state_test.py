"""Shell settings keep the existing JSON format and set unreadable data aside."""
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtGui import QGuiApplication

root = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(root / "shell"), str(root / "apps")]

if os.geteuid() == 0:
    raise SystemExit("Run as an ordinary user")

with TemporaryDirectory() as tmp:
    os.environ.update(HOME=tmp, XDG_CONFIG_HOME=tmp, XDG_STATE_HOME=tmp)
    from huginn_shell import Apps, DOCK, RECENT
    from huginn_stacks import CONFIG as STACKS, Stacks
    from huginn_system import System
    from huginn_today import CONFIG as TODAY, Today

    app = QGuiApplication([])
    for path in (RECENT, DOCK, STACKS, TODAY):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("broken")

    apps = Apps(True)
    apps._demo = False
    apps._recent = apps._read_recent()
    apps.used("Files")
    assert apps._recent_save.settle() and json.loads(RECENT.read_text()) == ["Files"]

    apps.setPinned("Writer", True)
    assert apps._dock_save.settle() and "Writer" in json.loads(DOCK.read_text())["pinned"]

    stacks = Stacks(False)
    today = Today(False)
    stacks.setOption("sort", "kind")
    today.setClocks(["Tokyo"])
    assert stacks._later.settle() and json.loads(STACKS.read_text())["sort"] == "kind"
    assert today._later.settle() and json.loads(TODAY.read_text())["clocks"] == ["Tokyo"]

    system = System(True)
    system._demo = False
    layouts = system._sets_file()
    layouts.write_text("broken")
    assert system._read_sets() == []
    kept = [{"name": "Working", "windows": []}]
    layouts.write_text(json.dumps([{"name": "Old", "windows": []}, *kept]))
    system.removeWindowSet("Old")
    assert system._sets_save.settle() and json.loads(layouts.read_text()) == kept

    for path in (RECENT, DOCK, STACKS, TODAY, layouts):
        copies = list(path.parent.glob(path.name + ".damaged-*"))
        assert len(copies) == 1 and copies[0].read_text() == "broken", path

print("5 of 5 shell state checks passed")
