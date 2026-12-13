"""Disks keeps discovery and the last check before erasing off the event loop."""
import sys
import threading
import time
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication

sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
from huginn_more import Disks

app = QCoreApplication(sys.argv[:1])
gui = threading.get_ident()
release = threading.Event()
part = dict(dev="/dev/test1", size=10, fs="ext4", label="", mount="", system=False)
rows = [dict(dev="/dev/test", parts=[part], name="Test drive", detail="", size=10, system=False)]


def read(_self):
    assert threading.get_ident() != gui
    assert release.wait(3)
    return rows


def spin(done):
    end = time.monotonic() + 5
    while not done() and time.monotonic() < end:
        app.processEvents()
        time.sleep(.01)
    assert done()


with patch.object(Disks, "_read", read):
    disks = Disks()
    assert disks.loading and not disks.drives
    events = []
    disks.changed.connect(lambda: events.append(threading.get_ident()))
    release.set()
    spin(lambda: not disks.loading)
    assert disks._rows == rows and events == [gui]
    release.clear()
    rows = []
    disks._skip_tool_check = True
    errors = []
    disks.failed.connect(lambda why: errors.append((threading.get_ident(), why)))
    with patch.object(disks, "_sh", side_effect=AssertionError("must not erase a replacement drive")) as command:
        disks._erase(part["dev"], "ext4", "TEST", True, "")
        assert disks.busy and not errors
        release.set()
        spin(lambda: not disks.busy)
        command.assert_not_called()
    assert len(errors) == 1 and errors[0][0] == gui and "drive changed" in errors[0][1]
print("Disks background discovery and erase recheck passed")
