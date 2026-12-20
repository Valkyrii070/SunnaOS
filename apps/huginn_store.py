"""What the everyday apps share for keeping their own state (calendar.json, money.json and the like) on disk.

Two rules, each learned the hard way:
  - A file is written whole or not at all, and the app hears when it wasn't: through a temporary file of its own
    beside it, flushed to the disk before it takes the name, the folder flushed after (each app did some of this,
    and some swallowed the error and carried on as if saved).
  - A file that's there but can't be read is never taken for an empty one: it was read as "nothing yet", and the
    next save made the loss permanent. It's moved aside (name.damaged-<time>), and the app says so.

And where several programs change one file (the settings, the calendar): the file is read, changed and written under one
lock, so nobody writes back what they read before someone else's change. update_json does it at once; a window, which
must never wait for a lock, hands its changes to a Later.
"""
import contextlib
import copy
import errno
import hashlib
import json
import os
import stat
import tempfile
import threading
import time
from pathlib import Path
from typing import NamedTuple


class Damaged(Exception):
    """The file was there but couldn't be read; `kept` is where it was moved to (or "" if it couldn't be)."""

    def __init__(self, path: Path, kept: str):
        super().__init__(f"{path.name} couldn't be read" + (f"; it was kept as {Path(kept).name}" if kept else ""))
        self.kept = kept


class ChangedOnDisk(OSError):
    """The target file changed, appeared or disappeared on disk before this save replaced it."""


class FileState(NamedTuple):
    """A target file's last known disk state, passed as `expect` to write_bytes.

    Capture an existing file with `file_state(path)`, or use `MISSING` when the target must not exist yet.
    """
    mtime_ns: int | None
    size: int | None
    ino: int | None
    dev: int | None = None

    @classmethod
    def from_stat(cls, st: os.stat_result) -> "FileState":
        return cls(st.st_mtime_ns, st.st_size, st.st_ino, st.st_dev)

    def matches(self, st: os.stat_result) -> bool:
        if self == MISSING:
            return False
        if st.st_mtime_ns != self.mtime_ns or st.st_size != self.size or st.st_ino != self.ino:
            return False
        return self.dev is None or st.st_dev == self.dev


MISSING = FileState(None, None, None, None)


def file_state(path, *, follow_symlink: bool = False) -> FileState:
    """Return the disk state of `path` for `write_bytes(..., expect=...)`, or `MISSING` if it does not exist."""
    try:
        st = os.stat(path) if follow_symlink else os.lstat(path)
    except FileNotFoundError:
        return MISSING
    return FileState.from_stat(st)


