"""Forge: suggestions, selection and hierarchy."""
from PySide6.QtCore import Slot

from .code_document import Doc


class CompletionMixin:
    # ---------------------------------------------------------------- which suggestion is likeliest
    # Each suggestion carries what the editor needs to put the likeliest first as you type (Code.qml, filterOffer):
    # how often the word is already in the file (freq), how near its nearest use is to the cursor in lines (near),
    # and how lately you picked it (recent: 1 for the last pick, falling away over the last 200). The editor adds
    # how well it matches what's typed (the same case at the start, any case, then the capitals or parts of the name).

    def _ranked(self, d: Doc, line: int, items: list, lines: list = None) -> list:
        return self._workspace._ranked(d, line, items, lines)

    def _picks(self) -> list:
        return self._workspace._picks()

    @Slot(str)
    def picked(self, label: str) -> None:
        return self._workspace.picked(label)

    # ---------------------------------------------------------------- beside a suggestion: what it is, and what it brings
    def _comp_item(self, i: int, key: str):
        return self._workspace._comp_item(i, key)

    def _resolved(self, it: dict, c, then) -> None:
        return self._workspace._resolved(it, c, then)

    @Slot(int, str)
    def describe(self, i: int, key: str) -> None:
        return self._workspace.describe(i, key)

    @Slot(int, str)
    def completionPicked(self, i: int, key: str) -> None:
        return self._workspace.completionPicked(i, key)

    @Slot(int, str, result=bool)
    def isTrigger(self, i: int, ch: str) -> bool:
        return self._workspace.isTrigger(i, ch)

    @Slot(int, str, result=bool)
    def helperCan(self, i: int, what: str) -> bool:
        return self._workspace.helperCan(i, what)

    # ---------------------------------------------------------------- expand the selection (Shift+Alt+Right)

    @Slot(int, int, int)
    def askSelectionRanges(self, i: int, line: int, col: int) -> None:
        return self._workspace.askSelectionRanges(i, line, col)

    # ---------------------------------------------------------------- call and type hierarchy

    def _hier_row(self, item: dict, depth: int, at: dict = None) -> dict:
        return self._workspace._hier_row(item, depth, at)


    @Slot(int, int, int, str)
    def showHierarchy(self, i: int, line: int, col: int, what: str) -> None:
        return self._workspace.showHierarchy(i, line, col, what)

    @Slot(str)
    def expandHierarchy(self, key: str) -> None:
        return self._workspace.expandHierarchy(key)

    @Slot()
    def flipHierarchy(self) -> None:
        return self._workspace.flipHierarchy()

    @Slot()
    def closeHierarchy(self) -> None:
        return self._workspace.closeHierarchy()
