"""The headless test queue reports results, launch errors and cancellation."""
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

root = Path(home.name)
w._root = root
w.discoverTests()
assert not w._tests_view()
w._found_tests([{"id": "unit", "kind": "python", "file": "test.py", "line": 2}])
opened = []
w.fileRequested.connect(lambda *args: opened.append(args))
w.openTest("unit")
assert opened[0][0] == str(root / "test.py")


def run(argv):
    def results(code, text):
        return {"unit": {"status": "passed"}} if not code and "sample" in text else {}

    def queue(chosen, tmp):
        return [{"targets": chosen, "argv": argv, "read": results}]

    w._test_runs = queue
    w.runTestRequested.emit(["unit"])


run([sys.executable, "-c", "import sys; print('sample', file=sys.stderr)"])
assert loop.run_until(lambda: not w._test_busy, 5)
assert w._tests_view()[0]["status"] == "passed"
run([str(root / "missing")])
assert w._tests_view()[0]["status"] == "failed"
run([sys.executable, "-c", "import time; time.sleep(60)"])
w.stopTests()
assert loop.run_until(lambda: not w._test_busy, 5)
assert w._tests_view()[0]["status"] == "" and not w._test_tmp.exists()
loop.close()
home.cleanup()
print("The headless test queue reports results, launch errors and cancellation.")
