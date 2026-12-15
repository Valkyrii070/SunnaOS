"""Qt build output and the window interface for workspace tasks."""
from PySide6.QtCore import QAbstractListModel, QByteArray, QModelIndex, QObject, Qt, Property, Signal, Slot

from forge_core.builder import BuildTasks
from forge_core.build import OUTPUT_LIMIT, godot_trust_text
from .qt_loop import QtLoop

__all__ = ["Builder", "Lines", "godot_trust_text"]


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

    def __init__(self, parent=None, save_all=None, env_path: list = (), known=None, remote=None, decorate=None, trust=None, *, model=None):
        super().__init__(parent)
        self._model = model or BuildTasks(QtLoop(self), save_all, env_path, known, remote, decorate, trust)
        self._lines = Lines(self)
        self._model.lines.added.connect(self._lines.add)
        self._model.lines.cleared.connect(self._lines.clear)
        self._model.changed.connect(self.changed.emit)
        self._model.said.connect(self.said.emit)
        self._model.goTo.connect(self.goTo.emit)
        self._model.finished.connect(self.finished.emit)
        self._model.wantsTools.connect(self.wantsTools.emit)
        self.destroyed.connect(self._model.dispose)

    _tell_signin = BuildTasks._tell_signin
    _cfg = property(lambda self: self._model._cfg)
    _proc = property(lambda self: self._model._proc)
    _decorate = property(lambda self: self._model._decorate)
    _tasks = property(lambda self: self._model._tasks)

    def set_root(self, root) -> None:
        return self._model.set_root(root)

    @Slot()
    def refresh(self) -> None:
        return self._model.refresh()
    tasks = Property("QVariantList", lambda self: self._model.tasks, notify=changed)
    lines = Property(QObject, lambda self: self._lines, constant=True)
    problems = Property("QVariantList", lambda self: self._model.problems, notify=changed)
    errors = Property(int, lambda self: self._model.errors, notify=changed)
    warnings = Property(int, lambda self: self._model.warnings, notify=changed)
    running = Property(bool, lambda self: self._model.running, notify=changed)
    status = Property(str, lambda self: self._model.status, notify=changed)
    taskName = Property(str, lambda self: self._model.taskName, notify=changed)
    unrealRoot = Property(str, lambda self: self._model.unrealRoot, notify=changed)
    godot = Property(str, lambda self: self._model.godot, notify=changed)
    packs = Property("QVariantList", lambda self: self._model.packs, notify=changed)

    @Slot(str)
    def makeDefault(self, tid: str) -> None:
        return self._model.makeDefault(tid)

    @Slot(str, result=str)
    def setUnreal(self, folder: str) -> str:
        return self._model.setUnreal(folder)

    @Slot()
    def runDefault(self) -> None:
        return self._model.runDefault()

    @Slot()
    def again(self) -> None:
        return self._model.again()

    @Slot(str)
    def run(self, tid: str) -> None:
        return self._model.run(tid)

    @Slot()
    def stop(self) -> None:
        return self._model.stop()

    def output(self, limit: int = 6000) -> str:
        return self._model.output(limit)

    def task_group(self) -> str:
        return self._model.task_group()

    def was_stopped(self) -> bool:
        return self._model.was_stopped()

    @Slot(int)
    def open(self, row: int) -> None:
        return self._model.open(row)

    @Slot(int)
    def openProblem(self, i: int) -> None:
        return self._model.openProblem(i)

    @Slot(int)
    def step(self, way: int) -> None:
        return self._model.step(way)

    @Slot()
    def clear(self) -> None:
        return self._model.clear()
