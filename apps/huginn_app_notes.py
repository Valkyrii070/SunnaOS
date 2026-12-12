"""Notes (apps/qml/Notes.qml): Markdown files in a folder of yours, and how their text is styled as you write.

It never imports huginn_app.
"""
import datetime as dt
import subprocess
from pathlib import Path

from PySide6.QtCore import Property, QObject, QStandardPaths, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat

from huginn_app_core import move_to_trash, send_by_mail

NOTE_MARK = __import__("re").compile(r"^(\s*)(#{1,2} |- \[([ xX])\] |[-*] )")


class NoteStyler(QSyntaxHighlighter):
    """Shows a note's simple marks as you type, without changing the file: the first line and lines that start with
    "# " are headings, "- [ ] " is something to tick off ("- [x] " is done), "- " is a list."""

    def __init__(self, document, accent: str, dim: str):
        super().__init__(document)
        self.accent, self.dim = QColor(accent), QColor(dim)

    def highlightBlock(self, text: str) -> None:
        found = NOTE_MARK.match(text)
        mark = found.group(2) if found else ""
        start = len(found.group(1)) if found else 0
        size = 0
        if mark.startswith("#") or self.currentBlock().blockNumber() == 0:
            size = 17 if mark == "## " else 22
            head = QTextCharFormat()
            head.setFontPixelSize(size) if hasattr(head, "setFontPixelSize") else head.setFontPointSize(size * 0.75)
            head.setFontWeight(QFont.Weight.DemiBold)
            self.setFormat(0, len(text), head)
        if not mark:
            return
        sign = QTextCharFormat()
        sign.setForeground(self.dim if mark.startswith("#") else self.accent)
        if size:
            sign.setFontPointSize(size * 0.75)
        if "[" in mark:
            sign.setFontFamilies(["JetBrains Mono", "monospace"])
            sign.setFontWeight(QFont.Weight.Bold)
        self.setFormat(start, len(mark), sign)
        if found.group(3) in ("x", "X"):                 # done: struck through and quiet
            done = QTextCharFormat()
            done.setForeground(self.dim)
            done.setFontStrikeOut(True)
            self.setFormat(start + len(mark), len(text) - start - len(mark), done)


