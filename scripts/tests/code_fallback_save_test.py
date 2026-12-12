"""Exercise a failed Forge fallback write without changing host permissions."""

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

    save()
    assert target.read_bytes() == b"edited"
    large = b"x" * (2 * 1024 * 1024 + 1)
    target.write_bytes(large)
    try:
        save()
    except OSError as err:
        assert "over 2 MB" in str(err)
    else:
        raise AssertionError("Oversized file was overwritten")
    assert target.read_bytes() == large
    print("Forge fallback save preserves a full backup, restores partial writes, and refuses unsafe saves")
