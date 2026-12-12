"""Exercise Forge's fallback saves in temporary folders."""

import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch


assert os.geteuid() != 0
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))

with TemporaryDirectory() as tmp:
    os.environ.update(HOME=tmp, XDG_DATA_HOME=tmp, XDG_CONFIG_HOME=tmp, XDG_CACHE_HOME=tmp)
    import huginn_code as code
    import huginn_store as store

    target = Path(tmp) / "source"
    original = b"\xff\x00original"
    target.write_bytes(original)

    def save():
        code.Doc._in_place(None, target, b"edited")

    with patch.object(store, "write_bytes", side_effect=OSError("disk full")):
        try:
            save()
        except OSError as err:
            assert "full backup could not be kept" in str(err)
        else:
            raise AssertionError("Save proceeded without a backup")
    assert target.read_bytes() == original
    assert not list(code.UNSAVED.glob("save-*"))

    real_open = Path.open

    class InterruptedWrite:
        def __enter__(self):
            self.file = real_open(target, "r+b", buffering=0)
            self.failed = False
            return self

        def __exit__(self, *exc):
            self.file.close()

        def __getattr__(self, name):
            return getattr(self.file, name)

        def write(self, data):
            if self.failed:
                return self.file.write(data)
            self.failed = True
            return self.file.write(data[:2])

    def open_target(path, *args, **kwargs):
        if path == target:
            return InterruptedWrite()
        return real_open(path, *args, **kwargs)

    with patch.object(Path, "open", open_target):
        try:
            save()
        except OSError as err:
            assert "original file was restored" in str(err)
            backup = Path(str(err).split("Recovery copy: ", 1)[1].split(" (", 1)[0])
        else:
            raise AssertionError("Partial write was reported as successful")
    assert target.read_bytes() == backup.read_bytes() == original
    assert list(code.UNSAVED.glob("save-*")) == [backup.parent]

    save()
    assert target.read_bytes() == b"edited"
    assert list(code.UNSAVED.glob("save-*")) == [backup.parent]

    protected = Path(tmp) / "read-only-folder"
    protected.mkdir()
    document = protected / "large.txt"
    document.write_bytes(b"old\n" * (3 * 1024 * 1024 // 4))
    doc = code.Doc(str(document))
    doc.load()
    doc.text = doc.text.replace("old", "new")
    protected.chmod(0o500)
    try:
        assert doc.save() == ""
        assert document.read_bytes() == b"new\n" * (3 * 1024 * 1024 // 4)
        assert list(code.UNSAVED.glob("save-*")) == [backup.parent]
    finally:
        protected.chmod(0o700)

    large = b"x" * (code.TEXT_LIMIT + 1)
    target.write_bytes(large)
    try:
        save()
    except OSError as err:
        assert "over 8 MB" in str(err)
    else:
        raise AssertionError("Oversized file was overwritten")
    assert target.read_bytes() == large
    target.unlink()
    try:
        save()
    except OSError as err:
        assert "file is gone" in str(err) and "Save to another location" in str(err)
    else:
        raise AssertionError("A disappeared file was silently recreated")
    print("Forge fallback save preserves a full backup, restores partial writes, and refuses unsafe saves")
