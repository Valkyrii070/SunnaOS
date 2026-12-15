"""Deck validation, pairing, status and removal work with a stand-in peer."""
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

from unittest.mock import patch
import huginn_remote_deck as rd

panel = w.decks
messages = []
w.said.connect(lambda text, bad: messages.append((text, bad)))
panel.pair("invalid name", "deck", 22, True)
assert messages[-1][1] and not panel.pairing
info = {"ok": True, "mode": "desktop", "host": "test", "steamos": True}
with patch.object(rd, "CONFIG", Path(home.name) / "decks.json"), patch.object(rd, "reachable", return_value=True), patch.object(rd, "probe", return_value=info):
    panel.pair("test.invalid", "deck", 22, True)
    assert loop.run_until(lambda: bool(panel.decks), 5)
    assert not panel.pairing and panel.decks[0]["state"] == "ok"
    w.deckRefresh.emit()
    assert loop.run_until(lambda: panel.decks[0]["mode"] == "desktop", 5)
    panel.makeDefault("test")
    assert panel.decks[0]["default"]
    panel.forget("test")
    assert not panel.decks
loop.close()
home.cleanup()
print("Deck validation, pairing, status and removal work with a stand-in peer.")
