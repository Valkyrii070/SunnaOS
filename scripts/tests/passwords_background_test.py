"""Password vault work leaves the Qt event loop free and only publishes current results."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import time
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QTimer

if os.geteuid() == 0:
    sys.exit("not as root")

sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
import huginn_more as hm
import huginn_vault as hv

app = QCoreApplication([])
gui = threading.get_ident()


def spin(done):
    until = time.monotonic() + 5
    while not done() and time.monotonic() < until:
        app.processEvents()
        time.sleep(0.005)
    assert done(), "background result did not arrive"


with TemporaryDirectory() as home, patch.object(hm, "DATA_HOME", Path(home)), patch.object(hv, "sharing_on", return_value=False), \
        patch.object(hv, "misses_wait", return_value=0), patch.object(hv, "misses_note") as note:
    vault = hm.Vault(Path(home) / "test.vault")
    spin(lambda: getattr(vault, "_check_token", None) is None)
    started, release = threading.Event(), threading.Event()
    calls, ticks = [], []

    def slow_unlock(file, master):
        calls.append(threading.get_ident())
        started.set()
        if threading.get_ident() != gui:
            assert release.wait(5)
        file._key = b"test"

    with patch.object(hv.VaultFile, "unlock", slow_unlock):
        try:
            vault.unlock("test-only")
            assert vault.locked and getattr(vault, "unlocking", False), "unlock did its work before returning"
            vault.unlock("ignored")
            QTimer.singleShot(0, lambda: ticks.append(threading.get_ident()))
            spin(lambda: started.is_set() and ticks)
            assert ticks == [gui] and len(calls) == 1 and calls[0] != gui
            vault.lock()
        finally:
            release.set()
        spin(lambda: not vault.unlocking)
        assert vault.locked
        vault.unlock("test-only")
        spin(lambda: not vault.unlocking)
        assert not vault.locked

    def slow_refresh(file):
        started.set()
        if threading.get_ident() != gui:
            assert release.wait(5)
        file.entries = [{"id": "new"}]
        file._base = file._snapshot()
        return True

    started.clear()
    release.clear()
    ticks.clear()
    with patch.object(hv.VaultFile, "refresh", slow_refresh):
        try:
            vault.inStep()
            QTimer.singleShot(0, lambda: ticks.append(threading.get_ident()))
            spin(lambda: started.is_set() and ticks)
            assert not vault._file.entries and ticks == [gui]
            vault.lock()
        finally:
            release.set()
        spin(lambda: vault._check_token is None)
        assert vault.locked and not vault._file.entries

        with patch.object(hv.VaultFile, "unlock", slow_unlock):
            vault.unlock("test-only")
            spin(lambda: not vault.unlocking)
        vault.inStep()
        spin(lambda: vault._check_token is None)
        assert vault._file.entries == [{"id": "new"}]
        vault.lock()

    errors = []
    vault.unlockFinished.connect(errors.append)
    vault._file.path.write_text(json.dumps({"format": hv.VAULT_FORMAT, "kdf": {"salt": "", "n": 3, "r": 8, "p": 1}}), encoding="utf-8")
    vault.unlock("test-only")
    spin(lambda: not vault.unlocking)
    assert errors.pop() == "The password file asks for key settings Sunna won't use; it may have been tampered with."

    with patch.object(hv.VaultFile, "unlock", side_effect=hv.WrongPassword("test-only")) as wrong:
        for _ in range(5):
            vault.unlock("test-only")
            spin(lambda: not vault.unlocking)
        assert errors == ["That isn't the master password."] * 5
        assert note.call_args.args == (True,)
        vault.unlock("test-only")
        spin(lambda: not vault.unlocking)
        assert errors[-1].startswith("Too many tries. Wait ")
        assert wrong.call_count == 5 and vault.locked

print("Passwords background work: responsiveness, duplicate unlocks, locking, and retry delay passed")
