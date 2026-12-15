"""Check real Git commands through both the synchronous and loop-delivered APIs."""
import subprocess
import threading
from types import SimpleNamespace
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

root = Path(home.name) / "project"
root.mkdir()
w._root, w._roots = root, [root]
os.environ.update(GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL="test@example.invalid",
                  GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL="test@example.invalid")
owner = threading.get_ident()


def threaded(operation, *args):
    results = []

    def delivered(result):
        assert threading.get_ident() == owner
        results.append(result)

    w.git_async(operation, *args, callback=delivered)
    assert not results
    assert loop.run_until(lambda: bool(results), 10)
    assert not isinstance(results[0], Exception), results[0]
    return results[0]


w.initRepo()
assert w._git
file = root / "hello"
file.write_text("one\n")
assert w.commitAll("first") == ""
file.write_text("two\n")
assert threaded("diff", "hello", False) == w.diff("hello", False)
assert threaded("stage", "hello") == ""
assert w._changes[0]["staged"]
assert threaded("commit", "second") == ""
file.write_text("three\n")
assert threaded("commitAll", "third") == ""
assert not w._changes
assert threaded("branches") == w.branches()
history = w.history("hello")
assert len(history) == 3 and threaded("history", "hello") == history
sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
assert threaded("commitInfo", sha) == w.commitInfo(sha)
assert threaded("commitRows", sha, "hello") == w.commitRows(sha, "hello")
w._docs = [SimpleNamespace(path=str(file), text=file.read_text(), dirty=False, binary=False, wide=False, encoding="utf-8")]
assert threaded("blame", 0) == w.blame(0)
assert w.blame(0)[0]["author"] == "Test"
w._docs.clear()
assert threaded("newBranch", "work") == ""
assert w._branch == "work"
print("Git status, diff, staging, commits, history and branches passed on both paths.")
