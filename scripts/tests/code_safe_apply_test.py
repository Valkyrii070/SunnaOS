"""Forge keeps files created or changed on disk while it is applying a change."""

from contextlib import contextmanager
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch


assert os.geteuid() != 0
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))

with TemporaryDirectory() as tmp:
    os.environ.update(HOME=tmp, XDG_DATA_HOME=tmp, XDG_CONFIG_HOME=tmp, XDG_CACHE_HOME=tmp)
    from PySide6.QtCore import QObject
    import huginn_budgets as budgets
    import huginn_code_ai as ai
    import huginn_store as store

    root = Path(tmp)
    target = root / "new.py"

    class Host(QObject):
        def openFile(self, path, focus):
            assert path == str(target) and not focus

    host = Host()
    project = ai.ProjectAI(host)
    project._props = [{"state": "waiting", "abs": target, "rel": target.name, "isNew": True,
                       "blocks": [("", "print('suggestion')")]}]
    real_link = os.link

    def late_create(source, destination):
        Path(destination).write_text("created by another editor", encoding="utf-8")
        return real_link(source, destination)

    with patch.object(os, "link", side_effect=late_create):
        assert "is there now" in project.apply(0)
    assert target.read_text(encoding="utf-8") == "created by another editor"
    target.unlink()
    assert project.apply(0) == ""
    assert "suggestion" in target.read_text(encoding="utf-8")

    config = root / budgets.FILE
    original = b"# existing settings\r\n"
    config.write_bytes(original)
    config.chmod(0o640)
    real_stage = store.staged_write
    external = b"# changed in another editor\n"

    @contextmanager
    def changed_before_save(path, **options):
        with real_stage(path, **options) as staged:
            path.write_bytes(external)
            yield staged

    with patch.object(store, "staged_write", changed_before_save):
        try:
            budgets.add(root, "res://level.tscn")
        except OSError as err:
            assert "changed on disk" in str(err)
        else:
            raise AssertionError("A newer budget file was overwritten")
    assert config.read_bytes() == external
    config.write_bytes(original)
    budgets.add(root, 'res://level".tscn')
    assert config.read_bytes().startswith(original + b"\r\n")
    assert budgets.read(root)[0]["scene"] == 'res://level".tscn'
    assert config.stat().st_mode & 0o777 == 0o640
    config.unlink()
    with patch.object(os, "link", side_effect=late_create):
        try:
            budgets.add(root, "res://level.tscn")
        except FileExistsError:
            pass
        else:
            raise AssertionError("A newly created budget file was overwritten")
    assert config.read_text(encoding="utf-8") == "created by another editor"
    print("Forge preserves files created at AI Apply and protects newer frame budgets")
