"""Pinned C# language tool installation with a stub package manager and fixture bytes."""
import base64
import hashlib
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

if os.geteuid() == 0:
    sys.exit("Run this test as a regular user.")
repo = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(repo / "apps"), str(repo / "shell")]
import huginn_code as code
from forge_qml import code_languages

fixture = b"fake NuGet archive"
digest = base64.b64encode(hashlib.sha512(fixture).digest()).decode("ascii")


def dotnet(argv, cwd, env, **kwargs):
    assert argv[:4] == ["dotnet", "tool", "install", "csharp-ls"]
    assert argv[argv.index("--version") + 1] == code.CSHARP_LS_VERSION
    assert "--no-cache" in argv and Path(env["NUGET_PACKAGES"]).parent == cwd.parent
    config = Path(argv[argv.index("--configfile") + 1])
    assert "<clear/>" in config.read_text()
    assert list((cwd.parent / "feed").glob("*.nupkg"))[0].read_bytes() == fixture
    (cwd / "csharp-ls").touch()
    return SimpleNamespace(returncode=0)


with TemporaryDirectory() as tmp:
    home = Path(tmp)
    with patch.object(code_languages, "CSHARP_LS_SHA512", digest):
        try:
            code._install_csharp_ls("dotnet", home, run=dotnet, fetch=lambda: b"wrong fixture")
        except OSError as err:
            assert "couldn't be verified" in str(err)
        else:
            raise AssertionError("A package with the wrong digest was accepted")
        assert not (home / code.CSHARP_DIR).exists()
        code._install_csharp_ls("dotnet", home, run=dotnet, fetch=lambda: fixture)
    record = json.loads((home / code.CSHARP_DIR / "installed.json").read_text())
    assert record["csharp-ls"]["sha512"] == digest
print("Pinned Forge C# tool installation passes.")
