"""Pro projects in Search, using isolated copies of the apps' real list formats."""
import json
import os
import sys
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QSettings

assert os.geteuid() != 0
root = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(root / "apps"), str(root / "shell")]

import huginn_projects as projects
from huginn_search import Search


def bundle(path, manifest='{"version": 2}'):
    path.mkdir()
    (path / "project.json").write_text(manifest)
    return path


def wait_for(condition):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        qt.processEvents()
        if condition():
            return
        time.sleep(0.01)
    assert condition()


qt = QCoreApplication([])
with TemporaryDirectory() as temp:
    home = Path(temp)
    data = home / "huginn"
    data.mkdir()
    folders = {app: home / app for app in ("clips", "tempo", "easel", "animate")}
    for folder in folders.values():
        folder.mkdir()
    clip = bundle(folders["clips"] / "Wave.clips")
    tempo = bundle(folders["tempo"] / "Wave.tempo")
    easel = home / "--Wave '☀' $(odd).easel"
    animation = folders["animate"] / "Wave.hanim"
    for path in (easel, animation):
        path.touch()
    forge = home / "Wave code"
    forge.mkdir()
    (data / "easel.json").write_text(json.dumps({"recent": [str(easel), str(easel), str(home / "Wave absent.easel")]}))
    (data / "code.json").write_text(json.dumps({"recent": [str(forge)]}))
    outside = bundle(home / "Wave outside.clips")
    (folders["clips"] / "Wave link.clips").symlink_to(outside, target_is_directory=True)
    (folders["easel"] / "Wave link.easel").symlink_to(easel)
    bundle(folders["tempo"] / "Wave damaged.tempo", "{")
    huge = bundle(folders["clips"] / "Wave huge.clips")
    with (huge / "project.json").open("wb") as stream:
        stream.truncate(projects.MAX_MANIFEST_BYTES + 1)
    linked_manifest = bundle(folders["clips"] / "Wave linked manifest.clips")
    (linked_manifest / "project.json").unlink()
    (linked_manifest / "project.json").symlink_to(outside / "project.json")
    with patch.dict(os.environ, {"XDG_DATA_HOME": temp, "XDG_CONFIG_HOME": temp}), patch.object(projects, "_folders", return_value=folders):
        settings = QSettings("Huginn", "Animate")
        extra_animation = home / "Wave elsewhere.hanim"
        extra_animation.touch()
        settings.setValue("recent", [str(extra_animation)])
        settings.sync()
        rows = projects.find("wave")
        assert {r["path"] for r in rows} == {str(p) for p in (clip, tempo, easel, animation, extra_animation, forge)}, rows
        assert [r["path"] for r in projects.find("wave forge")] == [str(forge)]
        assert projects.launch_args("easel", str(easel)) == ["/usr/share/huginn-apps/huginn_app.py", "easel", str(easel)]
        assert not projects.launch_args("clips", str(outside))
        assert not projects.launch_args("unknown", str(easel))
        assert not projects.launch_args("easel", str(home / "somewhere" / ".." / easel.name))

        with patch("huginn_search.FileIndex.build"):
            search = Search(SimpleNamespace(), None, False)
        gate = threading.Event()
        started = threading.Event()
        original_find = projects.find

        def find(query):
            assert threading.current_thread() is not threading.main_thread()
            if query == "old":
                started.set()
                assert gate.wait(5)
                return rows
            return original_find(query)

        with patch.object(search._index, "find", return_value=[]), patch.object(projects, "find", side_effect=find):
            search.find("old")
            wait_for(started.is_set)
            search.find("forge")
            gate.set()
            wait_for(lambda: bool(search.projects))
            assert [row["path"] for row in search.projects] == [str(forge)]

        with patch("huginn_search.QProcess") as process:
            search.openProject("easel", str(easel))  # only current project results are actionable
            search.openProject("code", str(forge))
            wait_for(lambda: process.startDetached.called)
            process.startDetached.assert_called_once_with("python3", ["/usr/share/huginn-apps/huginn_app.py", "code", str(forge)])

        (data / "code.json").write_text('{"recent":')
        assert not projects.find("forge")
        with (data / "easel.json").open("wb") as stream:
            stream.truncate(projects.MAX_STATE_BYTES + 1)
        assert not projects.find("easel")
        (home / "kdeglobals").write_text("[RecentDocuments]\nUseRecent=false\n")
        assert not projects.find("wave")
        assert not projects.launch_args("clips", str(clip))

    # Videos, Music and Pictures kept on another disk, with a link where they belong
    disk, linked = home / "disk", home / "linked"
    for where in ("Clips/Projects", "Tempo"):
        (disk / where).mkdir(parents=True)
    far = bundle(disk / "Clips" / "Projects" / "Faraway.clips")
    (disk / "Faraway.easel").touch()
    linked.symlink_to(disk, target_is_directory=True)
    paths = SimpleNamespace(StandardLocation=projects.QStandardPaths.StandardLocation, writableLocation=lambda _kind: str(linked))
    with patch.dict(os.environ, {"XDG_DATA_HOME": str(home / "none"), "XDG_CONFIG_HOME": str(home / "none")}), patch.object(projects, "QStandardPaths", paths):
        assert {row["path"] for row in projects.find("faraway")} == {str(far), str(disk / "Faraway.easel")}, projects.find("faraway")
        assert projects.launch_args("clips", str(linked / "Clips" / "Projects" / "Faraway.clips"))

print("Search projects passed for all five apps, hostile paths and lists, privacy, and background lookup.")
