"""Folder operations, unsaved tabs and replacement work on a HeadlessLoop."""
import subprocess
import threading
import os
import sys
import tempfile
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
apps = Path(sys.argv[1]).resolve() / "apps"
sys.path.insert(0, str(apps))
for name in ("PySide6", "shiboken6", "gi", "huginn_app", "forge_qml"):
    sys.modules[name] = None
home = tempfile.TemporaryDirectory()
os.environ.update(HOME=home.name, XDG_DATA_HOME=home.name, XDG_CONFIG_HOME=home.name)
from forge_core.loop_headless import HeadlessLoop
from forge_core.workspace import Workspace

loop = HeadlessLoop()
w = Workspace(loop)

from forge_core.file_content import FileContent
from forge_core.search_files import list_files, list_files_async, search_files, search_files_async

owner = threading.get_ident()
root = Path(home.name) / "first"
other = Path(home.name) / "second"
root.mkdir()
other.mkdir()
subprocess.run(["git", "init", "-q", str(root)], check=True)
(root / "source.txt").write_bytes(b"old\r\n")
(other / "note.txt").write_text("disk\n")
w.openFolder(str(root))
assert w._root == root and w._git
assert w.addFolder(str(other)) == ""
assert w.saveWorkspace(str(root.parent / "both.code-workspace")) == ""
assert len(w._get_folders()) == 2
assert w.create("", "../outside", False)
assert w.create("", "sub", True) == ""
assert w.rename(str(root / "sub"), "moved") == ""
assert (root / "moved").is_dir()


def result_of(start):
    results = []

    def done(value):
        assert threading.get_ident() == owner
        results.append(value)

    start(done)
    assert not results and loop.run_until(lambda: bool(results), 10)
    assert not isinstance(results[0], Exception), results[0]
    return results[0]


assert result_of(lambda done: list_files_async(loop, root, done)) == list_files(root)
assert result_of(lambda done: search_files_async(loop, root, "old", True, False, False, done)) == search_files(root, "old", True, False, False)
assert result_of(lambda done: w.quickOpen_async("txt", done)) == w.quickOpen("txt")
tab = FileContent(str(other / "note.txt"))
tab.load()
tab.text = "old unsaved\n"
w._docs.append(tab)
w.search("old", True, False, False)
assert loop.run_until(lambda: not w._searching, 10)
assert {hit["path"] for hit in w._results} == {"first/source.txt", "second/note.txt"}
preview, reports = [], []
w.replaceReady.connect(preview.append)
w.replaceDone.connect(reports.append)
assert w.replacePreview("old", "new", True, False, False) == ""
assert loop.run_until(lambda: bool(preview), 10) and preview[0]["files"] == 2
assert (root / "source.txt").read_bytes() == b"old\r\n"
assert w.replaceAll() == ""
assert loop.run_until(lambda: bool(reports) and not w._searching, 10)
assert (root / "source.txt").read_bytes() == b"new\r\n"
assert tab.text == "new unsaved\n" and (other / "note.txt").read_text() == "disk\n"
trashed = []
w._trash = lambda path: trashed.append((path, threading.get_ident()))
assert w.remove(tab.path) and not trashed
assert w.remove(str(root / "moved")) == ""
assert trashed[-1][1] == owner
assert result_of(lambda done: w.remove_async(str(root / "source.txt"), done)) == ""
assert trashed[-1][1] != owner
tab.text = tab.saved
w.closeFolder()
assert w._root is None
assert result_of(lambda done: w.openFolder_async(str(root.parent / "both.code-workspace"), done)) is None
assert w._roots == [root, other] and w._git
assert result_of(lambda done: w.set_active_async(other, done)) is None
assert w._root == other and not w._git
assert result_of(lambda done: w.removeFolder_async(str(other), done)) == ""
assert w._root == root and w._git
assert result_of(lambda done: w.addFolder_async(str(other), done)) == ""
assert w._roots == [root, other]
print("Multi-folder search, unsaved edits, Replace All, trash and workspace restore passed.")
