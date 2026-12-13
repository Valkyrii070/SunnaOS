"""A picture or a sound that belongs to one app, edited in another: "Edit in Easel", "Edit in Tempo".

    self._handoff = huginn_handoff.Handoff(self, room, home, keep_in, look, least)
    self._handoff.arrive()                                  # a project has been opened: its edits are followed again
    self._handoff.begin(item, "easel", path, name)          # `item` is the app's own name for it, such as "m3"
    came(item, path, info, family)                          # a new version, checked; info is what look(path) gave

The original is never written to. The other app gets a working copy in a folder of its own, is started on it like any
document, and saves there as it always does. Each time it has saved, the new version is checked, copied into `keep_in`
under a name of its own, and `came` says so. There is no talking between the two apps: the file is looked at once a second
while an edit goes on. Both save by putting a new file in the old one's place, so it's the file's stamp that is compared,
which a watch on the file itself would lose.

  - Pictures go as Easel's own kind (.easel), as that is the only one Easel saves without asking, and it has the layers. The
    finished picture is drawn from it here, by Easel's own code. The layers are kept beside each version, under the same
    name, so editing that version again has them, also one that Undo went back to.
  - Sounds go as WAV, whatever they were: Tempo can always save that, and nothing is lost by saving it many times.

Which edits are going on is kept in the project's own folder (LIST), not in the project: Undo doesn't touch it, a renamed
project takes it along, and a duplicate doesn't get it. So an app that was closed finds what was saved meanwhile.

What comes back is treated as a stranger's. It must be an ordinary file of this person's, not a link, of a sensible size and
still for a moment; it's copied, and only the copy is read. If anything is wrong with it, the last good version stays.
"""
import errno
import json
import os
import re
import secrets
import shutil
import stat
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import NamedTuple

from PySide6.QtCore import QObject, QTimer, Signal

import huginn_dropin
import huginn_store

LIST = "edits.json"                                               # in the project's folder
LOOK_EVERY = 1000                                                 # ms; a file that's the same at two looks running is finished
CRASHED_KEPT = 7 * 86400                                          # seconds an edit waits whose app went away without saying how
LEFT_BEHIND = 30 * 86400                                          # a working copy no open project knows, not saved to for this long, goes
MOST_EDITS = 50
MOST_FAMILY = 500
MOST_VERSIONS = 9999                                              # of one name in one folder
MOST_CLASHES = 20                                                 # names another program took just before, until it's given up
MOST_WAV_PIECES = 10_000                                          # before the sound itself; a real one has a handful
# a WAV is read as that and nothing else: ffmpeg would follow a playlist under that name to other files, or the web
WAV = ("-protocol_whitelist", "file", "-f", "wav")
Refused = huginn_dropin.Refused


class App(NamedTuple):
    title: str
    ending: str                                                   # of the working copy
    most: int                                                     # bytes it may have when it comes back


APPS = {"easel": App("Easel", ".easel", 1 << 30), "tempo": App("Tempo", ".wav", 4 << 30)}


class Edit:
    """One picture or sound being edited elsewhere."""

    def __init__(self, ident: str, item: str, app: str, name: str, family: list, seen=None, pid: int = 0, born: str = ""):
        self.ident, self.item, self.app, self.name = ident, item, app, name
        self.family = family                                      # the file it began from and every version since: what the item may show now
        self.seen = seen                                          # the stamp of the last version taken, or of the copy handed over
        self.pid, self.born = pid, born
        self.process = None                                       # when it was started from here
        self.last = self.refused = None                           # the stamp at the last look; one that wasn't taken
        self.busy = False                                         # a thread is at work on it
        self.waiting = False                                      # its app is gone, but something may still come

    def kept(self) -> dict:
        return {"id": self.ident, "item": self.item, "app": self.app, "name": self.name, "family": self.family, "seen": self.seen, "pid": self.pid, "born": self.born}


