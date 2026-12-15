"""Use a stand-in Git executable to exercise progress, authentication and cancellation."""
import os
import sys
import tempfile
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
from forge_core.clone import AUTH, CloneProcess
from forge_core.loop_headless import HeadlessLoop

GIT = r"""
import os
import sys
import time

assert sys.argv[1:4] == ["clone", "--progress", "--"]
assert sys.argv[4] == "https://example.invalid/repo.git"
assert os.environ["GIT_TERMINAL_PROMPT"] == "0"
assert "BatchMode=yes" in os.environ["GIT_SSH_COMMAND"]
os.write(2, b"Receiving obj")
time.sleep(0.1)
os.write(2, b"ects: 50%\r")
if sys.argv[5] == "cancel":
    time.sleep(60)
os.write(2, b"fatal: Authentication failed")
sys.exit(128)
"""

loop = HeadlessLoop()
original_path = os.environ["PATH"]
try:
    with tempfile.TemporaryDirectory() as folder:
        git = Path(folder) / "git"
        git.write_text("#!" + sys.executable + "\n" + GIT)
        git.chmod(0o700)
        os.environ["PATH"] = folder
        for target in ("fail", "cancel"):
            progress = []
            proc = CloneProcess(loop)
            proc.progress.connect(lambda label, percent: progress.append((label, percent)))
            try:
                proc.clone("https://example.invalid/repo.git", target)
                assert loop.run_until(lambda: bool(progress), 5)
                assert progress == [("Downloading", 35)]
                if target == "cancel":
                    proc.cancel()
                assert loop.run_until(lambda: proc.returncode is not None, 5)
                if target == "cancel":
                    assert proc.returncode < 0
                else:
                    assert proc.returncode == 128 and AUTH.search(proc.output)
            finally:
                proc.dispose()
finally:
    loop.close()
    os.environ["PATH"] = original_path
print("Split Git progress, prompt suppression, sign-in failure and cancellation passed.")
