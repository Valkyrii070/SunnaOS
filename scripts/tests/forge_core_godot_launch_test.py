"""Replay Godot 4.8 replacing its kept-open debug server during a scene launch."""
import os
import sys
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
from forge_core.dap import Debugger
from forge_core.loop import Event
from forge_core.loop_headless import HeadlessLoop


class Editor:
    def __init__(self):
        self.event = Event()
        self.gone = Event()
        self.commands = []
        self.lines = []

    def request(self, command, args, then=None):
        self.commands.append(command)
        if command == "initialize":
            then({}, None)
        elif command == "launch":
            self.launch_reply = then
        elif command == "setBreakpoints":
            self.lines = args["lines"]
            then({"breakpoints": [{"id": 0, "verified": True}]}, None)


loop = HeadlessLoop()
try:
    for keep_open in (True, False):
        editor = Editor()
        debugger = Debugger(loop)
        debugger._make_client = lambda argv, cwd, client=editor: client
        debugger.toggle("/sample/main.gd", 20)
        debugger.start([], {"scene": "res://main.tscn"}, "Godot", "/sample")
        editor.event.emit("initialized", {})
        assert editor.commands == ["initialize", "launch", "setBreakpoints", "configurationDone"]
        assert editor.lines == [21]
        if keep_open:
            editor.lines = []  # Godot drops its DAP mapping when the old server stops.
            editor.event.emit("exited", {"exitCode": 0})
            editor.event.emit("terminated", {})
            assert not editor.lines
        editor.event.emit("process", {"startMethod": "launch"})
        editor.launch_reply({}, None)
        assert editor.lines == [21]
        assert editor.commands.count("configurationDone") == 1
        assert editor.commands.count("setBreakpoints") == (2 if keep_open else 1)
        editor.event.emit("stopped", {"reason": "breakpoint", "threadId": 1})
        assert debugger.state == "stopped"
        assert editor.commands[-2:] == ["stackTrace", "threads"]
finally:
    loop.close()
print("Godot restores breakpoint IDs only after a server replacement.")
