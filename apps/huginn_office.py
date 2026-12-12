"""Huginn Office: what Writer, Sheets and Slides share: the list of documents, saving, and files from other suites.

Each app keeps its work in an open, readable format (Writer: HTML, Sheets: JSON, Slides: JSON) and can export to
PDF and to the usual open formats.

Files from other suites (hybrid): .docx, .xlsx and .pptx are read and written by Huginn's own converters
(huginn_docx, huginn_xlsx, huginn_pptx). Older or rarer formats (.doc, .odt, .rtf, .xls, .ods, .ppt, .odp) are first turned into the
modern format by LibreOffice running invisibly, if it is installed, and then read by the same converters. Either way
the file opens here, as a copy, and the app says what could not be carried over. LibreOffice's window never opens.
"""
import datetime as dt
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QStandardPaths, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices


def demo_folder(kind: str) -> Path:
    """For --demo (and --shot, which uses it): a folder of its own in /tmp, so a demonstration (or a picture of the
    window for a mock-up) never shows or changes your real files. These apps had no demo: they opened, and autosaved
    to, what was really in Documents and Pictures."""
    return Path(tempfile.mkdtemp(prefix=f"huginn-demo-{kind}-"))


def documents_dir() -> Path:
    return Path(QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or Path.home() / "Documents")


TEXT_MOST = 64 << 20                                     # a text file's size Writer opens (more froze the editor)


def read_text_file(path: Path) -> tuple:
    """A text, Markdown or HTML file's words and how it was written: (text, "" for UTF-8, else the encoding said in
    words). Refused (OSError) when it's too big or isn't text at all (a NUL in it)."""
    size = path.stat().st_size
    if size > TEXT_MOST:
        raise OSError(f"it's {size >> 20} MB, more than Writer opens ({TEXT_MOST >> 20} MB)")
    raw = path.read_bytes()
    for bom, enc, said in ((b"\xef\xbb\xbf", "utf-8-sig", "UTF-8 with a byte-order mark"), (b"\xff\xfe", "utf-16-le", "UTF-16"),
                           (b"\xfe\xff", "utf-16-be", "UTF-16")):
        if raw.startswith(bom):
            return raw.decode(enc), ("" if enc == "utf-8-sig" else said)
    if b"\x00" in raw:
        raise OSError("it isn't a text file")
    try:
        return raw.decode("utf-8"), ""
    except UnicodeDecodeError:
        pass
    try:
        return raw.decode("cp1252"), "Windows-1252 (Western)"
    except UnicodeDecodeError:
        return raw.decode("latin-1"), "Latin-1"


