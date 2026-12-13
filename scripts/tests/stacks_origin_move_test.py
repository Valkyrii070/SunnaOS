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
    source, target = root / "original", root / "moved"
    source.write_text("download")
    attrs = {"user.xdg.origin.url": b"https://example.com/photo", "user.huginn.app": b"huginn-mail"}
    try:
        for name, value in attrs.items():
            os.setxattr(source, name, value)
    except OSError as err:
        if err.errno in (errno.ENOTSUP, errno.ENOSYS):
            raise SystemExit("Filesystem has no user attributes")
        raise

    stacks.copy_then_remove(source, target)
    assert stacks.origin_of(target) == "example.com"
    assert all(os.getxattr(target, name) == value for name, value in attrs.items())

    unsupported = OSError(errno.ENOTSUP, "no user attributes")
    with patch.object(os, "setxattr", side_effect=unsupported):
        stacks.copy_then_remove(target, source)
    assert not target.exists() and source.read_text() == "download"

print("2 of 2 stack origin checks passed")