class Handoff(QObject):
    # the item, its new file, what look() said of it, and the files it may have had before. An item with any other file now is
    # not the one that was edited: an app may give a name again, after Undo for one
    came = Signal(str, str, object, list)
    said = Signal(str, bool)                                      # words for the person, and whether it's a problem
    changed = Signal()                                            # an edit began or ended
    _back = Signal(object)                                        # from a thread to the window's own

    def __init__(self, parent, room: Path, home, keep_in: Path, look=lambda path: None, least=lambda item: 0.0, start=None):
        """`room`: where working copies are kept, the app's own. `home()`: the open project's folder. `keep_in`: where new
        versions go. `look(path)`: what the app wants to know of a new file, asked on a thread. `least(item)`: how many seconds
        a sound that comes back should have; it's made up with silence, so nothing that plays after it moves. `start(words)`:
        starts a program (tests give their own)."""
        super().__init__(parent)
        self._room, self._home, self._keep_in = Path(room), home, Path(keep_in)
        self._look, self._least, self._start = look, least, start or _start
        self._edits: list[Edit] = []
        self._turn = 0                                            # one more each time another project is open
        self._back.connect(lambda fn: fn())
        self._timer = QTimer(self, interval=LOOK_EVERY)
        self._timer.timeout.connect(self.look_now)

    # ------------------------------------------------------------ for the app
    def editing(self, item: str, path: str) -> str:
        """The app an item, whose file is `path` now, is open in ("Easel"), or ""."""
        edit = self._edit_of(item, path)
        return APPS[edit.app].title if edit and not edit.waiting else ""

    def _edit_of(self, item: str, path: str):
        return next((e for e in self._edits if e.item == item and str(path) in e.family), None)

    def begin(self, item: str, app: str, path: str, name: str, before=()) -> None:
        """Open a working copy of what's at `path` in `app`. `before`: the files the item had before this one, which Undo may
        bring back while it's open there."""
        kind = APPS[app]
        if self.editing(item, path):
            self.said.emit(f"“{name}” is already open in {kind.title}.", False)
            return
        old = self._edit_of(item, path)
        if old and not old.busy and old.app == app and _stamp(self._file(old)):      # its app crashed, or it couldn't be taken: on from there
            self._open(old)
            return
        if len(self._edits) >= MOST_EDITS:
            self.said.emit("Too many are being edited already. Close some of them first.", True)
            return
        edit = Edit(secrets.token_hex(6), item, app, _plain(name) + kind.ending, [*before, str(path)][-MOST_FAMILY:])
        edit.busy = True
        self._edits.append(edit)
        self.changed.emit()

        def copied(problem) -> None:
            edit.busy = False
            if problem is None:
                edit.seen = _stamp(self._file(edit))
                self._open(edit)
            else:
                self.said.emit(f"“{name}” couldn't be opened in {kind.title}: {_why(problem)}", True)
                self._end(edit)
        self._on_thread(lambda: _hand_over(app, str(path), self._file(edit)), copied, lambda _result: self._throw_away(edit))

    def arrive(self) -> None:
        """A project has been opened: what was being edited for it is followed again."""
        self.leave()
        for kept in _read_list(self._home()):
            edit = Edit(**kept)
            file = self._file(edit)
            if not _private(file.parent) or _stamp(file) is None:
                continue
            edit.waiting = not self._runs(edit)
            if edit.waiting and _stamp(file) == edit.seen and time.time() - file.parent.stat().st_mtime > CRASHED_KEPT:
                self._throw_away(edit)
                continue
            self._edits.append(edit)
        _clear_out(self._room, {e.ident for e in self._edits})
        self._keep()

    def leave(self) -> None:
        """The project is closing: nothing more comes for it now. The other apps go on."""
        self._turn += 1
        self._edits = []
        self._timer.stop()

    # ------------------------------------------------------------ the other app
    def _open(self, edit: Edit) -> None:
        try:
            edit.process = self._start([sys.executable, str(Path(__file__).with_name("huginn_app.py")), edit.app, str(self._file(edit))])
        except OSError as err:
            self.said.emit(f"{APPS[edit.app].title} couldn't be started: {_why(err)}", True)
            self._end(edit)
            return
        edit.pid, edit.born, edit.waiting = edit.process.pid, _born(edit.process.pid), False
        self._keep()

    def _runs(self, edit: Edit) -> bool:
        if edit.process is not None:
            return edit.process.poll() is None
        return bool(edit.born) and _born(edit.pid) == edit.born

    def look_now(self) -> None:
        """Look at every edit once: whether a new version is there, and whether its app still runs."""
        for edit in list(self._edits):
            if edit.busy:
                continue
            runs, now = self._runs(edit), _stamp(self._file(edit))      # (in this order: what it saved as it closed is seen)
            if now is not None and now not in (edit.seen, edit.refused):
                if now == edit.last:
                    self._take(edit, now)
                edit.last = now
            elif not runs and not edit.waiting:
                closed = edit.process is not None and edit.process.poll() == 0
                if now is None or (closed and edit.refused is None):
                    self._end(edit)
                else:                                             # it crashed, or its last version couldn't be taken: the copy is kept
                    edit.waiting = True
                    self.changed.emit()

    def _take(self, edit: Edit, stamp: list) -> None:
        edit.busy = True
        least = self._least(edit.item)

        def work():
            path = _bring_back(edit.app, self._file(edit), stamp, self._keep_in, least)
            try:
                return path, self._look(path)
            except BaseException:
                _forget(path)
                raise

        def done(result) -> None:
            edit.busy = False
            if isinstance(result, Exception):
                edit.refused = stamp
                self.said.emit(f"What was saved in {APPS[edit.app].title} couldn't be brought in, so “{Path(edit.name).stem}” stays as it was: {_why(result)}", True)
                return
            edit.seen, edit.refused = stamp, None
            edit.family = [*edit.family, result[0]][-MOST_FAMILY:]
            self._keep()
            self.came.emit(edit.item, *result, list(edit.family))
        # (the project was closed meanwhile: this one is let go of, and taken when it's opened again)
        self._on_thread(work, done, lambda result: None if isinstance(result, Exception) else _forget(result[0]))

    # ------------------------------------------------------------ keeping track
    def _file(self, edit: Edit) -> Path:
        return self._room / edit.ident / edit.name

    def _keep(self) -> None:
        """The edits going on, written down in the project's folder."""
        if self._edits and not self._timer.isActive():
            self._timer.start()
        elif not self._edits:
            self._timer.stop()
        where = Path(self._home()) / LIST
        try:
            if self._edits:
                huginn_store.write_json(where, {"edits": [e.kept() for e in self._edits if e.seen]})
            else:
                where.unlink(missing_ok=True)
        except OSError as err:                                    # (it goes on while the app is open)
            print("edits going on couldn't be kept:", err, file=sys.stderr)
        self.changed.emit()

    def _end(self, edit: Edit) -> None:
        self._edits = [e for e in self._edits if e is not edit]
        self._throw_away(edit)
        self._keep()

    def _throw_away(self, edit: Edit) -> None:
        folder = self._room / edit.ident
        if _private(folder):
            shutil.rmtree(folder, ignore_errors=True)

    def _on_thread(self, work, done, too_late=None) -> None:
        """`done` gets what `work` returned, or the exception; not once another project is open: then it's `too_late`
        that gets it."""
        turn = self._turn

        def back(result) -> None:
            if turn == self._turn:
                done(result)
            elif too_late:
                too_late(result)

        def run() -> None:
            try:
                result = work()
            except Exception as err:                              # noqa: BLE001  (whatever a damaged file does, it's said)
                result = err
            try:
                self._back.emit(lambda: back(result))
            except RuntimeError:                                  # (the app has closed meanwhile)
                if too_late:
                    too_late(result)
        threading.Thread(target=run, name="handoff", daemon=True).start()