def _check_expected(path: Path, expect: FileState) -> None:
    """Confirm `path` still matches `expect` immediately before `os.replace` swaps the temp file in."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        if expect == MISSING:
            return
        raise ChangedOnDisk(errno.EAGAIN, "file disappeared before save", str(path)) from None
    if expect == MISSING:
        raise ChangedOnDisk(errno.EEXIST, "file appeared before save", str(path))
    if not expect.matches(st):
        raise ChangedOnDisk(errno.EAGAIN, "file changed on disk before save", str(path))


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


def write_bytes(path, data: bytes, mode=0o600, *, preserve_mode: bool = False, follow_symlink: bool = False,
                expect: FileState | None = None) -> None:
    """Write `data` (bytes) whole or not at all; raises TypeError for non-bytes or OSError on I/O failure.

    Uses a unique temporary file beside `path` (mkstemp: O_CREAT|O_EXCL, never following a symlink at the temp name),
    applies permissions before writing, flushes and fsyncs the file, swaps it into place with os.replace, and fsyncs
    the parent folder. On any failure, removes the temporary file and leaves `path` untouched.

    - mode=<int> (default 0o600): fchmod the temp file to `mode` before writing.
    - mode=None: use the process umask (0o666 & ~umask), matching ordinary file creation.
    - preserve_mode=True: keep an existing destination's permission bits; fall back to `mode` (or umask if None).
    - follow_symlink=True: resolve `path` with os.path.realpath() so saving through a symlink writes its target.
    - expect=<FileState>: re-check target state right before os.replace; raise ChangedOnDisk and leave target untouched on mismatch.
    """
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError(f"write_bytes requires bytes, not {type(data).__name__} (use write_text for str)")
    if expect is not None and not isinstance(expect, FileState):
        raise TypeError(f"write_bytes expect must be FileState or None, not {type(expect).__name__}")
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
            _set_mode(fd, target_mode)
            with os.fdopen(fd, "wb") as f:
                fd = -1
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
        finally:
            if fd >= 0:
                os.close(fd)
        if expect is not None:
            # Re-check after writing and fsyncing the temp file so the check moves from before
            # encoding to the last possible moment. POSIX has no compare-and-swap rename, so a
            # tiny gap still remains between this lstat and os.replace.
            _check_expected(path, expect)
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


def _set_mode(fd: int, mode: int) -> None:
    """fchmod, except where the place has no permissions to set (a network share): the save goes on without. The
    temporary file starts out private (0600), so this never leaves a file more open than was asked for."""
    try:
        os.fchmod(fd, mode)
    except OSError as err:
        if err.errno not in (errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS):
            raise


def _fsync_dir(folder: Path) -> None:
    try:
        d = os.open(str(folder), os.O_RDONLY)
        try:
            os.fsync(d)
        finally:
            os.close(d)
    except OSError:
        pass


def _target_mode(path: Path, mode, preserve_mode: bool, follow_symlink: bool) -> int:
    target_mode = None
    if preserve_mode:
        try:
            st = os.stat(path) if follow_symlink else os.lstat(path)
            if stat.S_ISREG(st.st_mode):
                target_mode = stat.S_IMODE(st.st_mode)
        except OSError:
            target_mode = None
    if target_mode is None:
        target_mode = (0o666 & ~_umask()) if mode is None else mode
    return target_mode


def commit_file(part, target, *, mode=None, preserve_mode: bool = False, follow_symlink: bool = False) -> None:
    """Put an already-written temporary file `part` into place as `target`: apply permissions, fsync the file,
    swap it over `target` with os.replace, and fsync the parent folder.

    Used when an external tool or asynchronous job (such as a QProcess export) must choose and write its own
    temporary file before handing it over, so `staged_write()` cannot wrap the whole write. On any failure,
    `part` is removed and `target` stays untouched.
    """
    part = Path(part)
    dst = Path(os.path.realpath(target)) if follow_symlink else Path(target)
    target_mode = _target_mode(dst, mode, preserve_mode, follow_symlink)
    try:
        sfd = os.open(str(part), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            _set_mode(sfd, target_mode)
            os.fsync(sfd)
        finally:
            os.close(sfd)
        os.replace(part, dst)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    _fsync_dir(dst.parent)


@contextlib.contextmanager
def staged_write(path, mode=0o600, *, preserve_mode: bool = False, follow_symlink: bool = False, suffix: str = ".saving"):
    """Context manager for streaming safe saves (zip files, large pictures, Qt/PIL writers) without holding the whole
    file in memory.

    Yields a unique temporary Path beside `path` (mkstemp: O_CREAT|O_EXCL, mode 0o600). On clean exit, applies
    permissions, fsyncs the temporary file, swaps it into place with os.replace, and fsyncs the parent folder.
    On any failure, removes the temporary file and leaves `path` untouched.
    """
    target = Path(os.path.realpath(path)) if follow_symlink else Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_str = tempfile.mkstemp(dir=str(target.parent), prefix=f".{target.name}.", suffix=suffix)
    os.close(fd)
    tmp = Path(tmp_str)
    try:
        yield tmp
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    commit_file(tmp, target, mode=mode, preserve_mode=preserve_mode)


def _verify_copy(path: str, expected_size: int, expected_sha256: str, chunk_size: int = 1024 * 1024) -> None:
    """Read back a written file from disk and verify its size and SHA-256 match the source."""
    vfd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        st = os.fstat(vfd)
        if not stat.S_ISREG(st.st_mode) or st.st_size != expected_size:
            raise OSError(errno.EIO, f"copied file size mismatch (expected {expected_size}, got {st.st_size})", path)
        h = hashlib.sha256()
        got = 0
        with os.fdopen(vfd, "rb") as vf:
            vfd = -1
            while True:
                chunk = vf.read(chunk_size)
                if not chunk:
                    break
                h.update(chunk)
                got += len(chunk)
        if got != expected_size or h.hexdigest() != expected_sha256:
            raise OSError(errno.EIO, "copied file failed integrity check", path)
    finally:
        if vfd >= 0:
            os.close(vfd)


def _source_unchanged(src: Path, src_fd: int, st_before: os.stat_result, copied: int) -> None:
    st_fd = os.fstat(src_fd)
    st_path = os.stat(src)
    if (
        copied != st_before.st_size
        or st_fd.st_size != st_before.st_size
        or st_fd.st_mtime_ns != st_before.st_mtime_ns
        or st_fd.st_ctime_ns != st_before.st_ctime_ns
        or (st_path.st_dev, st_path.st_ino) != (st_before.st_dev, st_before.st_ino)
        or st_path.st_size != st_before.st_size
        or st_path.st_mtime_ns != st_before.st_mtime_ns
        or st_path.st_ctime_ns != st_before.st_ctime_ns
    ):
        raise OSError(errno.EAGAIN, "source file changed while copying", str(src))


def copy_file(src, dst, *, mode=None, preserve_mode: bool = False, preserve_times: bool = False,
              verify: bool = True, overwrite: bool = True, follow_symlink: bool = False,
              chunk_size: int = 1024 * 1024) -> tuple:
    """Copy `src` to `dst` safely in chunks: unique temp file beside `dst`, flush + fsync, check that `src` did not
    change and (when `verify=True`) read back the copy to verify size and SHA-256, then put into place and fsync the
    parent folder. Returns `(size, sha256_hex)`.

    When `overwrite=False`, refuses to replace any existing entry at `dst` (raises FileExistsError). Uses atomic
    os.link + unlink where supported, and on filesystems without hard links creates `dst` exclusively with
    O_CREAT|O_EXCL so an existing file can never be overwritten.
    """
    src = Path(src)
    target = Path(os.path.realpath(dst)) if follow_symlink else Path(dst)
    if not overwrite and os.path.lexists(target):
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), str(target))
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(src, "rb") as sf:
        st_before = os.fstat(sf.fileno())
        if not stat.S_ISREG(st_before.st_mode):
            raise OSError(errno.EINVAL, "source is not a regular file", str(src))
        target_mode = stat.S_IMODE(st_before.st_mode) if preserve_mode else ((0o666 & ~_umask()) if mode is None else mode)
        fd, tmp_str = tempfile.mkstemp(dir=str(target.parent), prefix=f".{target.name}.", suffix=".saving")
        tmp = Path(tmp_str)
        try:
            src_hash = hashlib.sha256()
            copied = 0
            try:
                with os.fdopen(fd, "wb") as tf:
                    fd = -1
                    while True:
                        chunk = sf.read(chunk_size)
                        if not chunk:
                            break
                        tf.write(chunk)
                        src_hash.update(chunk)
                        copied += len(chunk)
                    tf.flush()
                    os.fsync(tf.fileno())
            finally:
                if fd >= 0:
                    os.close(fd)
            _source_unchanged(src, sf.fileno(), st_before, copied)
            digest = src_hash.hexdigest()
            if verify:
                _verify_copy(tmp_str, copied, digest, chunk_size)
                _source_unchanged(src, sf.fileno(), st_before, copied)
            mfd = os.open(tmp_str, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
            try:
                _set_mode(mfd, target_mode)
                if preserve_times:
                    with contextlib.suppress(OSError):          # (the copy is what matters, not its date)
                        os.utime(tmp_str, ns=(st_before.st_atime_ns, st_before.st_mtime_ns))
                os.fsync(mfd)
            finally:
                os.close(mfd)
            if overwrite:
                os.replace(tmp_str, target)
                _fsync_dir(target.parent)
            else:
                try:
                    os.link(tmp_str, target)
                except FileExistsError:
                    raise
                except OSError as err:
                    if err.errno not in (errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS,
                                         errno.EXDEV, errno.EMLINK, errno.EACCES):
                        raise
                    if not (target_mode & 0o400):
                        os.chmod(tmp_str, 0o600)
                    out_flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
                    out_fd = os.open(str(target), out_flags, 0o600)
                    try:
                        with os.fdopen(out_fd, "wb") as df, open(tmp_str, "rb") as vf:
                            out_fd = -1
                            while True:
                                buf = vf.read(chunk_size)
                                if not buf:
                                    break
                                df.write(buf)
                            df.flush()
                            os.fsync(df.fileno())
                        if verify:
                            _verify_copy(str(target), copied, digest, chunk_size)
                        try:
                            os.chmod(target, target_mode)
                        except OSError:
                            pass
                        if preserve_times:
                            try:
                                os.utime(target, ns=(st_before.st_atime_ns, st_before.st_mtime_ns))
                            except OSError:
                                pass
                        _fsync_dir(target.parent)
                    except BaseException:
                        if out_fd >= 0:
                            os.close(out_fd)
                        target.unlink(missing_ok=True)
                        raise
                    tmp.unlink(missing_ok=True)
                else:
                    tmp.unlink(missing_ok=True)
                    _fsync_dir(target.parent)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    return copied, digest


# ------------------------------------------------------------------------------------- one file, several programs
class Busy(OSError):
    """Another program has held the file's lock for longer than this one would wait."""


