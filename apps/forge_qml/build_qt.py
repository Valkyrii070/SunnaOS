"""Qt build output model and task runner."""
import os
import signal
import time
from pathlib import Path

from PySide6.QtCore import QAbstractListModel, QByteArray, QModelIndex, QObject, QProcess, QProcessEnvironment, Qt, QTimer, Property, Signal, Slot

from forge_core.build import (
    ANSI, GODOT_TRUST_WHAT, GROUPS, OUTPUT_LIMIT, PROBLEM_LIMIT, TOOL_PACKS, default_task, godot_command,
    godot_trust_text, kind_of, load_config, pack_ready, parse_line, save_config, summary, tasks, unreal_root,
    unreal_valid, uproject_of,
)


# ---------------------------------------------------------------------------------------------------- running a task
class Lines(QAbstractListModel):
    """A task's output: lines are added at the end (the view keeps its place) and the oldest dropped past the limit."""
    ROLES = {Qt.UserRole + 1: b"text", Qt.UserRole + 2: b"kind", Qt.UserRole + 3: b"path", Qt.UserRole + 4: b"line", Qt.UserRole + 5: b"col"}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows = []

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def roleNames(self) -> dict:
        return {k: QByteArray(v) for k, v in self.ROLES.items()}

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.rows):
            return None
        return self.rows[index.row()].get(self.ROLES.get(role, b"text").decode())

    def add(self, rows: list) -> None:
        if not rows:
            return
        self.beginInsertRows(QModelIndex(), len(self.rows), len(self.rows) + len(rows) - 1)
        self.rows += rows
        self.endInsertRows()
        over = len(self.rows) - OUTPUT_LIMIT
        if over > 0:
            self.beginRemoveRows(QModelIndex(), 0, over - 1)
            del self.rows[:over]
            self.endRemoveRows()

    def clear(self) -> None:
        self.beginResetModel()
        self.rows = []
        self.endResetModel()


