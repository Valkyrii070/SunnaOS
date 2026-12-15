"""AI review and the public Git diff API must agree on line numbers and text."""
import os
import sys
import tempfile
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
import huginn_code
from forge_core.loop_headless import HeadlessLoop
from forge_core.workspace import Workspace

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    (root / "game.py").write_text("points = 3\n")
    loop = HeadlessLoop()
    workspace = Workspace(loop, load_state=False)
    workspace._root, workspace._roots = root, [root]
    workspace.project._offer([("game.py", "points = 3", "points = 4")])
    expected = huginn_code.diff_rows("@@ -1 +1 @@\n-points = 3\n+points = 4\n")
    assert workspace.project.reviewRows(0) == expected
    loop.close()
print("AI review uses the same lines as the public Git diff API.")