@contextlib.contextmanager
def locked(path, wait: float = None):
    """One change to `path` at a time, across programs and threads: hold this round the whole read, change and write
    (never round anything slow: the network, a question to someone). The lock is a file of its own beside it,
    <name>.lock, which stays: `path` itself is replaced at each save. Waits for as long as it takes, or `wait` seconds
    and then raises Busy. Not to be taken again for the same file by whoever holds it: that would wait for itself.

    Where there's no locking (some network shares, a place that can't be written to) the change goes ahead without: the
    save itself says if it can't be made."""
    path = Path(path)
    fd = -1
    try:
        import fcntl
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path.with_name(path.name + ".lock"), os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    except (ImportError, OSError):
        fcntl = None
    try:
        until = None if wait is None else time.monotonic() + wait
        while fcntl is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | (0 if until is None else fcntl.LOCK_NB))
                break
            except BlockingIOError:
                if time.monotonic() >= until:
                    raise Busy(errno.EAGAIN, "another program is still changing it", str(path)) from None
                time.sleep(0.01)
            except OSError:                                        # (no locks here)
                break
        yield
    finally:
        if fd >= 0:
            os.close(fd)                                           # (which lets go of it)


def replace_directory(dest, staged=None, *, wait: float = 0) -> None:
    """Install a complete staged directory, or restore a previous interrupted install.

    A rollback directory means the install never committed. Its rename to a discard name marks the commit.
    Staging is private to the calling installer and must be on the same filesystem as the destination.
    """
    import shutil
    import uuid

    dest = Path(dest)
    if dest.name in ("", ".", ".."):
        raise ValueError("A tool must be installed into its own folder.")
    backup = dest.with_name(f".{dest.name}.rollback-tool")
    discard_prefix = f".{dest.name}.discard-tool-"
    if staged is None and not os.path.lexists(backup):
        return
    lock = dest.with_name(f".{dest.name}.install")

    def check(path):
        if path.is_symlink() or (path.exists() and not path.is_dir()):
            raise OSError(f"Something that isn't a tool folder is at {path}.")

    def discard(path):
        path.rename(dest.with_name(discard_prefix + uuid.uuid4().hex))

    def restore():
        check(backup)
        if backup.is_dir():
            check(dest)
            if dest.exists():
                discard(dest)
            backup.rename(dest)
            _fsync_dir(dest.parent)

    if staged is not None:
        staged = Path(staged)
        check(staged)
        if not staged.is_dir():
            raise FileNotFoundError(f"The staged tool folder is missing at {staged}.")
        for root, _, files in os.walk(staged, topdown=False):
            for name in files:
                path = Path(root) / name
                if not stat.S_ISREG(path.lstat().st_mode):
                    continue
                with path.open("rb") as file:
                    try:
                        os.fsync(file.fileno())
                    except OSError as err:
                        if err.errno not in (errno.EINVAL, errno.ENOTSUP, errno.ENOSYS):
                            raise
            _fsync_dir(Path(root))

    with locked(lock, wait=wait):
        restore()
        if staged is None:
            return
        check(dest)
        if dest.exists():
            dest.rename(backup)
            _fsync_dir(dest.parent)
        try:
            staged.rename(dest)
            _fsync_dir(dest.parent)
            if backup.exists():
                discard(backup)
                _fsync_dir(dest.parent)
        except OSError:
            restore()
            raise
    try:
        for old in dest.parent.iterdir():
            token = old.name.removeprefix(discard_prefix)
            if old.name.startswith(discard_prefix) and len(token) == 32 and all(ch in "0123456789abcdef" for ch in token):
                if not old.is_symlink() and old.is_dir():
                    shutil.rmtree(old, ignore_errors=True)
    except OSError:
        pass                                                      # cleanup can wait for the next install


