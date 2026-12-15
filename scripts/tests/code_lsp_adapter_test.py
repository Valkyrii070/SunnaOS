"""The Qt language client keeps its signals and releases its helper with the window."""
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
from PySide6.QtCore import QCoreApplication, QEvent, QObject
from forge_qml.code_client import LspClient

app = QCoreApplication([])
meta = LspClient.staticMetaObject
methods = Counter(meta.method(i).methodType().name for i in range(meta.methodOffset(), meta.methodCount()))
assert methods == {"Signal": 5} and meta.propertyCount() == meta.propertyOffset()
assert {bytes(meta.method(i).name()) for i in range(meta.methodOffset(), meta.methodCount())} == {
    b"ready", b"failed", b"stopped", b"diagnostics", b"applyEdit",
}

with tempfile.TemporaryDirectory() as folder:
    owner = QObject()
    client = LspClient([sys.executable, "-c", "import signal; signal.pause()"], Path(folder), "python", owner)
    proc = client.proc
    assert proc.processId()
    owner.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert proc.returncode is not None and not proc.processId()
print("LspClient retains its five signals and releases the helper when its owner closes.")
