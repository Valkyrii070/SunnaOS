"""Remote folders use the terminal for interactive authentication."""
import subprocess

import huginn_remote as hr
from .background import background
from .timer import Timer

MOUNT_POLL_MS = 1000
UNMOUNT_SECONDS = 20


def unmount(mount):
    try:
        return subprocess.run(hr.unmount_command(mount), capture_output=True, text=True, timeout=UNMOUNT_SECONDS)
    except (OSError, subprocess.SubprocessError) as err:
        return err


class RemoteFolders:
    def _init_remote(self):
        self._remote_poll = Timer(self.loop, MOUNT_POLL_MS, self._remote_check, repeat=True)
        self._remote_threaded = False

    def remoteConnect_async(self, target: str):
        return self.remoteConnect(target, threaded=True)

    def _open_mount(self, mount, threaded):
        if threaded:
            self.openFolder_async(mount, lambda error: None)
        else:
            self.openFolder(mount)

    def remoteConnect(self, target: str, *, threaded=False) -> str:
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
            self._open_mount(str(mount), threaded)
            return ""
        if self._demo:
            self.said.emit(f"Would connect to {remote['label']}.", False)
            return ""
        term = self.terminal_sender()
        if term is None:
            return "The terminal couldn't be opened, and that is where the connection is made."
        term((hr.mount_command(remote, mount) + "\r").encode())
        self._remote_threaded = threaded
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
            self._open_mount(mount, self._remote_threaded)
            self.said.emit("Connected. Run and Build happen on that computer; the terminal here is still this one.", False)
        elif not mount or self._remote_tries > 180:
            self._remote_poll.stop()
            if mount:
                self.said.emit("The connection wasn't made. The terminal shows what ssh said.", True)

    def remoteDisconnect_async(self):
        self.remoteDisconnect(threaded=True)

    def remoteDisconnect(self, *, threaded=False) -> None:
        remote, mount = self._remote_of()
        if not remote:
            return
        if any(d.dirty for d in self._docs):
            self.said.emit("Save or close your changed files first.", True)
            return
        self.closeFolder()
        def report(done):
            if isinstance(done, Exception):
                self.said.emit(f"Couldn't disconnect: {done}", True)
                return
            self.said.emit(f"Disconnected from {remote['spec']}." if done.returncode == 0 else f"Couldn't disconnect: {(done.stderr or '').strip()[:160]}", done.returncode != 0)

        if threaded:
            background(self.loop, lambda: unmount(mount), report)
        else:
            report(unmount(mount))

    def remoteShell(self) -> None:
        """A shell on the other computer, in the project's folder, in the terminal below."""
        remote, _ = self._remote_of()
        term = self.terminal_sender() if remote else None
        if term is not None:
            term((hr.shell_command(remote) + "\r").encode())

    def _get_remote(self) -> dict:
        remote, mount = self._remote_of()
        return dict(remote, mount=mount, connected=hr.is_mounted(mount)) if remote else {}

    def _get_remote_hosts(self) -> list:
        known = self._state.get("remotes") if isinstance(self._state.get("remotes"), dict) else {}
        recent = [r["label"] for r in known.values() if isinstance(r, dict) and r.get("label")]
        return recent[-8:][::-1] + [h for h in hr.config_hosts() if h not in recent]