def _same(a, b) -> bool:
    """The same JSON (Python alone would call 1 and true the same)."""
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def update_json(path, change, default=None, *, kind=dict, wait: float = None, damaged=None, after=None, **how):
    """Change a JSON file several programs keep: read it, `change(data)`, write it, all under its lock, so what another
    program saved meanwhile stays. `change` alters the data in place, or returns what should be there instead. Nothing
    is written when that comes to the same. Returns the data as it is now.

    default    what to start from when there's no file yet ({} or [] if not given), or what makes it
    damaged    a file that can't be read is kept aside (read_json), and Damaged is raised; or, given this, the change
               goes on from what damaged(error) returns: what the program still knows, never just "nothing"
    after      called at the end, still under the lock: for a second file that must agree with this one
    wait, how  as for locked(), and as for write_json()

    Raises OSError (Busy among them) when it couldn't be done; the file is then as it was."""
    with locked(path, wait):
        there = True
        try:
            data = read_json(path, kind=kind)
            if data is None:
                there, data = False, _first(default, kind)
        except Damaged as err:
            if damaged is None:
                raise
            there, data = False, copy.deepcopy(damaged(err))
        before = copy.deepcopy(data)
        data = _changed(data, change)
        if not _same(before, data) or (not there and data):
            write_json(path, data, **how)
        if after is not None:
            after()
        return data


