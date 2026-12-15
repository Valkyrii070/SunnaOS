"""Kernel signals and process lifetime for a notebook window."""
from PySide6.QtCore import QObject, Signal
from forge_core import kernel
from .qt_loop import QtLoop


class Kernel(kernel.KernelSession, QObject):
    said = Signal(dict)
    idle = Signal()
    gone = Signal(str)

    def __init__(self, folder: str, python: str = "", parent=None):
        super().__init__(parent)
        self._setup(QtLoop(self), folder, python)

    def _make_process(self):
        proc = super()._make_process()
        self.destroyed.connect(proc.dispose)
        return proc
