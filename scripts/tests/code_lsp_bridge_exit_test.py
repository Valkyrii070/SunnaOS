"""A Godot helper must not start if its bridge dies in the fork-to-exec gap."""
import os
import subprocess
import sys
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
apps = Path(sys.argv[1]).resolve() / "apps"
probe = """
import os
import sys
sys.path.insert(0, sys.argv[1])
import huginn_lsp_tcp

reader, writer = os.pipe()
bridge = os.getpid()
if os.fork():
    os._exit(0)
os.close(writer)
# The only writer belonged to the bridge. Wait until reparenting, too.
os.read(reader, 1)
os.close(reader)
while os.getppid() == bridge:
    os.sched_yield()
print("before", flush=True)
huginn_lsp_tcp._die_with_parent(bridge)
print("would start Godot", flush=True)
"""
result = subprocess.run([sys.executable, "-c", probe, str(apps)], capture_output=True, timeout=5, check=True)
assert result.stdout == b"before\n" and not result.stderr, result
print("A helper orphaned before exec stops before launching Godot.")