def stamp(path: Path) -> tuple:
    """A file as it is now on disk (to tell whether something else has written it since)."""
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def fresh_path(folder: Path, stem: str, ext: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path, n = folder / f"{stem}{ext}", 1
    while path.exists():
        n += 1
        path = folder / f"{stem} {n}{ext}"
    return path


def when(path: Path) -> str:
    try:
        at = dt.datetime.fromtimestamp(path.stat().st_mtime)
    except OSError:
        return ""
    today = dt.date.today()
    if at.date() == today:
        return at.strftime("%H:%M")
    # (another year says so: last January and this one read the same)
    return at.strftime("%b ") + str(at.day) + ("" if at.year == today.year else at.strftime(", %Y"))



def note_recent(path: str, app: str = "") -> None:
    """Into the desktop's shared recent list (the start menu's app islands and Search everything read it). `app`: the
    app it opens in (Sheets and Slides were put down as Writer when the desktop file name wasn't set)."""
    try:
        import huginn_recent
        from PySide6.QtGui import QGuiApplication
        app = app or QGuiApplication.desktopFileName() or "huginn-writer"
        huginn_recent.note(path, app, f"python3 /usr/share/huginn-apps/huginn_app.py {app.replace('huginn-', '')} %u")
    except Exception:                                      # noqa: BLE001  (never in the way of opening the file)
        pass


class Bridge:
    """LibreOffice as a file converter, run headless. Present only when `soffice` is installed."""
    exe = shutil.which("soffice") or shutil.which("libreoffice")

    @classmethod
    def available(cls) -> bool:
        return bool(cls.exe)

    @classmethod
    def convert(cls, source: Path, target_format: str, out_dir: Path = None) -> Path:
        """Convert `source` to e.g. 'html', 'docx', 'csv', 'xlsx'. Returns the new file. Raises OSError on failure."""
        if not cls.exe:
            raise OSError("LibreOffice isn't installed, so this kind of file can't be converted.")
        out_dir = out_dir or Path(tempfile.mkdtemp(prefix="huginn-office-"))
        profile = Path(tempfile.mkdtemp(prefix="huginn-lo-profile-"))        # a private profile: never touches the user's
        try:
            done = subprocess.run([cls.exe, f"-env:UserInstallation={profile.as_uri()}", "--headless", "--norestore",
                                   "--convert-to", target_format, "--outdir", str(out_dir), str(source)],
                                  capture_output=True, text=True, timeout=120)
        except subprocess.SubprocessError as err:
            raise OSError(f"The conversion didn't finish: {err}")
        finally:
            shutil.rmtree(profile, ignore_errors=True)
        result = out_dir / (source.stem + "." + target_format.split(":")[0])
        if done.returncode != 0 or not result.is_file():
            shutil.rmtree(out_dir, ignore_errors=True)
            raise OSError("LibreOffice couldn't convert this file.")
        return result

    @staticmethod
    def done(result: Path) -> None:
        """A converted file read: its folder in /tmp goes (each one kept a copy of the person's document there)."""
        if result and result.parent.name.startswith("huginn-office-"):
            shutil.rmtree(result.parent, ignore_errors=True)


class FileList(QObject):
    """Shared by the three apps: the documents of one kind in the Documents folder, newest first."""
    changed = Signal()
    failed = Signal(str)
    NATIVE, OWN, VIA_BRIDGE, MODERN, STEM, APP = (), (), (), "", "Untitled", "huginn-writer"
    saveFailed = Signal()
    imported = Signal(str, "QVariantList")       # original file name, what could not be carried over
    noteChanged = Signal()

    def __init__(self, target: Path = None, demo: bool = False):
        super().__init__()
        self._folder, self._path, self._dirty = documents_dir(), None, False
        self._demo = demo
        if demo:
            self._folder = demo_folder(self.APP)
            try:
                self._samples(self._folder)
            except OSError:
                pass
        self._saver = QTimer(self)
        self._saver.setSingleShot(True)
        self._saver.setInterval(800)
        self._saver.timeout.connect(self._autosave)
        self._extra = target if target and target.is_file() else None
        self._seen = None                          # the file as it was when last read or written (stamp())
        self._problem = ""                         # why the last save didn't happen ("" when it did)
        self._watch()
        self._note_file, self._note_dropped, self._note_copy = "", [], True
        self._office_original, self._office_dropped, self._office_safety_done = None, [], False
        self.imported.connect(self._remember)

    def _remember(self, name: str, dropped: list) -> None:
        self._note_file, self._note_dropped = name, list(dropped)
        self.noteChanged.emit()

    importedFile = Property(str, lambda self: self._note_file, notify=noteChanged)
    importedDropped = Property("QVariantList", lambda self: self._note_dropped, notify=noteChanged)
    importedCopy = Property(bool, lambda self: getattr(self, "_note_copy", True), notify=noteChanged)

    @Slot()
    def dismissNote(self) -> None:
        self._remember("", [])

    def _kinds(self) -> tuple:
        return self.NATIVE + self.OWN + (self.VIA_BRIDGE if Bridge.available() else ())

    @property
    def FOREIGN(self) -> tuple:
        return self.OWN + self.VIA_BRIDGE

    def _modern(self, source: Path) -> Path:
        """The file in the modern format our converters read; older formats pass through LibreOffice first."""
        if source.suffix.lower() in self.OWN:
            return source
        return Bridge.convert(source, self.MODERN)

    def _read_modern(self, source: Path, read):
        """read(the file in a format the converters read), with LibreOffice's copy taken away after."""
        modern = self._modern(source)
        try:
            return read(modern)
        finally:
            if modern != source:
                Bridge.done(modern)

    # ................................................................................................ saving safely
    def _autosave(self) -> None:
        self.save()

    def _copy_place(self, source: Path, suffix: str) -> Path:
        """Where a copy of a file from elsewhere goes: beside it, or in Documents when its folder can't be written
        (a read-only disk or a shared folder: the copy's first save used to fail there)."""
        folder = source.parent if os.access(source.parent, os.W_OK) else self._folder
        return fresh_path(folder, source.stem, suffix)

    def _office_place(self, source: Path, copy_suffix: str) -> Path:
        """Where a modern Office file is worked on: itself when its folder can be written, else a copy as before."""
        if source.suffix.lower() in self.OWN and os.access(source.parent, os.W_OK):
            return source
        return self._copy_place(source, copy_suffix)

    def _safety_path(self, path: Path) -> Path:
        return path.parent / f"{path.stem} (original){path.suffix}"

    def _ensure_office_safety(self, target: Path) -> None:
        """Before the first write over a real Office file, keep its exact bytes beside it, once. Raises OSError
        when that copy can't be made, so the caller leaves the original untouched."""
        original = getattr(self, "_office_original", None)
        if original is None or target != original or getattr(self, "_office_safety_done", False):
            return
        safety = self._safety_path(target)
        if safety.is_file():
            self._office_safety_done = True
            return
        import huginn_store
        try:
            huginn_store.copy_file(
                target, safety, mode=None, preserve_mode=True, preserve_times=True, verify=True, overwrite=False,
            )
        except FileExistsError as err:
            if safety.is_file():
                self._office_safety_done = True
                return
            raise OSError(f"a safety copy of the original couldn't be made ({getattr(err, 'strerror', None) or err}), "
                          f"so “{target.name}” hasn't been changed") from err
        except OSError as err:
            raise OSError(f"a safety copy of the original couldn't be made ({getattr(err, 'strerror', None) or err}), "
                          f"so “{target.name}” hasn't been changed") from err
        self._office_safety_done = True

    def _opened(self, source: Path, target: Path, dropped) -> None:
        """After a file opened: a copy is written now (it was only in memory until the autosave, so a crash in that
        moment lost it), and the recent list gets the file that will be worked on, once it's known to open. A modern
        Office file opened in place is not saved yet: its note is shown now, before the first save writes over it."""
        inplace = target == source and source.suffix.lower() in self.OWN
        self._office_original = source if inplace else None
        self._office_dropped = list(dropped or []) if inplace else []
        self._office_safety_done = False
        self._note_copy = not inplace
        if inplace:
            self.imported.emit(source.name, list(dropped or []))
        elif target != source:
            self.touch()
            self.save()
            self.imported.emit(source.name, list(dropped or []))
        note_recent(str(target if target.exists() else source), self.APP)

    def _watch(self) -> None:
        """The document list follows the folder: files made, renamed or deleted by Files or another app show."""
        from PySide6.QtCore import QFileSystemWatcher
        if self._folder.is_dir():
            self._watcher = QFileSystemWatcher([str(self._folder)], self)
            self._listed = QTimer(self)
            self._listed.setSingleShot(True)
            self._listed.setInterval(300)
            self._listed.timeout.connect(self.changed)
            self._watcher.directoryChanged.connect(lambda *_: self._listed.start())
        try:                                                  # temporary files a crash left mid-save (ours): gone
            for left in self._folder.glob(".*.saving"):
                if time.time() - left.stat().st_mtime > 86400:
                    left.unlink()
        except OSError:
            pass

    def _leave_ok(self) -> bool:
        """Before another document takes this one's place: saved, or it stays (a failed save used to be thrown away
        as the next file opened)."""
        if self._dirty and not self.save():
            self.failed.emit((self._problem or "It couldn't be saved") + ". It stays open, so nothing is lost: try again, "
                             "or copy what you need.")
            return False
        return True

    def _target(self) -> Path:
        """Where a save goes: the file itself, unless another program has changed it since it was read or last
        saved here; then this version goes beside it (nothing is written over), and that's the file from now on."""
        if self._path is None or self._seen is None or not self._path.exists() or stamp(self._path) == self._seen:
            return self._path
        mine = fresh_path(self._path.parent, self._path.stem + " (my changes)", self._path.suffix)
        self.failed.emit(f"{self._path.name} was changed by another program while it was open here. Your version is "
                         f"saved beside it as {mine.name}; the other is untouched.")
        self._path = mine
        return mine

    def _saved(self) -> bool:
        """After a save that worked: noted, so the next save can tell if something else wrote the file meanwhile."""
        self._seen, self._dirty, self._problem = stamp(self._path), False, ""
        self._saver.setInterval(800)
        self.changed.emit()
        return True

    def _not_saved(self, err) -> bool:
        """A save that failed: said, kept dirty, and tried again in a while (it wasn't, until the next edit; the
        status said "Saving…" for ever)."""
        self._problem = f"Couldn't save: {getattr(err, 'strerror', None) or err}"
        self.failed.emit(self._problem)
        self._saver.start(15000)
        self.changed.emit()
        self.saveFailed.emit()
        return False

    saveProblem = Property(str, lambda self: self._problem, notify=changed)

    @Property("QVariantList", notify=changed)
    def files(self):
        # (a file gone as it's listed, or the one Writer was started with since deleted, is left out: either used to
        # stop the whole list showing)
        rows = []
        try:
            for p in (self._folder.iterdir() if self._folder.is_dir() else []):
                try:
                    if p.is_file() and p.suffix.lower() in self._kinds():
                        rows.append((p.stat().st_mtime, p))
                except OSError:
                    continue
        except OSError:
            pass
        if self._extra and all(p != self._extra for _, p in rows):
            try:
                rows.append((self._extra.stat().st_mtime, self._extra))
            except OSError:
                self._extra = None
        rows.sort(key=lambda r: r[0], reverse=True)
        self._more = max(0, len(rows) - 200)
        stems = {}
        for _, p in rows[:200]:
            stems[p.stem] = stems.get(p.stem, 0) + 1
        # two of one name (Report.html and Report.md) say their kind, so they can be told apart
        return [{"path": str(p), "name": p.stem, "when": when(p), "foreign": p.suffix.lower() in self.FOREIGN,
                 "copy": p.suffix.lower() in self.VIA_BRIDGE,
                 "kind": p.suffix.lstrip(".").upper(), "same": stems[p.stem] > 1} for _, p in rows[:200]]

    more = Property(int, lambda self: getattr(self, "_more", 0), notify=changed)

    current = Property(str, lambda self: str(self._path) if self._path else "", notify=changed)
    title = Property(str, lambda self: self._path.stem if self._path else "", notify=changed)
    saved = Property(bool, lambda self: not self._dirty, notify=changed)
    converter = Property(bool, lambda self: Bridge.available(), constant=True)
    folder = Property(str, lambda self: str(self._folder), constant=True)

    def touch(self) -> None:
        self._dirty = True
        self._saver.start()
        self.changed.emit()

    def save(self) -> bool:           # each app writes its own format: True when it's on the disk
        raise NotImplementedError

    def _samples(self, folder: Path) -> None:
        """Demo files for the list (each app its own)."""

    @Slot(str)
    def reveal(self, path: str) -> None:
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent))):
            self.failed.emit("The folder couldn't be shown.")
