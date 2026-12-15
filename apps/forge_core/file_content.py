"""The same decoding and read-only checks for Replace All and open files."""
import os
from pathlib import Path

from .languages import TEXT_LIMIT, language_of

LONG_LINE = 20_000                                          # characters: a line longer than this is shown cut (see Doc.load)


class FileContent:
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
