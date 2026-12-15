"""The first-day checklist in the Forge window."""
from PySide6.QtCore import QObject, Property, Signal, Slot


class StudioSetup(QObject):
    changed = Signal()
    said = Signal(str, bool)
    wantsTerminal = Signal(str)
    _done = Signal(object)

    def __init__(self, code, parent=None):
        super().__init__(parent)
        self._model = code._workspace.studio
        self._model.changed.connect(self.changed.emit)
        self._model.said.connect(self.said.emit)
        self._model.wantsTerminal.connect(self.wantsTerminal.emit)
        self._model.delivered.connect(self._done.emit)
        self.destroyed.connect(self._model.dispose)

    _clone = property(lambda self: self._model._clone)
    _proc = property(lambda self: self._model._proc)

    @Slot()
    def refresh(self) -> None:
        return self._model.refresh()
    state = Property("QVariantMap", lambda self: self._model.state, notify=changed)

    @Slot(str)
    def pick(self, step: str) -> None:
        return self._model.pick(step)

    @Slot()
    def skip(self) -> None:
        return self._model.skip()

    @Slot(str)
    def skipStep(self, step: str) -> None:
        return self._model.skipStep(step)

    @Slot(str)
    def unskipStep(self, step: str) -> None:
        return self._model.unskipStep(step)

    @Slot()
    def reopen(self) -> None:
        return self._model.reopen()

    @Slot()
    def close(self) -> None:
        return self._model.close()

    @Slot(str, str, result=str)
    def saveGit(self, name: str, email: str) -> str:
        return self._model.saveGit(name, email)

    @Slot(str, str, result=str)
    def clone(self, url: str, into: str) -> str:
        return self._model.clone(url, into)

    @Slot()
    def cancelClone(self) -> None:
        return self._model.cancelClone()

    @Slot()
    def cloneInTerminal(self) -> None:
        return self._model.cloneInTerminal()

    @Slot()
    def openCloned(self) -> None:
        return self._model.openCloned()

    @Slot(str, str, result=str)
    def newProject(self, name: str, into: str) -> str:
        return self._model.newProject(name, into)

    @Slot()
    def getGodot(self) -> None:
        return self._model.getGodot()

    @Slot(result=str)
    def addBudget(self) -> str:
        return self._model.addBudget()
