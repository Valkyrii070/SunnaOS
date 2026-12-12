"""PDF Reader (apps/qml/Documents.qml): PDFs, and text files when it's asked to edit them. What counts as a text file,
and how code is coloured, is here too.

It never imports huginn_app.
"""
import os
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QStandardPaths, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat

from huginn_app_core import human_size, send_by_mail

HERE = Path(__file__).resolve().parent
# Plain files Documents opens for editing, and what each language's comments, strings and key words look like.
LANGUAGES = {
    "Python": ((".py", ".pyw"), "#", "and as assert async await break class continue def del elif else except finally for from global if import in is lambda nonlocal not or pass raise return try while with yield None True False self"),
    "Shell": ((".sh", ".bash", ".zsh", ".profile", ".bashrc"), "#", "if then else elif fi for while until do done case esac in function return exit export local readonly set unset echo cd source"),
    "JSON": ((".json", ".hsheet", ".hslides"), "", "true false null"),
    "Settings": ((".conf", ".ini", ".cfg", ".toml", ".desktop", ".service", ".list", ".env", ".properties"), "#", "true false yes no on off"),
    "YAML": ((".yml", ".yaml"), "#", "true false null yes no on off"),
    "Markdown": ((".md", ".markdown"), "", ""),
    "JavaScript": ((".js", ".mjs", ".ts", ".qml", ".jsx", ".tsx"), "//", "async await break case catch class const continue default delete do else export extends finally for function if import in instanceof let new of return static super switch this throw try typeof var void while yield true false null undefined property signal readonly required"),
    "C": ((".c", ".h", ".cpp", ".hpp", ".cc", ".rs", ".go", ".java", ".cs"), "//", "auto bool break case char class const continue default do double else enum extern false float for fn func goto if impl import inline int let long match mut namespace new nullptr package private protected pub public return short signed sizeof static struct switch template this true typedef union unsigned use using var virtual void volatile while"),
    "Web": ((".html", ".htm", ".xml", ".svg", ".css"), "", ""),
    "Text": ((".txt", ".text", ".log", ".csv", ".tsv", ".rst", ".tex", ".sql", ".lua", ".rb", ".pl", ".php", ".gitignore", ".diff", ".patch"), "", ""),
}
TEXT_SUFFIXES = {suffix for suffixes, _, _ in LANGUAGES.values() for suffix in suffixes}
TEXT_LIMIT = 4 * 1024 * 1024        # larger than this is not opened for editing


class CodeStyler(QSyntaxHighlighter):
    """Colours comments, quoted text, numbers and a language's key words, one line at a time."""
    WORD = __import__("re").compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+(?:\.\d+)?")

    def __init__(self, document, language: str, colours: dict):
        super().__init__(document)
        _, self.comment, words = LANGUAGES.get(language, ((), "", ""))
        self.words = set(words.split())
        self.fmt = {}
        for name, colour in colours.items():
            f = QTextCharFormat()
            f.setForeground(QColor(colour))
            self.fmt[name] = f
        self.fmt["key"].setFontWeight(QFont.Weight.DemiBold)
        self.markdown = language == "Markdown"

    def highlightBlock(self, text: str) -> None:
        if self.markdown:
            if text.startswith("#"):
                self.setFormat(0, len(text), self.fmt["key"])
            elif text.lstrip().startswith(("- ", "* ", "> ")):
                self.setFormat(0, len(text) - len(text.lstrip()) + 1, self.fmt["key"])
            return
        i, n = 0, len(text)
        while i < n:
            ch = text[i]
            if self.comment and text.startswith(self.comment, i) and (self.comment != "#" or i == 0 or text[i - 1] in " \t;"):
                self.setFormat(i, n - i, self.fmt["comment"])
                return
            if ch in "\"'":
                j = i + 1
                while j < n and text[j] != ch:
                    j += 2 if text[j] == "\\" else 1
                self.setFormat(i, min(j + 1, n) - i, self.fmt["string"])
                i = j + 1
                continue
            found = self.WORD.match(text, i)
            if found:
                word = found.group()
                if word[0].isdigit():
                    self.setFormat(i, len(word), self.fmt["number"])
                elif word in self.words:
                    self.setFormat(i, len(word), self.fmt["key"])
                i = found.end()
                continue
            i += 1


