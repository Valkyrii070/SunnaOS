"""Forge: debugger controls and game sessions."""
from pathlib import Path
from PySide6.QtCore import Slot


class DebugMixin:
    # ---------------------------------------------------------------- debugging
    def _dbg_changed(self) -> None:
        return self._workspace._dbg_changed()

    def _landed(self, path: str, line: int) -> None:
        return self._workspace._landed(path, line)

    @Slot(int, int)
    def toggleBreakpoint(self, i: int, line: int) -> None:
        return self._workspace.toggleBreakpoint(i, line)

    @Slot(int, result="QVariantList")
    def breakpointsOf(self, i: int) -> list:
        return self._workspace.breakpointsOf(i)

    @Slot(int, result="QVariantList")
    def breakpointMarks(self, i: int) -> list:
        return self._workspace.breakpointMarks(i)

    @Slot(int, int, str, str, str)
    def editBreakpoint(self, i: int, line: int, condition: str, hit: str, log: str) -> None:
        return self._workspace.editBreakpoint(i, line, condition, hit, log)

    @Slot(str, int, bool)
    def enableBreakpoint(self, path: str, line: int, on: bool) -> None:
        return self._workspace.enableBreakpoint(path, line, on)

    @Slot(str, int)
    def removeBreakpoint(self, path: str, line: int) -> None:
        return self._workspace.removeBreakpoint(path, line)


    @Slot(str, int)
    def openAt(self, path: str, line: int) -> None:
        return self._workspace.openAt(path, line)

    @Slot()
    def refreshMarks(self) -> None:
        return self._workspace.refreshMarks()

    @Slot()
    def keepDebug(self) -> None:
        return self._workspace.keepDebug()

    @Slot(int, int)
    def runToCursor(self, i: int, line: int) -> None:
        return self._workspace.runToCursor(i, line)

    @Slot(int, result="QVariantList")
    def inlineValuesOf(self, i: int) -> list:
        return self._workspace.inlineValuesOf(i)

    @Slot(str)
    def startDebug(self, program: str = "") -> None:
        return self._workspace.startDebug(program)

    # ---------------------------------------------------------------- C#: netcoredbg, after a build

    def _debug_csharp(self, root: Path, program: str = "", launch: dict = None) -> None:
        return self._workspace._debug_csharp(root, program, launch)

    @Slot()
    def getNetcoredbg(self) -> None:
        return self._workspace.getNetcoredbg()

    @Slot(str)
    def debugGame(self, how: str) -> None:
        return self._workspace.debugGame(how)


    def _debug_start(self, argv: list, launch: dict, name: str, cwd: str, request: str = "launch", what: str = "") -> None:
        return self._workspace._debug_start(argv, launch, name, cwd, request, what)

    def _connect_debugger(self, workspace):
        workspace.inline_lines = self._inline_lines
        workspace.askAttach.connect(self.askAttach.emit)
        workspace.askNetcoredbg.connect(self.askNetcoredbg.emit)
        workspace.askProgram.connect(self.askProgram.emit)

    def _inline_lines(self, index, stop):
        doc, _ = self._qdoc(index)
        if doc is None:
            return None
        # Read only the visible context from a live editor, even for very large files.
        first = max(0, stop - 60)
        return [""] * first + [doc.findBlockByNumber(n).text() for n in range(first, min(stop + 1, doc.blockCount()))]
