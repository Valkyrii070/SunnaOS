"""Forge: workspace folders and remote connections."""
import os
import subprocess
from pathlib import Path
from PySide6.QtCore import Slot
import huginn_remote as hr
import huginn_vscode as vsc

from .code_search_files import list_files


class WorkspaceMixin:
    # ---------------------------------------------------------------- finding things
    def _files_of(self, root) -> list:
        found = list_files(root) if root else []
        return [f for f in found if not vsc.is_excluded(f, self._hide)] if self._hide else found

    def _active_files(self) -> list:
        """The working folder's files, each named from the folder."""
        if self._files_cache is None:
            self._files_cache = self._files_of(self._root)
        return self._files_cache

    def _all_files(self) -> list:
        """Every file quick open and search can name: the folder's, or in a workspace each folder's under its name
        ("engine/src/a.c")."""
        if len(self._roots) < 2:
            return self._active_files()
        if getattr(self, "_space_cache", None) is None or self._files_cache is None:
            self._space_cache = [f"{name}/{f}" for name, root in self._root_names().items() for f in (self._active_files() if root == self._root else self._files_of(root))]
        return self._space_cache

    # ---------------------------------------------------------------- a workspace: several folders open at once
    # One of them is the working folder: Git, Build, Run, the debugger, tasks and the project's settings are its.
    # It follows the file you are in. The Files list shows them all; quick open and search look in them all.
    def _root_names(self) -> dict:
        """{the name a folder goes by: the folder}; two folders of one name get their parent's name too."""
        out = {}
        for r in self._roots:
            name = r.name or str(r)
            if name in out or sum(1 for x in self._roots if x.name == r.name) > 1:
                name = f"{r.parent.name}-{r.name}" if r.parent.name else name
            while name in out:
                name += "-"
            out[name] = r
        return out

    def _abs(self, rel: str) -> Path:
        """A file as quick open and search name it, as a full path."""
        if len(self._roots) > 1:
            head, _, rest = rel.partition("/")
            root = self._root_names().get(head)
            if root is not None:
                return root / rest
        return self._root / rel

    def _name_of(self, path: str) -> str:
        """A full path as quick open and search name it."""
        if len(self._roots) > 1:
            for name, root in self._root_names().items():
                if path.startswith(str(root) + os.sep):
                    return f"{name}/{os.path.relpath(path, root)}"
        return os.path.relpath(path, self._root) if self._root else path

    def _follow(self, path: str) -> None:
        """Make the workspace folder a file lives in the working folder (the deepest one, if they nest)."""
        if len(self._roots) > 1:
            inside = [r for r in self._roots if path.startswith(str(r) + os.sep)]
            if inside:
                self._set_active(max(inside, key=lambda r: len(str(r))))

    def _set_active(self, root: Path) -> None:
        if root == self._root or root not in self._roots:
            return
        if self._dbg.active or self._build.running:                # (what is running belongs to the folder it was started in)
            return
        self._root = root
        if not self._demo:
            self._studio.refresh()
        self._files_cache = None
        self._read_project()
        self._box_found()
        self._build_tree()
        self.refreshGit()
        self._build.set_root(root)
        self._game.set_root(root)
        self._scenes.look()
        self._changed()


    @Slot(str, result=str)
    def addFolder(self, path: str) -> str:
        """Add a folder beside the open one: the two (or more) are a workspace. "" when added, else why not."""
        if not path.strip():
            return ""
        folder = Path(path)                                   # (exactly as chosen: a name can end in a space)
        try:
            folder = folder.resolve()
        except (OSError, RuntimeError):
            return "That folder isn't there."
        if not folder.is_dir():
            return "That folder isn't there."
        if not self._root:
            self.openFolder(str(folder))
            return ""
        if self._remote_of()[0] or self._remote_of(folder)[0]:
            return "A folder on another computer is opened on its own."
        if folder in self._roots:
            return "That folder is already in the workspace."
        if len(self._roots) >= 16:
            return "A workspace holds up to 16 folders."
        self._roots = (self._roots or [self._root]) + [folder]
        self._space_cache = None
        self._build_tree()
        self._keep()
        self._changed()
        return ""

    @Slot(str, result=str)
    def removeFolder(self, path: str) -> str:
        """Take a folder out of the workspace (its files stay where they are). "" when done, else why not."""
        folder = next((r for r in self._roots if str(r) == path), None)
        if folder is None or len(self._roots) < 2:
            return "That folder isn't one of the workspace's."
        others = [r for r in self._roots if r != folder]
        own = lambda d: d.path.startswith(str(folder) + os.sep) and not any(d.path.startswith(str(o) + os.sep) and len(str(o)) > len(str(folder)) for o in others)      # noqa: E731
        if any(d.dirty for d in self._docs if own(d)):
            return "Save or close its changed files first."
        if (self._dbg.active or self._build.running) and folder == self._root:
            return "Something is running in that folder. Stop it first."
        was_first = folder == self._roots[0]
        for i in reversed([i for i, d in enumerate(self._docs) if own(d)]):
            self.close(i, True)
        if was_first and isinstance(self._state.get("spaces"), dict):
            self._state["spaces"].pop(str(folder), None)
        self._roots = others
        self._shut_roots.discard(path)
        self._space_cache = None
        if folder == self._root:
            self._set_active(others[0])
        self._build_tree()
        self._keep()
        self._changed()
        return ""

    @Slot(str, result=str)
    def saveWorkspace(self, path: str) -> str:
        """Write the workspace as a .code-workspace file (VS Code's own), folders named from where the file is when
        they are beside or under it. "" when written, else why not. The path is the Save window's: that very file was
        asked about, so a name Forge couldn't open again is refused, never changed into another file's."""
        if len(self._roots) < 2:
            return "One folder isn't a workspace: add another first."
        target = Path(path)
        if target.suffix != ".code-workspace":
            return "A workspace file's name ends in .code-workspace. Save it again with that ending."
        rows = []
        for r in self._roots:
            try:
                rel = os.path.relpath(r, target.parent)
            except ValueError:
                rel = str(r)
            rows.append({"path": rel if not rel.startswith(".." + os.sep + "..") else str(r)})
        old = vsc.load_jsonc(target) if target.is_file() else None
        data = dict(old if isinstance(old, dict) else {}, folders=rows)
        data.setdefault("settings", dict(self._space) if self._space else {})
        try:
            import huginn_store
            huginn_store.write_json(target, data, mode=None, indent=4, trailing_newline=True, preserve_mode=True)
        except OSError as err:
            return f"Couldn't write {target.name}: {err.strerror or err}"
        self._space_file = str(target)
        self._changed()
        return ""

    # ---------------------------------------------------------------- another computer, over SSH
    def _remote_of(self, root=None) -> tuple:
        """(the remote, its mount) when this folder is one mounted from another computer, else (None, None)."""
        root = root if root is not None else self._root
        known = self._state.get("remotes") if isinstance(self._state.get("remotes"), dict) else {}
        if root:
            for mount, remote in known.items():
                if isinstance(remote, dict) and (str(root) == mount or str(root).startswith(mount + "/")):
                    return remote, mount
        return None, None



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