# ---------------------------------------------------------------- files
def _hand_over(app: str, path: str, file: Path) -> None:
    """Make the working copy of what's at `path`, in a folder only this person can look into."""
    file.parent.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    file.parent.mkdir(mode=0o700)
    if app == "tempo":
        if path.lower().endswith((".wav", ".wave")):
            huginn_store.copy_file(path, file, mode=0o600)
        else:
            _ffmpeg("-protocol_whitelist", "file", "-i", path, "-map", "0:a:0", "-c:a", "pcm_s24le", "-rf64", "auto", to=file)
        return
    layers = Path(path).with_suffix(".easel")
    if path.lower().endswith(".png") and _EDITED.search(Path(path).stem) and layers.is_file():      # (a version made here)
        huginn_store.copy_file(layers, file, mode=0o600)
        return
    import huginn_easel
    huginn_dropin.read_picture(path)                              # (said now when it's too big to come back, not after an hour's work)
    huginn_easel.open_any(path).save_easel(str(file))


def _bring_back(app: str, file: Path, stamp: list, keep_in: Path, least: float) -> str:
    """Check what was saved in `file`, and put it in `keep_in`. Returns where the new picture or sound is."""
    taken = file.parent / f"taken{APPS[app].ending}"
    made = file.parent / ("made.png" if app == "easel" else "made.wav")
    try:
        _fetch(file, stamp, taken, APPS[app].most)
        if app == "tempo":
            _check_sound(taken, made, least)
            return _put_away(Path(file.name).stem, {".wav": made if made.exists() else taken}, keep_in)
        import huginn_easel
        picture = huginn_easel.open_any(str(taken))
        if getattr(picture, "damaged", None):
            raise Refused("part of the picture is damaged.")
        if picture.w * picture.h > huginn_dropin.MOST_PIXELS:
            raise Refused(f"it's {picture.w:,} × {picture.h:,} pixels: up to {huginn_dropin.MOST_PIXELS // 1_000_000} megapixels can be used.")
        picture.export(str(made))
        huginn_dropin.read_picture(str(made))                     # (the same door as a picture that is dropped)
        return _put_away(Path(file.name).stem, {".png": made, ".easel": taken}, keep_in)
    finally:
        taken.unlink(missing_ok=True)
        made.unlink(missing_ok=True)


