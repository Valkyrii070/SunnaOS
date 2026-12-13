"""Stacks in the dock: Downloads, and any folder dragged onto the dock's end.

Each stack shows its newest files as a little pile (the top card is a download still arriving, filling up); clicked,
it opens as a list (or a grid) of its files: name, size, where it came from (the browser's `user.xdg.origin.url`, or
the app that saved it) and when. A file that lands in Downloads flies into the pile from the window in front.

Settings (~/.config/huginn-shell/stacks.json): the folders, sort ("date", "name", "kind"), view ("list", "grid") and
"clear30" (downloads older than 30 days go to the Bin; off unless turned on).
"""
from __future__ import annotations

import ctypes
import errno
import json
import mimetypes
import os
import shutil
import stat
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

from PySide6.QtCore import Property, QFileSystemWatcher, QMimeData, QObject, QProcess, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication

PARTS = (".part", ".crdownload", ".download", ".partial")
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "huginn-shell" / "stacks.json"
DESK_PLACES = CONFIG.with_name("desktop-icons.json")      # where each file on the desktop was put: name -> [column, row]


def desktop_folder() -> Path:
    """The Desktop folder (as the system names it in your language)."""
    try:
        from gi.repository import GLib
        found = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DESKTOP)
        if found and Path(found) != Path.home():
            return Path(found)
    except (ImportError, ValueError, TypeError):
        pass
    return Path.home() / "Desktop"
KINDS = {
    "image": {"png", "jpg", "jpeg", "gif", "webp", "heic", "bmp", "svg", "tif", "tiff", "avif"},
    "document": {"odt", "docx", "doc", "rtf", "txt", "md", "pdf", "epub"},
    "sheet": {"ods", "xlsx", "xls", "csv"},
    "slides": {"odp", "pptx", "ppt", "key"},
    "audio": {"mp3", "flac", "ogg", "opus", "wav", "m4a", "aac"},
    "video": {"mp4", "mkv", "webm", "mov", "avi"},
    "archive": {"zip", "tar", "gz", "xz", "bz2", "7z", "rar", "zst", "tgz"},
    "disc": {"iso", "img"},
    "package": {"deb", "flatpak", "flatpakref", "appimage", "snap"},
}
# the app whose badge sits on a file's page
KIND_APP = {"image": "photos", "document": "writer", "sheet": "sheets", "slides": "slides", "audio": "music", "video": "video",
            "archive": "files", "disc": "files", "package": "store", "pdf": "writer", "other": "files"}
APP_NAMES = {"huginn-mail": "Mail", "huginn-messages": "Messages", "huginn-screenshot": "Screenshot", "huginn-capture": "Screenshot",
             "huginn": "Huginn", "firefox": "Firefox", "chromium": "Chromium"}


def kind_of(name: str) -> str:
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext == "pdf":
        return "pdf"
    return next((k for k, exts in KINDS.items() if ext in exts), "other")


