"""Expose the core language client through Forge's existing Qt signals."""
import re
from pathlib import Path

from PySide6.QtCore import QEventLoop, QObject, QProcess, QTimer, Signal

from forge_core.lsp import LspSession
from forge_core.process import Process
from .qt_loop import QtLoop


def doc_text(doc) -> str:
    """A helper's documentation (plain text or Markdown) as plain text for beside a suggestion: code fences dropped,
    blank lines kept to one, at most 1,500 characters."""
    text = doc.get("value", "") if isinstance(doc, dict) else doc if isinstance(doc, str) else ""
    text = re.sub(r"^```[^\n]*\n?", "", text, flags=re.M)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:1500] + ("…" if len(text) > 1500 else "")


class _Helper(Process):
    """Keep the process controls used by Qt callers without a second process owner."""

    def processId(self):
        return self.pid if self.returncode is None else 0

    def state(self):
        return QProcess.Running if self.processId() else QProcess.NotRunning

    def waitForStarted(self, timeout):
        # Popen has already reported whether exec succeeded.
        return self.pid is not None

    def waitForFinished(self, timeout):
        """For tests only. App code must use finished because this nested loop allows re-entry."""
        if self.state() == QProcess.NotRunning:
            return True
        wait = QEventLoop()
        done = self.finished.connect(lambda code: wait.quit())
        timer = QTimer(wait, singleShot=True)
        timer.timeout.connect(wait.quit)
        timer.start(timeout)
        try:
            wait.exec()
        finally:
            self.finished.disconnect(done)
        return self.returncode is not None


class LspClient(LspSession, QObject):
    diagnostics = Signal(str, list)
    applyEdit = Signal(dict)
    ready = Signal()
    failed = Signal(str)
    stopped = Signal()

    def __init__(self, argv: list, root: Path, lang_id: str, parent=None):
        super().__init__(parent)
        loop = QtLoop(self)
        proc = _Helper(loop, lines=False)
        self._start(loop, proc, argv, root, lang_id)
        self.destroyed.connect(lambda: proc.dispose())

    def _read(self):
        """Accept a QIODevice-style source as well as the core's byte events."""
        self._feed(bytes(self.proc.readAllStandardOutput()))

    def stop(self):
        if self.alive and not self.up and not self._planned:
            # There is no session to shut down. Release the child now, before its owner goes.
            self._planned = True
            self.proc.dispose()
            self._gone()
            return
        super().stop()
