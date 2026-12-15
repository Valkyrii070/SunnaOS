"""Forge: launch configurations and debugger attachment."""
from PySide6.QtCore import Slot


class LaunchMixin:
    # ---------------------------------------------------------------- what Visual Studio Code left in the project
    def _read_project(self) -> None:
        return self._workspace._read_project()

    def _vs_vars(self) -> dict:
        return self._workspace._vs_vars()


    @Slot(str)
    def startLaunch(self, name: str) -> None:
        return self._workspace.startLaunch(name)

    # ---------------------------------------------------------------- attaching to a running program

    @Slot(str, result="QVariantList")
    def runningPrograms(self, like: str) -> list:
        return self._workspace.runningPrograms(like)


    @Slot(result=str)
    def godotAttachNote(self) -> str:
        return self._workspace.godotAttachNote()

    @Slot()
    def attachGodot(self) -> None:
        return self._workspace.attachGodot()

    @Slot(int, str)
    def attachTo(self, pid: int, config: str = "") -> None:
        return self._workspace.attachTo(pid, config)

    def _attach(self, cfg: dict) -> None:
        return self._workspace._attach(cfg)

    def _launch(self, cfg: dict) -> None:
        return self._workspace._launch(cfg)
