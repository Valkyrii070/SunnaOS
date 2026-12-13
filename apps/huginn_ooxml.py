"""What the Word, Excel and PowerPoint readers share: opening a file from another suite without trusting it.

A .docx, .xlsx or .pptx is a zip of XML parts. Each reader asks for parts by name and never writes them out, so a
file can't place anything on the disk; what's guarded here is everything else a crafted file can do to the app that
opens it:
  - a small zip that expands to gigabytes (counted for the archive as a whole, not just per part, and for what's
    actually read: one picture referred to a thousand times counts once, from a cache);
  - a huge number of entries;
  - XML with a DOCTYPE or entities, anywhere in the part and in either UTF-8 or UTF-16 (the old check looked at the
    first 4 KB as UTF-8 bytes only);
  - a part that isn't well-formed, an encrypted (password-protected) file, a damaged zip: each one a plain
    "couldn't open" from the reader (an uncaught ParseError, BadZipFile or RuntimeError used to escape it).
"""
import xml.etree.ElementTree as ET
import zipfile

import huginn_unpack

MOST_ENTRIES = 20000                  # parts in one file
MOST_EXPANDED = 1536 * 1024 * 1024    # all its parts together, expanded (as the zip says)
MOST_READ = 1024 * 1024 * 1024        # what one reading may actually decompress
MOST_RATIO = 400                      # how much one large part may expand (past 4 MB)
FORBIDDEN = tuple(w.encode(enc) for w in ("<!DOCTYPE", "<!ENTITY") for enc in ("utf-8", "utf-16-le", "utf-16-be"))


class Refused(Exception):
    """The file (or a part of it) won't be read; the message says why, in plain words."""


class TooBig(Refused):
    """The file as a whole is refused: it's (or it expands to) more than can be opened safely."""


class SafeZip:
    """A zip read part by part within limits. `kind` is how the file is named to the person ("Word file")."""

    def __init__(self, path, kind: str = "file", most_part: int = 96 * 1024 * 1024):
        self.kind, self.most_part, self.read_bytes, self._cache = kind, most_part, 0, {}
        try:
            self.z = huginn_unpack.open_zip(path)
            infos = self.z.infolist()
        except huginn_unpack.TooBig:
            raise TooBig(f"This {kind} has too many parts to open safely.")
        except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, ValueError, EOFError, NotImplementedError):
            raise Refused(f"This isn't a readable {kind}.")
        if len(infos) > MOST_ENTRIES:
            self.close()
            raise TooBig(f"This {kind} has too many parts to open safely.")
        if any(i.flag_bits & 0x1 for i in infos):
            self.close()
            raise Refused(f"This {kind} is password-protected. Open it in the app it came from and save it without a password.")
        if sum(i.file_size for i in infos) > MOST_EXPANDED:
            self.close()
            raise TooBig(f"This {kind} is too large to open safely.")
        for i in infos:
            if i.file_size > 4 * 1024 * 1024 and i.file_size > MOST_RATIO * max(1, i.compress_size):
                self.close()
                raise TooBig(f"This {kind} is built to expand far beyond its size, so it isn't opened.")
        self.names = set(self.z.namelist())

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self) -> None:
        try:
            self.z.close()
        except Exception:                                     # noqa: BLE001
            pass

    def size(self, name: str) -> int:
        try:
            return self.z.getinfo(name).file_size
        except KeyError:
            return -1

    def bytes(self, name: str, most: int = None, keep: bool = True):
        """A part's bytes (None when it isn't there); read once, then from the cache (`keep`: a picture read for
        turning into something else needn't stay)."""
        if name in self._cache:
            return self._cache[name]
        try:
            info = self.z.getinfo(name)
        except KeyError:
            return None
        if info.file_size > (most or self.most_part):
            raise TooBig(f"Part of this {self.kind} is too large to open safely.")
        if self.read_bytes + info.file_size > MOST_READ:
            raise TooBig(f"This {self.kind} expands to more than can be opened safely.")
        try:
            data = huginn_unpack.unpacked_part(self.z, name, info.file_size)     # (counted: what it claims may not be so)
        except huginn_unpack.TooBig as err:
            raise TooBig(str(err))
        except (zipfile.BadZipFile, OSError, EOFError, RuntimeError, ValueError, NotImplementedError) as err:
            raise Refused(f"This {self.kind} is damaged ({type(err).__name__}).")
        self.read_bytes += len(data)
        if keep:
            self._cache[name] = data
        return data

    def xml(self, name: str):
        """A part as XML (None when it isn't there). Refused: a DOCTYPE or entities anywhere, or not well-formed."""
        data = self.bytes(name)
        if data is None:
            return None
        self._cache.pop(name, None)                           # (the tree is what's kept; the bytes can go)
        return parse(data, self.kind)


def parse(data: bytes, kind: str = "file"):
    if any(f in data for f in FORBIDDEN):
        raise Refused(f"This {kind} contains constructs that aren't allowed in office documents.")
    try:
        return ET.fromstring(data)
    except (ET.ParseError, ValueError, UnicodeError) as err:
        raise Refused(f"Part of this {kind} is damaged ({str(err)[:80]}).")
