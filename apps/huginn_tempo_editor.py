"""Tempo's sound editor on screen: one recording at a time, from a file (Open With › Tempo, or Edit a Recording…),
from a region of the song (Edit the Sound…), or recorded new. The sound itself lives in huginn_tempo_edit.

    Editor      what the editor screen asks (Backend.editor): the open recording, where it's looked at, the selection,
                playing and recording, the effects (worked out in the background, kept on this thread), the check,
                labels, recipes and batches
    WaveView    the waveform and the spectrogram, drawn a column of pixels at a time from the sound's summaries (an
                hour of sound draws as fast as a second of it), and its samples as dots when zoomed right in
"""
from __future__ import annotations

import json
import math
import os
import shutil
import tempfile
import threading
import time
import uuid
from collections import deque
from pathlib import Path

import numpy as np
from PySide6.QtCore import Property, QByteArray, QObject, QPointF, QRectF, QSettings, QStandardPaths, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtQuick import QQuickPaintedItem

import huginn_tempo_edit as ed

SR = ed.SR
try:
    from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QAudioSource, QMediaDevices
except ImportError:                                           # no Qt Multimedia: the clock still runs
    QAudioSink = None


def sound_server() -> bool:
    run = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return any(os.path.exists(os.path.join(run, s)) for s in ("pipewire-0", "pulse/native"))


def clock(frames: float, exact: bool = True) -> str:
    """0:12.345 (or 1:02:03.4 past an hour)."""
    s = max(0.0, float(frames) / SR)
    h, rest = divmod(s, 3600)
    m, sec = divmod(rest, 60)
    tail = f"{sec:06.3f}" if exact else f"{sec:04.1f}"
    return f"{int(h)}:{int(m):02d}:{tail}" if h else f"{int(m)}:{tail}"


