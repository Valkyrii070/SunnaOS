"""Qt signals and slots for the project assistant."""
from PySide6.QtCore import Property, QObject, Signal, Slot
from forge_core.project_ai import ProjectAIModel
from .qt_loop import QtLoop


class ProjectAI(ProjectAIModel, QObject):
    changed = Signal()
    _back = Signal(str, object)                       # (what, data): from the thread that talks to the model

    def __init__(self, host):
        super().__init__(host)
        self._setup(QtLoop(self), getattr(host, "_workspace", host))
        self._back.connect(self._heard)

    def _post(self, what, data):
        self._back.emit(what, data)

    entries = Property("QVariantList", ProjectAIModel.entries.fget, notify=changed)
    live = Property(str, ProjectAIModel.live.fget, notify=changed)
    busy = Property(bool, ProjectAIModel.busy.fget, notify=changed)
    proposals = Property("QVariantList", ProjectAIModel.proposals.fget, notify=changed)
    where = Property(str, ProjectAIModel.where.fget, notify=changed)
    preview = Property(str, ProjectAIModel.preview.fget, notify=changed)
    previewService = Property(str, ProjectAIModel.previewService.fget, notify=changed)

    @Slot(str, "QVariantMap")
    def ask(self, question: str, ctx) -> None:
        return ProjectAIModel.ask(self, question, ctx)

    @Slot()
    def stop(self) -> None:
        return ProjectAIModel.stop(self)

    @Slot(bool)
    def review(self, yes: bool) -> None:
        return ProjectAIModel.review(self, yes)

    @Slot(str, str, str, result=str)
    def codeExcerpt(self, path: str, source: str, excerpt: str) -> str:
        return ProjectAIModel.codeExcerpt(self, path, source, excerpt)

    @Slot(str, str, result=str)
    def checkRedactionEdit(self, before: str, after: str) -> str:
        return ProjectAIModel.checkRedactionEdit(self, before, after)

    @Slot()
    def clear(self) -> None:
        return ProjectAIModel.clear(self)

    @Slot(int, result="QVariantList")
    def reviewRows(self, k: int) -> list:
        return ProjectAIModel.reviewRows(self, k)

    @Slot(int, result=str)
    def apply(self, k: int) -> str:
        return ProjectAIModel.apply(self, k)

    @Slot(int)
    def discard(self, k: int) -> None:
        return ProjectAIModel.discard(self, k)

    @Slot(result=str)
    def applyAll(self) -> str:
        return ProjectAIModel.applyAll(self)
