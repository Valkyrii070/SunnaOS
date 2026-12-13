#!/usr/bin/env python3
"""Forge verifies downloaded helper archives before unpacking or running them."""
import hashlib
import io
import os
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

if os.geteuid() == 0:
    sys.exit("not as root")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
import huginn_debug as hd  # noqa: E402
import huginn_ship as hs  # noqa: E402


def refused(action, message):
    try:
        action()
    except OSError as err:
        assert message in str(err), str(err)
    else:
        raise AssertionError(f"expected refusal mentioning {message}")


buf = io.BytesIO()
with zipfile.ZipFile(buf, "w") as archive:
    archive.writestr("butler", b"fixture")


def tar_with(name):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:gz") as archive:
        member = tarfile.TarInfo(name)
        member.size = len(b"fixture")
        archive.addfile(member, io.BytesIO(b"fixture"))
    return stream.getvalue()


with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, {"HOME": home}), patch("subprocess.Popen") as run:
    for url in ("http://broth.itch.zone/butler", "https://example.invalid/butler"):
        with patch.object(urllib.request, "build_opener") as opener, patch.object(urllib.request, "urlopen") as urlopen:
            refused(lambda: hs._fetch(url), "HTTPS")
            opener.assert_not_called()
            urlopen.assert_not_called()

    with patch.object(urllib.request, "build_opener") as opener, patch.object(hs, "_MAX_DOWNLOAD", 4):
        opener.return_value.open.return_value = io.BytesIO(b"12345")
        refused(lambda: hs._fetch(hs.BUTLER_URL), "too large")
        redirect = opener.call_args.args[0]
        request = urllib.request.Request(hs.BUTLER_URL)
        for url in ("http://broth.itch.zone/butler", "https://example.invalid/butler"):
            refused(lambda: redirect.redirect_request(request, None, 302, "", {}, url), "HTTPS")

    for install, data, executable in (
        (hs.get_butler, buf.getvalue(), "butler"),
        (hs.get_steamcmd, tar_with("steamcmd.sh"), "steamcmd.sh"),
        (hd.get_netcoredbg, tar_with("netcoredbg/netcoredbg"), "netcoredbg"),
    ):
        dest = Path(home) / executable
        fetch = Mock(return_value=data)
        with patch.object(zipfile.ZipFile, "extractall") as unzip, patch.object(tarfile, "open") as untar:
            refused(lambda: install(dest=dest, fetch=fetch, sha256="0" * 64), "couldn't be verified")
            unzip.assert_not_called()
            untar.assert_not_called()
            assert not dest.exists()
            assert not dest.with_name(dest.name + ".part").exists()
        install(dest=dest, fetch=fetch, sha256=hashlib.sha256(data).hexdigest())
        assert (dest / executable).read_bytes() == b"fixture"
        assert os.access(dest / executable, os.X_OK)
    run.assert_not_called()

print("Helper downloads: URL, redirect, size, checksum, install and no-execution checks passed")
