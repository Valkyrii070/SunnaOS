"""Godot 4.8 needs the owning instance inspected before some member objects."""
import os
import sys
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
from forge_core.dap import Debugger
from forge_core.loop_headless import HeadlessLoop


class Editor:
    def __init__(self):
        self.requests = []
        self.callbacks = []

    def request(self, command, args, then):
        assert command == "variables"
        self.requests.append(args["variablesReference"])
        self.callbacks.append(then)

    def reply(self, variables=(), error=None):
        self.callbacks.pop(0)({"variables": variables}, error)


def paused(loop, adapter="Godot"):
    dbg = Debugger(loop)
    dbg._adapter = adapter
    dbg._state = "stopped"
    editor = Editor()
    dbg._client = editor
    dbg._rows = [dict(ref=2, depth=0, scope=True, name="Members")]
    dbg.expand(2)
    editor.reply([dict(name="self", type="Object", variablesReference=7),
                  dict(name="player", type="Object", variablesReference=8)])
    assert editor.requests == [2]
    return dbg, editor


loop = HeadlessLoop()
try:
    dbg, editor = paused(loop)
    dbg.expand(8)
    dbg.expand(8)
    assert editor.requests == [2, 7]
    editor.reply()
    assert editor.requests == [2, 7, 8]
    editor.reply([dict(name="Members", type="Category", variablesReference=31)])
    assert editor.requests[-1] == 31
    editor.reply([dict(name="health", type="int", value="7")])
    assert not dbg.variables[1]["open"] and dbg.variables[2]["open"]
    assert dbg.variables[-1]["name"] == "health" and dbg.variables[-1]["value"] == "7"

    dbg, editor = paused(loop)
    messages = []
    dbg.said.connect(lambda text, bad: messages.append((text, bad)))
    dbg.expand(7)
    editor.reply()
    dbg.expand(8)
    editor.reply(error="timeout")
    assert messages and "player" in messages[0][0] and messages[0][1]
    assert not dbg.variables[2]["open"]
    dbg.expand(8)
    assert editor.requests == [2, 7, 8, 8]
    editor.reply([dict(name="health", value="7")])
    assert dbg.variables[-1]["value"] == "7"

    dbg, editor = paused(loop)
    dbg.expand(8)
    dbg.expand(2)  # Hide the entire scope while the first request is pending.
    editor.reply()
    assert editor.requests == [2, 7] and len(dbg.variables) == 1

    dbg, editor = paused(loop, "debugpy")
    dbg.expand(8)
    assert editor.requests == [2, 8]
finally:
    loop.close()
print("Object order, delayed replies, retry and non-Godot expansion passed.")
