"""What the everyday apps share for keeping their own state (calendar.json, money.json and the like) on disk.

Two rules, each learned the hard way:
  - A file is written whole or not at all, and the app hears when it wasn't: through a temporary file of its own
    beside it, flushed to the disk before it takes the name, the folder flushed after (each app did some of this,
    and some swallowed the error and carried on as if saved).
  - A file that's there but can't be read is never taken for an empty one: it was read as "nothing yet", and the
    next save made the loss permanent. It's moved aside (name.damaged-<time>), and the app says so.
"""
import json
import os
import stat
import tempfile
import time
from pathlib import Path


class Damaged(Exception):
    """The file was there but couldn't be read; `kept` is where it was moved to (or "" if it couldn't be)."""

    def __init__(self, path: Path, kept: str):
        super().__init__(f"{path.name} couldn't be read" + (f"; it was kept as {Path(kept).name}" if kept else ""))
        self.kept = kept


def read_json(path, default=None, kind=dict):
    """The file's contents (`default` when there is no file yet). Raises Damaged when it's there but unreadable, or not
    a `kind`: it's moved aside first, so the next save can't write over the only copy."""
    path = Path(path)
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return default
    except OSError:
        raise                                                      # (unreadable for now: nothing is moved)
    try:
        data = json.loads(raw.decode("utf-8"))
        if kind is not None and not isinstance(data, kind):
            raise ValueError("not what this app keeps")
        return data
    except (ValueError, UnicodeDecodeError):
        kept = path.with_name(f"{path.name}.damaged-{time.strftime('%Y%m%d-%H%M%S')}")
        try:
            os.replace(path, kept)
        except OSError:
            kept = ""
        raise Damaged(path, str(kept)) from None


def _umask() -> int:
    """Current process umask read without mutating process-wide state (safe with background threads)."""
    try:
        for line in Path("/proc/self/status").read_text(encoding="ascii", errors="replace").splitlines():
            if line.startswith("Umask:"):
                return int(line.split(":", 1)[1].strip(), 8)
    except (OSError, ValueError):
        pass
    return 0o022


def write_bytes(path, data: bytes, mode=0o600, *, preserve_mode: bool = False, follow_symlink: bool = False) -> None:
    """Write `data` (bytes) whole or not at all; raises TypeError for non-bytes or OSError on I/O failure.

    Uses a unique temporary file beside `path` (mkstemp: O_CREAT|O_EXCL, never following a symlink at the temp name),
    applies permissions before writing, flushes and fsyncs the file, swaps it into place with os.replace, and fsyncs
    the parent folder. On any failure, removes the temporary file and leaves `path` untouched.

    - mode=<int> (default 0o600): fchmod the temp file to `mode` before writing.
    - mode=None: use the process umask (0o666 & ~umask), matching ordinary file creation.
    - preserve_mode=True: keep an existing destination's permission bits; fall back to `mode` (or umask if None).
    - follow_symlink=True: resolve `path` with os.path.realpath() so saving through a symlink writes its target.
    """
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError(f"write_bytes requires bytes, not {type(data).__name__} (use write_text for str)")
    path = Path(os.path.realpath(path)) if follow_symlink else Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    target_mode = None
    if preserve_mode:
        try:
            target_mode = stat.S_IMODE(os.stat(path).st_mode)
        except OSError:
            target_mode = None
    if target_mode is None:
        target_mode = (0o666 & ~_umask()) if mode is None else mode
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".saving")
    try:
        try:
            os.fchmod(fd, target_mode)
            with os.fdopen(fd, "wb") as f:
                fd = -1
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
        finally:
            if fd >= 0:
                os.close(fd)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    try:
        d = os.open(str(path.parent), os.O_RDONLY)
        try:
            os.fsync(d)
        finally:
            os.close(d)
    except OSError:
        pass


def write_text(path, text: str, mode=0o600, encoding: str = "utf-8", *, errors: str = "strict",
               preserve_mode: bool = False, follow_symlink: bool = False) -> None:
    """Write `text` (str) whole or not at all; raises TypeError for non-str or OSError on I/O failure."""
    if not isinstance(text, str):
        raise TypeError(f"write_text requires str, not {type(text).__name__} (use write_bytes for bytes)")
    write_bytes(path, text.encode(encoding, errors), mode=mode, preserve_mode=preserve_mode, follow_symlink=follow_symlink)


def write_json(path, data, mode=0o600, indent=None, *, ensure_ascii: bool = False, trailing_newline: bool = False,
               preserve_mode: bool = False, follow_symlink: bool = False, **dumps_kw) -> None:
    """Whole or not at all; raises OSError (the caller says so) when it couldn't be written."""
    text = json.dumps(data, indent=indent, ensure_ascii=ensure_ascii, **dumps_kw)
    if trailing_newline:
        text += "\n"
    write_text(path, text, mode=mode, preserve_mode=preserve_mode, follow_symlink=follow_symlink)
