"""Forge: Git LFS, Perforce and branches."""
from PySide6.QtCore import Slot
from forge_core.workspace import Workspace
from .code_document import Doc


class VersionControlMixin:
    # ---- large files and locks (Git LFS), and Perforce: huginn_vcs.py does the asking
    def _vcs_refresh(self, network: bool = True, wait: bool = False) -> None:
        return self._workspace._vcs_refresh(network, wait)

    def _vcs_after(self, res) -> None:
        return self._workspace._vcs_after(res)

    def _lfs_rel(self, path: str) -> str:
        return self._workspace._lfs_rel(path)

    def _guard(self, d: Doc) -> None:
        return self._workspace._guard(d)

    def _claim_ask(self, d: Doc) -> tuple:
        return self._workspace._claim_ask(d)

    def _claim_took(self, d: Doc, kind: str, why: str) -> str:
        return self._workspace._claim_took(d, kind, why)

    def _claim_now(self, d: Doc) -> str:
        return self._workspace._claim_now(d)

    def _claim_soon(self, d: Doc) -> None:
        return self._workspace._claim_soon(d)

    def _vcs_note(self, d: Doc) -> dict:
        return self._workspace._vcs_note(d)


    def _vcs_view(self) -> dict:
        return self._workspace._vcs_view()

    def _vcs_busy(self, what: str, work, done) -> None:
        return self._workspace._vcs_busy(what, work, done)

    @Slot(result="QVariantList")
    def lfsSuggest(self) -> list:
        return self._workspace.lfsSuggest()

    @Slot("QVariantList", result=str)
    def setUpLfs(self, patterns: list) -> str:
        return self._workspace.setUpLfs(patterns)

    @Slot(str)
    def lfsDownload(self, rel: str) -> None:
        return self._workspace.lfsDownload(rel)

    def _lock_target(self, rel: str):
        return self._workspace._lock_target(rel)

    @Slot(str, result=str)
    def lockFile(self, rel: str) -> str:
        return self._workspace.lockFile(rel)

    @Slot(str, bool, result=str)
    def unlockFile(self, rel: str, force: bool) -> str:
        return self._workspace.unlockFile(rel, force)

    @Slot(str, result=bool)
    def isLockable(self, rel: str) -> bool:
        return self._workspace.isLockable(rel)

    @Slot()
    def refreshLocks(self) -> None:
        return self._workspace.refreshLocks()

    @Slot(int, result=str)
    def claimFile(self, i: int) -> str:
        return self._workspace.claimFile(i)

    # Perforce
    @Slot(str, str, result=str)
    def p4Do(self, verb: str, rel: str) -> str:
        return self._workspace.p4Do(verb, rel)

    @Slot()
    def p4Sync(self) -> None:
        return Workspace.p4Sync(self)

    @Slot(str, str, result=str)
    def p4Submit(self, description: str, change: str) -> str:
        return Workspace.p4Submit(self, description, change)

    @Slot(bool, result="QVariantList")
    def p4Reconcile(self, apply: bool) -> list:
        return self._workspace.p4Reconcile(apply)

    @Slot(str, result="QVariantList")
    def p4Diff(self, rel: str) -> list:
        return self._workspace.p4Diff(rel)

    # ---- branches: what's there, switch, start a new one, delete one that's merged
    @Slot(result="QVariantList")
    def branches(self) -> list:
        return self._workspace.branches()

    @Slot(str, result=str)
    def switchBranch(self, name: str) -> str:
        return self._workspace.switchBranch(name)

    @staticmethod
    def _why_not_switch(got: str) -> str:
        return Workspace._why_not_switch(got)

    @Slot(str, result=str)
    def newBranch(self, name: str) -> str:
        return self._workspace.newBranch(name)

    @Slot(str, result=str)
    def deleteBranch(self, name: str) -> str:
        return self._workspace.deleteBranch(name)

    @Slot()
    def initRepo(self) -> None:
        return self._workspace.initRepo()

    @Slot(str)
    def sync(self, what: str) -> None:
        return self._workspace.sync(what)
