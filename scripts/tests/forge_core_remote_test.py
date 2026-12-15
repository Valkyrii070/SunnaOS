"""Remote connections use the terminal and both disconnect paths report on the loop."""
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

import threading
from unittest.mock import patch
import huginn_remote as hr

mount = Path(home.name) / "mount"
mount.mkdir()
sent = []
messages = []
w.terminal_sender = lambda: sent.append
w.said.connect(lambda message, bad: messages.append((message, bad, threading.get_ident())))
assert w.remoteConnect("")
with patch.object(hr, "tools_missing", return_value=[]), patch.object(hr, "mount_point", return_value=mount):
    assert w.remoteConnect_async("user@example.invalid:/project") == ""
    assert b"sshfs" in sent[0] and w._remote_poll.isActive()
    w._remote_poll.stop()
    assert "example.invalid" in w._get_remote_hosts()[0]
    for disconnect in (w.remoteDisconnect, w.remoteDisconnect_async):
        w._root, w._roots = mount, [mount]
        assert w._get_remote()["mount"] == str(mount)
        w.remoteShell()
        assert b"ssh" in sent[-1]
        messages.clear()
        with patch.object(hr, "unmount_command", return_value=[sys.executable, "-c", "pass"]):
            disconnect()
            assert loop.run_until(lambda: bool(messages), 5)
        assert messages[-1][0].startswith("Disconnected") and messages[-1][1:] == (False, threading.get_ident())
        assert w._root is None
loop.close()
home.cleanup()
print("Remote connections use the terminal and both disconnect paths report on the loop.")
