"""Image install, update and rollback of Forge packages on a disposable system."""
import io
import os
import sys
import tarfile
import tempfile
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
import huginn_osupdate as up


def refused(fn, *args):
    try:
        fn(*args)
    except up.Problem:
        return
    raise AssertionError("An unsafe package path was accepted")


with tempfile.TemporaryDirectory() as folder:
    temp = Path(folder)
    kit, root, keep = temp / "kit", temp / "system", temp / "backup"
    for rel in up.NEEDED:
        path = kit / rel
        if path.suffix or path.name == "huginn-session":
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{}")
        else:
            path.mkdir(parents=True, exist_ok=True)
    apps = kit / "apps"
    target = root / up.APP_DIR
    module = "forge_core/sub/x.py"
    for package in ("forge_core", "forge_qml", "forge_gtk", "other"):
        (apps / package / "sub").mkdir(parents=True)
        (apps / package / "sub/x.py").write_text("value = 1")
    (apps / "forge_core/__pycache__").mkdir()
    (apps / "forge_core/__pycache__/skip.py").write_text("invalid syntax")
    (apps / "forge_gtk/sub/data.txt").write_text("not shipped")
    (apps / "forge_qml/link.py").symlink_to(apps / module)
    (apps / "forge_core/link").symlink_to(apps / "other")
    assert not up.check_kit(kit)
    (apps / module).write_text("invalid syntax")
    assert "apps/" + module in up.check_kit(kit)[0]
    (apps / module).write_text("value = 1")
    up.install_forge(kit, root)
    expected = {module, "forge_qml/sub/x.py", "forge_gtk/sub/x.py"}
    assert {str(f.relative_to(target)) for f in target.rglob("*") if f.is_file()} == expected
    for rel in expected:
        assert (target / rel).stat().st_mode & 0o777 == 0o755
        assert up.wanted_files(kit)[f"{up.APP_DIR}/{rel}"] == (apps / rel, 0o755)

    (apps / module).write_text("value = 2")
    (apps / "forge_gtk/sub/x.py").unlink()
    (target / "forge_core/sub/.x.py.huginn-part").symlink_to(temp / "outside")
    up.apply_plan(up.plan(kit, root), root, keep)
    assert (target / module).read_text() == "value = 2"
    assert not (temp / "outside").exists()
    assert not (target / "forge_gtk/sub/x.py").exists()
    up.undo(root, keep)
    assert (target / module).read_text() == "value = 1"
    assert (target / "forge_gtk/sub/x.py").is_file()

    plan = up.plan(kit, root)
    (target / "forge_core/sub").rename(temp / "outside")
    (target / "forge_core/sub").symlink_to(temp / "outside")
    refused(up.plan, kit, root)
    refused(up.apply_plan, plan, root, keep)
    refused(up.install_forge, kit, root)
    assert (temp / "outside/x.py").read_text() == "value = 1"

    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as tar:
        tar.addfile(tarfile.TarInfo("repo/apps/forge_core/../../escape.py"))
    up.unpack(archive.getvalue(), temp / "unpacked")
    assert not (temp / "unpacked/escape.py").exists()
    refused(up._checked_path, root, f"{up.APP_DIR}/forge_core/../../escape.py")
print("Forge image layout, compilation, updates, removals, rollback and link checks passed.")
