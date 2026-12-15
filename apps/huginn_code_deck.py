"""Steam Deck pairing and status signals for the Forge window."""
from PySide6.QtCore import Property, QObject, Signal, Slot
from forge_core.deck import DeckSideModel
from forge_qml.qt_loop import QtLoop


class DeckSide(DeckSideModel, QObject):
    changed = Signal()
    said = Signal(str, bool)
    wantsTerminal = Signal(str)                           # ssh-copy-id, for you to type the Deck's password into
    _done = Signal(object)

    def __init__(self, code, parent=None):
        super().__init__(parent)
        self._setup(QtLoop(self), code)
        self._done.connect(lambda fn: fn())

    def _post(self, fn):
        self._done.emit(fn)

    decks = Property("QVariantList", DeckSideModel.decks.fget, notify=changed)
    pairing = Property("QVariantMap", DeckSideModel.pairing.fget, notify=changed)
    running = Property("QVariantMap", DeckSideModel.running.fget, notify=changed)

    @Slot(str, str, int, bool)
    def pair(self, host: str, user: str, port: int, own: bool) -> None:
        return DeckSideModel.pair(self, host, user, port, own)

    @Slot()
    def cancelPairing(self) -> None:
        return DeckSideModel.cancelPairing(self)

    @Slot()
    def checkAll(self) -> None:
        return DeckSideModel.checkAll(self)

    @Slot(str)
    def check(self, name: str) -> None:
        return DeckSideModel.check(self, name)

    @Slot(str)
    def makeDefault(self, name: str) -> None:
        return DeckSideModel.makeDefault(self, name)

    @Slot(str)
    def forget(self, name: str) -> None:
        return DeckSideModel.forget(self, name)

    @Slot()
    def stop(self) -> None:
        return DeckSideModel.stop(self)
