"""Build output preserves pipe order, incomplete lines and the final exit status."""
import os
import sys
import tempfile
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
from forge_core.build_process import BuildProcess
from forge_core.loop_headless import HeadlessLoop

loop = HeadlessLoop()
build = BuildProcess(loop)
rows = []
try:
    build.batch.connect(rows.extend)
    build.finished.connect(lambda code: rows.append(code))
    with tempfile.TemporaryDirectory() as cwd:
        build.run("pwd; echo $NO_COLOR; printf out; echo err >&2; printf last; exit 9", cwd)
        assert loop.run_until(lambda: build.returncode is not None, 5)
        assert rows == [cwd, "1", "outerr", "last", 9], rows
    build = BuildProcess(loop)
    build.batch.connect(rows.extend)
    build.run("echo ready; exec sleep 60", ".")
    assert loop.run_until(lambda: rows[-1] == "ready", 5)
    build.stop()
    assert loop.run_until(lambda: build.returncode is not None, 5)
    assert build.returncode < 0
    print("Working directory, environment, ordered output, trailing text, exit status and Stop passed.")
finally:
    build.dispose()
    loop.close()
