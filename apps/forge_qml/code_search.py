"""Forge search and replacement notifications."""
from PySide6.QtCore import Slot
from forge_core.search_files import search_files
from forge_core.workspace import Workspace
from .workspace_fields import workspace_field


def search_project(*args, **kwargs):
    return search_files(*args, **kwargs)


class SearchMixin:
    _results = workspace_field("_results")
    _searching = workspace_field("_searching")
    _query = workspace_field("_query")
    _searched = workspace_field("_searched")
    _asked = workspace_field("_asked")
    _rep = workspace_field("_rep")
    _rep_plan = workspace_field("_rep_plan")
    _rep_thread = workspace_field("_rep_thread")
    _rep_stop = workspace_field("_rep_stop")
    _rep_told = workspace_field("_rep_told")
    _results_title = workspace_field("_results_title")
    _scope = workspace_field("_scope")
    _rep_said = workspace_field("_rep_said")

    @Slot(str, result="QVariantList")
    def quickOpen(self, query: str) -> list:
        return self._workspace.quickOpen(query)

    @Slot(str, int, int)
    def openRel(self, rel: str, line: int = -1, col: int = 0) -> None:
        return self._workspace.openRel(rel, line, col)

    @Slot(str, str, bool, bool)
    def setSearchScope(self, include: str, exclude: str, open_only: bool, preserve: bool) -> None:
        return self._workspace.setSearchScope(include, exclude, open_only, preserve)

    def _open_hits(self, pattern, word: bool, only=None) -> dict:
        return self._workspace._open_hits(pattern, word, only)

    @Slot(str, bool, bool, bool)
    def search(self, query: str, case: bool, regex: bool, word: bool) -> None:
        return self._workspace.search(query, case, regex, word)

    # ---------------------------------------------------------------- Replace All in the project
    # Two goes in the background, one at a time: looking (every file read, the places counted), then, once the window has
    # asked, working (each file saved whole or not at all). Stopping is between files, never inside one.
    def _replace_at(self, phase: str, done: int = 0, total: int = 0, name: str = "") -> None:
        return self._workspace._replace_at(phase, done, total, name)

    def _replace_start(self, phase: str, total: int, work) -> None:
        return self._workspace._replace_start(phase, total, work)

    def _replace_step(self, stop, phase: str, done: int, total: int, name: str) -> None:
        return self._workspace._replace_step(stop, phase, done, total, name)

    @Slot(str, str, bool, bool, bool, result=str)
    def replacePreview(self, query: str, replacement: str, case: bool, regex: bool, word: bool) -> str:
        return self._workspace.replacePreview(query, replacement, case, regex, word)

    @Slot(result=str)
    def replaceAll(self) -> str:
        return self._workspace.replaceAll()

    @Slot()
    def replaceStop(self) -> None:
        return self._workspace.replaceStop()

    @staticmethod
    def _replace_report(changed: list, failed: list, skipped: list, rest: list, stopped: bool) -> dict:
        return Workspace._replace_report(changed, failed, skipped, rest, stopped)
