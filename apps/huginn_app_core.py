"""What the apps in huginn_app.py share, with no Qt: the kinds of files, how sizes and places are said, names that
aren't taken, the Trash, and handing things to Mail.

Background programs import this on its own, so it needs only Python's standard library. It never imports huginn_app.
"""
import datetime as dt
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote, unquote

HERE = Path(__file__).resolve().parent
DATA_HOME = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "huginn"
AUDIO = {".mp3", ".flac", ".ogg", ".opus", ".m4a", ".wav", ".aac", ".iamf"}   # (.iamf: Eclipsa Audio's bare stream)
VIDEO = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v"}
IMAGES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp"}
DOCS = {".pdf", ".txt", ".md", ".odt", ".docx", ".ods", ".xlsx", ".odp", ".pptx", ".csv"}


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return ""


def said_place(path) -> str:
    """A folder as people say it: "your Pictures folder", "Pictures › Screenshots", not /home/name/Pictures/Screenshots."""
    path, home = Path(path), Path.home()
    try:
        rel = path.relative_to(home)
    except ValueError:
        return " › ".join(path.parts[1:]) or "/"
    if not rel.parts:
        return "your Home folder"
    if len(rel.parts) == 1:
        return f"your {rel.parts[0]} folder"
    return " › ".join(rel.parts)


def file_kind(path: Path) -> str:
    if path.is_dir():
        return "folder"
    ext = path.suffix.lower()
    return ("image" if ext in IMAGES else "music" if ext in AUDIO else "video" if ext in VIDEO
            else "doc" if ext in DOCS else "file")


# ------------------------------------------------------------------------------------------------ Trash
# The freedesktop.org Trash layout, so Files' Trash view, Restore and any other file manager all agree.
def trash_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "Trash"


def mount_of(path: Path) -> Path:
    """The top folder of the drive this path is on."""
    path = Path(os.path.abspath(path))
    while path.parent != path and not os.path.ismount(path):
        path = path.parent
    return path


def same_drive(path, folder) -> bool:
    """Whether `path` can be moved into `folder` without being copied. A file answers for the folder it's in: on the live
    system (overlayfs) a file has another st_dev than the folders around it, though they are on one drive."""
    info = os.lstat(path)
    if not stat.S_ISDIR(info.st_mode):
        info = os.stat(Path(path).parent)
    return info.st_dev == os.stat(folder).st_dev


def _uid() -> int:
    return os.getuid() if hasattr(os, "getuid") else 0


def fsync_file(path: Path, expected_size: int = None) -> None:
    """Force a file's data and metadata to disk; optionally verify its size. Ignores only unsupported-fsync errnos."""
    import errno
    fd = os.open(str(path), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        if expected_size is not None and os.fstat(fd).st_size != expected_size:
            raise OSError(errno.EIO, "copied file size mismatch", str(path))
        try:
            os.fsync(fd)
        except OSError as err:
            if err.errno not in (errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS):
                raise
    finally:
        os.close(fd)


def fsync_dir(folder: Path) -> None:
    """Force a folder's entries to disk. Ignores filesystems without directory fsync; raises real I/O errors."""
    import errno
    ignore = (errno.EINVAL, errno.EBADF, errno.EROFS, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS, errno.EPERM, errno.EACCES)
    try:
        fd = os.open(str(folder), os.O_RDONLY)
    except OSError as err:
        if err.errno in ignore:
            return
        raise
    try:
        os.fsync(fd)
    except OSError as err:
        if err.errno not in ignore:
            raise
    finally:
        os.close(fd)


def copy_stat(src: Path, dst: Path) -> None:
    """Copy permissions and timestamps from `src` to `dst`, keeping timestamps even on drives without Unix permissions."""
    import errno
    try:
        shutil.copystat(src, dst, follow_symlinks=True)
    except OSError as err:
        if err.errno not in (errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS, errno.EACCES):
            raise
        try:
            st = os.stat(src)
            os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns))
        except OSError:
            pass


