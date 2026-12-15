"""Forge: file history and blame."""
from PySide6.QtCore import Slot
import huginn_code_more as more

from .code_document import Doc
from forge_core.git_data import diff_rows


class HistoryMixin:
    # ---------------------------------------------------------------- a file's history
    @Slot(int, result="QVariantList")
    def historyOf(self, i: int) -> list:
        return more.history_list(self._docs[i].path) if 0 <= i < len(self._docs) else []

    @Slot(int, str, result="QVariantList")
    def historyDiff(self, i: int, ident: str) -> list:
        """The changes from a kept version to the text now, as rows for the diff sheet."""
        old = more.history_read(self._docs[i].path, ident) if 0 <= i < len(self._docs) else None
        return diff_rows(more.history_diff(old, self._docs[i].text)) if old is not None else []

    @Slot(int, str, result=bool)
    def historyRestore(self, i: int, ident: str) -> bool:
        """Put a kept version's text back in the editor (not saved until you save; undo brings back what was there)."""
        old = more.history_read(self._docs[i].path, ident) if 0 <= i < len(self._docs) else None
        if old is None or self._docs[i].read_only:
            return False
        if old != self._docs[i].text:
            self._edit_text(i, [[0, len(self._docs[i].text), old.replace("\r\n", "\n")]])
        return True

    def _guess_definition(self, d: Doc, line: int, col: int, show=None) -> None:
        return self._workspace._guess_definition(d, line, col, show)

    @Slot(int, int, int)
    def hover(self, i: int, line: int, col: int, before: str = "") -> None:
        return self._workspace.hover(i, line, col, before)

    @Slot(int, int, int)
    def restAt(self, i: int, line: int, col: int) -> None:
        return self._workspace.restAt(i, line, col)

    def _hovered(self, expr: str, value: str) -> None:
        return self._workspace._hovered(expr, value)

    @Slot(int)
    def format(self, i: int, then=None) -> None:
        return self._workspace.format(i, then)



    # ---------------------------------------------------------------- blame and history
    @Slot(int, result="QVariantList")
    def blame(self, i: int) -> list:
        return self._workspace.blame(i)

    @Slot(int, result=str)
    def relOf(self, i: int) -> str:
        return self._workspace.relOf(i)

    @Slot(str, result="QVariantList")
    def history(self, rel: str) -> list:
        return self._workspace.history(rel)

    @Slot(str, str, result="QVariantList")
    def commitRows(self, sha: str, rel: str) -> list:
        return self._workspace.commitRows(sha, rel)

    @Slot(str, result="QVariantMap")
    def commitInfo(self, sha: str) -> dict:
        return self._workspace.commitInfo(sha)
