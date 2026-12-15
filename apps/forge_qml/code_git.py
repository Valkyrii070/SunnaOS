"""Forge: Git status, staging and commits."""
from pathlib import Path
from PySide6.QtCore import Slot
from forge_core.workspace import Workspace
from .code_document import Doc
from .workspace_fields import workspace_field


class GitMixin:
    _branch = workspace_field("_branch")
    _changes = workspace_field("_changes")
    _git = workspace_field("_git")
    _repos = workspace_field("_repos")
    _ahead = workspace_field("_ahead")
    _busy = workspace_field("_busy")
    _vcs = workspace_field("_vcs")
    _vcs_seq = workspace_field("_vcs_seq")
    _vcs_shown = workspace_field("_vcs_shown")
    _locks_shown = workspace_field("_locks_shown")
    _lfs_counted = workspace_field("_lfs_counted")
    _git_asking = workspace_field("_git_asking")

    # ---------------------------------------------------------------- Git
    @Slot()
    @staticmethod
    def _git_status(root: Path):
        return Workspace._git_status(root)

    def _git_far(self) -> None:
        return self._workspace._git_far()

    def refreshGit(self, got=None) -> None:
        return self._workspace.refreshGit(got)

    def _status_of(self, folder: Path):
        return self._workspace._status_of(folder)

    def _other_repos(self) -> list:
        return self._workspace._other_repos()

    def _marks(self, d: Doc) -> None:
        return self._workspace._marks(d)

    def _found(self, d: Doc) -> list:
        return self._workspace._found(d)

    def _live_marks(self) -> None:
        return self._workspace._live_marks()

    @Slot(int, int, int, result=int)
    def changeNear(self, i: int, line: int, way: int) -> int:
        return self._workspace.changeNear(i, line, way)

    @Slot(int, int, result="QVariantMap")
    def putBack(self, i: int, line: int) -> dict:
        return self._workspace.putBack(i, line)

    @Slot(int, int, int, str, result="QVariantMap")
    def lineEdit(self, i: int, a: int, b: int, how: str) -> dict:
        return self._workspace.lineEdit(i, a, b, how)

    @Slot(str, bool, result="QVariantList")
    def diff(self, rel: str, staged: bool) -> list:
        return self._workspace.diff(rel, staged)

    def _git_do(self, *args, then_say: str = "") -> str:
        return self._workspace._git_do(*args, then_say=then_say)

    @Slot(str, result=str)
    def stage(self, rel: str) -> str:
        return self._workspace.stage(rel)

    @Slot(str, result=str)
    def unstage(self, rel: str) -> str:
        return self._workspace.unstage(rel)

    @Slot(result=str)
    def stageAll(self) -> str:
        return self._workspace.stageAll()

    @Slot(str, result=str)
    def discard(self, rel: str) -> str:
        return self._workspace.discard(rel)

    @Slot(str, result=str)
    def commit(self, message: str) -> str:
        return self._workspace.commit(message)

    @Slot(str, result=str)
    def commitAll(self, message: str) -> str:
        return self._workspace.commitAll(message)
