"""Multi-folder projects and VS Code workspace files."""
import os
from pathlib import Path

import huginn_vscode as vsc
from .search_files import list_files


def files_in(root, hidden):
    found = list_files(root) if root else []
    return [f for f in found if not vsc.is_excluded(f, hidden)] if hidden else found


class FoldersMixin:
    def _files_of(self, root) -> list:
        return files_in(root, self._hide)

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

    def _set_active(self, root: Path, *, refresh=True) -> None:
        if root == self._root or root not in self._roots:
            return
        if self.running():                # (what is running belongs to the folder it was started in)
            return
        self._root = root
        if not self._demo:
            self.studioRefresh.emit()
        self._files_cache = None
        self._read_project()
        self._box_found(threaded=not refresh)
        self.containerRequested.emit()
        self._build_tree()
        if refresh:
            self.refreshGit()
        self.rootChanged.emit(root)
        self._changed()

    def _folder_async(self, change, path, callback):
        # A folder change touches live tabs. Defer just the blocking Git query it triggers.
        before = self._root
        result = change(path, refresh=False)
        if before == self._root:
            self.loop.post(lambda: callback(result))
        else:
            self.git_async("refreshGit", callback=lambda error: callback(error or result))

    def addFolder_async(self, path, callback):
        self._folder_async(self.addFolder, path, callback)

    def removeFolder_async(self, path, callback):
        self._folder_async(self.removeFolder, path, callback)

    def set_active_async(self, root, callback):
        self._folder_async(self._set_active, root, callback)

    def addFolder(self, path: str, *, refresh=True) -> str:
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
            self.openFolder(str(folder), refresh=refresh)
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

    def removeFolder(self, path: str, *, refresh=True) -> str:
        """Take a folder out of the workspace (its files stay where they are). "" when done, else why not."""
        folder = next((r for r in self._roots if str(r) == path), None)
        if folder is None or len(self._roots) < 2:
            return "That folder isn't one of the workspace's."
        others = [r for r in self._roots if r != folder]
        own = lambda d: d.path.startswith(str(folder) + os.sep) and not any(d.path.startswith(str(o) + os.sep) and len(str(o)) > len(str(folder)) for o in others)      # noqa: E731
        if any(d.dirty for d in self._docs if own(d)):
            return "Save or close its changed files first."
        if self.running() and folder == self._root:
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
            self._set_active(others[0], refresh=refresh)
        self._build_tree()
        self._keep()
        self._changed()
        return ""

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

    def _remote_of(self, root=None) -> tuple:
        """(the remote, its mount) when this folder is one mounted from another computer, else (None, None)."""
        root = root if root is not None else self._root
        known = self._state.get("remotes") if isinstance(self._state.get("remotes"), dict) else {}
        if root:
            for mount, remote in known.items():
                if isinstance(remote, dict) and (str(root) == mount or str(root).startswith(mount + "/")):
                    return remote, mount
        return None, None
