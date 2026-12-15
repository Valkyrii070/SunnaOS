"""Forge: project folders and the file tree."""
import os
import subprocess
from pathlib import Path
from PySide6.QtCore import QProcess, Slot
from forge_core import godot_scene as gs
import huginn_code_more as more
import huginn_vscode as vsc

from .code_languages import HEAVY, language_of
from forge_core.git_data import VCS_EMPTY


class ProjectMixin:
    # ---------------------------------------------------------------- the project
    @Slot(str)
    def openFolder(self, path: str, restore: bool = True) -> None:
        try:                                                       # read before opening: opening saves the state again
            kept = (self._state.get("projects") or {}).get(str(Path(path.replace("file://", "")).expanduser().resolve())) or {}
            saved, saved_debug = kept.get("breakpoints") or {}, kept.get("debug") or {}
        except (OSError, RuntimeError, AttributeError):
            saved, saved_debug = {}, {}
        self._open_folder(path, restore)
        self._studio.changed.emit()
        if not self._demo:
            self._studio.refresh()
        self._vcs = dict(VCS_EMPTY)
        self._vcs_refresh(network=True)                            # Git LFS and its locks, or Perforce
        if self._root:                                             # the project's breakpoints come back with it
            self._dbg.set_all(saved)
            self._dbg.restore(saved_debug)
            self._keep()
            self._changed()

    def _open_folder(self, path: str, restore: bool = True) -> None:
        if not path.strip():                                  # (no path isn't "the folder Code happened to start in")
            return
        try:
            root = Path(path.replace("file://", "")).expanduser().resolve()
        except (OSError, RuntimeError):
            self.said.emit("That folder's path loops back on itself, so it can't be opened.", True)
            return
        space = {}
        if root.is_file() and root.suffix == ".code-workspace":     # VS Code's workspace file: its (first) folder, with its settings
            folders, space = vsc.workspace_settings(root)
            if not folders:
                self.said.emit("That workspace file names no folder.", True)
                return
            there = [f for f in folders if Path(f).is_dir()]
            if not there:
                self.said.emit("None of that workspace's folders are there any more.", True)
                return
            if len(there) < len(folders):
                self.said.emit(f"{len(folders) - len(there)} of that workspace's folders {'is' if len(folders) - len(there) == 1 else 'are'}n't there any more, and left out.", False)
            extra, space_file = [Path(f) for f in there[1:]], str(root)
            root = Path(there[0])
        else:
            extra, space_file = None, ""
        if not root.is_dir():
            self.said.emit("That folder isn't there any more.", True)
            return
        if extra is None and root in self._roots and len(self._roots) > 1:      # one of the open workspace's own folders: work in it
            self._set_active(root)
            return
        if extra is None:                                          # a folder that was a workspace when it was last open is one again
            kept = (self._state.get("spaces") or {}).get(str(root)) if isinstance(self._state.get("spaces"), dict) else None
            extra = [Path(f) for f in (kept if isinstance(kept, list) and restore else []) if isinstance(f, str) and Path(f).is_dir() and Path(f) != root][:15]
        if self._root and root != self._root:
            if any(d.dirty for d in self._docs):
                self.said.emit("Save or close your changed files first.", True)
                return
            self._keep()                                           # (the folder being left: its tabs and where the cursor was in each)
            self._close_all()
        self._root = root
        self._roots = [root] + [f for f in dict.fromkeys(extra) if f != root]
        self._shut_roots, self._space_file = set(), space_file
        self._space = space
        self._read_project()
        self._box_found()
        self._recent = [str(root)] + [r for r in self._recent if r != str(root)]
        del self._recent[10:]
        saved = self._state.get("projects", {}).get(str(root), {}) if restore else {}
        places = saved.get("places") if isinstance(saved.get("places"), dict) else {}
        self._places = {p: a for p, a in list(places.items())[-400:] if isinstance(p, str) and isinstance(a, int) and a >= 0}
        self._closed = []
        self._open_dirs = {d for d in saved.get("dirs", []) if isinstance(d, str) and Path(d).is_dir()} if isinstance(saved.get("dirs"), list) else set()
        self._files_cache = None
        self._build_tree()
        for p in [x for x in saved.get("open", []) if isinstance(x, str)] if isinstance(saved.get("open"), list) else []:
            if Path(p).is_file():
                self.openFile(p, focus=False)
        if restore:
            self._bring_back()
        if self._docs:
            self.select(max(0, min(saved.get("at", 0), len(self._docs) - 1)))
        self.refreshGit()
        self._build.set_root(root)
        self._game.set_root(root)
        self._scenes.look()
        self._keep()
        self._changed()

    def _close_all(self) -> None:
        self._nb_flush_all()
        self._stash_now()
        for d in self._docs:
            self._lsp_close(d)
            self._nb_end(d.path)
        self._docs, self._at = [], -1
        for s in list(self._servers.values()):          # (a helper stopping takes itself off the list)
            if s:                                             # (None: a language whose server wouldn't start)
                s.stop()
        self._servers = {}

    @Slot()
    def closeFolder(self) -> None:
        if any(d.dirty for d in self._docs):
            self.said.emit("Save or close your changed files first.", True)
            return
        self._close_all()
        self._root, self._tree, self._branch, self._changes, self._git = None, [], "", [], False
        self._roots, self._shut_roots, self._space_file = [], set(), ""
        self._box = None
        self._space = {}
        self._read_project()
        self._build.set_root(None)
        self._game.set_root(None)
        self._scenes.look()
        self._keep()
        self.treeChanged.emit()
        self._changed()

    def _build_tree(self) -> None:
        rows = []
        if self._root:
            def marks(changes: list) -> dict:
                status = {}
                for c in changes:
                    status[c["path"]] = c["kind"]
                    parts = c["path"].split("/")
                    for k in range(1, len(parts)):
                        status.setdefault("/".join(parts[:k]) + "/", "inside")
                return status
            by_top = {str(self._root): marks(self._changes)}          # (every folder of a workspace has its Git's marks)
            for r in getattr(self, "_repos", []):
                if r["path"] != str(self._root) and r.get("changes"):
                    by_top[r["path"]] = marks(r["changes"])

            def walk(folder: Path, depth: int, top: Path) -> None:
                try:
                    entries = sorted(os.scandir(folder), key=lambda e: (not e.is_dir(follow_symlinks=False), e.name.lower()))
                except OSError:
                    return
                status = by_top.get(str(top), {})
                for e in entries:
                    if e.name == ".git" or (self._hide and vsc.is_excluded(os.path.relpath(e.path, top), self._hide)):
                        continue
                    try:
                        is_dir = e.is_dir()
                    except OSError:                           # a link that leads nowhere sensible (through a file, round in a ring)
                        is_dir = False
                    rel = os.path.relpath(e.path, top)
                    open_ = is_dir and e.path in self._open_dirs
                    rows.append({"path": e.path, "name": e.name, "depth": depth, "dir": is_dir, "open": open_, "rel": rel,
                                 "git": status.get(rel + "/" if is_dir else rel, ""), "dim": e.name.startswith(".") or e.name in HEAVY,
                                 "lang": "" if is_dir else language_of(e.name)})
                    if open_:
                        walk(Path(e.path), depth + 1, top)
            many = len(self._roots) > 1
            names = self._root_names()
            for top in (self._roots if many else [self._root]):
                if many:                                          # a workspace: each folder under its own heading
                    shut = str(top) in self._shut_roots
                    rows.append({"path": str(top), "name": next((n for n, r in names.items() if r == top), top.name), "depth": 0, "dir": True, "open": not shut, "rel": "", "git": "",
                                 "dim": False, "lang": "", "root": True, "active": top == self._root})
                    if shut:
                        continue
                walk(top, 1 if many else 0, top)
            tops = [str(r) for r in (self._roots if many else [self._root])]
            dirs = tops + sorted(d for d in self._open_dirs if d.startswith(tuple(tops)))
            old = set(self._watch.directories()) | set(self._watch.files())
            if old:
                self._watch.removePaths(list(old))
            self._watch.addPaths([d for d in dirs if Path(d).is_dir()][:300] + [d.path for d in self._docs if Path(d.path).is_file()][:200])
        self._tree = rows
        self.treeChanged.emit()

    def _refresh(self) -> None:
        self._files_cache = None
        self._cfg_gen = getattr(self, "_cfg_gen", 0) + 1         # (an .editorconfig may have changed on disk)
        self._stamps.clear()
        if self._root:
            self._build_tree()
        else:
            missing = [d.path for d in self._docs if d.path not in self._watch.files() and Path(d.path).is_file()]
            if missing:
                self._watch.addPaths(missing)
        self._git_far()
        for i, d in enumerate(self._docs):                   # a file changed by something else, with nothing typed here: take it
            try:
                m = Path(d.path).stat().st_mtime
            except OSError:
                continue
            if d.mtime and abs(m - d.mtime) > 0.001 and not d.dirty:
                self.reload(i)                                 # (its language helper hears the new text too; a file gone meanwhile is skipped)

    @Slot(str)
    def toggle(self, path: str) -> None:
        if len(self._roots) > 1 and any(str(r) == path for r in self._roots):      # a workspace folder's heading folds it
            self._shut_roots ^= {path}
            self._build_tree()
            return
        if path in self._open_dirs:
            self._open_dirs = {d for d in self._open_dirs if not (d == path or d.startswith(path + os.sep))}
        else:
            self._open_dirs.add(path)
        self._build_tree()
        self._keep()

    @Slot(str, str, bool, result=str)
    def create(self, folder: str, name: str, is_dir: bool) -> str:
        name = name.strip()
        if not name:
            return "Type a name."
        if name in (".", "..") or "\0" in name or ".." in name.split("/") or any(len(part.encode("utf-8", "replace")) > 255 for part in name.split("/")):
            return "That name can't be used."
        if name.startswith("/") or name.startswith("~"):
            return "Give a name, not a whole path."
        base = Path(folder or self._root or Path.home())
        try:
            base_real = base.resolve()
            target = (base / name).resolve()
        except (OSError, RuntimeError):
            return "That name can't be used."
        if not (str(target) + os.sep).startswith(str(base_real) + os.sep) and target != base_real:
            return "That would be outside the folder."
        if self._root and not (str(target) + os.sep).startswith(str(self._root) + os.sep):
            return "That would be outside the project."
        if target.exists():
            return "Something with that name is already there."
        try:
            if is_dir:
                target.mkdir(parents=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with open(target, "x", encoding="utf-8"):
                    pass
        except FileExistsError:
            return "Something with that name is already there."
        except OSError as e:
            return f"Couldn't make it: {e.strerror or e}"
        self._open_dirs.add(str(target.parent))
        self._files_cache = None
        self._build_tree()
        if not is_dir:
            self.openFile(str(target))
        return ""

    def _not_ours(self, path: str) -> str:
        """Why Code won't rename or remove `path` ("" if it may): only what's inside the open folder (or, with none open,
        a file open in a tab), never the folder itself, your home folder or anything above them."""
        if not path or not os.path.lexists(path):
            return "That isn't there any more."
        here = os.path.abspath(path)
        if here in (os.path.abspath(os.sep), str(Path.home())) or (self._root and here == str(self._root)):
            return "That can't be renamed or removed from here."
        if self._root:
            if not here.startswith(str(self._root) + os.sep):
                return "That's outside this project."
        elif not any(d.path == here for d in self._docs):
            return "That's outside what's open here."
        return ""

    @Slot(str, str, result=str)
    def rename(self, path: str, name: str) -> str:
        name = name.strip()
        if not name or "/" in name or name in (".", ".."):
            return "Type a new name (without slashes)."
        if "\0" in name or len(name.encode("utf-8", "replace")) > 255:
            return "That name can't be used."
        why = self._not_ours(path)
        if why:
            return why
        return self._relocate(Path(path), Path(path).with_name(name), "rename")

    @Slot(str, str, result=str)
    def moveTo(self, path: str, folder: str) -> str:
        """The Files list's Move To…: into another folder of the project (a Godot project's paths follow it)."""
        why = self._not_ours(path)
        if why:
            return why
        src = Path(path)
        try:                                                  # (the real folder: a link inside the project can point anywhere)
            there, root = Path(folder or ".").resolve(), self._root.resolve() if self._root else None
        except (OSError, RuntimeError):
            return "That folder isn't there."
        if not root or not (there == root or str(there).startswith(str(root) + os.sep)):
            return "That folder is outside this project."
        if not there.is_dir():
            return "That folder isn't there."
        if there == src.parent:
            return ""
        real_src = Path(os.path.realpath(src)) if src.is_dir() and not src.is_symlink() else src
        if src.is_dir() and (there == real_src or str(there).startswith(str(real_src) + os.sep)):
            return "A folder can't go inside itself."
        return self._relocate(src, there / src.name, "move")

    @Slot(result="QVariantList")
    def moveTargets(self) -> list:
        """The project's folders, empty ones too, for Move To… ([{path, rel}]); not Git's, Godot's own or other tools'."""
        if not self._root:
            return []
        root, out = str(self._root), [{"path": str(self._root), "rel": self._root.name + " (the top)"}]
        for here, dirs, _files in os.walk(root):
            dirs[:] = sorted((x for x in dirs if x not in HEAVY and not x.startswith(".")), key=str.lower)
            for x in dirs:
                full = os.path.join(here, x)
                out.append({"path": full, "rel": os.path.relpath(full, root).replace(os.sep, "/")})
            if len(out) >= 2000:
                break
        return out[:1] + sorted(out[1:2000], key=lambda x: x["rel"].lower())

    def _abs_path(self, rel: str) -> str:
        if len(self._roots) >= 2:
            head, _, rest = rel.partition("/")
            r = self._root_names().get(head)
            if r is not None:
                return str(Path(r) / rest) if rest else str(r)
        return str(self._root / rel)

    def _relocate(self, src: Path, dst: Path, how: str) -> str:
        if dst.exists() or dst.is_symlink():
            return "Something with that name is already there."
        try:
            src.rename(dst)
        except OSError as e:
            return f"Couldn't {how} it: {e.strerror or e}"
        if dst.is_file():                                     # what Godot keeps beside a file (its .uid, its .import) goes with it
            for side in gs.sidecars(src):
                there = dst.with_name(dst.name + side.name[len(src.name):])
                if there.exists():                            # (one already there is never written over)
                    self.said.emit(f"{there.name} was there already, so {side.name} stayed where it was.", True)
                    continue
                try:
                    side.rename(there)
                except OSError:
                    pass
        for i, d in enumerate(self._docs):
            if d.path == str(src) or d.path.startswith(str(src) + os.sep):
                self._lsp_close(d)
                d.path = str(dst) + d.path[len(str(src)):]
                d.lang = language_of(d.path, d.text[:200])
                self._lsp_open(d)
        self._open_dirs = {str(dst) + p[len(str(src)):] if p == str(src) or p.startswith(str(src) + os.sep) else p for p in self._open_dirs}
        self._files_cache = None
        self._build_tree()
        n, files = self._scenes.relocated(src, dst)
        if n:
            self.said.emit(f"{'Renamed' if how == 'rename' else 'Moved'}; {n} res:// path{'s' if n != 1 else ''} in {files} file{'s' if files != 1 else ''} "
                           f"now name{'' if n != 1 else 's'} it (open files are changed but not saved).", False)
        self._changed()
        return ""

    @Slot(str, result=str)
    def remove(self, path: str) -> str:
        """To the Trash, never deleted outright."""
        why = self._not_ours(path)
        if why:
            return why
        if any(d.dirty and (d.path == path or d.path.startswith(path + os.sep)) for d in self._docs):
            return "It has unsaved changes open; save or close them first."
        try:
            if self._trash:
                self._trash(path)
            else:
                subprocess.run(["gio", "trash", path], check=True, capture_output=True, timeout=20)
        except (OSError, subprocess.SubprocessError) as e:
            return f"Couldn't move it to the Trash: {e}"
        for i in reversed(range(len(self._docs))):
            d = self._docs[i]
            if d.path == path or d.path.startswith(path + os.sep):
                self._lsp_close(d)
                del self._docs[i]
        self._at = min(self._at, len(self._docs) - 1)
        self._files_cache = None
        self._build_tree()
        self.refreshGit()
        self._changed()
        return ""

    @Slot(str)
    def reveal(self, path: str) -> None:
        import sys
        QProcess.startDetached(sys.executable, [str(more.APPS_DIR / "huginn_app.py"), "files", str(Path(path).parent if Path(path).is_file() else path)])
