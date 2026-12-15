"""Project tasks, their output and diagnostics, independent of the window."""
import os
import time
from pathlib import Path

from .loop import Event
from .build_process import BuildProcess
from forge_core.build import (
    ANSI, GODOT_TRUST_WHAT, GROUPS, OUTPUT_LIMIT, PROBLEM_LIMIT, TOOL_PACKS, default_task, godot_command,
    godot_trust_text, kind_of, load_config, pack_ready, parse_line, save_config, summary, tasks, unreal_root,
    unreal_valid, uproject_of,
)


# Batch fast compiler output to keep the event loop responsive.
FLUSH_MS = 60


class Output:
    def __init__(self):
        self.rows = []
        self.added = Event()
        self.cleared = Event()

    def add(self, rows):
        self.rows.extend(rows)
        if len(self.rows) > OUTPUT_LIMIT:
            del self.rows[:-OUTPUT_LIMIT]
        self.added.emit(rows)

    def clear(self):
        self.rows.clear()
        self.cleared.emit()


class BuildTasks:

    def __init__(self, loop, save_all=None, env_path: list = (), known=None, remote=None, decorate=None, trust=None):
        self._loop = loop
        self.changed = Event()
        self.said = Event()
        self.goTo = Event()
        self.finished = Event()
        self.wantsTools = Event()
        self._trust = trust                      # (what, command, retry) -> bool: a task from the project's own files, allowed first
        self._decorate = decorate                # (command) -> the command as run (Forge: a Godot game run reaches Forge)
        self._root, self._tasks, self._cfg = None, [], load_config()
        self._proc, self._task, self._status, self._started = None, None, "", 0.0
        self._problems, self._seen, self._state, self._stopped = [], set(), {}, False
        self._save_all, self._env_path, self._at = save_all, list(env_path), -1
        self._known = known                      # () -> what ${file} and the rest stand for now (for .vscode/tasks.json)
        self._remote = remote                    # () -> (huginn_remote or huginn_container, what, mount) when the project runs somewhere else
        self._lines = Output()
        self._pending = []
        self._flush = None

    def set_root(self, root) -> None:
        self._root = Path(root) if root else None
        self.refresh()

    def refresh(self) -> None:
        self._cfg = load_config()
        self._tasks = tasks(self._root, self._cfg, self._known() if self._known else None) if self._root else []
        self.changed.emit()

    def _chosen(self) -> str:
        return str((self._cfg.get("default") or {}).get(str(self._root), "")) if self._root else ""

    def _get_tasks(self) -> list:
        first = default_task(self._tasks, self._chosen())
        rows = [dict(t, default=bool(first) and t["id"] == first["id"]) for t in self._tasks]
        return sorted(rows, key=lambda t: GROUPS.index(t["group"]))          # (each group together, in the tasks' own order)

    @property
    def tasks(self):
        return self._get_tasks()

    @property
    def lines(self):
        return self._lines

    @property
    def problems(self):
        return self._problems

    @property
    def errors(self):
        return sum(1 for p in self._problems if p["severity"] == 1)

    @property
    def warnings(self):
        return sum(1 for p in self._problems if p["severity"] == 2)

    @property
    def running(self):
        return self._proc is not None

    @property
    def status(self):
        return self._status

    @property
    def taskName(self):
        return self._task["name"] if self._task else ""

    @property
    def unrealRoot(self):
        return unreal_root(uproject_of(self._root), self._cfg) if self._root and uproject_of(self._root) else ""

    @property
    def godot(self):
        return godot_command(self._root, self._cfg) if self._root else ""

    def _get_packs(self) -> list:
        return [{"name": name, "about": pack["about"], "ready": pack_ready(name)} for name, pack in TOOL_PACKS.items()]

    @property
    def packs(self):
        return self._get_packs()

    def makeDefault(self, tid: str) -> None:
        """Build (Ctrl+Shift+B) runs this task in this project from now on."""
        if self._root and any(t["id"] == tid and t["command"] for t in self._tasks):
            self._cfg.setdefault("default", {})[str(self._root)] = tid
            save_config(self._cfg)
            self.changed.emit()

    def setUnreal(self, folder: str) -> str:
        """Where Unreal Engine is. Returns "" when the folder is one, else why not."""
        if not unreal_valid(folder):
            return "That folder isn't an Unreal Engine: it should hold Engine/ and Setup.sh."
        self._cfg["unreal"] = str(Path(folder))
        save_config(self._cfg)
        self.refresh()
        return ""

    def runDefault(self) -> None:
        first = default_task(self._tasks, self._chosen())
        if first:
            self.run(first["id"])
        else:
            self.said.emit("This project has nothing to build yet. A Makefile, CMakeLists.txt, Cargo.toml, project.godot or .uproject is what Forge looks for." if self._root
                           else "Open a project folder first.", True)

    def again(self) -> None:
        if self._task:
            self.run(self._task["id"])
        else:
            self.runDefault()

    def run(self, tid: str) -> None:
        if self._root and self._proc is None and tid.startswith("vscode:"):
            self.refresh()                                               # (${file} means the file in front now)
        task = next((t for t in self._tasks if t["id"] == tid), None)
        if not task or not self._root:
            return
        if not task["command"] and task["group"] != "setup":
            self.said.emit(f"“{task['name']}” can't be run here: {task['detail']}.", True)
            return
        if task["group"] == "setup" and not task["command"]:
            self.wantsTools.emit(tid.split(":", 1)[1])
            return
        if self._proc is not None:
            self.said.emit(f"“{self._task['name']}” is still running. Stop it first.", True)
            return
        if self._trust and tid.split(":", 1)[0] in ("vscode", "own") and task["command"]:
            where = ".vscode/tasks.json" if tid.startswith("vscode:") else ".huginn-tasks.json"
            if not self._trust(f"This project's task “{task['name']}” ({where})", task.get("raw") or task["command"], lambda: self.run(tid)):
                return
        # Godot's tasks run the project's own code too (an import loads its editor plugins and @tool scripts): the
        # same one-time question for the project as the code help's
        if self._trust and (tid.split(":", 1)[0] == "godot" or tid == "deckrun:godot") and self._root is not None \
                and not self._trust(GODOT_TRUST_WHAT, godot_trust_text(self._root), lambda: self.run(tid)):
            return
        if self._save_all and self._save_all() is False:     # (something couldn't be saved: Forge said what)
            return
        self._task, self._problems, self._seen, self._state, self._stopped = task, [], set(), {}, False
        self._pending, self._at = [], -1
        self._lines.clear()
        command, door, remote, mount = task["command"], None, None, None
        if self._decorate:
            command = self._decorate(command)
        if self._remote:
            door, remote, mount = self._remote()
        if remote:                                                   # over ssh or in a container, in the folder there; its paths come back as ours
            command = door.wrap(remote, command, mount=mount)
            self._state["there"] = (door, remote, mount)
        self._lines.add([{"text": "$ " + task["command"] + (f"     ({'in' if door.__name__ == 'huginn_container' else 'on'} {remote['spec']})" if remote else ""), "kind": "command", "path": "", "line": 0, "col": 0}])
        self._status, self._started = "Running…", time.time()
        proc = BuildProcess(self._loop)
        proc.batch.connect(self._take)
        proc.finished.connect(self._done)
        self._proc = proc
        cwd = self._root / task["cwd"] if task.get("cwd") else self._root
        try:
            proc.run(command, cwd, self._env_path)
        except OSError as error:
            self._take([str(error)])
            self._finish(-1, True)
            return
        self.changed.emit()

    def stop(self) -> None:
        if self._proc is not None:
            self._stopped = True
            self._proc.stop()

    def _take(self, parts: list) -> None:
        for raw in parts:
            text = ANSI.sub("", raw).rstrip()[:2000]
            found = parse_line(text, self._root, self._state)
            row = {"text": text, "kind": kind_of(text, found), "path": found["path"] if found else "", "line": found["line"] if found else 0, "col": found["col"] if found else 0}
            if found:
                key = (found["path"], found["line"], found["col"], found["message"])
                if key not in self._seen and len(self._problems) < PROBLEM_LIMIT:
                    self._seen.add(key)
                    try:
                        rel = os.path.relpath(found["path"], self._root)
                    except ValueError:
                        rel = found["path"]
                    self._problems.append(dict(found, name=rel if not rel.startswith("..") else found["path"]))
            self._pending.append(row)
        if self._flush is None:
            self._flush = self._loop.later(FLUSH_MS, self._show)

    def _show(self) -> None:
        self._flush = None
        rows, self._pending = self._pending, []
        self._lines.add(rows)
        self.changed.emit()

    def _done(self, code: int) -> None:
        self._finish(code, code < 0 and not self._stopped)

    def _finish(self, code: int, crashed: bool) -> None:
        self._proc = None
        if self._flush:
            self._flush.cancel()
        self._status = summary(code, crashed, self._problems, time.time() - self._started, self._stopped)
        self._pending.append({"text": self._status, "kind": "error" if (code != 0 or crashed) and not self._stopped else "done", "path": "", "line": 0, "col": 0})
        self._show()
        self._tell_signin(code, crashed)
        self.finished.emit(self._task["id"] if self._task else "", code)

    def output(self, limit: int = 6000) -> str:
        """What the last task printed (its last lines)."""
        return "\n".join(r.get("text", "") for r in self._lines.rows[-limit:])

    def task_group(self) -> str:
        return (self._task or {}).get("group", "")

    def was_stopped(self) -> bool:
        return bool(self._stopped)

    def _tell_signin(self, code: int, crashed: bool) -> None:
        """Code's sign-in widget, Last Build (/usr/share/huginn/signin-widgets/huginn.code.build.json): passed or
        failed, which project and task, and when. Shown only if you add it in Settings › Sign-In Screen."""
        if self._stopped or self._task is None or self._root is None:
            return
        try:
            import huginn_signin_widgets as sw
            ok = code == 0 and not crashed
            sw.publish("huginn.code.build", big="Build passed" if ok else "Build failed", state="good" if ok else "bad",
                       small=f"{self._root.name} · {self._task.get('name', '')}".strip(" ·"), at=int(time.time()))
        except Exception:                                    # noqa: BLE001  (a widget never gets in the way of a build)
            pass

    def open(self, row: int) -> None:
        """Go to the place a line of the output names."""
        if 0 <= row < len(self._lines.rows) and self._lines.rows[row]["path"]:
            r = self._lines.rows[row]
            self.goTo.emit(r["path"], r["line"], r["col"])

    def openProblem(self, i: int) -> None:
        if 0 <= i < len(self._problems):
            p = self._problems[i]
            self.goTo.emit(p["path"], p["line"], p["col"])

    def step(self, way: int) -> None:
        """F8 and Shift+F8: the next (1) or previous (-1) error, round and round."""
        errors = [p for p in self._problems if p["severity"] == 1] or self._problems
        if not errors:
            return
        self._at = (self._at + (1 if way >= 0 else -1)) % len(errors) if self._at >= 0 or way >= 0 else len(errors) - 1
        p = errors[self._at]
        self.goTo.emit(p["path"], p["line"], p["col"])

    def clear(self) -> None:
        if self._proc is None:
            self._lines.clear()
            self._problems, self._seen, self._status = [], set(), ""
            self.changed.emit()

    def dispose(self):
        if self._flush:
            self._flush.cancel()
            self._flush = None
        if self._proc:
            self._proc.dispose()
