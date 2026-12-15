"""Check the delivered npm lock, fail-closed staging and pinned helper entry points."""
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit

if os.geteuid() == 0:
    sys.exit("Run this test as a regular user.")
repo = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(repo / "apps"), str(repo / "shell")]
import huginn_code as code
from forge_qml import code_languages
from huginn_osupdate import wanted_files

data = json.loads(code.NPM_LOCK_PATH.read_text(encoding="utf-8"))
assert set(data) == set(code.NPM_GROUPS)
assert set().union(*(set(lock["packages"][""]["dependencies"]) for lock in data.values())) == {
    "typescript", "typescript-language-server", "tsx", "vscode-langservers-extracted", "bash-language-server", "yaml-language-server",
}
assert wanted_files(repo)["usr/share/huginn-apps/data/forge-npm-lock.json"] == (code.NPM_LOCK_PATH, 0o644)
for lock in data.values():
    assert lock["lockfileVersion"] == 3
    for name, pkg in lock["packages"].items():
        if name:
            assert pkg["integrity"].startswith("sha512-") and pkg["version"]
            url = urlsplit(pkg["resolved"])
            assert (url.scheme, url.netloc) == ("https", "registry.npmjs.org")


def stub_npm(argv, cwd, **kwargs):
    assert argv == ["npm", "ci", "--ignore-scripts", "--include=optional", "--no-audit", "--no-fund", "--registry", code.NPM_REGISTRY]
    package = json.loads((cwd / "package.json").read_text())
    lock = json.loads((cwd / "package-lock.json").read_text())
    assert package["dependencies"] == lock["packages"][""]["dependencies"]
    assert lock == data[package["name"].removeprefix("sunna-forge-")]
    bins = cwd / "node_modules" / ".bin"
    bins.mkdir(parents=True)
    for name in package["dependencies"]:
        for executable in lock["packages"]["node_modules/" + name]["bin"]:
            (bins / executable).touch()
    return SimpleNamespace(returncode=0)


with TemporaryDirectory() as tmp:
    home = Path(tmp) / "tools"
    changed = Path(tmp) / "changed.json"
    pkg = data["bash"]["packages"]["node_modules/bash-language-server"]
    old = pkg["integrity"]
    pkg["integrity"] = old[:7] + ("A" if old[7] != "A" else "B") + old[8:]
    changed.write_text(code.NPM_LOCK_PATH.read_text(encoding="utf-8").replace(old, pkg["integrity"], 1), encoding="utf-8")
    pkg["integrity"] = old
    with patch.object(code_languages, "NPM_LOCK_PATH", changed):
        try:
            code._install_npm_tools("npm", home, "bash", run=stub_npm)
        except OSError as err:
            assert "couldn't verify" in str(err)
        else:
            raise AssertionError("Forge accepted a changed package fingerprint")
    assert not home.exists()

    def wrong_archive(argv, cwd, **kwargs):
        stub_npm(argv, cwd, **kwargs)
        return SimpleNamespace(returncode=1, stdout="", stderr="EINTEGRITY")

    try:
        code._install_npm_tools("npm", home, "bash", run=wrong_archive)
    except OSError as err:
        assert "EINTEGRITY" in str(err)
    else:
        raise AssertionError("Forge accepted a failed npm integrity check")
    assert not list((home / code.NPM_LOCK_DIR).iterdir())
    for key in code.NPM_GROUPS:
        code._install_npm_tools("npm", home, key, run=stub_npm)
        dest = home / code.NPM_LOCK_DIR / key
        assert (dest / "package-lock.json").is_file()
        assert {exe.name for exe in (dest / "bin").iterdir()} == {
            exe for name in data[key]["packages"][""]["dependencies"]
            for exe in data[key]["packages"]["node_modules/" + name]["bin"]
        }
assert code.run_command(None, "/tmp/example.ts", "TypeScript") == "tsx /tmp/example.ts"
print("Forge npm locks are shipped, verified, and installed with scripts disabled.")
