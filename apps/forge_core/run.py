"""Run commands and builds only after the project trust decision."""
import hashlib
import shlex
import shutil
import subprocess
import threading

from . import build as hb
from .builder import BuildTasks
from .loop import Event
from .run_command import run_command
from .studio import Studio


class RunMixin:
    def _init_run(self, env_path):
        self._servers, self._server_note = {}, {}
        self._lsp_trust_wait = None
        self.askTrust = Event()
        self.askUnreal = Event()
        self.askShip = Event()
        self.askDeck = Event()
        self.askStudio = Event()
        self.shipRefresh = Event()
        self.deckRefresh = Event()
        self.toolsDone = Event()
        self.toolsDone.connect(self._tools_added)
        self.testsRequested = Event()
        self.crashReported = Event()
        self.launchRequested = Event()
        self.which = shutil.which
        self.studio = Studio(self)
        self.studio.said.connect(self.said.emit)
        self._build = BuildTasks(self.loop, save_all=lambda: self._save_first(), env_path=env_path,
                                 known=self._vs_vars, remote=lambda: self._place(),
                                 decorate=lambda command: self.decorate(command), trust=self._trusted)
        self._build.goTo.connect(lambda path, line, col: self.openFile(path, True, line, col))
        self._build.said.connect(self.said.emit)
        self._build.finished.connect(self._built)
        self._build.wantsTools.connect(self._tools_wanted)
        self.rootChanged.connect(self._build.set_root)

    @property
    def build(self):
        return self._build

    def _save_first(self):
        return not any(d.dirty for d in self._docs)

    def _place(self):
        return None, None, None

    def decorate(self, command):
        return command

    def terminal_sender(self):
        return None

    def _lsp_root(self, doc):
        return self._root

    def _lsp_open(self, doc):
        self.fileOpened.emit(doc)

    def runCommand(self) -> str:
        d = self._docs[self._at] if 0 <= self._at < len(self._docs) else None
        tsx = self.which("tsx") if d and d.lang == "TypeScript" and not self._place()[1] else None
        return run_command(self._root, d.path if d else "", d.lang if d else "", tsx=tsx or "tsx")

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

    def changeLanguageTrust(self) -> None:
        if not self._root:
            self.said.emit("Open a folder first.", True)
            return
        if self._lsp_trust_wait or getattr(self, "_trust_wait", None):
            self.said.emit("Dismiss the open trust question first.", True)
            return
        self._lsp_trust_wait = self._root.resolve()
        self.askTrust.emit({"folder": str(self._lsp_trust_wait), "languageServers": True})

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
        send = self.terminal_sender()
        if send is None:
            self.said.emit(f"Would run: {command}", False)
            return
        door, remote, mount = self._place()
        if remote:                                              # the project is on another computer or in a container: so is what it runs
            send((door.wrap(remote, command, tty=True, mount=mount) + "\r").encode("utf-8"))
            return
        command = self.decorate(command)
        if self._root:
            send(f"cd {shlex.quote(str(self._root))}\r".encode())
        send((command + "\r").encode("utf-8"))

    def setRun(self, command: str) -> None:
        if self._root:
            try:
                import huginn_store
                huginn_store.write_text(self._root / ".huginn-run", command.strip() + "\n", mode=None, preserve_mode=True)
                self._allow(command)                         # (you wrote it: Run doesn't ask about it)
            except OSError as e:
                self.said.emit(f"Couldn't save it: {e.strerror or e}", True)

    def _built(self, tid: str, code: int) -> None:
        """A task finished: what it made may be new files, and a fresh compile_commands.json is what clangd reads."""
        self._files_cache = None
        self.refreshRequested.emit()
        if code != 0 and self._build.task_group() == "run" and not self._build.was_stopped():
            self.crashReported.emit(self._build.output())             # the game crashed: a crash report, and Forge at its line
        waiting, self._after_build = getattr(self, "_after_build", None), None
        if waiting and waiting[0] == tid:
            if code == 0:
                self.launchRequested.emit(waiting[1])
            else:
                self.said.emit("The task before debugging failed, so the debugger wasn't started.", True)
        if code == 0 and tid in ("ue:clangd", "cmake:configure", "cmake:build") and self._root:
            made = next((p for p in (self._root / "compile_commands.json", self._root / "build" / "compile_commands.json") if p.is_file()), None)
            link = self._root / "compile_commands.json"
            if made and made != link and not link.exists():
                try:
                    link.symlink_to(made.relative_to(self._root))        # (clangd looks beside the sources)
                except OSError:
                    pass
            for lang in ("C", "C++"):
                c = self._servers.pop((self._root, lang), None)          # start clangd again so it reads the new list
                if c and c.alive:
                    c.proc.kill()
            for d in self._docs:
                if d.lang in ("C", "C++"):
                    self._lsp_open(d)

    def _tools_wanted(self, what: str) -> None:
        if what == "unreal":
            self.askUnreal.emit()
        elif what == "ship":
            self.shipRefresh.emit()
            self.askShip.emit()
        elif what == "deck":
            self.deckRefresh.emit()
            self.askDeck.emit()
        elif what == "studio":
            self.studio.reopen()
            self.askStudio.emit()
        else:
            self.addTools(what)

    def addTools(self, name: str) -> None:
        """Put in one of the tool packs a game project needs (huginn_build.TOOL_PACKS)."""
        pack = hb.TOOL_PACKS.get(name)
        adding = getattr(self, "_adding", set())
        if not pack or self._demo or name in adding:
            return
        self._adding = adding | {name}
        self._changed()
        self.said.emit(f"Adding {name}…" + (" The system may ask for your password." if pack.get("apt") else " This comes from Flathub and can take a few minutes."), False)

        def work():
            why = hb.install_pack(pack, self._installed)
            self.loop.post(lambda: self.toolsDone.emit(name, why))
        threading.Thread(target=work, daemon=True).start()

    def _tools_added(self, name: str, why: str) -> None:
        self._adding = getattr(self, "_adding", set()) - {name}
        self._servers = {k: v for k, v in self._servers.items() if v is not None}        # helpers that weren't there may be now
        self._build.refresh()
        self._changed()
        self.said.emit(why or f"{name} is ready.", bool(why))

    @staticmethod
    def _installed(package: str) -> bool:
        try:
            done = subprocess.run(["dpkg-query", "-W", "-f=${Status}", package], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20)
            return "install ok installed" in done.stdout
        except (OSError, subprocess.TimeoutExpired):
            return False
