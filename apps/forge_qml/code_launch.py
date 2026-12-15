"""Forge: launch configurations and debugger attachment."""
import os
import shlex
from pathlib import Path
from PySide6.QtCore import Slot
import huginn_code_more as more
import huginn_debug as hd
import huginn_vscode as vsc

from .code_languages import LANGS


class LaunchMixin:
    # ---------------------------------------------------------------- what Visual Studio Code left in the project
    def _read_project(self) -> None:
        """.vscode/settings.json (a .code-workspace file's settings under it), the project's snippets and its debug
        configurations. Read when the folder opens and again when one of those files is saved."""
        root = self._root
        self._proj = dict(getattr(self, "_space", None) or {}, **vsc.settings(root)) if root else {}
        self._apply_settings()
        more.EXTRA_SNIPPETS.clear()
        for layer in (self._ext_data()["snippets"], self._state.get("snippets") if isinstance(self._state.get("snippets"), dict) else {}, vsc.project_snippets(root, LANGS) if root else {}):
            for lang, rows in layer.items():
                if isinstance(rows, dict):
                    more.EXTRA_SNIPPETS.setdefault(lang, {}).update({k: tuple(v) for k, v in rows.items() if isinstance(v, (list, tuple)) and len(v) == 2})
        self._launch_list = vsc.launches(root, self._vs_vars()) if root else []
        self._files_cache = None

    def _vs_vars(self) -> dict:
        d = self._docs[self._at] if 0 <= self._at < len(self._docs) else None
        return vsc.variables(self._root or Path.home(), d.path if d else "", 0)


    @Slot(str)
    def startLaunch(self, name: str) -> None:
        """Debug with one of the project's .vscode/launch.json configurations (and make it the one F5 uses)."""
        if self._dbg.active or not self._root:
            return
        self._launch_list = vsc.launches(self._root, self._vs_vars())      # ${file} is the file in front now
        cfg = next((c for c in self._launch_list if c["name"] == name), None)
        if cfg is None:
            return
        if not cfg["kind"]:
            self.said.emit(f"“{name}” can't be started here: {cfg['why']}.", True)
            return
        lc = cfg.get("launch") or {}
        shown = " ".join([str(lc.get("program") or lc.get("module") or lc.get("pid") or cfg.get("kind"))] + [shlex.quote(str(a)) for a in lc.get("args") or []])
        if lc.get("env"):
            shown += "   (with " + ", ".join(f"{k}={v}" for k, v in list(lc["env"].items())[:6]) + ")"
        if not self._trusted(f"This project's launch entry “{name}” (.vscode/launch.json)", shown, lambda: self.startLaunch(name)):
            return
        self._state.setdefault("launch", {})[str(self._root)] = name
        self._keep()
        if not self._save_first():
            return
        before = cfg["before"] and next((t for t in self._build.tasks if t["name"] == cfg["before"] and t["command"]), None)
        if before and not self._demo:
            self._after_build = (before["id"], cfg)                        # (its preLaunchTask first; debugging follows if it works)
            self._build.run(before["id"])
            self.said.emit(f"Running “{before['name']}” first…", False)
            return
        self._launch(cfg)

    # ---------------------------------------------------------------- attaching to a running program

    @Slot(str, result="QVariantList")
    def runningPrograms(self, like: str) -> list:
        """The user's running programs, the ones matching what was typed (a name, part of the command, a number)."""
        like = like.strip().lower()
        rows = hd.processes()
        return [r for r in rows if not like or like in r["name"].lower() or like in r["command"].lower() or like == str(r["pid"])][:200]


    @Slot(result=str)
    def godotAttachNote(self) -> str:
        if not self._root:
            return "Open a Godot project first."
        setting = hd.godot_server_setting(self._root)
        return (f"Keep Debug Server Open is saved as {setting}. " + hd.GODOT_ATTACH_HELP
                + " If the game starts paused, press F5 once after attaching.")

    @Slot()
    def attachGodot(self) -> None:
        # Godot decides which game is connected. DAP attach takes no PID.
        if self._dbg.active:
            return
        if not self._root:
            self.said.emit("Open a Godot project first.", True)
            return
        try:
            argv, launch, name = hd.godot_for(self._root, reachable=(lambda h, p: True) if self._demo else hd.port_open)
        except ValueError as err:
            self.said.emit(str(err), True)
            return
        if self._demo:
            self.said.emit("Would attach to the game connected to Godot’s editor.", False)
            return
        args = {key: launch[key] for key in ("type", "name", "project")}
        args["request"] = "attach"
        self._dbg.start(argv, args, name, str(self._root), "attach", "the game connected to Godot’s editor")

    @Slot(int, str)
    def attachTo(self, pid: int, config: str = "") -> None:
        """Join a running program with the debugger: Python programs with debugpy, the rest with GDB. With a
        launch.json entry's name, that entry's settings (its path mappings, its program) are used."""
        if self._dbg.active:
            return
        row = next((r for r in hd.processes(4000) if r["pid"] == pid), None)
        if row is None:
            self.said.emit("That program isn't running any more.", True)
            return
        cfg = next((c for c in self._launch_list if c["name"] == config), None) if config else None
        if not cfg and row["kind"] == "godot":
            self.attachGodot()
            return
        kind = {"python-attach": "python", "gdb-attach": "native"}.get(cfg["kind"], row["kind"]) if cfg else row["kind"]
        try:
            exe = os.readlink(f"/proc/{pid}/exe")
        except OSError:
            exe = ""
        try:
            argv, args, name = hd.attach_for(kind, pid=pid, program=(cfg["launch"]["program"] if cfg else "") or (exe if kind == "native" else ""),
                                             mappings=cfg["launch"]["mappings"] if cfg else ())
        except ValueError as err:
            self.said.emit(str(err), True)
            return
        if self._demo:
            self.said.emit(f"Would attach to {row['name']} ({pid}) with {name}.", False)
            return
        self._dbg.start(argv, args, name, str(self._root or Path.home()), "attach", f"{row['name']} ({pid})")

    def _attach(self, cfg: dict) -> None:
        """A launch.json entry that joins a running program."""
        a = cfg["launch"]
        if a["pick"]:
            self.askAttach.emit(cfg["name"])
            return
        if a["pid"]:
            self.attachTo(a["pid"], cfg["name"])
            return
        try:
            argv, args, name = hd.attach_for("python" if cfg["kind"] == "python-attach" else "native", host=a["host"], port=a["port"], program=a["program"], mappings=a["mappings"])
        except ValueError as err:
            self.said.emit(str(err), True)
            return
        if self._demo:
            self.said.emit(f"Would attach to {a['host'] or '127.0.0.1'}:{a['port']} with {name}.", False)
            return
        self._dbg.start(argv, args, name, str(self._root or Path.home()), "attach", f"{a['host'] or '127.0.0.1'}:{a['port']}")

    def _launch(self, cfg: dict) -> None:
        if cfg["kind"].endswith("-attach"):
            self._attach(cfg)
            return
        launch, root = dict(cfg["launch"]), self._root or Path.home()
        try:
            if cfg["kind"] == "python":
                python = launch.pop("python", "python3")
                if not hd.has_debugpy(python):
                    raise ValueError("Debugging Python needs debugpy (the python3-debugpy package).")
                argv, name = [python, "-m", "debugpy.adapter"], "debugpy"
            elif cfg["kind"] == "csharp":
                self._debug_csharp(root, launch=launch)
                return
            else:
                if not Path(launch["program"]).is_file():
                    raise ValueError(f"The program {launch['program']} isn't there. Build first.")
                argv, launch, name = hd.native_for(launch["program"], Path(launch.get("cwd") or root), "lldb" if cfg["kind"] == "lldb" else "gdb",
                                                   launch.get("args") or [], launch.get("env") or None, launch.get("stopAtBeginningOfMainSubprogram", False))
        except ValueError as err:
            self.said.emit(str(err), True)
            return
        if self._demo:
            self.said.emit(f"Would debug “{cfg['name']}” with {name}.", False)
            return
        self._debug_start(argv, launch, name, str(launch.get("cwd") or root))
