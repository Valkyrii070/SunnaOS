"""Forge: development containers."""
from PySide6.QtCore import Slot


class ContainersMixin:
    # ---------------------------------------------------------------- a dev container (.devcontainer/devcontainer.json)
    def _place(self) -> tuple:
        return self._workspace._place()

    def _place_paths(self) -> tuple:
        return self._workspace._place_paths()


    def _box_found(self) -> None:
        return self._workspace._box_found()

    @Slot(result=str)
    def containerOpen(self) -> str:
        return self._workspace.containerOpen()

    def _box_check(self) -> None:
        return self._workspace._box_check()

    @Slot(bool)
    def containerStop(self, remove: bool = False) -> None:
        return self._workspace.containerStop(remove)

    @Slot()
    def containerShell(self) -> None:
        return self._workspace.containerShell()
