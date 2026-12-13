"""Photos (apps/qml/Photos.qml): your pictures by day and album, and what can be done with one. Editing is in
huginn_photoedit; the small pictures in the grid are in huginn_app_thumbs.

It never imports huginn_app.
"""
import datetime as dt
import os
import subprocess
import threading
from pathlib import Path

from PySide6.QtCore import Property, QFileSystemWatcher, QMimeData, QObject, QStandardPaths, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication, QImageReader

import huginn_dragout
from huginn_app_core import (DATA_HOME, free_name, human_size, IMAGES, move_to_trash, said_place, send_by_mail,
                             without_place)


class Photos(QObject):
    """Pictures from the Pictures folder, newest first, with rotate and move-to-trash."""
    changed = Signal()
    failed = Signal(str)
    said = Signal(str)                                      # (news that isn't a failure: a copy saved)

    def __init__(self, target: Path = None, demo: bool = False):
        super().__init__()
        pics = QStandardPaths.writableLocation(QStandardPaths.PicturesLocation) or str(Path.home() / "Pictures")
        self._folder = target.parent if target and target.is_file() else (target if target and target.is_dir() else Path(pics))
        if demo and not target:                          # (made-up pictures: never your own in a demonstration)
            from huginn_office import demo_folder
            from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter
            self._folder = demo_folder("photos")
            for n, (a, b) in enumerate([("#1B3A5B", "#7CC4FF"), ("#2E5E3A", "#C9E7A1"), ("#5B1B3A", "#FFB3C7"), ("#3A2E5B", "#B9A7FF"),
                                        ("#5B451B", "#FFE08A"), ("#1B5B57", "#9EF0E4")]):
                img = QImage(640, 427, QImage.Format_RGB32)
                g = QLinearGradient(0, 0, 640, 427)
                g.setColorAt(0, QColor(a))
                g.setColorAt(1, QColor(b))
                painter = QPainter(img)
                painter.fillRect(img.rect(), g)
                painter.end()
                img.save(str(self._folder / f"Lofoten {n + 1}.jpg"), "JPG", 88)
        self._first, self._stamp = str(target) if target and target.is_file() else "", 0
        self._file = DATA_HOME / "photos.json"            # which pictures are favourites, and the edits made to pictures
        self._favs, self._edits = set(), {}
        self._problem, self._load_blocked = "", False
        self._load_state()
        self._session, self._version, self._saving = None, 0, False
        self._call.connect(lambda fn: fn())
        self._drag_shelf = huginn_dragout.Shelf(self, demo)
        try:
            import huginn_photoedit
            self._pe = huginn_photoedit
        except ImportError:                                # numpy or Pillow missing: Photos still shows pictures
            self._pe = None
        self._items = self._scan()
        # pictures added, renamed or taken away by anything else (Files, a camera, a sync) show without starting again:
        # the library's folders are watched, and looked at again once things settle (P-6)
        self._watch = QFileSystemWatcher(self)
        self._settle = QTimer(self, singleShot=True, interval=800, timeout=self._rescan)
        self._watch.directoryChanged.connect(lambda _d: self._settle.start())
        self._watch_folders()

    def _watch_folders(self) -> None:
        if self._watch.directories():
            self._watch.removePaths(self._watch.directories())
        folders = []
        if self._folder.is_dir():
            for root, dirs, _files in os.walk(self._folder):
                dirs[:] = [d for d in dirs if not d.startswith(".")]
                folders.append(root)
                if len(folders) > 400:                     # (enough for a library; inotify has its limits)
                    break
        self._watch.addPaths(sorted(set(f for f in folders if os.path.isdir(f))))

    def _rescan(self) -> None:
        items = self._scan()
        if items != self._items:
            self._items = items
            self.changed.emit()
        self._watch_folders()

    def _scan(self) -> list:
        rows = []
        if self._folder.is_dir():
            for root, dirs, files in os.walk(self._folder):
                dirs[:] = [d for d in dirs if not d.startswith(".")]
                for name in files:
                    p = Path(root, name)
                    if p.suffix.lower() in IMAGES:
                        try:
                            rows.append((p.stat().st_mtime, p))
                        except OSError:
                            pass
                if len(rows) > 4000:
                    break
        rows.sort(reverse=True)
        return [{"path": str(p), "url": QUrl.fromLocalFile(str(p)).toString(), "name": p.name, "fav": str(p) in self._favs, "edited": str(p) in getattr(self, "_edits", {}),
                 "album": self._album(p), "day": dt.datetime.fromtimestamp(m).strftime("%B %Y")} for m, p in rows]

    def _album(self, picture: Path) -> str:
        """An album is a folder inside Pictures: the first folder on the way to the picture ('' when it is loose)."""
        try:
            parts = picture.parent.relative_to(self._folder).parts
        except ValueError:
            return ""
        return parts[0] if parts else ""

    # ---------------------------------------------------------------- to other apps: dragged there, or copied and pasted
    dragShelf = Property(QObject, lambda self: self._drag_shelf, constant=True)

    @Slot(int, str)
    def dragOut(self, ticket: int, path: str) -> None:
        self._drag_shelf.lend(ticket, path)

    @Slot(str)
    def copyPicture(self, path: str) -> None:
        """Copy the picture: the file, for Files and the like, and what's in it, for apps that paste pictures."""
        def work():
            image = QImageReader(path)
            image.setAutoTransform(True)
            picture = image.read()
            self._call.emit(lambda: self._copied(path, picture))
        threading.Thread(target=work, daemon=True).start()

    def _copied(self, path: str, picture) -> None:
        if picture.isNull():
            self.failed.emit("That picture couldn't be copied.")
            return
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(path)])
        data.setImageData(picture)
        QGuiApplication.clipboard().setMimeData(data)
        self.said.emit("Copied. Paste it in a folder or another app.")

    @Slot(str)
    def sendByMail(self, path: str) -> None:
        """Attach the picture to a new message: a copy without where it was taken, when the picture says (its GPS),
        and the picture itself otherwise. (The file was sent as it was, with the place in it, and nothing said so.)"""
        send_by_mail([without_place(path)])

    @Property("QVariantList", notify=changed)
    def albums(self):
        """Each album once: its name, how many pictures, and its newest picture as the cover."""
        seen = {}
        for it in self._items:
            if it["album"]:
                entry = seen.setdefault(it["album"], {"name": it["album"], "count": 0, "cover": it["path"]})
                entry["count"] += 1
        return sorted(seen.values(), key=lambda a: a["name"].lower())

    favourites = Property(int, lambda self: sum(1 for it in self._items if it["fav"]), notify=changed)

    @Slot(str)
    def toggleFavourite(self, path: str) -> None:
        self._favs.symmetric_difference_update({path})
        self._items = [dict(it, fav=it["path"] in self._favs) for it in self._items]
        self._keep()
        self.changed.emit()

    problem = Property(str, lambda self: self._problem, notify=changed)

    def _load_state(self) -> None:
        import huginn_store
        try:
            data = huginn_store.read_json(self._file, {}, kind=dict)
        except huginn_store.Damaged as err:
            where = f" It was kept as {Path(err.kept).name} in {Path(err.kept).parent}." if err.kept else ""
            self._problem = "Your Photos favourites and edit history couldn't be read, so Photos starts without them." + where
            self._load_blocked = not bool(err.kept)
            QTimer.singleShot(0, lambda msg=self._problem: self.failed.emit(msg))
            return
        except OSError as err:
            self._problem = f"Your Photos favourites and edit history couldn't be read ({err.strerror or err}), so changes won't overwrite the file."
            self._load_blocked = True
            QTimer.singleShot(0, lambda msg=self._problem: self.failed.emit(msg))
            return
        raw_favs = data.get("favourites", [])
        raw_edits = data.get("edits", {})
        if not isinstance(raw_favs, list) or not isinstance(raw_edits, dict):
            self._problem = "Your Photos favourites and edit history have an unexpected format, so Photos won't overwrite the file."
            self._load_blocked = True
            QTimer.singleShot(0, lambda msg=self._problem: self.failed.emit(msg))
            return
        self._favs = set(raw_favs)
        self._edits = dict(raw_edits)

    def _keep(self) -> None:
        if self._load_blocked:
            self.failed.emit(self._problem or "Couldn't save your favourites: the existing file couldn't be read.")
            return
        try:
            import huginn_store
            huginn_store.write_json(self._file, {"favourites": sorted(self._favs), "edits": self._edits}, indent=1)
        except OSError as err:
            self.failed.emit(f"Couldn't save your favourites: {err.strerror or err}")

    items = Property("QVariantList", lambda self: self._items, notify=changed)
    folder = Property(str, lambda self: str(self._folder), constant=True)
    # the folder as people say it: "your Pictures folder", not a path
    folderName = Property(str, lambda self: said_place(self._folder), constant=True)
    stamp = Property(int, lambda self: self._stamp, notify=changed)      # bumps when a file changes, to refresh pictures
    first = Property(int, lambda self: next((i for i, it in enumerate(self._items) if it["path"] == self._first), -1), constant=True)

    @Slot(str, result="QVariantList")
    def info(self, path: str) -> list:
        from PySide6.QtGui import QImageReader
        try:
            st = Path(path).stat()
        except OSError:
            return []
        size = QImageReader(path).size()
        return [{"name": "Name", "value": Path(path).name}, {"name": "Size", "value": f"{size.width()} × {size.height()}" if size.isValid() else ""},
                {"name": "File size", "value": human_size(st.st_size)}, {"name": "Changed", "value": dt.datetime.fromtimestamp(st.st_mtime).strftime("%b %d, %Y %H:%M")},
                {"name": "Folder", "value": str(Path(path).parent)}]

    @Slot(str, int)
    def rotate(self, path: str, degrees: int) -> None:
        """Turn the picture: an edit like any other, so the original is kept (Revert to Original brings it back),
        the camera's details and location stay, and it's written whole or not at all. (It was saved over the
        original in place: every turn another round of JPEG loss, the EXIF gone, a crash mid-save a broken file.)"""
        if not any(it["path"] == path for it in self._items):   # only a picture in the library
            return
        if self._pe is None:
            self.failed.emit("Rotating needs numpy and Pillow (python3-numpy, python3-pil).")
            return
        if Path(path).suffix.lower() not in self._pe.EDITABLE:
            self.failed.emit("This kind of picture can't be rotated.")
            return
        edit = dict(self._edits.get(path) or self._pe.blank())
        edit["turns"] = (int(edit.get("turns", 0) or 0) + {90: 1, 180: 2, 270: 3, -90: 3}.get(int(degrees) % 360 if degrees >= 0 else -90, 1)) % 4

        def work():
            try:
                done = self._pe.revert(path) and path if self._pe.is_blank(edit) else self._pe.save_edit(path, edit)
                self._back_call(lambda: self._finished(path, edit, done, False))
            except (OSError, ValueError) as err:
                self._back_call(lambda why=str(err): self.failed.emit(f"The picture couldn't be turned: {why}"))
        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------------ editing (huginn_photoedit does the work)
    editReady = Signal()
    canEdit = Property(bool, lambda self: self._pe is not None, constant=True)
    editing = Property(bool, lambda self: self._session is not None, notify=editReady)
    editVersion = Property(int, lambda self: self._version, notify=editReady)
    saving = Property(bool, lambda self: self._saving, notify=editReady)
    edit = Property("QVariantMap", lambda self: dict(self._session.edit) if self._session else {}, notify=editReady)
    canUndo = Property(bool, lambda self: bool(self._session and self._session.history), notify=editReady)
    canRedo = Property(bool, lambda self: bool(self._session and self._session.future), notify=editReady)
    hasOriginal = Property(bool, lambda self: bool(self._session and self._session.has_original), notify=editReady)
    shapeAspect = Property(float, lambda self: (lambda w, h: w / h if h else 1.0)(*self._session.shape_size()) if self._session else 1.0, notify=editReady)
    filters = Property("QVariantList", lambda self: [{"id": k, "name": v} for k, v in (self._pe.FILTER_NAMES.items() if self._pe else [])], constant=True)

    @Slot(str)
    def beginEdit(self, path: str) -> None:
        if self._pe is None:
            self.failed.emit("Editing needs numpy and Pillow (python3-numpy, python3-pil).")
            return
        if Path(path).suffix.lower() not in self._pe.EDITABLE:
            self.failed.emit("This kind of picture can't be edited. JPEG, PNG, WebP, TIFF and BMP can.")
            return
        if not any(it["path"] == path for it in self._items):   # (as trash has it: a picture in the library only)
            return

        def work():
            if self._pe.too_large(path):
                self._back_call(lambda: self.failed.emit(f"This picture is larger than {self._pe.MOST_PIXELS // 1_000_000} megapixels, more than Photos edits."))
                return
            state = self._pe.original_state(path)
            if state == "changed":                            # a different picture at this path now: its old edit goes
                self._pe.forget_original(path)
                self._back_call(lambda: self._edits.pop(path, None))
            elif state == "unconfirmed":
                self._back_call(lambda: self.failed.emit(
                    "The kept original for this picture couldn't be confirmed, so it was left untouched. Use Save as Copy to keep edits."))
            try:
                session = self._pe.Session(path, self._edits.get(path) if state == "ours" else None)
            except (OSError, ValueError) as err:
                self._back_call(lambda why=str(err): self.failed.emit(f"Couldn't open the picture for editing: {why}"))
                return
            self._back_call(lambda: self._started(session))
        threading.Thread(target=work, daemon=True).start()

    _call = Signal(object)                                 # work finished in another thread comes back through here

    def _back_call(self, fn) -> None:
        self._call.emit(fn)

    def _started(self, session) -> None:
        self._session = session
        self._version += 1
        self.editReady.emit()

    def _touched(self) -> None:
        self._version += 1
        self.editReady.emit()

    @Slot(str, float)
    def setEdit(self, key: str, value: float) -> None:
        if self._session and key in self._pe.SLIDERS:
            self._session.change(**{key: value})
            self._touched()

    @Slot()
    def markEdit(self) -> None:
        """A drag is starting: everything it changes undoes as one step."""
        if self._session:
            self._session.mark()

    @Slot(str, float)
    def dragEdit(self, key: str, value: float) -> None:
        if self._session and key in self._pe.SLIDERS:
            self._session.change(record=False, **{key: value})
            self._touched()

    @Slot(float, float, float, float)
    def dragCrop(self, x: float, y: float, w: float, h: float) -> None:
        if self._session:
            self._session.change(record=False, crop=[x, y, w, h])
            self._touched()

    @Slot(float, float, float, float)
    def setCrop(self, x: float, y: float, w: float, h: float) -> None:
        if self._session:
            self._session.change(crop=[x, y, w, h])
            self._touched()

    @Slot(str)
    def setRatio(self, ratio: str) -> None:
        """Choose a shape for the crop: the biggest frame of that shape, in the middle."""
        if not self._session or ratio not in self._pe.RATIOS:
            return
        want = self._pe.RATIOS[ratio]
        sw, sh = self._session.shape_size()
        aspect = sw / sh if sh else 1.0
        if want < 0:
            want = (self._session.size[0] / self._session.size[1]) if self._session.edit["turns"] % 2 == 0 else (self._session.size[1] / self._session.size[0])
        if want == 0:
            self._session.change(ratio=ratio)
        else:
            w, h = (1.0, aspect / want) if want > aspect else (want / aspect, 1.0)
            self._session.change(ratio=ratio, crop=[(1 - w) / 2, (1 - h) / 2, w, h])
        self._touched()

    @Slot(str)
    def setFilter(self, name: str) -> None:
        if self._session and name in self._pe.FILTERS:
            self._session.change(filter=name, amount=1.0)
            self._touched()

    @Slot()
    def turnEdit(self) -> None:
        if self._session:
            e = self._session.edit
            x, y, w, h = e["crop"]
            self._session.change(turns=(e["turns"] + 1) % 4, crop=[1 - y - h, x, h, w])       # the frame turns with it
            self._touched()

    @Slot()
    def flipEdit(self) -> None:
        if self._session:
            e = self._session.edit
            x, y, w, h = e["crop"]
            self._session.change(flip=not e["flip"], crop=[1 - x - w, y, w, h])
            self._touched()

    @Slot()
    def autoEdit(self) -> None:
        if self._session:
            self._session.change(**self._pe.auto_enhance(self._session.small))
            self._touched()

    @Slot(str)
    def resetEdit(self, part: str) -> None:
        """part: "light", "colour", "detail", "crop", or "all"."""
        if not self._session:
            return
        b = self._pe.blank()
        keys = {"light": ("exposure", "brightness", "contrast", "highlights", "shadows", "blacks"), "colour": ("saturation", "vibrance", "warmth", "tint"),
                "detail": ("sharpen", "vignette", "grain", "fade"), "crop": ("crop", "turns", "flip", "straighten", "ratio")}.get(part, tuple(b))
        self._session.change(**{k: b[k] for k in keys})
        self._touched()

    @Slot()
    def undoEdit(self) -> None:
        if self._session and self._session.undo():
            self._touched()

    @Slot()
    def redoEdit(self) -> None:
        if self._session and self._session.redo():
            self._touched()

    @Slot()
    def cancelEdit(self) -> None:
        self._session = None
        self.editReady.emit()

    @Slot(bool)
    def finishEdit(self, copy: bool) -> None:
        """Done: write the edited picture (over the file, its original kept aside; or as a new copy beside it)."""
        if not self._session or self._saving:
            return
        session, edit = self._session, dict(self._session.edit)
        path = session.path
        target = str(free_name(Path(path).parent, Path(path).name, " edited")) if copy else ""
        self._saving = True
        self.editReady.emit()

        def work():
            try:
                if self._pe.is_blank(edit) and not copy:
                    done = self._pe.revert(path) and path
                else:
                    done = self._pe.save_edit(path, edit, target)
                self._back_call(lambda: self._finished(path, edit, done, copy))
            except (OSError, ValueError) as err:
                self._back_call(lambda why=str(err): self._save_failed(why))
        threading.Thread(target=work, daemon=True).start()

    def _save_failed(self, why: str) -> None:
        self._saving = False
        self.editReady.emit()
        self.failed.emit(f"The picture couldn't be saved: {why}")

    def _finished(self, path: str, edit: dict, written, copy: bool) -> None:
        self._saving = False
        self._session = None
        if not copy:
            if self._pe.is_blank(edit):
                self._edits.pop(path, None)
            else:
                self._edits[path] = edit
        self._keep()
        self._items = self._scan()
        self._stamp += 1
        self.editReady.emit()
        self.changed.emit()
        if copy and written:
            self.said.emit(f"Saved as “{Path(written).name}”; the original is unchanged.")

    @Slot()
    def revertOriginal(self) -> None:
        """Throw away every edit ever made to the picture being edited, back to the file as it first came."""
        if not self._session or self._saving:
            return
        path = self._session.path
        try:
            self._pe.revert(path)
        except (OSError, ValueError) as err:
            self.failed.emit(f"Couldn't put the original back: {err}")
            return
        self._edits.pop(path, None)
        self._keep()
        self._session = None
        self._items = self._scan()
        self._stamp += 1
        self.editReady.emit()
        self.changed.emit()

    @Slot(str)
    def trash(self, path: str) -> None:
        if not any(it["path"] == path for it in self._items):   # only a picture in the library (never a folder or another file)
            return
        try:
            move_to_trash(path)
        except (OSError, subprocess.SubprocessError) as err:
            self.failed.emit(f"Couldn't move the picture to the trash: {err}")
            return
        self._items = [it for it in self._items if it["path"] != path]
        if path in self._favs:
            self._favs.discard(path)
        if self._pe is not None:                              # its kept original and its edit go with it (they stayed)
            self._pe.forget_original(path)
        self._edits.pop(path, None)
        self._keep()
        self.changed.emit()
