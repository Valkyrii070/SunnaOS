"""Forge: rename, references and workspace edits."""
from PySide6.QtCore import Slot

from .code_document import Doc
from forge_core.workspace import Workspace
from forge_core.editor_api import submit


class EditsMixin:
    # ---------------------------------------------------------------- rename and references
    def _word_at(self, d: Doc, line: int, col: int) -> str:
        return self._workspace._word_at(d, line, col)

    @Slot(int, int, int, result=str)
    def wordAt(self, i: int, line: int, col: int) -> str:
        return self._workspace.wordAt(i, line, col)

    @Slot(int, int, int)
    def references(self, i: int, line: int, col: int) -> None:
        return self._workspace.references(i, line, col)

    def _show_refs(self, name: str, hits: list, exact: bool) -> None:
        return self._workspace._show_refs(name, hits, exact)

    @Slot(int, int, int, str)
    def renameSymbol(self, i: int, line: int, col: int, new: str) -> None:
        return self._workspace.renameSymbol(i, line, col, new)

    def _once_ready(self, client, then, otherwise, wait: int = 8000) -> None:
        return self._workspace._once_ready(client, then, otherwise, wait)

    def _edit_target(self, path) -> str:
        return self._workspace._edit_target(path)

    @staticmethod
    def _disk_moved(d: Doc) -> bool:
        return Workspace._disk_moved(d)

    def apply_edits(self, edits: dict, server: bool = False) -> int:
        return self._workspace.apply_edits(edits, server)

    # ================================================================ round four
    def _doc_edit(self, d: Doc, edits: list, qt_offsets: bool = False, join: bool = False) -> bool | None:
        return submit(d, edits, qt_offsets=qt_offsets, join=join)

    def _edit_text(self, i: int, edits: list):
        d = self._docs[i]
        result = self._doc_edit(d, edits)
        if result is not None:
            return result
        text = d.text
        for a, b, t in sorted(edits, key=lambda e: (e[0], e[1]), reverse=True):
            text = text[:a] + t + text[b:]
        self.edit(i, text)
        self.textLoaded.emit(i)
        self._changed()

    @Slot(int, "QVariantList", bool)
    def multiEdit(self, i: int, edits, join: bool = False) -> None:
        """Several cursors typing at once: one undo step for all of them (offsets as the editor counts them); a word
        typed at all of them is one step too."""
        if 0 <= i < len(self._docs):
            raw = edits.toVariant() if hasattr(edits, "toVariant") else edits
            if not isinstance(raw, (list, tuple)) or not all(isinstance(e, (list, tuple)) and len(e) == 3 for e in raw):
                return                                     # (each edit is [start, end, text])
            edits = [list(e) for e in raw]
            if not all(isinstance(a, (int, float)) and isinstance(b, (int, float)) and isinstance(t, str) for a, b, t in edits):
                return
            if getattr(self._docs[i], "cut", False):           # (offsets into the cut text the editor shows: not the file's)
                return
            if self._doc_edit(self._docs[i], edits, qt_offsets=True, join=join) is None:
                d = self._docs[i]
                edits = [(d.python_index(int(a)), d.python_index(int(b)), t) for a, b, t in edits]
                self._edit_text(i, edits)