def _first(default, kind):
    return copy.deepcopy(default() if callable(default) else default) if default is not None else kind()


def _changed(data, change):
    new = change(data)
    return data if new is None else new


class Later:
    """Changes to a JSON file from a program with a window: each is made by update_json, on a thread of its own, so the
    window never waits for a lock or the disk. Until a change is in the file, read() shows it as if it were.

    A change may be made more than once (to what's read here, then to the file), so it must come to the same the second
    time: set a value, add a name that isn't there; never "one more". The thread isn't a daemon: closing the program
    waits for its last changes, though not for a lock nobody lets go of.

    One that couldn't be written (a full disk) is kept, and tried again with the next; `failed(error)` is told, on
    that thread."""
    WAIT = 5.0                                                     # seconds for the lock, each time it's tried

    def __init__(self, path, *, failed=None, default=None, kind=dict, **how):
        self._path, self._failed, self._how = Path(path), failed, how
        self._default, self._kind = default, kind
        self._waiting, self._running, self._guard = [], False, threading.Condition()
        self._writing = None                                       # (the changes last written, and what came of them)

    def change(self, change) -> None:
        with self._guard:
            self._waiting.append(change)
        self.again()

    def again(self) -> None:
        """Try what's still waiting (after a failure: the disk may have room by now)."""
        with self._guard:
            if self._running or not self._waiting:
                return
            self._running = True
        try:
            threading.Thread(target=self._work, name=f"saving {self._path.name}").start()
        except RuntimeError:                                       # (the program is already closing: no more threads)
            self._work()

    def read(self):
        """The file as it will be: with the changes still on their way. Raises what reading it raises, except that a
        damaged file is left where it is (ValueError): it may be someone's editor, half way through saving."""
        with self._guard:
            waiting = list(self._waiting)                          # (before the file: one written in between is in both)
        try:
            data = self._get()
        except FileNotFoundError:
            data = _first(self._default, self._kind)
        with self._guard:
            writing = self._writing
        if waiting and writing is not None and waiting[:len(writing[0])] == writing[0] and _same(data, writing[1]):
            waiting = waiting[len(writing[0]):]                    # (the file has just been written: those are in it)
        for change in waiting:
            data = _changed(data, change)
        return data

    # (what a file that isn't JSON does its own way)
    def _get(self):
        data = json.loads(self._path.read_bytes().decode("utf-8"))
        if not isinstance(data, self._kind):
            raise ValueError("not what this app keeps")
        return data

    def _put(self, change) -> None:
        update_json(self._path, change, self._default, kind=self._kind, wait=self.WAIT, **self._how)

    def settle(self, wait: float = 10.0) -> bool:
        """Wait for the changes to be in the file (tests, and whatever is about to read it). False if they aren't."""
        with self._guard:
            self._guard.wait_for(lambda: not self._running, wait)
            return not self._waiting

    def _work(self) -> None:
        while True:
            with self._guard:
                waiting = list(self._waiting)
                if not waiting:
                    self._running = False
                    self._guard.notify_all()
                    return

            def every(data, waiting=waiting):
                for change in waiting:
                    data = _changed(data, change)
                with self._guard:
                    self._writing = waiting, copy.deepcopy(data)
                return data
            try:
                self._put(every)
            except Busy as err:
                if threading.main_thread().is_alive():
                    continue                                       # (its turn will come)
                self._stop(err)
                return
            except Exception as err:                               # noqa: BLE001  (a full disk, a damaged file: kept for the next time)
                self._stop(err)
                return
            with self._guard:
                del self._waiting[:len(waiting)]

    def _stop(self, err) -> None:
        with self._guard:
            self._running = False
            self._guard.notify_all()
        if self._failed is not None:
            self._failed(err)


