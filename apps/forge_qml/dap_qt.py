"""Qt signals for the debug adapter connection."""
from PySide6.QtCore import QObject, Signal

from forge_core.dap import DapSession
from .qt_loop import QtLoop


class DapClient(DapSession, QObject):
    event = Signal(str, "QVariantMap")
    gone = Signal()

    def __init__(self, argv: list, cwd: str, parent=None):
        super().__init__(parent)
        self._start(QtLoop(self), argv, cwd)
        self.destroyed.connect(self.proc.dispose)
