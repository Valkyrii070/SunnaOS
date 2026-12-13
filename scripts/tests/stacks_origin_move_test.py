"""Dock moves across drives keep the download's origin and app when supported."""
import errno
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

if os.geteuid() == 0:
    raise SystemExit("Run as an ordinary user")

sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "shell"))
import huginn_stacks as stacks

with TemporaryDirectory() as tmp:
    root = Path(tmp)
    attrs = {"user.xdg.origin.url": b"https://example.com/photo", "user.huginn.app": b"huginn-mail"}

    def move_readonly(publish_copy, attr_error=None):
        source, target = root / "original", root / "moved"
        source.write_text("download")
        try:
            for name, value in attrs.items():
                os.setxattr(source, name, value)
        except OSError as err:
            if err.errno in (errno.ENOTSUP, errno.ENOSYS):
                raise SystemExit("Filesystem has no user attributes")
            raise
        source.chmod(0o444)
        os.utime(source, (1000000000, 1000000000))

        if attr_error is None:
            publish_copy(source, target)
            assert stacks.origin_of(target) == "example.com"
            assert all(os.getxattr(target, name) == value for name, value in attrs.items())
        else:
            with patch.object(os, "setxattr", side_effect=OSError(attr_error, "attribute unavailable")):
                publish_copy(source, target)
        assert not source.exists() and target.read_text() == "download"
        assert target.stat().st_mode & 0o777 == 0o444 and target.stat().st_mtime == 1000000000
        target.unlink()

    def fallback(source, target):
        with patch.object(stacks, "_rename_noreplace", side_effect=OSError(errno.EINVAL, "unsupported")), \
             patch.object(os, "link", side_effect=OSError(errno.EOPNOTSUPP, "unsupported")):
            stacks.move_without_replace(source, target, copy_fallback=True)

    for publish in (stacks.copy_then_remove, fallback):
        move_readonly(publish)
        for error in (errno.ENOTSUP, errno.EACCES, errno.EPERM, errno.ENOSPC, errno.E2BIG, errno.EINVAL):
            move_readonly(publish, error)

print("14 of 14 stack origin checks passed")