# ------------------------------------------------------------------- lists of things, changed in two places at once
def row_changes(before: list, after: list, key) -> list:
    """What was done to a list of things (events, people), as [(as it was or None, as it is or None)], told apart by
    `key(thing)`."""
    was, now = {key(r): r for r in before}, {key(r): r for r in after}
    return [(was.get(k), r) for k, r in now.items() if k not in was or not _same(was[k], r)] + [(r, None) for k, r in was.items() if k not in now]


def merge_fields(old: dict, mine: dict, theirs: dict, join=None):
    """One thing changed in two places, field by field: each side's changes, or None when both changed the same field
    to something different (unless `join(field, old, mine, theirs)` has an answer)."""
    out = dict(theirs)
    for field in {**old, **mine}:
        was, here, there = old.get(field), mine.get(field), theirs.get(field)
        if _same(here, was) or _same(here, there):
            continue
        if not _same(there, was):
            here = join(field, was, here, there) if join is not None else None
            if here is None:
                return None
        if here is None:
            out.pop(field, None)
        else:
            out[field] = here
    return out


def lay_over(rows: list, changes: list, *, key, copy_of, join=None) -> list:
    """The list as someone else left it (`rows`), with what was done here (row_changes) on top. A thing changed in both
    places gets both changes; where they can't both be had, theirs stays and `copy_of(mine)` is added beside it (always
    the same copy, for the same thing). One removed here but changed there meanwhile stays; one changed here but removed
    there comes back (`copy_of(mine, True)` says as what)."""
    rows = list(rows)
    at = {key(r): n for n, r in enumerate(rows) if isinstance(r, dict)}

    def add(row) -> None:
        if key(row) not in at:
            at[key(row)] = len(rows)
            rows.append(row)
    for old, new in changes:
        n = at.get(key(old if new is None else new))
        there = None if n is None else rows[n]
        if new is None:
            if there is not None and _same(there, old):
                rows[n] = None
                del at[key(old)]
        elif there is None:
            add(new if old is None else copy_of(new, True))
        elif not _same(there, new):
            both = new if old is not None and _same(there, old) else merge_fields(old or {}, new, there, join)
            if both is None:
                add(copy_of(new))
            else:
                rows[n] = both
    return [r for r in rows if r is not None]


