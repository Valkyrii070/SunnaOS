"""Forge: open documents and long lines."""
import errno
import os
import re
import shutil
import tempfile
from pathlib import Path
import huginn_code_more as more

from forge_core.document import Document
from forge_core.file_content import LONG_LINE
from .code_languages import TEXT_LIMIT, UNSAVED


class Doc(Document):

    def __init__(self, path: str):
        super().__init__(path)
        self._disk_state = None

    def load(self) -> None:
        self._disk_state = None
        super().load()
        if self.mtime:
            self._record_state(Path(os.path.realpath(self.path)))

    def _record_state(self, target: Path) -> None:
        import huginn_store
        try:
            st = os.lstat(target)
        except OSError:
            self.mtime = 0.0
            self._disk_state = None
            return
        self.mtime = st.st_mtime
        self._disk_state = huginn_store.FileState.from_stat(st)

    def _changed_on_disk(self, target: Path) -> bool:
        import huginn_store
        if self.mtime < 0:                                    # recovery marked it diverged from what was stashed
            return True
        if self._disk_state is not None:
            try:
                st = os.lstat(target)
            except FileNotFoundError:
                return self._disk_state != huginn_store.MISSING
            except OSError:
                return False                                  # let the write path report the real I/O error
            if not self._disk_state.matches(st):
                return True
            return bool(self.mtime) and abs(st.st_mtime - self.mtime) > 0.001
        return bool(self.mtime and target.exists() and abs(target.stat().st_mtime - self.mtime) > 0.001)

    def save(self, force: bool = False) -> str:
        import huginn_store
        target = Path(os.path.realpath(self.path))
        if not force and self._changed_on_disk(target):
            return "changed"
        if (not force and self.text == self.saved and getattr(self, "mixed", False)
                and target.exists() and self.mtime and abs(target.stat().st_mtime - self.mtime) <= 0.001):
            self.saved_version = self.version
            return ""                                         # nothing was changed: its mixed line endings stay exactly as they were
        source, version = self.text, self.version
        text = source.replace("\n", "\r\n") if self.crlf else source
        encoding, wide = self.encoding, self.wide
        try:
            data = (wide or (b"\xef\xbb\xbf" if self.bom else b"")) + text.encode(encoding)
        except UnicodeEncodeError:
            encoding, wide = "utf-8", b""
            data = text.encode("utf-8")
        # Pass the state from load/last save so write_bytes re-checks immediately before the
        # rename, closing the gap between the early check above and replacing the file.
        expect = None if force else self._disk_state
        try:
            huginn_store.write_bytes(target, data, mode=None, preserve_mode=True, expect=expect)
        except huginn_store.ChangedOnDisk:
            return "changed"
        except PermissionError:                               # a file you may change in a folder you may not: written in place
            try:
                self._in_place(target, data, expect=expect)
            except huginn_store.ChangedOnDisk:
                return "changed"
        self.mixed = False
        self.encoding, self.wide = encoding, wide
        self.saved, self.saved_version = source, version
        self._record_state(target)
        return ""

    def _in_place(self, target: Path, data: bytes, *, expect=None) -> None:
        """Keep a byte-for-byte recovery copy before changing a file in place."""
        import huginn_store

        try:
            file = target.open("r+b", buffering=0)
        except FileNotFoundError as err:
            raise OSError("The file is gone and can't be created in this folder. Save to another location.") from err
        with file as f:
            before = os.fstat(f.fileno())
            if expect is not None and not expect.matches(before):
                # Re-check against what Forge loaded, not just what _in_place opened, so a write
                # between Doc.save's check and target.open() is not silently overwritten.
                raise huginn_store.ChangedOnDisk(errno.EAGAIN, "file changed on disk before save", str(target))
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
                try:
                    current = target.stat()
                except FileNotFoundError:
                    if expect is not None:
                        raise huginn_store.ChangedOnDisk(errno.EAGAIN, "file disappeared before save", str(target)) from None
                    raise OSError("The file disappeared while its backup was saved. Save to another location.") from None
                if (not os.path.samestat(before, current) or current.st_size != before.st_size
                        or current.st_mtime_ns != before.st_mtime_ns or current.st_ctime_ns != before.st_ctime_ns):
                    if expect is not None:
                        raise huginn_store.ChangedOnDisk(errno.EAGAIN, "file changed on disk before save", str(target))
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