# ------------------------------------------------------------------------------------------------ playing
class Playback:
    """Sound going out from a source(pos, n) → frames (or None at its end), a block ahead, with where it's up to."""
    BLOCK = 4096

    def __init__(self, owner: QObject):
        self.owner = owner
        self.sink = self.io = None
        self.source = None
        self.pos = 0                    # the next frame of the source to send
        self.end = 0
        self.loop = None                # (a, b) to go round
        self.written = 0
        self.marks = deque()            # (frames written when a block starts, source frame, frames)
        self.clock0 = 0.0
        self.running = False
        self.device = False
        if QAudioSink is not None and sound_server():
            try:
                self.device = not QMediaDevices.defaultAudioOutput().isNull()
            except Exception:                                    # noqa: BLE001
                self.device = False
        self.timer = QTimer(owner, interval=10)
        self.timer.timeout.connect(self._feed)

    def start(self, source, start: int, end: int, loop=None) -> None:
        self.stop()
        self.source, self.pos, self.end, self.loop = source, int(start), int(end), loop
        self.written = 0
        self.marks.clear()
        self.running = True
        if self.device:
            fmt = QAudioFormat()
            fmt.setSampleRate(SR)
            fmt.setChannelCount(2)
            fmt.setSampleFormat(QAudioFormat.SampleFormat.Float)
            self.sink = QAudioSink(QMediaDevices.defaultAudioOutput(), fmt, self.owner)
            self.sink.setBufferSize(self.BLOCK * 8 * 4)
            self.io = self.sink.start()
        self.clock0 = time.monotonic()
        self._feed()
        self.timer.start()

    def stop(self) -> None:
        self.running = False
        self.timer.stop()
        if self.sink is not None:
            self.sink.stop()
            self.sink = self.io = None

    def played(self) -> int:
        if self.sink is not None:
            return max(0, self.written - (self.sink.bufferSize() - self.sink.bytesFree()) // 8)
        return int((time.monotonic() - self.clock0) * SR)

    def where(self) -> int:
        """The source frame being heard now."""
        p = self.played()
        for w0, s0, n in self.marks:
            if w0 <= p < w0 + n:
                return s0 + (p - w0)
        return self.marks[-1][1] + self.marks[-1][2] if self.marks else self.pos

    def finished(self) -> bool:
        return not self.running or (self.pos >= self.end and self.loop is None and self.played() >= self.written)

    def _feed(self) -> None:
        if not self.running:
            return
        room = self.sink.bytesFree() // (self.BLOCK * 8) if self.sink is not None else max(0, (self.played() + self.BLOCK * 3 - self.written) // self.BLOCK)
        for _ in range(int(room)):
            if self.pos >= self.end:
                if self.loop is None:
                    break
                self.pos = self.loop[0]
            n = min(self.BLOCK, self.end - self.pos)
            block = self.source(self.pos, n)
            if block is None or not len(block):
                self.pos = self.end
                break
            if block.shape[1] == 1:
                block = np.repeat(block, 2, axis=1)
            if self.io is not None:
                self.io.write(QByteArray(np.ascontiguousarray(np.clip(block, -1, 1), np.float32).tobytes()))
            self.marks.append((self.written, self.pos, len(block)))
            while len(self.marks) > 64:
                self.marks.popleft()
            self.written += len(block)
            self.pos += len(block)


# ------------------------------------------------------------------------------------------------ the editor
class Editor(QObject):
    changed = Signal()            # the recording, its labels or the state of things
    viewChanged = Signal()
    selChanged = Signal()
    ticked = Signal()             # the playhead, recording, work in the background
    measured = Signal()           # the selection's spectrum and levels
    said = Signal(str, bool)
    finished = Signal(str, str)   # a song's region and the file it is now (back to the song)
    closeFinished = Signal(bool)
    recoveryChanged = Signal()
    _jobDone = Signal(object)
    _autosaveDone = Signal(int, int, str)

    AUTOSAVE_MS = 30_000                       # background recovery copy 30 s after unsaved edits
    AUTOSAVE_DEFER_MS = 5_000                  # retry in 5 s if deferred during playback, recording or another job
    AUTOSAVE_MAX_BYTES = 512 * 1024 * 1024     # cap per recording: 512 MiB (~45 min stereo / ~90 min mono 32-bit float)
    AUTOSAVE_MIN_FREE = 512 * 1024 * 1024      # always leave at least 512 MiB free on the cache filesystem
    AUTOSAVE_MAX_TOTAL = 1024 * 1024 * 1024    # cap across all kept recovery copies in autosave/: 1 GiB
    AUTOSAVE_MAX_COPIES = 3                    # keep at most the 3 newest crashed recovery copies

    def __init__(self, parent: QObject = None, demo: bool = False):
        super().__init__(parent)
        self._demo = demo
        self._doc = None
        self._view = (0.0, float(SR))
        self._sel = (0, 0)
        self._spec = (0.0, 0.0)
        self._anchor = 0
        self._region = ""
        self._clipboard = None
        self._job = None
        self._busy = ""
        self._close_backup = None
        self._autosave_slot = ""
        self._autosave_lock_fd = -1
        self._autosave_gen = 0
        self._autosaved_ver = -1
        self._autosave_busy = False
        self._autosave_overdue = False
        self._autosave_cap_warned = False
        self._pending_recovery = None
        self._recovered_fallback = None
        self._report = {}
        self._last = None             # the last effect run: (id, settings) for Repeat
        self._measure = {}
        self._batch = {"running": False, "results": [], "total": 0, "frac": 0.0}
        self._batch_job = None
        self._check_job = None
        self._check_again = False
        self._preview = None
        self._draw = None
        self._rec = None
        self._mic = None
        self._settings = QSettings("Huginn", "Tempo")
        self._use = str(self._settings.value("editor/use", "podcast"))
        self._recipes = ed.load_recipes()
        self._play = Playback(self)
        self._tick = QTimer(self, interval=33)
        self._tick.timeout.connect(self._on_tick)
        self._jobDone.connect(self._job_finished)
        self._autosaveDone.connect(self._on_autosave_done)
        self._autosave_timer = QTimer(self, singleShot=True, interval=self.AUTOSAVE_MS)
        self._autosave_timer.timeout.connect(self._run_autosave)
        self._check_soon = QTimer(self, singleShot=True, interval=600)
        self._check_soon.timeout.connect(self.check)
        self.changed.connect(self._schedule_autosave)
        if demo:
            self._demo_doc()
        else:
            self._scan_recoveries()

    # ---------------------------------------------------------------- what QML reads
    def _get_open(self):
        return self._doc is not None

    def _get_name(self):
        return self._doc.name if self._doc else ""

    def _get_info(self):
        d = self._doc
        if not d:
            return {}
        i = d.info
        kind = (i.get("kind") or "wav").upper()
        rate = int(i.get("rate", SR))
        return {"seconds": d.length / SR, "length": clock(d.length), "rate": rate, "channels": d.channels, "kind": kind, "bits": int(i.get("bits", 24)),
                "about": f"{kind}  ·  {rate / 1000:g} kHz  ·  {'mono' if d.channels == 1 else 'stereo'}  ·  {clock(d.length, False)}",
                "path": d.path, "folder": str(Path(d.path).parent) if d.path else ""}

    def _get_dirty(self):
        return bool(self._doc and self._doc.dirty)

    def _get_length(self):
        return float(self._doc.length) if self._doc else 0.0

    def _get_version(self):
        return self._doc.version if self._doc else 0

    def _get_channels(self):
        return self._doc.channels if self._doc else 1

    def _get_can_undo(self):
        return bool(self._doc and self._doc.undo) and not self._busy

    def _get_can_redo(self):
        return bool(self._doc and self._doc.redo) and not self._busy

    def _get_undo_name(self):
        return self._doc.undo[-1][0] if self._doc and self._doc.undo else ""

    def _get_redo_name(self):
        return self._doc.redo[-1][0] if self._doc and self._doc.redo else ""

    def _get_labels(self):
        if not self._doc:
            return []
        return [dict(lb, start=clock(lb["a"], False), span=(lb["b"] - lb["a"]) / SR) for lb in self._doc.labels]

    def _get_steps(self):
        return [{"fx": s["fx"], "name": ed.FX[s["fx"]]["name"]} for s in (self._doc.steps if self._doc else [])
                if not ed.FX[s["fx"]].get("make") and s["fx"] != "spectral"]

    def _get_view_start(self):
        return self._view[0]

    def _get_view_end(self):
        return self._view[1]

    def _get_sel_a(self):
        return float(self._sel[0])

    def _get_sel_b(self):
        return float(self._sel[1])

    def _get_spec_low(self):
        return self._spec[0]

    def _get_spec_high(self):
        return self._spec[1]

    def _get_sel_info(self):
        a, b = self._sel
        if b <= a:
            return {"has": False, "text": f"Cursor at {clock(a)}", "start": clock(a), "end": clock(a), "length": "0.000"}
        spec = f"  ·  {self._spec[0]:.0f}–{self._spec[1]:.0f} Hz" if self._spec[1] > 0 else ""
        return {"has": True, "text": f"{clock(a)} – {clock(b)}  ·  {(b - a) / SR:.3f} s{spec}", "start": clock(a), "end": clock(b),
                "length": f"{(b - a) / SR:.3f}"}

    def _get_playhead(self):
        if self._play.running:
            return float(self._play.where()) if not self._preview else float(self._preview[0] + self._play.where())
        return float(self._sel[0])

    def _get_playing(self):
        return self._play.running

    def _get_recording(self):
        return self._rec is not None

    def _get_rec_info(self):
        if not self._rec:
            return {}
        n = len(self._rec["bytes"]) // 4
        last = bytes(self._rec["bytes"][-(SR // 10) * 4:])           # the last tenth of a second, for the meter
        tail = np.frombuffer(last[:len(last) // 4 * 4], np.float32)
        lvl = float(np.abs(tail).max()) if len(tail) else 0.0
        return {"seconds": n / SR, "time": clock(n, False), "level": lvl, "db": ed.db(lvl)}

    def _get_busy(self):
        return self._busy

    def _get_progress(self):
        return self._job.frac if self._job else 0.0

    def _get_report(self):
        return self._report

    def _get_checking(self):
        return self._check_job is not None

    def _get_use(self):
        return self._use

    def _get_uses(self):
        return [[k, v["name"]] for k, v in ed.USES.items()]

    def _get_groups(self):
        out = []
        for gid, gname in ed.GROUPS:
            out.append({"id": gid, "name": gname, "fx": [self._fx_view(fid) for fid, f in ed.FX.items() if f["group"] == gid]})
        return out

    def _get_recipes(self):
        return [{"id": r["id"], "name": r["name"], "about": r.get("about", ""), "own": bool(r.get("own")), "steps": len(r.get("steps") or [])}
                for r in self._recipes]

    def _get_last(self):
        return ed.FX[self._last[0]]["name"] if self._last else ""

    def _get_has_clip(self):
        return self._clipboard is not None

    def _get_noise_learned(self):
        return bool(self._doc and self._doc.noise is not None)

    def _get_region(self):
        return self._region

    def _get_measure(self):
        return self._measure

    def _get_batch(self):
        b = dict(self._batch)
        if self._batch_job is not None:
            b["frac"] = self._batch_job.frac
        return b

    def _get_has_recovery(self):
        return self._pending_recovery is not None

    def _get_recovery(self):
        rec = self._pending_recovery
        if not rec:
            return {}
        return {
            "name": rec["name"],
            "source": rec["source"],
            "region": rec["region"],
            "length": clock(rec["frames"], False) if rec.get("frames") else "",
            "when": time.strftime("%H:%M", time.localtime(rec["saved_at"])) if rec.get("saved_at") else "",
            "path": str(rec["folder"]),
        }

    open = Property(bool, _get_open, notify=changed)
    name = Property(str, _get_name, notify=changed)
    info = Property("QVariantMap", _get_info, notify=changed)
    dirty = Property(bool, _get_dirty, notify=changed)
    length = Property(float, _get_length, notify=changed)
    version = Property(int, _get_version, notify=changed)
    channels = Property(int, _get_channels, notify=changed)
    canUndo = Property(bool, _get_can_undo, notify=changed)
    canRedo = Property(bool, _get_can_redo, notify=changed)
    undoName = Property(str, _get_undo_name, notify=changed)
    redoName = Property(str, _get_redo_name, notify=changed)
    labels = Property("QVariantList", _get_labels, notify=changed)
    steps = Property("QVariantList", _get_steps, notify=changed)
    viewStart = Property(float, _get_view_start, notify=viewChanged)
    viewEnd = Property(float, _get_view_end, notify=viewChanged)
    selA = Property(float, _get_sel_a, notify=selChanged)
    selB = Property(float, _get_sel_b, notify=selChanged)
    specLow = Property(float, _get_spec_low, notify=selChanged)
    specHigh = Property(float, _get_spec_high, notify=selChanged)
    selInfo = Property("QVariantMap", _get_sel_info, notify=selChanged)
    playhead = Property(float, _get_playhead, notify=ticked)
    playing = Property(bool, _get_playing, notify=ticked)
    recording = Property(bool, _get_recording, notify=ticked)
    recInfo = Property("QVariantMap", _get_rec_info, notify=ticked)
    busy = Property(str, _get_busy, notify=ticked)
    progress = Property(float, _get_progress, notify=ticked)
    report = Property("QVariantMap", _get_report, notify=changed)
    checking = Property(bool, _get_checking, notify=changed)
    use = Property(str, _get_use, notify=changed)
    uses = Property("QVariantList", _get_uses, constant=True)
    groups = Property("QVariantList", _get_groups, constant=True)
    recipes = Property("QVariantList", _get_recipes, notify=changed)
    lastEffect = Property(str, _get_last, notify=changed)
    hasClip = Property(bool, _get_has_clip, notify=changed)
    noiseLearned = Property(bool, _get_noise_learned, notify=changed)
    region = Property(str, _get_region, notify=changed)
    measure = Property("QVariantMap", _get_measure, notify=measured)
    batch = Property("QVariantMap", _get_batch, notify=ticked)
    hasRecovery = Property(bool, _get_has_recovery, notify=recoveryChanged)
    recovery = Property("QVariantMap", _get_recovery, notify=recoveryChanged)

    def _fx_view(self, fid: str) -> dict:
        f = ed.FX[fid]
        return {"id": fid, "name": f["name"], "icon": f.get("icon", ""), "about": f.get("about", ""), "group": f["group"], "params": f["params"],
                "make": bool(f.get("make")), "length": bool(f.get("length")), "bands": f.get("bands", []), "presets": f.get("presets", [])}

    @Slot(str, result="QVariantMap")
    def effect(self, fid: str) -> dict:
        return self._fx_view(fid) if fid in ed.FX else {}

    @Slot(str, result="QVariantMap")
    def defaults(self, fid: str) -> dict:
        return ed.defaults(fid) if fid in ed.FX else {}

    @Slot(float, result=str)
    def timeText(self, frames: float) -> str:
        return clock(frames)

    def doc(self):
        return self._doc

    # ---------------------------------------------------------------- opening and closing
    @Slot(str)
    def openFile(self, path: str) -> None:
        """A sound file opened to edit (read in the background: a long one shows how far it's got)."""
        path = str(path)
        if self._busy or not path:
            return
        if not os.path.isfile(path):
            self.said.emit(f"{Path(path).name} isn't there any more.", True)
            return
        self._stop_all()
        self._region = ""

        def work(job):
            return ed.Doc.open(path, None, job.progress, job.cancelled)
        self._start("Opening", work, self._opened)

    def _opened(self, doc, error) -> None:
        if error:
            self.said.emit(f"That couldn't be opened: {error}.", True)
            return
        self._set_doc(doc)
        self.check()

    def _set_doc(self, doc) -> None:
        self._clear_autosave()
        if self._doc is not None and self._doc is not doc:
            self._doc.close()
        self._doc = doc
        self._autosave_slot = f"session-{os.getpid()}-{uuid.uuid4().hex[:8]}" if doc is not None and not self._demo else ""
        self._autosaved_ver = -1
        self._autosave_overdue = False
        self._autosave_cap_warned = False
        self._sel = (0, 0)
        self._spec = (0.0, 0.0)
        self._report = {}
        self._measure = {}
        self._last = None                       # Ctrl+R repeats an effect on this recording, not the last one's
        self._draw = None
        self._view = (0.0, float(max(SR, doc.length)) * 1.02 if doc else float(SR))
        self.changed.emit()
        self.viewChanged.emit()
        self.selChanged.emit()

    @Slot(str, str, str)
    def editRegion(self, rid: str, path: str, name: str) -> None:
        """A region of the song opened here; Done puts the edited sound back into it."""
        if self._busy:
            return
        self._stop_all()

        def work(job):
            d = ed.Doc.open(path, None, job.progress, job.cancelled)
            d.name = name or d.name
            return d

        def opened(doc, error):
            if error:
                self.said.emit(f"That recording couldn't be opened: {error}.", True)
                return
            self._set_doc(doc)
            self._region = rid
            self.changed.emit()
            self.check()
        self._start("Opening", work, opened)

    @Slot()
    def openDemo(self) -> None:
        self._demo = True
        self._demo_doc()

    @Slot()
    def newRecording(self) -> None:
        """A new, empty recording, and recording into it straight away."""
        if self._busy:
            return
        self._stop_all()
        self._region = ""
        d = ed.Doc.from_array(np.zeros((0, 1), np.float32), time.strftime("Recording %Y-%m-%d %H.%M"))
        self._set_doc(d)
        self.record()

    @Slot()
    def close(self) -> None:
        self._stop_all()
        self._clear_autosave()
        if self._job is not None:
            self._job.stop = True
        if self._doc is not None:
            self._doc.close()
        self._doc = None
        self._region = ""
        self._report = {}
        self.changed.emit()

    def leaving(self) -> None:
        self.close()
        if self._batch_job is not None:
            self._batch_job.stop = True

    def __del__(self):
        if getattr(self, "_autosave_lock_fd", -1) >= 0:
            try:
                os.close(self._autosave_lock_fd)
            except OSError:
                pass
            self._autosave_lock_fd = -1

    # ---------------------------------------------------------------- background crash-recovery autosave
    @staticmethod
    def _autosave_root() -> Path:
        cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
        return cache / "huginn" / "tempo" / "autosave"

    @staticmethod
    def _slot_locked_by_other(lock_path: Path, pid: int = 0) -> bool:
        """True if another live window holds the lock for this autosave slot (never blocks)."""
        try:
            import fcntl
            if lock_path.exists():
                fd = os.open(str(lock_path), os.O_RDWR | getattr(os, "O_NOFOLLOW", 0))
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    return False
                except BlockingIOError:
                    return True
                except OSError:
                    pass
                finally:
                    os.close(fd)
        except (ImportError, OSError):
            pass
        if pid and pid != os.getpid():
            try:
                os.kill(int(pid), 0)
                return True
            except OSError:
                return False
        return False

    def _acquire_autosave_lock(self, root: Path, slot: str) -> None:
        if self._autosave_lock_fd >= 0:
            return
        try:
            import fcntl
            root.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd = os.open(str(root / f"{slot}.lock"), os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self._autosave_lock_fd = fd
            except OSError:
                os.close(fd)
        except (ImportError, OSError):
            pass

    def _release_autosave_lock(self, remove_lock_file: bool = False) -> None:
        slot = self._autosave_slot
        if self._autosave_lock_fd >= 0:
            try:
                os.close(self._autosave_lock_fd)
            except OSError:
                pass
            self._autosave_lock_fd = -1
        if remove_lock_file and slot:
            try:
                (self._autosave_root() / f"{slot}.lock").unlink(missing_ok=True)
            except OSError:
                pass

    def _drop_recovered_fallback(self) -> None:
        fb = self._recovered_fallback
        if fb is not None:
            self._recovered_fallback = None
            shutil.rmtree(fb, ignore_errors=True)
            try:
                (self._autosave_root() / f"{fb.name}.lock").unlink(missing_ok=True)
            except OSError:
                pass

    def _clear_autosave(self) -> None:
        """Remove the live session's background recovery copy (called after normal save, clean undo, or close)."""
        self._autosave_timer.stop()
        self._autosave_gen += 1
        self._autosave_overdue = False
        self._autosaved_ver = -1
        self._drop_recovered_fallback()
        slot = self._autosave_slot
        if slot:
            folder = self._autosave_root() / slot
            if folder.exists():
                shutil.rmtree(folder, ignore_errors=True)
            self._release_autosave_lock(remove_lock_file=True)

    def _schedule_autosave(self) -> None:
        d = self._doc
        if self._demo or d is None:
            self._autosave_timer.stop()
            return
        if not d.dirty:
            self._autosave_timer.stop()
            if self._autosaved_ver >= 0 or (self._autosave_slot and (self._autosave_root() / self._autosave_slot).exists()):
                self._clear_autosave()
            return
        if d.version == self._autosaved_ver:
            return
        if not self._autosave_timer.isActive() and not self._autosave_busy:
            self._autosave_timer.start(self.AUTOSAVE_MS)

    def _maybe_flush_deferred_autosave(self) -> None:
        if self._autosave_overdue and not self._autosave_busy and self._doc is not None and self._doc.dirty:
            if not self._play.running and self._rec is None and self._draw is None and not self._busy:
                self._autosave_overdue = False
                self._run_autosave()

    @classmethod
    def _prune_autosaves(cls, root: Path, *, keep_slot: str = "", keep_extra: str = "", reserve_bytes: int = 0) -> None:
        """Keep at most AUTOSAVE_MAX_COPIES unlocked recovery folders and stay under AUTOSAVE_MAX_TOTAL."""
        if not root.is_dir():
            return
        keep = {s for s in (keep_slot, keep_extra) if s}
        # Rescue any complete .old.<slot>.<rand> left by a crash right between the two renames,
        # and only remove stale .staging/.old folders whose owning slot is not locked by a live window.
        for stale in list(root.glob(".old.*")):
            if not stale.is_dir():
                continue
            parts = stale.name.split(".")
            slot = parts[2] if len(parts) >= 4 else ""
            if slot and (slot in keep or cls._slot_locked_by_other(root / f"{slot}.lock")):
                continue
            if slot and not (root / slot).exists() and (stale / "Recording.wav").is_file() and (stale / "Recording.json").is_file():
                try:
                    os.rename(stale, root / slot)
                    continue
                except OSError:
                    pass
            shutil.rmtree(stale, ignore_errors=True)
        for stale in list(root.glob(".staging.*")):
            if not stale.is_dir():
                continue
            parts = stale.name.split(".")
            slot = parts[2] if len(parts) >= 4 else ""
            if slot and (slot in keep or cls._slot_locked_by_other(root / f"{slot}.lock")):
                continue
            shutil.rmtree(stale, ignore_errors=True)
        entries = []
        for entry in root.iterdir():
            if not entry.is_dir() or entry.name.startswith(".") or entry.name in keep:
                continue
            wav, meta = entry / "Recording.wav", entry / "Recording.json"
            pid = 0
            saved_at = 0.0
            try:
                info = json.loads(meta.read_text(encoding="utf-8"))
                pid = int(info.get("pid") or 0)
                saved_at = float(info.get("saved_at") or 0.0)
            except (OSError, ValueError, TypeError):
                pass
            if cls._slot_locked_by_other(root / f"{entry.name}.lock", pid):
                continue
            if not (wav.is_file() and meta.is_file()):
                shutil.rmtree(entry, ignore_errors=True)
                (root / f"{entry.name}.lock").unlink(missing_ok=True)
                continue
            try:
                st = wav.stat()
                sz = st.st_size + meta.stat().st_size
                stamp = saved_at or st.st_mtime
            except OSError:
                continue
            entries.append((stamp, sz, entry))
        entries.sort(key=lambda x: -x[0])                               # newest first
        total = reserve_bytes
        for idx, (_stamp, sz, folder) in enumerate(entries):
            if idx >= cls.AUTOSAVE_MAX_COPIES or total + sz > cls.AUTOSAVE_MAX_TOTAL:
                shutil.rmtree(folder, ignore_errors=True)
                (root / f"{folder.name}.lock").unlink(missing_ok=True)
            else:
                total += sz

    def _scan_recoveries(self) -> None:
        """Look for complete, unlocked recovery copies left behind by a previous crashed session."""
        root = self._autosave_root()
        keep_extra = self._recovered_fallback.name if self._recovered_fallback is not None else ""
        self._prune_autosaves(root, keep_slot=self._autosave_slot, keep_extra=keep_extra)
        found = []
        if root.is_dir():
            for entry in root.iterdir():
                if not entry.is_dir() or entry.name.startswith(".") or entry.name in (self._autosave_slot, keep_extra):
                    continue
                wav, meta = entry / "Recording.wav", entry / "Recording.json"
                if not (wav.is_file() and meta.is_file()):
                    continue
                try:
                    info = json.loads(meta.read_text(encoding="utf-8"))
                    if not isinstance(info, dict):
                        continue
                    pid = int(info.get("pid") or 0)
                except (OSError, ValueError, TypeError):
                    continue
                if self._slot_locked_by_other(root / f"{entry.name}.lock", pid):
                    continue
                try:
                    saved_at = float(info.get("saved_at") or wav.stat().st_mtime)
                except OSError:
                    continue
                found.append({
                    "folder": entry,
                    "wav": wav,
                    "name": str(info.get("name") or "Recovered Recording"),
                    "source": str(info.get("source") or ""),
                    "region": str(info.get("region") or ""),
                    "labels": [dict(lb) for lb in (info.get("labels") or []) if isinstance(lb, dict)],
                    "frames": int(info.get("frames") or 0),
                    "rate": int(info.get("rate") or SR),
                    "bits": int(info.get("bits") or 24),
                    "kind": str(info.get("kind") or "wav"),
                    "saved_at": saved_at,
                })
        found.sort(key=lambda r: -r["saved_at"])
        self._pending_recovery = found[0] if found else None
        self.recoveryChanged.emit()

    def _run_autosave(self) -> None:
        d = self._doc
        if self._demo or d is None or not d.dirty or d.version == self._autosaved_ver or self._autosave_busy:
            return
        # Never compete with audio playback, microphone recording, drawing or another background job.
        if self._play.running or self._rec is not None or self._draw is not None or self._busy:
            self._autosave_overdue = True
            self._autosave_timer.start(self.AUTOSAVE_DEFER_MS)
            return
        est_bytes = int(d.length) * max(1, int(d.channels)) * 4 + 4096
        if est_bytes > self.AUTOSAVE_MAX_BYTES:
            if not self._autosave_cap_warned:
                self._autosave_cap_warned = True
                self.said.emit("This recording is over 512 MB, so automatic recovery copies are paused to save disk space. Save your work regularly.", False)
            return
        root = self._autosave_root()
        if not self._autosave_slot:
            self._autosave_slot = f"session-{os.getpid()}-{uuid.uuid4().hex[:8]}"
        slot = self._autosave_slot
        keep_extra = self._recovered_fallback.name if self._recovered_fallback is not None else ""
        self._acquire_autosave_lock(root, slot)
        clip = d.clip
        version = d.version
        gen = self._autosave_gen
        metadata = {
            "name": d.name,
            "source": d.path,
            "region": self._region,
            "labels": [dict(lb) for lb in d.labels],
            "saved_at": time.time(),
            "pid": os.getpid(),
            "frames": int(d.length),
            "channels": int(d.channels),
            "rate": int(d.info.get("rate", SR)),
            "bits": int(d.info.get("bits", 24)),
            "kind": d.info.get("kind", "wav"),
        }
        self._autosave_busy = True
        self._autosave_overdue = False

        def work():
            err_msg = ""
            staging = None
            old_dir = None
            target = root / slot
            try:
                root.mkdir(parents=True, exist_ok=True, mode=0o700)
                self._prune_autosaves(root, keep_slot=slot, keep_extra=keep_extra, reserve_bytes=est_bytes)
                try:
                    free = shutil.disk_usage(root).free
                except OSError:
                    free = est_bytes + self.AUTOSAVE_MIN_FREE
                if free - est_bytes < self.AUTOSAVE_MIN_FREE:
                    err_msg = "space"
                    return
                staging = Path(tempfile.mkdtemp(prefix=f".staging.{slot}.", dir=root))
                wav_path = staging / "Recording.wav"
                ed.write_clip(str(wav_path), clip, bits=32, preserve_samples=True)
                import huginn_store
                from huginn_app_core import fsync_dir, fsync_file
                huginn_store.write_json(staging / "Recording.json", metadata, mode=0o600, indent=2)
                fsync_file(wav_path)
                fsync_dir(staging)
                if gen != self._autosave_gen:
                    shutil.rmtree(staging, ignore_errors=True)
                    staging = None
                    return
                if target.exists():
                    old_dir = root / f".old.{slot}.{uuid.uuid4().hex[:6]}"
                    os.rename(target, old_dir)
                try:
                    os.rename(staging, target)
                    staging = None
                except OSError:
                    if old_dir is not None and old_dir.exists() and not target.exists():
                        try:
                            os.rename(old_dir, target)
                            old_dir = None
                        except OSError:
                            pass
                    raise
                fsync_dir(root)
                if old_dir is not None:
                    shutil.rmtree(old_dir, ignore_errors=True)
                    old_dir = None
                if gen != self._autosave_gen:
                    shutil.rmtree(target, ignore_errors=True)
            except Exception as err:                               # noqa: BLE001 — never crash the background thread
                err_msg = getattr(err, "strerror", None) or str(err)
            finally:
                if staging is not None and staging.exists():
                    shutil.rmtree(staging, ignore_errors=True)
                try:
                    self._autosaveDone.emit(gen, version, err_msg)
                except RuntimeError:                               # Editor destroyed before worker finished
                    pass

        threading.Thread(target=work, daemon=True, name="tempo-editor-autosave").start()

    @Slot(int, int, str)
    def _on_autosave_done(self, gen: int, version: int, err_msg: str) -> None:
        self._autosave_busy = False
        if self._doc is None or not self._doc.dirty:
            self._clear_autosave()
            return
        if gen != self._autosave_gen:
            self._schedule_autosave()
            return
        if err_msg == "space":
            if not self._autosave_cap_warned:
                self._autosave_cap_warned = True
                self.said.emit("Not enough free disk space for an automatic recovery copy. Save your work regularly.", False)
            return
        if err_msg:
            return
        self._autosaved_ver = version
        self._drop_recovered_fallback()
        if self._doc.version != version:
            self._schedule_autosave()

    @Slot()
    def recoverUnsaved(self) -> None:
        """Open the crashed session's recovery copy as an unsaved recording so the user can review and save it."""
        rec = self._pending_recovery
        if not rec or self._busy:
            return
        self._stop_all()
        folder = rec["folder"]
        wav = rec["wav"]

        def work(job):
            d = ed.Doc.open(str(wav), None, job.progress, job.cancelled)
            d.name = rec["name"]
            d.path = rec["source"]
            d.labels = [dict(lb) for lb in rec["labels"]]
            d.info["rate"] = rec.get("rate", SR)
            d.info["bits"] = rec.get("bits", 24)
            d.info["kind"] = rec.get("kind", "wav")
            d.saved = -1                                            # stays dirty until the user saves
            return d

        def opened(doc, error):
            if error:
                self.said.emit(f"That recovery copy couldn't be opened: {error}.", True)
                return
            self._set_doc(doc)
            parent = self.parent()
            rid = rec["region"]
            if rid and parent is not None and hasattr(parent, "_r") and parent._r(rid):
                self._region = rid
            else:
                self._region = ""
            # Adopt the crashed folder as this session's live recovery slot (instant, so a second crash never loses it)
            root = self._autosave_root()
            slot = self._autosave_slot
            self._acquire_autosave_lock(root, slot)
            adopted = False
            if slot and folder.exists():
                try:
                    os.rename(folder, root / slot)
                    adopted = True
                    self._autosaved_ver = doc.version
                    self._autosave_timer.stop()
                    (root / f"{folder.name}.lock").unlink(missing_ok=True)
                except OSError:
                    # Keep the crashed folder on disk until a new recovery copy succeeds or the user saves/closes.
                    self._recovered_fallback = folder
            self._scan_recoveries()
            self.changed.emit()
            if not adopted:
                self._schedule_autosave()
            self.said.emit(f"Recovered unsaved edits for “{doc.name}”. Save when you're ready.", False)
            self.check()
        self._start("Recovering", work, opened)

    @Slot()
    def discardRecovery(self) -> None:
        """Delete the offered crashed recovery copy."""
        rec = self._pending_recovery
        if not rec:
            return
        folder = rec["folder"]
        shutil.rmtree(folder, ignore_errors=True)
        (self._autosave_root() / f"{folder.name}.lock").unlink(missing_ok=True)
        self._scan_recoveries()

    # ---------------------------------------------------------------- saving
    @Slot(result=bool)
    def prepareClose(self) -> bool:
        if self._busy or self._batch_job is not None:
            self.said.emit("Wait for the current work to finish, or stop it before closing.", True)
            return False
        self._stop_all()
        self.drawEnd()
        return True

    @Slot(result=str)
    def planCloseBackup(self) -> str:
        cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
        name = time.strftime("Recovery-%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:12]
        self._close_backup = cache / "huginn" / "tempo" / "unsaved" / name
        return str(self._close_backup / "Recording.wav")

    @Slot(bool)
    def confirmClose(self, save: bool) -> None:
        d, target = self._doc, self._close_backup
        if not d or target is None or self._busy:
            self.closeFinished.emit(False)
            return
        self._close_backup = None
        clip = d.clip
        metadata = {"name": d.name, "source": d.path, "region": self._region, "labels": [dict(label) for label in d.labels]}

        def work(job):
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with tempfile.TemporaryDirectory(prefix=".recovery-", dir=target.parent) as staging:
                folder = Path(staging)
                ed.write_clip(str(folder / "Recording.wav"), clip, bits=32, progress=job.progress, preserve_samples=True)
                import huginn_store
                huginn_store.write_json(folder / "Recording.json", metadata, mode=0o600, indent=2)
                folder.rename(target)

        def complete(ok):
            if ok and self._doc is not None:
                self.close()
            self.closeFinished.emit(ok)

        def backed_up(_result, error):
            if error:
                self.said.emit(f"It couldn't be backed up: {error}.", True)
                complete(False)
            elif save:
                self._save(complete)
            else:
                complete(True)
        self._start("Backing up", work, backed_up)

    def _music(self) -> Path:
        base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.MusicLocation) or str(Path.home() / "Music")
        return Path(base) / "Tempo Exports"

    @Slot()
    def save(self) -> None:
        self._save()

    def _save(self, after=None) -> None:
        """Back into the file it came from, in its own format (or into the song's region, or Music/Tempo Exports
        for a new recording)."""
        d = self._doc
        if not d or self._busy:
            return
        if self._region:
            self._save_region(after)
            return
        suffix = Path(d.path).suffix.lower() if d.path else ""
        if suffix not in ed.WRITES_OVER:                           # (new recordings, AIFF, WMA, WebM…)
            if d.path:
                self.said.emit(f"Tempo can't write {suffix or 'that kind of'} files, so the original is left as it was. "
                               "Tempo saves a WAV copy.", False)
            if after is None:
                self._save_copy("wav", d.name, "all", 24, 0, 0, mark_saved=True)
            else:
                self._save_copy("wav", d.name, "all", 24, 0, 0, after, mark_saved=True)
            return
        target, kind = d.path, d.info.get("kind", "wav")
        if kind not in ed.KINDS:
            kind = "wav"
        rate, bits, ch = int(d.info.get("rate", SR)), int(d.info.get("bits", 24)), d.channels
        clip, version = d.clip, d.version

        def work(job):
            ed.write_clip(target, clip, kind, rate, bits, ch, progress=job.progress)
            return target

        def saved(path, error):
            if error:
                self.said.emit(f"It couldn't be saved: {error}.", True)
                if after:
                    after(False)
                return
            d.saved = version
            self._clear_autosave()
            self.changed.emit()
            self.said.emit(f"Saved {Path(path).name}.", False)
            if after:
                after(True)
        self._start("Saving", work, saved)

    @Slot(str, str, str, int, int, int, result=str)
    def saveCopy(self, kind: str, name: str, what: str, bits: int, rate: int, channels: int) -> str:
        return self._save_copy(kind, name, what, bits, rate, channels)

    def _save_copy(self, kind: str, name: str, what: str, bits: int, rate: int, channels: int, after=None, *, mark_saved: bool = False) -> str:
        """A copy as a new file: everything, the selection, or each label as its own file (`what`), beside the
        original (or in Music/Tempo Exports). Returns the folder it goes in."""
        d = self._doc
        if not d or self._busy or kind not in ed.KINDS:
            return ""
        folder = Path(d.path).parent if d.path and os.access(Path(d.path).parent, os.W_OK) else self._music()
        stem = "".join(c for c in (name or d.name) if c not in '/\\\0').strip()[:120] or "Recording"
        rate = int(rate) or int(d.info.get("rate", SR))
        bits = int(bits) or int(d.info.get("bits", 24))
        ch = int(channels) or d.channels
        clip, version = d.clip, d.version
        if what == "labels":
            spans = [(lb["a"], lb["b"], lb["text"] or f"{k + 1:02d}") for k, lb in enumerate(d.labels) if lb["b"] > lb["a"]]
            if not spans:
                self.said.emit("Make some labels that cover stretches first (select, then Ctrl+B).", True)
                return ""
        elif what == "selection":
            a, b = self._sel
            if b <= a:
                self.said.emit("Select something first.", True)
                return ""
            spans = [(a, b, stem)]
        else:
            spans = [(0, d.length, stem)]

        def work(job):
            folder.mkdir(parents=True, exist_ok=True)
            out = []
            for k, (a, b, nm) in enumerate(spans):
                safe = "".join(c for c in nm if c not in '/\\\0').strip()[:120] or f"{k + 1:02d}"
                if what == "labels":
                    safe = f"{stem} - {safe}"
                target = folder / f"{safe}{ed.EXT[kind]}"
                n = 2
                while target.exists():                       # never over another file (the original included)
                    target = folder / f"{safe} ({n}){ed.EXT[kind]}"
                    n += 1
                ed.write_clip(str(target), clip, kind, rate, bits, ch, a, b, progress=lambda f, k=k: job.progress((k + f) / len(spans)))
                out.append(target)
            return out

        def saved(paths, error):
            if error:
                self.said.emit(f"It couldn't be saved: {error}.", True)
                if after:
                    after(False)
                return
            if mark_saved and d is self._doc:
                d.saved = version
                self._clear_autosave()
                self.changed.emit()
            where = "Music/Tempo Exports" if folder == self._music() else folder.name
            self.said.emit(f"Saved {paths[0].name} in {where}." if len(paths) == 1 else f"Saved {len(paths)} files in {where}.", False)
            if after:
                after(True)
        self._start("Saving", work, saved)
        return str(folder)

    @Slot()
    def done(self) -> None:
        self._save_region()

    def _save_region(self, after=None) -> None:
        """Editing a song's region: the sound saved into the song's folder, and the region told to use it."""
        d = self._doc
        if not d or not self._region or self._busy:
            return
        rid = self._region
        if not d.dirty:
            self.close()
            if after:
                after(True)
            return
        song_folder = Path(d.path).parent if d.path else Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "huginn" / "tempo" / "unsaved"
        stem = Path(d.path).stem if d.path else "sound"
        base = stem.split("-edit")[0]
        clip = d.clip

        def work(job):
            song_folder.mkdir(parents=True, exist_ok=True, mode=0o700)       # (not the /tmp everyone shares)
            target = None
            for _ in range(64):
                cand = song_folder / f"{base}-edit-{int(time.time()) % 100000:05d}-{uuid.uuid4().hex[:8]}.wav"
                try:
                    fd = os.open(str(cand), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
                    os.close(fd)
                    target = cand
                    break
                except FileExistsError:
                    continue
            if target is None:
                raise OSError("couldn't pick a free file name for the edited region")
            try:
                ed.write_clip(str(target), clip, "wav", SR, 24, 2, progress=job.progress)
            except BaseException:
                target.unlink(missing_ok=True)
                raise
            return str(target)

        def saved(path, error):
            if error:
                self.said.emit(f"It couldn't be put back into the song: {error}.", True)
                if after:
                    after(False)
                return
            self.close()
            self.finished.emit(rid, path)
            if after:
                after(True)
        self._start("Putting it back", work, saved)

    # ---------------------------------------------------------------- the view
    def _clamp_view(self, a: float, b: float) -> tuple:
        n = float(self._doc.length if self._doc else SR)
        span = max(40.0, min(b - a, max(n, SR) * 1.5))            # from 40 frames across to a bit more than all of it
        a = max(-span * 0.25, min(a, n - span * 0.75))
        if span >= n and a < 0 <= a + span - n:                   # it all fits: from its start (no gap before it)
            a = 0.0
        return a, a + span

    @Slot(float, float)
    def setView(self, a: float, b: float) -> None:
        v = self._clamp_view(float(a), float(b))
        if v != self._view:
            self._view = v
            self.viewChanged.emit()

    @Slot(float, float)
    def zoomBy(self, factor: float, at: float) -> None:
        """Closer (factor < 1) or further away, keeping the frame `at` where it is on screen."""
        a, b = self._view
        at = a + (b - a) / 2 if at < 0 else float(at)
        f = max(0.02, min(50.0, float(factor)))
        self.setView(at - (at - a) * f, at + (b - at) * f)

    @Slot()
    def zoomFit(self) -> None:
        if self._doc:
            self.setView(0, max(SR, self._doc.length) * 1.02)

    @Slot()
    def zoomSelection(self) -> None:
        a, b = self._sel
        if b > a:
            pad = (b - a) * 0.06
            self.setView(a - pad, b + pad)

    @Slot(float)
    def scrollBy(self, frames: float) -> None:
        a, b = self._view
        self.setView(a + frames, b + frames)

    def _follow(self, at: float) -> None:
        """Keep a moving playhead on screen: when it runs off the right, the view turns the page."""
        a, b = self._view
        if at > b - (b - a) * 0.02 or at < a:
            self.setView(at - (b - a) * 0.05, at + (b - a) * 0.95)

    # ---------------------------------------------------------------- the selection
    def _set_sel(self, a: float, b: float, spec=None, keep_box: bool = False) -> None:
        """The selection, a..b; `spec` its box of frequencies (only the Box tool draws one). Any other change of the
        selection lets the box go (`keep_box`: an edit putting the same selection back), so a spectral effect never
        works on frequencies the person isn't looking at as a box any more (Shift-click kept the old one)."""
        n = self._doc.length if self._doc else 0
        a, b = int(max(0, min(n, round(min(a, b))))), int(max(0, min(n, round(max(a, b)))))
        spec = (self._spec if keep_box else (0.0, 0.0)) if spec is None else spec
        if (a, b) != self._sel or spec != self._spec:
            self._sel, self._spec = (a, b), spec
            self._measure = {}
            self.selChanged.emit()
            self.measured.emit()

    @Slot(float, float)
    def select(self, a: float, b: float) -> None:
        self._set_sel(a, b, (0.0, 0.0))

    @Slot(float)
    def setCursor(self, at: float) -> None:
        self._anchor = at
        self._set_sel(at, at, (0.0, 0.0))
        if self._play.running and not self._preview:
            self.play()

    @Slot(float)
    def extendTo(self, at: float) -> None:
        """From where the selection was started (or the cursor) to here (Shift-click, or dragging)."""
        self._set_sel(self._anchor, at)

    @Slot(float)
    def anchorAt(self, at: float) -> None:
        self._anchor = float(at)

    @Slot(float, float, float, float)
    def selectBox(self, a: float, b: float, low: float, high: float) -> None:
        """A box on the spectrogram: these frames, and only these frequencies."""
        lo, hi = sorted((max(10.0, float(low)), min(SR / 2, float(high))))
        self._set_sel(a, b, (lo, hi) if hi - lo > 5 else (0.0, 0.0))

    @Slot()
    def selectAll(self) -> None:
        if self._doc:
            self._set_sel(0, self._doc.length, (0.0, 0.0))

    @Slot()
    def selectNone(self) -> None:
        self._set_sel(self._sel[0], self._sel[0], (0.0, 0.0))

    @Slot(float)
    def selectSoundAt(self, at: float) -> None:
        """Double-click: the stretch of sound around here, from the pause before it to the pause after (a word,
        a line, a note)."""
        d = self._doc
        if not d:
            return
        a, b = int(max(0, at - SR * 15)), int(min(d.length, at + SR * 15))
        lv = ed.levels(d.clip, a, b, 2)
        live = lv[lv > -100]
        thr = max(float(np.percentile(live, 20)) + 6 if len(live) else -50.0, -60.0)
        for s0, s1 in d.find_sounds(thr, 0.12, a, b):
            if s0 <= at <= s1:
                self._anchor = s0
                self._set_sel(s0, s1, (0.0, 0.0))
                return

    @Slot(float, float)
    def nudge(self, frames: float, extend: bool) -> None:
        a, b = self._sel
        if extend:
            self._set_sel(self._anchor, (b if self._anchor <= a else a) + frames)
        else:
            at = (b if frames > 0 else a) if b > a else a + frames
            self.setCursor(max(0, at))
        self._follow(self._sel[1] if frames > 0 else self._sel[0])

    # ---------------------------------------------------------------- editing
    def _edit(self, fn, *args) -> bool:
        if not self._doc or self._busy or self._rec:
            return False
        self._stop_play()
        fn(*args)
        self.changed.emit()
        self._check_later()
        return True

    @Slot()
    def copy(self) -> None:
        a, b = self._sel
        if self._doc and b > a:
            self._clipboard = self._doc.copy(a, b)
            self.changed.emit()
            self.said.emit(f"Copied {(b - a) / SR:.2f} s.", False)

    @Slot()
    def cut(self) -> None:
        a, b = self._sel
        if self._doc and b > a:
            self._clipboard = self._doc.copy(a, b)
            if self._edit(self._doc.delete, a, b):
                self._set_sel(a, a)

    @Slot()
    def paste(self) -> None:
        if self._clipboard is None or not self._doc:
            return
        a, b = self._sel
        n = self._clipboard.length
        if self._edit(self._doc.paste, a, b, self._clipboard):
            self._set_sel(a, a + n)

    @Slot()
    def deleteSelection(self) -> None:
        a, b = self._sel
        if b > a and self._edit(self._doc.delete, a, b):
            self._set_sel(a, a)

    @Slot()
    def silence(self) -> None:
        a, b = self._sel
        if b > a:
            self._edit(self._doc.silence, a, b)

    @Slot()
    def trim(self) -> None:
        a, b = self._sel
        if b > a and self._edit(self._doc.trim, a, b):
            self._set_sel(0, b - a)
            self.zoomFit()

    @Slot()
    def duplicate(self) -> None:
        a, b = self._sel
        if b > a and self._edit(self._doc.duplicate, a, b):
            self._set_sel(b, b + (b - a))

    @Slot(str)
    def setChannels(self, how: str) -> None:
        if not self._doc:
            return
        if how == "swap":
            if self._doc.channels == 2:
                self._edit(self._doc.set_channels, 2, True)
        elif how in ("mono", "stereo"):
            want = 1 if how == "mono" else 2
            if self._doc.channels != want:
                self._edit(self._doc.set_channels, want)
                self.said.emit("Made mono: both sides mixed into one." if want == 1 else "Made stereo: the same sound on both sides.", False)

    @Slot()
    def undo(self) -> None:
        if not self._doc or self._busy or self._rec:
            return
        self._stop_play()
        r = self._doc.undo_step()
        if r:
            self._after_history(r)

    @Slot()
    def redo(self) -> None:
        if not self._doc or self._busy or self._rec:
            return
        self._stop_play()
        r = self._doc.redo_step()
        if r:
            self._after_history(r)

    def _after_history(self, r) -> None:
        _name, sel = r
        if sel:
            self._set_sel(*sel)
        else:
            self._set_sel(*self._sel, keep_box=True)
        self.changed.emit()
        self._check_later()

    # the pencil: samples drawn by hand, zoomed right in
    @Slot()
    def drawBegin(self) -> None:
        if self._doc and not self._busy and not self._rec:
            self._stop_play()
            self.drawEnd()                                            # (a stroke left open is kept, not lost)
            self._draw = {"base": self._doc.clip, "base_v": self._doc.version, "points": {}, "last": {}}

    @Slot(float, float, int)
    def drawTo(self, at: float, value: float, channel: int) -> None:
        """A point of the stroke. Each side keeps what was drawn on it: a stroke that crosses from one lane to the
        other doesn't take back what it drew on the first."""
        dr = self._draw
        if not dr or not self._doc:
            return
        f, v = int(round(at)), max(-1.0, min(1.0, float(value)))
        if not 0 <= f < self._doc.length:
            return
        chans = self._doc.channels
        c = -1 if channel < 0 else min(int(channel), chans - 1)
        pts = dr["points"].setdefault(c, {})
        last = dr["last"].get(c)
        if last is not None:                                          # every frame between this and the last
            f0, v0 = last
            for k in range(min(f0, f) + 1, max(f0, f)):
                pts[k] = v0 + (v - v0) * (k - f0) / (f - f0)
        pts[f] = v
        dr["last"] = {c: (f, v)}                                      # (a new lane starts a new line)
        a = min(min(q) for q in dr["points"].values() if q)
        b = max(max(q) for q in dr["points"].values() if q) + 1
        x = dr["base"].read(a, b)
        for side, q in sorted(dr["points"].items()):                  # all sides first, then each side's own
            cs = range(x.shape[1]) if side < 0 else [side]
            for k, val in q.items():
                for ch in cs:
                    x[k - a, ch] = val
        dr["span"] = (a, b, x)
        # seen as it's drawn; one undo step when it ends (the version is a new one each time, and goes back at the end)
        self._doc.clip = dr["base"].splice(a, b, [(ed.Chunk(x), 0, len(x))])
        self._doc._next_version()
        self.changed.emit()

    @Slot()
    def drawEnd(self) -> None:
        dr, self._draw = self._draw, None
        if not dr or not self._doc:
            return
        self._doc.clip, self._doc.version = dr["base"], dr["base_v"]
        if "span" in dr:
            a, b, x = dr["span"]
            self._doc.replace("Draw", a, b, self._doc.store.pieces(x), None, (a, b))
        self.changed.emit()
        self._maybe_flush_deferred_autosave()

    # ---------------------------------------------------------------- playing
    @Slot()
    def toggle(self) -> None:
        if self._rec:
            self.stopRecording()
        elif self._play.running:
            self.stop()
        else:
            self.play()

    @Slot()
    def play(self) -> None:
        """The selection (or from the cursor to the end), round again if the loop is on."""
        d = self._doc
        if not d or self._rec:
            return
        self._preview = None
        a, b = self._sel
        loop = self._settings.value("editor/loop", False) in (True, "true")
        if b > a:
            start, end, rng = a, b, (a, b) if loop else None
        else:
            start, end, rng = (a if a < d.length else 0), d.length, None
        clip = d.clip
        self._play.start(lambda pos, n: clip.read(pos, pos + n), start, end, rng)
        self._tick.start()
        self.ticked.emit()

    @Slot()
    def stop(self) -> None:
        self._stop_play()

    def _stop_play(self) -> None:
        if self._play.running:
            self._play.stop()
        self._preview = None
        self.ticked.emit()
        self._maybe_flush_deferred_autosave()

    def _get_loop(self):
        return self._settings.value("editor/loop", False) in (True, "true")

    def _set_loop(self, v):
        self._settings.setValue("editor/loop", bool(v))
        self.changed.emit()

    looping = Property(bool, _get_loop, _set_loop, notify=changed)

    def _on_tick(self) -> None:
        if self._play.running:
            if not self._preview:
                self._follow(self._play.where())
            if self._play.finished():
                self._stop_play()
        if self._job is not None or self._batch_job is not None or self._rec is not None or self._play.running:
            self.ticked.emit()
        else:
            self._tick.stop()
            self.ticked.emit()

    def _stop_all(self) -> None:
        self._stop_play()
        if self._rec:
            self.stopRecording()

    # ---------------------------------------------------------------- recording
    @Slot()
    def record(self) -> None:
        """From the microphone; when it stops, it goes in where the cursor is (or replaces the selection)."""
        if self._rec or self._busy:
            return
        if self._doc is None:
            self._set_doc(ed.Doc.from_array(np.zeros((0, 1), np.float32), time.strftime("Recording %Y-%m-%d %H.%M")))
        self._stop_play()
        self._rec = {"bytes": bytearray(), "at": self._sel, "t0": time.monotonic()}
        if self._demo or QAudioSink is None or not sound_server():
            if not self._demo:
                self.said.emit("There's no sound system to record from.", True)
                self._rec = None
                return
        else:
            try:
                dev = QMediaDevices.defaultAudioInput()
                if dev.isNull():
                    self.said.emit("No microphone was found.", True)
                    self._rec = None
                    return
                fmt = QAudioFormat()
                fmt.setSampleRate(SR)
                fmt.setChannelCount(1)
                fmt.setSampleFormat(QAudioFormat.SampleFormat.Float)
                self._mic = QAudioSource(dev, fmt, self)
                io = self._mic.start()
                io.readyRead.connect(lambda: self._rec is not None and self._rec["bytes"].extend(bytes(io.readAll())))
            except Exception as err:                               # noqa: BLE001
                self.said.emit(f"Couldn't use the microphone: {err}", True)
                self._rec = None
                return
        self._tick.start()
        self.ticked.emit()

    @Slot()
    def stopRecording(self) -> None:
        rec, self._rec = self._rec, None
        if self._mic is not None:
            self._mic.stop()
            self._mic = None
        if not rec or not self._doc:
            self.ticked.emit()
            return
        data = np.frombuffer(bytes(rec["bytes"])[:len(rec["bytes"]) // 4 * 4], np.float32)
        if len(data) < SR // 20:
            self.ticked.emit()
            return
        a, b = rec["at"]
        d = self._doc
        x = data[:, None] if d.channels == 1 else np.repeat(data[:, None], 2, axis=1)
        d.replace("Record", a, b, d.store.pieces(x), None, (a, a + len(x)))
        self._set_sel(a, a + len(x))
        if d.length and self._view[1] < a + len(x):
            self.zoomFit()
        self.changed.emit()
        self.ticked.emit()
        self._check_later()
        self._maybe_flush_deferred_autosave()

    # ---------------------------------------------------------------- effects
    def _start(self, name: str, work, then) -> None:
        self._busy = name

        def done(job):
            self._jobDone.emit(job)
        self._job = ed.Job(work, done, name)
        self._job.then = then
        self._tick.start()
        self.ticked.emit()
        self.changed.emit()

    def _job_finished(self, job) -> None:
        if isinstance(job, tuple) and job[0] == "batch":             # a batch run (its own job, beside the editor's)
            self._batch_finished(job[1])
            return
        if isinstance(job, tuple):                                   # the check
            self._check_job = None
            job[1].then(job[1].result, job[1].error)
            if self._check_again:
                self._check_soon.start()
            self.changed.emit()
            return
        if job is not self._job:
            return
        self._job = None
        self._busy = ""
        err = job.error
        if err == "stopped":
            self.said.emit("Stopped.", False)
        else:
            job.then(job.result, err)
        self.ticked.emit()
        self.changed.emit()
        self._maybe_flush_deferred_autosave()

    @Slot()
    def cancel(self) -> None:
        if self._job is not None:
            self._job.stop = True

    def _span(self, fid: str) -> tuple:
        a, b = self._sel
        if fid == "spectral":
            return a, b
        if not ed.FX[fid].get("make") and b <= a:
            return 0, self._doc.length
        return a, b

    @Slot(str, "QVariantMap")
    def apply(self, fid: str, params) -> None:
        """An effect on the selection (everything when nothing is selected), worked out in the background."""
        d = self._doc
        if not d or self._busy or self._rec or fid not in ed.FX:
            return
        params = dict(params or {})
        if fid == "spectral":
            if self._spec[1] <= 0 or self._sel[1] <= self._sel[0]:
                self.said.emit("Draw a box on the spectrogram first (the Box tool).", True)
                return
            params.update(low=self._spec[0], high=self._spec[1])
        self._stop_play()
        a, b = self._span(fid)
        self._last = (fid, params)

        def work(job):
            return d.prepare(fid, a, b, params, ed.Ctx(progress=job.progress, cancel=job.cancelled))

        def made(change, error):
            if error:
                self.said.emit(f"{ed.FX[fid]['name']} didn't work: {error}.", True)
                return
            if d is not self._doc:
                return
            if change["base"] is not d.clip:
                self.said.emit("The sound changed while that was being worked out: try again.", True)
                return
            ctx = d.commit(change)
            if change["keep"]:
                sa, sb = change["sel"]
                self._set_sel(sa, sb if (self._sel[1] > self._sel[0] or ed.FX[fid].get("make")) else sa,
                              self._spec if fid == "spectral" else (0.0, 0.0))
            words = " ".join(ctx.said)
            self.said.emit(words or f"{ed.FX[fid]['name']} done.", False)
            self.changed.emit()
            self._check_later()
        self._start(ed.FX[fid]["name"], work, made)

    @Slot()
    def repeatLast(self) -> None:
        if self._last:
            self.apply(*self._last)

    @Slot(str, "QVariantMap")
    def preview(self, fid: str, params) -> None:
        """Hear an effect on (up to the first ten seconds of) the selection before keeping it."""
        d = self._doc
        if not d or self._busy or self._rec or fid not in ed.FX:
            return
        params = dict(params or {})
        if fid == "spectral":
            # (as Apply: with no box drawn there's nothing to hear, and it said nothing)
            if self._spec[1] <= 0 or self._sel[1] <= self._sel[0]:
                self.said.emit("Draw a box on the spectrogram first (the Box tool).", True)
                return
            params.update(low=self._spec[0], high=self._spec[1])
        a, b = self._span(fid)
        if ed.FX[fid].get("make"):
            a, b = a, a
        elif ed.FX[fid].get("doc") in ("pauses",) or b - a > SR * 10:
            b = min(b, a + SR * 10)
        self._stop_play()

        def work(job):
            ctx = ed.Ctx(progress=job.progress, cancel=job.cancelled)
            if fid == "loudness":
                ch = d.prepare(fid, a, b, params, ctx)
                pieces = ch["pieces"]
            else:
                pieces, _m, _ctx = d.render(fid, a, b, params, ctx)
            clip = ed.Clip(pieces, d.channels)
            return clip.read(0, min(clip.length, SR * 12))

        def ready(x, error):
            if error or x is None or not len(x):
                self.said.emit(f"It couldn't be previewed: {error}." if error else "There's nothing to hear in that preview.", True)
                return
            self._preview = (a, x)
            self._play.start(lambda pos, n: x[pos:pos + n], 0, len(x))
            self._tick.start()
            self.ticked.emit()
        self._start("Preparing the preview", work, ready)

    @Slot()
    def learnNoise(self) -> None:
        a, b = self._sel
        if not self._doc:
            return
        if self._doc.learn_noise(a, b):
            self.said.emit("Learned the noise. Now select what to clean (or nothing, for all of it) and Reduce Noise › As Learned.", False)
            self.changed.emit()
        else:
            self.said.emit("Select a quarter of a second or more of the noise on its own first.", True)

    # ---------------------------------------------------------------- the check
    @Slot()
    def check(self) -> None:
        """Listen to the recording for what it needs: in the background, beside anything else going on (it never
        holds up an edit; if the sound changes meanwhile, it listens again)."""
        d = self._doc
        if not d or d.length < SR // 4:
            return
        if self._check_job is not None:
            self._check_again = True
            return
        use, version = self._use, d.version
        self._check_again = False

        def work(job):
            return d.check(use)

        def done(job):
            self._jobDone.emit(("check", job))
        self._check_job = ed.Job(work, done, "check")
        self._check_job.then = lambda report, error: checked(report, error)
        self.changed.emit()

        def checked(report, error):
            if error or d is not self._doc:
                return
            if d.version != version:                                    # changed while listening: listen again
                self._check_soon.start()
                return
            report = dict(report, use=use, stale=False)
            s = report.get("stats", {})
            report["tiles"] = [
                {"name": "Loudness", "value": f"{s.get('lufs', -70):.1f}", "unit": "LUFS", "goal": f"{ed.USES[use]['lufs']:.0f}"},
                {"name": "Peaks", "value": f"{s.get('truePeak', -120):.1f}", "unit": "dB", "goal": f"under {ed.USES[use]['peak']:.0f}"},
                {"name": "Background", "value": f"{s.get('floor', -120):.0f}", "unit": "dB", "goal": f"under {ed.USES[use]['floor']:.0f}"},
                {"name": "Length", "value": clock(d.length, False), "unit": "", "goal": ""}]
            self._report = report
            self.changed.emit()

    def _check_later(self) -> None:
        if self._report:
            self._report = dict(self._report, stale=True)
        self._check_soon.start()

    @Slot(str)
    def setUse(self, use: str) -> None:
        if use in ed.USES and use != self._use:
            self._use = use
            self._settings.setValue("editor/use", use)
            self.changed.emit()
            self.check()

    @Slot(str)
    def fix(self, finding: str) -> None:
        """A problem the check found, fixed with what it needs (on the whole recording)."""
        f = next((x for x in self._report.get("findings", []) if x["id"] == finding), None)
        if not f or not self._doc:
            return
        if f["fx"] == "mono":
            self.setChannels("mono")
            return
        if f["fx"] in ed.FX:
            self._set_sel(0, 0, (0.0, 0.0))
            self.apply(f["fx"], f.get("params") or {})

    # ---------------------------------------------------------------- measuring the selection
    @Slot()
    def measureSelection(self) -> None:
        d = self._doc
        if not d:
            return
        a, b = self._sel
        if b - a < 512:
            a, b = 0, d.length
        x = d.clip.read(a, min(b, a + SR * 120))
        peak = float(np.abs(x).max()) if len(x) else 0.0
        rms = float(np.sqrt(np.mean(x.astype(np.float64) ** 2))) if len(x) else 0.0
        self._measure = {"spectrum": ed.spectrum(x), "peak": round(ed.db(peak), 1), "rms": round(ed.db(rms), 1),
                         "lufs": round(ed.loudness_array(x), 1) if len(x) >= SR // 2 else None, "seconds": (b - a) / SR,
                         "whole": (a, b) == (0, d.length)}
        self.measured.emit()

    # ---------------------------------------------------------------- labels
    @Slot(str)
    def addLabel(self, text: str) -> None:
        d = self._doc
        if not d or self._busy:
            return
        a, b = self._sel
        d.add_label(a, b, text or f"{len(d.labels) + 1}")
        self.changed.emit()

    @Slot(str, str)
    def renameLabel(self, lid: str, text: str) -> None:
        if self._doc:
            self._doc.set_label(lid, text=text)
            self.changed.emit()

    @Slot(str)
    def removeLabel(self, lid: str) -> None:
        if self._doc:
            self._doc.remove_label(lid)
            self.changed.emit()

    @Slot(str)
    def pickLabel(self, lid: str) -> None:
        lb = next((x for x in (self._doc.labels if self._doc else []) if x["id"] == lid), None)
        if lb:
            self._anchor = lb["a"]
            self._set_sel(lb["a"], lb["b"], (0.0, 0.0))
            if lb["a"] < self._view[0] or lb["b"] > self._view[1]:
                span = self._view[1] - self._view[0]
                self.setView(lb["a"] - span * 0.1, lb["a"] + span * 0.9)

    @Slot(float, float)
    def labelSounds(self, threshold: float, gap: float) -> None:
        """A label for each stretch of sound (each line of a voice-over, each take, each word with gaps)."""
        d = self._doc
        if not d or self._busy:
            return
        a, b = self._sel if self._sel[1] > self._sel[0] else (0, d.length)
        spans = d.find_sounds(float(threshold), float(gap), a, b)[:500]
        if not spans:
            self.said.emit("No sound above that level.", True)
            return
        labels = [dict(x) for x in d.labels]
        start = len(labels)
        for k, (s0, s1) in enumerate(spans):
            labels.append({"id": f"s{start + k}-{os.urandom(3).hex()}", "a": int(s0), "b": int(s1), "text": f"{k + 1:02d}"})
        d._commit("Label Sounds", d.clip, sorted(labels, key=lambda x: (x["a"], x["b"])))
        self.changed.emit()
        self.said.emit(f"{len(spans)} labels, one for each stretch of sound.", False)

    # ---------------------------------------------------------------- recipes and batches
    @Slot(str)
    def saveRecipe(self, name: str) -> None:
        if not self._doc:
            return
        steps = [s for s in self._doc.steps if not ed.FX[s["fx"]].get("make") and s["fx"] != "spectral"]
        if not steps:
            self.said.emit("Use some effects on this recording first: the recipe is the steps you took.", True)
            return
        r = ed.save_recipe(name, steps)
        self._recipes = ed.load_recipes()
        self.changed.emit()
        self.said.emit(f"Saved the recipe {r['name']}: {r['about']}.", False)

    @Slot(str)
    def deleteRecipe(self, rid: str) -> None:
        ed.delete_recipe(rid)
        self._recipes = ed.load_recipes()
        self.changed.emit()

    @Slot(str)
    def runRecipe(self, rid: str) -> None:
        """A recipe on this recording (all of it), as one step."""
        d = self._doc
        r = next((x for x in self._recipes if x["id"] == rid), None)
        if not d or not r or self._busy or self._rec:
            return
        if not r.get("steps"):
            self.said.emit("That recipe doesn't change the sound: it's for converting many files.", False)
            return
        self._stop_play()

        def work(job):
            scratch = ed.Doc(d.clip, d.store)
            scratch.noise = d.noise
            said = ed.run_steps(scratch, r["steps"], job.progress, job.cancelled)
            return scratch.clip, said, d.clip

        def ran(result, error):
            if error:
                self.said.emit(f"The recipe didn't work: {error}.", True)
                return
            clip, said, base = result
            if base is not d.clip or d is not self._doc:
                return
            d.replace(r["name"], 0, d.length, list(clip.pieces), None, (0, clip.length))
            self.changed.emit()
            self.said.emit(f"{r['name']}: " + (" ".join(said) or "done."), False)
            self._check_later()
        self._start(r["name"], work, ran)

    @Slot("QVariantList", str, str)
    def runBatch(self, paths, rid: str, kind: str) -> None:
        r = next((x for x in self._recipes if x["id"] == rid), None)
        paths = [str(p) for p in (paths or []) if str(p)]
        if not r or not paths or self._batch_job is not None:
            return
        self._batch = {"running": True, "results": [], "total": len(paths), "frac": 0.0, "recipe": r["name"]}

        def one(res):
            self._batch["results"] = self._batch["results"] + [res]

        def work(job):
            return ed.run_batch(paths, r, kind, job.progress, job.cancelled, one)

        def done(job):
            self._jobDone.emit(("batch", job))
        self._batch_job = ed.Job(work, done, "batch")
        self._tick.start()
        self.ticked.emit()

    @Slot()
    def stopBatch(self) -> None:
        if self._batch_job is not None:
            self._batch_job.stop = True

    @Slot()
    def clearBatch(self) -> None:
        if self._batch_job is None:
            self._batch = {"running": False, "results": [], "total": 0, "frac": 0.0}
            self.ticked.emit()

    def _batch_finished(self, job) -> None:
        self._batch_job = None
        ok = sum(1 for x in self._batch["results"] if x.get("ok"))
        self._batch = dict(self._batch, running=False, frac=1.0)
        self.ticked.emit()
        if job.error and job.error != "stopped":
            self.said.emit(f"The batch stopped: {job.error}.", True)
        else:
            self.said.emit(f"Done: {ok} of {self._batch['total']} saved into Cleaned folders beside the originals.", ok < self._batch["total"])

    # ---------------------------------------------------------------- the demo
    def _demo_doc(self) -> None:
        """A spoken line with hum and hiss, a pause, and a click, for previews."""
        rng = np.random.default_rng(4)
        n = SR * 12
        t = np.arange(n) / SR
        f0 = 118 * (1 + 0.05 * np.sin(2 * np.pi * 0.6 * t))
        ph = 2 * np.pi * np.cumsum(f0) / SR
        buzz = sum(np.sin(k * ph) / k for k in range(1, 36))
        from scipy.signal import butter, sosfilt
        v = np.zeros(n)
        for fc, bw, g in ((650, 140, 1.0), (1150, 160, 0.55), (2500, 260, 0.3)):
            v += g * sosfilt(butter(2, [fc - bw / 2, fc + bw / 2], "bandpass", fs=SR, output="sos"), buzz)
        syl = np.clip(np.sin(2 * np.pi * 2.7 * t + 0.4), 0, None) ** 0.7 * (0.6 + 0.4 * np.sin(2 * np.pi * 0.31 * t) ** 2)
        v *= syl
        v[int(4.6 * SR):int(6.1 * SR)] = 0
        v = v / np.abs(v).max() * 0.18
        v += sum(0.006 / k * np.sin(2 * np.pi * 60 * k * t) for k in (1, 2, 3))
        v += rng.standard_normal(n) * 10 ** (-50 / 20)
        v[int(8.2 * SR)] += 0.5
        doc = ed.Doc.from_array(v.astype(np.float32), "Interview, take 2")
        doc.info.update(kind="wav", rate=48000, bits=24)
        doc.add_label(int(0.3 * SR), int(4.4 * SR), "Intro")
        doc.add_label(int(6.3 * SR), int(11.6 * SR), "Answer")
        doc.undo.clear()
        doc.saved = doc.version
        self._set_doc(doc)
        self._set_sel(int(6.3 * SR), int(9.2 * SR))
        self._report = {}
        report = doc.check(self._use)
        s = report["stats"]
        report["tiles"] = [{"name": "Loudness", "value": f"{s['lufs']:.1f}", "unit": "LUFS", "goal": "-16"},
                           {"name": "Peaks", "value": f"{s['truePeak']:.1f}", "unit": "dB", "goal": "under -1"},
                           {"name": "Background", "value": f"{s['floor']:.0f}", "unit": "dB", "goal": "under -55"},
                           {"name": "Length", "value": clock(doc.length, False), "unit": "", "goal": ""}]
        self._report = dict(report, use=self._use, stale=False)


# ------------------------------------------------------------------------------------------------ the waveform
def _lut() -> np.ndarray:
    """The spectrogram's colours: black through plum and red to orange and a pale gold (warm, like Tempo)."""
    stops = [(0.0, (8, 6, 12)), (0.22, (52, 14, 78)), (0.45, (130, 30, 92)), (0.65, (212, 66, 58)), (0.82, (250, 150, 30)), (1.0, (255, 246, 190))]
    out = np.zeros(256, np.uint32)
    for i in range(256):
        f = i / 255
        for (f0, c0), (f1, c1) in zip(stops, stops[1:]):
            if f0 <= f <= f1:
                t = (f - f0) / (f1 - f0)
                r, g, b = (int(c0[k] + (c1[k] - c0[k]) * t) for k in range(3))
                out[i] = (255 << 24) | (r << 16) | (g << 8) | b
                break
    return out


LUT = _lut()


def _argb(c: QColor) -> int:
    a = c.alpha()
    return (a << 24) | ((c.red() * a // 255) << 16) | ((c.green() * a // 255) << 8) | (c.blue() * a // 255)


class WaveView(QQuickPaintedItem):
    """The recording drawn: "wave" (a lane for each side), "spectrum", "both" (the waveform over the spectrogram)
    or "overview" (all of it, small, for finding your way)."""
    changedLook = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._editor = None
        self._mode = "wave"
        self._wave, self._rms = QColor("#FF7A45"), QColor("#FFB48C")
        self._line = QColor(255, 255, 255, 40)
        self._cache = (None, None)
        self.setAntialiasing(True)

    def _get_editor(self):
        return self._editor

    def _set_editor(self, e):
        if e is self._editor:
            return
        self._editor = e
        if e is not None:
            e.changed.connect(self.update)
            e.viewChanged.connect(self.update)
        self.update()

    def _get_mode(self):
        return self._mode

    def _set_mode(self, m):
        if m != self._mode:
            self._mode = m
            self._cache = (None, None)
            self.changedLook.emit()
            self.update()

    def _get_wave(self):
        return self._wave

    def _set_wave(self, c):
        self._wave = QColor(c)
        self._cache = (None, None)
        self.update()

    def _get_rms(self):
        return self._rms

    def _set_rms(self, c):
        self._rms = QColor(c)
        self._cache = (None, None)
        self.update()

    def _get_line(self):
        return self._line

    def _set_line(self, c):
        self._line = QColor(c)
        self.update()

    editor = Property(QObject, _get_editor, _set_editor, notify=changedLook)
    mode = Property(str, _get_mode, _set_mode, notify=changedLook)
    waveColor = Property(QColor, _get_wave, _set_wave, notify=changedLook)
    rmsColor = Property(QColor, _get_rms, _set_rms, notify=changedLook)
    lineColor = Property(QColor, _get_line, _set_line, notify=changedLook)

    # where things are, for the selection and the pencil drawn over it in QML
    def _areas(self):
        h = self.height()
        if self._mode == "spectrum":
            return (0.0, 0.0), (0.0, h)
        if self._mode == "both":
            w = math.floor(h * 0.5)
            return (0.0, w - 3), (w + 3, h - w - 3)
        return (0.0, h), (0.0, 0.0)

    def _wave_top(self):
        return self._areas()[0][0]

    def _wave_h(self):
        return self._areas()[0][1]

    def _spec_top(self):
        return self._areas()[1][0]

    def _spec_h(self):
        return self._areas()[1][1]

    waveTop = Property(float, _wave_top, notify=changedLook)
    waveHeight = Property(float, _wave_h, notify=changedLook)
    specTop = Property(float, _spec_top, notify=changedLook)
    specHeight = Property(float, _spec_h, notify=changedLook)

    @Slot(float, result=float)
    def freqAt(self, y: float) -> float:
        top, h = self._areas()[1]
        return ed.freq_at(1 - (y - top) / max(1.0, h)) if h > 0 else 0.0

    @Slot(float, result=float)
    def yOfFreq(self, f: float) -> float:
        top, h = self._areas()[1]
        return top + (1 - ed.frac_of(f)) * h

    @Slot(float, result="QVariantList")
    def valueAt(self, y: float) -> list:
        """[channel, value] for a height on the waveform (the pencil)."""
        doc = self._editor.doc() if self._editor else None
        top, h = self._areas()[0]
        if not doc or h <= 0:
            return [0, 0.0]
        ch = doc.channels
        lane = h / ch
        c = int(max(0, min(ch - 1, (y - top) // lane)))
        mid = top + lane * c + lane / 2
        return [c, float(max(-1.0, min(1.0, (mid - y) / (lane / 2 * 0.94))))]

    def paint(self, painter: QPainter) -> None:
        e = self._editor
        doc = e.doc() if e else None
        w, h = int(self.width()), int(self.height())
        if not doc or w < 4 or h < 4:
            return
        v0, v1 = (0.0, max(1.0, float(doc.length))) if self._mode == "overview" else (e._view[0], e._view[1])
        key = (doc.version, id(doc), round(v0, 2), round(v1, 2), w, h, self._mode, self._wave.rgba(), self._rms.rgba())
        if self._cache[0] != key:
            self._cache = (key, self._render(doc, v0, v1, w, h))
        img = self._cache[1]
        if img is not None:
            painter.drawImage(QRectF(0, 0, w, h), img)
        (wt, wh), _spec = self._areas() if self._mode != "overview" else ((0.0, float(h)), (0, 0))
        spp = (v1 - v0) / w
        ch = doc.channels
        if wh > 0:
            pen = QPen(self._line)
            pen.setWidthF(1.0)
            painter.setPen(pen)
            lane = wh / ch
            for c in range(ch):
                mid = wt + lane * c + lane / 2
                painter.drawLine(QPointF(0, mid), QPointF(w, mid))
            if spp < 2.5 and self._mode != "overview":            # right in: the samples themselves, joined
                a, b = int(max(0, math.floor(v0))), int(min(doc.length, math.ceil(v1) + 1))
                x = doc.clip.read(a, b)
                pen = QPen(self._wave)
                pen.setWidthF(1.6)
                painter.setPen(pen)
                for c in range(ch):
                    mid = wt + lane * c + lane / 2
                    amp = lane / 2 * 0.94
                    path = QPainterPath()
                    for k in range(len(x)):
                        pt = QPointF((a + k - v0) / spp, mid - float(x[k, c]) * amp)
                        path.lineTo(pt) if k else path.moveTo(pt)
                    painter.drawPath(path)
                    if spp < 0.25:                                   # dots to draw with
                        painter.setBrush(self._wave)
                        for k in range(len(x)):
                            painter.drawEllipse(QPointF((a + k - v0) / spp, mid - float(x[k, c]) * amp), 2.6, 2.6)

    def _render(self, doc, v0: float, v1: float, w: int, h: int):
        img = np.zeros((h, w), np.uint32)
        (wt, wh), (st, sh) = self._areas() if self._mode != "overview" else ((0.0, float(h)), (0.0, 0.0))
        spp = (v1 - v0) / w
        if wh >= 4 and (spp >= 2.5 or self._mode == "overview"):
            mins, maxs, rms = ed.columns(doc.clip, v0, v1, w)
            ch = doc.channels
            lane = wh / ch
            wave, soft = np.uint32(_argb(self._wave)), np.uint32(_argb(self._rms))
            for c in range(ch):
                top0 = wt + lane * c
                mid = top0 + lane / 2
                amp = lane / 2 * 0.94
                ok = ~np.isnan(maxs[:, c])
                hi = np.where(ok, mid - np.nan_to_num(maxs[:, c]) * amp, mid)
                lo = np.where(ok, mid - np.nan_to_num(mins[:, c]) * amp, mid - 1)
                lo = np.maximum(lo, hi + 1)
                r = np.where(ok, np.nan_to_num(rms[:, c]) * amp, 0)
                y0, y1 = int(top0), int(min(h, top0 + lane))
                rows = np.arange(y0, y1, dtype=np.float32)[:, None]
                band = (rows >= hi[None, :] - 0.5) & (rows <= lo[None, :] + 0.5) & ok[None, :]
                inner = band & (rows >= (mid - r)[None, :]) & (rows <= (mid + r)[None, :])
                part = img[y0:y1]
                part[band] = wave
                part[inner] = soft
        if sh >= 4:
            spec = ed.spectrogram(doc.clip, v0, v1, w, int(sh))
            idx = np.clip((spec[::-1] * 255).astype(np.int32), 0, 255)          # the top row is the highest frequency
            s0 = int(st)
            img[s0:s0 + idx.shape[0]] = LUT[idx]
        q = QImage(np.ascontiguousarray(img).data, w, h, w * 4, QImage.Format.Format_ARGB32_Premultiplied)
        return q.copy()
