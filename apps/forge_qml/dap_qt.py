"""Qt signals for the debug adapter connection."""
from PySide6.QtCore import Property, QObject, Signal, Slot

from forge_core.dap import DapSession, DebuggerModel
from .qt_loop import QtLoop


class DapClient(DapSession, QObject):
    event = Signal(str, "QVariantMap")
    gone = Signal()

    def __init__(self, argv: list, cwd: str, parent=None):
        super().__init__(parent)
        self._start(QtLoop(self), argv, cwd)
        self.destroyed.connect(self.proc.dispose)

    def stop(self):
        super().stop()
        self.deleteLater()


class Debugger(DebuggerModel, QObject):
    """Keep the existing Qt surface while the core owns all debugger state."""
    changed = Signal()
    printed = Signal()
    said = Signal(str, bool)
    landed = Signal(str, int)                 # file, line (0-based): show it in the editor
    hovered = Signal(str, str)                # an expression under the pointer, what it holds

    def __init__(self, parent=None):
        super().__init__(parent)
        self._setup(QtLoop(self))

    def _make_client(self, argv, cwd):
        return DapClient(argv, cwd, self)

    def _make_process(self):
        proc = super()._make_process()
        self.destroyed.connect(proc.dispose)
        return proc

    state = Property(str, DebuggerModel.state.fget, notify=changed)
    active = Property(bool, DebuggerModel.active.fget, notify=changed)
    attached = Property(bool, DebuggerModel.attached.fget, notify=changed)
    adapter = Property(str, DebuggerModel.adapter.fget, notify=changed)
    reason = Property(str, DebuggerModel.reason.fget, notify=changed)
    frames = Property("QVariantList", DebuggerModel.frames.fget, notify=changed)
    frame = Property(int, DebuggerModel.frame.fget, notify=changed)
    variables = Property("QVariantList", DebuggerModel.variables.fget, notify=changed)
    console = Property("QVariantList", DebuggerModel.console.fget, notify=printed)
    output = Property("QVariantList", DebuggerModel.output.fget, notify=printed)       # the same, for QML (where "console" is taken)
    whereFile = Property(str, DebuggerModel.whereFile.fget, notify=changed)
    whereLine = Property(int, DebuggerModel.whereLine.fget, notify=changed)
    threads = Property("QVariantList", DebuggerModel.threads.fget, notify=changed)
    thread = Property(int, DebuggerModel.thread.fget, notify=changed)
    exception = Property(str, DebuggerModel.exception.fget, notify=changed)
    watches = Property("QVariantList", DebuggerModel.watches.fget, notify=changed)
    exceptionFilters = Property("QVariantList", DebuggerModel.exceptionFilters.fget, notify=changed)
    functionBreakpoints = Property("QVariantList", DebuggerModel.functionBreakpoints.fget, notify=changed)
    canSetValue = Property(bool, DebuggerModel.canSetValue.fget, notify=changed)
    hoverExpression = Property(str, DebuggerModel.hoverExpression.fget, notify=changed)
    hoverValue = Property(str, DebuggerModel.hoverValue.fget, notify=changed)

    @Slot(bool)
    def enableAll(self, on: bool) -> None:
        super().enableAll(on)

    @Slot()
    def removeAll(self) -> None:
        super().removeAll()

    @Slot(str)
    def addFunction(self, name: str) -> None:
        super().addFunction(name)

    @Slot(int, bool)
    def enableFunction(self, i: int, on: bool) -> None:
        super().enableFunction(i, on)

    @Slot(int)
    def removeFunction(self, i: int) -> None:
        super().removeFunction(i)

    @Slot(str, bool)
    def chooseException(self, filter_id: str, on: bool) -> None:
        super().chooseException(filter_id, on)

    @Slot(str)
    def addWatch(self, expression: str) -> None:
        super().addWatch(expression)

    @Slot(int, str)
    def editWatch(self, i: int, expression: str) -> None:
        super().editWatch(i, expression)

    @Slot(int)
    def removeWatch(self, i: int) -> None:
        super().removeWatch(i)

    @Slot(int)
    def expandWatch(self, i: int) -> None:
        super().expandWatch(i)

    @Slot(str)
    def hover(self, expression: str) -> None:
        super().hover(expression)

    @Slot(int)
    def pickThread(self, thread_id: int) -> None:
        super().pickThread(thread_id)

    @Slot(int, str, str)
    def setValue(self, parent: int, name: str, value: str) -> None:
        super().setValue(parent, name, value)

    @Slot()
    def stop(self, quiet: bool = False) -> None:
        super().stop(quiet)

    @Slot()
    def restart(self) -> None:
        super().restart()

    @Slot(int)
    def selectFrame(self, frame_id: int) -> None:
        super().selectFrame(frame_id)

    @Slot(int)
    def expand(self, ref: int) -> None:
        super().expand(ref)

    @Slot()
    def resume(self) -> None:
        super().resume()

    @Slot()
    def stepOver(self) -> None:
        super().stepOver()

    @Slot()
    def stepIn(self) -> None:
        super().stepIn()

    @Slot()
    def stepOut(self) -> None:
        super().stepOut()

    @Slot()
    def pause(self) -> None:
        super().pause()

    @Slot(str)
    def evaluate(self, expression: str) -> None:
        super().evaluate(expression)

    @Slot()
    def clearConsole(self) -> None:
        super().clearConsole()
