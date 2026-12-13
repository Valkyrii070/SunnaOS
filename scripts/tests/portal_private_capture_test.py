"""Private capture files and translation history are restricted from the first write."""
import json
import os
import stat
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication, QImage

root = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(root / "apps"), str(root / "shell")]
if os.geteuid() == 0:
    raise SystemExit("Run as an ordinary user")

with TemporaryDirectory() as tmp:
    folder = Path(tmp)
    os.environ.update(HOME=tmp, XDG_RUNTIME_DIR=tmp, XDG_CACHE_HOME=tmp)
    import huginn_portal_ask as portal
    from huginn_extra import Translate
    from huginn_sessiond import busy_screen
    from huginn_system import BUSY_FLAG, System

    def mode(path):
        return stat.S_IMODE(path.stat().st_mode)

    app = QGuiApplication([])
    source, other = portal.capture_file(), portal.capture_file()
    assert source != other and mode(source) == 0o600 and mode(source.parent) == 0o700
    portal.forget_capture(other)
    assert not other.exists()
    with patch.dict(os.environ):
        del os.environ["XDG_RUNTIME_DIR"]
        try:
            portal.capture_file()
        except OSError:
            pass
        else:
            raise AssertionError("Capture used a shared runtime fallback")

    image = QImage(4, 4, QImage.Format_RGB32)
    image.fill(0xff33ffff)
    assert image.save(str(source))
    shot = portal.Shot()
    finished = []
    shot.finished.connect(lambda result, data: finished.append((result, data)))
    with patch.object(portal.Shot, "_grab", return_value=(str(source), "")):
        shot.ask("shot", "test", {})
    assert not source.exists() and finished[0][0] == portal.SUCCESS
    delivered = Path(QUrl(finished[0][1]["uri"].unpack()).toLocalFile())
    assert delivered.is_file() and mode(delivered) == 0o600
    late = portal.capture_file()
    shot._captured(shot._request, str(late), "")
    assert not late.exists()

    native_pictures = folder / "huginn-pictures"
    native_pictures.mkdir(mode=0o700)
    raw = [native_pictures / "left.raw", native_pictures / "right.raw"]
    fmt = QImage.Format_RGB32.value
    for path, pixel in zip(raw, (bytes((255, 0, 0, 255)), bytes((0, 255, 0, 255)))):
        path.write_bytes(f"HUGINNRAW 2 2 8 {fmt}\n".encode() + pixel * 4)
    reply = json.dumps([{"path": str(path), "name": str(x), "x": x, "y": 0, "w": 2, "h": 2, "lw": 2, "lh": 2}
                        for path, x in zip(raw, (0, 2))])

    class CaptureBus:
        def call_sync(self, _service, _path, _iface, method, *_rest):
            return portal.GLib.Variant("(b)", (True,)) if method == "NameHasOwner" else portal.GLib.Variant("(s)", (reply,))

    path, problem = portal.capture(CaptureBus())
    combined = QImage(path)
    assert not problem and (combined.width(), combined.height()) == (4, 2)
    assert combined.pixelColor(0, 0).blue() == combined.pixelColor(3, 0).green() == 255
    assert mode(Path(path)) == 0o600 and not any(p.exists() for p in raw)
    portal.forget_capture(path)

    legacy = portal.capture_file()
    assert image.save(str(legacy))
    reply = str(legacy)
    path, problem = portal.capture(CaptureBus())
    assert not problem and not legacy.exists() and QImage(path).size() == image.size()
    portal.forget_capture(path)

    system = System(True)
    elsewhere = folder / "unrelated"
    elsewhere.write_text("keep this")
    BUSY_FLAG.symlink_to(elsewhere)
    system.setBusyScreen(True)
    assert BUSY_FLAG.read_text() == "1" and mode(BUSY_FLAG) == 0o600 and busy_screen()
    assert not BUSY_FLAG.is_symlink() and elsewhere.read_text() == "keep this"
    system.setBusyScreen(False)
    assert not BUSY_FLAG.exists() and not busy_screen()

    history = folder / "translation.json"
    history.write_text("old")
    history.chmod(0o644)
    Translate._save(SimpleNamespace(_demo=False, _file=history, _keep_history=True, _history=["private"]))
    assert mode(history) == 0o600 and "private" in history.read_text()

print("6 of 6 private file checks passed")
