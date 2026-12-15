"""Forge: terminals, project trust and running commands."""
import shlex
from pathlib import Path
from PySide6.QtCore import QTimer, Slot

from .workspace_fields import workspace_field


class TerminalMixin:
    _trust_wait = workspace_field("_trust_wait")
    _lsp_trust_wait = workspace_field("_lsp_trust_wait")
    _lsp_deferred = workspace_field("_lsp_deferred")
    _godot_no = workspace_field("_godot_no")
    _servers = workspace_field("_servers")
    _server_note = workspace_field("_server_note")
    _adding = workspace_field("_adding")
    _after_build = workspace_field("_after_build")

    def _terminal_sender(self):
        term = self._get_term()
        if term is not None:
            return getattr(term, "type_when_ready", term._send)

    # ---------------------------------------------------------------- terminal and Run


    def _add_term(self, quiet: bool = False):
        if self._shell_class is None or self._settings is None or self._demo:
            return None
        t = self._shell_class(self._settings, self._root)
        if hasattr(t, "closed"):                            # `exit` typed in it: its tab goes
            t.closed.connect(lambda t=t: self._drop_term(t, stop=False))
        self._terms.append(t)
        self._term_at = len(self._terms) - 1
        if quiet:
            QTimer.singleShot(0, self.terminalsChanged.emit)
        else:
            self.terminalsChanged.emit()
            self._changed()
        return t

    def _drop_term(self, t, stop: bool = True) -> None:
        if t not in self._terms:
            return
        i = self._terms.index(t)
        self._terms.pop(i)
        if stop:
            t.stop()
        if self._term_at > i or self._term_at >= len(self._terms):
            self._term_at = max(0, self._term_at - 1)
        if not self._terms:                                 # first, so the panel closes before anything asks for a terminal again
            self.lastTerminalClosed.emit()
        self.terminalsChanged.emit()
        self._changed()

    @Slot()
    def newTerminal(self) -> None:
        """Another terminal, in the project's folder (or where the project is: the other computer, the container)."""
        t = self._add_term()
        if t is None:
            self.said.emit("Would open another terminal", False)

    @Slot(int)
    def pickTerminal(self, i: int) -> None:
        if 0 <= i < len(self._terms) and i != self._term_at:
            self._term_at = i
            self.terminalsChanged.emit()
            self._changed()

    @Slot(int)
    def closeTerminal(self, i: int) -> None:
        if 0 <= i < len(self._terms):
            self._drop_term(self._terms[i])


    @Slot(result=str)
    def runCommand(self) -> str:
        return self._workspace.runCommand()

    # ---- commands a project brings with it: shown, and allowed, before they first run

    def _cmd_key(self, command: str, root=None) -> str:
        return self._workspace._cmd_key(command, root)

    def _trusted(self, what: str, command: str, retry, root=None) -> bool:
        return self._workspace._trusted(what, command, retry, root)

    def _allow(self, command: str) -> None:
        return self._workspace._allow(command)

    @Slot()
    def dismissTrust(self) -> None:
        return self._workspace.dismissTrust()

    def _defer_godot(self, key, root) -> None:
        return self._workspace._defer_godot(key, root)

    @Slot()
    def changeLanguageTrust(self) -> None:
        return self._workspace.changeLanguageTrust()

    @Slot(bool)
    def trustAnswer(self, yes: bool) -> None:
        return self._workspace.trustAnswer(yes)

    @Slot(str)
    def run(self, command: str) -> None:
        return self._workspace.run(command)

    @Slot(str)
    def terminalAt(self, path: str) -> None:
        """The files list's "Open Terminal Here": the terminal below goes to that folder (a file's own folder)."""
        where = Path(path)
        if where.is_file():
            where = where.parent
        term = self._get_term()
        if term is None:
            self.said.emit(f"Would open a terminal in {where}", False)
            return
        getattr(term, "type_when_ready", term._send)(f"cd {shlex.quote(str(where))}\r".encode())

    @Slot(str)
    def copyText(self, text: str) -> None:
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.clipboard().setText(text)

    @Slot(str)
    def copyPath(self, path: str) -> None:
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.clipboard().setText(path)
        self.said.emit("Path copied.", False)

    @Slot(str)
    def setRun(self, command: str) -> None:
        return self._workspace.setRun(command)
