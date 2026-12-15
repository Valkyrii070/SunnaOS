"""Forge: notebook cells and kernels."""
from PySide6.QtCore import Slot
from .kernel_qt import Kernel
from .workspace_fields import workspace_field


class NotebooksMixin:
    _kernels = workspace_field("_kernels")

    def _connect_notebooks(self, workspace):
        workspace.make_kernel = lambda folder: Kernel(folder, parent=self)
        workspace.release_kernel = lambda kernel: kernel.deleteLater()
        workspace.notebook_edit = self.edit
        workspace.nbChanged.connect(self.nbChanged.emit)

    # ---------------------------------------------------------------- notebooks (.ipynb): cells over the file's own text
    # The file's text stays what is saved, undone-to and compared; the cells are a way to see and change it. A change
    # to a cell is kept in the cells first and written into the text a moment later (and always before a save).

    def _nb(self, i: int) -> tuple:
        return self._workspace._nb(i)

    def _nb_flush(self, d) -> None:
        return self._workspace._nb_flush(d)

    def _nb_flush_all(self) -> None:
        return self._workspace._nb_flush_all()

    def _nb_touch(self, d, tell: bool = True) -> None:
        return self._workspace._nb_touch(d, tell)

    def _nb_told(self) -> None:
        return self._workspace._nb_told()

    def _nb_end(self, path: str) -> None:
        return self._workspace._nb_end(path)

    def _nb_quit(self) -> None:
        return self._workspace._nb_quit()

    def _nb_cell(self, d, cell_id: str):
        return self._workspace._nb_cell(d, cell_id)

    @Slot(int, result="QVariantMap")
    def notebook(self, i: int) -> dict:
        return self._workspace.notebook(i)

    @Slot(int)
    def nbFlush(self, i: int) -> None:
        return self._workspace.nbFlush(i)

    @Slot(int, str, str)
    def nbSetSource(self, i: int, cell_id: str, text: str) -> None:
        return self._workspace.nbSetSource(i, cell_id, text)

    @Slot(int, int, str, result=str)
    def nbAdd(self, i: int, at: int, kind: str) -> str:
        return self._workspace.nbAdd(i, at, kind)

    @Slot(int, str)
    def nbRemove(self, i: int, cell_id: str) -> None:
        return self._workspace.nbRemove(i, cell_id)

    @Slot(int, str, int)
    def nbMove(self, i: int, cell_id: str, by: int) -> None:
        return self._workspace.nbMove(i, cell_id, by)

    @Slot(int, str, str)
    def nbKind(self, i: int, cell_id: str, kind: str) -> None:
        return self._workspace.nbKind(i, cell_id, kind)

    def _nb_kernel(self, d):
        return self._workspace._nb_kernel(d)

    def _nb_said(self, path: str, msg: dict) -> None:
        return self._workspace._nb_said(path, msg)

    @Slot(int, str)
    def nbRun(self, i: int, cell_id: str) -> None:
        return self._workspace.nbRun(i, cell_id)

    @Slot(int)
    def nbRunAll(self, i: int) -> None:
        return self._workspace.nbRunAll(i)

    @Slot(int)
    def nbInterrupt(self, i: int) -> None:
        return self._workspace.nbInterrupt(i)

    @Slot(int)
    def nbRestart(self, i: int) -> None:
        return self._workspace.nbRestart(i)

    @Slot(int)
    def nbClear(self, i: int) -> None:
        return self._workspace.nbClear(i)
