"""Forge: workspace folders and remote connections."""
from pathlib import Path
from PySide6.QtCore import Slot



class WorkspaceMixin:
    # ---------------------------------------------------------------- finding things
    def _files_of(self, root) -> list:
        return self._workspace._files_of(root)

    def _active_files(self) -> list:
        return self._workspace._active_files()

    def _all_files(self) -> list:
        return self._workspace._all_files()

    # ---------------------------------------------------------------- a workspace: several folders open at once
    # One of them is the working folder: Git, Build, Run, the debugger, tasks and the project's settings are its.
    # It follows the file you are in. The Files list shows them all; quick open and search look in them all.
    def _root_names(self) -> dict:
        return self._workspace._root_names()

    def _abs(self, rel: str) -> Path:
        return self._workspace._abs(rel)

    def _name_of(self, path: str) -> str:
        return self._workspace._name_of(path)

    def _follow(self, path: str) -> None:
        return self._workspace._follow(path)

    def _set_active(self, root: Path) -> None:
        return self._workspace._set_active(root)


    @Slot(str, result=str)
    def addFolder(self, path: str) -> str:
        return self._workspace.addFolder(path)

    @Slot(str, result=str)
    def removeFolder(self, path: str) -> str:
        return self._workspace.removeFolder(path)

    @Slot(str, result=str)
    def saveWorkspace(self, path: str) -> str:
        return self._workspace.saveWorkspace(path)

    # ---------------------------------------------------------------- another computer, over SSH
    def _remote_of(self, root=None) -> tuple:
        return self._workspace._remote_of(root)



    @Slot(str, result=str)
    def remoteConnect(self, target: str) -> str:
        return self._workspace.remoteConnect(target)

    def _remote_check(self) -> None:
        return self._workspace._remote_check()

    @Slot()
    def remoteDisconnect(self) -> None:
        return self._workspace.remoteDisconnect()

    @Slot()
    def remoteShell(self) -> None:
        return self._workspace.remoteShell()