def move_to_trash(path: str) -> None:
    """Move a file or folder to the trash (never deletes outright). Raises OSError."""
    import errno
    import secrets
    src = Path(os.path.abspath(path))
    if not os.path.lexists(src):
        raise FileNotFoundError(2, "It is no longer there", str(src))

    def _durable_cross_copy(s: Path, dst: Path) -> None:
        part = dst.parent / f".{dst.name}.{secrets.token_hex(4)}.huginn-part"
        pending, pending_bytes, dirs = [], 0, set()

        def flush_pending() -> None:
            nonlocal pending_bytes
            for p, sz in pending:
                fsync_file(p, sz)
            pending.clear()
            pending_bytes = 0

        def copy_node(a: Path, b: Path) -> None:
            nonlocal pending_bytes
            if a.is_symlink():
                os.symlink(os.readlink(a), b)
                dirs.add(b.parent)
            elif a.is_dir():
                b.mkdir()
                dirs.add(b.parent)
                dirs.add(b)
                for child in sorted(os.listdir(a)):
                    copy_node(a / child, b / child)
                flush_pending()
                try:
                    shutil.copystat(a, b)
                except OSError:
                    pass
                dirs.add(b)
            elif a.is_file():
                written = 0
                with open(a, "rb") as fin, open(b, "xb") as fout:
                    while True:
                        chunk = fin.read(1024 * 1024)
                        if not chunk:
                            break
                        fout.write(chunk)
                        written += len(chunk)
                copy_stat(a, b)
                pending.append((b, written))
                pending_bytes += written
                dirs.add(b.parent)
                if len(pending) >= 64 or pending_bytes >= 16 * 1024 * 1024:
                    flush_pending()
            else:
                raise OSError(errno.EINVAL, "it isn't a file that can be moved", str(a))

        try:
            copy_node(s, part)
            flush_pending()
            for d in sorted(dirs, key=lambda p: -len(p.parts)):
                fsync_dir(d)
            os.rename(part, dst)
            fsync_dir(dst.parent)
        except BaseException:
            if os.path.lexists(part):
                try:
                    _rm(part)
                except OSError:
                    pass
            raise

    home = trash_home()
    (home / "files").mkdir(parents=True, exist_ok=True)
    (home / "info").mkdir(parents=True, exist_ok=True)
    bin_dir, top = home, None
    if not same_drive(src, home):                          # on another drive: use that drive's own trash, so nothing is copied
        try:
            top = mount_of(src.parent)
            bin_dir = top / f".Trash-{_uid()}"
            (bin_dir / "files").mkdir(parents=True, exist_ok=True, mode=0o700)
            (bin_dir / "info").mkdir(parents=True, exist_ok=True, mode=0o700)
        except OSError:
            bin_dir, top = home, None
    n = 1
    while True:
        stem, suffix = split_name(src.name)
        name = src.name if n == 1 else f"{stem} {n}{suffix}"
        note = bin_dir / "info" / f"{name}.trashinfo"
        if not os.path.lexists(bin_dir / "files" / name):
            try:
                fd = os.open(note, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                break
            except FileExistsError:
                pass
        n += 1
    where = str(src) if top is None else os.path.relpath(src, top)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            fd = -1
            out.write(f"[Trash Info]\nPath={quote(where)}\nDeletionDate={dt.datetime.now().strftime('%Y-%m-%dT%H:%M:%S')}\n")
            out.flush()
            try:
                os.fsync(out.fileno())
            except OSError as err:
                if err.errno not in (errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS):
                    raise
        fsync_dir(bin_dir / "info")
    except BaseException:
        if fd >= 0:
            os.close(fd)
        note.unlink(missing_ok=True)
        raise
    dst = bin_dir / "files" / name
    copied = False
    try:
        try:
            os.rename(src, dst)
        except OSError as err:
            if err.errno != errno.EXDEV:
                raise
            _durable_cross_copy(src, dst)
            copied = True
    except BaseException:
        note.unlink(missing_ok=True)
        raise
    if copied:
        # The full copy and its .trashinfo note are safely in Trash: keep the note even if removing the original fails.
        try:
            _rm(src)
        except OSError as err:
            raise OSError(
                err.errno,
                f"copied to the Trash, but the original couldn't be fully deleted ({err.strerror or err})",
                str(src),
            ) from err


def trash_bins() -> list:
    """Every trash this user has: [(folder, top of its drive or None for the home one)]."""
    bins, seen = [(trash_home(), None)], set()
    try:
        with open("/proc/self/mounts", encoding="utf-8", errors="replace") as mounts:
            tops = [line.split()[1].replace("\\040", " ") for line in mounts if len(line.split()) > 1]
    except OSError:
        tops = []
    for top in tops:
        # every drive move_to_trash can put a trash on (a second disk at /data, a separate /home, /tmp…): the trash
        # listed only /media, /run/media and /mnt, so things trashed elsewhere were gone from view, for good
        if top not in seen and not top.startswith(("/proc", "/sys", "/dev", "/run/user/")):
            seen.add(top)
            spot = Path(top) / f".Trash-{_uid()}"
            try:
                if spot.is_dir() and spot != trash_home():
                    bins.append((spot, Path(top)))
            except OSError:
                continue
    return bins


def trash_items() -> list:
    """What is in the trash: [{item, note, name, origin, when}], newest first."""
    rows = []
    for bin_dir, top in trash_bins():
        try:
            names = os.listdir(bin_dir / "files")
        except OSError:
            continue
        for name in names:
            item, note = bin_dir / "files" / name, bin_dir / "info" / f"{name}.trashinfo"
            origin, when = "", 0.0
            try:
                for line in note.read_text(encoding="utf-8", errors="replace").splitlines():
                    if line.startswith("Path="):
                        origin = unquote(line[5:].strip())
                        if origin and not os.path.isabs(origin):
                            origin = str((top or Path.home()) / origin)
                    elif line.startswith("DeletionDate="):
                        try:
                            when = dt.datetime.strptime(line[13:].strip()[:19], "%Y-%m-%dT%H:%M:%S").timestamp()
                        except ValueError:
                            pass
            except OSError:
                pass
            if not when:
                try:
                    when = os.lstat(item).st_mtime
                except OSError:
                    continue
            rows.append({"item": item, "note": note, "name": Path(origin).name if origin else name, "origin": origin, "when": when})
    return sorted(rows, key=lambda r: -r["when"])


def _rm(path) -> None:
    """Delete for good: a file, a link, or a whole folder (links inside are not followed)."""
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    else:
        os.unlink(path)


DOUBLE_ENDINGS = (".tar.gz", ".tar.xz", ".tar.bz2", ".tar.zst", ".tar.lz", ".tar.lzma")


def split_name(name: str) -> tuple:
    """(stem, ending), with endings like .tar.gz kept whole ("archive.tar.gz" → "archive", ".tar.gz": its second copy
    is "archive 2.tar.gz", not "archive.tar 2.gz")."""
    low = name.lower()
    for end in DOUBLE_ENDINGS:
        if low.endswith(end) and len(name) > len(end):
            return name[:-len(end)], name[-len(end):]
    if name.startswith(".") and name.count(".") == 1:
        return name, ""
    return Path(name).stem, Path(name).suffix


def without_place(path: str) -> str:
    """A picture with its location (EXIF GPS) as a copy without it, in a private temporary folder; the picture itself
    when it has none or can't be read. The original is never changed."""
    try:
        from PIL import Image
        with Image.open(path) as img:
            exif = img.getexif()
            if 0x8825 not in exif:
                return path
            del exif[0x8825]
            folder = Path(tempfile.mkdtemp(prefix="huginn-send-"))
            out = folder / Path(path).name
            kw = {"exif": exif.tobytes()}
            if img.format == "JPEG":
                kw.update(quality=95, subsampling="keep" if img.mode == "RGB" else 0)
            img.save(out, format=img.format, **kw)
            return str(out)
    except Exception:                                     # noqa: BLE001  (sent as it is rather than not at all)
        return path


def free_name(folder: Path, name: str, tag: str = "") -> Path:
    """A name not taken in `folder`: "a.txt" → "a copy.txt" → "a copy 2.txt" (or "a 2.txt" with no tag). A folder (a real
    one: not a link to one) has no ending."""
    here = folder / name
    stem, suffix = (name, "") if here.is_dir() and not here.is_symlink() else split_name(name)
    n = 1
    while True:
        extra = (tag if n == 1 else f"{tag} {n}") if tag else ("" if n == 1 else f" {n}")
        target = folder / f"{stem}{extra}{suffix}"
        if not os.path.lexists(target):
            return target
        n += 1


def natural(text: str) -> list:
    """Sort key that puts "File 2" before "File 10"."""
    return [(0, int(part), "") if part.isdigit() else (1, 0, part) for part in re.split(r"(\d+)", text.lower()) if part]


def send_by_mail(paths=(), subject: str = "", body: str = "", event: dict = None) -> None:
    """Start a message in Mail (or hand it to the Mail that's open) with these files attached. Nothing is sent from here."""
    from urllib.parse import quote
    parts = ["attach=" + quote(str(p), safe="") for p in paths if os.path.isfile(str(p))]
    if subject:
        parts.append("subject=" + quote(subject[:200], safe=""))
    if body:
        parts.append("body=" + quote(body[:60_000], safe=""))
    if event:
        parts.append("x-huginn-event=" + quote(json.dumps(event), safe=""))
    subprocess.Popen([sys.executable, str(HERE / "huginn_app.py"), "mail", "mailto:?" + "&".join(parts)], start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
