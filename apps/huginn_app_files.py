"""Files (apps/qml/Files.qml): folders, drives, the network and the Trash; copying, moving, searching and compressing.

It never imports huginn_app.
"""
import datetime as dt
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote, unquote

from PySide6.QtCore import (Property, QFileSystemWatcher, QMimeData, QMimeDatabase, QObject, QStandardPaths, Qt,
                            QTimer, QUrl, Signal, Slot)
from PySide6.QtGui import QDesktopServices, QGuiApplication

from huginn_app_core import (_rm, _uid, copy_stat, DATA_HOME, file_kind, free_name, fsync_dir, fsync_file, human_size,
                             IMAGES, move_to_trash, natural, send_by_mail, trash_home, trash_items, VIDEO)
from huginn_app_documents import TEXT_LIMIT, TEXT_SUFFIXES
from huginn_app_thumbs import OFFICE_THUMBS

HERE = Path(__file__).resolve().parent
KIND_NAMES = {"folder": "Folder", "image": "Picture", "music": "Audio", "video": "Video", "doc": "Document", "file": "File"}
TRASH = "trash:"
FIND_LIMIT = 500
THUMBED = IMAGES | VIDEO | {".pdf"} | OFFICE_THUMBS
MAX_TABS = 12
READ_INSIDE = {".pdf", ".docx", ".odt", ".xlsx", ".ods", ".pptx", ".odp"}
NET_SCHEMES = ("smb", "sftp", "ssh", "ftp", "ftps", "dav", "davs", "nfs", "afp")
LIVE_MOUNTS = ("/", "/boot", "/boot/efi", "/cdrom", "/rofs")


