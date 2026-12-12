"""Archives (apps/qml/Archives.qml): looking inside ZIP, TAR, 7z and the rest, and unpacking them.

It never imports huginn_app.
"""
import datetime as dt
import os
import shutil
import subprocess
import threading
from pathlib import Path

from PySide6.QtCore import Property, QObject, QStandardPaths, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices

from huginn_app_core import file_kind, human_size

UNPACK_MOST_FILES = 200_000           # files Archives unpacks from one archive
ARCHIVE_SUFFIXES = (".zip", ".tar", ".tgz", ".gz", ".xz", ".bz2", ".zst", ".7z", ".rar", ".cab", ".cpio", ".xar", ".lha", ".lzh", ".iso")


def bsdtar_list(path: str) -> list:
    """What's in an archive Python can't read itself (7z, RAR, ISO, CAB, cpio…), through libarchive's bsdtar:
    [{"full", "dir", "bytes", "when"}]. Raises OSError if it can't be read."""
    r = subprocess.run(["bsdtar", "-tvf", path], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise OSError(r.stderr.strip().splitlines()[-1] if r.stderr.strip() else "not an archive")
    out = []
    for line in r.stdout.splitlines():                      # -rw-r--r--  0 user group  1234 Jan  1 12:00 name
        bits = line.split(None, 8)
        if len(bits) < 9:
            continue
        mode, size, name = bits[0], bits[4], bits[8]
        if " -> " in name and mode.startswith("l"):
            name = name.split(" -> ")[0]
        when = " ".join(bits[5:8])
        out.append({"full": name.rstrip("/"), "dir": mode.startswith("d"), "bytes": int(size) if size.isdigit() else 0, "when": when})
    return out


class Archives(QObject):
    """Look inside archives and unpack them: zip and tar here, 7z, RAR, ISO, CAB, cpio and the rest through libarchive.
    Unpacking refuses entries that try to escape the folder."""
    changed = Signal()
    failed = Signal(str)
    extractingChanged = Signal()
    _unpacked = Signal(str, str, str)

    def __init__(self, target: Path = None):
        super().__init__()
        self._path, self._members, self._inside, self._note, self._last = None, [], "", "", ""
        self._extracting = False
        self._unpacked.connect(self._after_extract, Qt.ConnectionType.QueuedConnection)
        if target and target.is_file():
            self.open(str(target))

    @Property("QVariantList", constant=True)
    def nearby(self):
        rows = []
        for which in (QStandardPaths.DownloadLocation, QStandardPaths.DocumentsLocation):
            folder = Path(QStandardPaths.writableLocation(which) or "")
            if folder.is_dir():
                for p in sorted(folder.iterdir()):
                    if p.is_file() and (p.suffix.lower() in ARCHIVE_SUFFIXES or ".tar." in p.name.lower()):
                        try:                                   # (a download finishing or going just then)
                            rows.append({"name": p.name, "path": str(p), "size": human_size(p.stat().st_size)})
                        except OSError:
                            continue
        return rows[:40]

    name = Property(str, lambda self: self._path.name if self._path else "", notify=changed)
    isOpen = Property(bool, lambda self: self._path is not None, notify=changed)
    inside = Property(str, lambda self: self._inside, notify=changed)
    note = Property(str, lambda self: self._note, notify=changed)
    extracting = Property(bool, lambda self: self._extracting, notify=extractingChanged)
    lastFolder = Property(str, lambda self: self._last, notify=changed)
    summary = Property(str, lambda self: (("1 file, " if sum(1 for m in self._members if not m['dir']) == 1 else f"{sum(1 for m in self._members if not m['dir'])} files, ")
                                          + f"{human_size(sum(m['bytes'] for m in self._members))} unpacked") if self._path else "", notify=changed)

    @Slot(str)
    def open(self, path: str) -> None:
        if self._extracting:
            return
        import tarfile
        import zipfile
        members = []
        if not path or not os.path.isfile(path):            # (tarfile's test raises on "" rather than saying no)
            self.failed.emit("There's no file there to open.")
            return
        try:
            if zipfile.is_zipfile(path):
                with zipfile.ZipFile(path) as z:
                    for i in z.infolist():
                        members.append({"full": i.filename.rstrip("/"), "dir": i.is_dir(), "bytes": i.file_size, "when": "%04d-%02d-%02d" % i.date_time[:3]})
            elif tarfile.is_tarfile(path):
                with tarfile.open(path) as t:
                    for i in t:
                        members.append({"full": i.name.rstrip("/"), "dir": i.isdir(), "bytes": i.size if i.isfile() else 0,
                                        "when": dt.date.fromtimestamp(i.mtime).isoformat()})
            elif shutil.which("bsdtar"):
                try:
                    members = bsdtar_list(path)
                except (OSError, subprocess.SubprocessError):
                    self.failed.emit("This file isn't an archive Sunna can open.")
                    return
            else:
                self.failed.emit("This file isn't an archive Sunna can open (zip and tar are supported).")
                return
        except (OSError, ValueError, zipfile.BadZipFile, tarfile.TarError, EOFError) as err:
            self.failed.emit(f"The archive is damaged or unreadable: {err}")
            return
        for m in members:
            m["raw"], m["full"] = m["full"], m["full"][2:] if m["full"].startswith("./") else m["full"]
        members = [m for m in members if m["full"] not in ("", ".")]
        self._path, self._members, self._inside, self._note = Path(path), members, "", ""
        self.changed.emit()

    @Property("QVariantList", notify=changed)
    def entries(self):
        prefix, seen, rows = (self._inside + "/" if self._inside else ""), set(), []
        for m in self._members:
            if not m["full"].startswith(prefix) or m["full"] == self._inside:
                continue
            rest = m["full"][len(prefix):]
            head, _, tail = rest.partition("/")
            if head in seen or not head:
                continue
            seen.add(head)
            is_dir = bool(tail) or m["dir"]
            rows.append({"name": head, "full": prefix + head, "dir": is_dir, "size": "" if is_dir else human_size(m["bytes"]),
                         "when": "" if is_dir else m["when"], "kind": "folder" if is_dir else file_kind(Path(head))})
        return sorted(rows, key=lambda r: (not r["dir"], r["name"].lower()))

    @Property("QVariantList", notify=changed)
    def crumbs(self):
        parts, out = [p for p in self._inside.split("/") if p], [{"name": self._path.name if self._path else "", "full": ""}]
        for i, part in enumerate(parts):
            out.append({"name": part, "full": "/".join(parts[:i + 1])})
        return out

    @Slot(str)
    def enter(self, full: str) -> None:
        self._inside = full
        self.changed.emit()

    @Slot()
    def close(self) -> None:
        if self._extracting:
            return
        self._path, self._members, self._inside, self._note = None, [], "", ""
        self.changed.emit()

    @Slot(str)
    def startExtract(self, only: str) -> None:
        if self._path is None or self._extracting:
            return
        path, members = self._path, self._members
        unpack, emit = self._unpack, self._unpacked.emit
        self._extracting = True
        self.extractingChanged.emit()

        def work():
            try:
                result = unpack(path, members, only)
            except Exception as err:
                result = "", "", f"Couldn't unpack the archive: {err}"
            try:
                emit(*result)
            except RuntimeError:            # the backend was destroyed while unpacking
                pass

        threading.Thread(target=work, daemon=True).start()

    def extract(self, only: str) -> None:
        """Unpack synchronously for Python callers."""
        if self._path is not None and not self._extracting:
            self._after_extract(*self._unpack(self._path, self._members, only))

    @Slot(str, str, str)
    def _after_extract(self, note: str, folder: str, error: str) -> None:
        if self._extracting:
            self._extracting = False
            self.extractingChanged.emit()
        if error:
            self.failed.emit(error)
        else:
            self._note, self._last = note, folder
            self.changed.emit()

    @staticmethod
    def _unpack(path: Path, members: list, only: str) -> tuple:
        """Unpack everything (only="") or one file or folder, into a new folder beside the archive."""
        import tarfile
        import zipfile
        stem = path.name
        for ext in (".tar.gz", ".tar.xz", ".tar.bz2", ".tar.zst", ".tgz", ".zip", ".tar", ".7z", ".rar", ".cab", ".cpio", ".xar", ".lha", ".lzh", ".iso"):
            if stem.lower().endswith(ext):
                stem = stem[:-len(ext)]
                break
        dest, n = path.parent / stem, 1
        while dest.exists():
            n += 1
            dest = path.parent / f"{stem} {n}"
        def wanted(name: str) -> bool:
            name = name[2:] if name.startswith("./") else name
            return not only or name == only or name.startswith(only + "/")
        # how much it unpacks to, against a limit and the room there is (a small archive could fill the disk:
        # the half-made folder was removed only after it had)
        picked = [m for m in members if wanted(m["raw"].rstrip("/"))]
        size, files = sum(m["bytes"] for m in picked), sum(1 for m in picked if not m["dir"])
        try:
            room = shutil.disk_usage(path.parent).free
        except OSError:
            room = 0
        if files > UNPACK_MOST_FILES or size > room - 256 * 1024 * 1024:
            return "", "", (f"This would unpack {files} files, {human_size(size)}, and there's {human_size(max(0, room))} free there: nothing was unpacked."
                             if files <= UNPACK_MOST_FILES else f"This archive holds {files} files, more than Archives unpacks at once.")
        try:
            dest.mkdir(parents=True)
        except OSError as err:
            return "", "", f"Couldn't make the folder to unpack into: {err}"
        try:
            root, count = dest.resolve(), 0
            if zipfile.is_zipfile(path):
                with zipfile.ZipFile(path) as z:
                    for info in z.infolist():
                        if not wanted(info.filename.rstrip("/")):
                            continue
                        target = (root / info.filename).resolve()
                        if root != target and root not in target.parents:
                            raise OSError(f"“{info.filename}” points outside the folder")
                        if info.file_size > 4 * 1024 * 1024 and info.file_size > 400 * max(1, info.compress_size):
                            raise OSError(f"“{info.filename}” is built to expand far beyond its size")
                        if (info.external_attr >> 16) & 0o170000 == 0o120000:
                            # a link (they came out as small text files holding where they pointed): made a link again
                            # when it points within what's unpacked, otherwise left out
                            to = z.read(info).decode("utf-8", "replace")
                            where = (target.parent / to).resolve()
                            if not to.startswith("/") and (where == root or root in where.parents) and len(to) < 4096:
                                target.parent.mkdir(parents=True, exist_ok=True)
                                os.symlink(to, target)
                                count += 1
                            continue
                        z.extract(info, root)
                        count += not info.is_dir()
            elif tarfile.is_tarfile(path):
                with tarfile.open(path) as t:
                    picked = [m for m in t if wanted(m.name.rstrip("/"))]
                    t.extractall(root, members=picked, filter="data")      # "data" blocks escapes, devices and odd permissions
                    count = sum(1 for m in picked if m.isfile())
            else:                                             # libarchive: it refuses absolute paths and ".." by itself
                names = [m["raw"] for m in members if wanted(m["raw"])]
                if any(n.startswith("/") or ".." in Path(n).parts for n in names):
                    raise OSError("an entry points outside the folder")
                cmd = ["bsdtar", "-xf", str(path), "-C", str(root), "--no-same-owner", "--no-same-permissions"]
                if only:
                    cmd += ["--", *[n for n in names]]
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
                if r.returncode != 0:
                    raise OSError((r.stderr.strip().splitlines() or ["couldn't unpack"])[-1])
                # links that lead out of the folder are taken away, whatever bsdtar's build allowed (its safety was
                # the only one here: link targets were never looked at)
                for q in list(root.rglob("*")):
                    if q.is_symlink():
                        where = (q.parent / os.readlink(q)).resolve()
                        if where != root and root not in where.parents:
                            q.unlink()
                count = sum(1 for q in root.rglob("*") if q.is_file())
        except (OSError, zipfile.BadZipFile, tarfile.TarError, zipfile.LargeZipFile, EOFError, subprocess.SubprocessError) as err:
            shutil.rmtree(dest, ignore_errors=True)
            return "", "", f"Unpacking stopped and nothing was kept: {err}"
        except (RuntimeError, NotImplementedError) as err:     # a password, or a kind of packing zipfile can't undo
            shutil.rmtree(dest, ignore_errors=True)
            why = "it's protected by a password" if "password" in str(err).lower() or "encrypt" in str(err).lower() else f"it's packed in a way Archives can't read ({err})"
            return "", "", f"Unpacking stopped and nothing was kept: {why}."
        return f"Unpacked {count} file{'s' if count != 1 else ''} into “{dest.name}”", str(dest), ""

    @Slot()
    def showFolder(self) -> None:
        if self._last:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._last))