def human_size(n: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return f"{n} {unit}" if unit == "bytes" else f"{n:.1f} {unit}".replace(".0 ", " ")
        n /= 1000
    return ""


def human_when(t: float, now: float | None = None) -> str:
    now = now or time.time()
    d = max(0, now - t)
    if d < 60:
        return "now"
    if d < 3600:
        return f"{int(d // 60)} min"
    if d < 86400 and time.localtime(t).tm_yday == time.localtime(now).tm_yday:
        return f"{int(d // 3600)} h"
    if d < 2 * 86400:
        return "yesterday"
    if d < 7 * 86400:
        return time.strftime("%A", time.localtime(t))
    return time.strftime("%b %-d", time.localtime(t))


def origin_of(path: Path) -> str:
    """Where a file came from: the site a browser saved it from, or the app that put it there."""
    for attr in ("user.xdg.origin.url", "user.xdg.referrer.url"):
        try:
            url = os.getxattr(path, attr).decode("utf-8", "replace")
            host = urlparse(url).hostname or ""
            if host:
                return host[4:] if host.startswith("www.") else host
        except (OSError, AttributeError):
            pass
    try:
        app = os.getxattr(path, "user.huginn.app").decode("utf-8", "replace")
        return APP_NAMES.get(app, app)
    except (OSError, AttributeError):
        return ""


def store():
    """apps/huginn_store.py, which saves files (Today uses this too)."""
    for d in (Path(__file__).resolve().parent.parent / "apps", Path("/usr/share/huginn-apps")):
        if (d / "huginn_store.py").exists():
            if str(d) not in sys.path:
                sys.path.append(str(d))
            break
    import huginn_store
    return huginn_store


def report_saved_problem(name: str, error) -> None:
    print(f"{name}: {error}", file=sys.stderr)
    kept = getattr(error, "kept", None)
    if kept:
        Stacks._notice(f"{name} could not be read", f"The damaged file was kept as {Path(kept).name}.")
    elif kept is None:
        reason = {
            errno.ENOSPC: "There isn’t enough room.",
            errno.EACCES: "You don’t have permission to change the file.",
            errno.EROFS: "This drive is read-only.",
        }.get(getattr(error, "errno", None), "Your changes could not be written.")
        Stacks._notice(f"{name} could not be saved", reason)


def read_saved(path: Path, default, name: str = ""):
    saving = store()
    try:
        return saving.read_json(path, default, kind=type(default))
    except saving.Damaged as err:
        if name:
            report_saved_problem(name, err)
        else:
            print(f"Could not read {path.name}: {err}", file=sys.stderr)
        return default
    except OSError as err:
        print(f"Could not read {path.name}: {err}", file=sys.stderr)
        return default


def _check_name(target: Path) -> None:
    if any(entry.name.casefold() == target.name.casefold() for entry in target.parent.iterdir()):
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), target.name)


def _rename_noreplace(source: Path, target: Path) -> None:
    # The kernel checks the exact name again while renaming, including dangling symlinks.
    libc = ctypes.CDLL(None, use_errno=True)
    rename = getattr(libc, "renameat2", None)
    if rename is None:
        raise OSError(errno.ENOSYS, os.strerror(errno.ENOSYS))
    at_fdcwd, rename_noreplace = -100, 1
    if rename(at_fdcwd, os.fsencode(source), at_fdcwd, os.fsencode(target), rename_noreplace):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), target.name)


def _copy_user_attrs(source: Path, target: Path) -> None:
    """Keep download origins and other user attributes where the drive supports them."""
    from huginn_app_core import fsync_file
    try:
        names = [name for name in os.listxattr(source) if name.startswith("user.")]
    except OSError:
        return
    if not names:
        return
    info = target.stat()
    mode = stat.S_IMODE(info.st_mode)
    made_writable = not mode & stat.S_IWUSR
    if made_writable:
        try:
            target.chmod(mode | stat.S_IWUSR)
        except OSError:
            return
    copied = False
    try:
        for name in names:
            try:
                os.setxattr(target, name, os.getxattr(source, name))
                copied = True
            except OSError:
                continue                     # the origin label is optional
    finally:
        if made_writable:
            target.chmod(mode)
            os.utime(target, ns=(info.st_atime_ns, info.st_mtime_ns))
    if copied or made_writable:
        fsync_file(target)


def move_without_replace(source: Path, target: Path, *, copy_fallback: bool = False) -> None:
    _check_name(target)
    try:
        _rename_noreplace(source, target)
    except OSError as err:
        if err.errno not in (errno.EINVAL, errno.ENOSYS, errno.EOPNOTSUPP):
            raise
        mode = source.lstat().st_mode
        if stat.S_ISREG(mode) or stat.S_ISLNK(mode):
            try:
                os.link(source, target, follow_symlinks=False)
            except OSError as link_error:
                if link_error.errno not in (errno.EPERM, errno.EACCES, errno.ENOSYS, errno.EOPNOTSUPP, errno.EMLINK):
                    raise
                if stat.S_ISLNK(mode):
                    target.symlink_to(os.readlink(source))
                elif copy_fallback:
                    store().copy_file(source, target, preserve_mode=True, preserve_times=True, overwrite=False)
                    _copy_user_attrs(source, target)
                else:
                    raise OSError(errno.EXDEV, "This move requires copying") from link_error
            source.unlink()
        else:
            _check_name(target)
            if os.path.lexists(target):
                raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), target.name)
            if not stat.S_ISDIR(mode):
                raise
            # Reserve the name with an exclusive mkdir. A plain rename could replace an empty folder that just arrived.
            target.mkdir(mode=0o700)
            reserved = target.lstat()
            try:
                os.rename(source, target)
            except OSError:
                if os.path.samestat(reserved, target.lstat()):
                    target.rmdir()
                raise