def set_aside(path) -> str:
    """Move a file that can't be read out of the way, as read_json does: where to, or "" if it couldn't be."""
    path = Path(path)
    kept = path.with_name(f"{path.name}.damaged-{time.strftime('%Y%m%d-%H%M%S')}")
    try:
        os.replace(path, kept)
    except OSError:
        return ""
    return str(kept)


def lost_since(path, when: float) -> bool:
    """Whether the file is gone, or was damaged and kept aside (read_json) after this moment: things that aren't in it
    then were lost, not removed by anyone."""
    path = Path(path)
    if not path.exists():
        return True
    for kept in path.parent.glob(path.name + ".damaged-*"):
        with contextlib.suppress(OSError):
            if kept.stat().st_ctime >= when:                       # (renaming a file sets that)
                return True
    return False


# ----------------------------------------------------------------------------------------------------- databases
DB_WAIT = 5.0                                                      # seconds for someone else's change to a database to finish


def open_db(path, *, create: bool = True, **how):
    """An SQLite database as every app opens it: changes go to a log beside it (WAL), so someone reading never stops
    someone writing; what does clash waits up to DB_WAIT seconds rather than failing at once; and the file, with its -wal
    and -shm, is readable only by you (SQLite makes those two like the file itself). An older version opens it as it is.

    create=False: for a second look at one that's already open (sqlite3.OperationalError when it isn't there)."""
    import sqlite3
    path = Path(path)
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(FileExistsError):
            os.close(os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600))
    # (by name, never through a descriptor of our own: closing one drops every lock this program has on the file)
    for name in (path, path.with_name(path.name + "-wal"), path.with_name(path.name + "-shm")):
        with contextlib.suppress(OSError):
            if os.stat(name).st_mode & 0o077:
                os.chmod(name, 0o600)
    db = sqlite3.connect(f"{path.resolve().as_uri()}?mode={'rwc' if create else 'rw'}", uri=True, timeout=DB_WAIT, **how)
    try:
        try:
            db.execute("PRAGMA journal_mode = WAL").fetchall()     # (kept in the file; where it can't be had, the old way stays)
        except sqlite3.OperationalError as err:                    # (someone has it open the old way: the next opening does it)
            if "locked" not in str(err):
                raise
        db.execute("PRAGMA synchronous = NORMAL").fetchall()
    except BaseException:
        db.close()
        raise
    return db
