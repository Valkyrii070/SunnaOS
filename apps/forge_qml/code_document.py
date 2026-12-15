"""Forge: open documents and long lines."""
import os
import re
import shutil
import tempfile
from pathlib import Path
import huginn_code_more as more

from .code_languages import TEXT_LIMIT, UNSAVED, language_of


# ============================================================================================ one open file
class Doc:
    def __init__(self, path: str):
        self.path, self.text, self.saved = path, "", ""
        self.encoding, self.bom, self.crlf, self.mtime = "utf-8", False, False, 0.0
        self.read_only, self.why, self.lang, self.version = False, "", "Text", 1
        self.guard, self.guard_who, self.claiming = "", "", False      # Perforce / Git LFS: to check out or lock before it can be saved
        self.problems, self.marks, self.binary = [], {}, False
        self.wide = b""                                       # a UTF-16 file's byte-order mark
        self.head = None                                      # its text at the last commit (None: not committed, or not asked yet)
        self.stashed = None                                   # the unsaved text last put by in UNSAVED
        self.found = (None, [])                               # what differs from `head`, for the text it was worked out from
        self.qdoc = None                                      # the editor's own document, once it has one: `text` follows it
        self.astral = False                                   # characters past U+FFFF in it (Qt counts those as two)

    @property
    def dirty(self) -> bool:
        return self.text != self.saved

    @property
    def uri(self) -> str:
        return Path(self.path).as_uri()

    def load(self) -> None:
        p = Path(self.path)
        import stat as _stat
        if not _stat.S_ISREG(p.stat().st_mode):               # a pipe, a device, a socket: reading one can wait for ever, or never end
            self.binary, self.why, self.read_only = True, "This isn't an ordinary file, so Forge can't open it.", True
            return
        with open(p, "rb") as f:
            data = f.read(TEXT_LIMIT + 1)                     # (never more than this, whatever the file says its size is)
        if len(data) > TEXT_LIMIT:
            self.binary, self.why, self.read_only = True, "This file is too large to edit here (over 8 MB).", True
            return
        self.wide = data[:2] if data[:2] in (b"\xff\xfe", b"\xfe\xff") and len(data) % 2 == 0 else b""    # UTF-16, as Windows writes it
        if self.wide:
            try:
                text, self.encoding = data[2:].decode("utf-16-le" if self.wide == b"\xff\xfe" else "utf-16-be"), ("utf-16-le" if self.wide == b"\xff\xfe" else "utf-16-be")
            except UnicodeDecodeError:
                self.wide = b""
        if not self.wide and b"\0" in data[:8192]:
            self.binary, self.why, self.read_only = True, "This file isn't text, so Forge can't show it.", True
            return
        self.bom = data.startswith(b"\xef\xbb\xbf")
        if not self.wide:
            try:
                text = data[3 if self.bom else 0:].decode("utf-8")
                self.encoding = "utf-8"
            except UnicodeDecodeError:
                text, self.encoding = data.decode("latin-1"), "latin-1"
        pairs = text.count("\r\n")
        self.crlf = pairs > 0 and pairs >= text.count("\n") - pairs     # the file's own line endings: what most of its lines have
        alone = text.count("\r") - pairs                               # a bare carriage return: the editor shows it as a line end too
        self.mixed = (pairs > 0 and pairs != text.count("\n")) or alone > 0   # (some of each: left as they are until something is changed)
        self.text = self.saved = text.replace("\r\n", "\n").replace("\r", "\n") if (pairs or alone) else text
        # a line of tens of thousands of characters (a minified .json or .js) takes the editor seconds to lay out, and
        # as long again for each key typed in it: such a file is shown with its long lines cut, read-only, until asked
        self.longest = max((len(x) for x in self.text.split("\n")), default=0) if len(self.text) > LONG_LINE else 0
        self.cut = self.longest > LONG_LINE
        self.mtime = p.stat().st_mtime
        self.lang = language_of(self.path, text[:200])
        if not os.access(p, os.W_OK):
            self.read_only, self.why = True, "You don't have permission to change this file."

    def save(self, force: bool = False) -> str:
        target = Path(os.path.realpath(self.path))
        if not force and target.exists() and self.mtime and abs(target.stat().st_mtime - self.mtime) > 0.001:
            return "changed"
        if (self.text == self.saved and getattr(self, "mixed", False) and target.exists()
                and self.mtime and abs(target.stat().st_mtime - self.mtime) <= 0.001):
            return ""                                         # nothing was changed: its mixed line endings stay exactly as they were
        self.mixed = False
        text = self.text.replace("\n", "\r\n") if self.crlf else self.text
        try:
            data = (self.wide or (b"\xef\xbb\xbf" if self.bom else b"")) + text.encode(self.encoding)
        except UnicodeEncodeError:
            self.encoding, self.wide = "utf-8", b""
            data = text.encode("utf-8")
        try:
            import huginn_store
            huginn_store.write_bytes(target, data, mode=None, preserve_mode=True)
        except PermissionError:                               # a file you may change in a folder you may not: written in place
            self._in_place(target, data)
        self.saved = self.text
        try:
            self.mtime = target.stat().st_mtime
        except OSError:
            self.mtime = 0.0
        return ""

    def _in_place(self, target: Path, data: bytes) -> None:
        """Keep a byte-for-byte recovery copy before changing a file in place."""
        import huginn_store

        try:
            file = target.open("r+b", buffering=0)
        except FileNotFoundError as err:
            raise OSError("The file is gone and can't be created in this folder. Save to another location.") from err
        with file as f:
            before = os.fstat(f.fileno())
            old = f.read(TEXT_LIMIT + 1)
            if before.st_size > TEXT_LIMIT or len(old) > TEXT_LIMIT:
                raise OSError("A full backup could not be kept because the file is over 8 MB. Save to another location.")
            if len(old) != before.st_size:
                raise OSError("A full backup could not be kept because the file changed while it was read. Try saving again.")

            def write(contents):
                f.seek(0)
                if f.write(contents) != len(contents):
                    raise OSError("The file write was incomplete.")
                f.truncate()
                os.fsync(f.fileno())

            backup_dir = None
            keep_backup = False
            try:
                try:
                    UNSAVED.mkdir(mode=0o700, parents=True, exist_ok=True)
                    backup_dir = Path(tempfile.mkdtemp(prefix="save-", dir=UNSAVED))
                    backup = backup_dir / target.name
                    huginn_store.write_bytes(backup, old, mode=0o600)
                except OSError as err:
                    raise OSError(f"A full backup could not be kept. Save to another location. ({err})") from err
                if len(old) <= more.HISTORY_MAX:
                    more.history_keep(str(target), old.decode("utf-8", "replace"))
                current = target.stat()
                if (not os.path.samestat(before, current) or current.st_size != before.st_size
                        or current.st_mtime_ns != before.st_mtime_ns or current.st_ctime_ns != before.st_ctime_ns):
                    raise OSError("The file changed while its backup was saved. Review the changes on disk and try again.")

                keep_backup = True
                try:
                    write(data)
                except OSError as err:
                    try:
                        write(old)
                    except OSError as restore:
                        raise OSError(f"Couldn't restore the original file. Recovery copy: {backup} ({restore})") from err
                    raise OSError(f"The original file was restored. Recovery copy: {backup} ({err})") from err
                keep_backup = False
            finally:
                if backup_dir is not None and not keep_backup:
                    shutil.rmtree(backup_dir, ignore_errors=True)


LONG_LINE = 20_000                                          # characters: a line longer than this is shown cut (see Doc.load)
SHOWN_OF_LONG = 4_000                                       # …at this many


def cut_long(text: str) -> str:
    """The text as shown while its long lines are cut: each cut at SHOWN_OF_LONG characters, with how much more there is."""
    return "\n".join(x if len(x) <= LONG_LINE else f"{x[:SHOWN_OF_LONG]}  … {len(x) - SHOWN_OF_LONG:,} more characters on this line"
                     for x in text.split("\n"))


def indent_of(text: str) -> str:
    """The file's own indentation: a tab, or 2 or 4 (or 8) spaces."""
    counts = {}
    for line in text.split("\n", 2000)[:2000]:
        if line.startswith("\t"):
            counts["\t"] = counts.get("\t", 0) + 1
        else:
            m = re.match(r"^( +)\S", line)
            if m:
                n = len(m.group(1))
                for size in (2, 4, 8):
                    if n % size == 0:
                        counts[size] = counts.get(size, 0) + (1 if size == 4 else 0.9 if size == 2 else 0.5)
    if not counts:
        return "    "
    best = max(counts, key=counts.get)
    return "\t" if best == "\t" else " " * best