class Notes(QObject):
    """Plain-text and Markdown notes, one file each, in Documents/Notes. Saves by itself as you type."""
    changed = Signal()
    textLoaded = Signal()
    failed = Signal(str)
    searchChanged = Signal()

    def __init__(self, target: Path = None, demo: bool = False):
        super().__init__()
        docs = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or str(Path.home() / "Documents")
        self._folder = Path(docs) / "Notes"
        if demo:                                         # (your own notes never in a demonstration, nor written by one)
            from huginn_office import demo_folder
            self._folder = demo_folder("notes")
            (self._folder / "Packing for Tromsø.md").write_text("# Packing for Tromsø\n\n- Wool layers\n- Head torch\n- Spikes for the boots\n", encoding="utf-8")
            (self._folder / "Book ideas.md").write_text("# Book ideas\n\nA lighthouse keeper who answers letters from ships.\n", encoding="utf-8")
        self._path, self._text, self._dirty, self._extra = None, "", False, None
        self._query, self._note_cache = "", {}
        self.changed.connect(self.searchChanged)
        self._saver = QTimer(self)
        self._saver.setSingleShot(True)
        self._saver.setInterval(700)
        self._saver.timeout.connect(self.save)
        # a note changed from outside (Huginn sync bringing another computer's version, another editor): taken in
        # while it isn't being typed in; new or removed notes show in the list
        self._seen, self._folder_seen = None, None
        self._outside = QTimer(self)
        self._outside.setInterval(2000)
        self._outside.timeout.connect(self._look_outside)
        self._outside.start()
        if target and target.is_file():
            self._extra = target                       # a file opened from elsewhere (Files, the command line)
            self.open(str(target))
        else:
            first = self._files()
            if first:
                self.open(str(first[0]))

    def _files(self) -> list:
        rows = [p for p in self._folder.glob("*") if p.suffix.lower() in (".md", ".txt") and p.is_file()] if self._folder.is_dir() else []
        if self._extra and self._extra not in rows:
            rows.append(self._extra)
        return sorted(rows, key=lambda p: p.stat().st_mtime, reverse=True)

    @Slot(str, result=str)
    def remind(self, line: str) -> str:
        """Turn a line of the note into a reminder (it understands "tomorrow 9am" in the line). Returns what to say."""
        import huginn_reminders
        text = NOTE_MARK.sub("", line).strip() or (self._path.stem if self._path else "")
        if not text:
            return "Put the cursor on a line with some words first."
        title, due, at = huginn_reminders.parse_when(text)
        huginn_reminders.add_reminder(title or text, due, at, f"From the note “{self._path.stem}”." if self._path else "")
        return "Added to Reminders" + (f" for {huginn_reminders.when_words(due, at)}." if due else ".")

    @Slot()
    def sendByMail(self) -> None:
        """The note as the words of a message; its first line becomes the subject."""
        lines = self._text.strip().splitlines()
        title = NOTE_MARK.sub("", lines[0]).strip() if lines else ""
        send_by_mail([], title or (self._path.stem if self._path else "Note"), self._text.strip())

    @staticmethod
    def _title(text: str, fallback: str) -> str:
        for line in text.splitlines():
            line = line.strip().lstrip("#").strip()
            if line:
                return line[:80]
        return fallback

    @Property("QVariantList", notify=changed)
    def notes(self):
        return self._note_rows("")

    @Property(str, notify=searchChanged)
    def searchQuery(self):
        return self._query

    @searchQuery.setter
    def searchQuery(self, query):
        if query != self._query:
            self._query = query
            self.searchChanged.emit()

    @Property("QVariantList", notify=searchChanged)
    def searchResults(self):
        return self._note_rows(self._query.casefold())

    def _note_rows(self, query):
        out = []
        cache = {}
        for p in self._files():
            version = self._stamp(p)
            if version is None:
                continue
            cached = self._note_cache.get(p)
            if p == self._path or cached is None or cached[0] != version:
                try:
                    text = self._text if p == self._path else p.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                cached = version, text if p == self._path else text[:400], text.casefold()
            if p != self._path:
                cache[p] = cached
            _, text, folded = cached
            title = self._title(text, p.stem)
            if query not in folded and query not in title.casefold():
                continue
            stamp = dt.datetime.fromtimestamp(version[0] / 1e9)
            lines = [NOTE_MARK.sub(lambda m: "✓ " if m.group(3) in ("x", "X") else ("○ " if m.group(3) == " " else ""), ln.strip()) for ln in text.splitlines() if ln.strip()]
            when = stamp.strftime("%H:%M") if stamp.date() == dt.date.today() else stamp.strftime("%b ") + str(stamp.day)
            out.append({"path": str(p), "title": title, "preview": lines[1][:90] if len(lines) > 1 else "No more text", "when": when})
        self._note_cache = cache
        return out

    current = Property(str, lambda self: str(self._path) if self._path else "", notify=changed)
    text = Property(str, lambda self: self._text, notify=textLoaded)
    fileName = Property(str, lambda self: self._path.name if self._path else "", notify=changed)
    saved = Property(bool, lambda self: not self._dirty, notify=changed)
    words = Property(int, lambda self: sum(len(NOTE_MARK.sub("", ln).split()) for ln in self._text.splitlines()), notify=changed)

    @Property(str, notify=changed)
    def checks(self):
        """'2 of 3 done' when the note has things to tick off, otherwise nothing."""
        boxes = [m.group(3) for m in (NOTE_MARK.match(ln) for ln in self._text.splitlines()) if m and m.group(3)]
        return f"{sum(b != ' ' for b in boxes)} of {len(boxes)} done" if boxes else ""

    @Slot(QObject, str, str)
    def style(self, quick_document, accent: str, dim: str) -> None:
        """Called by the editor: draw this note's marks in the theme's colours."""
        old = getattr(self, "_styler", None)
        if old is not None:
            old.setDocument(None)
        if quick_document is None or not hasattr(quick_document, "textDocument"):
            self._styler = None
            return
        self._styler = NoteStyler(quick_document.textDocument(), accent, dim)

    @Slot(str)
    def open(self, path: str) -> None:
        if not self.save():
            # the note in front couldn't be saved: it stays (opening another threw its words away)
            self.failed.emit("This note couldn't be saved, so it stays open: try again, or copy what you need.")
            return
        try:
            self._text = Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError as err:
            self.failed.emit(f"Couldn't open that note: {err.strerror or err}")
            return
        self._path, self._dirty = Path(path), False
        self._seen = self._stamp(self._path)
        self.textLoaded.emit()
        self.changed.emit()

    @staticmethod
    def _stamp(path):
        try:
            st = path.stat()
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def _look_outside(self) -> None:
        folder = self._stamp(self._folder)
        if folder != self._folder_seen:
            if self._folder_seen is not None:
                self.changed.emit()                     # a note came or went
            self._folder_seen = folder
        if self._path is None or self._dirty or self._saver.isActive():
            return
        now = self._stamp(self._path)
        if now == self._seen or now is None:
            return
        self._seen = now
        try:
            text = self._path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        if text != self._text:
            self._text = text
            self.textLoaded.emit()
            self.changed.emit()

    @Slot(str)
    def edit(self, text: str) -> None:
        if text == self._text or self._path is None:
            return
        self._text, self._dirty = text, True
        self._saver.start()
        self.changed.emit()

    @Slot()
    def save(self) -> bool:
        """True when the note is on the disk (nothing to save counts)."""
        if not self._dirty or self._path is None:
            return True
        try:
            import huginn_store
            huginn_store.write_text(self._path, self._text, mode=None, preserve_mode=True, follow_symlink=True)  # whole or not at all, flushed, its permissions kept
            self._dirty = False
            self._seen = self._stamp(self._path)
        except OSError as err:
            self.failed.emit(f"Couldn't save: {err.strerror or err}")
            self.changed.emit()
            return False
        self.changed.emit()
        return True

    @Slot()
    def create(self) -> None:
        if not self.save():
            self.failed.emit("This note couldn't be saved, so it stays open: try again, or copy what you need.")
            return
        try:
            self._folder.mkdir(parents=True, exist_ok=True)
            n, path = 1, self._folder / "Untitled.md"
            while path.exists():
                n += 1
                path = self._folder / f"Untitled {n}.md"
            path.write_text("", encoding="utf-8")
        except OSError as err:
            self.failed.emit(f"Couldn't create a note: {err.strerror or err}")
            return
        self.open(str(path))

    @Slot(str)
    def trash(self, path: str) -> None:
        known = {str(f) for f in self._files()} | ({str(self._extra)} if self._extra else set()) | ({str(self._path)} if self._path else set())
        if path not in known:                     # only a note this window shows (never a folder, or a file of another app)
            return
        open_one = bool(self._path and str(self._path) == path)
        if open_one:
            self._saver.stop()
            self.save()                           # what's typed goes into the trashed note, not into nothing
        try:
            move_to_trash(path)
        except (OSError, subprocess.SubprocessError) as err:
            # it stays open, words and all (they were dropped before the trash was even tried)
            self.failed.emit(f"Couldn't move the note to the trash: {err}")
            if open_one and self._dirty:
                self._saver.start()
            return
        if open_one:
            self._path, self._text, self._dirty = None, "", False
        if self._extra and str(self._extra) == path:
            self._extra = None
        rest = self._files()
        if self._path is None and rest:
            self.open(str(rest[0]))
        self.textLoaded.emit()
        self.changed.emit()
