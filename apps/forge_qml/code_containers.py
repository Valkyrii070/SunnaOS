"""Forge: development containers."""
from PySide6.QtCore import QProcess, Slot
import huginn_container as hc
import huginn_remote as hr


class ContainersMixin:
    # ---------------------------------------------------------------- a dev container (.devcontainer/devcontainer.json)
    def _place(self) -> tuple:
        """(the door, what is behind it, the folder here) when the project runs somewhere else: huginn_remote and a
        computer reached over SSH, or huginn_container and a started dev container. Else (None, None, None)."""
        remote, mount = self._remote_of()
        if remote:
            return hr, remote, mount
        if self._box and self._root and self._box.get("root") == str(self._root):
            return hc, self._box, str(self._root)
        return None, None, None

    def _place_paths(self) -> tuple:
        """Two functions for the debugger: a file's path here as it is there, and back."""
        door, what, mount = self._place()
        if not what:
            return None
        home = ""
        if door is hr and not hr.remote_root(what).startswith("/"):  # the folder there is named from the home folder: ask once where that is
            key = what["spec"]
            if key not in self._home_there:
                code, out = hr.probe(what, "pwd")
                self._home_there[key] = out.splitlines()[-1] if code == 0 and out.startswith("/") else ""
            home = self._home_there[key]

        def there(path: str) -> str:
            p = door.to_remote(what, mount, path)
            if home and p != path and not p.startswith("/"):
                return home if p == "." else f"{home}/{p}"
            return p

        def here(path: str) -> str:
            if home and (path == home or path.startswith(home + "/")):
                return door.to_local(what, mount, path[len(home) + 1:]) if path != home else mount
            return door.to_local(what, mount, path)
        return there, here


    def _box_found(self) -> None:
        """When a folder opens: is its container already running (started earlier, or by another program)?"""
        self._box = None
        root, eng = self._root, hc.engine()
        if not root or not eng or self._demo or hc.find_config(root) is None or self._remote_of()[0]:
            return
        try:
            cfg = hc.read(root)
        except ValueError:
            return
        box = hc.where(eng, cfg)
        if hc.state(box) == "running":
            self._box = box

    @Slot(result=str)
    def containerOpen(self) -> str:
        """Start the project's container (building its image first when it has a Dockerfile) and work inside it.
        The lines are typed into the terminal, where the engine shows what it is doing. "" when under way."""
        root = self._root
        if not root:
            return "Open the project's folder first."
        try:
            cfg = hc.read(root)
        except ValueError as err:
            return str(err)
        eng = hc.engine()
        if not eng:
            return "Containers need Docker or Podman (the podman package is the simple one)."
        if self._demo:
            self.said.emit(f"Would start the container “{cfg['title']}” with {eng}.", False)
            return ""
        box = hc.where(eng, cfg)
        now = hc.state(box)
        if now == "running":
            self._box = box
            self._changed()
            return ""
        term = self._get_term()
        if term is None:
            return "The terminal couldn't be opened, and that is where the container is started."
        send = getattr(term, "type_when_ready", term._send)
        status = hc.status_file(root)
        try:
            status.parent.mkdir(parents=True, exist_ok=True)
            status.unlink(missing_ok=True)
        except OSError:
            status = None
        for line in hc.start_lines(eng, cfg, exists=now == "stopped", status=status):
            send((line + "\r").encode())
        self._box_cfg, self._box_tries, self._box_status = box, 0, status
        self._box_poll.start()
        self._changed()
        return ""

    def _box_check(self) -> None:
        box = self._box_cfg
        self._box_tries += 1
        ended = None
        try:
            status = getattr(self, "_box_status", None)
            ended = int(status.read_text().strip() or "1") if status is not None and status.is_file() else None
        except (OSError, ValueError):
            ended = 1
        if box and ended not in (None, 0):                           # the build or the start failed: say so now, not after a long wait
            self._box_poll.stop()
            self._box_cfg = None
            self._changed()
            self.said.emit("The container didn't start. The terminal shows what the engine said.", True)
            return
        if box and ended is None and self._box_tries % 4:           # (still building: the engine is asked only now and then)
            return
        if box and hc.state(box) == "running":
            self._box_poll.stop()
            self._box, self._box_cfg = box, None
            self._changed()
            self.said.emit(f"Working in the container “{box['label']}”. Run, Build and the debugger happen inside it; the terminal here is still this computer (Container: Open a Shell for one inside).", False)
        elif not box or self._box_tries > 1200:                      # (a first image can take a long while to fetch)
            self._box_poll.stop()
            self._box_cfg = None
            self._changed()

    @Slot(bool)
    def containerStop(self, remove: bool = False) -> None:
        """Stop the container (its files are the project's own and stay). With `remove`, it is thrown away too, so
        the next start builds it afresh."""
        box = self._box or self._box_cfg
        self._box_poll.stop()
        if box is None and self._root and hc.engine():
            try:
                box = hc.where(hc.engine(), hc.read(self._root))
            except ValueError:
                box = None
        self._box = self._box_cfg = None
        self._changed()
        if box is None or self._demo:
            return
        if self._dbg.active:
            self._dbg.stop()
        proc = QProcess(self)
        proc.finished.connect(lambda code, _s, b=box, p=proc: (self.said.emit((f"The container “{b['label']}” was removed." if remove else f"The container “{b['label']}” was stopped.") if code == 0
                                                                                     else "The engine couldn't stop the container.", code != 0), p.deleteLater()))
        proc.errorOccurred.connect(lambda _e, p=proc: p.deleteLater())
        cmd = hc.stop_command(box, remove)
        proc.start(cmd[0], cmd[1:])

    @Slot()
    def containerShell(self) -> None:
        """A shell inside the container, in the terminal below."""
        term = self._get_term() if self._box else None
        if term is not None:
            getattr(term, "type_when_ready", term._send)((hc.shell_command(self._box) + "\r").encode())