def copy_without_replace(source: Path, target: Path) -> None:
    """Copy to a private directory on the destination drive, then give the finished copy its name. The original stays."""
    saving = store()                              # locates the installed apps modules in the shell
    from huginn_app_core import copy_stat, fsync_dir
    source_info = {}
    links = {}

    def signature(path):
        info = path.lstat()
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_mode

    def copy(a, b):
        info = source_info[a] = signature(a)
        if stat.S_ISLNK(info[-1]):
            b.symlink_to(os.readlink(a))
            shutil.copystat(a, b, follow_symlinks=False)
        elif stat.S_ISDIR(info[-1]):
            b.mkdir()
            for child in a.iterdir():
                copy(child, b / child.name)
            copy_stat(a, b)
            fsync_dir(b)
        elif stat.S_ISREG(info[-1]):
            key = info[:2]
            if key in links:
                os.link(links[key], b)
            else:
                saving.copy_file(a, b, preserve_mode=True, preserve_times=True, overwrite=False)
                _copy_user_attrs(a, b)
                links[key] = b
        else:
            raise OSError(errno.EOPNOTSUPP, "Unsupported kind of file")

    if source.is_dir() and not source.is_symlink():
        parent = target.parent.resolve()
        if source.resolve() in (parent, *parent.parents):
            raise OSError(errno.EINVAL, "A folder can't be moved into itself")
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".huginn-move-") as folder:
        staging = Path(folder) / "copy"
        copy(source, staging)
        if any(signature(path) != info for path, info in source_info.items()):
            raise OSError(errno.EAGAIN, "The original changed")
        move_without_replace(staging, target, copy_fallback=True)
        fsync_dir(target.parent)


def copy_then_remove(source: Path, target: Path) -> None:
    """A move to another drive."""
    copy_without_replace(source, target)
    if source.is_dir() and not source.is_symlink():
        shutil.rmtree(source)
    else:
        source.unlink()


def _listed(rows: list[str]) -> str:
    return "\n".join(rows[:10] + ([f"and {len(rows) - 10} more"] if len(rows) > 10 else []))


def _move_problem(err: OSError) -> str:
    return {errno.EEXIST: "A file with this name is already there.",
            errno.ENOENT: "The file or its destination is no longer there.",
            errno.EACCES: "You don’t have permission to move it.",
            errno.EPERM: "You don’t have permission to move it.",
            errno.ENOSPC: "There isn’t enough room.",
            errno.EAGAIN: "The original changed during the copy."}.get(err.errno, "The move couldn’t be finished.")


def _copy_problem(err: OSError) -> str:
    return {errno.EEXIST: "A file with this name is already there.",
            errno.ENOENT: "The file or its destination is no longer there.",
            errno.EACCES: "You don’t have permission to copy it here.",
            errno.EPERM: "You don’t have permission to copy it here.",
            errno.ENOSPC: "There isn’t enough room.",
            errno.EAGAIN: "The original changed during the copy."}.get(err.errno, "The copy couldn’t be finished.")


