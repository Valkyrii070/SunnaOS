"""File tree and project commands for the window."""
from pathlib import Path
from PySide6.QtCore import QProcess, Slot
import huginn_code_more as more
from .workspace_fields import workspace_field
from .code_search import search_project


class ProjectMixin:
    _space = workspace_field("_space")
    _space_cache = workspace_field("_space_cache")
    _launch_list = workspace_field("_launch_list")
    _trash = workspace_field("_trash")

    # ---------------------------------------------------------------- the project
    @Slot(str)
    def openFolder(self, path: str, restore: bool = True) -> None:
        return self._workspace.openFolder(path, restore)

    def _open_folder(self, path: str, restore: bool = True) -> None:
        return self._workspace._open_folder(path, restore)

    def _close_all(self) -> None:
        return self._workspace._close_all()

    @Slot()
    def closeFolder(self) -> None:
        return self._workspace.closeFolder()

    def _build_tree(self) -> None:
        return self._workspace._build_tree()

    def _refresh(self) -> None:
        return self._workspace._refresh()

    @Slot(str)
    def toggle(self, path: str) -> None:
        return self._workspace.toggle(path)

    @Slot(str, str, bool, result=str)
    def create(self, folder: str, name: str, is_dir: bool) -> str:
        return self._workspace.create(folder, name, is_dir)

    def _not_ours(self, path: str) -> str:
        return self._workspace._not_ours(path)

    @Slot(str, str, result=str)
    def rename(self, path: str, name: str) -> str:
        return self._workspace.rename(path, name)

    @Slot(str, str, result=str)
    def moveTo(self, path: str, folder: str) -> str:
        return self._workspace.moveTo(path, folder)

    @Slot(result="QVariantList")
    def moveTargets(self) -> list:
        return self._workspace.moveTargets()

    def _abs_path(self, rel: str) -> str:
        return self._workspace._abs_path(rel)

    def _relocate(self, src: Path, dst: Path, how: str) -> str:
        return self._workspace._relocate(src, dst, how)

    @Slot(str, result=str)
    def remove(self, path: str) -> str:
        return self._workspace.remove(path)

    @Slot(str)
    def reveal(self, path: str) -> None:
        import sys
        QProcess.startDetached(sys.executable, [str(more.APPS_DIR / "huginn_app.py"), "files", str(Path(path).parent if Path(path).is_file() else path)])

    def _connect_project(self, workspace, trash):
        # These controllers still belong to the window until their sections move.
        workspace._trash = trash
        workspace.running = lambda: self._dbg.active or self._build.running
        workspace.relocated = self._scenes.relocated
        workspace.fileRequested.connect(self.openFile)
        workspace.select = self.select
        workspace.close = self.close
        workspace._edit_text = self._edit_text
        workspace.search_files = search_project
        workspace.studioChanged.connect(self._studio.changed.emit)
        workspace.studioRefresh.connect(self._studio.refresh)
        workspace.restoreDebug.connect(self._restore_debug)
        workspace.containerRequested.connect(self._box_found)
        workspace.containerClosed.connect(self._clear_box)
        workspace.restoreTabs.connect(self._bring_back)
        workspace.fileClosing.connect(self._lsp_close)
        workspace.fileOpened.connect(self._lsp_open)
        workspace.configChanged.connect(self._stamps.clear)
        workspace.closing.connect(self._nb_flush_all)
        workspace.closing.connect(self._stash_now)
        workspace.notebookClosed.connect(self._nb_end)
        workspace.serversClosed.connect(self._close_servers)
        workspace.pathsChanged.connect(self._watch_paths)
        workspace.checkWatches.connect(self._check_watches)
        workspace.rootChanged.connect(self._build.set_root)
        workspace.rootChanged.connect(self._game.set_root)
        workspace.rootChanged.connect(lambda root: self._scenes.look())
        workspace.treeChanged.connect(self.treeChanged.emit)
        workspace.searchDone.connect(self.searchDone.emit)
        workspace.replaceChanged.connect(self.replaceChanged.emit)
        workspace.replaceReady.connect(self.replaceReady.emit)
        workspace.replaceDone.connect(self.replaceDone.emit)

    def _clear_box(self):
        self._box = None

    def _restore_debug(self, saved, settings):
        self._dbg.set_all(saved)
        self._dbg.restore(settings)

    def _close_servers(self):
        for server in list(self._servers.values()):
            if server:
                server.stop()
        self._servers = {}

    def _watch_paths(self, paths):
        old = set(self._watch.directories()) | set(self._watch.files())
        if old:
            self._watch.removePaths(list(old))
        self._watch.addPaths(paths)

    def _check_watches(self):
        missing = [d.path for d in self._docs if d.path not in self._watch.files() and Path(d.path).is_file()]
        if missing:
            self._watch.addPaths(missing)
