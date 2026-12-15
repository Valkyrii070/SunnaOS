"""Check the Qt debugger surface and cleanup when its parent window goes away."""
import os
import sys
from collections import Counter
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
from PySide6.QtCore import QCoreApplication, QEvent
from huginn_debug import DapClient, Debugger


def counts(cls):
    meta = cls.staticMetaObject
    kinds = Counter(meta.method(i).methodType().name for i in range(meta.methodOffset(), meta.methodCount()))
    return kinds["Slot"], meta.propertyCount() - meta.propertyOffset(), kinds["Signal"]


assert counts(Debugger) == (24, 21, 5)
assert counts(DapClient) == (0, 0, 2)
app = QCoreApplication([])
helper = [sys.executable, "-c", "import time; time.sleep(60)"]
for build in (False, True):
    debugger = Debugger()
    if build:
        debugger.build_first(helper, ".", "test", lambda: None)
        process = debugger._building
    else:
        debugger.start(helper, {}, "test", ".")
        process = debugger._client.proc
    try:
        assert process.returncode is None
        debugger.deleteLater()
        app.sendPostedEvents(None, QEvent.DeferredDelete)
        assert process.returncode is not None
    finally:
        process.dispose()
print("Qt debugger counts match. Closing the debugger reaps the adapter and pre-launch build.")
