"""Files handles the disk service off the event loop and reports completion on it."""
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication

sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
from huginn_app import Files

app = QCoreApplication(sys.argv[:1])
gui = threading.get_ident()
release = threading.Event()
device = "/dev/test"


def command(args, timeout, feed):
    assert threading.get_ident() != gui
    assert args[:4] == ["udisksctl", "unlock", "-b", device]
    assert "test password" not in args and feed == "test password"
    assert timeout == 60 and release.wait(3)
    return 1, "bad passphrase"


with tempfile.TemporaryDirectory() as tmp:
    backend = Files(Path(tmp), persist=False)
    backend._drives = [dict(dev=device, mounted=False, locked=True, lock="", bitlocker=False, internal=False)]
    results = []
    if hasattr(backend, "unlockFinished"):
        backend.unlockFinished.connect(lambda dev, error: results.append((threading.get_ident(), dev, error)))
    with patch.object(backend, "_sh", command), patch.object(backend, "_read_drives", return_value=(backend._drives, [])):
        assert getattr(backend, "startUnlock", backend.unlock)(device, "test password") == ""
        assert backend.unlocking and not results
        release.set()
        end = time.monotonic() + 5
        while backend.unlocking and time.monotonic() < end:
            app.processEvents()
            time.sleep(.01)
    assert not backend.unlocking and results == [(gui, device, "That password didn't open it.")]
print("Files background unlock passed")
