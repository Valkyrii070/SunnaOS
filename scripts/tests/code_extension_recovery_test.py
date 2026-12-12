"""Extension updates and on/off settings recover without using real extensions."""

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch


assert os.geteuid() != 0
apps = Path(sys.argv[1]).resolve() / "apps"
sys.path.insert(0, str(apps))

with TemporaryDirectory() as tmp:
    os.environ.update(HOME=tmp, XDG_DATA_HOME=tmp, XDG_CONFIG_HOME=tmp, XDG_CACHE_HOME=tmp)
    from PySide6.QtGui import QGuiApplication
    import huginn_code as code
    import huginn_extensions as extensions
    import huginn_store as store

    app = QGuiApplication([])
    root = Path(tmp)
    installed = root / "extensions"
    package = root / "package"
    package.mkdir()
    manifest = {"publisher": "example", "name": "test", "version": "1",
                "contributes": {"languages": [{"id": "test", "extensions": [".test"]}]}}
    (package / "package.json").write_text(json.dumps(manifest), encoding="utf-8")
    extensions.install(package, installed)
    ident = "example.test"
    old = installed / ident / "package.json"
    original = old.read_bytes()
    manifest["version"] = "2"
    (package / "package.json").write_text(json.dumps(manifest), encoding="utf-8")
    replace = os.replace

    def fail_update(source, destination):
        if destination == installed / ident:
            raise OSError("injected failure on second rename")
        return replace(source, destination)

    with patch.object(os, "replace", side_effect=fail_update):
        try:
            extensions.install(package, installed)
        except ValueError as err:
            assert "second rename" in str(err)
        else:
            raise AssertionError("A failed update was reported as installed")
    assert old.read_bytes() == original

    crashed = """
import os, sys
from pathlib import Path
import huginn_extensions as ext
package, folder = map(Path, sys.argv[1:])
real = os.replace
def replace(source, dest):
    if dest == folder / 'example.test':
        os._exit(77)
    return real(source, dest)
os.replace = replace
ext.install(package, folder)
"""
    run = subprocess.run([sys.executable, "-c", crashed, str(package), str(installed)],
                         env=dict(os.environ, PYTHONPATH=str(apps)), check=False)
    assert run.returncode == 77 and not old.exists()
    with patch.object(extensions, "DIR", installed):
        window = code.Code()
        assert old.read_bytes() == original
        assert window.extensions[0]["version"] == "1"
    assert extensions.install(package, installed)["version"] == "2"

    extensions.set_on(ident, False, installed)
    off = installed / "off.json"
    original_off = off.read_bytes()
    with patch.object(os, "replace", side_effect=OSError("disk error")):
        try:
            extensions.set_on(ident, True, installed)
        except OSError:
            pass
        else:
            raise AssertionError("A failed state save was reported as successful")
    assert off.read_bytes() == original_off

    corrupt = b'["example.test",'
    off.write_bytes(corrupt)
    with patch.object(extensions, "DIR", installed):
        window = code.Code()
        assert not window.extensions[0]["on"]
        assert "kept as" in window.extensionProblem
    kept, = installed.glob("off.json.damaged-*")
    assert kept.read_bytes() == corrupt
    assert not extensions.installed(installed, errors=[])[0]["on"]
    extensions.set_on(ident, True, installed)
    assert extensions.installed(installed)[0]["on"] and kept.read_bytes() == corrupt

    manifest["name"] = "disabled"
    (package / "package.json").write_text(json.dumps(manifest), encoding="utf-8")
    extensions.install(package, installed)
    extensions.set_on("example.disabled", False, installed)
    holder = """
import sys, time
from huginn_store import locked
with locked(sys.argv[1]):
    print("locked", flush=True)
    if sys.argv[2] == "brief":
        time.sleep(0.25)
    else:
        sys.stdin.read(1)
"""
    for hold in ("brief", "long"):
        with subprocess.Popen([sys.executable, "-c", holder, str(off), hold], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              env=dict(os.environ, PYTHONPATH=str(apps)), text=True) as process:
            assert process.stdout.readline().strip() == "locked"
            errors = []
            rows = extensions.installed(installed, errors=errors)
            assert {row["id"]: row["on"] for row in rows} == {ident: True, "example.disabled": False}
            assert not errors

    real_lock = store.locked

    def busy_installer(path, wait):
        if path == installed / "extensions":
            assert wait == 5
            raise store.Busy("an installer is still working")
        return real_lock(path, wait)

    with patch.object(store, "locked", side_effect=busy_installer), patch.object(extensions, "DIR", installed):
        window = code.Code()
        assert not window.extensionProblem
        assert {row["id"]: row["on"] for row in window.extensions} == {ident: True, "example.disabled": False}

    discard = installed / (".discard-" + "a" * 32)
    discard.mkdir()
    (discard / "old").write_text("discarded", encoding="utf-8")
    unrelated = installed / ".discard-other"
    unrelated.mkdir()
    linked = installed / (".discard-" + "b" * 32)
    linked.symlink_to(unrelated, target_is_directory=True)
    extensions.recover(installed)
    assert not discard.exists() and unrelated.is_dir() and linked.is_symlink()
    print("Forge restores failed or interrupted extension updates and keeps damaged settings")