class Builder(QObject):
    changed = Signal()
    said = Signal(str, bool)
    goTo = Signal(str, int, int)              # path, line, column: open it there
    finished = Signal(str, int)               # the task's id and its exit code
    wantsTools = Signal(str)                  # a setup task was chosen: the pack's name, or "unreal" to choose the folder

    def __init__(self, parent=None, save_all=None, env_path: list = (), known=None, remote=None, decorate=None, trust=None):
        super().__init__(parent)
        self._trust = trust                      # (what, command, retry) -> bool: a task from the project's own files, allowed first
        self._decorate = decorate                # (command) -> the command as run (Forge: a Godot game run reaches Forge)
        self._root, self._tasks, self._cfg = None, [], load_config()
        self._proc, self._task, self._status, self._started = None, None, "", 0.0
        self._problems, self._seen, self._state, self._tail, self._stopped = [], set(), {}, "", False
        self._save_all, self._env_path, self._at = save_all, list(env_path), -1
        self._known = known                      # () -> what ${file} and the rest stand for now (for .vscode/tasks.json)
        self._remote = remote                    # () -> (huginn_remote or huginn_container, what, mount) when the project runs somewhere else
        self._lines = Lines(self)
        self._pending = []
        self._flush = QTimer(self, interval=60, singleShot=True)
        self._flush.timeout.connect(self._show)

    # ---- the project
    def set_root(self, root) -> None:
        self._root = Path(root) if root else None
        self.refresh()

    @Slot()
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
    tasks = Property("QVariantList", _get_tasks, notify=changed)
    lines = Property(QObject, lambda self: self._lines, constant=True)
    problems = Property("QVariantList", lambda self: self._problems, notify=changed)
    errors = Property(int, lambda self: sum(1 for p in self._problems if p["severity"] == 1), notify=changed)
    warnings = Property(int, lambda self: sum(1 for p in self._problems if p["severity"] == 2), notify=changed)
    running = Property(bool, lambda self: self._proc is not None, notify=changed)
    status = Property(str, lambda self: self._status, notify=changed)
    taskName = Property(str, lambda self: self._task["name"] if self._task else "", notify=changed)
    unrealRoot = Property(str, lambda self: unreal_root(uproject_of(self._root), self._cfg) if self._root and uproject_of(self._root) else "", notify=changed)
    godot = Property(str, lambda self: godot_command(self._root, self._cfg) if self._root else "", notify=changed)

    def _get_packs(self) -> list:
        return [{"name": name, "about": pack["about"], "ready": pack_ready(name)} for name, pack in TOOL_PACKS.items()]
    packs = Property("QVariantList", _get_packs, notify=changed)

    @Slot(str)
    def makeDefault(self, tid: str) -> None:
        """Build (Ctrl+Shift+B) runs this task in this project from now on."""
        if self._root and any(t["id"] == tid and t["command"] for t in self._tasks):
            self._cfg.setdefault("default", {})[str(self._root)] = tid
            save_config(self._cfg)
            self.changed.emit()

    @Slot(str, result=str)
    def setUnreal(self, folder: str) -> str:
        """Where Unreal Engine is. Returns "" when the folder is one, else why not."""
        if not unreal_valid(folder):
            return "That folder isn't an Unreal Engine: it should hold Engine/ and Setup.sh."
        self._cfg["unreal"] = str(Path(folder))
        save_config(self._cfg)
        self.refresh()
        return ""

    # ---- running
    @Slot()
    def runDefault(self) -> None:
        first = default_task(self._tasks, self._chosen())
        if first:
            self.run(first["id"])
        else:
            self.said.emit("This project has nothing to build yet. A Makefile, CMakeLists.txt, Cargo.toml, project.godot or .uproject is what Forge looks for." if self._root
                           else "Open a project folder first.", True)

    @Slot()
    def again(self) -> None:
        if self._task:
            self.run(self._task["id"])
        else:
            self.runDefault()

    @Slot(str)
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
        self._task, self._problems, self._seen, self._state, self._tail, self._stopped = task, [], set(), {}, "", False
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
        proc = QProcess(self)
        proc.setWorkingDirectory(str(self._root / task["cwd"]) if task.get("cwd") else str(self._root))
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PATH", os.pathsep.join([env.value("PATH", os.defpath)] + self._env_path + [str(Path.home() / ".cargo/bin"), str(Path.home() / ".local/bin")]))
        for key, value in (("TERM", "dumb"), ("CLICOLOR", "0"), ("NO_COLOR", "1"), ("CARGO_TERM_COLOR", "never"), ("FORCE_COLOR", "0")):
            env.insert(key, value)
        proc.setProcessEnvironment(env)
        proc.readyRead.connect(self._read)
        proc.finished.connect(self._done)
        proc.errorOccurred.connect(self._failed)
        self._proc = proc
        # (its own session: Stop reaches the compiler's children too, not only the shell)
        proc.start("setsid", ["bash", "-c", command])
        self.changed.emit()

    @Slot()
    def stop(self) -> None:
        proc = self._proc
        if proc is None:
            return
        self._stopped = True
        pid = int(proc.processId() or 0)
        if pid > 1:
            try:
                os.killpg(pid, signal.SIGTERM)
            except OSError:
                proc.terminate()
            QTimer.singleShot(3000, lambda: self._kill(proc, pid))

    def _kill(self, proc, pid: int) -> None:
        if self._proc is proc and pid > 1:
            try:
                os.killpg(pid, signal.SIGKILL)
            except OSError:
                proc.kill()

    def _read(self) -> None:
        if self._proc is None:
            return
        data = self._tail + bytes(self._proc.readAll()).decode(errors="replace")
        parts = data.split("\n")
        self._tail = parts.pop()
        if len(self._tail) > 20000:                                 # a tool that never ends its line
            parts.append(self._tail)
            self._tail = ""
        self._take(parts)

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
        if not self._flush.isActive():
            self._flush.start()

    def _show(self) -> None:
        rows, self._pending = self._pending, []
        self._lines.add(rows)
        self.changed.emit()

    def _failed(self, error) -> None:
        if error == QProcess.ProcessError.FailedToStart:           # (no bash or setsid: anything else ends through _done)
            self._finish(-1, True)

    def _done(self, code: int, status) -> None:
        self._finish(code, status != QProcess.ExitStatus.NormalExit and not self._stopped)

    def _finish(self, code: int, crashed: bool) -> None:
        proc = self._proc
        if proc is None:
            return
        self._read()
        if self._tail:
            self._take([self._tail])
            self._tail = ""
        self._proc = None
        proc.deleteLater()
        self._flush.stop()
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

    @Slot(int)
    def open(self, row: int) -> None:
        """Go to the place a line of the output names."""
        if 0 <= row < len(self._lines.rows) and self._lines.rows[row]["path"]:
            r = self._lines.rows[row]
            self.goTo.emit(r["path"], r["line"], r["col"])

    @Slot(int)
    def openProblem(self, i: int) -> None:
        if 0 <= i < len(self._problems):
            p = self._problems[i]
            self.goTo.emit(p["path"], p["line"], p["col"])

    @Slot(int)
    def step(self, way: int) -> None:
        """F8 and Shift+F8: the next (1) or previous (-1) error, round and round."""
        errors = [p for p in self._problems if p["severity"] == 1] or self._problems
        if not errors:
            return
        self._at = (self._at + (1 if way >= 0 else -1)) % len(errors) if self._at >= 0 or way >= 0 else len(errors) - 1
        p = errors[self._at]
        self.goTo.emit(p["path"], p["line"], p["col"])

    @Slot()
    def clear(self) -> None:
        if self._proc is None:
            self._lines.clear()
            self._problems, self._seen, self._status = [], set(), ""
            self.changed.emit()