class Files(QObject):
    changed = Signal()
    failed = Signal(str)        # something went wrong, in plain words
    said = Signal(str)          # something worth a line: "3 items moved to the Trash"
    clipChanged = Signal()
    jobChanged = Signal()
    drivesChanged = Signal()
    unlockingChanged = Signal()
    unlockFinished = Signal(str, str)
    _unlockResult = Signal(str, object, str, str, str)
    undoChanged = Signal()
    _finished = Signal(str, str, bool)
    _found = Signal(int)
    summarized = Signal(str, str, str)   # a file's path, its summary, or why there isn't one (Huginn AI)
    _summed = Signal(str, str, str)
    vcsChanged = Signal()
    _vcs_got = Signal(str, str, object)  # a folder, "p4" / "lfs" / "", {name: mark}: who has which file (Perforce, Git LFS locks)

    def __init__(self, start: Path, persist: bool = True):
        super().__init__()
        self._unlocking = False
        self._unlockResult.connect(self._after_unlock, Qt.ConnectionType.QueuedConnection)
        self._start_pick = ""
        if start.is_file():                                      # opened on a file: show its folder with it selected
            self._start_pick, start = str(start), start.parent
        self._path, self._back, self._forward = start, [], []
        self._in_trash = False
        self._find, self._hits, self._finding, self._find_run = "", [], False, 0
        self._undo, self._undo_note, self._redo = None, "", None
        self._trash_n = None
        self._inside, self._notes = False, {}
        self._vcs_kind, self._vcs_marks, self._vcs_run = "", {}, 0     # Perforce check-outs and Git LFS locks in the folder shown
        self._vcs_got.connect(self._vcs_back)
        QTimer.singleShot(0, self._vcs_look)                    # (for the folder it opens on)
        self._tabs, self._tab = [None], 0                        # the open tab's state is live; the others wait in here
        self._gvfs = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{_uid()}") / "gvfs"
        self._net_proc, self._net_wait, self._net_reply = None, threading.Event(), None
        self.changed.connect(self._changed_first)
        self._found.connect(self._on_found)
        self._scanned.connect(self.drivesChanged)
        self._watch = QFileSystemWatcher(self)
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.setInterval(350)
        self._settle.timeout.connect(self._seen_change)
        self._watch.directoryChanged.connect(lambda _p: self._settle.start())
        self._prefs_file = DATA_HOME / "files.json" if persist else None
        self._prefs_later = None
        prefs = {}
        if self._prefs_file:
            import huginn_store

            self._prefs_later = huginn_store.Later(self._prefs_file, mode=None,
                                                   failed=lambda err: self.failed.emit(f"Couldn't save Files settings. {err}"))
            try:
                with huginn_store.locked(self._prefs_file, wait=0):
                    prefs = huginn_store.read_json(self._prefs_file, {})
            except huginn_store.Busy:
                try:
                    prefs = self._prefs_later.read()
                except (OSError, ValueError) as err:
                    QTimer.singleShot(0, lambda err=err: self.failed.emit(f"Couldn't read Files settings. {err}"))
            except (huginn_store.Damaged, OSError) as err:
                QTimer.singleShot(0, lambda err=err: self.failed.emit(f"Couldn't read Files settings. {err}"))
        self._hidden = bool(prefs.get("hidden", False))
        self._grid = bool(prefs.get("grid", True))
        self._sort = prefs.get("sort") if prefs.get("sort") in ("name", "date", "size", "kind") else "name"
        self._down = bool(prefs.get("down", False))
        servers, pins = prefs.get("servers"), prefs.get("pins")
        self._servers = [a for a in servers if isinstance(a, str)][:6] if isinstance(servers, list) else []
        self._pins = [a for a in pins if isinstance(a, str)][:12] if isinstance(pins, list) else []
        self._saved_preferences = self._preferences()
        self._nearby, self._scanning = [], False
        self._clip, self._cut = [], False
        self._busy, self._job_text, self._progress, self._stop, self._worker = False, "", 0.0, False, None
        self._drives, self._internal = [], []
        self._finished.connect(self._after_job)
        board = QGuiApplication.clipboard() if QGuiApplication.instance() else None
        if board:
            board.dataChanged.connect(self.clipChanged)
        self.refreshDrives()
        self._watch_here()

    def _changed_first(self) -> None:
        self._trash_n = None

    def _watch_here(self) -> None:
        """Watch the folder being shown, so what other apps do in it shows up by itself."""
        old = self._watch.directories()
        if old:
            self._watch.removePaths(old)
        if self._in_trash:
            self._watch.addPath(str(trash_home() / "files"))
        elif not self._find:
            self._watch.addPath(str(self._path))

    def _seen_change(self) -> None:
        if self._busy:
            self._settle.start()                                  # our own job is writing here: wait until it ends
        else:
            self.changed.emit()

    def _preferences(self) -> dict:
        return {"hidden": self._hidden, "grid": self._grid, "sort": self._sort, "down": self._down,
                "servers": list(self._servers), "pins": list(self._pins)}

    def _keep(self) -> None:
        if self._prefs_later is None:
            return
        now = self._preferences()
        changed = {key: value for key, value in now.items() if value != self._saved_preferences[key]}
        if changed:
            self._saved_preferences = now
            self._prefs_later.change(lambda data: data.update(changed))

    def _remember_drive(self, uuid: str, on: bool) -> None:
        import huginn_drives as hdrives
        import huginn_store

        if not self._prefs_later.settle(0):
            hdrives.keep(self._prefs_file, uuid, on, later=self._prefs_later)
            return
        try:
            hdrives.keep(self._prefs_file, uuid, on, wait=0)
        except huginn_store.Busy:
            hdrives.keep(self._prefs_file, uuid, on, later=self._prefs_later)
        except (huginn_store.Damaged, OSError) as err:
            self.failed.emit(f"Couldn't save the remembered drives. {err}")

    def _std(self, which) -> str:
        return QStandardPaths.writableLocation(which)

    @Property("QVariantList", constant=True)
    def places(self):
        sp = QStandardPaths
        rows = [("Home", "home", str(Path.home())), ("Desktop", "desktop", self._std(sp.DesktopLocation)),
                ("Documents", "doc", self._std(sp.DocumentsLocation)), ("Downloads", "download", self._std(sp.DownloadLocation)),
                ("Pictures", "image", self._std(sp.PicturesLocation)), ("Music", "music", self._std(sp.MusicLocation)),
                ("Videos", "video", self._std(sp.MoviesLocation))]
        return [{"name": n, "icon": i, "path": p} for n, i, p in rows if p]

    path = Property(str, lambda self: TRASH if self._in_trash else str(self._path), notify=changed)
    name = Property(str, lambda self: "Trash" if self._in_trash else self._label(self._path), notify=changed)
    startPick = Property(str, lambda self: self._start_pick, constant=True)
    finding = Property(str, lambda self: self._find, notify=changed)            # what a search through subfolders is for, or ""
    stillFinding = Property(bool, lambda self: self._finding, notify=changed)

    @Property(str, notify=changed)
    def free(self):
        if self._in_trash:
            return ""
        try:
            return human_size(shutil.disk_usage(self._path).free) + " free"
        except OSError:
            return ""
    inTrash = Property(bool, lambda self: self._in_trash, notify=changed)
    canBack = Property(bool, lambda self: bool(self._back), notify=changed)
    canForward = Property(bool, lambda self: bool(self._forward), notify=changed)
    canUp = Property(bool, lambda self: not self._in_trash and self._path.parent not in (self._path, self._gvfs), notify=changed)
    showHidden = Property(bool, lambda self: self._hidden, notify=changed)
    grid = Property(bool, lambda self: self._grid, notify=changed)
    sortBy = Property(str, lambda self: self._sort, notify=changed)
    sortDown = Property(bool, lambda self: self._down, notify=changed)
    canWrite = Property(bool, lambda self: not self._in_trash and not self._find and os.access(self._path, os.W_OK), notify=changed)

    @Property("QVariantList", notify=changed)
    def crumbs(self):
        if self._in_trash:
            return [{"name": "Trash", "path": TRASH}]
        home, parts, out = Path.home(), [], []
        p = self._path
        while True:
            parts.append(p)
            if p == home or p.parent == p or p.parent == self._gvfs:      # a network place starts at its own top
                break
            p = p.parent
        for p in reversed(parts):
            out.append({"name": self._label(p), "path": str(p)})
        return out

    def _label(self, p: Path) -> str:
        """What a folder is called in the path, on a tab and in the title."""
        return "Home" if p == Path.home() else self._net_name(p.name) if p.parent == self._gvfs else (p.name or "/")

    @staticmethod
    def _day(stamp: float) -> str:
        return dt.datetime.fromtimestamp(stamp).strftime("%b %-d, %Y" if os.name != "nt" else "%b %d, %Y")

    def _row(self, shown: str, real: Path, st, stamp: float, origin: str = "") -> dict:
        is_dir = real.is_dir() and not (self._in_trash and real.is_symlink())
        kind = "folder" if is_dir else file_kind(Path(shown))
        return {"name": shown, "path": str(real), "dir": is_dir, "kind": kind, "bytes": 0 if is_dir else st.st_size,
                "size": "" if is_dir else human_size(st.st_size), "stamp": stamp, "modified": self._day(stamp),
                "from": origin, "link": real.is_symlink(),
                "thumb": not is_dir and Path(shown).suffix.lower() in THUMBED}

    @Property("QVariantList", notify=changed)
    def entries(self):
        rows = []
        if self._in_trash:
            for it in trash_items():
                try:
                    st = os.lstat(it["item"])
                except OSError:
                    continue
                where = str(Path(it["origin"]).parent) if it["origin"] else ""
                home = str(Path.home())
                rows.append(self._row(it["name"], it["item"], st, it["when"], "Home" + where[len(home):] if where.startswith(home) else where))
        elif self._find:
            for hit in list(self._hits):
                try:
                    st = hit.stat()
                except OSError:
                    continue
                inside = os.path.relpath(hit.parent, self._path)
                row = self._row(hit.name, hit, st, st.st_mtime, "Here" if inside == "." else inside)
                row["line"] = self._notes.get(str(hit), "")
                rows.append(row)
        else:
            try:
                children = list(self._path.iterdir())
            except OSError as err:
                self.failed.emit(f"Can't open this folder: {err.strerror or err}")
                return rows
            for child in children:
                if child.name.startswith(".") and not self._hidden:
                    continue
                try:
                    st = child.stat()
                except OSError:
                    try:
                        st = child.lstat()                       # a link that points nowhere still shows
                    except OSError:
                        continue
                rows.append(self._row(child.name, child, st, st.st_mtime))
        keys = {"name": lambda r: natural(r["name"]), "date": lambda r: r["stamp"], "size": lambda r: r["bytes"],
                "kind": lambda r: (r["kind"], Path(r["name"]).suffix.lower())}
        rows.sort(key=lambda r: natural(r["name"]))
        if self._sort != "name" or self._down:
            rows.sort(key=keys[self._sort], reverse=self._down)
        rows.sort(key=lambda r: not r["dir"])                    # folders first, always
        return rows

    @Property(int, notify=changed)
    def trashCount(self):
        if self._trash_n is None:
            self._trash_n = len(trash_items())
        return self._trash_n

    # ------------------------------------------------------------------ moving around
    def _go(self, target, remember: bool = True) -> None:
        if target != TRASH and not Path(target).is_dir():
            self.failed.emit("That folder no longer exists.")
            return
        here = TRASH if self._in_trash else self._path
        if remember and target != here:
            self._back.append(here)
            self._forward.clear()
        self._in_trash = target == TRASH
        if not self._in_trash:
            self._path = Path(target)
        self._find, self._hits, self._finding = "", [], False
        self._find_run += 1
        self._watch_here()
        self.changed.emit()
        self._vcs_look()

    def _vcs_look(self) -> None:
        """Who has which file here, asked on a worker thread: Perforce (when its p4 is installed and this is in a
        workspace) or Git LFS's locks (in a repository with lockable files). Nothing is asked anywhere else."""
        self._vcs_run += 1
        run, folder = self._vcs_run, self._path
        self._vcs_kind, self._vcs_marks = "", {}
        self.vcsChanged.emit()
        if self._in_trash or str(folder).startswith(str(self._gvfs)):
            return

        def work():
            try:
                import huginn_vcs
                kind = "p4" if huginn_vcs.p4_installed() and huginn_vcs.p4_info(folder) else ""
                if not kind:
                    top = huginn_vcs.top_of(folder) if shutil.which("git") else None
                    if top is not None and huginn_vcs.lfs_installed():
                        try:
                            pats = huginn_vcs.parse_gitattributes((top / ".gitattributes").read_text(encoding="utf-8", errors="replace"))
                        except OSError:
                            pats = []
                        kind = "lfs" if any(p["lockable"] for p in pats) else ""
                marks = huginn_vcs.folder_marks(folder) if kind else {}
            except Exception:                                   # noqa: BLE001  (no marks is the quiet answer)
                kind, marks = "", {}
            if run == self._vcs_run:
                self._vcs_got.emit(str(folder), kind, marks)
        threading.Thread(target=work, daemon=True).start()

    def _vcs_back(self, folder: str, kind: str, marks) -> None:
        if folder == str(self._path) and not self._in_trash:
            self._vcs_kind, self._vcs_marks = kind, dict(marks)
            self.vcsChanged.emit()

    vcsKind = Property(str, lambda self: self._vcs_kind, notify=vcsChanged)
    vcsMarks = Property("QVariantMap", lambda self: self._vcs_marks, notify=vcsChanged)

    @Slot(str)
    def vcsClaim(self, path: str) -> None:
        """Lock (Git LFS) or check out (Perforce) a file, so only you change it."""
        import huginn_vcs
        why = huginn_vcs.claim(path)
        if why:
            self.failed.emit(why)
        else:
            self.said.emit(f"{'Checked out' if self._vcs_kind == 'p4' else 'Locked'} {Path(path).name}")
        self._vcs_look()

    @Slot(str)
    def vcsRelease(self, path: str) -> None:
        import huginn_vcs
        why = huginn_vcs.release(path)
        if why:
            self.failed.emit(why)
        else:
            self.said.emit(f"{'Reverted' if self._vcs_kind == 'p4' else 'Unlocked'} {Path(path).name}")
        self._vcs_look()

    @Slot(str)
    def open(self, path: str) -> None:
        if path == TRASH:
            self._go(TRASH)
            return
        target = Path(path)
        if not target.exists() and not self._in_trash and str(target) in {p["path"] for p in self.places}:
            try:                                  # Desktop, Documents, Videos…: a place in the bar is always there to go to
                target.mkdir(parents=True, exist_ok=True)
            except OSError as err:
                self.failed.emit(f"Couldn't make your {target.name} folder: {err.strerror or err}")
                return
        inside_trash = str(target).startswith(str(trash_home()))
        if self._in_trash and inside_trash:                   # something in the Bin: it opens once it's put back
            self.said.emit("Put it back to open it.")
        elif target.is_dir():
            self._go(target)
        elif not target.exists():
            self.failed.emit(f"“{target.name}” isn't there any more.")
        elif not QDesktopServices.openUrl(QUrl.fromLocalFile(str(target))):
            self.failed.emit("No app is set up to open this kind of file.")

    @Slot()
    def back(self) -> None:
        if self._back:
            self._forward.append(TRASH if self._in_trash else self._path)
            self._go(self._back.pop(), remember=False)

    @Slot()
    def forward(self) -> None:
        if self._forward:
            self._back.append(TRASH if self._in_trash else self._path)
            self._go(self._forward.pop(), remember=False)

    @Slot()
    def up(self) -> None:
        if not self._in_trash and self._path.parent != self._gvfs:
            self._go(self._path.parent)

    @Slot()
    def refresh(self) -> None:
        self.changed.emit()

    @Slot()
    def toggleHidden(self) -> None:
        self._hidden = not self._hidden
        self._keep()
        self.changed.emit()

    @Slot()
    def toggleGrid(self) -> None:
        self._grid = not self._grid
        self._keep()
        self.changed.emit()

    @Slot(str)
    def sort(self, by: str) -> None:
        """Sort by name, date, size or kind; asking for the same one again turns it round."""
        if by not in ("name", "date", "size", "kind"):
            return
        self._down = (not self._down) if by == self._sort else by in ("date", "size")    # newest and biggest first
        self._sort = by
        self._keep()
        self.changed.emit()

    # ------------------------------------------------------------------ tabs: several folders in one window
    def _state(self) -> dict:
        return {"path": self._path, "back": self._back, "forward": self._forward, "trash": self._in_trash}

    @Property("QVariantList", notify=changed)
    def tabs(self):
        out = []
        for i, st in enumerate(self._tabs):
            st = self._state() if i == self._tab else st
            out.append({"name": "Trash" if st["trash"] else self._label(st["path"]),
                        "path": TRASH if st["trash"] else str(st["path"])})
        return out

    tab = Property(int, lambda self: self._tab, notify=changed)

    def _show_tab(self, index: int) -> None:
        st = self._tabs[index]
        self._tab, self._tabs[index] = index, None
        self._path, self._back, self._forward, self._in_trash = st["path"], st["back"], st["forward"], st["trash"]
        if not self._in_trash and not self._path.is_dir():       # its folder went away while it was in the background
            self._path, self._back, self._forward = Path.home(), [], []
        self._find, self._hits, self._finding = "", [], False
        self._find_run += 1
        self._watch_here()
        self.changed.emit()

    @Slot(str)
    def newTab(self, path: str) -> None:
        """Open a folder in a new tab ("" for the one being shown)."""
        if len(self._tabs) >= MAX_TABS:
            self.failed.emit(f"{MAX_TABS} tabs is the most one window holds.")
            return
        target = Path(path) if path and path != TRASH and Path(path).is_dir() else self._path
        self._tabs[self._tab] = self._state()
        self._tabs.insert(self._tab + 1, {"path": target, "back": [], "forward": [], "trash": path == TRASH})
        self._show_tab(self._tab + 1)

    @Slot(int)
    def selectTab(self, index: int) -> None:
        if 0 <= index < len(self._tabs) and index != self._tab:
            self._tabs[self._tab] = self._state()
            self._show_tab(index)

    @Slot(int)
    def stepTab(self, by: int) -> None:
        if len(self._tabs) > 1:
            self.selectTab((self._tab + by) % len(self._tabs))

    @Slot(int)
    def closeTab(self, index: int) -> None:
        if not 0 <= index < len(self._tabs) or len(self._tabs) == 1:
            return
        if index == self._tab:
            self._tabs.pop(index)
            self._show_tab(min(index, len(self._tabs) - 1))
        else:
            self._tabs.pop(index)
            if index < self._tab:
                self._tab -= 1
            self.changed.emit()

    def _all_paths_leave(self, root: str) -> None:
        """A drive or server is going away: no tab may be left looking at it."""
        root = root.rstrip("/") + "/"
        for i, st in enumerate(self._tabs):
            if st and (str(st["path"]) + "/").startswith(root):
                self._tabs[i] = {"path": Path.home(), "back": [], "forward": [], "trash": st["trash"]}
        self._back = [p for p in self._back if p == TRASH or not (str(p) + "/").startswith(root)]
        self._forward = [p for p in self._forward if p == TRASH or not (str(p) + "/").startswith(root)]
        if (str(self._path) + "/").startswith(root):
            if self._in_trash:
                self._path = Path.home()
            else:
                self._go(Path.home(), remember=False)

    # ------------------------------------------------------------------ network places (shared folders, servers)
    servers = Property("QVariantList", lambda self: list(self._servers), notify=drivesChanged)     # addresses used before; never passwords
    netAsk = Signal("QVariantMap")                               # the server wants a name and password, or an answer

    @staticmethod
    def tidy_address(text: str) -> str:
        """What someone types → an address: \\\\nas\\films and //nas/films become smb://nas/films. "" if it isn't one."""
        text = text.strip().replace("\\", "/")
        if text.startswith("//") and len(text) > 2:
            text = "smb:" + text
        scheme, sep, rest = text.partition("://")
        if not sep or scheme.lower() not in NET_SCHEMES or not rest.strip("/") or any(c in text for c in " \n\t"):
            return ""
        return ("sftp" if scheme.lower() == "ssh" else scheme.lower()) + "://" + rest

    @staticmethod
    def _net_name(folder: str) -> str:
        """gvfs names its mounts "smb-share:server=nas,share=films": make that "films on nas"."""
        kind, _, rest = folder.partition(":")
        bits = dict(b.split("=", 1) for b in rest.split(",") if "=" in b)
        host = unquote(bits.get("host") or bits.get("server") or "")
        share = unquote(bits.get("share") or "")
        if kind == "smb-share" and share:
            return f"{share} on {host}"
        return host or folder

    def _net_mounts(self) -> list:
        try:
            names = sorted(os.listdir(self._gvfs))
        except OSError:
            return []
        return [{"dev": str(self._gvfs / n), "name": self._net_name(n), "path": str(self._gvfs / n), "mounted": True,
                 "locked": False, "lock": "", "net": True} for n in names if ":" in n]

    def _net_env(self) -> dict:
        return dict(os.environ, LC_ALL="C", LANGUAGE="C")

    @Slot(str)
    def connectTo(self, text: str) -> None:
        """Connect to a shared folder or server and open it. If it wants a name, password or an answer, netAsk says so
        and the connection waits for netAnswer. A password goes straight down a pipe to the system and is not kept."""
        address = self.tidy_address(text)
        if not address:
            self.failed.emit("That isn't an address Files knows. Try smb://computer/folder or sftp://server.")
            return
        if self._busy:
            return
        if not shutil.which("gio"):
            self.failed.emit("Network places need the system's sharing parts (gvfs), which aren't installed.")
            return
        self._net_wait.clear()
        self._net_reply = None

        def ask(what: dict):
            self._net_reply = None
            self._net_wait.clear()
            self.netAsk.emit(what)
            while not self._net_wait.wait(0.2):
                if self._stop:
                    return None
            return self._net_reply

        def work():
            try:
                proc = subprocess.Popen(["gio", "mount", address], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        env=self._net_env())
            except OSError as err:
                return "", f"Couldn't connect: {err.strerror or err}", False
            self._net_proc = proc
            said, given, tries = b"", {}, 0

            def send(line: str) -> None:
                proc.stdin.write(line.encode() + b"\n")
                proc.stdin.flush()
            try:
                while True:
                    ch = proc.stdout.read(1)
                    if not ch:
                        break
                    said += ch
                    tail = said.rsplit(b"\n", 1)[-1].decode("utf-8", "replace")
                    prompt = re.match(r"^(User|Domain|Password|Choice)\b[^:]*: $", tail)
                    if not prompt:
                        continue
                    kind = prompt.group(1)
                    before = said.decode("utf-8", "replace").rsplit("\n", 1)[0].strip()
                    said = b""
                    if kind == "Choice":
                        lines = before.splitlines()
                        choices = [m.group(1) for m in (re.match(r"^\[\d+\] (.*)$", ln.strip()) for ln in lines) if m]
                        reply = ask({"kind": "choice", "address": address, "choices": choices,
                                     "message": "\n".join(ln for ln in lines if not re.match(r"^\[\d+\] ", ln.strip())).strip()})
                        if reply is None:
                            raise InterruptedError
                        send(str(int(reply.get("choice", 0)) + 1))
                        continue
                    if kind == "Password" and "password" in given:
                        send(given.pop("password"))                # the one typed beside the name, used once
                        continue
                    if kind == "Domain":
                        send(given.pop("domain", ""))              # an empty line takes the server's own default
                        continue
                    default = re.search(r"\[(.*)\]", tail)
                    reply = ask({"kind": "login", "address": address, "needUser": kind == "User", "user": default.group(1) if default else "",
                                 "again": tries > 0})
                    if reply is None:
                        raise InterruptedError
                    tries += 1
                    user, domain = str(reply.get("user", "")), ""
                    if "\\" in user:                               # WORKGROUP\name
                        domain, user = user.split("\\", 1)
                    if kind == "User":
                        given = {"password": str(reply.get("password", "")), "domain": domain}
                        send(user)
                    else:
                        send(str(reply.get("password", "")))
                code = proc.wait(timeout=30)
            except InterruptedError:
                proc.kill()
                return "", "", False
            except (OSError, subprocess.SubprocessError) as err:
                proc.kill()
                return "", f"Couldn't connect: {getattr(err, 'strerror', None) or err}", False
            finally:
                self._net_proc = None
                given.clear()
            out = said.decode("utf-8", "replace").strip()
            if code != 0 and "already mounted" not in out.lower():
                low = out.lower()
                why = "the name or password wasn't accepted." if "denied" in low or "password" in low or "authentication" in low \
                    else "there is no computer at that address." if "resolve" in low or "no route" in low or "refused" in low or "timed out" in low or "not found" in low \
                    else "this kind of address isn't set up on this computer." if "not supported" in low \
                    else (out.splitlines()[-1].split(": ", 1)[-1] if out else "it didn't answer.")
                return "", f"Couldn't connect: {why}", False
            code, info = self._sh(["gio", "info", address], 20)
            where = next((ln.split(":", 1)[1].strip() for ln in info.splitlines() if ln.strip().startswith("local path:")), "")
            self._net_done = (address, where)
            return "", "", False
        self._net_done = None
        self._start(f"Connecting to {address.split('://', 1)[1].split('/')[0]}", work)

    @Slot("QVariantMap")
    def netAnswer(self, reply) -> None:
        self._net_reply = dict(reply)
        self._net_wait.set()

    @Slot()
    def netCancel(self) -> None:
        self._stop = True

    def _net_arrived(self) -> None:
        address, where = self._net_done
        self._net_done = None
        self._servers = ([address] + [a for a in self._servers if a != address])[:6]
        self._keep()
        self.refreshDrives()
        self.drivesChanged.emit()
        if where and Path(where).is_dir():
            self._go(Path(where))
        else:
            self.failed.emit("Connected, but this computer can't show it as a folder (gvfs-fuse isn't running).")

    @Slot(str)
    def forgetServer(self, address: str) -> None:
        self._servers = [a for a in self._servers if a != address]
        self._keep()
        self.drivesChanged.emit()

    @Slot(str, result=str)
    def goTo(self, text: str) -> str:
        """Go to a folder typed in by hand ("~/Music", "/media"). A file's path shows its folder. Returns "" or why not."""
        text = text.strip()
        if text.startswith("file://"):
            text = QUrl(text).toLocalFile()
        if not text:
            return "Type a folder's path."
        if self.tidy_address(text):
            self.connectTo(text)
            return ""
        if "://" in text or text.startswith("\\\\"):
            return "That isn't an address Files knows. Try smb://computer/folder or sftp://server."
        target = Path(os.path.expanduser(text))
        if not target.is_absolute():
            target = self._path / target
        target = Path(os.path.normpath(target))
        if target.is_dir():
            if not os.access(target, os.R_OK | os.X_OK):
                return "You aren't allowed to open that folder."
            self._go(target)
            return ""
        if os.path.lexists(target):
            self._go(target.parent)
            return ""
        return "There is no folder with that path."

    @Slot(str)
    def showIn(self, path: str) -> None:
        """Open the folder a search result or a trashed thing's original lives in."""
        parent = Path(path).parent
        if parent.is_dir():
            self._go(parent)

    @Slot()
    def openTerminal(self) -> None:
        if self._in_trash:
            return
        try:
            subprocess.Popen([sys.executable, str(HERE / "huginn_app.py"), "terminal", str(self._path)], start_new_session=True)
        except OSError as err:
            self.failed.emit(f"Couldn't open Terminal: {err.strerror or err}")

    # ------------------------------------------------------------------ searching through subfolders
    findsInside = Property(bool, lambda self: self._inside, notify=changed)

    @staticmethod
    def _line_with(path: str, want: str) -> str:
        """The first line of a text file that contains `want` ("12: the line"), or ""."""
        try:
            if os.path.getsize(path) > 2 * 1024 * 1024:
                return ""
            with open(path, "rb") as f:
                head = f.read(4096)
                if b"\0" in head:
                    return ""                                      # not text
                data = head + f.read()
        except OSError:
            return ""
        text = data.decode("utf-8", errors="replace")
        at = text.lower().find(want)
        if at < 0:
            return ""
        start, end = text.rfind("\n", 0, at) + 1, text.find("\n", at)
        line = text[start:end if end >= 0 else len(text)].strip()
        if len(line) > 90:
            cut = max(0, at - start - 30)
            line = ("…" if cut else "") + line[cut:cut + 90] + "…"
        return f"{text.count(chr(10), 0, at) + 1}: {line}"

    @staticmethod
    def _snip(text: str, at: int, want: str) -> str:
        start, end = max(0, at - 30), min(len(text), at + len(want) + 50)
        return ("…" if start else "") + " ".join(text[start:end].split()) + ("…" if end < len(text) else "")

    @classmethod
    def _doc_with(cls, path: str, want: str) -> str:
        """Where a PDF or an office file mentions `want` ("page 3: …the words…"), or ""."""
        suffix = os.path.splitext(path)[1].lower()
        try:
            if os.path.getsize(path) > 40 * 1024 * 1024:
                return ""
            if suffix == ".pdf":
                from PySide6.QtPdf import QPdfDocument
                doc = QPdfDocument(None)
                try:
                    if doc.load(path) != QPdfDocument.Error.None_:
                        return ""
                    for page in range(min(doc.pageCount(), 300)):
                        text = doc.getAllText(page).text()
                        at = text.lower().find(want)
                        if at >= 0:
                            return f"page {page + 1}: {cls._snip(text, at, want)}"
                finally:
                    doc.close()
                return ""
            import html
            import zipfile
            with zipfile.ZipFile(path) as z:
                names = z.namelist()
                if suffix in (".odt", ".ods", ".odp"):
                    parts = [("", "content.xml")]
                elif suffix == ".docx":
                    parts = [("", "word/document.xml")]
                elif suffix == ".xlsx":
                    parts = [("", "xl/sharedStrings.xml")]
                else:                                              # .pptx: one part per slide, in order
                    slides = sorted((n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=lambda n: int(re.findall(r"\d+", n)[-1]))
                    parts = [(f"slide {i + 1}: ", n) for i, n in enumerate(slides)]
                for label, member in parts:
                    if member not in names or z.getinfo(member).file_size > 30 * 1024 * 1024:
                        continue
                    text = html.unescape(re.sub(r"<[^>]+>", " ", z.read(member).decode("utf-8", "replace")))
                    at = text.lower().find(want)
                    if at >= 0:
                        return label + cls._snip(text, at, want)
        except Exception:                                          # a damaged or locked file is simply not a match
            return ""
        return ""

    @Slot(str, bool)
    def find(self, text: str, inside: bool = False) -> None:
        """Look for names containing `text` in this folder and every folder inside it; with `inside`, also for text
        files that contain it. "" goes back to the folder."""
        text = text.strip()
        self._inside = bool(inside) and bool(text)
        self._find_run += 1
        run = self._find_run
        if self._in_trash or not text:
            if self._find:
                self._find, self._hits, self._finding = "", [], False
                self._watch_here()
                self.changed.emit()
            return
        self._find, self._hits, self._finding, self._notes = text, [], True, {}
        self._watch_here()
        self.changed.emit()
        root, want, hidden, deep = self._path, text.lower(), self._hidden, self._inside
        notes = self._notes

        def look():
            hits, last, seen = [], time.monotonic(), 0
            for folder, dirs, files in os.walk(root):
                if run != self._find_run:
                    return
                if not hidden:
                    dirs[:] = [d for d in dirs if not d.startswith(".")]
                for name in dirs + files:
                    if want in name.lower() and (hidden or not name.startswith(".")):
                        hits.append(Path(folder) / name)
                if deep:
                    for name in files:
                        if run != self._find_run or len(hits) >= FIND_LIMIT:
                            break
                        if name.startswith(".") and not hidden:
                            continue
                        suffix = os.path.splitext(name)[1].lower()
                        if suffix in TEXT_SUFFIXES or suffix in (".csv", ".log", "") or suffix in READ_INSIDE:
                            full = os.path.join(folder, name)
                            line = self._doc_with(full, want) if suffix in READ_INSIDE else self._line_with(full, want)
                            if line:
                                notes[full] = line
                                if want not in name.lower():
                                    hits.append(Path(full))
                if len(hits) >= FIND_LIMIT:
                    break
                if len(hits) != seen and time.monotonic() - last > 0.25:
                    seen, last = len(hits), time.monotonic()
                    self._hits = hits[:]
                    self._found.emit(run)
            if run == self._find_run:
                self._hits = hits[:FIND_LIMIT]
                self._finding = False
                self._found.emit(run)
        self._finder = threading.Thread(target=look, daemon=True)
        self._finder.start()

    def _on_found(self, run: int) -> None:
        if run == self._find_run:
            self.changed.emit()

    foundTooMany = Property(bool, lambda self: bool(self._find) and len(self._hits) >= FIND_LIMIT, notify=changed)

    def wait_find(self) -> None:
        """For tests."""
        if getattr(self, "_finder", None):
            self._finder.join()

    # ------------------------------------------------------------------ opening with another app
    @staticmethod
    def _app_dirs() -> list:
        data = [os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")]
        data += (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
        return [Path(d) / "applications" for d in data if d] + [Path("/var/lib/flatpak/exports/share/applications")]

    @staticmethod
    def _read_entry(file: Path) -> dict:
        out, on = {}, False
        try:
            for line in file.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.strip()
                if line.startswith("["):
                    on = line == "[Desktop Entry]"
                elif on and "=" in line and not line.startswith("#"):
                    key, value = line.split("=", 1)
                    out.setdefault(key.strip(), value.strip())
        except OSError:
            pass
        return out

    def _kinds(self, path: str) -> list:
        """The file's type, then the wider types it also is (a Python file is also plain text)."""
        base = QMimeDatabase()
        kind = base.mimeTypeForFile(path)
        return [kind.name()] + [a for a in kind.allAncestors() if a != "application/octet-stream"]

    @staticmethod
    def _apps_file() -> Path:
        return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "mimeapps.list"

    def _default_for(self, kind: str) -> str:
        for file in [self._apps_file(), Path("/etc/xdg/mimeapps.list")]:
            on = False
            try:
                for line in file.read_text(encoding="utf-8", errors="replace").splitlines():
                    line = line.strip()
                    if line.startswith("["):
                        on = line == "[Default Applications]"
                    elif on and line.startswith(kind + "="):
                        return line.split("=", 1)[1].split(";")[0].strip()
            except OSError:
                pass
        return ""

    @Slot(str, result="QVariantList")
    def appsFor(self, path: str):
        """Apps that say they open this kind of file: [{id, name, usual}], the usual one first."""
        kinds = self._kinds(path)
        usual = next((d for d in (self._default_for(k) for k in kinds) if d), "")
        found = {}
        for folder in self._app_dirs():
            try:
                files = sorted(folder.glob("*.desktop"))
            except OSError:
                continue
            for file in files:
                if file.name in found:
                    continue                                       # an earlier folder (the user's own) wins
                entry = self._read_entry(file)
                if entry.get("Type", "Application") != "Application" or entry.get("NoDisplay") == "true" and file.name != usual \
                        or entry.get("Hidden") == "true" or not entry.get("Exec"):
                    found[file.name] = None
                    continue
                handles = [m for m in entry.get("MimeType", "").split(";") if m]
                rank = next((i for i, k in enumerate(kinds) if k in handles), None)
                found[file.name] = None if rank is None else {"id": file.name, "name": entry.get("Name", file.stem), "usual": file.name == usual,
                                                               "rank": rank, "file": str(file)}
        rows = [r for r in found.values() if r]
        rows.sort(key=lambda r: (not r["usual"], r["rank"], r["name"].lower()))
        return rows

    @Slot(str, str, bool)
    def openWith(self, path: str, app_id: str, always: bool) -> None:
        row = next((r for r in self.appsFor(path) if r["id"] == app_id), None)
        if not row:
            self.failed.emit("That app is no longer installed.")
            return
        entry = self._read_entry(Path(row["file"]))
        try:
            words, used = [], False
            for word in shlex.split(entry["Exec"]):
                if word in ("%f", "%F"):
                    words.append(path)
                    used = True
                elif word in ("%u", "%U"):
                    words.append(QUrl.fromLocalFile(path).toString())
                    used = True
                elif word.startswith("%") and len(word) == 2:
                    continue                                       # %i, %c, %k: nothing Files needs to fill in
                else:
                    words.append(word.replace("%%", "%"))
            if not used:
                words.append(path)
            self._launch(words)
        except (OSError, ValueError, KeyError) as err:
            self.failed.emit(f"Couldn't open it with {row['name']}: {getattr(err, 'strerror', None) or err}")
            return
        if always:
            problem = self._set_default(self._kinds(path)[0], app_id)
            if problem:
                self.failed.emit(problem)
            else:
                self.said.emit(f"{row['name']} now opens files like this.")

    def _launch(self, words: list) -> None:
        subprocess.Popen(words, start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _set_default(self, kind: str, app_id: str) -> str:
        """Record the choice in the user's own mimeapps.list, leaving everything else in it alone."""
        file = self._apps_file()
        try:
            lines = file.read_text(encoding="utf-8").splitlines() if file.exists() else []
        except OSError as err:
            return f"Couldn't remember that choice: {err.strerror or err}"
        out, section, done = [], "", False
        for line in lines:
            bare = line.strip()
            if bare.startswith("["):
                if section == "[Default Applications]" and not done:
                    while out and not out[-1].strip():
                        out.pop()
                    out += [f"{kind}={app_id}", ""]
                    done = True
                section = bare
            elif section == "[Default Applications]" and bare.startswith(kind + "="):
                if not done:
                    out.append(f"{kind}={app_id}")
                    done = True
                continue
            out.append(line)
        if not done:
            if section != "[Default Applications]":
                out += ([""] if out and out[-1].strip() else []) + ["[Default Applications]"]
            out.append(f"{kind}={app_id}")
        try:
            import huginn_store
            huginn_store.write_text(file, "\n".join(out).rstrip("\n") + "\n", mode=None)
        except OSError as err:
            return f"Couldn't remember that choice: {err.strerror or err}"
        return ""

    # ------------------------------------------------------------------ undo: one step back
    canUndo = Property(bool, lambda self: self._undo is not None, notify=undoChanged)
    undoText = Property(str, lambda self: self._undo[0] if self._undo else "", notify=undoChanged)

    undoNote = Property(str, lambda self: self._undo_note if self._undo else "", notify=undoChanged)   # the line Undo belongs beside

    canRedo = Property(bool, lambda self: self._redo is not None, notify=undoChanged)
    redoText = Property(str, lambda self: self._redo[0] if self._redo else "", notify=undoChanged)

    def _remember(self, text, kind, data, note: str = "", redo=None) -> None:
        self._undo = (text, kind, data) if kind else None
        self._undo_note = note
        self._redo = redo                                         # anything new you do ends what could be redone
        self.undoChanged.emit()

    def _swap_names(self, pairs) -> str:
        """Rename many at once, [(from, to)], by way of spare names so that swapping "1" and "2" works. All or nothing."""
        for src, target in pairs:
            if not os.path.lexists(src):
                return f"“{Path(src).name}” is no longer there."
        taken = {src for src, _t in pairs}
        for _src, target in pairs:
            if os.path.lexists(target) and target not in taken:
                return f"“{Path(target).name}” is already here."
        done = []                                                 # (where it is now, where it was), newest last
        try:
            spares = []
            for i, (src, _target) in enumerate(pairs):
                spare = str(Path(src).parent / f".huginn-renaming-{os.getpid()}-{i}")
                os.rename(src, spare)
                done.append((spare, src))
                spares.append(spare)
            for spare, (_src, target) in zip(spares, pairs):
                os.rename(spare, target)
                done.append((target, spare))
        except OSError as err:
            for now, was in reversed(done):                        # walk it all back, last step first
                try:
                    os.rename(now, was)
                except OSError:
                    pass
            return f"Couldn't rename them: {err.strerror or err}"
        return ""

    @Slot("QVariantList", str, result=str)
    def renameMany(self, paths, base: str) -> str:
        """Give several things one name and a number each, in the order given: "Holiday 1.jpg", "Holiday 2.jpg".
        Each keeps its own ending. Returns "" when done, or why not."""
        base = base.strip()
        if self._in_trash:
            return "Put them back before renaming them."
        if not base:
            return "A name can't be empty."
        if "/" in base or "\0" in base or base in (".", ".."):
            return "A name can't contain a slash."
        pairs = []
        for n, p in enumerate(paths, 1):
            src = Path(str(p))
            ending = "" if src.is_dir() and not src.is_symlink() else src.suffix
            pairs.append((str(src), str(src.parent / f"{base} {n}{ending}")))
        if len({t for _s, t in pairs}) != len(pairs) or any(len(Path(t).name.encode()) > 255 for _s, t in pairs):
            return "Those names would clash or be too long."
        pairs = [(a, b) for a, b in pairs if a != b]
        problem = self._swap_names(pairs)
        if problem:
            return problem
        if self._find:
            new = dict(pairs)
            self._hits = [Path(new.get(str(hit), str(hit))) for hit in self._hits]
        self._remember(f"Undo Rename of {len(pairs)}", "renames", pairs, ("1 item renamed." if len(pairs) == 1 else f"{len(pairs)} items renamed."))
        self.changed.emit()
        self.said.emit(("1 item renamed." if len(pairs) == 1 else f"{len(pairs)} items renamed."))
        return ""

    @Slot()
    def redo(self) -> None:
        """Do again what Undo just took back."""
        if not self._redo or self._busy:
            return
        _text, kind, data = self._redo
        self._redo = None
        self.undoChanged.emit()
        problem, count = "", 0
        if kind == "rename":
            problem = self.rename(data[0], Path(data[1]).name)
            count = 0 if problem else 1
        elif kind == "renames":
            problem = self._swap_names(data)
            if not problem:
                count = len(data)
                self._remember(f"Undo Rename of {count}", "renames", data)
        elif kind == "trash":
            gone = []
            for origin in data:
                try:
                    move_to_trash(origin)
                    gone.append(origin)
                except OSError as err:
                    problem = problem or f"Couldn't move “{Path(origin).name}” to the Trash: {err.strerror or err}"
            count = len(gone)
            if gone:
                self._remember("Undo Move to Trash", "trash", gone)
        elif kind == "move":
            again = []
            for was, now in data:
                try:
                    if os.path.lexists(now):
                        problem = problem or f"“{Path(now).name}” is taken there now, so it stays."
                    else:
                        self._durable_move(was, now)
                        again.append((was, now))
                except OSError as err:
                    problem = problem or f"Couldn't move “{Path(was).name}”: {err.strerror or err}"
            count = len(again)
            if again:
                self._remember("Undo Move", "move", again)
        elif kind == "copy":                                       # the copies are waiting in the Trash
            back = []
            for it in trash_items():
                if it["origin"] in data and not os.path.lexists(it["origin"]):
                    try:
                        os.rename(it["item"], it["origin"])
                        it["note"].unlink(missing_ok=True)
                        back.append(it["origin"])
                        data = [d for d in data if d != it["origin"]]
                    except OSError as err:
                        problem = problem or f"Couldn't bring “{it['name']}” back: {err.strerror or err}"
            count = len(back)
            if back:
                self._remember("Undo Copy", "copy", back)
        elif kind == "made":
            path, is_dir = data
            try:
                if is_dir:
                    os.mkdir(path)
                else:
                    with open(path, "x", encoding="utf-8"):
                        pass
                count = 1
                self._remember("Undo New Folder" if is_dir else "Undo New File", "made", path)
            except OSError as err:
                problem = f"Couldn't make it again: {err.strerror or err}"
        self.changed.emit()
        if problem:
            self.failed.emit(problem)
        elif count:
            self.said.emit("Done again.")

    @Slot()
    def undo(self) -> None:
        """Take back the last rename, move, copy, new folder or move to the Trash."""
        if not self._undo or self._busy:
            return
        _text, kind, data = self._undo
        self._remember("", "", None)
        problem, count, redo = "", 0, None
        if kind == "rename":
            old, new = data
            if os.path.lexists(old):
                problem = f"“{Path(old).name}” is taken again, so the rename stays."
            else:
                try:
                    os.rename(new, old)
                    count = 1
                    redo = ("Redo Rename", "rename", (old, new))
                except OSError as err:
                    problem = f"Couldn't undo the rename: {err.strerror or err}"
        elif kind == "renames":
            problem = self._swap_names([(new, old) for old, new in data])
            if not problem:
                count = len(data)
                redo = (f"Redo Rename of {count}", "renames", data)
        elif kind == "trash":
            back = []
            for it in trash_items():
                if it["origin"] in data and not os.path.lexists(it["origin"]):
                    try:
                        Path(it["origin"]).parent.mkdir(parents=True, exist_ok=True)
                        os.rename(it["item"], it["origin"])
                        it["note"].unlink(missing_ok=True)
                        data.remove(it["origin"])
                        back.append(it["origin"])
                        count += 1
                    except OSError as err:
                        problem = problem or f"Couldn't put “{it['name']}” back: {err.strerror or err}"
            taken = [d for d in data if os.path.lexists(d)]
            if taken:                                              # (it said nothing: the item just stayed in the Trash)
                problem = problem or (f"“{Path(taken[0]).name}” is taken where it came from, so it stays in the Trash"
                                      + (f" (and {len(taken) - 1} more)." if len(taken) > 1 else ". Restore it from there: it gets a name of its own."))
            redo = ("Redo Move to Trash", "trash", back) if back else None
        elif kind == "move":
            back = []
            for was, now in data:
                try:
                    if os.path.lexists(was):
                        problem = problem or f"“{Path(was).name}” is taken where it came from, so it stays."
                    else:
                        self._durable_move(now, was)
                        back.append((was, now))
                        count += 1
                except OSError as err:
                    problem = problem or f"Couldn't move “{Path(now).name}” back: {err.strerror or err}"
            redo = ("Redo Move", "move", back) if back else None
        elif kind == "copy":                                       # the copies go to the Trash, so even this can be taken back
            binned = []
            for made in data:
                if os.path.lexists(made):
                    try:
                        move_to_trash(made)
                        binned.append(made)
                        count += 1
                    except OSError as err:
                        problem = problem or f"Couldn't remove “{Path(made).name}”: {err.strerror or err}"
            redo = ("Redo Copy", "copy", binned) if binned else None
        elif kind == "made":
            try:
                is_dir = os.path.isdir(data)
                if is_dir:
                    os.rmdir(data)                                 # only if it is still empty
                elif os.path.getsize(data) == 0:
                    os.unlink(data)
                else:
                    raise OSError
                count = 1
                redo = ("Redo New Folder" if is_dir else "Redo New File", "made", (data, is_dir))
            except OSError:
                problem = "It has things in it now, so it stays."
        if redo:
            self._redo = redo
            self.undoChanged.emit()
        self.changed.emit()
        if problem:
            self.failed.emit(problem)
        elif count:
            self.said.emit("Undone.")

    # ------------------------------------------------------------------ making and naming
    @Slot(result=str)
    def newFolder(self) -> str:
        if self._in_trash or self._find:
            return ""
        target = free_name(self._path, "New Folder")
        try:
            target.mkdir()
        except OSError as err:
            self.failed.emit(f"Couldn't create the folder: {err.strerror or err}")
            return ""
        self._remember("Undo New Folder", "made", str(target))
        self.changed.emit()
        return str(target)

    @Slot(result=str)
    def newTextFile(self) -> str:
        if self._in_trash or self._find:
            return ""
        target = free_name(self._path, "New Text File.txt")
        try:
            with open(target, "x", encoding="utf-8"):
                pass
        except OSError as err:
            self.failed.emit(f"Couldn't create the file: {err.strerror or err}")
            return ""
        self._remember("Undo New File", "made", str(target))
        self.changed.emit()
        return str(target)

    @Slot(str, str, result=str)
    def rename(self, path: str, new: str) -> str:
        """Rename in place. Returns "" when done, or why not."""
        src, new = Path(path), new.strip()
        if self._in_trash:
            return "Put it back before renaming it."
        if new == src.name:
            return ""
        if not new:
            return "A name can't be empty."
        if "/" in new or "\0" in new:
            return "A name can't contain a slash."
        if new in (".", ".."):
            return "That name is taken by the system."
        if len(new.encode("utf-8")) > 255:
            return "That name is too long."
        target = src.parent / new
        same_file = os.path.lexists(target) and new.lower() == src.name.lower() and os.path.samefile(src, target)
        if os.path.lexists(target) and not same_file:
            return f"“{new}” is already here."
        try:
            os.rename(src, target)
        except OSError as err:
            return f"Couldn't rename it: {err.strerror or err}"
        if self._find:
            self._hits = [target if h == src else h for h in self._hits]
        self._remember("Undo Rename", "rename", (str(src), str(target)))
        self.changed.emit()
        return ""

    # ------------------------------------------------------------------ copy, cut and paste
    def _board(self):
        return QGuiApplication.clipboard() if QGuiApplication.instance() else None

    def _clip_now(self) -> tuple:
        """What is waiting to be pasted: ([paths], cut?). Files copied in another app count too."""
        board = self._board()
        try:
            data = board.mimeData() if board else None
            if data is not None and data.hasUrls():
                paths = [u.toLocalFile() for u in data.urls() if u.isLocalFile()]
                cut = bytes(data.data("application/x-kde-cutselection")).strip() == b"1" \
                    or bytes(data.data("x-special/gnome-copied-files")).startswith(b"cut")
                return [p for p in paths if os.path.lexists(p)], cut
        except RuntimeError:
            pass
        return [p for p in self._clip if os.path.lexists(p)], self._cut

    def _hold(self, paths, cut: bool) -> None:
        self._clip, self._cut = [str(p) for p in paths if os.path.lexists(str(p))], cut
        board = self._board()
        if board and self._clip:
            data = QMimeData()
            data.setUrls([QUrl.fromLocalFile(p) for p in self._clip])
            listing = "\n".join(QUrl.fromLocalFile(p).toString() for p in self._clip)
            data.setData("x-special/gnome-copied-files", (("cut\n" if cut else "copy\n") + listing).encode())
            data.setData("application/x-kde-cutselection", b"1" if cut else b"0")
            data.setText("\n".join(self._clip))
            board.setMimeData(data)
        self.clipChanged.emit()

    @Slot("QVariantList")
    def copy(self, paths) -> None:
        if not self._in_trash:
            self._hold(paths, False)

    @Slot("QVariantList")
    def cut(self, paths) -> None:
        if not self._in_trash:
            self._hold(paths, True)

    @Slot()
    def forget(self) -> None:
        """Drop what was copied or cut."""
        self._clip, self._cut = [], False
        board = self._board()
        if board and board.mimeData() is not None and board.mimeData().hasUrls():
            board.clear()
        self.clipChanged.emit()

    clipCount = Property(int, lambda self: len(self._clip_now()[0]), notify=clipChanged)
    clipCut = Property(bool, lambda self: self._clip_now()[1], notify=clipChanged)

    @Property("QVariantList", notify=clipChanged)
    def cutPaths(self):
        paths, cut = self._clip_now()
        return paths if cut else []

    def _inside_itself(self, sources, dest: Path = None) -> str:
        here = Path(os.path.realpath(dest or self._path))
        for src in sources:
            real = Path(os.path.realpath(src))
            if os.path.isdir(src) and not os.path.islink(src) and (real == here or real in here.parents):
                return f"“{Path(src).name}” can't go inside itself."
        return ""

    @Slot(result="QVariantList")
    def pasteClashes(self):
        """Names already here that a paste would run into (a copy made beside its original doesn't count)."""
        paths, _cut = self._clip_now()
        return [Path(p).name for p in paths if Path(p).parent != self._path and os.path.lexists(self._path / Path(p).name)]

    @Slot(str)
    def paste(self, mode: str) -> None:
        """Paste here. mode decides a name that's already here: "keep" both, "replace", or "skip"."""
        paths, cut = self._clip_now()
        if self._in_trash or self._find or not paths or self._busy:
            return
        problem = self._inside_itself(paths)
        if problem:
            self.failed.emit(problem)
            return
        self._transfer([Path(p) for p in paths], self._path, cut, mode if mode in ("keep", "replace", "skip") else "keep", from_clip=True)

    # dropping: onto a folder, a place, a drive, the Trash, or the open folder (from another app too)
    @staticmethod
    def _as_paths(things) -> list:
        out = []
        for t in things:
            t = str(t.toString() if hasattr(t, "toString") else t)
            t = QUrl(t).toLocalFile() if t.startswith("file:") else t
            if t and os.path.lexists(t):
                out.append(os.path.normpath(t))
        return out

    @Slot("QVariantList", result="QVariantList")
    def urls(self, paths):
        """file:// addresses for dragging things out to other apps."""
        return [QUrl.fromLocalFile(str(p)).toString(QUrl.ComponentFormattingOption.FullyEncoded) for p in paths]

    @Slot("QVariantList", str, result=bool)
    def dropMoves(self, things, dest: str) -> bool:
        """Would a plain drop move (same drive) or copy (another drive)? Holding Ctrl always copies."""
        paths = self._as_paths(things)
        try:
            return dest == TRASH or all(os.lstat(p).st_dev == os.stat(dest).st_dev for p in paths)
        except OSError:
            return False

    @Slot("QVariantList", str, result="QVariantList")
    def dropClashes(self, things, dest: str):
        if dest == TRASH:
            return []
        return [Path(p).name for p in self._as_paths(things) if Path(p).parent != Path(dest) and os.path.lexists(Path(dest) / Path(p).name)]

    @Slot("QVariantList", str, bool, str)
    def drop(self, things, dest: str, copy: bool, mode: str) -> None:
        paths = self._as_paths(things)
        if not paths or self._busy:
            return
        if dest == TRASH:
            self.trash(paths)
            return
        target = Path(dest)
        if not target.is_dir():
            self.failed.emit("That folder no longer exists.")
            return
        if not os.access(target, os.W_OK):
            self.failed.emit(f"You aren't allowed to put things in “{target.name or '/'}”.")
            return
        if not copy and all(Path(p).parent == target for p in paths):
            return                                                 # dropped back where it came from
        problem = self._inside_itself(paths, target)
        if problem:
            self.failed.emit(problem)
            return
        self._transfer([Path(p) for p in paths], target, not copy, mode if mode in ("keep", "replace", "skip") else "keep")

    @Slot("QVariantList", result=bool)
    def anyFolders(self, paths) -> bool:
        return any(os.path.isdir(str(p)) for p in paths)

    @Slot("QVariantList")
    def sendToPhone(self, paths) -> None:
        """Open Phone with these files ready to send to the paired phone."""
        files = [str(p) for p in paths if os.path.isfile(str(p))]
        if files:
            subprocess.Popen([sys.executable, str(HERE / "huginn_app.py"), "phone", json.dumps(files)], start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    @Slot(str)
    def translateFile(self, path: str) -> None:
        if os.path.isfile(path):
            subprocess.Popen([sys.executable, str(HERE / "huginn_app.py"), "translate", path], start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    @Slot(str)
    def printFile(self, path: str) -> None:
        if os.path.isfile(path):
            subprocess.Popen([sys.executable, str(HERE / "huginn_app.py"), "print", path], start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    @Slot("QVariantList")
    def sendByMail(self, paths) -> None:
        """Start a message in Mail with these files attached (Mail shows the list; nothing is sent from here)."""
        send_by_mail(paths)

    @Slot("QVariantList")
    def compress(self, paths) -> None:
        """Pack the selection into one .zip beside it."""
        sources = [Path(str(p)) for p in paths if os.path.lexists(str(p))]
        if not sources or self._busy or self._in_trash:
            return
        folder = sources[0].parent
        target = free_name(folder, (sources[0].stem if len(sources) == 1 and not sources[0].is_dir() else sources[0].name if len(sources) == 1 else "Archive") + ".zip")
        if not os.access(folder, os.W_OK):
            self.failed.emit("You aren't allowed to save here.")
            return

        def work():
            import zipfile
            part = folder / f".{target.name}.{secrets.token_hex(4)}.huginn-part"
            total = max(1, sum(self._weigh(s) for s in sources))
            done = links = odd = 0
            try:
                with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
                    for src in sources:
                        members = [src]
                        if src.is_dir() and not src.is_symlink():
                            members += [Path(r) / n for r, ds, fs in os.walk(src) for n in sorted(ds) + sorted(fs)]
                        for m in members:
                            if self._stop:
                                raise InterruptedError
                            if m.is_symlink():
                                # kept as a link, as zip keeps them (unzip and Archives make it a link again); it was
                                # left out without a word, so a project's linked files went missing from its archive
                                info = zipfile.ZipInfo(os.path.relpath(m, folder))
                                info.create_system = 3
                                info.external_attr = (0o120777 << 16)
                                z.writestr(info, os.readlink(m))
                                links += 1
                                continue
                            if not (m.is_dir() or m.is_file()):
                                odd += 1                           # devices, pipes: nothing to keep (said below)
                                continue
                            z.write(m, os.path.relpath(m, folder))
                            done += 1 if m.is_dir() else os.lstat(m).st_size + 1
                            self._progress = min(1.0, done / total)
                            self.jobChanged.emit()
                os.replace(part, target)
            except InterruptedError:
                part.unlink(missing_ok=True)
                return "", "", False
            except (OSError, zipfile.LargeZipFile, ValueError) as err:
                part.unlink(missing_ok=True)
                return "", f"Couldn't make the archive: {getattr(err, 'strerror', None) or err}", False
            extra = (f" {links} link{'' if links == 1 else 's'} kept as links." if links else "") + \
                (f" {odd} special file{'' if odd == 1 else 's'} (devices, pipes) left out." if odd else "")
            return f"Made “{target.name}”.{extra}", "", False
        self._start("Compressing", work)

    @Slot("QVariantList")
    def duplicate(self, paths) -> None:
        if not self._in_trash and not self._busy and paths:
            self._transfer([Path(str(p)) for p in paths], self._path, False, "keep")

    # the long jobs run off the window's thread, so the app never freezes and Stop always works
    busy = Property(bool, lambda self: self._busy, notify=jobChanged)
    jobText = Property(str, lambda self: self._job_text, notify=jobChanged)
    progress = Property(float, lambda self: self._progress, notify=jobChanged)

    @Slot()
    def stop(self) -> None:
        self._stop = True
        proc = self._net_proc
        if proc:
            try:
                proc.kill()
            except OSError:
                pass

    def _start(self, text: str, work) -> None:
        self._busy, self._job_text, self._progress, self._stop = True, text, 0.0, False
        self.jobChanged.emit()

        def run():
            good, bad, clear = "", "", False
            try:
                good, bad, clear = work()
            except Exception as err:                              # a job must always end, whatever happened
                bad = f"It stopped: {getattr(err, 'strerror', None) or err}"
            self._finished.emit(good, bad, clear)
        self._worker = threading.Thread(target=run, daemon=True)
        self._worker.start()

    def _after_job(self, good: str, bad: str, clear: bool) -> None:
        self._busy, self._job_text = False, ""
        self.jobChanged.emit()
        pending, self._pending_undo = getattr(self, "_pending_undo", None), None
        if pending:
            self._remember(*pending)
        if clear:
            self.forget()
        if getattr(self, "_net_done", None):
            self._net_arrived()
        self.changed.emit()
        if bad:
            self.failed.emit(bad)
        elif good:
            self.said.emit(good)

    def wait(self) -> None:
        """For tests: let the running job finish."""
        if self._worker:
            self._worker.join()

    @staticmethod
    def _weigh(path: Path) -> int:
        try:
            if path.is_symlink() or not path.is_dir():
                return os.lstat(path).st_size + 1
            total = 1
            for root, _dirs, files in os.walk(path):
                for f in files:
                    try:
                        total += os.lstat(os.path.join(root, f)).st_size + 1
                    except OSError:
                        pass
            return total
        except OSError:
            return 1

    _COPY_CHUNK = 1024 * 1024
    _SYNC_BATCH_FILES = 64
    _SYNC_BATCH_BYTES = 16 * 1024 * 1024

    @staticmethod
    def _fsync_file(path: Path, expected_size: int = None) -> None:
        fsync_file(path, expected_size)

    @staticmethod
    def _fsync_dir(folder: Path) -> None:
        fsync_dir(folder)

    @staticmethod
    def _copy_stat(src: Path, dst: Path) -> None:
        copy_stat(src, dst)

    @staticmethod
    def _fold_key(target: Path) -> tuple:
        import unicodedata
        return (target.parent, unicodedata.normalize("NFC", target.name).casefold())

    @classmethod
    def _durable_move(cls, src, dst) -> None:
        """Move `src` to a free path `dst`: instant on one drive; across drives, copy and fsync files and folders
        before deleting `src`."""
        import errno
        src_p, dst_p = Path(src), Path(dst)
        try:
            os.rename(src_p, dst_p)
            return
        except OSError as err:
            if err.errno != errno.EXDEV:
                raise
        part = dst_p.parent / f".{dst_p.name}.{secrets.token_hex(4)}.huginn-part"
        pending, pending_bytes, dirs = [], 0, set()

        def flush_pending() -> None:
            nonlocal pending_bytes
            for p, sz in pending:
                cls._fsync_file(p, sz)
            pending.clear()
            pending_bytes = 0

        def copy_node(a: Path, b: Path) -> None:
            nonlocal pending_bytes
            if a.is_symlink():
                os.symlink(os.readlink(a), b)
                dirs.add(b.parent)
            elif a.is_dir():
                b.mkdir()
                dirs.add(b.parent)
                dirs.add(b)
                for child in sorted(os.listdir(a)):
                    copy_node(a / child, b / child)
                flush_pending()
                try:
                    shutil.copystat(a, b)
                except OSError:
                    pass
                dirs.add(b)
            elif a.is_file():
                written = 0
                with open(a, "rb") as fin, open(b, "xb") as fout:
                    while True:
                        chunk = fin.read(cls._COPY_CHUNK)
                        if not chunk:
                            break
                        fout.write(chunk)
                        written += len(chunk)
                cls._copy_stat(a, b)
                pending.append((b, written))
                pending_bytes += written
                dirs.add(b.parent)
                if len(pending) >= cls._SYNC_BATCH_FILES or pending_bytes >= cls._SYNC_BATCH_BYTES:
                    flush_pending()
            else:
                raise OSError(errno.EINVAL, "it isn't a file that can be moved", str(a))

        try:
            copy_node(src_p, part)
            flush_pending()
            for d in sorted(dirs, key=lambda p: -len(p.parts)):
                cls._fsync_dir(d)
            os.rename(part, dst_p)
            cls._fsync_dir(dst_p.parent)
        except BaseException:
            if os.path.lexists(part):
                try:
                    _rm(part)
                except OSError:
                    pass
            raise
        _rm(src_p)

    def _transfer(self, sources, dest: Path, move: bool, mode: str, from_clip: bool = False) -> None:
        verb = "Moving" if move else "Copying"
        state = {"done": 0, "total": 1, "last": 0.0}
        moved_pairs, copied = [], []

        def tick(n: int) -> None:
            state["done"] += n
            now = time.monotonic()
            if now - state["last"] > 0.1:
                state["last"] = now
                self._progress = min(1.0, state["done"] / state["total"])
                self.jobChanged.emit()

        journal = []          # this item's changes, to put back if it fails part-way: ("was", kept, path) | ("new", path)

        def put_aside(target: Path) -> None:
            """A file about to be replaced is kept beside it until the whole item is done (a Replace that failed half-way
            left a folder that was neither the old one nor the new one, with originals gone)."""
            if os.path.lexists(target):
                kept = target.parent / f".{target.name}.{secrets.token_hex(4)}.huginn-was"
                os.rename(target, kept)
                journal.append(("was", kept, target))
            else:
                journal.append(("new", target))

        def put_back() -> list:
            """Undo this item's changes, newest first; what couldn't be put back is said."""
            left = []
            for entry in reversed(journal):
                try:
                    if entry[0] == "was":
                        if os.path.lexists(entry[2]) and not (entry[2].is_dir() and not entry[2].is_symlink()):
                            os.unlink(entry[2])
                        os.rename(entry[1], entry[2])
                    elif entry[1].is_dir() and not entry[1].is_symlink():
                        entry[1].rmdir()                           # (only if empty: never anything of yours)
                    elif os.path.lexists(entry[1]):
                        os.unlink(entry[1])
                except OSError:
                    left.append(str(entry[-1]))
            journal.clear()
            return left

        def settle() -> None:
            for entry in journal:
                if entry[0] == "was":
                    try:
                        _rm(entry[1])
                    except OSError:
                        pass
            journal.clear()

        def stream_to_part(src: Path, target: Path) -> tuple:
            if target.is_dir() and not target.is_symlink():
                raise IsADirectoryError(21, "a folder with that name is in the way", str(target))
            # a name of its own, made new (a fixed ".name.huginn-part" truncated a file of yours that had that name)
            part = target.parent / f".{target.name}.{secrets.token_hex(4)}.huginn-part"
            written = 0
            try:
                with open(src, "rb") as fin, open(part, "xb") as fout:
                    while True:
                        if self._stop:
                            raise InterruptedError
                        block = fin.read(self._COPY_CHUNK)
                        if not block:
                            break
                        fout.write(block)
                        written += len(block)
                        tick(len(block))
                self._copy_stat(src, part)
            except BaseException:
                try:
                    os.unlink(part)
                except OSError:
                    pass
                raise
            return part, written

        pending_parts, pending_keys, pending_bytes, dirty_dirs, folder_written = [], set(), [0], set(), set()

        def drop_pending_parts() -> None:
            for part, _target, _sz in pending_parts:
                try:
                    os.unlink(part)
                except OSError:
                    pass
            pending_parts.clear()
            pending_keys.clear()
            pending_bytes[0] = 0
            dirty_dirs.clear()
            folder_written.clear()

        def flush_parts() -> None:
            if not pending_parts:
                return
            for part, _target, sz in pending_parts:
                if self._stop:
                    raise InterruptedError
                self._fsync_file(part, sz)
            while pending_parts:
                part, target, _sz = pending_parts.pop(0)
                try:
                    put_aside(target)
                    os.replace(part, target)
                except BaseException:
                    try:
                        os.unlink(part)
                    except OSError:
                        pass
                    raise
                dirty_dirs.add(target.parent)
                tick(1)
            pending_keys.clear()
            pending_bytes[0] = 0

        def flush_tree() -> None:
            flush_parts()
            for folder in sorted(dirty_dirs, key=lambda p: -len(p.parts)):
                if self._stop:
                    raise InterruptedError
                self._fsync_dir(folder)
            dirty_dirs.clear()
            folder_written.clear()

        def guard_folder_clash(target: Path) -> None:
            """If an earlier sibling in this same folder differs only by case or Unicode form, flush it to the drive
            and ask the drive whether the name clashes (ext4 keeps both; FAT/exFAT/SMB says it exists)."""
            import errno
            key = self._fold_key(target)
            if key in pending_keys:
                flush_parts()
            if key in folder_written and os.path.lexists(target):
                raise OSError(
                    errno.EEXIST,
                    f"this drive can't keep two names that differ only in case or spelling (“{target.name}”)",
                    str(target),
                )

        def copy_file(src: Path, target: Path) -> None:
            guard_folder_clash(target)
            part, written = stream_to_part(src, target)
            key = self._fold_key(target)
            pending_parts.append((part, target, written))
            pending_keys.add(key)
            folder_written.add(key)
            pending_bytes[0] += written
            if len(pending_parts) >= self._SYNC_BATCH_FILES or pending_bytes[0] >= self._SYNC_BATCH_BYTES:
                flush_parts()

        def copy_any(src: Path, target: Path) -> None:
            if self._stop:
                raise InterruptedError
            if src.is_symlink():
                if target.is_dir() and not target.is_symlink():
                    raise IsADirectoryError(21, "a folder with that name is in the way", str(target))
                guard_folder_clash(target)
                put_aside(target)
                os.symlink(os.readlink(src), target)
                folder_written.add(self._fold_key(target))
                dirty_dirs.add(target.parent)
                tick(1)
            elif src.is_dir():
                guard_folder_clash(target)
                if os.path.lexists(target) and not target.is_dir():
                    put_aside(target)
                if not target.is_dir():
                    target.mkdir()
                    journal.append(("new", target))
                    dirty_dirs.add(target.parent)
                folder_written.add(self._fold_key(target))
                dirty_dirs.add(target)
                for child in sorted(os.listdir(src)):
                    copy_any(src / child, target / child)          # an existing folder is merged into, never emptied
                flush_parts()                                      # place children before restoring folder timestamps
                try:
                    shutil.copystat(src, target)
                except OSError:
                    pass
                dirty_dirs.add(target)
                dirty_dirs.add(target.parent)
                tick(1)
            elif src.is_file():
                copy_file(src, target)
            else:
                raise OSError(22, "it isn't a file that can be copied", str(src))

        def work():
            state["total"] = max(1, sum(self._weigh(s) for s in sources))
            count, errors, stopped = 0, [], False
            file_batch, file_batch_bytes, batch_keys = [], 0, set()

            def drop_file_batch() -> None:
                nonlocal file_batch_bytes
                for _b_src, b_part, _b_target, _b_sz, _b_fresh in file_batch:
                    try:
                        os.unlink(b_part)
                    except OSError:
                        pass
                file_batch.clear()
                batch_keys.clear()
                file_batch_bytes = 0

            def commit_file_batch() -> None:
                nonlocal count, file_batch_bytes
                if not file_batch:
                    return
                batch = list(file_batch)
                file_batch.clear()
                batch_keys.clear()
                file_batch_bytes = 0
                synced = []
                try:
                    for idx, (b_src, b_part, b_target, b_sz, b_fresh) in enumerate(batch):
                        if self._stop:
                            for _s, p, _t, _f in synced:
                                try:
                                    os.unlink(p)
                                except OSError:
                                    pass
                            for _s, p, _t, _z, _f in batch[idx:]:
                                try:
                                    os.unlink(p)
                                except OSError:
                                    pass
                            raise InterruptedError
                        try:
                            self._fsync_file(b_part, b_sz)
                        except OSError as err:
                            try:
                                os.unlink(b_part)
                            except OSError:
                                pass
                            errors.append(f"“{b_src.name}”: {err.strerror or err} (what was there is as it was)")
                            continue
                        synced.append((b_src, b_part, b_target, b_fresh))
                    placed, sync_dirs = [], set()
                    for b_src, b_part, b_target, b_fresh in synced:
                        if b_fresh and os.path.lexists(b_target):
                            try:
                                os.unlink(b_part)
                            except OSError:
                                pass
                            errors.append(f"“{b_src.name}”: “{b_target.name}” is already there (what was there is as it was)")
                            continue
                        mark = len(journal)
                        try:
                            put_aside(b_target)
                            os.replace(b_part, b_target)
                        except OSError as err:
                            try:
                                os.unlink(b_part)
                            except OSError:
                                pass
                            while len(journal) > mark:
                                entry = journal.pop()
                                if entry[0] == "was":
                                    try:
                                        os.rename(entry[1], entry[2])
                                    except OSError:
                                        pass
                            errors.append(f"“{b_src.name}”: {err.strerror or err} (what was there is as it was)")
                            continue
                        sync_dirs.add(b_target.parent)
                        placed.append((b_src, b_target, b_fresh))
                        tick(1)
                    if not placed:
                        return
                    try:
                        for folder in sorted(sync_dirs, key=lambda p: -len(p.parts)):
                            self._fsync_dir(folder)
                    except OSError as err:
                        left = put_back()
                        tail = f" ({len(left)} file{'' if len(left) == 1 else 's'} couldn't be put back)" if left else " (what was there is as it was)"
                        for b_src, _b_target, _b_fresh in placed:
                            errors.append(f"“{b_src.name}”: {err.strerror or err}{tail}")
                        return
                    settle()
                    for b_src, b_target, b_fresh in placed:
                        if move:
                            try:
                                _rm(b_src)
                            except OSError as err:
                                errors.append(f"“{b_src.name}”: {err.strerror or err}")
                                continue
                            if b_fresh:
                                moved_pairs.append((str(b_src), str(b_target)))
                        elif b_fresh:
                            copied.append(str(b_target))
                        count += 1
                except BaseException:
                    for _s, p, _t, _f in synced:
                        if os.path.lexists(p):
                            try:
                                os.unlink(p)
                            except OSError:
                                pass
                    raise

            for src in sources:
                if self._stop:
                    drop_file_batch()
                    stopped = True
                    break
                target = dest / src.name
                try:
                    if self._fold_key(target) in batch_keys:
                        commit_file_batch()
                    if src.parent == dest:
                        if move:
                            continue                               # cut and pasted where it already is
                        target = free_name(dest, src.name, " copy")
                    elif os.path.lexists(target):
                        if mode == "skip":
                            continue
                        if mode == "keep":
                            target = free_name(dest, src.name)
                    if self._fold_key(target) in batch_keys:
                        commit_file_batch()
                        if os.path.lexists(target):
                            if mode == "skip":
                                continue
                            if mode == "keep":
                                target = free_name(dest, src.name, " copy" if src.parent == dest else "")
                    if move:
                        moved = False
                        fresh = not os.path.lexists(target)
                        if fresh or (not src.is_dir() and not (target.is_dir() and not target.is_symlink())):
                            try:
                                os.replace(src, target)
                                moved = True
                                tick(self._weigh(target))
                            except OSError:
                                moved = False                      # another drive: copy it over, then remove the original
                        if moved:
                            if fresh:
                                moved_pairs.append((str(src), str(target)))   # only a move that replaced nothing can be undone
                            count += 1
                            continue
                        if src.is_file() and not src.is_symlink():
                            part, written = stream_to_part(src, target)
                            file_batch.append((src, part, target, written, fresh))
                            batch_keys.add(self._fold_key(target))
                            file_batch_bytes += written
                            if len(file_batch) >= self._SYNC_BATCH_FILES or file_batch_bytes >= self._SYNC_BATCH_BYTES:
                                commit_file_batch()
                            continue
                        commit_file_batch()
                        folder_written.clear()
                        copy_any(src, target)
                        flush_tree()
                        settle()
                        _rm(src)
                        if fresh:
                            moved_pairs.append((str(src), str(target)))       # only a move that replaced nothing can be undone
                        count += 1
                    else:
                        fresh = not os.path.lexists(target)
                        if src.is_file() and not src.is_symlink():
                            part, written = stream_to_part(src, target)
                            file_batch.append((src, part, target, written, fresh))
                            batch_keys.add(self._fold_key(target))
                            file_batch_bytes += written
                            if len(file_batch) >= self._SYNC_BATCH_FILES or file_batch_bytes >= self._SYNC_BATCH_BYTES:
                                commit_file_batch()
                            continue
                        commit_file_batch()
                        folder_written.clear()
                        copy_any(src, target)
                        flush_tree()
                        settle()
                        if fresh:
                            copied.append(str(target))
                        count += 1
                except InterruptedError:
                    drop_pending_parts()
                    drop_file_batch()
                    left = put_back()
                    if left:
                        errors.append(f"“{src.name}”: stopped half-way, and {len(left)} file{'' if len(left) == 1 else 's'} couldn't be put back")
                    stopped = True
                    break
                except OSError as err:
                    drop_pending_parts()
                    left = put_back()                              # as it was before, not half the new one
                    errors.append(f"“{src.name}”: {err.strerror or err}" + (f" ({len(left)} file{'' if len(left) == 1 else 's'} couldn't be put back)" if left else
                                                                            " (what was there is as it was)"))
            if not stopped:
                try:
                    commit_file_batch()
                except InterruptedError:
                    drop_file_batch()
                    left = put_back()
                    if left:
                        errors.append(f"stopped half-way, and {len(left)} file{'' if len(left) == 1 else 's'} couldn't be put back")
                    stopped = True
            word = "moved" if move else "copied"
            good = f"{count} item{'' if count == 1 else 's'} {word}" + (" before you stopped it." if stopped else ".") if count or stopped else ""
            bad = ""
            if errors:
                bad = f"Couldn't {'move' if move else 'copy'} {errors[0]}" + (f", and {len(errors) - 1} more" if len(errors) > 1 else "")
            self._pending_undo = ("Undo Move", "move", moved_pairs, good) if moved_pairs else \
                ("Undo Copy", "copy", copied, good) if copied and not move else None
            return good, bad, from_clip and move and not errors and not stopped
        self._start(f"{verb} {len(sources)} item{'' if len(sources) == 1 else 's'}", work)

    # ------------------------------------------------------------------ the Trash
    @Slot("QVariantList")
    def trash(self, paths) -> None:
        """Move to the Trash (never deletes outright)."""
        if self._in_trash:
            return
        if isinstance(paths, str):
            paths = [paths]
        count, problem, gone = 0, "", []
        for path in paths:
            try:
                move_to_trash(str(path))
                gone.append(os.path.abspath(str(path)))
                count += 1
            except OSError as err:
                problem = problem or f"Couldn't move “{Path(str(path)).name}” to the Trash: {err.strerror or err}"
        if gone:
            self._remember("Undo Move to Trash", "trash", gone, f"{count} item{'' if count == 1 else 's'} moved to the Trash.")
        if self._find:
            self._hits = [h for h in self._hits if str(h) not in gone]
        self.changed.emit()
        if problem:
            self.failed.emit(problem)
        elif count:
            self.said.emit(f"{count} item{'' if count == 1 else 's'} moved to the Trash.")

    def _trashed(self, paths) -> list:
        want = {str(p) for p in paths}
        return [it for it in trash_items() if str(it["item"]) in want]

    @Slot("QVariantList")
    def restore(self, paths) -> None:
        """Put things back where they were deleted from; a name taken since gets "(restored)" added."""
        count, problem = 0, ""
        for it in self._trashed(paths):
            origin = Path(it["origin"]) if it["origin"] else Path.home() / it["name"]
            try:
                origin.parent.mkdir(parents=True, exist_ok=True)
                target = origin if not os.path.lexists(origin) else free_name(origin.parent, origin.name, " (restored)")
                self._durable_move(str(it["item"]), str(target))
                it["note"].unlink(missing_ok=True)
                count += 1
            except OSError as err:
                problem = problem or f"Couldn't put “{it['name']}” back: {err.strerror or err}"
        self.changed.emit()
        if problem:
            self.failed.emit(problem)
        elif count:
            self.said.emit(f"{count} item{'' if count == 1 else 's'} put back.")

    def _destroy(self, items, text: str) -> None:
        def work():
            errors, count = [], 0
            for n, it in enumerate(items):
                if self._stop:
                    break
                try:
                    _rm(it["item"])
                    it["note"].unlink(missing_ok=True)
                    count += 1
                except OSError as err:
                    errors.append(f"“{it['name']}”: {err.strerror or err}")
                self._progress = (n + 1) / max(1, len(items))
                self.jobChanged.emit()
            bad = f"Couldn't delete {errors[0]}" + (f", and {len(errors) - 1} more" if len(errors) > 1 else "") if errors else ""
            return (f"{count} item{'' if count == 1 else 's'} deleted for good." if count else ""), bad, False
        if items and not self._busy:
            self._start(text, work)

    @Slot("QVariantList")
    def deleteForever(self, paths) -> None:
        """Only for things already in the Trash."""
        self._destroy(self._trashed(paths), "Deleting")

    @Slot()
    def emptyTrash(self) -> None:
        self._destroy(trash_items(), "Emptying the Trash")

    # ------------------------------------------------------------------ who may open and change a thing
    @Slot(str, result="QVariantMap")
    def access(self, path: str):
        """How one file or folder is shared, in plain terms; `mine` says whether you may change that."""
        try:
            st = os.stat(path)
        except OSError:
            return {}
        import stat as S
        mode, is_dir = st.st_mode, S.S_ISDIR(st.st_mode)
        try:
            import pwd
            owner = pwd.getpwuid(st.st_uid).pw_name
        except (ImportError, KeyError):
            owner = str(st.st_uid)
        return {"mine": st.st_uid == _uid() and not self._in_trash and not os.path.islink(path), "owner": owner, "dir": is_dir,
                "others": "change" if mode & S.S_IWOTH else "open" if mode & S.S_IROTH else "none",
                "locked": not mode & S.S_IWUSR, "run": bool(mode & S.S_IXUSR) and not is_dir}

    @Slot(str, str, bool, bool, result=str)
    def setAccess(self, path: str, others: str, locked: bool, run: bool) -> str:
        """others: "none", "open" or "change" (for everyone else on this computer); locked: nobody, you included, can
        change it; run: it may be started as a program (files only). Returns "" or why not."""
        import stat as S
        try:
            st = os.stat(path)
            if st.st_uid != _uid() or os.path.islink(path):
                return "Only its owner can change this."
            is_dir = S.S_ISDIR(st.st_mode)
            enter = is_dir or run
            mode = S.S_IRUSR | (0 if locked else S.S_IWUSR) | (S.S_IXUSR if enter else 0)
            if others in ("open", "change"):
                mode |= S.S_IRGRP | S.S_IROTH | ((S.S_IXGRP | S.S_IXOTH) if enter else 0)
            if others == "change" and not locked:
                mode |= S.S_IWGRP | S.S_IWOTH
            os.chmod(path, mode)
        except OSError as err:
            return f"Couldn't change it: {err.strerror or err}"
        self.changed.emit()
        return ""

    # ------------------------------------------------------------------ pinned folders
    def _pin_rows(self) -> list:
        return [{"name": self._label(Path(p)), "path": p, "where": self._where(Path(p).parent)} for p in self._pins]

    pins = Property("QVariantList", lambda self: self._pin_rows(), notify=drivesChanged)
    pinned = Property(bool, lambda self: not self._in_trash and str(self._path) in self._pins, notify=changed)

    @Slot(str)
    def togglePin(self, path: str) -> None:
        """Pin a folder ("" for the open one) so it is one click away in Go to a Folder, or unpin it."""
        path = path or str(self._path)
        if path in self._pins:
            self._pins.remove(path)
        elif Path(path).is_dir() and len(self._pins) < 12:
            self._pins.append(path)
            self.said.emit(f"“{self._label(Path(path))}” is pinned. Ctrl+L shows your pins.")
        self._keep()
        self.drivesChanged.emit()
        self.changed.emit()

    # ------------------------------------------------------------------ a quick look (Space)
    @Slot(str, result="QVariantMap")
    def peek(self, path: str):
        """What to show for a quick look: a picture (pictures, videos, PDFs), the start of a text file, or just the facts."""
        p = Path(path)
        shown = next((it["name"] for it in self._trashed([p])), p.name) if self._in_trash else p.name
        suffix = Path(shown).suffix.lower()
        try:
            st = p.stat()
        except OSError:
            return {}
        out = {"name": shown, "path": str(p), "kind": "facts", "text": "", "source": "", "facts": human_size(st.st_size) + " · " + self._time(st.st_mtime)}
        if p.is_dir():
            try:
                n = len(os.listdir(p))
                out["facts"] = f"{n} item{'' if n == 1 else 's'} · " + self._time(st.st_mtime)
            except OSError:
                pass
        elif suffix in THUMBED:
            out["kind"] = "picture"
            out["source"] = "image://filethumb/" + quote(str(p), safe="") + f"?{st.st_mtime_ns}&big"
        elif suffix in TEXT_SUFFIXES or suffix in (".csv", ".log", "") and st.st_size < TEXT_LIMIT:
            try:
                with open(p, "rb") as f:
                    data = f.read(24000)
                if b"\0" not in data:
                    text = data.decode("utf-8", errors="replace")
                    out["kind"] = "text"
                    out["text"] = text + ("\n…" if st.st_size > len(data) else "")
            except OSError:
                pass
        return out

    # ------------------------------------------------------------------ summaries (Huginn AI, in Quick Look)
    SUMMARISED = {".pdf", ".docx", ".odt", ".pptx", ".odp", ".txt", ".md", ".markdown", ".rtf", ".html", ".htm", ".eml"}
    SUMMARY_CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "huginn" / "summaries.json"

    @classmethod
    def doc_text(cls, path: str, limit: int = 24000) -> str:
        """The words of a document, a PDF or a text file, as far as `limit` characters."""
        suffix = os.path.splitext(path)[1].lower()
        try:
            if os.path.getsize(path) > 60 * 1024 * 1024:
                return ""
            if suffix == ".pdf":
                from PySide6.QtPdf import QPdfDocument
                doc, parts = QPdfDocument(None), []
                try:
                    if doc.load(path) != QPdfDocument.Error.None_:
                        return ""
                    for page in range(min(doc.pageCount(), 40)):
                        parts.append(doc.getAllText(page).text())
                        if sum(len(t) for t in parts) > limit:
                            break
                finally:
                    doc.close()
                return "\n".join(parts)[:limit]
            if suffix in (".docx", ".odt", ".pptx", ".odp"):
                import html
                import zipfile
                with zipfile.ZipFile(path) as z:
                    names = z.namelist()
                    if suffix == ".docx":
                        members = ["word/document.xml"]
                    elif suffix == ".pptx":
                        members = sorted((n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=lambda n: int(re.findall(r"\d+", n)[-1]))
                    else:
                        members = ["content.xml"]
                    out = []
                    for m in members:
                        if m in names and z.getinfo(m).file_size < 30 * 1024 * 1024:
                            xml = z.read(m).decode("utf-8", "replace")
                            xml = re.sub(r"</(w:p|a:p|text:p|text:h)>", "\n", xml)
                            out.append(html.unescape(re.sub(r"<[^>]+>", "", xml)))
                    return re.sub(r"\n\s*\n+", "\n\n", "\n".join(out)).strip()[:limit]
            with open(path, "rb") as f:
                data = f.read(limit * 2)
            if b"\0" in data[:4096]:
                return ""
            text = data.decode("utf-8", errors="replace")
            if suffix in (".html", ".htm"):
                import html
                text = html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text)))
            return text[:limit]
        except Exception:                                          # noqa: BLE001 — a damaged file has no summary
            return ""

    @staticmethod
    def _summary_key(path: str) -> str:
        try:
            st = os.stat(path)
            return f"{path}|{st.st_mtime_ns}|{st.st_size}"
        except OSError:
            return ""

    def _summaries(self) -> dict:
        try:
            data = json.loads(self.SUMMARY_CACHE.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    @Slot(str, result=bool)
    def canSummarize(self, path: str) -> bool:
        if os.path.splitext(path)[1].lower() not in self.SUMMARISED or self._in_trash:
            return False
        try:
            import huginn_ai
            return huginn_ai.ready("files")
        except Exception:                                          # noqa: BLE001
            return False

    @Slot(str, result=str)
    def summaryFor(self, path: str) -> str:
        """A summary made before, while the file hasn't changed since."""
        return self._summaries().get(self._summary_key(path), "")

    @Slot(str)
    def summarize(self, path: str) -> None:
        if not getattr(self, "_sum_wired", False):
            self._summed.connect(self._summary_done)
            self._sum_wired = True
        key = self._summary_key(path)

        def work():
            text = self.doc_text(path)
            if not text.strip():
                self._summed.emit(path, "", "There are no words in it to summarise.")
                return
            try:
                import huginn_ai
                summary = huginn_ai.ask_once("file-summary", text, {"ask": os.path.basename(path)}, surface="files", max_tokens=400)
            except Exception as err:                               # noqa: BLE001 — said in Quick Look
                self._summed.emit(path, "", str(err))
                return
            try:
                cache = self._summaries()
                cache[key] = summary
                if len(cache) > 400:
                    cache = dict(list(cache.items())[-300:])
                import huginn_store
                huginn_store.write_json(self.SUMMARY_CACHE, cache, mode=None)
            except OSError:
                pass
            self._summed.emit(path, summary, "")
        threading.Thread(target=work, daemon=True).start()

    @Slot(str, str, str)
    def _summary_done(self, path: str, summary: str, why: str) -> None:
        self.summarized.emit(path, summary, why)

    # ------------------------------------------------------------------ computers nearby that share folders
    nearby = Property("QVariantList", lambda self: list(self._nearby), notify=drivesChanged)
    scanning = Property(bool, lambda self: self._scanning, notify=drivesChanged)
    _scanned = Signal()

    @Slot()
    def scanNetwork(self) -> None:
        """Ask the local network who is sharing (Bonjour/mDNS, the way printers are found). Windows PCs that only
        announce themselves the old way won't show; their address can still be typed."""
        if self._scanning:
            return
        if not shutil.which("avahi-browse"):
            return
        self._scanning = True
        self.drivesChanged.emit()
        kinds = {"_smb._tcp": ("smb", "Shared folders"), "_sftp-ssh._tcp": ("sftp", "Files over SSH"), "_afpovertcp._tcp": ("afp", "Mac sharing"),
                 "_webdav._tcp": ("dav", "WebDAV"), "_webdavs._tcp": ("davs", "WebDAV"), "_nfs._tcp": ("nfs", "NFS"), "_ftp._tcp": ("ftp", "FTP")}

        def look():
            found = {}
            for service, (scheme, label) in kinds.items():
                code, out = self._sh(["avahi-browse", "-rtpk", service], 8)
                for line in out.splitlines() if code == 0 else []:
                    bits = line.split(";")
                    if len(bits) < 9 or bits[0] != "=":
                        continue
                    name = re.sub(r"\\(\d{3})", lambda m: chr(int(m.group(1))), bits[3])
                    host, port = bits[6], bits[8]
                    usual = {"smb": "445", "sftp": "22", "afp": "548", "dav": "80", "davs": "443", "nfs": "2049", "ftp": "21"}[scheme]
                    address = f"{scheme}://{host}" + ("" if port == usual else f":{port}") + "/"
                    found.setdefault(address, {"name": name, "address": address, "kind": label, "share": scheme == "smb"})
            self._nearby = sorted(found.values(), key=lambda r: (r["name"].lower(), r["kind"]))
            self._scanning = False
            self._scanned.emit()
        self._scanner = threading.Thread(target=look, daemon=True)
        self._scanner.start()

    # ------------------------------------------------------------------ earlier versions (huginn-snapshot home)
    VERSIONS = Path("/home/.versions")

    @staticmethod
    def _when(stamp: float) -> str:
        t, now = time.localtime(stamp), time.localtime()
        hm = time.strftime("%H:%M", t)
        if t.tm_yday == now.tm_yday and t.tm_year == now.tm_year:
            return f"Today {hm}"
        y = time.localtime(stamp + 86400)
        if y.tm_yday == now.tm_yday and y.tm_year == now.tm_year:
            return f"Yesterday {hm}"
        return time.strftime("%a %d %b", t) + f" {hm}"

    @Slot(str, result="QVariantList")
    def versions(self, path: str):
        """The earlier versions of a file in your home folder, newest first, one for each time it was different:
        [{path, when (when it was saved), size}]. From the hourly snapshots in /home/.versions."""
        try:
            p = Path(path).resolve()
            rel = p.relative_to(self.VERSIONS.parent)
        except (ValueError, OSError):
            return []
        if rel.parts[:1] == (".versions",):
            return []
        try:
            now = p.stat()
            current = (now.st_size, int(now.st_mtime))
        except OSError:
            current = None
        out, seen = [], {current} if current else set()
        try:
            snaps = sorted((d for d in self.VERSIONS.iterdir() if d.is_dir()), key=lambda d: d.name, reverse=True)
        except OSError:
            return []
        for d in snaps:
            old = d / rel
            try:
                st = old.stat()
            except OSError:
                continue
            if not old.is_file():
                continue
            key = (st.st_size, int(st.st_mtime))
            if key in seen:
                continue
            seen.add(key)
            out.append({"path": str(old), "when": self._when(st.st_mtime), "size": human_size(st.st_size)})
        return out[:60]

    @Slot(str, str, result=str)
    def restoreVersion(self, old: str, path: str) -> str:
        """Put an earlier version back beside the file, as "<name> (<when>)": nothing is overwritten. Returns "" or why
        not."""
        src, dest = Path(old), Path(path)
        try:
            src.resolve().relative_to(self.VERSIONS)
        except (ValueError, OSError):
            return "That isn't an earlier version."
        when = time.strftime("%d %b %H.%M", time.localtime(src.stat().st_mtime))
        target = dest.with_name(f"{dest.stem} ({when}){dest.suffix}")
        n = 2
        while target.exists():
            target = dest.with_name(f"{dest.stem} ({when}) {n}{dest.suffix}")
            n += 1
        try:
            import huginn_store
            huginn_store.copy_file(src, target, preserve_mode=True, preserve_times=True, overwrite=False)
            try:
                os.chmod(target, (os.stat(target).st_mode | 0o200) & 0o7777)   # (copied from a read-only snapshot)
            except OSError:
                pass
            self._fsync_file(target)
            self._fsync_dir(target.parent)
        except OSError as err:
            return f"Couldn't put it back: {err.strerror or err}"
        self.refresh()
        return ""

    # ------------------------------------------------------------------ details
    @Slot("QVariantList", result="QVariantMap")
    def details(self, paths):
        """What the Details sheet shows for one thing or several."""
        paths = [Path(str(p)) for p in paths] or ([] if self._in_trash else [self._path])
        if not paths:
            return {}
        files = folders = total = 0
        capped, deadline = False, time.monotonic() + 0.6
        for p in paths:
            try:
                if p.is_dir() and not p.is_symlink():
                    folders += 1
                    for root, dirs, names in os.walk(p):
                        files += len(names)
                        folders += len(dirs)
                        for n in names:
                            try:
                                total += os.lstat(os.path.join(root, n)).st_size
                            except OSError:
                                pass
                        if time.monotonic() > deadline:
                            capped = True
                            break
                else:
                    files += 1
                    total += os.lstat(p).st_size
            except OSError:
                pass
        size = ("more than " if capped else "") + human_size(total)
        one = paths[0]
        if len(paths) > 1:
            return {"title": f"{len(paths)} items", "icon": "file", "rows": [["Size", size], ["Contains", self._contains(files, folders)], ["Where", self._where(one.parent)]]}
        trashed = self._trashed([one]) if self._in_trash else []
        shown = trashed[0]["name"] if trashed else ("Home" if one == Path.home() else one.name or "/")
        is_dir = one.is_dir() and not one.is_symlink()
        kind = "folder" if is_dir else file_kind(Path(shown))
        suffix = Path(shown).suffix[1:].upper()
        rows = [["Kind", "Link to " + os.readlink(one) if one.is_symlink() else KIND_NAMES[kind] + (f" ({suffix})" if suffix and not is_dir else "")],
                ["Size", size]]
        if is_dir:
            rows.append(["Contains", ("more than " if capped else "") + self._contains(files, folders - 1)])
        if trashed:
            rows += [["Deleted from", self._where(Path(trashed[0]["origin"]).parent) if trashed[0]["origin"] else "Unknown"], ["Deleted", self._time(trashed[0]["when"])]]
        else:
            rows.append(["Where", self._where(one.parent)])
            try:
                st = one.lstat()
                rows.append(["Changed", self._time(st.st_mtime)])
                can_read, can_write = os.access(one, os.R_OK), os.access(one, os.W_OK)
                rows.append(["You can", "Open and change it" if can_read and can_write else "Open it, not change it" if can_read else "Not open it"])
            except OSError:
                pass
            if is_dir and os.path.ismount(one) or one == self._path:
                try:
                    use = shutil.disk_usage(one)
                    rows.append(["Free space", f"{human_size(use.free)} of {human_size(use.total)}"])
                except OSError:
                    pass
        return {"title": shown, "icon": kind, "rows": rows}

    @staticmethod
    def _contains(files: int, folders: int) -> str:
        bits = ([f"{files} file{'' if files == 1 else 's'}"] if files else []) + ([f"{folders} folder{'' if folders == 1 else 's'}"] if folders else [])
        return ", ".join(bits) or "Nothing"

    @staticmethod
    def _where(folder: Path) -> str:
        home, text = str(Path.home()), str(folder)
        return "Home" + text[len(home):] if text == home or text.startswith(home + "/") else text

    @staticmethod
    def _time(stamp: float) -> str:
        return dt.datetime.fromtimestamp(stamp).strftime("%b %-d, %Y at %H:%M" if os.name != "nt" else "%b %d, %Y at %H:%M")

    # ------------------------------------------------------------------ drives you plug in
    def _sh(self, args, timeout: int = 30, feed: str = None) -> tuple:
        try:
            done = subprocess.run(args, capture_output=True, text=True, timeout=timeout, input=feed)
            return done.returncode, (done.stdout or "") + (done.stderr or "")
        except (OSError, subprocess.SubprocessError) as err:
            return 1, str(err)

    def _read_drives(self) -> tuple:
        """(plugged in, inside the computer): see huginn_drives."""
        import huginn_drives as hdrives
        return hdrives.read(hdrives.lsblk(self._sh), LIVE_MOUNTS)

    drives = Property("QVariantList", lambda self: self._drives, notify=drivesChanged)
    unlocking = Property(bool, lambda self: self._unlocking, notify=unlockingChanged)
    internalDrives = Property("QVariantList", lambda self: self._internal, notify=drivesChanged)    # Windows' drive, a second SSD

    def _drive(self, dev: str, **want):
        return next((d for d in self._drives + self._internal if d["dev"] == dev and all(d.get(k) == v for k, v in want.items())), None)

    @Slot()
    def refreshDrives(self) -> None:
        if not self._unlocking:
            self._apply_drives(*self._read_drives())

    def _apply_drives(self, plugged, inside) -> None:
        rows = plugged + self._net_mounts()
        if rows != self._drives or inside != self._internal:
            pulled = [d["path"] for d in self._drives + self._internal if d["mounted"] and d["path"] and not Path(d["path"]).is_dir()]
            self._drives, self._internal = rows, inside
            self.drivesChanged.emit()
            for root in pulled:                                   # a drive was pulled out: no tab stays on it
                self._all_paths_leave(root)

    @Slot(str)
    def openDrive(self, dev: str) -> None:
        import huginn_drives as hdrives
        drive = self._drive(dev)
        if not drive or drive["locked"]:
            return                                                 # a locked drive is opened with unlock()
        note = ""
        if not drive["mounted"]:
            _path, note = hdrives.mount(dev, drive["fs"], drive["internal"], run=self._sh)
            self.refreshDrives()
            drive = self._drive(dev)
            if not drive or not drive["mounted"]:
                self.failed.emit(note or "Couldn't open that drive.")
                return
        if drive["internal"] and drive["uuid"] and self._prefs_file:   # opened again at sign-in, for a Steam library on it
            self._remember_drive(drive["uuid"], True)
        self._go(Path(drive["path"]))
        if note:
            self.said.emit(note)

    @Slot(str, str, result=str)
    def startUnlock(self, dev: str, phrase: str) -> str:
        if self._unlocking:
            return "A drive is already being unlocked."
        args, key, bitlocker, error = self._unlock_request(dev, phrase)
        if error:
            return error
        unlock, run, read, emit = self._unlock_work, self._sh, self._read_drives, self._unlockResult.emit
        self._unlocking = True
        self.unlockingChanged.emit()

        def work():
            try:
                rows, inner, note, why = unlock(dev, args, key, bitlocker, run, read)
            except Exception:
                rows, inner, note, why = None, "", "", "Couldn't unlock the drive."
            try:
                emit(dev, rows, inner, note, why)
            except RuntimeError:            # the backend was destroyed during the operation
                pass

        threading.Thread(target=work, daemon=True).start()
        return ""

    def unlock(self, dev: str, phrase: str) -> str:
        """Open an encrypted drive synchronously for Python callers."""
        if self._unlocking:
            return "A drive is already being unlocked."
        args, key, bitlocker, error = self._unlock_request(dev, phrase)
        if error:
            return error
        rows, inner, note, error = self._unlock_work(dev, args, key, bitlocker, self._sh, self._read_drives)
        self._show_unlocked(rows, inner, note)
        return error

    def _unlock_request(self, dev: str, phrase: str) -> tuple:
        drive = self._drive(dev, locked=True)
        if not drive:
            why = "That drive is no longer there." if not self._drive(dev) else "That drive is already open."
            return [], "", False, why
        bitlocker = drive["bitlocker"]
        if not phrase:
            return [], "", bitlocker, "Type the drive's " + ("password or recovery key." if bitlocker else "password.")
        key = phrase.strip() if bitlocker and re.fullmatch(r"[\d\s-]{48,}", phrase.strip()) else phrase
        args = ["udisksctl", "unlock", "-b", dev, "--key-file", "/dev/stdin"] + ([] if drive["internal"] else ["--no-user-interaction"])
        return args, key, bitlocker, ""

    @staticmethod
    def _unlock_work(dev, args, key, bitlocker, run, read) -> tuple:
        import huginn_drives as hdrives
        code, out = run(args, 60, feed=key)
        rows = read()
        inner = next((d for group in rows for d in group if d["lock"] == dev), None)
        if code != 0 or not inner:
            low = out.lower()
            if "not authorized" in low:
                why = "Unlocking that drive needs an administrator's password."
            elif bitlocker and ("not supported" in low or "unknown" in low):
                why = "This BitLocker drive uses a kind of lock Sunna OS can't open. Unlock it in Windows, or turn BitLocker off there."
            elif any(word in low for word in ("passphrase", "no key available", "failed to activate", "bad")):
                why = "That password or recovery key didn't open it." if bitlocker else "That password didn't open it."
            else:
                why = "Couldn't unlock the drive."
            return rows, "", "", why

        device, note = inner["dev"], ""
        if not inner["mounted"]:
            _path, note = hdrives.mount(device, inner["fs"], inner["internal"], run=run)
            rows = read()
            if not any(d["dev"] == device and d["lock"] == dev and d["mounted"] for group in rows for d in group):
                return rows, "", "", note or "Couldn't open that drive."
        return rows, device, note, ""

    def _show_unlocked(self, rows, inner: str, note: str) -> None:
        if rows is not None:
            self._apply_drives(*rows)
        if inner:
            self.openDrive(inner)
            if note:
                self.said.emit(note)

    @Slot(str, object, str, str, str)
    def _after_unlock(self, dev: str, rows, inner: str, note: str, error: str) -> None:
        self._show_unlocked(rows, inner, note)
        self._unlocking = False
        self.unlockingChanged.emit()
        self.unlockFinished.emit(dev, error)

    @Slot(str)
    def closeDrive(self, dev: str) -> None:
        """A drive inside the computer: close it (unmount, and lock it again if it's encrypted), and stop opening it
        at sign-in."""
        drive = self._drive(dev, internal=True)
        if not drive:
            return
        if self._prefs_file and drive["uuid"]:
            self._remember_drive(drive["uuid"], False)
        if drive["mounted"]:
            self.eject(dev)
        else:
            self.refreshDrives()

    @Slot(str)
    def eject(self, dev: str) -> None:
        drive = self._drive(dev)
        if not drive or not drive["mounted"] or self._busy:
            return
        self._all_paths_leave(drive["path"])
        name = drive["name"]

        def work():
            if drive.get("net"):
                code, out = self._sh(["gio", "mount", "-u", drive["path"]], 60)
                return ("", f"Couldn't disconnect from “{name}”" + (": something on it is still open." if "busy" in out.lower() else "."), False) \
                    if code != 0 else (f"Disconnected from “{name}”.", "", False)
            code, out = self._sh(["udisksctl", "unmount", "-b", dev, "--no-user-interaction"], 120)
            if code != 0:
                busy = "busy" in out.lower()
                return "", f"Couldn't {'close' if drive.get('internal') else 'eject'} “{name}”" + (": something on it is still open." if busy else "."), False
            if drive["lock"]:
                self._sh(["udisksctl", "lock", "-b", drive["lock"], "--no-user-interaction"], 30)
            return (f"“{name}” is closed." if drive.get("internal") else f"“{name}” is safe to unplug."), "", False
        self._start(("Disconnecting from" if drive.get("net") else "Closing" if drive.get("internal") else "Ejecting") + f" “{name}”", work)
