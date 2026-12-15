"""Forge: workspace folders and remote connections."""
import subprocess
from pathlib import Path
from PySide6.QtCore import Slot
import huginn_remote as hr



class WorkspaceMixin:
    # ---------------------------------------------------------------- finding things
    def _files_of(self, root) -> list:
        return self._workspace._files_of(root)

    def _active_files(self) -> list:
        return self._workspace._active_files()

    def _all_files(self) -> list:
        return self._workspace._all_files()

    # ---------------------------------------------------------------- a workspace: several folders open at once
    # One of them is the working folder: Git, Build, Run, the debugger, tasks and the project's settings are its.
    # It follows the file you are in. The Files list shows them all; quick open and search look in them all.
    def _root_names(self) -> dict:
        return self._workspace._root_names()

    def _abs(self, rel: str) -> Path:
        return self._workspace._abs(rel)

    def _name_of(self, path: str) -> str:
        return self._workspace._name_of(path)

    def _follow(self, path: str) -> None:
        return self._workspace._follow(path)

    def _set_active(self, root: Path) -> None:
        return self._workspace._set_active(root)


    @Slot(str, result=str)
    def addFolder(self, path: str) -> str:
        return self._workspace.addFolder(path)

    @Slot(str, result=str)
    def removeFolder(self, path: str) -> str:
        return self._workspace.removeFolder(path)

    @Slot(str, result=str)
    def saveWorkspace(self, path: str) -> str:
        return self._workspace.saveWorkspace(path)

    # ---------------------------------------------------------------- another computer, over SSH
    def _remote_of(self, root=None) -> tuple:
        return self._workspace._remote_of(root)



    @Slot(str, result=str)
    def remoteConnect(self, target: str) -> str:
        """Open a folder on another computer. Returns "" when it's under way (or already open), else why not. The
        mount line is typed into the terminal, where ssh asks for whatever it needs; Code opens the folder when it
        appears."""
        try:
            remote = hr.parse_target(target)
        except ValueError as err:
            return str(err)
        missing = hr.tools_missing()
        if missing:
            return f"This needs {' and '.join(missing)} (the {'openssh-client and sshfs' if len(missing) > 1 else 'sshfs' if missing == ['sshfs'] else 'openssh-client'} package)."
        if any(d.dirty for d in self._docs):
            return "Save or close your changed files first."
        mount = hr.mount_point(remote)
        self._state.setdefault("remotes", {})[str(mount)] = remote
        self._keep()
        if hr.is_mounted(mount):
            self.openFolder(str(mount))
            return ""
        if self._demo:
            self.said.emit(f"Would connect to {remote['label']}.", False)
            return ""
        term = self._get_term()
        if term is None:
            return "The terminal couldn't be opened, and that is where the connection is made."
        getattr(term, "type_when_ready", term._send)((hr.mount_command(remote, mount) + "\r").encode())
        self._remote_wait, self._remote_tries = str(mount), 0
        self._remote_poll.start()
        self.said.emit(f"Connecting to {remote['spec']}… Answer in the terminal if it asks for a password.", False)
        return ""

    def _remote_check(self) -> None:
        mount = getattr(self, "_remote_wait", "")
        self._remote_tries = getattr(self, "_remote_tries", 0) + 1
        if mount and hr.is_mounted(mount):
            self._remote_poll.stop()
            self._remote_wait = ""
            self.openFolder(mount)
            self.said.emit("Connected. Run and Build happen on that computer; the terminal here is still this one.", False)
        elif not mount or self._remote_tries > 180:
            self._remote_poll.stop()
            if mount:
                self.said.emit("The connection wasn't made. The terminal shows what ssh said.", True)

    @Slot()
    def remoteDisconnect(self) -> None:
        remote, mount = self._remote_of()
        if not remote:
            return
        if any(d.dirty for d in self._docs):
            self.said.emit("Save or close your changed files first.", True)
            return
        self.closeFolder()
        try:
            done = subprocess.run(hr.unmount_command(mount), capture_output=True, text=True, timeout=20)
            self.said.emit(f"Disconnected from {remote['spec']}." if done.returncode == 0 else f"Couldn't disconnect: {(done.stderr or '').strip()[:160]}", done.returncode != 0)
        except (OSError, subprocess.SubprocessError) as err:
            self.said.emit(f"Couldn't disconnect: {err}", True)

    @Slot()
    def remoteShell(self) -> None:
        """A shell on the other computer, in the project's folder, in the terminal below."""
        remote, _ = self._remote_of()
        term = self._get_term() if remote else None
        if term is not None:
            getattr(term, "type_when_ready", term._send)((hr.shell_command(remote) + "\r").encode())
