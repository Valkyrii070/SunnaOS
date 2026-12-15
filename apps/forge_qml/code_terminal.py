"""Forge: terminals, project trust and running commands."""
import hashlib
import shlex
from pathlib import Path
from PySide6.QtCore import QTimer, Slot
from forge_core import build as hb

from .code_languages import which
from .code_commands import run_command


class TerminalMixin:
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
        d = self._docs[self._at] if 0 <= self._at < len(self._docs) else None
        tsx = which("tsx") if d and d.lang == "TypeScript" and not self._place()[1] else None
        return run_command(self._root, d.path if d else "", d.lang if d else "", tsx=tsx or "tsx")

    # ---- commands a project brings with it: shown, and allowed, before they first run

    def _cmd_key(self, command: str, root=None) -> str:
        return hashlib.sha256(f"{root or self._root or ''}\0{command.strip()}".encode("utf-8", "surrogatepass")).hexdigest()[:32]

    def _trusted(self, what: str, command: str, retry, root=None) -> bool:
        """A command the project itself supplies (its .huginn-run, its .vscode tasks and launch entries, its own
        tasks file) or an extension's: like VS Code's workspace trust, a project someone else wrote can't run anything
        unseen. Each such command is shown before it first runs here, and again whenever it changes; one you wrote
        in Forge (Set the Run Command…) is yours already. True: go ahead. False: the window was asked (askTrust) and
        retry() runs once it's allowed."""
        if self._demo or not command.strip():
            return True
        root = root or self._root
        if self._cmd_key(command, root) in self._state.get("allowed", []):
            return True
        if self._lsp_trust_wait or getattr(self, "_trust_wait", None):
            self.said.emit("Answer or dismiss the open trust question, then try the command again.", True)
            return False
        self._trust_wait = (self._cmd_key(command, root), retry, root)
        self.askTrust.emit({"what": what, "command": command.strip(), "folder": str(root or "")})
        return False

    def _allow(self, command: str) -> None:
        got = [k for k in self._state.get("allowed", []) if isinstance(k, str)]
        key = self._cmd_key(command)
        if key not in got:
            got.append(key)
        self._state["allowed"] = got[-1000:]
        self._keep()

    @Slot()
    def dismissTrust(self) -> None:
        if self._lsp_trust_wait:
            self._lsp_deferred = getattr(self, "_lsp_deferred", set()) | {self._lsp_trust_wait}
            self._lsp_trust_wait = None
        key, _, root = getattr(self, "_trust_wait", None) or (None, None, None)
        self._trust_wait = None
        self._defer_godot(key, root)

    def _defer_godot(self, key, root) -> None:
        if key and root and key == self._cmd_key(hb.godot_trust_text(root), root):
            self._godot_no = getattr(self, "_godot_no", set()) | {str(root)}

    @Slot()
    def changeLanguageTrust(self) -> None:
        if not self._root:
            self.said.emit("Open a folder first.", True)
            return
        if self._lsp_trust_wait or getattr(self, "_trust_wait", None):
            self.said.emit("Dismiss the open trust question first.", True)
            return
        self._lsp_trust_wait = self._root.resolve()
        self.askTrust.emit({"folder": str(self._lsp_trust_wait), "languageServers": True})

    @Slot(bool)
    def trustAnswer(self, yes: bool) -> None:
        """The window's answer to askTrust: Run It (allowed from now on, as long as it reads the same) or Cancel."""
        if self._lsp_trust_wait:
            root, self._lsp_trust_wait = self._lsp_trust_wait, None
            decisions = self._state.get("lsp_trust")
            if not isinstance(decisions, dict):
                decisions = self._state["lsp_trust"] = {}
            decisions[str(root)] = yes
            self._keep()
            if not yes:
                for key in list(self._servers):
                    if key[0] == root:
                        client = self._servers.pop(key)
                        if client:
                            client.stop()
            existing = set(self._servers)
            for d in list(self._docs):
                if (self._lsp_root(d), d.lang) not in existing:
                    self._lsp_open(d)
            self._changed()
            return
        key, retry, root = getattr(self, "_trust_wait", None) or (None, None, None)
        self._trust_wait = None
        if not yes:
            self._defer_godot(key, root)
        if yes and key:
            got = [k for k in self._state.get("allowed", []) if isinstance(k, str) and k != key] + [key]
            self._state["allowed"] = got[-1000:]
            self._keep()
            retry()
        for d in list(self._docs):
            if (self._lsp_root(d), d.lang) not in self._servers:
                self._lsp_open(d)

    @Slot(str)
    def run(self, command: str) -> None:
        """Save everything, then type the command into the terminal below. With no command, what Run does here:
        the project's own .huginn-run is allowed once before it runs (_trusted)."""
        if not command.strip() and self._root and (self._root / ".huginn-run").is_file():
            own = self.runCommand()
            if own and not self._trusted("This project's Run command (.huginn-run)", own, lambda: self.run(own)):
                return
        command = command.strip() or self.runCommand()
        if not command:
            self.said.emit("Nothing to run here. Put the command in a file called .huginn-run in the project.", True)
            return
        if not self._save_first():
            return
        term = self._get_term()
        if term is None:
            self.said.emit(f"Would run: {command}", False)
            return
        send = getattr(term, "type_when_ready", term._send)     # (a terminal just opened isn't listening yet)
        door, remote, mount = self._place()
        if remote:                                              # the project is on another computer or in a container: so is what it runs
            send((door.wrap(remote, command, tty=True, mount=mount) + "\r").encode("utf-8"))
            return
        command = self._game.decorate(command)
        if self._root:
            send(f"cd {shlex.quote(str(self._root))}\r".encode())
        send((command + "\r").encode("utf-8"))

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
        if self._root:
            try:
                import huginn_store
                huginn_store.write_text(self._root / ".huginn-run", command.strip() + "\n", mode=None, preserve_mode=True)
                self._allow(command)                         # (you wrote it: Run doesn't ask about it)
            except OSError as e:
                self.said.emit(f"Couldn't save it: {e.strerror or e}", True)
