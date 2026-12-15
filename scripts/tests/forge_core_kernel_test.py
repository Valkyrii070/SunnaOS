"""Exercise real notebook cells, their shared namespace and interpreter lifetime."""
import os
import sys
import tempfile
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
sys.modules["PySide6"] = None
from forge_core.kernel import Kernel
from forge_core.loop_headless import HeadlessLoop
import huginn_notebook

assert huginn_notebook.parse("")["cells"]
loop = HeadlessLoop()
with tempfile.TemporaryDirectory() as cwd:
    kernel = Kernel(loop, cwd, sys.executable)
    events = []
    kernel.said.connect(events.append)
    try:
        kernel.run("a", "value = 21")
        kernel.run("b", "value * 2")
        assert loop.run_until(lambda: not kernel.running, 10)
        assert [row["id"] for row in events if row["type"] == "done"] == ["a", "b"]
        assert any(row.get("data", {}).get("text/plain") == "42" for row in events)

        kernel.run("sleep", "import time; print('waiting'); time.sleep(60)")
        kernel.run("discard", "value = 0")
        assert loop.run_until(lambda: any(row.get("text") == "waiting" for row in events), 5)
        kernel.interrupt()
        assert loop.run_until(lambda: not kernel.running, 5)
        assert not kernel.queued and kernel.alive
        assert any(row.get("ename") == "KeyboardInterrupt" for row in events)
        kernel.run("read", "value")
        assert loop.run_until(lambda: not kernel.running, 5)
        assert any(row.get("data", {}).get("text/plain") == "21" for row in events)

        kernel.run("crash", "import os; os._exit(3)")
        assert loop.run_until(lambda: not kernel.alive, 5)
        assert any(row.get("ename") == "KernelDied" for row in events)
        kernel.run("restart", "'value' in globals()")
        assert loop.run_until(lambda: not kernel.running, 10)
        assert any(row.get("data", {}).get("text/plain") == "False" for row in events)
    finally:
        kernel.stop()
    missing = Kernel(loop, cwd, str(Path(cwd) / "missing"))
    errors = []
    missing.gone.connect(errors.append)
    missing.run("first", "1")
    assert loop.run_until(lambda: bool(errors), 5) and "couldn't be started" in errors[0]
    assert not missing.running and not missing.alive
loop.close()
print("Queue, interruption, retained state, crash recovery and missing interpreter passed.")
