"""The Tests panel forwards actions and shows captured reports."""
from pathlib import Path
from PySide6.QtCore import Slot

from .workspace_fields import workspace_field


class TestsMixin:
    _tests = workspace_field("_tests")
    _test_status = workspace_field("_test_status")
    _test_busy = workspace_field("_test_busy")
    _test_kind = workspace_field("_test_kind")
    _test_kinds = workspace_field("_test_kinds")
    _test_notes = workspace_field("_test_notes")
    _test_out = workspace_field("_test_out")
    _test_proc = workspace_field("_test_proc")

    def _connect_tests(self, workspace):
        workspace.run_from_lens = lambda ids: self.runTests(ids)
        workspace.testsChanged.connect(self.testsChanged.emit)
        workspace.crashed.connect(self.crashed.emit)
        workspace.reportsChanged.connect(self._bugs.refresh)
        workspace.read_report = self._bugs.read
        self.destroyed.connect(workspace.dispose_tests)

    # ---------------------------------------------------------------- tests

    def _tests_init(self) -> None:
        return self._workspace._tests_init()

    @Slot()
    def discoverTests(self) -> None:
        return self._workspace.discoverTests()

    def _find_tests(self, kind: str, root: Path, notes: list) -> list:
        return self._workspace._find_tests(kind, root, notes)

    def _python_has_pytest(self) -> bool:
        return self._workspace._python_has_pytest()

    def _found_tests(self, found: list, notes: list = ()) -> None:
        return self._workspace._found_tests(found, notes)

    def _test_runs(self, chosen: list, tmp: Path) -> list:
        return self._workspace._test_runs(chosen, tmp)

    @Slot("QVariantList")
    def runTests(self, ids) -> None:
        return self._workspace.runTests(ids.toVariant() if hasattr(ids, "toVariant") else ids)

    def _next_test_run(self) -> None:
        return self._workspace._next_test_run()

    @Slot()
    def stopTests(self) -> None:
        return self._workspace.stopTests()



    # ---------------------------------------------------------------- crashes

    def crashCheck(self, text: str, log: str = "") -> None:
        return self._workspace.crashCheck(text, log)

    def _crash_made(self, got: dict) -> None:
        return self._workspace._crash_made(got)

    @Slot(int, result=str)
    def addBudget(self, i: int) -> str:
        return self._workspace.addBudget(i)

    @Slot(str)
    def openTest(self, tid: str) -> None:
        return self._workspace.openTest(tid)