class Stacks(QObject):
    changed = Signal()
    landed = Signal(str, str, str)          # a file arrived: the stack's folder, the file, its kind (the dock flies it in)
    _moved = Signal(object, object, object)

    def __init__(self, demo: bool = False, icon=None):
        super().__init__()
        self._demo = demo
        self._icon = icon or (lambda key: "")
        self._later = None                   # changes on their way to stacks.json (_save)
        self._cfg = {"folders": [str(Path.home() / "Downloads")], "sort": "date", "view": "list", "clear30": False}
        self._stacks: list = []
        self._known: dict = {}               # folder -> names already seen (a new one is a landing)
        self._desk_folder = desktop_folder()
        self._desk: list = []                # the Desktop folder's files, for the desktop itself (DesktopIcons.qml)
        self._desk_places: dict = {}
        self._moving = set()
        self._moved.connect(self._finish_moves)
        if demo:
            self._stacks = [self._demo_stack()]
            self._desk = [{"name": n, "path": "/demo/" + n, "url": "", "kind": k, "thumb": "", "badge": "files", "badgeUrl": "", "partial": False}
                          for n, k in (("Projects", "folder"), ("Iceland trip plan.odt", "doc"), ("Budget 2027.ods", "sheet"), ("Raven study.png", "image"))]
            return
        try:
            kept = json.loads(DESK_PLACES.read_text(encoding="utf-8"))
            self._desk_places = {str(k): [int(v[0]), int(v[1])] for k, v in kept.items() if isinstance(v, list) and len(v) == 2}
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        self._cfg = self._read_cfg()
        try:
            self._desk_folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        self._watch = QFileSystemWatcher(self)
        self._watch.directoryChanged.connect(lambda _: self._soon.start())
        try:
            CONFIG.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        self._cfg_watch = QFileSystemWatcher([str(CONFIG.parent)] if CONFIG.parent.is_dir() else [], self)   # Settings › Desktop & Dock
        self._cfg_watch.directoryChanged.connect(lambda _: self._reload_cfg())
        self._soon = QTimer(self, singleShot=True, interval=250, timeout=self.refresh)
        self._tick = QTimer(self, interval=1500, timeout=self._tick_downloads)     # downloads growing: sizes
        self._tick.start()
        self._daily = QTimer(self, interval=6 * 3600 * 1000, timeout=self._clear_old)
        self._daily.start()
        QTimer.singleShot(5000, self._clear_old)
        self.refresh(first=True)

    # ------------------------------------------------------------------ reading
    def _demo_stack(self) -> dict:
        now = time.time()
        files = [("huginn-os-0.2.iso", 2_100_000_000, now - 5, "", True), ("Iceland trip plan.odt", 1_200_000, now - 120, "Mail", False),
                 ("Aurora over Þingvellir.jpg", 4_800_000, now - 3600, "unsplash.com", False), ("Budget 2027.ods", 86_000, now - 90000, "Mail", False)]
        items = [{"name": n, "path": "", "url": "", "bytes": b, "badgeUrl": self._icon(KIND_APP[kind_of(n)]), "size": human_size(b) if not p else f"{human_size(b)} of 3.2 GB", "when": human_when(t, now),
                  "time": t, "from": f, "kind": kind_of(n), "mime": mimetypes.guess_type(n)[0] or "", "badge": KIND_APP[kind_of(n)], "partial": p, "progress": 0.66 if p else 1.0, "thumb": ""}
                 for n, b, t, f, p in files]
        return {"folder": str(Path.home() / "Downloads"), "name": "Downloads", "downloads": True, "items": items, "count": len(items),
                "busy": True}

    def _read(self, folder: str) -> dict:
        path = Path(folder)
        items = []
        try:
            entries = [e for e in os.scandir(path) if not e.name.startswith(".")]
        except OSError:
            entries = []
        now = time.time()
        for e in entries:
            try:
                st = e.stat()
            except OSError:
                continue
            partial = e.name.endswith(PARTS)
            name = e.name
            for suffix in PARTS:
                if partial and name.endswith(suffix):
                    name = name[: -len(suffix)]
            if partial and name.endswith(".crdownload"):
                name = name[: -len(".crdownload")]
            kind = "folder" if e.is_dir() else kind_of(name)
            total = 0
            try:
                total = int(os.getxattr(e.path, "user.huginn.total")) if partial else 0
            except (OSError, ValueError, AttributeError):
                pass
            items.append({"name": name, "path": e.path, "url": QUrl.fromLocalFile(e.path).toString(), "bytes": st.st_size,
                          "size": ("" if kind == "folder" else human_size(st.st_size)) + (f" of {human_size(total)}" if total else ""),
                          "when": human_when(st.st_mtime, now), "time": st.st_mtime, "from": origin_of(Path(e.path)) if not partial else "",
                          "kind": kind, "mime": "inode/directory" if kind == "folder" else (mimetypes.guess_type(name)[0] or ""), "badge": KIND_APP.get(kind, "files"), "badgeUrl": self._icon(KIND_APP.get(kind, "files")), "partial": partial,
                          "stalled": partial and now - st.st_mtime > 120,
                          "progress": min(1.0, st.st_size / total) if total else (-1.0 if partial else 1.0),
                          "thumb": QUrl.fromLocalFile(e.path).toString() if kind == "image" and not partial and st.st_size < 40_000_000 else ""})
        sort = self._cfg.get("sort", "date")
        if sort == "name":
            items.sort(key=lambda i: (not i["partial"], i["name"].lower()))
        elif sort == "kind":
            items.sort(key=lambda i: (not i["partial"], i["kind"], -i["time"]))
        else:
            items.sort(key=lambda i: (not i["partial"], -i["time"]))
        downloads = path == Path.home() / "Downloads"
        return {"folder": folder, "name": "Downloads" if downloads else path.name, "downloads": downloads, "items": items[:60],
                "count": len(items), "busy": any(i["partial"] for i in items)}

    @Slot()
    def refresh(self, first: bool = False) -> None:
        if self._demo:
            return
        stacks = []
        for folder in self._cfg["folders"]:
            if not Path(folder).is_dir():
                if Path(folder) == Path.home() / "Downloads":
                    Path(folder).mkdir(parents=True, exist_ok=True)
                else:
                    continue
            if folder not in self._watch.directories():
                self._watch.addPath(folder)
            st = self._read(folder)
            names = {i["name"] for i in st["items"] if not i["partial"]}
            seen = self._known.get(folder)
            if seen is not None and not first:
                for i in st["items"]:
                    if not i["partial"] and i["name"] not in seen and time.time() - i["time"] < 120:
                        self.landed.emit(folder, i["name"], i["kind"])
                        break
            self._known[folder] = names
            stacks.append(st)
        self._stacks = stacks
        self._read_desktop()
        self.changed.emit()

    def _read_desktop(self) -> None:
        folder = str(self._desk_folder)
        if not self._desk_folder.is_dir():
            self._desk = []
            return
        if folder not in self._watch.directories():
            self._watch.addPath(folder)
        rows = [i for i in self._read(folder)["items"] if not i["partial"]]
        rows.sort(key=lambda i: (i["kind"] != "folder", i["name"].lower()))
        self._desk = rows
        gone = set(self._desk_places) - {i["name"] for i in rows}
        if gone and len(rows) < 60:                    # (files that left the desktop: their places are free again)
            for name in gone:
                del self._desk_places[name]
            self._save_places()

    def _save_places(self) -> None:
        try:
            store().write_json(DESK_PLACES, self._desk_places, mode=None)
        except (OSError, ImportError):
            pass

    def _tick_downloads(self) -> None:
        if any(s["busy"] for s in self._stacks):
            self.refresh()

    def _read_cfg(self) -> dict:
        """What's chosen: the file's, with this dock's own changes that aren't in it yet."""
        try:
            saved = self._later.read() if self._later is not None else read_saved(CONFIG, {}, "Dock stacks")
            return {**self._cfg, **{k: v for k, v in saved.items() if k in self._cfg}}
        except ValueError:
            self._later.change(lambda data: None)     # keep the damaged file under the writer's lock
            return self._cfg
        except (OSError, AttributeError):
            return self._cfg

    def _reload_cfg(self) -> None:
        new = self._read_cfg()
        if new != self._cfg:
            self._cfg = new
            self.refresh()

    def _save(self, change) -> None:
        """One change, into stacks.json as it is by then (Settings changes it too), without the dock waiting for it."""
        if self._later is None:
            try:
                self._later = store().Later(CONFIG, mode=None, indent=1, damaged=self._recover_cfg,
                                             failed=lambda err: print(f"Could not save the dock's stacks: {err}", file=sys.stderr))
            except ImportError:
                return
        self._later.change(change)
        self._cfg = self._read_cfg()

    def _recover_cfg(self, err) -> dict:
        report_saved_problem("Dock stacks", err)
        return dict(self._cfg)

    def _clear_old(self) -> None:
        """Clear out: downloads older than 30 days go to the Bin (only if turned on)."""
        if self._demo or not self._cfg.get("clear30"):
            return
        from gi.repository import Gio
        cutoff = time.time() - 30 * 86400
        folder = Path.home() / "Downloads"
        try:
            with os.scandir(folder) as entries:
                paths = [Path(e.path) for e in entries if not e.name.startswith(".") and not e.name.lower().endswith(PARTS)]
        except OSError:
            return
        trashed = []
        for path in paths:
            try:
                info = path.lstat()
                # On Linux a newly copied or renamed file has a fresh change time even if it keeps an old mtime.
                if stat.S_ISREG(info.st_mode) and max(info.st_mtime, info.st_ctime) < cutoff:
                    if Gio.File.new_for_path(str(path)).trash(None):
                        trashed.append(path.name)
            except Exception:  # noqa: BLE001 — a file that won't go stays
                pass
        if trashed:
            self._notice("Downloads moved to the Trash", _listed(sorted(trashed)))
        self.refresh()

    @staticmethod
    def _notice(title: str, message: str) -> None:
        from html import escape
        QProcess.startDetached("notify-send", ["-a", "Sunna OS", "--", title, escape(message)])

    def _move_files(self, paths: list[Path], folder: Path, cell=None) -> bool:
        moved, errors, copying = [], [], []
        for at, source in enumerate(paths):
            target = folder / source.name
            if source in self._moving:
                errors.append(f"{source.name} — A move is already in progress.")
                continue
            try:
                move_without_replace(source, target)
            except OSError as err:
                if err.errno == errno.EXDEV:
                    copying.append((at, source, target))
                    self._moving.add(source)
                else:
                    errors.append(f"{source.name} — {_move_problem(err)}")
            else:
                moved.append((at, source.name))
        if not copying:
            self._finish_moves(moved, errors, (cell, (), "moved"))
            return bool(moved)

        def work():
            for at, source, target in copying:
                try:
                    copy_then_remove(source, target)
                except OSError as err:
                    errors.append(f"{source.name} — {_move_problem(err)}")
                else:
                    moved.append((at, source.name))
            self._moved.emit(moved, errors, (cell, tuple(source for _, source, _ in copying), "moved"))

        threading.Thread(target=work, name="moving files from the dock").start()
        return True                        # the move was accepted; the dock is updated when copying finishes

    def _copy_files(self, paths: list[Path], folder: Path, cell=None) -> None:
        """Copy files in on a thread, as a photo or a video can be large. A name already taken gets a number."""
        store()                              # locates the installed apps modules in the shell
        from huginn_app_core import free_name

        def work():
            copied, errors = [], []
            for at, source in enumerate(paths):
                try:
                    target = free_name(folder, source.name)
                    copy_without_replace(source, target)
                except OSError as err:
                    errors.append(f"{source.name} — {_copy_problem(err)}")
                else:
                    copied.append((at, target.name))
            self._moved.emit(copied, errors, (cell, (), "copied"))

        threading.Thread(target=work, name="copying files from a drag").start()

    @Slot(object, object, object)
    def _finish_moves(self, moved, errors, details) -> None:
        cell, copying, done = details             # done: "moved" or "copied", for the notice
        self._moving.difference_update(copying)
        if errors:
            self._notice(f"Some items couldn’t be {done}", _listed(errors))
        self.refresh()
        if cell is not None and moved:
            self.placeOnDesktop(min(moved)[1], *cell)

    # ------------------------------------------------------------------ what the dock does
    @Slot(str)
    def open(self, path: str) -> None:
        if path and not self._demo:
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    @Slot(str)
    def showInFiles(self, path: str) -> None:
        if not path or self._demo:
            return
        from PySide6.QtCore import QProcess
        target = path if os.path.isdir(path) else str(Path(path).parent)
        here = Path(__file__).resolve().parent
        files_app = next((p for p in (here.parent / "apps" / "huginn_app.py", Path("/usr/share/huginn-apps/huginn_app.py")) if p.exists()), None)
        if files_app:
            QProcess.startDetached("python3", [str(files_app), "files", target])
        else:
            QProcess.startDetached("xdg-open", [target])

    @Slot(str)
    def copy(self, path: str) -> None:
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(path)])
        data.setData("x-special/gnome-copied-files", f"copy\n{QUrl.fromLocalFile(path).toString()}".encode())
        QGuiApplication.clipboard().setMimeData(data)

    @Slot(str, str, result=bool)
    def moveTo(self, path: str, where: str) -> bool:
        """Move to one of the home folders (Desktop, Documents, Pictures…) or any folder path."""
        dest = Path(where) if os.path.isabs(where) else Path.home() / where
        if self._demo or not path:
            return False
        return self._move_files([Path(path)], dest)

    @Slot(str, str, result=bool)
    def rename(self, path: str, new: str) -> bool:
        new = new.strip()
        if self._demo or not path or not new or "/" in new:
            return False
        target = Path(path).with_name(new)
        if target.exists():
            return False
        try:
            os.rename(path, target)
        except OSError:
            return False
        self.refresh()
        return True

    @Slot(str)
    def trash(self, path: str) -> None:
        if self._demo or not path:
            return
        from gi.repository import Gio
        try:
            Gio.File.new_for_path(path).trash(None)
        except Exception:  # noqa: BLE001
            pass
        self.refresh()

    @Slot(str, "QVariantList", bool)
    def dropInto(self, folder: str, urls: list, keep: bool) -> None:
        """Files dropped on a stack's tile go into its folder. keep: the app they come from only lets them be copied."""
        if self._demo:
            return
        self._drop_into(Path(folder), urls, keep)

    def _drop_into(self, folder: Path, urls: list, keep: bool, cell=None) -> None:
        paths = []
        for u in urls:
            src = QUrl(u).toLocalFile() if not isinstance(u, QUrl) else u.toLocalFile()
            if src and Path(src).parent != folder:
                paths.append(Path(src))
        paths = list(dict.fromkeys(paths))
        if paths and keep:
            self._copy_files(paths, folder, cell)
        elif paths:
            self._move_files(paths, folder, cell)

    @Slot(str, result=bool)
    def addFolder(self, url: str) -> bool:
        """A folder dragged onto the dock's end becomes a stack."""
        folder = QUrl(url).toLocalFile() if "://" in url else url
        if not folder or not os.path.isdir(folder) or folder in self._cfg["folders"]:
            return False
        shown = list(self._cfg["folders"])                         # (for a file that doesn't say yet)

        def add(data: dict) -> None:
            have = data.get("folders", shown)
            if folder not in have:
                data["folders"] = [*have, folder]
        self._save(add)
        self.refresh()
        return True

    @Slot(str)
    def removeFolder(self, folder: str) -> None:
        if folder in self._cfg["folders"] and Path(folder) != Path.home() / "Downloads":
            shown = list(self._cfg["folders"])
            self._save(lambda data: data.update(folders=[f for f in data.get("folders", shown) if f != folder]))
            self.refresh()

    @Slot(str, str)
    def setOption(self, key: str, value: str) -> None:
        if key in ("sort", "view") or key == "clear30":
            new = value == "true" if key == "clear30" else value
            self._save(lambda data: data.update({key: new}))
            self.refresh()
            if key == "clear30" and self._cfg[key]:
                self._clear_old()

    stacks = Property("QVariantList", lambda self: self._stacks, notify=changed)
    # the desktop's own files (Settings › Desktop & Dock › Files on the desktop)
    desktop = Property("QVariantList", lambda self: self._desk, notify=changed)
    desktopFolder = Property(str, lambda self: str(self._desk_folder), constant=True)
    desktopPlaces = Property("QVariantMap", lambda self: self._desk_places, notify=changed)

    @Slot(str, int, int)
    def placeOnDesktop(self, name: str, column: int, row: int) -> None:
        """A file's icon was dragged to another cell of the desktop's grid. One already there swaps with it."""
        if not name or not (0 <= column < 200 and 0 <= row < 200):
            return
        was = self._desk_places.get(name)
        for other, at in list(self._desk_places.items()):
            if other != name and at == [column, row]:
                if was:
                    self._desk_places[other] = was
                else:
                    del self._desk_places[other]
        self._desk_places[name] = [column, row]
        if not self._demo:
            self._save_places()
        self.changed.emit()

    @Slot("QVariantList", int, int, bool)
    def dropOnDesktop(self, urls: list, column: int, row: int, keep: bool) -> None:
        """Files dropped on the desktop from somewhere else go into the Desktop folder, the first at that cell. They
        move there, or are copied (keep) when the app they come from only lets them be copied: a photo stays in Photos."""
        if self._demo:
            return
        self._drop_into(self._desk_folder, urls, keep, (column, row))

    @Slot(result=str)
    def newDesktopFolder(self) -> str:
        """A new folder on the desktop ("New Folder", "New Folder 2", …). Returns its name."""
        if self._demo:
            return ""
        try:
            self._desk_folder.mkdir(parents=True, exist_ok=True)
            for n in range(1, 200):
                name = "New Folder" if n == 1 else f"New Folder {n}"
                if not (self._desk_folder / name).exists():
                    (self._desk_folder / name).mkdir()
                    self.refresh()
                    return name
        except OSError:
            pass
        return ""
    options = Property("QVariantMap", lambda self: {k: self._cfg[k] for k in ("sort", "view", "clear30")}, notify=changed)
