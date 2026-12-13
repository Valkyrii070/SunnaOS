"""Archives leaves the event loop free while unpacking and delivers the result on it."""
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication

sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
from huginn_app import Archives

app = QCoreApplication(sys.argv[:1])
gui = threading.get_ident()
release = threading.Event()
with tempfile.TemporaryDirectory() as tmp:
    source = Path(tmp) / "example.zip"
    with zipfile.ZipFile(source, "w") as z:
        z.writestr("hello.txt", "hello")
    archive = Archives(source)
    original = getattr(archive, "_unpack", None)

    def slow(*args):
        assert threading.get_ident() != gui
        assert release.wait(3)
        return original(*args)

    results = []
    archive.changed.connect(lambda: results.append((threading.get_ident(), archive.lastFolder)))
    with patch.object(archive, "_unpack", slow, create=True):
        getattr(archive, "startExtract", archive.extract)("")
        assert archive.extracting and not results
        release.set()
        end = time.monotonic() + 5
        while not results and time.monotonic() < end:
            app.processEvents()
            time.sleep(.01)
    assert not archive.extracting and results == [(gui, str(source.with_suffix("")))]
    assert (source.with_suffix("") / "hello.txt").read_text() == "hello"
print("Archives background extraction passed")
