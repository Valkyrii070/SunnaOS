"""Qt interface to the workspace release settings and checks."""
from PySide6.QtCore import Property, QObject, Signal, Slot
from forge_core.shipping import ShippingModel
from forge_qml.qt_loop import QtLoop


class Shipping(ShippingModel, QObject):
    changed = Signal()
    said = Signal(str, bool)
    wantsTask = Signal(str)                    # a Build panel task to run: "ship:itch", "ship:steam", "ship:all", "ship:check"
    wantsTerminal = Signal(str)                # a command for you to finish in the terminal (signing in)
    _back = Signal(object)

    def __init__(self, root_of, demo: bool = False, parent=None):
        super().__init__(parent)
        self._setup(QtLoop(self), root_of, demo)
        self._back.connect(lambda fn: fn())

    def _post(self, fn):
        self._back.emit(fn)


    @Slot()
    def refresh(self) -> None:
        return ShippingModel.refresh(self)
    config = Property("QVariantMap", ShippingModel.config.fget, notify=changed)
    tools = Property("QVariantMap", ShippingModel.tools.fget, notify=changed)
    suggest = Property("QVariantList", ShippingModel.suggest.fget, notify=changed)
    releases = Property("QVariantList", ShippingModel.releases.fget, notify=changed)
    checks = Property("QVariantList", ShippingModel.checks.fget, notify=changed)
    version = Property(str, ShippingModel.version.fget, notify=changed)
    notes = Property(str, ShippingModel.notes.fget, notify=changed)
    tag = Property(bool, ShippingModel.tag.fget, notify=changed)
    busy = Property(str, ShippingModel.busy.fget, notify=changed)
    ready = Property("QVariantMap", ShippingModel.ready.fget, notify=changed)

    @Slot("QVariantMap")
    def setConfig(self, cfg: dict) -> None:
        return ShippingModel.setConfig(self, cfg)

    @Slot(str)
    def setLogin(self, name: str) -> None:
        return ShippingModel.setLogin(self, name)

    @Slot(str, str, bool)
    def setNext(self, version: str, notes: str, tag: bool) -> None:
        return ShippingModel.setNext(self, version, notes, tag)

    @Slot(str)
    def setSdk(self, folder: str) -> None:
        return ShippingModel.setSdk(self, folder)

    @Slot()
    def lookOver(self) -> None:
        return ShippingModel.lookOver(self)

    @Slot()
    def getButler(self) -> None:
        return ShippingModel.getButler(self)

    @Slot()
    def getSteamcmd(self) -> None:
        return ShippingModel.getSteamcmd(self)

    @Slot()
    def signInItch(self) -> None:
        return ShippingModel.signInItch(self)

    @Slot()
    def signInSteam(self) -> None:
        return ShippingModel.signInSteam(self)

    @Slot()
    def signedIn(self) -> None:
        return ShippingModel.signedIn(self)

    @Slot(str)
    def ship(self, to: str) -> None:
        return ShippingModel.ship(self, to)
