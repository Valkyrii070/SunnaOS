"""Breakpoints, source navigation and session control for a workspace."""
import shutil
import threading
from pathlib import Path

import huginn_container as hc
import huginn_debug as hd
import huginn_remote as hr
from .debug_probes import remote_probe
from . import build as hb
from .dap import Debugger
from .expressions import inline_values
from .loop import Event


class DebugCommands:
    def _init_debugger(self, debugger):
        self._dbg = debugger if debugger is not None else Debugger(self.loop)
        self._home_there = {}
        self.askAttach = Event()
        self.askNetcoredbg = Event()
        self.askProgram = Event()
        self._dbg.hovered.connect(self._hovered)
        self._dbg.landed.connect(self._landed)
        self._dbg.said.connect(self.said.emit)
        self._dbg.changed.connect(self._dbg_changed)
        self.breakpoints = self._dbg.all_breakpoints
        self.debug_settings = self._dbg.saved
        self.restoreDebug.connect(self._restore_debug)
        self.launchRequested.connect(self._launch)

    def _restore_debug(self, saved, settings):
        self._dbg.set_all(saved)
        self._dbg.restore(settings)

    def inline_lines(self, index, stop):
        return None

    def _dbg_changed(self) -> None:
        pass

    def _landed(self, path: str, line: int) -> None:
        """The program stopped here: show the file at that line."""
        if not path or not Path(path).exists():
            return
        i = next((k for k, d in enumerate(self._docs) if d.path == path), -1)
        if i < 0:
            self.openFile(path, True, line, 0)
        else:
            self.select(i)
            self.jump.emit(i, line, 0)

    def toggleBreakpoint(self, i: int, line: int) -> None:
        if 0 <= i < len(self._docs) and self._docs[i].path:
            self._dbg.toggle(self._docs[i].path, line)
            self._keep()
            self._changed()

    def breakpointsOf(self, i: int) -> list:
        return self._dbg.lines_for(self._docs[i].path) if 0 <= i < len(self._docs) else []

    def breakpointMarks(self, i: int) -> list:
        """The gutter's breakpoints: [{line, kind ("stop", "condition", "log", "off"), verified, condition, hit, log}]."""
        return self._dbg.marks_for(self._docs[i].path) if 0 <= i < len(self._docs) and self._docs[i].path else []

    def editBreakpoint(self, i: int, line: int, condition: str, hit: str, log: str) -> None:
        """Set a breakpoint's condition, hit count or log message (a logpoint): made if there's none on the line."""
        if 0 <= i < len(self._docs) and self._docs[i].path:
            self._dbg.edit(self._docs[i].path, line, condition, hit, log)
            self._keep()
            self._changed()

    def enableBreakpoint(self, path: str, line: int, on: bool) -> None:
        self._dbg.enable(path, line, on)
        self._keep()
        self._changed()

    def removeBreakpoint(self, path: str, line: int) -> None:
        self._dbg.remove(path, line)
        self._keep()
        self._changed()

    def openAt(self, path: str, line: int) -> None:
        """Open a file at a line (a breakpoint in the list, say)."""
        self._landed(path, line)

    def refreshMarks(self) -> None:
        """The breakpoints changed from the debugger's side (all off, all removed): the gutters draw them again."""
        self._keep()
        self._changed()

    def keepDebug(self) -> None:
        """The debugger's set-up (watch list, exception choices, function breakpoints) changed: keep it."""
        self._keep()

    def runToCursor(self, i: int, line: int) -> None:
        """Carry on to this line (Ctrl+F10), while paused."""
        if not (0 <= i < len(self._docs) and self._docs[i].path):
            return
        if not self._dbg.active:
            self.said.emit("Run to the cursor works while debugging: start with F5.", True)
            return
        if not self._dbg.run_to(self._docs[i].path, line):
            self.said.emit("Pause the program first.", True)

    def inlineValuesOf(self, i: int) -> list:
        """While paused, what the variables hold beside the lines of the function that stopped, up to its line:
        [{line, text}] (as VS Code's inline values)."""
        if not (0 <= i < len(self._docs)) or self._dbg.state != "stopped" or self._dbg.whereFile != self._docs[i].path:
            return []
        d, stop = self._docs[i], self._dbg.whereLine
        lines = self.inline_lines(i, stop)
        if lines is None:
            lines = d.text.split("\n")
        return inline_values(lines, stop, self._dbg.local_values())

    def startDebug(self, program: str = "") -> None:
        """F5: run the current file (or the project's program) under the debugger. Asks for the program once for
        compiled languages (Code guesses the newest one in the build folders)."""
        if self._dbg.active:
            self._dbg.resume()
            return
        chosen = next((c["name"] for c in self._get_launches() if c["chosen"]), "") if not program else ""
        if chosen:
            self.startLaunch(chosen)
            return
        d = self._docs[self._at] if 0 <= self._at < len(self._docs) else None
        if d is None:
            self.said.emit("Open the file to debug first.", True)
            return
        if not self._save_first():
            return
        root = self._root or Path(d.path).parent
        if program:
            try:
                import huginn_store
                huginn_store.write_text(root / ".huginn-debug", program + "\n", mode=None, preserve_mode=True)
            except OSError:
                pass
        if (d.path.endswith((".gd", ".tscn"))) and self._root and (self._root / "project.godot").is_file():
            self.debugGame("godot-scene" if d.path.endswith(".tscn") else "godot")   # (GDScript runs inside Godot: debugged through its editor)
            return
        program = program or hd.saved_program(root)
        if d.lang == "C#":
            self._debug_csharp(root, program)
            return
        try:
            argv, launch, name = hd.adapter_for(d.lang, d.path, root, program, prefer=self.setting("huginn.debug.native").lower())
        except LookupError:
            self.askProgram.emit(hd.guess_program(root))
            return
        except ValueError as err:
            self.said.emit(str(err), True)
            return
        if self._demo:
            self.said.emit(f"Would debug {Path(d.path).name} with {name}.", False)
            return
        self._debug_start(argv, launch, name, str(root))

    def _debug_csharp(self, root: Path, program: str = "", launch: dict = None) -> None:
        """C#: built first (dotnet build, its output in the Debug console), then run under netcoredbg: a Godot .NET
        game with its Godot, a .NET program as its .dll (or as a launch.json entry says)."""
        if not hd.netcoredbg():
            self.askNetcoredbg.emit()
            return
        if not shutil.which("dotnet"):
            self.said.emit("Debugging C# needs .NET: Forge's Languages › C# adds it.", True)
            return
        if self._demo:
            self.said.emit("Would build, then debug with netcoredbg.", False)
            return

        def built():
            try:
                if launch:
                    argv, lc, name = [hd.netcoredbg(), "--interpreter=vscode"], dict(launch), "netcoredbg"
                else:
                    argv, lc, name = hd.csharp_for(root, program)
            except (LookupError, ValueError) as err:
                self.said.emit(str(err) if isinstance(err, ValueError) else "netcoredbg went missing.", True)
                return
            self._debug_start(argv, lc, name, str(root), what=Path(lc["program"]).name if not (root / "project.godot").is_file() else "the game")
        self._dbg.build_first(["dotnet", "build", "-nologo", "-v", "quiet"], str(root), "the C# code", built)

    def getNetcoredbg(self) -> None:
        """Fetch netcoredbg (the C# debugger) from its makers' releases on GitHub, then try F5 again."""
        if self._demo:
            self.said.emit("Would fetch netcoredbg.", False)
            return
        self.said.emit("Fetching netcoredbg from GitHub…", False)

        def work():
            try:
                ver = hd.get_netcoredbg()
                self.loop.post(lambda: (self.said.emit(f"netcoredbg is ready ({ver}). Press F5 again to debug.", False), self._changed()))
            except (OSError, ValueError) as err:
                self.loop.post(lambda err=err: self.said.emit(f"netcoredbg couldn't be fetched: {err}", True))
        threading.Thread(target=work, daemon=True).start()

    def debugGame(self, how: str) -> None:
        """Debug the game this project makes: "godot" (its main scene, through Godot's editor), "godot-current" (the
        scene open in the editor), "godot-scene" (the .tscn file in front), "unreal-editor" (Unreal Editor with the
        project, under GDB) or "unreal-game" (the game on its own)."""
        if self._dbg.active:
            self.said.emit("The debugger is already running: stop it first.", True)
            return
        root = self._root
        if root is None:
            self.said.emit("Open the game's project folder first.", True)
            return
        if not self._save_first():
            return
        try:
            if how.startswith("godot"):
                scene = {"godot": "main", "godot-current": "current"}.get(how)
                if scene is None:
                    d = self._docs[self._at] if 0 <= self._at < len(self._docs) else None
                    scene = d.path if d is not None else ""
                argv, launch, name = hd.godot_for(root, scene or "main", reachable=(lambda h, p: True) if self._demo else hd.port_open)
                after, what = [], "the game in Godot" if launch["scene"] == "main" else f"{launch['scene']} in Godot"
            elif how in ("unreal-editor", "unreal-game"):
                up = hb.uproject_of(root)
                if up is None:
                    raise ValueError("This isn't an Unreal project (it has no .uproject).")
                engine = hb.unreal_root(up)
                if not engine:
                    raise ValueError("Unreal Engine wasn't found: choose its folder in the Build tab (Unreal: Choose the Engine Folder…).")
                argv, launch, name, after = hd.unreal_for(up, engine, how == "unreal-game")
                what = f"{up.stem} ({'the game' if how == 'unreal-game' else 'in Unreal Editor'})"
            else:
                return
        except ValueError as err:
            self.said.emit(str(err), True)
            return
        if self._demo:
            self.said.emit(f"Would debug {what} with {name}.", False)
            return
        self._dbg.start(argv, launch, name, str(root), "launch", what, after=after)

    def _debug_start(self, argv: list, launch: dict, name: str, cwd: str, request: str = "launch", what: str = "") -> None:
        """Start the debugger where the project runs: here, or on the other computer / in the container, where the
        adapter itself is run (so the program, its libraries and its debugger are all the same machine's) and only
        its conversation comes here."""
        door, where, mount = self._place()
        if not where:
            self._dbg.start(argv, launch, name, cwd, request, what)
            return
        there, here = self._place_paths()
        tool = "gdb" if name == "GDB" else "python3"
        code, _out = remote_probe(door, where, tool)
        place = f"in the container “{where['label']}”" if door is hc else f"on {where['spec']}"
        if code == 255:
            self.said.emit(f"Couldn't reach the debugger {place}." + ("" if door is hc else " Is it still connected? (Forge doesn't type passwords: the connection made in the terminal is the one reused.)"), True)
            return
        if code != 0:
            self.said.emit((f"Debugging {place} needs GDB 14 or later there (the gdb package)." if tool == "gdb" else f"Debugging Python {place} needs debugpy there (python3-debugpy, or pip install debugpy)."), True)
            return
        launch = dict(launch)
        for key in ("program", "cwd"):
            if isinstance(launch.get(key), str) and launch[key]:
                launch[key] = there(launch[key]) or launch[key]
        if isinstance(launch.get("args"), list):
            launch["args"] = [there(a) if isinstance(a, str) and a.startswith(str(mount)) else a for a in launch["args"]]
        remote_argv = ["gdb", "-q", "-i", "dap"] if tool == "gdb" else ["python3", "-m", "debugpy.adapter"]
        self._dbg.start(door.adapter_argv(where, remote_argv, there(cwd) if cwd else ""), launch, name, str(Path.home()), request,
                        (what or Path(str(launch.get("program", ""))).name) + f" ({place})", paths=(there, here))

    def _place_paths(self) -> tuple:
        """Two functions for the debugger: a file's path here as it is there, and back."""
        door, what, mount = self._place()
        if not what:
            return None
        home = ""
        if door is hr and not hr.remote_root(what).startswith("/"):  # the folder there is named from the home folder: ask once where that is
            key = what["spec"]
            if key not in self._home_there:
                code, out = hr.probe(what, "pwd")
                self._home_there[key] = out.splitlines()[-1] if code == 0 and out.startswith("/") else ""
            home = self._home_there[key]

        def there(path: str) -> str:
            p = door.to_remote(what, mount, path)
            if home and p != path and not p.startswith("/"):
                return home if p == "." else f"{home}/{p}"
            return p

        def here(path: str) -> str:
            if home and (path == home or path.startswith(home + "/")):
                return door.to_local(what, mount, path[len(home) + 1:]) if path != home else mount
            return door.to_local(what, mount, path)
        return there, here