def _fetch(file: Path, stamp: list, to: Path, most: int) -> None:
    """Copy a file that another program may change or swap at any moment. It's opened once, not through a link, and what is
    open is what's checked and copied."""
    try:
        opened = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError as err:
        if err.errno == errno.ELOOP:
            raise Refused("it's only a link to another file.") from None
        raise
    with open(opened, "rb") as source:
        st = os.fstat(source.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
            raise Refused("it isn't an ordinary file of yours.")
        if st.st_size > most:
            raise Refused(f"it's too big: up to {most >> 30} GB can be used.")
        if st.st_size == 0:
            raise Refused("it's empty.")
        with open(os.open(to, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600), "wb") as copy:
            shutil.copyfileobj(source, copy, 1 << 20)
        if _as_stamp(os.fstat(source.fileno())) != stamp or to.stat().st_size != st.st_size:
            raise Refused("it was changed while it was read. Save it once more.")


def _check_sound(file: Path, made: Path, least: float) -> None:
    """Make sure a WAV can be read to its end. One shorter than `least` seconds gets a longer copy, `made`."""
    if _wav_cut_short(file):
        raise Refused("the sound is damaged: part of it is missing, or it isn't a WAV.")
    _ffmpeg(*WAV, "-i", str(file), "-map", "0:a:0", "-f", "null", to="-")
    asked = subprocess.run(["ffprobe", "-v", "error", *WAV, "-show_entries", "stream=codec_name:format=duration", "-of", "json", str(file)],
                           capture_output=True, timeout=60)
    try:
        answer = json.loads(asked.stdout)
        length, codec = float(answer["format"]["duration"]), str(answer["streams"][0]["codec_name"])
    except (ValueError, KeyError, IndexError, TypeError):
        raise Refused("the sound is damaged.") from None
    if length <= 0:
        raise Refused("there's no sound in it.")
    if length < least - 0.01:
        _ffmpeg(*WAV, "-i", str(file), "-map", "0:a:0", "-af", f"apad=whole_dur={least:.4f}", "-c:a", codec if codec.startswith("pcm_") else "pcm_s24le",
                "-rf64", "auto", to=made)


def _wav_cut_short(file: Path) -> bool:
    """Whether a WAV has less sound in it than it says, or isn't one. ffmpeg reads those without a word."""
    size = file.stat().st_size
    with open(file, "rb") as f:
        head = f.read(12)
        if head[:4] not in (b"RIFF", b"RF64") or head[8:] != b"WAVE":
            return True
        for _piece in range(MOST_WAV_PIECES):                     # (gigabytes of empty ones would take many minutes)
            if len(part := f.read(8)) < 8:
                break
            length = struct.unpack("<I", part[4:])[0]
            if part[:4] == b"data":
                # (all ones: too long for this number, and written elsewhere in the file)
                return length != 0xFFFFFFFF and f.tell() + length > size
            f.seek(length + length % 2, os.SEEK_CUR)
    return True


def _ffmpeg(*words, to) -> None:
    try:
        ran = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-xerror", "-y", *words, str(to)], capture_output=True, timeout=3600)
    except subprocess.TimeoutExpired:
        raise Refused("it took too long to read.") from None
    if ran.returncode:
        words = ran.stderr.decode(errors="replace")
        if "No space left" in words:
            raise OSError("No space left on device")
        raise Refused("the sound is damaged, or of a kind that can't be read.")


_EDITED = re.compile(r" \(edited( \d+)?\)$")                      # what a version's name ends with


def _put_away(stem: str, files: dict, folder: Path) -> str:
    """Copy files that belong together ({ending: file}) into `folder`, all under one name that is free. Returns the first."""
    try:
        folder.mkdir(parents=True, exist_ok=True)                 # (first: "it exists" below is then about a name in it)
    except (FileExistsError, NotADirectoryError):
        raise Refused(f"“{folder}” isn't a folder. Move what is there away, then save once more.") from None
    clashes = 0
    for n in range(1, MOST_VERSIONS + 1):
        base = folder / (f"{stem} (edited)" if n == 1 else f"{stem} (edited {n})")
        targets = {base.with_name(base.name + ending): file for ending, file in files.items()}
        if any(os.path.lexists(t) for t in targets):
            continue
        done = []
        try:
            for target, file in targets.items():
                huginn_store.copy_file(file, target, overwrite=False)
                done.append(target)
            return str(done[0])
        except BaseException as err:
            for target in done:
                target.unlink(missing_ok=True)
            clashes += 1
            if not isinstance(err, FileExistsError) or clashes == MOST_CLASHES:      # (a name taken this moment: the next one)
                raise
    raise Refused(f"there are {MOST_VERSIONS:,} versions of it in “{folder}” already. Move some of them away, then save once more.")


def _forget(path: str) -> None:
    """Take away a version nobody will use, with its layers."""
    for file in (Path(path), Path(path).with_suffix(".easel")):
        file.unlink(missing_ok=True)


def _plain(name: str) -> str:
    """A name a working copy can have: the item's own, without its ending and what an earlier version added. Short enough to
    have more put after it: a file's name may have 255 bytes."""
    stem = _EDITED.sub("", os.path.splitext(str(name))[0])
    stem = re.sub(r"[\\/:*?\"<>|\x00-\x1f]+", " ", stem).encode("utf-8", "ignore")[:160].decode("utf-8", "ignore")
    return stem.strip().strip(".").strip() or "Untitled"


def _as_stamp(st: os.stat_result) -> list:
    return [st.st_ino, st.st_size, st.st_mtime_ns]                # (a list, as JSON gives it back)


def _stamp(file: Path):
    """What tells one version of a file from the next. None when it isn't there."""
    try:
        return _as_stamp(os.lstat(file))
    except OSError:
        return None


def _private(folder: Path) -> bool:
    try:
        st = os.lstat(folder)
    except OSError:
        return False
    return stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid()


def _clear_out(room: Path, but: set) -> None:
    """Take away working copies left behind: their project was deleted, or never opened again."""
    for folder in room.iterdir() if room.is_dir() else []:
        if folder.name not in but and _private(folder) and time.time() - folder.stat().st_mtime > LEFT_BEHIND:
            shutil.rmtree(folder, ignore_errors=True)


# ---------------------------------------------------------------- the list, and programs
def _read_list(home: Path) -> list:
    """The edits written down in a project's folder, which may come from anyone: only those that make sense. None of them
    says where a file is: that is always in this app's own room."""
    try:
        found = huginn_store.read_json(Path(home) / LIST)
    except (OSError, ValueError, huginn_store.Damaged):
        return []
    rows = found.get("edits") if isinstance(found, dict) else None
    good = []
    for row in rows[:MOST_EDITS] if isinstance(rows, list) else []:
        if not isinstance(row, dict) or row.get("app") not in APPS:
            continue
        ident, item, name, seen = (row.get(k) for k in ("id", "item", "name", "seen"))
        if not (isinstance(ident, str) and re.fullmatch(r"[0-9a-f]{12}", ident) and isinstance(item, str) and len(item) <= 64):
            continue
        if not (isinstance(name, str) and name == _plain(name) + APPS[row["app"]].ending):
            continue
        if not (isinstance(seen, list) and len(seen) == 3 and all(type(n) is int for n in seen)):
            continue
        family = row.get("family")
        if not (isinstance(family, list) and family and all(isinstance(path, str) for path in family)):
            continue
        pid, born = row.get("pid"), row.get("born")
        good.append({"ident": ident, "item": item, "app": row["app"], "name": name, "family": family[-MOST_FAMILY:], "seen": seen,
                     "pid": pid if type(pid) is int and pid > 0 else 0, "born": born if isinstance(born, str) else ""})
    return good


def _start(words: list) -> subprocess.Popen:
    """Start a program that goes on when this one closes."""
    return subprocess.Popen(words, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, start_new_session=True)


def _born(pid: int) -> str:
    """When a running program was started, which tells it from a later one with the same number. "" when it isn't running."""
    try:
        after_name = Path(f"/proc/{int(pid)}/stat").read_text(encoding="utf-8", errors="replace").rpartition(")")[2].split()
    except (OSError, ValueError):
        return ""
    return "" if len(after_name) < 20 or after_name[0] in "ZX" else after_name[19]


def _why(problem: Exception) -> str:
    words = str(getattr(problem, "strerror", None) or problem or type(problem).__name__).strip()
    return words if words.endswith((".", "!", "?")) else words + "."
