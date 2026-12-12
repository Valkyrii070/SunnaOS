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
            _set_mode(fd, target_mode)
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
    target_mode = _target_mode(target, mode, preserve_mode, follow_symlink)
    fd, tmp_str = tempfile.mkstemp(dir=str(target.parent), prefix=f".{target.name}.", suffix=suffix)
    os.close(fd)
    tmp = Path(tmp_str)
    try:
        yield tmp
        sfd = os.open(tmp_str, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            _set_mode(sfd, target_mode)
            os.fsync(sfd)
        finally:
            os.close(sfd)
        os.replace(tmp_str, target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    _fsync_dir(target.parent)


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


def _same(a, b) -> bool:
    """The same JSON (Python alone would call 1 and true the same)."""
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def update_json(path, change, default=None, *, kind=dict, wait: float = None, damaged=None, **how):
    """Change a JSON file several programs keep: read it, `change(data)`, write it, all under its lock, so what another
    program saved meanwhile stays. `change` alters the data in place, or returns what should be there instead. Nothing
    is written when that comes to the same. Returns the data as it is now.

    default    what to start from when there's no file yet ({} or [] if not given)
    damaged    a file that can't be read is kept aside (read_json), and Damaged is raised; or, given this, the change
               goes on from what damaged(error) returns: what the program still knows, never just "nothing"
    wait, how  as for locked(), and as for write_json()

    Raises OSError (Busy among them) when it couldn't be done; the file is then as it was."""
    with locked(path, wait):
        there = True
        try:
            data = read_json(path, kind=kind)
            if data is None:
                there, data = False, copy.deepcopy(default) if default is not None else kind()
        except Damaged as err:
            if damaged is None:
                raise
            there, data = False, copy.deepcopy(damaged(err))
        before = copy.deepcopy(data)
        data = _changed(data, change)
        if not _same(before, data) or (not there and data):
            write_json(path, data, **how)
        return data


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

    def __init__(self, path, *, failed=None, **how):
        self._path, self._failed, self._how = Path(path), failed, how
        self._waiting, self._running, self._guard = [], False, threading.Condition()

    def change(self, change) -> None:
        with self._guard:
            self._waiting.append(change)
            if self._running:
                return
            self._running = True
        try:
            threading.Thread(target=self._work, name=f"saving {self._path.name}").start()
        except RuntimeError:                                       # (the program is already closing: no more threads)
            self._work()

    def read(self, default=None, kind=dict):
        """The file as it will be: with the changes still on their way. Raises what reading it raises, except that a
        damaged file is left where it is (ValueError): it may be someone's editor, half way through saving."""
        with self._guard:
            waiting = list(self._waiting)                          # (before the file: one written in between is in both)
        try:
            data = json.loads(self._path.read_bytes().decode("utf-8"))
        except FileNotFoundError:
            data = copy.deepcopy(default) if default is not None else kind()
        if not isinstance(data, kind):
            raise ValueError("not what this app keeps")
        for change in waiting:
            data = _changed(data, change)
        return data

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
                return data
            try:
                update_json(self._path, every, wait=self.WAIT, **self._how)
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
