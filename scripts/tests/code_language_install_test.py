"""Pinned language tool installation with stub package managers and fixture bytes."""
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

assert code.LANG_PACKS["JavaScript"].get("typescript"), "JavaScript still installs floating npm packages"


def npm(argv, cwd, **kwargs):
    assert argv == ["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund", "--registry", code.NPM_REGISTRY]
    lock = json.loads((cwd / "package-lock.json").read_text())
    modules = lock["packages"]
    assert modules[""]["dependencies"] == {"typescript": "5.9.3", "typescript-language-server": "4.4.1"}
    bins = cwd / "node_modules" / ".bin"
    bins.mkdir(parents=True)
    for name, item in modules.items():
        if name:
            assert item["integrity"].startswith("sha512-") and item["resolved"].startswith(code.NPM_REGISTRY + "/")
            for exe in item["bin"]:
                (bins / exe).touch()
    return SimpleNamespace(returncode=0)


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
    code._install_typescript_tools("npm", home, run=npm)
    assert (home / code.TYPESCRIPT_DIR / "package-lock.json").is_file()
    with patch.object(code, "CSHARP_LS_SHA512", digest):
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
print("Pinned Forge language tool installs pass.")
