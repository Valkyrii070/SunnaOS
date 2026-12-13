"""Backup reports cached encryption and schedule results on the event loop."""
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication

sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
import huginn_more as more

app = QCoreApplication(sys.argv[:1])
gui = threading.get_ident()
release = threading.Event()


def wait_in_worker():
    assert threading.get_ident() != gui
    assert release.wait(3)


def encrypted(_dest):
    wait_in_worker()
    return False


def command(*_args):
    wait_in_worker()
    return 0, ""


def spin(done):
    end = time.monotonic() + 5
    while not done() and time.monotonic() < end:
        app.processEvents()
        time.sleep(.01)
    assert done()


with tempfile.TemporaryDirectory() as cfg, patch.dict(os.environ, XDG_CONFIG_HOME=cfg), \
        patch.object(more, "backup_config", return_value={"dest": cfg, "schedule": "off"}), \
        patch.object(more, "drive_encrypted", encrypted), patch.object(more.Backup, "_keep"):
    backend = more.Backup()
    assert backend.encrypted == "" and backend.checkingEncryption
    release.set()
    spin(lambda: not backend.checkingEncryption)
    assert backend.encrypted == "no"

    release.clear()
    results = []
    backend.said.connect(lambda note: results.append((threading.get_ident(), note)))
    with patch.object(backend, "_sh", command):
        backend.setSchedule("daily")
        assert backend.settingSchedule and not results
        release.set()
        spin(lambda: not backend.settingSchedule)
    assert results == [(gui, "Backup schedule updated.")]
    assert "OnCalendar=daily" in (Path(cfg) / "systemd/user/huginn-backup.timer").read_text()
print("Backup background encryption and scheduling passed")
