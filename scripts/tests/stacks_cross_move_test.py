"""Cross-drive moves, no-replace fallbacks, and batch notices."""
import errno
import os
import stat
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication

if os.geteuid() == 0:
    raise SystemExit("Run as an ordinary user")

sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "shell"))


def wait_for(app, condition):
    end = time.monotonic() + 5
    while not condition() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    assert condition()


with TemporaryDirectory() as tmp:
    root = Path(tmp)
    os.environ.update(HOME=tmp, XDG_CONFIG_HOME=tmp)
    import huginn_stacks as stacks

    app = QGuiApplication([])
    dock = stacks.Stacks(False)
    notices = []
    dock._notice = lambda title, message: notices.append((title, message))
    dest = root / "dest"
    dest.mkdir()
    source = root / "folder"
    source.mkdir(mode=0o750)
    original = source / "a"
    original.write_text("on another drive")
    original.chmod(0o640)
    os.link(original, source / "hard")
    (source / "soft").symlink_to("a")
    os.utime(original, (1000000000, 1000000000))
    os.utime(source, (1000000000, 1000000000))

    if real_drive := os.environ.get("STACKS_SECOND_DRIVE"):
        with TemporaryDirectory(dir=real_drive) as temp_dest:
            there = Path(temp_dest)
            assert os.stat(there).st_dev != os.stat(root).st_dev
            on_disk = root / "across.txt"
            on_disk.write_text("real device boundary")
            assert dock.moveTo(str(on_disk), str(there))
            wait_for(app, lambda: not on_disk.exists())
            assert (there / on_disk.name).read_text() == "real device boundary"
        print("real cross-drive move passed")

    real_rename = stacks._rename_noreplace

    def cross_device(a, b):
        if a == source:
            raise OSError(errno.EXDEV, "another drive")
        real_rename(a, b)

    with patch.object(stacks, "_rename_noreplace", cross_device):
        assert dock.moveTo(str(source), str(dest))
        wait_for(app, lambda: not dock._moving)
    made = dest / source.name
    assert not source.exists() and made.is_dir()
    assert (made / "a").read_text() == "on another drive" and (made / "soft").is_symlink()
    assert (made / "a").stat().st_ino == (made / "hard").stat().st_ino
    assert (made / "a").stat().st_mtime == made.stat().st_mtime == 1000000000
    assert stat.S_IMODE((made / "a").stat().st_mode) == 0o640 and stat.S_IMODE(made.stat().st_mode) == 0o750
    assert not list(dest.glob(".huginn-move-*"))

    source.mkdir()
    (source / "a").write_text("original")
    failing = root / "empty"
    failing.mkdir()
    with patch.object(stacks.store(), "copy_file", side_effect=OSError(errno.ENOSPC, "disk full")):
        with patch.object(stacks, "_rename_noreplace", cross_device):
            assert dock.moveTo(str(source), str(failing))
            wait_for(app, lambda: not dock._moving)
    assert (source / "a").read_text() == "original" and not list(failing.iterdir())
    assert len(notices) == 1 and "There isn’t enough room" in notices[0][1]

    loose = root / "loose"
    loose.write_text("kept")
    unsupported = OSError(errno.EINVAL, "rename flag not supported")
    with patch.object(stacks, "_rename_noreplace", side_effect=unsupported):
        assert dock.moveTo(str(loose), str(dest))
        assert dock.moveTo(str(source), str(failing))
    assert not source.exists() and (failing / source.name / "a").read_text() == "original"
    assert not loose.exists() and (dest / loose.name).read_text() == "kept"

    notices.clear()
    urls = []
    for i in range(13):
        path = root / f"match-{i}.txt"
        path.write_text("keep")
        (dest / path.name.upper()).write_text("existing")
        urls.append(QUrl.fromLocalFile(str(path)))
    dock.dropInto(str(dest), urls, False)
    assert len(notices) == 1 and len(notices[0][1].splitlines()) == 11
    assert notices[0][1].endswith("and 3 more")
    assert all(Path(url.toLocalFile()).read_text() == "keep" for url in urls)

print("4 of 4 stack move recovery checks passed")