class Documents(QObject):
    """PDF Reader (the "documents" app): it reads PDFs. Plain text opens in Writer and code in Code; a text file given
    to it anyway (Open With) is still opened for editing.
    A text file is saved only when you say so, in the encoding and with the line endings it came with."""
    changed = Signal()
    failed = Signal(str)
    textLoaded = Signal()

    def __init__(self, target: Path = None, demo: bool = False):
        super().__init__()
        self._roots = None                               # (demo: a folder of its own, with a made-up PDF)
        if demo and not target:
            from huginn_office import demo_folder
            from PySide6.QtGui import QPageSize, QPainter, QPdfWriter, QFont
            folder = demo_folder("reader")
            pdf = QPdfWriter(str(folder / "Tromsø guide.pdf"))
            pdf.setPageSize(QPageSize(QPageSize.A5))
            painter = QPainter(pdf)
            painter.setFont(QFont("Inter", 18))
            painter.drawText(400, 900, "Tromsø in winter")
            painter.setFont(QFont("Inter", 10))
            painter.drawText(400, 1500, "The northern lights, the Arctic Cathedral and the fjords.")
            painter.end()
            self._roots = [folder]
        self._current, self._kind = "", ""
        self._text = self._saved = ""
        self._encoding, self._bom, self._crlf, self._mtime, self._read_only, self._why = "utf-8", False, False, 0.0, False, ""
        self._extra = str(target) if target and target.is_file() else ""
        self._scan()
        first = self._extra or next((f["path"] for f in self._files if f["kind"] == "pdf"), "") or (self._files[0]["path"] if self._files else "")
        if first:
            self.open(first)

    def _scan(self) -> None:
        rows = []
        roots = self._roots or [Path(QStandardPaths.writableLocation(w) or "") for w in (QStandardPaths.DocumentsLocation, QStandardPaths.DownloadLocation)]
        for folder in roots:
            if folder.is_dir() and len(rows) <= 500:
                for p in folder.rglob("*"):
                    # (hidden folders inside it are skipped; the folder's own path may pass through one)
                    if p.suffix.lower() == ".pdf" and not any(part.startswith(".") for part in p.relative_to(folder).parts):
                        try:
                            if p.is_file():
                                rows.append((p.stat().st_mtime, p))
                        except OSError:
                            pass
                    if len(rows) > 500:                           # (for both folders: the second used to go on)
                        break
        if self._extra and Path(self._extra) not in [p for _, p in rows]:
            rows.append((time.time(), Path(self._extra)))
        if self._current and Path(self._current) not in [p for _, p in rows]:
            rows.append((time.time(), Path(self._current)))
        rows.sort(reverse=True)
        self._files = [{"path": str(p), "name": p.stem if p.suffix.lower() == ".pdf" else p.name, "kind": "pdf" if p.suffix.lower() == ".pdf" else "text"} for _, p in rows]

    files = Property("QVariantList", lambda self: self._files, notify=changed)
    current = Property(str, lambda self: self._current, notify=changed)
    kind = Property(str, lambda self: self._kind, notify=changed)                 # "pdf", "text", "other" (can't be shown) or ""
    currentUrl = Property(str, lambda self: QUrl.fromLocalFile(self._current).toString() if self._kind == "pdf" else "", notify=changed)
    title = Property(str, lambda self: (Path(self._current).stem if self._kind == "pdf" else Path(self._current).name) if self._current else "PDF Reader", notify=changed)
    text = Property(str, lambda self: self._text, notify=textLoaded)
    edited = Property(bool, lambda self: self._kind == "text" and self._text != self._saved, notify=changed)
    readOnly = Property(bool, lambda self: self._read_only, notify=changed)
    why = Property(str, lambda self: self._why, notify=changed)                   # why it can't be changed or shown
    encoding = Property(str, lambda self: {"utf-8": "UTF-8", "latin-1": "Latin-1"}[self._encoding] + (" with CRLF" if self._crlf else ""), notify=changed)

    @Slot(result=str)
    def plainText(self) -> str:
        """What the open document says, as plain text (a PDF's first 300 pages), for Huginn AI."""
        if self._kind == "text":
            return self._text
        if self._kind != "pdf" or not self._current:
            return ""
        from PySide6.QtPdf import QPdfDocument
        doc = QPdfDocument(None)
        try:
            if doc.load(self._current) != QPdfDocument.Error.None_:
                return ""
            return "\n\n".join(doc.getAllText(page).text() for page in range(min(doc.pageCount(), 300)))
        finally:
            doc.close()

    @Slot()
    def sendByMail(self) -> None:
        if self._current:
            send_by_mail([self._current])

    @Property(str, notify=changed)
    def language(self):
        if self._kind != "text":
            return ""
        name = Path(self._current).name.lower()
        for language, (suffixes, _, _) in LANGUAGES.items():
            if name.endswith(suffixes):
                return language
        first = self._saved.split("\n", 1)[0]
        return "Python" if first.startswith("#!") and "python" in first else "Shell" if first.startswith("#!") else "Text"

    @Slot(str)
    def open(self, path: str) -> None:
        """Open a file. Anything unsaved in the file in front is dropped: the window asks first."""
        source = Path(path)
        self._current, self._text, self._saved, self._read_only, self._why = path, "", "", False, ""
        self._encoding, self._bom, self._crlf = "utf-8", False, False
        try:
            with open(source, "rb") as f:
                head = f.read(8192)
            if head.startswith(b"%PDF") or source.suffix.lower() == ".pdf":
                self._kind = "pdf"
            elif b"\0" in head:
                self._kind, self._why = "other", "This isn't a text file or a PDF, so Documents can't show it."
            elif source.stat().st_size > TEXT_LIMIT:
                self._kind, self._why = "other", f"This file is {human_size(source.stat().st_size)}. Documents opens text files up to {human_size(TEXT_LIMIT)}."
            elif not os.environ.get("HUGINN_DOCUMENTS_EDITS_TEXT"):      # text and code live in Code now
                import sys
                from PySide6.QtCore import QProcess
                QProcess.startDetached(sys.executable, [str(HERE / "huginn_app.py"), "code", str(source)])
                self._kind, self._why = "other", f"“{source.name}” opened in Forge, Sunna's code editor."
            else:
                data = source.read_bytes()
                if b"\0" in data:                                # (past the first 8 KB too: saving would mangle it)
                    raise OSError("This isn't a text file or a PDF, so Documents can't show it.")
                self._bom = data.startswith(b"\xef\xbb\xbf")
                try:
                    text = data[3 if self._bom else 0:].decode("utf-8")
                except UnicodeDecodeError:
                    text, self._encoding = data.decode("latin-1"), "latin-1"      # every byte has a letter, so saving puts the same bytes back
                self._crlf = "\r\n" in text
                self._text = self._saved = text.replace("\r\n", "\n") if self._crlf else text
                self._mtime, self._kind = source.stat().st_mtime, "text"
                if not os.access(source, os.W_OK):
                    self._read_only, self._why = True, "You don't have permission to change this file, so it is read only."
        except OSError as err:
            self._kind, self._why = "other", f"Couldn't open “{source.name}”: {err.strerror or err}"
        if path not in [f["path"] for f in self._files]:
            self._scan()
        self.changed.emit()
        self.textLoaded.emit()

    @Slot(str)
    def edit(self, text: str) -> None:
        was = self.edited
        self._text = text
        if self.edited != was:
            self.changed.emit()

    @Slot(bool, result=str)
    def save(self, force: bool = False) -> str:
        """Returns "" when saved, "changed" when the file was altered by something else since it was opened (ask, then
        call again with force), or "failed" (the reason goes out through `failed`)."""
        if self._kind != "text" or self._read_only:
            return "failed"
        target = Path(os.path.realpath(self._current))            # through a link, to the file itself
        try:
            if not force and target.exists() and abs(target.stat().st_mtime - self._mtime) > 0.001:
                return "changed"
            text = self._text.replace("\n", "\r\n") if self._crlf else self._text
            try:
                data = (b"\xef\xbb\xbf" if self._bom else b"") + text.encode(self._encoding)
            except UnicodeEncodeError:                            # a letter Latin-1 doesn't have was typed: the file becomes UTF-8
                self._encoding = "utf-8"
                data = text.encode("utf-8")
            try:                                                  # write beside it, then swap: a crash can't leave half a file
                import huginn_store
                huginn_store.write_bytes(target, data, mode=None, preserve_mode=True)
            except PermissionError:                               # the folder can't be written but the file can
                # written in place, then, but never left half-written: the file isn't emptied first ("wb" did that,
                # so a full disk left it truncated), and if the write fails the old words go back into the room
                # they already had
                old = target.read_bytes()
                with open(target, "r+b") as f:
                    try:
                        f.write(data)
                        f.truncate(len(data))
                        f.flush()
                        os.fsync(f.fileno())
                    except OSError as err:
                        try:
                            f.seek(0)
                            f.write(old)
                            f.truncate(len(old))
                            f.flush()
                        except OSError:
                            raise OSError(err.errno, f"{err.strerror or err}, and the file may be damaged: check it before closing")
                        raise
            self._saved, self._mtime = self._text, target.stat().st_mtime
        except OSError as err:
            self.failed.emit(f"Couldn't save: {err.strerror or err}")
            return "failed"
        self.changed.emit()
        return ""

    @Slot()
    def revert(self) -> None:
        self.open(self._current)

    @Slot()
    def newText(self) -> None:
        folder = Path(QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or Path.home() / "Documents")
        try:
            folder.mkdir(parents=True, exist_ok=True)
            path, n = folder / "Untitled.txt", 1
            while path.exists():
                n += 1
                path = folder / f"Untitled {n}.txt"
            path.write_text("", encoding="utf-8")
        except OSError as err:
            self.failed.emit(f"Couldn't create a file: {err.strerror or err}")
            return
        self._scan()
        self.open(str(path))

    @Slot(QObject, "QVariantMap")
    def style(self, quick_document, colours) -> None:
        """Called by the editor: colour this file as its language, in the theme's colours."""
        old = getattr(self, "_styler", None)
        if old is not None:
            old.setDocument(None)
        self._styler = CodeStyler(quick_document.textDocument(), self.language, dict(colours)) \
            if self._kind == "text" and quick_document is not None else None
