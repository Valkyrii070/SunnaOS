"""Project and media targets take their normal Clips routes, including a second window."""
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtGui import QGuiApplication

assert os.geteuid() != 0
root = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(root / "apps"), str(root / "shell")]

with TemporaryDirectory() as temp:
    home = Path(temp)
    with patch.dict(os.environ, {"HOME": temp, "XDG_DATA_HOME": str(home / "data"),
                                 "XDG_CACHE_HOME": str(home / "cache"), "XDG_CONFIG_HOME": str(home / "config")}):
        import huginn_clips as clips

        qt = QGuiApplication([])
        projects = clips.projects_root()
        assert home in projects.parents
        projects.mkdir(parents=True)

        def project(name):
            folder = projects / (name + ".clips")
            folder.mkdir()
            (folder / "project.json").write_text(json.dumps(clips.new_project(name)))
            return folder

        first, second = project("Still editing"), project("Today's ☀ film")
        with (patch.object(clips, "melt_has", return_value=False),
              patch.object(clips.Clips, "_show_frame"),
              patch.object(clips.Clips, "importFiles") as imported):
            original = clips.Clips(target=first)
            qt.processEvents()
            assert original.projectPath == str(first)
            original._root["bins"].append("Pending work")
            original._save_soon.start(60000)
            original_bytes = (first / "project.json").read_bytes()

            other = clips.Clips(target=second)
            qt.processEvents()
            assert other.projectPath == str(second)
            same = clips.Clips(target=first)
            qt.processEvents()
            assert same.projectPath == str(first) and same._opened_elsewhere
            same.addBin("Second window")
            assert (first / "project.json").read_bytes() == original_bytes
            assert same.projectPath != str(first)
            original._flush()
            assert "Pending work" in json.loads((first / "project.json").read_bytes())["bins"]
            assert "Second window" not in json.loads((first / "project.json").read_bytes())["bins"]
            imported.assert_not_called()

            media = home / "--footage $(odd).mp4"
            media.touch()
            media_window = clips.Clips(target=media)
            qt.processEvents()
            imported.assert_called_once_with([str(media)])

            link = projects / "Linked.clips"
            link.symlink_to(first, target_is_directory=True)
            empty = projects / "Empty.clips"
            empty.mkdir()
            damaged = project("Damaged")
            (damaged / "project.json").write_text("{")
            linked_manifest = project("Linked manifest")
            (linked_manifest / "project.json").unlink()
            (linked_manifest / "project.json").symlink_to(first / "project.json")
            fifo = project("Pipe")
            (fifo / "project.json").unlink()
            os.mkfifo(fifo / "project.json")
            windows = [original, other, same, media_window]
            for target in (link, empty, damaged, linked_manifest, fifo, projects / "Disappeared.clips"):
                window = clips.Clips(target=target)
                windows.append(window)
                messages = []
                window.said.connect(lambda message, warning: messages.append(message) if warning else None)
                qt.processEvents()
                assert window.projectPath != str(target)
                assert any(m.startswith(("Couldn't find a project folder", "Couldn't read the project")) for m in messages), messages
            imported.assert_called_once()
            assert (damaged / "project.json").read_text() == "{"
            for window in windows:
                window._release_lock()

print("Clips launch passed for project, media, hostile and missing targets, and concurrent edits.")
