"""Tempo: make music. Tracks of instruments, drummers and recordings, loops to start from, a piano roll and a
drum grid to write in, a mixer with effects, and export to share. The sound comes from huginn_tempo_engine.

A song is a folder in Music/Tempo (Name.tempo) holding project.json and the recordings it uses (audio/), so it
can be copied whole. Tempo saves as you go; undo goes back step by step.

Playing: a thread draws the song a block ahead into a queue; the window's timer feeds the queue to the sound card
(Qt Multimedia, 48 kHz float stereo), mixing in whatever is being played live on the keyboard just before it goes
out, so live notes answer quickly. Without a sound card the clock still runs (and the meters move).
Recording: notes from the on-screen keyboard, the computer keyboard (musical typing) or a MIDI keyboard (raw ALSA
MIDI devices, /dev/snd/midiC*D*), and sound from the microphone.
"""
import copy
import faulthandler
import functools
import json
import math
import os
import re
import threading
import struct
import time
import uuid
from collections import deque
from pathlib import Path

import numpy as np
from PySide6.QtCore import Property, QByteArray, QObject, QStandardPaths, QTimer, QUrl, Signal, Slot

import hashlib
import shutil
import subprocess

import huginn_dragout
import huginn_dropin
import huginn_tempo_drag
import huginn_tempo_engine as se
import huginn_tempo_game as tg

LONGEST = 2000.0      # beats: the longest a region can be (a MIDI region is drawn whole: 2000 beats at 60 a minute is 1.5 GB of sound)
VIDEO = (".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".mpg", ".mpeg")
PICTURES = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "huginn" / "tempo" / "picture"


def probe_video(path: str) -> dict:
    """{duration, fps, width, height, audio} of a video file, or {} if it isn't one ffprobe can read."""
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,avg_frame_rate,width,height", "-of", "json", path],
                             capture_output=True, text=True, timeout=30)
        data = json.loads(out.stdout or "{}")
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}
    streams = data.get("streams") or []
    v = next((x for x in streams if x.get("codec_type") == "video"), None)
    if not v:
        return {}
    try:
        a, b = (v.get("avg_frame_rate") or "25/1").split("/")
        fps = float(a) / float(b or 1) if float(b or 1) else 25.0
    except ValueError:
        fps = 25.0
    return {"duration": float((data.get("format") or {}).get("duration") or 0), "fps": round(fps if 1 <= fps <= 240 else 25.0, 3),
            "width": int(v.get("width") or 0), "height": int(v.get("height") or 0), "audio": any(x.get("codec_type") == "audio" for x in streams)}


def picture_dir(path: str) -> Path:
    """Where a video's small pictures for the Picture window are kept (they follow the file)."""
    try:
        st = os.stat(path)
        sig = f"{path}|{st.st_size}|{int(st.st_mtime)}"
    except OSError:
        sig = path
    return PICTURES / hashlib.sha1(sig.encode()).hexdigest()[:16]


def picture_rate(duration: float, fps: float) -> float:
    """How many pictures a second the Picture window gets: ten (or the film's own, if fewer), four for a long film."""
    return min(float(fps or 25), 10.0 if duration <= 900 else 4.0)


def mux_command(video: str, song: str, out: str, offset: float, duration: float) -> list:
    """ffmpeg putting the song under the picture: the picture copied as it is, the song starting at `offset`
    seconds into the film (before it, if negative), for as long as the film."""
    args = ["ffmpeg", "-v", "error", "-y", "-i", video]
    args += (["-itsoffset", f"{offset:.3f}", "-i", song] if offset >= 0 else ["-ss", f"{-offset:.3f}", "-i", song])
    return args + ["-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-t", f"{max(0.1, duration):.3f}", out]

try:
    from PySide6.QtMultimedia import QAudio, QAudioFormat, QAudioSink, QAudioSource, QMediaDevices
except ImportError:                                           # no Qt Multimedia: the clock runs silently
    QAudioSink = None

STATE = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "huginn" / "tempo" / "state.json"
OLD_STATE = STATE.parent.parent / "studio" / "state.json"     # from when Tempo was called Studio
# Plugins run in plugin-host processes of their own (huginn_tempo_lv2): one that crashes or hangs is turned off and
# Tempo carries on (`_plugin_crashed`). Tempo still leaves a mark while it's open, with the plugins in the song, and
# the crash's own record (the code it was in): if Tempo itself goes down (or plugins were run inside it, for
# debugging), next time it says what happened, and which plugin it was in. The song itself was saved as you went.
OPEN_MARK = STATE.parent / "open.json"
CRASH_LOG = STATE.parent / "crash.log"
CRASH_RUNS = STATE.parent / "runs"


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        text = Path(f"/proc/{pid}/stat").read_text(encoding="ascii", errors="replace")
    except OSError:
        return False
    end = text.rfind(")")
    rest = text[end + 2:].split() if end >= 0 else []
    return bool(rest) and rest[0] != "Z"


def _read_crash(mark: Path, log: Path) -> str:
    if not mark.exists():
        return ""
    try:
        names = [str(n)[:60] for n in json.loads(mark.read_text(encoding="utf-8")).get("plugins", [])][:6]
    except (OSError, ValueError, AttributeError, TypeError):
        names = []
    try:
        text = log.read_text(encoding="utf-8", errors="replace")[-60000:]
    except OSError:
        text = ""
    # (faulthandler writes every thread; the one that crashed is "Current thread", up to the next blank line)
    here = text.split("Current thread", 1)[1].split("\n\n", 1)[0] if "Current thread" in text else ""
    in_plugin = "huginn_tempo_lv2" in here
    if in_plugin and names:
        return (f"Tempo closed suddenly last time, inside a plugin ({', '.join(names)}). The song was saved as you went. "
                "If it happens again, take that plugin off its track.")
    if in_plugin:
        return "Tempo closed suddenly last time, inside a plugin. The song was saved as you went."
    if names:
        return (f"Tempo didn't close properly last time, with plugins in the song ({', '.join(names)}). The song was "
                "saved as you went. If it keeps happening, try the song without them.")
    return "Tempo closed suddenly last time. The song was saved as you went." if here else ""


def last_time(mark: Path = None, log: Path = None, *, consume: bool = False) -> str:
    """What to say if Tempo didn't close properly last time ("" if it did).
    Each run keeps its own mark and crash log under CRASH_RUNS so a second Tempo window never truncates the first
    window's crash log or mistakes a still-running window for a crash."""
    if mark is not None or log is not None:
        return _read_crash(mark or OPEN_MARK, log or CRASH_LOG)
    found = ""
    runs = STATE.parent / "runs"
    if runs.is_dir():
        marks = sorted(runs.glob("open-*.json"), key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
        for m in marks:
            rid = m.name[len("open-"):-len(".json")]
            pid = 0
            try:
                pid = int(json.loads(m.read_text(encoding="utf-8")).get("pid") or 0)
            except (OSError, ValueError, AttributeError, TypeError):
                pid_s = rid.split("-", 1)[0]
                pid = int(pid_s) if pid_s.isdigit() else 0
            if _pid_alive(pid):
                continue                                      # another Tempo window is still open
            lg = runs / f"crash-{rid}.log"
            msg = _read_crash(m, lg)
            if msg and not found:
                found = msg
            if consume:
                m.unlink(missing_ok=True)
                lg.unlink(missing_ok=True)
        if consume:
            for lg in list(runs.glob("crash-*.log")):
                rid = lg.name[len("crash-"):-len(".log")]
                pid_s = rid.split("-", 1)[0]
                if pid_s.isdigit() and not _pid_alive(int(pid_s)) and not (runs / f"open-{rid}.json").exists():
                    lg.unlink(missing_ok=True)
    legacy_mark, legacy_log = STATE.parent / "open.json", STATE.parent / "crash.log"
    if legacy_mark.exists():
        msg = _read_crash(legacy_mark, legacy_log)
        if msg and not found:
            found = msg
        if consume:
            legacy_mark.unlink(missing_ok=True)
            legacy_log.unlink(missing_ok=True)
    return found
COLOURS = {"instrument": "#4FA3FF", "drummer": "#FFC53D", "audio": "#3DDC84", "loop": "#B57BFF", "stack": "#FF8A5B"}
TEMPLATES = {
    "empty": ("Empty Song", "Start with one instrument.", [("instrument", "grand", "Piano")]),
    "songwriter": ("Songwriter", "Piano, bass and a drummer: write a song.", [("instrument", "grand", "Piano"), ("instrument", "fingered", "Bass"), ("drummer", "drums", "Drummer")]),
    "beat": ("Beat Maker", "Electronic drums, bass, a pad and a lead.", [("drummer", "electronic", "Beat"), ("instrument", "bass", "Bass"), ("instrument", "pad", "Pad"), ("instrument", "lead", "Lead")]),
    "band": ("Band", "Drums, bass, guitar and organ.", [("drummer", "drums", "Drums"), ("instrument", "fingered", "Bass"), ("instrument", "guitar", "Guitar"), ("instrument", "organ", "Organ")]),
    "voice": ("Voice and Podcast", "Two microphones and music underneath.", [("audio", "", "Voice 1"), ("audio", "", "Voice 2"), ("instrument", "pad", "Music bed")]),
}
QWERTY = {"a": 0, "w": 1, "s": 2, "e": 3, "d": 4, "f": 5, "t": 6, "g": 7, "y": 8, "h": 9, "u": 10, "j": 11, "k": 12, "o": 13, "l": 14, "p": 15, ";": 16}


def parse_midi_bytes(state: dict, data: bytes) -> list:
    """Raw MIDI bytes (from a keyboard) -> [("on", pitch, vel) | ("off", pitch, 0) | ("cc", number, value) |
    ("bend", -8192..8191, 0)], from any channel, keeping running status. SysEx dumps and the system messages (song
    position, time code) are passed over whole, so the notes after them still come through; clock and the other
    real-time bytes, which can come between anything, are left out."""
    out = []
    for b in data:
        if b >= 0xF8:                                         # real time: between the bytes of anything, changing nothing
            continue
        if b == 0xF0:                                         # SysEx: everything up to its end is the device's own
            state["status"], state["data"], state["sysex"] = 0, [], True
            continue
        if b & 0x80:
            state["sysex"] = False
            if b >= 0xF1:                                     # system common (0xF7 ends a SysEx): no running status after
                state["status"], state["data"] = b, []
                if b in (0xF6, 0xF7, 0xF4, 0xF5):
                    state["status"] = 0
                continue
            state["status"], state["data"] = b, []
            continue
        if state.get("sysex"):
            continue
        st = state.get("status", 0)
        if not st:
            continue
        state.setdefault("data", []).append(b)
        need = {0xF1: 1, 0xF2: 2, 0xF3: 1}.get(st) if st >= 0xF0 else 1 if st & 0xF0 in (0xC0, 0xD0) else 2
        if len(state["data"]) < need:
            continue
        d = state["data"]
        state["data"] = []
        if st >= 0xF0:                                        # time code, song position, song select: done with
            state["status"] = 0
            continue
        kind = st & 0xF0
        if kind == 0x90 and d[1] > 0:
            out.append(("on", d[0], d[1]))
        elif kind == 0x80 or (kind == 0x90 and d[1] == 0):
            out.append(("off", d[0], 0))
        elif kind == 0xB0:
            out.append(("cc", d[0], d[1]))
        elif kind == 0xE0:
            out.append(("bend", (d[0] | (d[1] << 7)) - 8192, 0))
    return out


def _local_path(path: str) -> str:
    """A folder or file as typed or picked: a file:// URL decoded (spaces and all), anything else as it is."""
    path = (path or "").strip()
    return QUrl(path).toLocalFile() if path.startswith("file:") else path


def sound_server() -> bool:
    """Is there a sound server to talk to? (Asking Qt Multimedia without one can crash it.)"""
    run = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return any(os.path.exists(os.path.join(run, s)) for s in ("pipewire-0", "pulse/native"))


class Player:
    """The sound going out: blocks from the mixer thread, live notes added at the last moment."""

    def __init__(self, owner: "Tempo"):
        self.owner = owner
        self.queue = deque()
        self.lock = threading.Lock()
        self.thread = None
        self.running = False
        self.gen = 0                     # each start's own number: a thread left from an older start never adds a block
        self.sink = None
        self.io = None
        self.written = 0                 # frames handed to the sound card since start
        self.marks = deque()             # (written frame where a block starts, song frame it holds, frames)
        self.clock0 = 0.0
        self.live = []                   # [{"id", "audio", "pos", "release"}]
        self.device = False
        if QAudioSink is not None and sound_server():
            try:
                self.device = QMediaDevices.defaultAudioOutput() is not None and not QMediaDevices.defaultAudioOutput().isNull()
            except Exception:                                 # noqa: BLE001  (no sound system at all)
                self.device = False
        self.timer = QTimer(owner, interval=10)
        self.timer.timeout.connect(self._feed)
        self.timer.start()
        self.frame_bytes = 8                 # what the sink takes for a frame (two 32-bit floats, checked when opened)
        self.told = False                    # the window was told the sound card won't play (once)

    def _open_sink(self, buffer_blocks: int):
        """A sink for 48 kHz stereo float, or None (and the window told) when the sound card won't take that: Qt
        would otherwise hand it to a card that plays it at another speed, or not at all, and say nothing."""
        dev = QMediaDevices.defaultAudioOutput()
        fmt = QAudioFormat()
        fmt.setSampleRate(se.SR)
        fmt.setChannelCount(2)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Float)
        if dev.isNull() or not fmt.isValid() or not dev.isFormatSupported(fmt):
            if not self.told:
                self.told = True
                self.owner.said.emit("The sound card won't play 48 kHz stereo, so Tempo plays silently. Check the "
                                     "output in Settings > Sound.", True)
            return None, None
        sink = QAudioSink(dev, fmt, self.owner)
        sink.setBufferSize(se.BLOCK * 8 * buffer_blocks)
        io = sink.start()
        got = sink.format()
        if io is None or sink.error() != QAudio.Error.NoError or got.sampleRate() != se.SR or got.channelCount() != 2:
            sink.stop()
            if not self.told:
                self.told = True
                self.owner.said.emit("The sound card didn't start, so Tempo plays silently.", True)
            return None, None
        self.frame_bytes = max(1, got.bytesPerFrame())
        return sink, io

    def start(self, project: dict, audio_dir: Path, at_frame: int, cycle, metronome: bool, count_in: int) -> None:
        self.stop()
        self.queue.clear()
        self.marks.clear()
        self.written = 0
        self.running = True
        self.gen += 1
        gen = self.gen
        snap = json.loads(json.dumps(project))
        tm, mm = se.TempoMap(snap), se.MeterMap(snap)
        click_hi = (np.sin(2 * np.pi * 1760 * np.arange(1600) / se.SR) * np.exp(-np.arange(1600) / 300)).astype(np.float32) * 0.5
        click_lo = (np.sin(2 * np.pi * 1320 * np.arange(1600) / se.SR) * np.exp(-np.arange(1600) / 300)).astype(np.float32) * 0.35
        # the click: each beat of the signature (quarters in 4/4, eighths in 6/8), higher on a bar's first, where the
        # tempo map puts it; the count-in in the signature and tempo where playing starts
        start_beat = tm.beat(at_frame / se.SR)
        sig0 = mm.sig_at(start_beat)
        unit = int(se.beats_to_s(4.0 / int(sig0[1]), tm.tempo_at(start_beat)) * se.SR)
        lead = count_in * int(sig0[0]) * unit
        counting = [(at_frame - lead + i * unit, i % int(sig0[0]) == 0) for i in range(count_in * int(sig0[0]))]
        clicks = []                                    # the song's own, from the start (a cycle comes round again)
        for b, _n, sig in mm.bars(se.song_length(snap) + 64):
            for j in range(int(sig[0])):
                clicks.append((int(tm.seconds(b + j * 4.0 / int(sig[1])) * se.SR), j == 0))
        clicks.sort()
        count_at, click_at = [c[0] for c in counting], [c[0] for c in clicks]

        def work():
            m = se.Mixer(snap, audio_dir)
            m.seek(at_frame)
            seam = cycle[1] if cycle and cycle[1] > cycle[0] else None
            song = at_frame - lead                             # the count-in plays before the song starts
            counting_in = lead > 0
            import bisect

            def click(block, marks, at, s0, s1):
                for i in range(bisect.bisect_left(at, s0), bisect.bisect_left(at, s1)):
                    f, first = marks[i]
                    c = click_hi if first else click_lo
                    k = f - song
                    e = min(len(block), k + len(c))
                    block[k:e] += c[:e - k, None]
            while self.running and self.gen == gen:
                if len(self.queue) > 10:
                    time.sleep(0.004)
                    continue
                if counting_in:                                # silence and the count-in's clicks, ending right where the song starts
                    n = min(se.BLOCK, at_frame - song)
                    block = np.zeros((n, 2), np.float32)
                    click(block, counting, count_at, song, song + n)
                else:
                    # (a block never runs past the cycle's end: it's cut there and the cycle comes round at once,
                    # rather than up to a block, 21 ms, too late)
                    n = se.BLOCK if seam is None or not song < seam else max(1, min(se.BLOCK, seam - song))
                    block = m.render(n)
                    if metronome:                              # higher on the bar's first beat
                        click(block, clicks, click_at, song, song + n)
                levels = dict(m.levels)
                start = song
                song += n
                if counting_in and song >= at_frame:
                    counting_in = False
                if cycle and song >= cycle[1] > cycle[0] and start < cycle[1]:   # round again
                    m.seek(cycle[0])
                    song = cycle[0]
                with self.lock:
                    if self.gen != gen:                        # stopped (and maybe started again) while this block was made
                        return
                    self.queue.append((start, block, levels))

        def guarded():
            try:
                work()
            except Exception as err:                           # noqa: BLE001  (a song the mixer can't play: say so, and stop)
                self.failed(gen, err)
        self.thread = threading.Thread(target=guarded, daemon=True)
        self.thread.start()
        if self.device:
            self.sink, self.io = self._open_sink(6)
        self.clock0 = time.monotonic()

    def failed(self, gen: int, err: Exception) -> None:
        """The mixer thread hit something it can't play: playback stops and the window says why (not silence)."""
        def back():
            if gen == self.gen and self.running:
                self.owner._player_failed(err)
        self.owner._back.emit(back)

    def stop(self) -> None:
        self.running = False
        self.gen += 1                                          # a thread still finishing a slow block can't add it now
        if self.thread is not None:
            self.thread.join(timeout=1.0)
            self.thread = None
        if self.sink is not None:
            self.sink.stop()
            self.sink = None
            self.io = None

    def played_frames(self) -> int:
        if self.sink is not None:
            buffered = (self.sink.bufferSize() - self.sink.bytesFree()) // self.frame_bytes
            return max(0, self.written - buffered)
        return int((time.monotonic() - self.clock0) * se.SR)

    def settled(self) -> bool:
        """Something of this start has been handed to the sound card (until then song_frame doesn't know where it is)."""
        return bool(self.marks)

    def song_frame(self) -> int:
        played = self.played_frames()
        for w0, song0, n in self.marks:
            if w0 <= played < w0 + n:
                return song0 + (played - w0)
        return self.marks[-1][1] + self.marks[-1][2] if self.marks else 0

    def _mix_live(self, block: np.ndarray) -> np.ndarray:
        n = len(block)
        for v in list(self.live):
            a, p = v["audio"], v["pos"]
            piece = a[p:p + n]
            block[:len(piece)] += piece[:, None] if piece.ndim == 1 else piece
            v["pos"] += n
            if v["pos"] >= len(a):
                self.live.remove(v)
        return block

    def _feed(self) -> None:
        """Hand blocks to the sound card while it has room (or at the clock's pace when there's none)."""
        if self.running:
            want = (self.sink.bytesFree() // (se.BLOCK * self.frame_bytes)) if self.sink is not None else \
                max(0, (self.played_frames() + se.BLOCK * 3 - self.written) // se.BLOCK)
            for _ in range(int(want)):
                with self.lock:
                    item = self.queue.popleft() if self.queue else None
                if item is None:
                    break
                start, block, levels = item
                block = self._mix_live(block)
                self.owner._meter.feed(block)
                if self.io is not None:
                    self.io.write(QByteArray(np.clip(block, -1, 1).astype(np.float32).tobytes()))
                self.marks.append((self.written, start, len(block)))
                while len(self.marks) > 64:
                    self.marks.popleft()
                self.written += len(block)
                self.owner._levels = levels
        elif self.live:                                       # only live notes: a sink of their own
            if self.sink is None and self.device:
                self.sink, self.io = self._open_sink(3)
                if self.sink is None:
                    self.device = False
            if self.sink is not None:
                while self.live and self.sink.bytesFree() >= se.BLOCK * self.frame_bytes:
                    self.io.write(QByteArray(np.clip(self._mix_live(np.zeros((se.BLOCK, 2), np.float32)), -1, 1).tobytes()))
            else:
                for v in list(self.live):                     # nowhere to play: let the notes run out
                    v["pos"] += se.BLOCK
                    if v["pos"] >= len(v["audio"]):
                        self.live.remove(v)

    def play_live(self, vid: str, audio: np.ndarray) -> None:
        self.live.append({"id": vid, "audio": audio, "pos": 0})

    def release_live(self, vid: str, frames: int) -> None:
        for v in self.live:
            if v["id"] == vid:
                end = min(len(v["audio"]), v["pos"] + frames)
                a = v["audio"][:end].copy()
                n = end - v["pos"]
                if n > 0:
                    a[v["pos"]:end] *= np.linspace(1, 0, n, dtype=np.float32)[:, None] if a.ndim == 2 else np.linspace(1, 0, n, dtype=np.float32)
                v["audio"] = a

    def stop_live(self, prefix: str = "") -> None:
        self.live = [v for v in self.live if prefix and not v["id"].startswith(prefix)]


def finite(command):
    """A command's numbers are always real ones of a sane size: "not a number" becomes 0, and nothing is further out
    than a million. (A place a billion beats away would have the app lay out, or render, more than memory holds.)"""
    @functools.wraps(command)
    def inner(self, *args):
        args = [(0.0 if not math.isfinite(a) else max(-1e6, min(1e6, a))) if isinstance(a, float) else a for a in args]
        return command(self, *args)
    return inner


def _claim_song_folder(root: Path, name: str) -> Path:
    """Atomically create a unique `<name>.tempo` (or `<name> 2.tempo`…) folder; two windows can't get the same one."""
    root.mkdir(parents=True, exist_ok=True)
    n = 1
    while True:
        candidate = root / (f"{name}.tempo" if n == 1 else f"{name} {n}.tempo")
        try:
            candidate.mkdir(exist_ok=False)
            return candidate
        except FileExistsError:
            n += 1


def _song_stamp(path: Path):
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def _try_song_lock(folder: Path) -> tuple:
    """Non-blocking exclusive flock on `<folder>/.huginn-open.lock`: ('ok', fd), ('busy', -1), or ('unsupported', -1)."""
    try:
        import fcntl
        fd = os.open(str(folder / ".huginn-open.lock"), os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    except (ImportError, OSError):
        return ("unsupported", -1)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return ("ok", fd)
    except BlockingIOError:
        os.close(fd)
        return ("busy", -1)
    except OSError:
        os.close(fd)
        return ("unsupported", -1)


def _copy_audio_dir(src_audio: Path, dst_audio: Path) -> dict:
    """Copy a song's audio/ folder into a new copy; returns {filename: original_path} for any files that failed."""
    failed = {}
    if not src_audio.is_dir():
        try:
            dst_audio.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        return failed
    try:
        dst_audio.mkdir(parents=True, exist_ok=True)
    except OSError:
        for item in src_audio.iterdir():
            if item.is_file() and not item.is_symlink():
                failed[item.name] = item.resolve()
        return failed
    for item in src_audio.iterdir():
        if item.is_file() and not item.is_symlink():
            target = dst_audio / item.name
            try:
                os.link(item, target)
            except OSError:
                try:
                    import huginn_store
                    huginn_store.copy_file(item, target, preserve_mode=True, preserve_times=True, verify=False, overwrite=False)
                except OSError:
                    failed[item.name] = item.resolve()
    return failed


class Tempo(QObject):
    changed = Signal()
    clockChanged = Signal()
    pluginsChanged = Signal()
    said = Signal(str, bool)
    tapped = Signal(int)
    _midi_in = Signal(str, int, int)
    _back = Signal(object)

    def __init__(self, demo: bool = False):
        super().__init__()
        self._demo = demo
        self.drag_shelf = huginn_dragout.Shelf(self, demo)
        self.drag_shelf.ready.connect(lambda ticket, urls: huginn_tempo_drag.copied(self, ticket, urls))
        self.drag_shelf.failed.connect(lambda ticket, why: huginn_tempo_drag.not_copied(self, ticket, why))
        self._p = None
        self._folder = None
        self._lock_fd, self._opened_elsewhere, self._seen = -1, False, None
        self._undo, self._redo, self._coalesce = [], [], None
        self._ver = 0                                         # each edit's number (what's kept from the song follows it)
        self._saved_ver = 0
        self._fk_cache, self._peak_cache = {}, {}
        self._pos = 0.0                                       # the playhead, in beats
        self._playing = False
        self._recording = False
        self._rec = None
        self._levels = {}
        self._meter = tg.Meter()
        self._game_busy, self._sfx_seed = "", int(time.time()) & 0xFFFF
        self._sel_track, self._sel_region = "", ""
        self._held = {}
        self._player = Player(self)
        import huginn_tempo_editor as te                       # the sound editor: one recording at a time
        self._editor = te.Editor(self)
        self._editor.finished.connect(self._region_edited)
        self._editor.changed.connect(lambda: self._editor.open and self._playing and self.stop())   # one thing playing at a time
        QTimer.singleShot(2500, lambda: (se.warm_up(), self._warm()))   # scipy and the song's instruments, in the background
        self._save_timer = QTimer(self, singleShot=True, interval=700)
        self._save_timer.timeout.connect(self._write)
        self._clock = QTimer(self, interval=33)
        self._clock.timeout.connect(self._tick)
        self._clock.start()
        self._midi_in.connect(self._midi_event)
        self._pedal, self._sustained = False, set()              # a keyboard's sustain pedal, and the notes it holds
        self._back.connect(lambda fn: fn())
        self._midi_threads = {}                                # device path: its reader
        self._held_at = {}                                     # pitch: when it was struck (a note-off lost holds it)
        self._midi_names = []
        self._midi_timer = QTimer(self, interval=3000)         # keyboards plugged in (and out) while Tempo is open
        self._midi_timer.timeout.connect(self._listen_midi)
        self._mic = None
        self._monitor, self._mon_sink, self._mon_io = False, None, None   # hearing yourself as you record: off till asked
        self._busy = set()                                    # tracks being frozen or bounced
        self._plugins, self._plugin_state = [], "finding" if se.lv2 is not None and se.lv2.available() else "none"
        self._plugin_controls = {}
        if self._plugin_state == "finding":
            se.lv2.on_crash = lambda uri: self._back.emit(lambda: self._plugin_crashed(uri))
            threading.Thread(target=self._find_plugins, daemon=True).start()
        if demo:
            self._demo_song()
        else:
            last = ""
            try:
                st = json.loads((STATE if STATE.exists() else OLD_STATE).read_text(encoding="utf-8"))
                last = st.get("last", "") if isinstance(st, dict) and isinstance(st.get("last", ""), str) else ""
            except (OSError, ValueError):
                pass
            root = self._root()
            if last.endswith(".studio") and not Path(last).exists():   # moved when Studio became Tempo
                last = str(root / Path(last).with_suffix(".tempo").name)
            if last and (Path(last) / "project.json").exists():
                self.openProject(last)
            self._listen_midi()
            self._midi_timer.start()
            self._watch_crashes()

    # ---------------------------------------------------------------- songs on disk
    def _root(self) -> Path:
        music = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.MusicLocation) or Path.home() / "Music")
        root = music / "Tempo"
        old = music / "Studio"                                 # Tempo was called Studio: bring its songs along once
        if not root.exists() and old.is_dir() and any(old.glob("*.studio")):
            try:
                old.rename(root)
                for d in root.glob("*.studio"):
                    d.rename(d.with_suffix(".tempo"))
            except OSError:
                return old
        return root

    def _release_lock(self) -> None:
        if self._lock_fd >= 0:
            try:
                os.close(self._lock_fd)
            except OSError:
                pass
            self._lock_fd = -1

    def _take_lock(self, folder: Path) -> str:
        self._release_lock()
        if self._demo or folder is None or not folder.is_dir():
            return "unsupported"
        status, fd = _try_song_lock(folder)
        if status == "ok":
            self._lock_fd = fd
        return status

    def __del__(self):
        if getattr(self, "_lock_fd", -1) >= 0:
            try:
                os.close(self._lock_fd)
            except OSError:
                pass
            self._lock_fd = -1

    def _write(self) -> None:
        if self._demo or self._folder is None or self._p is None:
            return
        pfile = self._folder / "project.json"
        switched = False
        try:
            if self._opened_elsewhere and self._take_lock(self._folder) != "busy":
                if self._seen is None or _song_stamp(pfile) == self._seen:
                    self._opened_elsewhere = False
            changed_on_disk = self._seen is not None and pfile.exists() and _song_stamp(pfile) != self._seen
            if self._opened_elsewhere or changed_on_disk:
                old_folder = self._folder
                parent = old_folder.parent if os.access(old_folder.parent, os.W_OK) else self._root()
                new_folder = _claim_song_folder(parent, f"{old_folder.stem} (my changes)")
                failed_audio = _copy_audio_dir(old_folder / "audio", new_folder / "audio")
                if failed_audio:
                    def _repoint(val):
                        if isinstance(val, str) and not os.path.isabs(val):
                            parts = Path(val).parts
                            if len(parts) == 2 and parts[0] == "audio" and parts[1] in failed_audio:
                                return str(failed_audio[parts[1]])
                        return val

                    for p in (self._p, *self._undo, *self._redo):           # (Undo mustn't bring back a path the copy hasn't got)
                        for r in p.get("regions") or []:
                            if "file" in r:
                                r["file"] = _repoint(r["file"])
                            for tk in r.get("takes") or []:
                                if "file" in tk:
                                    tk["file"] = _repoint(tk["file"])
                        for t in p.get("tracks") or []:
                            inst = t.get("instrument")
                            if isinstance(inst, dict) and "file" in inst:
                                inst["file"] = _repoint(inst["file"])
                self._folder = new_folder
                self._p["name"] = new_folder.stem
                self._opened_elsewhere = False
                self._take_lock(new_folder)
                pfile = new_folder / "project.json"
                switched = True
                self.said.emit(
                    f"“{old_folder.stem}” is open or was changed in another window. Your version is saved as "
                    f"“{new_folder.stem}”; the original is untouched.",
                    True,
                )
                if failed_audio:
                    n_bad = len(failed_audio)
                    self.said.emit(
                        f"{'One recording' if n_bad == 1 else f'{n_bad} recordings'} couldn't be copied to "
                        f"“{new_folder.stem}”, so {'it still uses' if n_bad == 1 else 'they still use'} the original folder.",
                        True,
                    )
            import huginn_store
            huginn_store.write_json(pfile, self._p, mode=None)
            self._seen = _song_stamp(pfile)
            self._saved_ver = self._ver
            huginn_store.write_json(STATE, {"last": str(self._folder)}, mode=None)
        except OSError as e:
            self.said.emit(f"Couldn't save the song: {e.strerror or e}", True)
            return
        self._mark_open()
        self._tell_signin()
        if switched:
            self.changed.emit()

    def _tell_signin(self) -> None:
        """Tempo's sign-in widget, Current Song (/usr/share/huginn/signin-widgets/huginn.tempo.song.json): the song
        you were last working on. Shown only if you add it in Settings › Sign-In Screen. (At most once a minute: Tempo
        saves as you go.)"""
        now = time.time()
        if now - getattr(self, "_told_signin", 0) < 60 and getattr(self, "_told_song", "") == str(self._folder):
            return
        self._told_signin, self._told_song = now, str(self._folder)
        try:
            import huginn_signin_widgets as sw
            tracks = len((self._p or {}).get("tracks") or [])
            sw.publish("huginn.tempo.song", big=self._folder.stem, small="Pick up where you stopped" + (f" · {tracks} tracks" if tracks > 1 else ""),
                       at=int(now))
        except Exception:                                    # noqa: BLE001  (a widget never gets in the way of a song)
            pass

    def _warm(self) -> None:
        """The song's instruments, made in the background so the first key pressed sounds at once."""
        if self._p is not None and not self._demo:
            se.warm_instruments([t.get("instrument") for t in self._p.get("tracks", []) if t.get("kind") != "audio"])

    def _keep(self) -> None:
        self._ver += 1                                       # (what's worked out from the song is worked out again)
        self._warm()
        self._save_timer.start()
        if self._playing:                                    # the song being played follows edits
            self._restart_player()
        self.changed.emit()
        self.clockChanged.emit()                             # the display too (bar.beat, tempo and signature here)

    def _before(self, coalesce=None) -> None:
        self._ver += 1
        if coalesce is not None and coalesce == self._coalesce and self._undo:
            return
        self._coalesce = coalesce
        self._undo.append(copy.deepcopy(self._p))
        del self._undo[:-100]
        self._redo = []

    def _id(self, prefix: str) -> str:
        return prefix + uuid.uuid4().hex[:8]

    @Slot(result="QVariantList")
    def templates(self) -> list:
        return [{"id": k, "name": v[0], "about": v[1]} for k, v in TEMPLATES.items()]

    @Slot(str, str)
    def newProject(self, template: str, name: str) -> None:
        name = (name or "").strip() or "My Song"
        name = re.sub(r"\s+", " ", re.sub(r"[\\/:*?\"<>|]+", " ", name)).strip() or "My Song"
        if self._p is not None:
            self.stop()                                          # (the song playing or recording ends first: not into this one)
        p = {"version": 1, "name": name, "tempo": 110, "sig": [4, 4], "key": 0, "mode": "major", "metronome": False, "countIn": 1,
             "cycle": {"on": False, "start": 0, "end": 16}, "tracks": [], "regions": [], "master": {"volume": 0, "room": 1.8, "effects": []}}
        self._p = p
        self._ver += 1
        for kind, inst, tname in TEMPLATES.get(template, TEMPLATES["empty"])[2]:
            self._add_track(kind, inst, tname)
        if template not in ("empty", "voice"):                # something to hear straight away
            for t in self._p["tracks"]:
                if t["kind"] == "drummer":
                    self._p["regions"].append(self._drummer_region(t, 0, 16))
        if not self._demo:
            root = self._root()
            self._release_lock()
            folder = _claim_song_folder(root, name)
            self._folder = folder
            (folder / "audio").mkdir(parents=True, exist_ok=True)
            self._p["name"] = folder.stem
            self._opened_elsewhere = False
            self._seen = None
            self._take_lock(folder)
        self._undo, self._redo, self._pos = [], [], 0.0
        self._sel_track = self._p["tracks"][0]["id"] if self._p["tracks"] else ""
        self._sel_region = ""
        self._write()
        self._warm()
        self.changed.emit()
        self.clockChanged.emit()

    @Slot(str)
    def openProject(self, path: str) -> None:
        path = QUrl(path).toLocalFile() if path.startswith("file:") else path
        folder = Path(path)
        pfile = folder / "project.json"
        try:
            p = se.tidy_project(json.loads(pfile.read_text(encoding="utf-8")))
        except (OSError, ValueError, RecursionError) as e:
            self.said.emit(f"Couldn't open that song: {e}", True)
            return
        if self._save_timer.isActive():
            self._save_timer.stop()
            self._write()
        self.stop()                                          # (the song playing or recording ends first: not into this one)
        self._p = p
        self._ver += 1
        self._saved_ver = self._ver
        self._folder = folder
        self._undo, self._redo, self._pos = [], [], 0.0
        self._sel_track = self._p["tracks"][0]["id"] if self._p.get("tracks") else ""
        self._sel_region = ""
        self._opened_elsewhere = False
        self._seen = _song_stamp(pfile)
        if not self._demo:
            if self._take_lock(folder) == "busy":
                self._opened_elsewhere = True
                self.said.emit(
                    f"“{folder.stem}” is already open in another window. "
                    "Edits made here will be saved as a separate copy so the other window's work isn't overwritten.",
                    True,
                )
            else:
                try:
                    import huginn_store
                    huginn_store.write_json(STATE, {"last": str(self._folder)}, mode=None)
                except OSError:
                    pass
                self._mark_open()
                self._tell_signin()
        self._warm()
        self.changed.emit()
        self.clockChanged.emit()

    @Slot(result="QVariantList")
    def songs(self) -> list:
        root = self._root()
        if self._demo:
            return [{"path": "/demo/Northern Lights.tempo", "name": "Northern Lights", "when": "Today, 09:12", "tracks": 6},
                    {"path": "/demo/Fjord Morning.tempo", "name": "Fjord Morning", "when": "Yesterday", "tracks": 4},
                    {"path": "/demo/Raven Beat.tempo", "name": "Raven Beat", "when": "10 Nov", "tracks": 5}]
        out = []
        if root.is_dir():
            for d in sorted(root.glob("*.tempo"), key=lambda q: -q.stat().st_mtime):
                try:
                    p = json.loads((d / "project.json").read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if not isinstance(p, dict) or not isinstance(p.get("tracks", []), list):
                    continue
                out.append({"path": str(d), "name": d.stem, "when": time.strftime("%-d %b, %H:%M", time.localtime(d.stat().st_mtime)), "tracks": len(p.get("tracks", []))})
        return out

    @Slot(str)
    def rename(self, name: str) -> None:
        name = re.sub(r"\s+", " ", re.sub(r"[\\/:*?\"<>|]+", " ", name or "")).strip()[:120].strip()
        if not name or self._p is None:
            return
        if not self._demo and self._folder is not None:
            if self._opened_elsewhere:
                self.said.emit("This song is open in another window, so it can't be renamed here.", True)
                return
            target = self._folder.with_name(f"{name}.tempo")
            if target.exists():
                self.said.emit("There's a song with that name already.", True)
                return
            old = self._folder
            self._release_lock()
            try:
                os.replace(old, target)
            except OSError as err:
                self._take_lock(old)
                self.said.emit(f"Couldn't rename it: {err.strerror or err}", True)
                return
            self._folder = target
            self._take_lock(target)
        self._p["name"] = name
        self._keep()

    # ---------------------------------------------------------------- what the window sees
    def _track_view(self, t: dict) -> dict:
        regions = []
        for r in self._p.get("regions", []):
            if r["track"] != t["id"]:
                continue
            v = {"id": r["id"], "start": r["start"], "length": r["length"], "loops": int(r.get("loops", 1)), "kind": r.get("kind", "midi"),
                 "name": r.get("name") or t["name"], "muted": bool(r.get("muted")), "takes": len(r.get("takes") or []), "take": int(r.get("take", 0)),
                 "comp": r.get("comp") or []}
            if r.get("kind") == "audio":
                v.update(gain=float(r.get("gain", 0)), fadeIn=float(r.get("fadeIn", 0)), fadeOut=float(r.get("fadeOut", 0)), reverse=bool(r.get("reverse")),
                         transpose=float(r.get("transpose", 0)), follow=bool(r.get("follow")))
                v["peaks"] = self._peaks(r, r.get("file", ""), max(16, int(r["length"] * 8))) or r.get("demoPeaks", [])
            else:
                notes = r.get("notes") or []
                v["notes"] = [[n["t"], n["d"], n["p"]] for n in notes[:600]]
                ps = [n["p"] for n in notes] or [60]
                v["low"], v["high"] = min(ps), max(ps)
            regions.append(v)
        inst = se.settings(t.get("instrument") or {"id": "grand"})
        members = [o["id"] for o in self._p.get("tracks", []) if o.get("output") == t["id"]] if t["kind"] == "stack" else []
        summary = [[r["start"], r["length"] * max(1, int(r.get("loops", 1)))] for r in self._p.get("regions", []) if r["track"] in members]
        name = inst.get("name", "")
        if inst.get("engine") == "sampler":
            name = f"Sampler · {inst.get('sound') or 'drop a sound'}"
        return {**{k: v for k, v in t.items() if k not in ("automation",)}, "regions": regions, "instName": name if t["kind"] != "stack" else ("1 track" if len(members) == 1 else f"{len(members)} tracks"),
                "family": self._plugin_family(t.get("instrument") or {}) or inst.get("family", ""), "automation": t.get("automation") or {}, "colour": t.get("colour") or COLOURS.get(t["kind"], "#4FA3FF"),
                "output": t.get("output", ""), "members": members, "summary": summary, "open": t.get("open", True), "lane": t.get("lane", "volume"),
                "midiFx": t.get("midiFx") or {}, "outputName": (self._t(t.get("output", "")) or {}).get("name", ""),
                "frozenState": ("busy" if t["id"] in self._busy else "" if not t.get("frozen") else
                                "on" if (t.get("frozen") or {}).get("key") == self._freeze_key(t) else "stale"),
                "hidden": bool(t.get("output") and not (self._t(t["output"]) or {}).get("open", True))}

    def _freeze_key(self, t: dict) -> str:
        """se.freeze_key, worked out once per edit (the track list is read again on every change, and the key hashes
        the track's whole content and stats its files)."""
        k = (self._ver, t["id"])
        if k not in self._fk_cache:
            if len(self._fk_cache) > 256:
                self._fk_cache.clear()
            self._fk_cache[k] = se.freeze_key(self._p, t, self._folder)
        return self._fk_cache[k]

    def _peaks(self, r: dict, file: str, count: int) -> list:
        """A recording's shape as the region plays it: from its offset, reversed, and stretched to the tempo. Kept by
        everything it depends on (the file as it is on disk included): worked out again on every read of the tracks
        before, for every sound region, which slowed every change in a long song."""
        if self._demo:
            return []
        path = file
        if self._folder and not os.path.isabs(path):
            path = str(self._folder / path)
        try:
            st = os.stat(path)
        except OSError:
            return []
        tempo = float(self._p.get("tempo", 120))
        key = (path, st.st_size, st.st_mtime_ns, r.get("reverse"), r.get("follow"), r.get("srcTempo"), tempo, r.get("offset"), r.get("length"), count)
        if key in self._peak_cache:
            return self._peak_cache[key]
        if len(self._peak_cache) > 512:
            self._peak_cache.clear()
        self._peak_cache[key] = got = self._peaks_now(r, path, count)
        return got

    def _peaks_now(self, r: dict, path: str, count: int) -> list:
        a = se.load_audio(path)
        if not a.size:
            return []
        if r.get("reverse"):
            a = a[::-1]
        tempo = float(self._p.get("tempo", 120))
        ratio = float(r.get("srcTempo") or tempo) / tempo if r.get("follow") else 1.0
        off = int(float(r.get("offset", 0)) * se.SR)
        seg = a[off:off + int(se.beats_to_s(float(r["length"]), tempo) * se.SR / ratio)]
        return se.peaks(seg, count) if seg.size else []

    hasSong = Property(bool, lambda self: self._p is not None, notify=changed)
    songId = Property(str, lambda self: str(self._folder or "") if self._p is not None else "", notify=changed)   # which song is open
    openedElsewhere = Property(bool, lambda self: self._opened_elsewhere, notify=changed)
    editor = Property(QObject, lambda self: self._editor, constant=True)
    song = Property("QVariantMap", lambda self: {k: v for k, v in (self._p or {}).items() if k not in ("tracks", "regions")}, notify=changed)
    tracks = Property("QVariantList", lambda self: [self._track_view(t) for t in (self._p or {}).get("tracks", [])], notify=changed)
    position = Property(float, lambda self: self._pos, notify=clockChanged)
    playing = Property(bool, lambda self: self._playing, notify=changed)
    recording = Property(bool, lambda self: self._recording, notify=changed)
    monitor = Property(bool, lambda self: self._monitor, notify=changed)

    @Slot(bool)
    def setMonitor(self, on: bool) -> None:
        """Hear the microphone in your headphones as you record it (with speakers it would howl, so it's off until
        asked for, and says so). Its own small output, apart from the song's, so it comes back quickly."""
        self._monitor = bool(on)
        if self._monitor:
            self.said.emit("You'll hear the microphone as you record: use headphones, or it will howl.", False)
        elif self._mon_sink is not None:
            self._stop_monitor()
        self.changed.emit()

    def _start_monitor(self, fmt) -> None:
        try:
            out = QMediaDevices.defaultAudioOutput()
            if out.isNull() or not out.isFormatSupported(fmt):
                self.said.emit("You can't hear yourself on this output (it won't play 48 kHz mono); the take still records.", True)
                return
            self._mon_sink = QAudioSink(out, fmt, self)
            self._mon_sink.setBufferSize(4 * 1024)            # (about 20 ms: what you hear is late by no more)
            self._mon_io = self._mon_sink.start()
        except Exception:                                    # noqa: BLE001  (hearing yourself is a help; the take is what matters)
            self._mon_sink = self._mon_io = None

    def _stop_monitor(self) -> None:
        if self._mon_sink is not None:
            self._mon_sink.stop()
        self._mon_sink = self._mon_io = None

    def _mic_read(self, io) -> None:
        data = bytes(io.readAll())
        if self._rec:
            self._rec["bytes"].extend(data)
        if self._mon_io is not None and data:
            free = self._mon_sink.bytesFree()                 # (never queued behind: what doesn't fit now is dropped)
            if free >= 4:
                self._mon_io.write(data[-(free - free % 4):] if len(data) > free else data)
    levels = Property("QVariantMap", lambda self: self._levels, notify=clockChanged)
    selectedTrack = Property(str, lambda self: self._sel_track, notify=changed)
    selectedRegion = Property(str, lambda self: self._sel_region, notify=changed)
    canUndo = Property(bool, lambda self: bool(self._undo), notify=changed)
    canRedo = Property(bool, lambda self: bool(self._redo), notify=changed)
    hasSound = Property(bool, lambda self: self._player.device, constant=True)
    noteNames = Property("QVariantList", lambda self: [se.note_name(p) for p in range(128)], constant=True)
    drumNames = Property("QVariantMap", lambda self: {str(k): v for k, v in se.DRUM_NAMES.items()}, constant=True)
    kitRows = Property("QVariantList", lambda self: se.KIT_ROWS, constant=True)
    effectKinds = Property("QVariantList", lambda self: [{"id": k, "name": v[0], "defaults": v[2]} for k, v in se.EFFECTS.items()], constant=True)

    @Property("QVariantList", constant=True)
    def instruments(self):
        return [{"id": k, "name": v["name"], "family": v["family"], "kit": v.get("engine") == "kit"} for k, v in se.INSTRUMENTS.items() if k != "sampler"]

    @Property("QVariantList", constant=True)
    def loops(self):
        return [{"id": i, "name": n, "family": f, "instrument": inst, "bars": b} for i, n, f, inst, _s, b in se.LOOPS]

    @Property(str, notify=clockChanged)
    def clock(self):
        """Bar.beat as the display shows it, and the time."""
        if self._p is None:
            return "1.1"
        bar, beat = self._mm().where(self._pos)
        return f"{bar}.{beat}"

    @Property(str, notify=clockChanged)
    def time(self):
        if self._p is None:
            return "0:00.0"
        s = self._tm().seconds(self._pos)
        return f"{int(s // 60)}:{s % 60:04.1f}"

    @Property(float, notify=changed)
    def length(self):
        return se.song_length(self._p or {})

    def _t(self, tid: str) -> dict:
        return next((t for t in (self._p or {}).get("tracks", []) if t["id"] == tid), None)

    def _r(self, rid: str) -> dict:
        return next((r for r in (self._p or {}).get("regions", []) if r["id"] == rid), None)

    @Slot(str, result="QVariantMap")
    def region(self, rid: str) -> dict:
        """One region with its notes, for the editors."""
        if self._p is None:                                         # no song is open
            return {}
        r = self._r(rid)
        if not r:
            return {}
        t = self._t(r["track"]) or {}
        kit = se.settings(t.get("instrument") or {}).get("engine") == "kit"
        views = []
        for k, tk in enumerate(r.get("takes") or []):            # each take, small, for picking and comping
            if r.get("kind") == "audio":
                views.append({"name": tk.get("name", f"Take {k + 1}"), "peaks": self._peaks(r, tk.get("file", ""), max(16, int(r["length"] * 8))) or tk.get("demoPeaks", [])})
            else:
                ns = tk.get("notes") or []
                ps = [n["p"] for n in ns] or [60]
                views.append({"name": tk.get("name", f"Take {k + 1}"), "notes": [[n["t"], n["d"], n["p"]] for n in ns], "low": min(ps), "high": max(ps)})
        return {**r, "notes": [dict(n, i=i) for i, n in enumerate(r.get("notes") or [])], "kit": kit, "trackKind": t.get("kind", ""),
                "colour": self._track_view(t)["colour"] if t else "", "takeViews": views, "comp": r.get("comp") or [], "take": int(r.get("take", 0)),
                "span": self._tm().clock(float(r["start"]))(float(r["length"])),
                "tuneTargets": [round(se.tune_target(n, r["tune"], int(self._p.get("key", 0)), self._p.get("mode", "major")), 3) for n in (r.get("tune") or {}).get("notes", [])],
                "finding": rid in self._busy, "drumming": f"drums:{rid}" in self._busy, "chording": f"chords:{rid}" in self._busy}

    @Slot(str, result="QVariantList")
    def smartControls(self, tid: str) -> list:
        if self._p is None:                                         # no song is open
            return []
        t = self._t(tid)
        if not t:
            return []
        inst = t.get("instrument") or {}
        if inst.get("id") == "plugin":                        # a plugin instrument: its first dozen knobs
            params = inst.get("params") or {}
            return [{"key": "param:" + c["symbol"], "name": c["name"], "low": c["min"], "high": c["max"], "value": float(params.get(c["symbol"], c["default"]))}
                    for c in self.pluginControls(inst.get("uri", "")) if not c["toggle"] and not c["choices"]][:12]
        s = se.settings(t.get("instrument") or {})
        out = []
        for key, name, lo, hi in se.SMART.get(s.get("engine", "sub"), []):
            if key.startswith("bar"):
                value = float(s.get(key, (s.get("bars") or [0] * 8)[int(key[3:])]))
            else:
                value = float(s.get(key, {"tune": 0, "decay": 1, "punch": 0.5, "tone": 0}.get(key, lo)))
            out.append({"key": key, "name": name, "low": lo, "high": hi, "value": value})
        return out

    # ---------------------------------------------------------------- the song's settings
    @Slot(str, "QVariant")
    def setSong(self, key: str, value) -> None:
        if self._p is None:
            return
        value = value.toVariant() if hasattr(value, "toVariant") else value
        if key == "tempo":
            value = round(max(40.0, min(240.0, float(value))), 1)
        elif key == "key":
            value = int(value) % 12
        elif key == "mode":
            if value not in ("major", "minor"):
                return
        elif key == "sig":
            value = [int(value[0]), int(value[1])]
        elif key not in ("metronome", "countIn", "cycle"):
            return
        self._before(("song", key))
        self._p[key] = value
        if key in ("key", "mode", "sig"):                    # loops and drummers follow the song
            self._refresh_generated()
        self._keep()
        self.clockChanged.emit()

    @Slot(str, "QVariant")
    def setMaster(self, key: str, value) -> None:
        if self._p is None:
            return
        if not isinstance(value, (list, dict)):
            try:
                value = float(value)
            except (TypeError, ValueError):
                return
        self._before(("master", key))
        self._p.setdefault("master", {})[key] = value
        self._keep()

    # ---------------------------------------------------------------- tempo and time-signature changes
    @Property(float, notify=clockChanged)
    def tempoNow(self):
        """The tempo where the playhead is (the song's own tempo when it never changes)."""
        return round(self._tm().tempo_at(self._pos), 1) if self._p else 120.0

    @Property("QVariantList", notify=clockChanged)
    def sigNow(self):
        return list(self._mm().sig_at(self._pos)) if self._p else [4, 4]

    @Slot(float, float, result="QVariantList")
    @finite
    def bars(self, b0: float, b1: float) -> list:
        """The bar lines between two beats: [beat, its number, its signature where it changes (else "")]."""
        if self._p is None:
            return []
        out, last = [], None
        for b, n, sig in self._mm().bars(max(0.0, min(100000.0, b1))):
            mark = f"{sig[0]}/{sig[1]}" if (last is not None and list(sig) != last) else ""
            last = list(sig)
            if b >= b0 - 1e-6:
                out.append([b, n, mark])
        return out

    @Slot(float, float, int, result="QVariantList")
    @finite
    def tempoCurve(self, b0: float, b1: float, steps: int) -> list:
        """[beat, bpm] along the song, for drawing the tempo line."""
        if self._p is None or steps < 2:
            return []
        steps = min(int(steps), 4000)                               # (more points than a screen has dots is only waiting)
        tm = self._tm()
        pts = sorted({max(0.0, b0 + (b1 - b0) * k / (steps - 1)) for k in range(steps)} | {p[0] for p in tm.pts if b0 <= p[0] <= b1}
                     | {p[0] - 1e-4 for p in tm.pts if b0 <= p[0] - 1e-4 <= b1})
        return [[b, round(tm.tempo_at(b), 2)] for b in pts]

    @Slot(float)
    @finite
    def setTempoHere(self, bpm: float) -> None:
        """The tempo display: changes the tempo playing where the playhead is (a change's, or the song's own)."""
        if self._p is None:                                         # no song is open
            return
        changes = (self._p or {}).get("tempoChanges") or []
        here = [i for i, c in enumerate(changes) if float(c["beat"]) <= self._pos + 1e-6]
        if here:
            self.setTempoChange(here[-1], "bpm", bpm)
        else:
            self.setSong("tempo", bpm)

    @Slot(float, result=int)
    @finite
    def addTempoChange(self, beat: float) -> int:
        """A tempo change at a beat (the nearest), at the tempo already there; its place in the list."""
        if self._p is None:
            return -1
        beat = round(max(1.0, float(beat)))
        changes = self._p.setdefault("tempoChanges", [])
        if any(abs(float(c["beat"]) - beat) < 1e-6 for c in changes):
            return next(i for i, c in enumerate(changes) if abs(float(c["beat"]) - beat) < 1e-6)
        self._before()
        changes.append({"beat": beat, "bpm": round(self._tm().tempo_at(beat), 1), "glide": False})
        changes.sort(key=lambda c: float(c["beat"]))
        self._keep()
        return next(i for i, c in enumerate(changes) if abs(float(c["beat"]) - beat) < 1e-6)

    @Slot(int, str, "QVariant", result=int)
    def setTempoChange(self, index: int, key: str, value) -> int:
        """Change one tempo change; its place in the list afterwards (moved past another, the list is in order again)."""
        if self._p is None:                                         # no song is open
            return -1
        changes = (self._p or {}).get("tempoChanges") or []
        if not 0 <= index < len(changes) or key not in ("bpm", "beat", "glide"):
            return -1
        value = value.toVariant() if hasattr(value, "toVariant") else value
        self._before(("tempoChange", index, key))
        c = changes[index]
        if key == "bpm":
            c["bpm"] = round(max(20.0, min(400.0, float(value))), 1)
        elif key == "glide":
            c["glide"] = bool(value)
        else:
            beat = round(max(1.0, float(value)) * 4) / 4      # moved along: on a sixteenth, never onto another change
            if not any(abs(float(o["beat"]) - beat) < 1e-6 for o in changes if o is not c):
                c["beat"] = beat
                changes.sort(key=lambda x: float(x["beat"]))
        self._keep()
        return next(i for i, o in enumerate(changes) if o is c)

    @Slot(int)
    def removeTempoChange(self, index: int) -> None:
        if self._p is None:                                         # no song is open
            return
        changes = (self._p or {}).get("tempoChanges") or []
        if 0 <= index < len(changes):
            self._before()
            changes.pop(index)
            self._keep()

    @Slot(float, int, int)
    @finite
    def setSignatureAt(self, beat: float, num: int, den: int) -> None:
        """The time signature from the bar a beat is in onwards (the song's own from the first bar)."""
        if self._p is None or not (1 <= int(num) <= 32 and int(den) in (1, 2, 4, 8, 16, 32)):
            return
        at = self._bar_at(max(0.0, float(beat)))
        self._before()
        if at < 1e-6:
            self._p["sig"] = [int(num), int(den)]
        else:
            changes = [c for c in self._p.get("sigChanges") or [] if abs(float(c["beat"]) - at) > 1e-6]
            changes.append({"beat": at, "sig": [int(num), int(den)]})
            self._p["sigChanges"] = sorted(changes, key=lambda c: float(c["beat"]))
        self._keep()

    @Slot(float)
    @finite
    def removeSignatureAt(self, beat: float) -> None:
        if self._p is None:                                         # no song is open
            return
        changes = (self._p or {}).get("sigChanges") or []
        keep = [c for c in changes if abs(float(c["beat"]) - float(beat)) > 1e-6]
        if len(keep) != len(changes):
            self._before()
            self._p["sigChanges"] = keep
            self._keep()

    # ---------------------------------------------------------------- tracks
    def _add_track(self, kind: str, inst: str, name: str = "") -> dict:
        inst = inst or {"audio": "", "drummer": "drums"}.get(kind, "grand")
        info = se.INSTRUMENTS.get(inst, {})
        t = {"id": self._id("t"), "kind": kind, "name": name or (info.get("name") if kind != "audio" else "Audio"),
             "instrument": {"id": inst} if inst else {}, "volume": -3.0, "pan": 0.0, "mute": False, "solo": False, "arm": False,
             "reverb": 0.15 if kind != "drummer" else 0.08, "echo": 0.0, "effects": [{"kind": "eq", "params": {}, "on": True}, {"kind": "comp", "params": {}, "on": kind != "instrument"}],
             "automation": {}}
        if kind == "drummer":
            t["drummer"] = {"style": "pop" if inst != "electronic" else "house", "complexity": 0.5, "loudness": 0.55, "fills": 0.4}
        self._p["tracks"].append(t)
        return t

    @Slot(str, str, result=str)
    def addTrack(self, kind: str, inst: str) -> str:
        if self._p is None:
            return ""
        self._before()
        t = self._add_track(kind, inst)
        if kind == "drummer":
            self._p["regions"].append(self._drummer_region(t, 0, max(8, int(se.song_length(self._p) // int(self._p["sig"][0])) or 8)))
        self._sel_track = t["id"]
        self._keep()
        return t["id"]

    @Slot(str)
    def removeTrack(self, tid: str) -> None:
        if self._p is None:
            return
        self._before()
        for o in self._p["tracks"]:                            # taking a stack away keeps its tracks
            if o.get("output") == tid:
                o.pop("output", None)
            for f in o.get("effects", []):                    # and nothing listens for a track that's gone
                if (f.get("params") or {}).get("key") == tid:
                    f["params"].pop("key")
        self._p["tracks"] = [t for t in self._p["tracks"] if t["id"] != tid]
        self._p["regions"] = [r for r in self._p["regions"] if r["track"] != tid]
        if self._sel_track == tid:
            self._sel_track = self._p["tracks"][0]["id"] if self._p["tracks"] else ""
        self._keep()

    # ---------------------------------------------------------------- freezing and bouncing
    def _render_track_then(self, tid: str, what: str, done) -> None:
        """Draw a track's own sound in the background, then `done(audio)` here."""
        if self._p is None or self._t(tid) is None or tid in self._busy:
            return
        self._busy.add(tid)
        self.changed.emit()
        snap = json.loads(json.dumps(self._p))
        self.said.emit(f"{what}…", False)

        def work():
            try:
                audio = se.render_track(snap, tid, self._folder)
            except Exception as e:                            # noqa: BLE001
                audio, err = None, str(e)
            else:
                err = ""

            def finish():
                self._busy.discard(tid)
                if audio is None:
                    self.said.emit(f"Couldn't do that: {err}", True)
                else:
                    done(audio, snap)
                self.changed.emit()
            self._back.emit(finish)
        threading.Thread(target=work, daemon=True).start()

    def _sound_file(self, sub: str, stem: str, audio) -> str:
        folder = (self._folder / sub) if self._folder else self._unsaved() / sub
        folder.mkdir(parents=True, exist_ok=True)
        f = folder / f"{stem}.wav"
        se.write_wav(str(f), audio, 24)
        return f"{sub}/{f.name}" if self._folder else str(f)

    @Slot(str)
    def freezeTrack(self, tid: str) -> None:
        """Freeze: the track's instrument and effects drawn once, played from the file (light on the computer)."""
        if self._p is None:                                         # no song is open
            return
        t = self._t(tid)
        if t is None or t["kind"] == "stack":
            return

        def done(audio, snap):
            t2 = self._t(tid)
            if t2 is None:
                return
            key = se.freeze_key(snap, next(x for x in snap["tracks"] if x["id"] == tid), self._folder)
            file = self._sound_file("freeze", f"{tid}-{key[:10]}", audio)
            self._before()
            t2["frozen"] = {"file": file, "key": key}
            self._keep()
            self.said.emit(f"{t2['name']} is frozen: it plays from a recording of itself until you change it.", False)
        self._render_track_then(tid, "Freezing", done)

    @Slot(str)
    def unfreezeTrack(self, tid: str) -> None:
        if self._p is None:                                         # no song is open
            return
        t = self._t(tid)
        if t is not None and t.get("frozen"):
            self._before()
            t.pop("frozen")
            self._keep()

    @Slot(str)
    def bounceTrack(self, tid: str) -> None:
        """Bounce in place: the track's sound (instrument and effects) on a new audio track; the original is muted."""
        if self._p is None:                                         # no song is open
            return
        t = self._t(tid)
        if t is None or t["kind"] == "stack":
            return

        def done(audio, snap):
            src = self._t(tid)
            if src is None or not len(audio):
                return
            file = self._sound_file("audio", f"{re.sub(r'[^A-Za-z0-9]+', '-', src['name']).strip('-') or 'bounce'}-bounced-{uuid.uuid4().hex[:6]}", audio)
            tm = self._tm()
            self._before()
            nt = self._add_track("audio", "", f"{src['name']} (bounced)")
            nt["effects"] = [dict(f, on=False) if f.get("kind") in ("eq", "comp") else f for f in nt["effects"]]
            for k in ("volume", "pan", "reverb", "echo", "output"):
                if k in src:
                    nt[k] = src[k]
            tracks = self._p["tracks"]                     # beside the original
            tracks.insert(tracks.index(src) + 1, tracks.pop(tracks.index(nt)))
            self._p["regions"].append({"id": self._id("r"), "track": nt["id"], "start": 0.0, "length": round(tm.beat(len(audio) / se.SR), 4),
                                       "kind": "audio", "file": file, "offset": 0.0, "gain": 0.0, "name": f"{src['name']} (bounced)",
                                       "srcTempo": tm.tempo_at(0)})
            src["mute"] = True
            self._sel_track = nt["id"]
            self._keep()
            self.said.emit(f"Bounced {src['name']} to a sound on its own track (the original is muted).", False)
        self._render_track_then(tid, "Bouncing", done)

    @Slot(str, int)
    def moveTrack(self, tid: str, to: int) -> None:
        if self._p is None:
            return
        tr = self._p["tracks"]
        i = next((k for k, t in enumerate(tr) if t["id"] == tid), -1)
        if i >= 0 and 0 <= to < len(tr) and to != i:
            self._before()
            tr.insert(to, tr.pop(i))
            self._keep()

    @Slot(str, str, "QVariant")
    def setTrack(self, tid: str, key: str, value) -> None:
        if self._p is None:                                         # no song is open
            return
        t = self._t(tid)
        if not t or key not in ("name", "volume", "pan", "mute", "solo", "arm", "reverb", "echo", "colour", "lane", "open"):
            return
        value = value.toVariant() if hasattr(value, "toVariant") else value
        if key == "volume":
            value = round(max(-60.0, min(6.0, float(value))), 1)
        elif key == "pan":
            value = round(max(-1.0, min(1.0, float(value))), 2)
        elif key in ("reverb", "echo"):
            value = round(max(0.0, min(1.0, float(value))), 2)
        elif key == "name":                                   # (a name is words: nothing else shows in the window)
            value = str(value if value is not None else "")[:80].strip() or t.get("name", "Track")
        elif key in ("mute", "solo", "arm", "open"):
            value = bool(value)
        self._before(("track", tid, key) if key in ("volume", "pan", "reverb", "echo") else None)
        t[key] = value
        if key == "arm" and value:                           # one armed track at a time, like a tape machine
            for o in self._p["tracks"]:
                if o is not t:
                    o["arm"] = False
        self._keep()

    @Slot(str)
    def selectTrack(self, tid: str) -> None:
        self._sel_track = tid
        self.changed.emit()

    @Slot(str, str)
    def setInstrument(self, tid: str, inst: str) -> None:
        if self._p is None:                                         # no song is open
            return
        t = self._t(tid)
        if not t or inst not in se.INSTRUMENTS:
            return
        self._before()
        t["instrument"] = {"id": inst}
        if t["kind"] == "audio":
            t["kind"] = "instrument"
        if t["name"] in [v["name"] for v in se.INSTRUMENTS.values()] or not t["name"]:
            t["name"] = se.INSTRUMENTS[inst]["name"]
        self._keep()

    @Slot(str, str, float)
    @finite
    def setSmart(self, tid: str, key: str, value: float) -> None:
        if self._p is None:                                         # no song is open
            return
        t = self._t(tid)
        if not t:
            return
        if key.startswith("param:"):                         # a plugin instrument's knob
            self.setPluginParam(tid, -1, key[6:], value)
            return
        self._before(("smart", tid, key))
        t.setdefault("instrument", {"id": "grand"})[key] = round(float(value), 4)
        self._keep()

    @Slot(str, str)
    def addEffect(self, tid: str, kind: str) -> None:
        if self._p is None:                                         # no song is open
            return
        t = self._t(tid) if tid != "master" else self._p.setdefault("master", {})
        if t is None or kind not in se.EFFECTS:
            return
        self._before()
        t.setdefault("effects", []).append({"kind": kind, "params": {}, "on": True})
        self._keep()

    @Slot(str, int, str, "QVariant")
    def setEffect(self, tid: str, index: int, key: str, value) -> None:
        if self._p is None:                                         # no song is open
            return
        t = self._t(tid) if tid != "master" else self._p.get("master", {})
        fx = (t or {}).get("effects", [])
        if not 0 <= index < len(fx):
            return
        value = value.toVariant() if hasattr(value, "toVariant") else value
        self._before(("fx", tid, index, key))
        if key == "on":
            fx[index]["on"] = bool(value)
        else:
            fx[index].setdefault("params", {})[key] = value
        self._keep()

    @Slot(str, int)
    def removeEffect(self, tid: str, index: int) -> None:
        if self._p is None:                                         # no song is open
            return
        t = self._t(tid) if tid != "master" else self._p.get("master", {})
        if t and 0 <= index < len(t.get("effects", [])):
            self._before()
            t["effects"].pop(index)
            auto = {}
            for k, v in (t.get("automation") or {}).items():    # lines drawn for it go; later effects' lines move up
                b = k.split(".")
                if len(b) == 3 and b[0] == "fx" and b[1].isdigit():
                    i = int(b[1])
                    if i == index:
                        continue
                    if i > index:
                        k = f"fx.{i - 1}.{b[2]}"
                auto[k] = v
            t["automation"] = auto
            if t.get("lane", "").startswith("fx."):
                t["lane"] = "volume"
            self._keep()

    @Slot(str, result="QVariantList")
    def effectsOf(self, tid: str) -> list:
        if self._p is None:                                         # no song is open
            return []
        t = self._t(tid) if tid != "master" else (self._p or {}).get("master", {})
        out = []
        for f in (t or {}).get("effects", []):
            if f["kind"] == "plugin":
                params = {c["symbol"]: c["default"] for c in self.pluginControls(f.get("uri", ""))}
                params.update(f.get("params") or {})
                info = self._plugin_info(f.get("uri", ""))
                out.append({"kind": "plugin", "name": f.get("name") or info.get("name", "Plugin"), "on": f.get("on", True), "params": params,
                            "uri": f.get("uri", ""), "category": info.get("category", ""), "author": info.get("author", ""),
                            "missing": self._plugin_state == "ready" and not info})
                continue
            params = dict(se.EFFECTS.get(f["kind"], ("", None, {}))[2])
            params.update(f.get("params") or {})
            out.append({"kind": f["kind"], "name": se.EFFECTS.get(f["kind"], ("?",))[0], "on": f.get("on", True), "params": params})
        return out

    # ---------------------------------------------------------------- plugins (LV2: huginn_tempo_lv2)
    def _find_plugins(self) -> None:
        """(A thread.) What's installed, from the list kept between starts or a fresh scan when something changed."""
        try:
            found = se.lv2.catalogue()
            se.lv2.HOST.loaded()                               # read once now, so the first plugin played doesn't wait
        except Exception:                                     # noqa: BLE001
            found = []

        def done():
            self._plugins, self._plugin_state = found, "ready"
            self.pluginsChanged.emit()
            self.changed.emit()
        self._back.emit(done)

    def _plugin_crashed(self, uri: str) -> None:
        """A plugin crashed (or hung) while playing: its host process was stopped, and it's turned off from now on."""
        name = next((d["name"] for d in self._plugins if d.get("uri") == uri), "") or uri.rsplit("/", 1)[-1].rsplit("#", 1)[-1]
        self._plugins = [d for d in self._plugins if d.get("uri") != uri]
        self.pluginsChanged.emit()
        self.said.emit(f"The plugin {name[:60]} stopped working, so it's turned off and its track plays without it. "
                       "Tempo kept going.", True)

    plugins = Property("QVariantList", lambda self: self._plugins, notify=pluginsChanged)
    pluginState = Property(str, lambda self: self._plugin_state, notify=pluginsChanged)

    @Property("QVariantList", notify=pluginsChanged)
    def pluginInstruments(self):
        return [{"id": "plugin:" + d["uri"], "uri": d["uri"], "name": d["name"], "family": "Plugins", "kit": "drum" in d["name"].lower() or "percussion" in d["name"].lower()}
                for d in self._plugins if d["kind"] == "instrument"]

    @staticmethod
    def _plugin_family(inst: dict) -> str:
        """A plugin instrument's family: a kit's is Drums (written in the drum grid, General MIDI's drum notes), else Plugins."""
        if inst.get("id") != "plugin":
            return ""
        name = (inst.get("name") or "").lower()
        return "Drums" if "drum" in name or "percussion" in name else "Plugins"

    @Slot(str, int, result="QVariantMap")
    def pluginValues(self, tid: str, index: int) -> dict:
        """Where a plugin's knobs are now: an effect's (its place) or the instrument's (-1), defaults filled in."""
        if self._p is None:                                         # no song is open
            return {}
        t = self._t(tid) if tid != "master" else (self._p or {}).get("master", {})
        if not t:
            return {}
        target = t.get("instrument") if index < 0 else ((t.get("effects") or [])[index] if 0 <= index < len(t.get("effects") or []) else None)
        if not target:
            return {}
        out = {c["symbol"]: c["default"] for c in self.pluginControls(target.get("uri", ""))}
        out.update(target.get("params") or {})
        return out

    def _plugin_info(self, uri: str) -> dict:
        return next((d for d in self._plugins if d["uri"] == uri), {})

    @Slot(str, result="QVariantList")
    def pluginControls(self, uri: str) -> list:
        if self._p is None:                                         # no song is open
            return []
        if not uri or se.lv2 is None or self._plugin_state != "ready":
            return []
        if uri not in self._plugin_controls:
            try:
                self._plugin_controls[uri] = se.lv2.controls(uri)
            except Exception:                                 # noqa: BLE001
                self._plugin_controls[uri] = []
        return self._plugin_controls[uri]

    @Slot(str, result="QVariantList")
    def pluginPresets(self, uri: str) -> list:
        if self._p is None:                                         # no song is open
            return []
        if not uri or se.lv2 is None or self._plugin_state != "ready":
            return []
        try:
            return [d["name"] for d in se.lv2.presets(uri)]
        except Exception:                                     # noqa: BLE001
            return []

    @Slot(str, str)
    def addPlugin(self, tid: str, uri: str) -> None:
        """A plugin effect at the end of a track's (or a stack's, or the master's) effects."""
        if self._p is None:                                         # no song is open
            return
        t = self._t(tid) if tid != "master" else self._p.setdefault("master", {})
        info = self._plugin_info(uri)
        if t is None or not info or info["kind"] != "effect":
            return
        self._before()
        t.setdefault("effects", []).append({"kind": "plugin", "uri": uri, "name": info["name"], "params": {}, "on": True})
        self._keep()
        self._say_state(info)

    @Slot(str, str)
    def usePluginInstrument(self, tid: str, uri: str) -> None:
        if self._p is None:                                         # no song is open
            return
        t = self._t(tid)
        info = self._plugin_info(uri)
        if not t or not info or info["kind"] != "instrument":
            return
        self._before()
        old = (t.get("instrument") or {}).get("name") or se.INSTRUMENTS.get((t.get("instrument") or {}).get("id", ""), {}).get("name", "")
        t["instrument"] = {"id": "plugin", "uri": uri, "name": info["name"], "params": {}}
        if t["kind"] == "audio":
            t["kind"] = "instrument"
        if not t.get("name") or t["name"] == old or t["name"] in [v["name"] for v in se.INSTRUMENTS.values()]:
            t["name"] = info["name"]
        self._keep()
        self._say_state(info)

    def _say_state(self, info: dict) -> None:
        """A plugin with settings of its own beyond its knobs (LV2 state): Tempo keeps its knobs only, so it's said."""
        if info.get("keepsState"):
            self.said.emit(f"{info['name']} keeps settings of its own (a sound bank, a loaded file) that Tempo can't save "
                           "yet: its knobs are kept, the rest goes back to its defaults when the song opens again.", False)

    @Slot(str, int, str, "QVariant")
    def setPluginParam(self, tid: str, index: int, symbol: str, value) -> None:
        """A plugin's knob: an effect's (its place in the list) or the instrument's (-1)."""
        if self._p is None:                                         # no song is open
            return
        value = value.toVariant() if hasattr(value, "toVariant") else value
        try:
            value = float(value)
        except (TypeError, ValueError):
            return
        if index >= 0:
            t = self._t(tid) if tid != "master" else (self._p or {}).get("master", {})
            fx = (t or {}).get("effects", [])
            if 0 <= index < len(fx):
                fx[index].pop("preset", None)                  # turned by hand: no longer the preset as it came
            self.setEffect(tid, index, symbol, value)
            return
        t = self._t(tid)
        if not t or (t.get("instrument") or {}).get("id") != "plugin":
            return
        self._before(("plugin", tid, symbol))
        t["instrument"].setdefault("params", {})[symbol] = value
        t["instrument"].pop("preset", None)
        self._keep()

    @Slot(str, int, result=str)
    def pluginPreset(self, tid: str, index: int) -> str:
        """The preset a plugin is set to, as long as no knob has been turned since."""
        if self._p is None:                                         # no song is open
            return ""
        t = self._t(tid) if tid != "master" else (self._p or {}).get("master", {})
        if not t:
            return ""
        target = t.get("instrument") if index < 0 else ((t.get("effects") or [])[index] if 0 <= index < len(t.get("effects") or []) else None)
        return (target or {}).get("preset", "")

    @Slot(str, int, str)
    def applyPluginPreset(self, tid: str, index: int, name: str) -> None:
        if self._p is None or se.lv2 is None:                       # no song is open, or no plugin host here
            return
        t = self._t(tid) if tid != "master" else (self._p or {}).get("master", {})
        if not t:
            return
        target = t.get("instrument") if index < 0 else (t.get("effects") or [None] * (index + 1))[index]
        if not target or (index < 0 and target.get("id") != "plugin") or (index >= 0 and target.get("kind") != "plugin"):
            return
        preset = next((d for d in se.lv2.presets(target.get("uri", "")) if d["name"] == name), None)
        if preset is None:
            return
        self._before()
        target["params"] = dict(preset["values"])
        target["preset"] = name
        self._keep()

    def _param_range(self, t: dict, param: str):
        """[low, high, name, unit, value now] for a knob that can be drawn over time, or None."""
        fixed = {"volume": [-60, 6, "Volume", "dB", float(t.get("volume", 0))], "pan": [-1, 1, "Pan", "", float(t.get("pan", 0))],
                 "reverb": [0, 1, "Reverb send", "", float(t.get("reverb", 0))], "echo": [0, 1, "Echo send", "", float(t.get("echo", 0))]}
        if param in fixed:
            return fixed[param]
        bits = param.split(".")
        if len(bits) == 3 and bits[0] == "fx" and bits[1].isdigit():
            fx = t.get("effects", [])
            i = int(bits[1])
            if 0 <= i < len(fx) and fx[i]["kind"] == "plugin":
                c = next((c for c in self.pluginControls(fx[i].get("uri", "")) if c["symbol"] == bits[2]), None)
                if c:
                    return [c["min"], c["max"], f"{fx[i].get('name', 'Plugin')} · {c['name']}", "", float((fx[i].get("params") or {}).get(bits[2], c["default"]))]
                return None
            if 0 <= i < len(fx):
                rng = se.PARAM_RANGES.get(fx[i]["kind"], {}).get(bits[2])
                if rng:
                    params = dict(se.EFFECTS[fx[i]["kind"]][2])
                    params.update(fx[i].get("params") or {})
                    return [rng[0], rng[1], f"{se.EFFECTS[fx[i]['kind']][0]} · {se.PARAM_NAMES.get(bits[2], bits[2])}", rng[2], float(params.get(bits[2], rng[0]))]
        return None

    @Slot(str, result="QVariantList")
    def automatable(self, tid: str) -> list:
        """Every knob of a track that can be drawn over time, for the lane's menu."""
        if self._p is None:                                         # no song is open
            return []
        t = self._t(tid)
        if not t:
            return []
        params = ["volume", "pan", "reverb", "echo"]
        for i, f in enumerate(t.get("effects", [])):
            if f["kind"] == "plugin":                         # a plugin's knobs (not its switches or lists), the first 48
                params += [f"fx.{i}.{c['symbol']}" for c in self.pluginControls(f.get("uri", "")) if not c["toggle"] and not c["choices"]][:48]
            else:
                params += [f"fx.{i}.{k}" for k in se.PARAM_RANGES.get(f["kind"], {})]
        out = []
        for prm in params:
            rng = self._param_range(t, prm)
            if rng is None:
                continue
            lo, hi, name, unit, value = rng
            out.append({"param": prm, "name": name, "low": lo, "high": hi, "unit": unit, "value": value, "drawn": bool((t.get("automation") or {}).get(prm))})
        return out

    @Slot(str, str, "QVariantList")
    def setAutomation(self, tid: str, param: str, points) -> None:
        if self._p is None:                                         # no song is open
            return
        t = self._t(tid)
        if not t or self._param_range(t, param) is None:
            return
        pts = points.toVariant() if hasattr(points, "toVariant") else points
        lo, hi = self._param_range(t, param)[:2]
        self._before(("auto", tid, param))
        clean = sorted([[round(max(0.0, float(a)), 3), round(max(lo, min(hi, float(b))), 3)] for a, b in pts])
        if clean:
            t.setdefault("automation", {})[param] = clean
        else:
            (t.get("automation") or {}).pop(param, None)
        self._keep()


    # ================================================================ the pro pass
    # ---- audio regions: gain, fades, reverse, transpose, following the tempo
    @Slot(str, str, "QVariant")
    def setRegion(self, rid: str, key: str, value) -> None:
        if self._p is None:                                         # no song is open
            return
        r = self._r(rid)
        if not r:
            return
        value = value.toVariant() if hasattr(value, "toVariant") else value
        audio_keys = ("gain", "fadeIn", "fadeOut", "reverse", "transpose", "follow")
        if key not in ("name", "muted") + audio_keys or (key in audio_keys and r.get("kind") != "audio"):
            return
        tempo = self._tm().tempo_at(float(r["start"]))
        span = self._tm().clock(float(r["start"]))(float(r["length"]))
        self._before(("region", rid, key))
        if key == "gain":
            value = round(max(-30.0, min(12.0, float(value))), 1)
        elif key in ("fadeIn", "fadeOut"):
            value = round(max(0.0, min(span, float(value))), 3)
        elif key == "transpose":
            value = round(max(-24.0, min(24.0, float(value))), 2)
        elif key in ("reverse", "follow", "muted"):
            value = bool(value)
            if key == "follow" and value:
                r.setdefault("srcTempo", tempo)
        else:
            value = str(value)[:60]
        r[key] = value
        self._keep()

    # ---- takes: every pass round the cycle while recording, and comps cut from them
    def _take_wrap(self) -> None:
        """The cycle went round while recording: what was played becomes a take, and the next pass starts."""
        rec = self._rec
        cyc = (self._p or {}).get("cycle") or {}
        if not rec or not cyc.get("on"):
            return
        c0, c1 = float(cyc["start"]), float(cyc["end"])
        for p in list(self._held):                           # notes held across the turn end with the pass
            start, vel = self._held[p]
            rec["notes"].append({"t": start, "d": max(1 / 32, c1 - start), "p": p, "v": vel})
            self._held[p] = (c0, vel)
        rec.setdefault("passes", []).append(rec["notes"])
        rec["notes"] = []

    def _finish_takes(self, rec: dict) -> bool:
        """Several passes round the cycle: one region over the cycle with a take for each pass (the last one
        playing). Gives False when there's only one pass, for the usual recording."""
        cyc = self._p.get("cycle") or {}
        if not cyc.get("on"):
            return False
        c0, c1 = float(cyc["start"]), float(cyc["end"])
        length = c1 - c0
        if rec["kind"] == "notes":
            passes = [ps for ps in rec.get("passes", []) + [rec["notes"]] if ps]
            if len(passes) < 2:
                return False
            takes = [{"name": f"Take {k + 1}", "notes": [dict(n, t=round(n["t"] - c0, 4)) for n in ps if c0 - 1e-6 <= n["t"] < c1]} for k, ps in enumerate(passes)]
            self._before()
            self._p["regions"].append({"id": self._id("r"), "track": rec["track"], "start": c0, "length": length, "kind": "midi", "name": "Takes",
                                       "notes": copy.deepcopy(takes[-1]["notes"]), "takes": takes, "take": len(takes) - 1})
            self._keep()
            self.said.emit(f"{len(takes)} takes. Pick the best, or comp the best parts of each.", False)
            return True
        data = rec.get("audio")
        if data is None:
            return False
        tm = self._tm()
        first = int((tm.seconds(c1) - tm.seconds(float(rec["start"]))) * se.SR)   # the first pass may start partway round
        span = int((tm.seconds(c0 + length) - tm.seconds(c0)) * se.SR)
        if len(data) < first + span // 2:
            return False
        pieces = []
        lead = int((tm.seconds(float(rec["start"])) - tm.seconds(c0)) * se.SR)
        pieces.append(np.concatenate([np.zeros((max(0, lead), 2), np.float32), data[:first]]))
        k = first
        while k + se.SR // 10 < len(data):
            pieces.append(data[k:k + span])
            k += span
        folder = (self._folder / "audio") if self._folder else self._unsaved()
        folder.mkdir(parents=True, exist_ok=True)
        takes = []
        for n, piece in enumerate(pieces):
            fname = f"take-{n + 1}-{uuid.uuid4().hex[:6]}.wav"
            se.write_wav(str(folder / fname), piece, 24)
            takes.append({"name": f"Take {n + 1}", "file": f"audio/{fname}" if self._folder else str(folder / fname)})
        self._before()
        self._p["regions"].append({"id": self._id("r"), "track": rec["track"], "start": c0, "length": length, "kind": "audio", "name": "Takes",
                                   "file": takes[-1]["file"], "offset": 0.0, "gain": 0.0, "srcTempo": tm.tempo_at(c0), "takes": takes, "take": len(takes) - 1})
        self._keep()
        self.said.emit(f"{len(takes)} takes. Pick the best, or comp the best parts of each.", False)
        return True

    def _apply_comp(self, r: dict) -> None:
        if r.get("kind") == "audio" or not r.get("comp"):
            return
        notes = []                                           # MIDI comps are put together straight away
        for b0, b1, k in r["comp"]:
            notes += [copy.deepcopy(n) for n in r["takes"][k].get("notes", []) if b0 - 1e-6 <= n["t"] < b1]
        r["notes"] = sorted(notes, key=lambda n: (n["t"], n["p"]))

    @Slot(str, int)
    def chooseTake(self, rid: str, k: int) -> None:
        if self._p is None:                                         # no song is open
            return
        r = self._r(rid)
        if not r or not 0 <= k < len(r.get("takes") or []):
            return
        self._before()
        r["take"] = int(k)
        r.pop("comp", None)
        if r.get("kind") == "audio":
            r["file"] = r["takes"][k]["file"]
        else:
            r["notes"] = copy.deepcopy(r["takes"][k].get("notes", []))
        self._keep()

    @Slot(str, float, float, int)
    @finite
    def compTake(self, rid: str, b0: float, b1: float, k: int) -> None:
        """Use take k from b0 to b1 (beats into the region): swipe across the best bit of each take."""
        if self._p is None:                                         # no song is open
            return
        r = self._r(rid)
        if not r or not 0 <= k < len(r.get("takes") or []):
            return
        length = float(r["length"])
        b0, b1 = sorted((max(0.0, min(length, round(float(b0) * 16) / 16)), max(0.0, min(length, round(float(b1) * 16) / 16))))
        if b1 - b0 < 1 / 16:
            return
        self._before()
        comp = r.get("comp") or [[0.0, length, int(r.get("take", 0))]]
        out = []
        for a, b, t in comp:                                  # cut the range out of what's there, then put it in
            if b <= b0 or a >= b1:
                out.append([a, b, t])
                continue
            if a < b0:
                out.append([a, b0, t])
            if b > b1:
                out.append([b1, b, t])
        out.append([b0, b1, int(k)])
        out.sort()
        merged = []
        for seg in out:
            if merged and merged[-1][2] == seg[2] and abs(merged[-1][1] - seg[0]) < 1e-6:
                merged[-1][1] = seg[1]
            else:
                merged.append(seg)
        r["comp"] = merged
        self._apply_comp(r)
        self._keep()

    @Slot(str)
    def flattenTakes(self, rid: str) -> None:
        """Keep what plays now (the take or the comp) and let the other takes go."""
        if self._p is None:                                         # no song is open
            return
        r = self._r(rid)
        if not r or not r.get("takes"):
            return
        self._before()
        if r.get("kind") == "audio" and r.get("comp"):
            m = se.Mixer({"tempo": self._p["tempo"], "tempoChanges": self._p.get("tempoChanges") or [], "tracks": [], "regions": []}, self._folder)
            audio = m._region_audio({}, dict(r, follow=False, reverse=False, transpose=0, gain=0, fadeIn=0, fadeOut=0))
            folder = (self._folder / "audio") if self._folder else self._unsaved()
            fname = f"comp-{uuid.uuid4().hex[:6]}.wav"
            se.write_wav(str(folder / fname), audio, 24)
            r["file"], r["offset"] = (f"audio/{fname}" if self._folder else str(folder / fname)), 0.0
        for key in ("takes", "take", "comp"):
            r.pop(key, None)
        self._keep()

    # ---- track stacks and sidechain
    @Slot("QVariantList", result=str)
    def makeStack(self, tids) -> str:
        """The tracks given play into a new stack (a bus with its own effects and fader), shown above them."""
        if self._p is None:
            return ""
        tids = tids.toVariant() if hasattr(tids, "toVariant") else list(tids)
        members = [t for t in self._p["tracks"] if t["id"] in tids and t["kind"] != "stack"]
        if not members:
            return ""
        self._before()
        stack = {"id": self._id("t"), "kind": "stack", "name": "Stack", "instrument": {}, "volume": 0.0, "pan": 0.0, "mute": False, "solo": False,
                 "arm": False, "reverb": 0.0, "echo": 0.0, "effects": [{"kind": "eq", "params": {}, "on": True}, {"kind": "comp", "params": {"ratio": 2, "threshold": -14}, "on": True}],
                 "automation": {}, "open": True}
        first = min(self._p["tracks"].index(t) for t in members)
        rest = [t for t in self._p["tracks"] if t not in members]
        at = len([t for t in self._p["tracks"][:first] if t not in members])
        for t in members:
            t["output"] = stack["id"]
        self._p["tracks"] = rest[:at] + [stack] + members + rest[at:]
        self._sel_track = stack["id"]
        self._keep()
        return stack["id"]

    @Slot(str, str)
    def setOutput(self, tid: str, sid: str) -> None:
        """Send a track into a stack ("" for straight to the master), moving it under the stack."""
        if self._p is None:                                         # no song is open
            return
        t = self._t(tid)
        if not t or t["kind"] == "stack" or (sid and (self._t(sid) or {}).get("kind") != "stack"):
            return
        self._before()
        if sid:
            t["output"] = sid
            tr = self._p["tracks"]
            tr.remove(t)
            pos = tr.index(self._t(sid)) + 1
            while pos < len(tr) and tr[pos].get("output") == sid:
                pos += 1
            tr.insert(pos, t)
        else:
            t.pop("output", None)
        self._keep()

    @Slot(str, str)
    def duckUnder(self, tid: str, key: str) -> None:
        """This track dips whenever the `key` track plays (a compressor listening to it): the bass under the kick."""
        if self._p is None:                                         # no song is open
            return
        t, k = self._t(tid), self._t(key)
        if not t or not k or tid == key:
            return
        self._before()
        t.setdefault("effects", []).append({"kind": "comp", "on": True, "params": {"key": key, "threshold": -32, "ratio": 8, "attack": 0.003, "release": 0.16, "makeup": 0}})
        self._keep()
        self.said.emit(f"{t['name']} dips whenever {k['name']} plays.", False)

    @Property("QVariantList", notify=changed)
    def stacks(self):
        return [{"id": t["id"], "name": t["name"]} for t in (self._p or {}).get("tracks", []) if t["kind"] == "stack"]

    # ---- the sampler and drum pads
    def _bring_in(self, url) -> tuple:
        """A sound file from a drop (or path) copied into the song's folder: (path in the song, its audio)."""
        path = url.toLocalFile() if hasattr(url, "toLocalFile") else (str(url)[7:] if str(url).startswith("file://") else str(url))
        a = se.load_audio(path)
        if not a.size:
            self.said.emit(f"{Path(path).name} isn't a sound Tempo can read.", True)
            return "", None
        if self._folder is None:
            path = self._lasting(path)
            return path, a if path else None
        (self._folder / "audio").mkdir(parents=True, exist_ok=True)
        fname = f"{re.sub(r'[^A-Za-z0-9]+', '-', Path(path).stem).strip('-')[:30] or 'sound'}-{uuid.uuid4().hex[:6]}.wav"
        se.write_wav(str(self._folder / "audio" / fname), a, 24)
        return f"audio/{fname}", a

    def _lasting(self, path: str) -> str:
        """Where this file will still be tomorrow: what another app only lent for a drag is copied among the songs. "" when
        that couldn't be done (and it's said)."""
        try:
            return huginn_dropin.lasting(path, str(self._root() / "Media"))
        except OSError as e:
            self.said.emit(f"“{Path(path).name}” couldn't be kept: {e.strerror or e}", True)
            return ""

    @Slot(str, "QVariant", result=str)
    def makeSampler(self, tid: str, url) -> str:
        """Play a sound across the keys: on this track (or a new one). Its own note is heard, so it stays in tune."""
        if self._p is None:
            return ""
        rel, a = self._bring_in(url)
        if not rel:
            return ""
        root = se.detect_pitch(a.mean(axis=1))
        name = Path(url.toLocalFile() if hasattr(url, "toLocalFile") else str(url)).stem[:24]
        self._before()
        t = self._t(tid)
        if t is None or t["kind"] in ("stack", "drummer"):
            t = self._add_track("instrument", "sampler", name)
        t["kind"] = "instrument" if t["kind"] == "audio" else t["kind"]
        t["instrument"] = {"id": "sampler", "file": rel, "root": round(root) if root else 60, "sound": name,
                           "mode": "oneshot" if len(a) < se.SR * 0.6 else "held"}
        self._sel_track = t["id"]
        self._keep()
        self.said.emit(f"Heard {name} as {se.note_name(round(root))}{round(root) // 12 - 1}: it plays in tune across the keys." if root
                       else f"{name} has no clear note: it plays as C3 at its own pitch.", False)
        return t["id"]

    @Slot(str, int, "QVariant")
    def setPad(self, tid: str, pitch: int, url) -> None:
        """A sound of your own on one drum of a kit."""
        if self._p is None:                                         # no song is open
            return
        t = self._t(tid)
        if not t or se.settings(t.get("instrument") or {}).get("engine") != "kit":
            return
        rel, _a = self._bring_in(url)
        if not rel:
            return
        self._before()
        t.setdefault("instrument", {"id": "drums"}).setdefault("pads", {})[str(int(pitch))] = rel
        self._keep()

    @Slot(str, int)
    def clearPad(self, tid: str, pitch: int) -> None:
        if self._p is None:                                         # no song is open
            return
        t = self._t(tid)
        pads = ((t or {}).get("instrument") or {}).get("pads") or {}
        if str(pitch) in pads:
            self._before()
            pads.pop(str(pitch))
            self._keep()

    @Slot(str, str, float)
    @finite
    def setSampler(self, tid: str, key: str, value: float) -> None:
        if self._p is None:                                         # no song is open
            return
        t = self._t(tid)
        if t and key in ("root", "start", "end") and (t.get("instrument") or {}).get("id") == "sampler":
            self._before(("sampler", tid, key))
            inst = t["instrument"]
            if key == "root":
                inst[key] = int(max(0, min(127, round(float(value)))))
            elif key == "start":                                  # where it starts and ends, as parts of the sound
                inst["start"] = round(max(0.0, min(float(inst.get("end", 1.0)) - 0.02, float(value))), 3)
            else:
                inst["end"] = round(max(float(inst.get("start", 0.0)) + 0.02, min(1.0, float(value))), 3)
            self._keep()

    @Slot(str, str)
    def setSamplerMode(self, tid: str, mode: str) -> None:
        if self._p is None:                                         # no song is open
            return
        t = self._t(tid)
        if t and mode in ("held", "oneshot") and (t.get("instrument") or {}).get("id") == "sampler":
            self._before()
            t["instrument"]["mode"] = mode
            self._keep()

    # ---- MIDI effects
    @Slot(str, str, str, "QVariant")
    def setMidiFx(self, tid: str, which: str, key: str, value) -> None:
        """The arpeggiator ("arp": on, mode, rate, octaves, gate) or chord trigger ("chord": on, shape)."""
        if self._p is None:                                         # no song is open
            return
        t = self._t(tid)
        if not t or which not in ("arp", "chord") or t["kind"] in ("audio", "stack"):
            return
        value = value.toVariant() if hasattr(value, "toVariant") else value
        if key == "on":
            value = bool(value)
        elif key == "mode" and value not in se.ARP_MODES:
            return
        elif key == "shape" and value not in list(se.CHORD_SHAPES) + ["key"]:
            return
        elif key in ("rate", "gate"):
            value = max(0.0625 if key == "rate" else 0.05, min(1.0, float(value)))
        elif key == "octaves":
            value = int(max(1, min(4, int(value))))
        self._before(("mfx", tid, which, key))
        fx = t.setdefault("midiFx", {}).setdefault(which, {"on": False} if which == "chord" else {"on": False, "mode": "up", "rate": 0.25, "octaves": 1, "gate": 0.8})
        if which == "chord":
            fx.setdefault("shape", "major")
        fx[key] = value
        self._keep()

    arpModes = Property("QVariantList", lambda self: [{"id": k, "name": v} for k, v in se.ARP_MODES.items()], constant=True)
    chordShapes = Property("QVariantList", lambda self: [{"id": k, "name": n} for k, n in (("major", "Major"), ("minor", "Minor"), ("seventh", "Seventh"),
                                                                                            ("sus", "Suspended"), ("power", "Power"), ("octaves", "Octaves"), ("key", "In the key"))], constant=True)

    # ---- the arrangement: Intro, Verse, Chorus…
    @Property("QVariantList", notify=changed)
    def sections(self):
        return sorted((self._p or {}).get("sections", []), key=lambda x: x["start"])

    @Slot(str, float, float, result=str)
    @finite
    def addSection(self, name: str, start: float, length: float) -> str:
        if self._p is None:
            return ""
        start = self._bar_round(max(0.0, float(start)))
        length = max(self._bar_len(start), self._bar_round(start + float(length)) - start)
        taken = sorted(self._p.get("sections", []), key=lambda x: x["start"])
        for sec in taken:                                     # sections don't overlap: start after one this falls in
            if sec["start"] <= start < sec["start"] + sec["length"]:
                start = sec["start"] + sec["length"]
        nxt = next((x["start"] for x in taken if x["start"] > start), None)
        if nxt is not None:
            length = min(length, nxt - start)
        if length < 1:
            return ""
        names = ["Intro", "Verse", "Chorus", "Verse", "Chorus", "Bridge", "Chorus", "Outro"]
        self._before()
        sec = {"id": self._id("s"), "name": name or names[min(len(taken), len(names) - 1)], "start": start, "length": length}
        self._p.setdefault("sections", []).append(sec)
        self._keep()
        return sec["id"]

    def _sec(self, sid: str) -> dict:
        return next((x for x in (self._p or {}).get("sections", []) if x["id"] == sid), None)

    @Slot(str, str, "QVariant")
    def setSection(self, sid: str, key: str, value) -> None:
        if self._p is None:                                         # no song is open
            return
        sec = self._sec(sid)
        if not sec or key not in ("name", "length"):
            return
        value = value.toVariant() if hasattr(value, "toVariant") else value
        self._before(("section", sid, key))
        if key == "length":
            value = max(self._bar_len(sec["start"]), self._bar_round(sec["start"] + float(value)) - sec["start"])
            nxt = min([x["start"] for x in self._p["sections"] if x["start"] > sec["start"]] or [1e9])
            value = min(value, nxt - sec["start"])
        else:
            value = str(value).strip()[:24] or sec["name"]
        sec[key] = value
        self._keep()

    @Slot(str)
    def removeSection(self, sid: str) -> None:
        """Just the marker: the music stays."""
        if self._p is None:                                         # no song is open
            return
        if self._sec(sid):
            self._before()
            self._p["sections"] = [x for x in self._p["sections"] if x["id"] != sid]
            self._keep()

    def _shift_from(self, at: float, by: float) -> None:
        """Everything from `at` on moves by `by` beats: regions, automation points, sections and the cycle."""
        for r in self._p["regions"]:
            if r["start"] >= at - 1e-6:
                r["start"] = round(r["start"] + by, 4)
        for t in self._p["tracks"]:
            for prm, pts in (t.get("automation") or {}).items():
                t["automation"][prm] = [[round(a + by, 3) if a >= at - 1e-6 else a, b] for a, b in pts]
        for x in self._p.get("sections", []):
            if x["start"] >= at - 1e-6:
                x["start"] = round(x["start"] + by, 4)
        for key in ("tempoChanges", "sigChanges"):                # the tempo and the time signature go with the music
            changes = self._p.get(key) or []
            for c in changes:
                if float(c.get("beat", 0)) >= at - 1e-6:
                    c["beat"] = round(max(0.0, float(c["beat"]) + by), 4)
            changes.sort(key=lambda c: float(c.get("beat", 0)))
        cyc = self._p.get("cycle")
        if isinstance(cyc, dict):
            for k in ("start", "end"):
                v = float(cyc.get(k, 0))
                if v >= at - 1e-6:
                    cyc[k] = round(max(0.0, v + by), 4)
                elif by < 0 and v > at + by:                      # inside music that's gone: where it closed up
                    cyc[k] = round(at + by, 4)
            if float(cyc.get("end", 0)) <= float(cyc.get("start", 0)):
                cyc["end"], cyc["on"] = float(cyc.get("start", 0)) + 4.0, False

    @Slot(str, result=str)
    def duplicateSection(self, sid: str) -> str:
        """The section again, straight after it: everything after moves along to make room."""
        if self._p is None:                                         # no song is open
            return ""
        sec = self._sec(sid)
        if not sec:
            return ""
        a, n = sec["start"], sec["length"]
        self._before()
        self._split_edges(a, a + n)
        inside = [r for r in self._p["regions"] if a - 1e-6 <= r["start"] < a + n - 1e-6]
        self._shift_from(a + n, n)
        for r in inside:
            c = copy.deepcopy(r)
            c["id"] = self._id("r")
            c["start"] = round(r["start"] + n, 4)
            self._p["regions"].append(c)
        for t in self._p["tracks"]:                            # its automation too
            for prm, pts in (t.get("automation") or {}).items():
                t["automation"][prm] = sorted(pts + [[round(x + n, 3), y] for x, y in pts if a <= x < a + n])
        copy_sec = {"id": self._id("s"), "name": sec["name"], "start": a + n, "length": n}
        self._p["sections"].append(copy_sec)
        self._keep()
        return copy_sec["id"]

    def _split_edges(self, a: float, b: float) -> None:
        """Regions across a section's edges, cut at them: duplicating or deleting a section took only the regions that
        start inside it, so one across its start was neither copied nor cut, and one across its end stayed at full
        length over the music that closed up. (A region that loops is left whole: its repeats aren't cut.)"""
        for edge in (a, b):
            for r in list(self._p.get("regions", [])):
                if int(r.get("loops", 1) or 1) <= 1 and r["start"] + 1e-6 < edge < r["start"] + r["length"] - 1e-6:
                    self._split(r, edge)

    @Slot(str)
    def deleteSection(self, sid: str) -> None:
        """The section and its music go, and the rest of the song closes up."""
        if self._p is None:                                         # no song is open
            return
        sec = self._sec(sid)
        if not sec:
            return
        a, n = sec["start"], sec["length"]
        self._before()
        self._split_edges(a, a + n)
        self._p["regions"] = [r for r in self._p["regions"] if not (a - 1e-6 <= r["start"] < a + n - 1e-6)]
        for t in self._p["tracks"]:
            for prm, pts in (t.get("automation") or {}).items():
                t["automation"][prm] = [[x, y] for x, y in pts if not (a <= x < a + n)]
        self._p["sections"] = [x for x in self._p["sections"] if x["id"] != sid]
        for key in ("tempoChanges", "sigChanges"):                # changes inside it go with it
            self._p[key] = [c for c in self._p.get(key) or [] if not (a - 1e-6 <= float(c.get("beat", 0)) < a + n - 1e-6)]
        self._shift_from(a + n, -n)
        self._keep()

    @Slot(str, int)
    def moveSection(self, sid: str, to: int) -> None:
        """Put the section at another place in the order of sections (its music goes with it)."""
        if self._p is None:
            return
        secs = sorted(self._p.get("sections", []), key=lambda x: x["start"])
        sec = self._sec(sid)
        if not sec or not 0 <= to < len(secs) or secs.index(sec) == to:
            return
        a, n = sec["start"], sec["length"]
        moving = [r for r in self._p["regions"] if a - 1e-6 <= r["start"] < a + n - 1e-6]
        autos = {t["id"]: {prm: [[x - a, y] for x, y in pts if a <= x < a + n]} for t in self._p["tracks"] for prm, pts in (t.get("automation") or {}).items()}
        self._before()
        others = [x for x in secs if x is not sec]
        # take it out, close the gap, then open a gap where it goes
        self._p["regions"] = [r for r in self._p["regions"] if r not in moving]
        for t in self._p["tracks"]:
            for prm, pts in (t.get("automation") or {}).items():
                t["automation"][prm] = [[x, y] for x, y in pts if not (a <= x < a + n)]
        self._p["sections"] = others
        self._shift_from(a + n, -n)
        target = others[to]["start"] if to < len(others) else max([x["start"] + x["length"] for x in others] or [0])
        self._shift_from(target, n)
        for r in moving:
            r["start"] = round(target + (r["start"] - a), 4)
            self._p["regions"].append(r)
        for t in self._p["tracks"]:
            for prm, pts in autos.get(t["id"], {}).items():
                if pts:
                    t.setdefault("automation", {})[prm] = sorted((t.get("automation") or {}).get(prm, []) + [[round(x + target, 3), y] for x, y in pts])
        sec["start"] = target
        self._p["sections"].append(sec)
        self._keep()

    # ---------------------------------------------------------------- regions
    def _drummer_region(self, t: dict, start: float, bars: int) -> dict:
        d = t.get("drummer") or {}
        bpb = max(0.25, float(self._bar_len(start)))           # the drummer plays the bars where it is (3.5 beats in 7/8)
        notes = se.drummer(d.get("style", "pop"), float(d.get("complexity", 0.5)), float(d.get("loudness", 0.5)), bars, bpb,
                           float(d.get("fills", 0.4)), seed=int(start) + 11)
        return {"id": self._id("r"), "track": t["id"], "start": float(start), "length": round(float(bars * bpb), 4), "kind": "drummer", "notes": notes,
                "name": d.get("style", "pop").title()}

    def _refresh_generated(self) -> None:
        for r in self._p["regions"]:
            t = self._t(r["track"])
            if r.get("kind") == "drummer" and t:
                fresh = self._drummer_region(t, r["start"], max(1, int(round(r["length"] / self._bar_len(r["start"])))))
                r["notes"] = fresh["notes"]
            elif r.get("loop"):
                bpb = max(0.25, float(self._bar_len(r["start"])))
                r["notes"] = se.loop_notes(r["loop"], int(self._p.get("key", 0)), self._p.get("mode", "major"), bpb)

    @Slot(str, str, "QVariant")
    def setDrummer(self, tid: str, key: str, value) -> None:
        if self._p is None:                                         # no song is open
            return
        t = self._t(tid)
        if not t or t["kind"] != "drummer":
            return
        value = value.toVariant() if hasattr(value, "toVariant") else value
        self._before(("drummer", tid, key))
        t.setdefault("drummer", {})[key] = value if key == "style" else round(max(0.0, min(1.0, float(value))), 3)
        self._refresh_generated()
        self._keep()

    @Slot(str, float, float, result=str)
    @finite
    def addRegion(self, tid: str, start: float, length: float) -> str:
        if self._p is None:                                         # no song is open
            return ""
        t = self._t(tid)
        if not t or t["kind"] == "audio":
            return ""
        self._before()
        start = self._bar_at(max(0.0, float(start)))
        bpb = self._bar_len(start)
        r = self._drummer_region(t, start, max(1, int(round(length / bpb)))) if t["kind"] == "drummer" else \
            {"id": self._id("r"), "track": tid, "start": start, "length": float(min(LONGEST, max(bpb, length))), "kind": "midi", "notes": []}
        self._p["regions"].append(r)
        self._sel_region, self._sel_track = r["id"], tid
        self._keep()
        return r["id"]

    @Slot(str, str, float, result=str)
    @finite
    def addLoop(self, loop_id: str, tid: str, start: float) -> str:
        """A loop at `start` on a track (a new track for it when tid is empty or the track holds something else)."""
        lp = next((x for x in se.LOOPS if x[0] == loop_id), None)
        if lp is None or self._p is None:
            return ""
        _, name, fam, inst, _style, bars = lp
        self._before()
        t = self._t(tid)
        kit = se.INSTRUMENTS[inst].get("engine") == "kit"
        if t is None or t["kind"] == "audio" or (se.settings(t.get("instrument") or {}).get("engine") == "kit") != kit:
            t = self._add_track("instrument", inst, name)
        at = self._bar_at(max(0.0, float(start)))
        bpb = max(0.25, float(self._bar_len(at)))             # (3.5 beats in 7/8: the song's own bars)
        notes = se.loop_notes(loop_id, int(self._p.get("key", 0)), self._p.get("mode", "major"), bpb)
        r = {"id": self._id("r"), "track": t["id"], "start": at, "length": round(float(bars * bpb), 4), "kind": "midi",
             "notes": notes, "loop": loop_id, "name": name}
        self._p["regions"].append(r)
        self._sel_track, self._sel_region = t["id"], r["id"]
        self._keep()
        return r["id"]

    @Slot(str)
    def previewLoop(self, loop_id: str) -> None:
        """Hear a loop on its own (again stops it)."""
        if self._p is None:                                         # no song is open
            return
        if any(v["id"].startswith("preview") for v in self._player.live):
            self._player.stop_live("preview")
            return
        lp = next((x for x in se.LOOPS if x[0] == loop_id), None)
        if lp is None:
            return
        tempo = float((self._p or {}).get("tempo", 110))
        bpb = max(0.25, float(self._bar_len(self._pos)))
        r = {"notes": se.loop_notes(loop_id, int((self._p or {}).get("key", 0)), (self._p or {}).get("mode", "major"), bpb), "length": lp[5] * bpb}
        audio = se.render_midi_region(r, {"id": lp[3]}, tempo)
        self._player.play_live("preview", audio * 0.8)

    @Slot(str, str, float)
    @finite
    def moveRegion(self, rid: str, tid: str, start: float) -> None:
        if self._p is None:                                         # no song is open
            return
        r = self._r(rid)
        t = self._t(tid) or self._t(r["track"] if r else "")
        if not r or not t:
            return
        if t["kind"] == "stack":
            self.said.emit("A stack holds tracks, not regions: put it on one of its tracks.", True)
            return
        if (t["kind"] == "audio") != (r.get("kind") == "audio"):
            self.said.emit("Recordings go on audio tracks, notes on instrument tracks.", True)
            return
        self._before()
        r["track"], r["start"] = t["id"], round(max(0.0, float(start)) * 4) / 4
        self._keep()

    @Slot(str, float)
    @finite
    def resizeRegion(self, rid: str, length: float) -> None:
        if self._p is None:                                         # no song is open
            return
        r = self._r(rid)
        if r:
            self._before(("resize", rid))
            r["length"] = max(0.25, min(LONGEST, round(float(length) * 4) / 4))
            if r.get("kind") == "drummer":
                t = self._t(r["track"])
                r["notes"] = self._drummer_region(t, r["start"], max(1, int(round(r["length"] / self._bar_len(r["start"])))))["notes"]
            self._keep()

    @Slot(str, int)
    def setLoops(self, rid: str, n: int) -> None:
        if self._p is None:                                         # no song is open
            return
        r = self._r(rid)
        if r:
            self._before(("loops", rid))
            r["loops"] = max(1, min(64, int(n)))
            self._keep()

    @Slot(str, float, result=str)
    @finite
    def splitRegion(self, rid: str, at: float) -> str:
        """Cut a region in two at song time `at` (beats)."""
        if self._p is None:                                         # no song is open
            return ""
        r = self._r(rid)
        if not r or not r["start"] < at < r["start"] + r["length"]:
            return ""
        self._before()
        b = self._split(r, at)
        self._keep()
        return b["id"]

    def _split(self, r: dict, at: float) -> dict:
        """splitRegion's cut, with no undo step of its own: the second half, added to the song."""
        cut = at - r["start"]
        b = copy.deepcopy(r)
        b["id"] = self._id("r")
        b["start"], b["length"] = at, r["length"] - cut
        r["length"] = cut
        if r.get("kind") == "audio":
            b["offset"] = float(r.get("offset", 0)) + self._tm().clock(float(r["start"]))(cut)
        else:
            notes = r.get("notes") or []
            # (a note across the cut ends at it, rather than playing on into the second half's time)
            r["notes"] = [dict(n, d=round(min(float(n.get("d", 0.25)), cut - n["t"]), 4)) for n in notes if n["t"] < cut]
            b["notes"] = [dict(n, t=n["t"] - cut) for n in notes if n["t"] >= cut]
        # the drawn controllers (bend, mod wheel, pedal…) and a comp's pieces were kept whole in both halves, at the
        # first half's times, so the second played the start's: each half now has its own, the second's from zero,
        # with the value at the cut kept on both sides of it
        if r.get("cc"):
            first, second = {}, {}
            for kind, pts in r["cc"].items():
                pts = sorted(pts)
                at_cut = None
                if pts:
                    xs, ys = [float(q[0]) for q in pts], [float(q[1]) for q in pts]
                    at_cut = float(np.interp(cut, xs, ys))
                a = [list(q) for q in pts if q[0] <= cut]
                z = [[round(q[0] - cut, 4), q[1]] for q in pts if q[0] >= cut]
                if at_cut is not None:
                    if not a or a[-1][0] < cut:
                        a.append([round(cut, 4), at_cut])
                    if not z or z[0][0] > 0:
                        z.insert(0, [0.0, at_cut])
                if a:
                    first[kind] = a
                if z:
                    second[kind] = z
            r["cc"], b["cc"] = first, second
        if r.get("comp"):
            r["comp"] = [[c0, min(c1, cut), k] for c0, c1, k in r["comp"] if c0 < cut]
            b["comp"] = [[max(0.0, c0 - cut), c1 - cut, k] for c0, c1, k in b["comp"] if c1 > cut]
        b.pop("loop", None)
        r.pop("loop", None)
        self._p["regions"].append(b)
        return b

    @Slot(str, result=str)
    def duplicateRegion(self, rid: str) -> str:
        if self._p is None:                                         # no song is open
            return ""
        r = self._r(rid)
        if not r:
            return ""
        self._before()
        b = copy.deepcopy(r)
        b["id"] = self._id("r")
        b["start"] = r["start"] + r["length"] * max(1, int(r.get("loops", 1)))
        self._p["regions"].append(b)
        self._sel_region = b["id"]
        self._keep()
        return b["id"]

    @Slot(str)
    def removeRegion(self, rid: str) -> None:
        if self._p is None:                                         # no song is open
            return
        if self._r(rid):
            self._before()
            self._p["regions"] = [r for r in self._p["regions"] if r["id"] != rid]
            if self._sel_region == rid:
                self._sel_region = ""
            self._keep()

    @Slot(str)
    def selectRegion(self, rid: str) -> None:
        if self._p is None:                                         # no song is open
            return
        self._sel_region = rid
        r = self._r(rid)
        if r:
            self._sel_track = r["track"]
        self.changed.emit()

    # ---- notes (the piano roll and the drum grid)
    def _notes(self, rid: str):
        r = self._r(rid)
        if r is None or r.get("kind") == "audio":
            return None, None
        if r.get("kind") == "drummer":                       # editing a drummer's part makes it yours
            r["kind"] = "midi"
        r.pop("loop", None)
        return r, r.setdefault("notes", [])

    @Slot(str, float, int, float, int, result=int)
    @finite
    def addNote(self, rid: str, t: float, pitch: int, d: float, vel: int) -> int:
        if self._p is None:                                         # no song is open
            return 0
        self._before()
        r, notes = self._notes(rid)
        if r is None:
            self._undo.pop()
            return -1
        pitch = max(0, min(127, int(pitch)))                        # past the keyboard's end: its last key, not the far end
        notes.append({"t": round(max(0.0, min(LONGEST, float(t))), 4), "d": round(max(1 / 16, min(LONGEST, float(d))), 4), "p": pitch,
                      "v": max(1, min(127, int(vel)))})
        self._keep()
        self._audition(r["track"], pitch, int(vel))
        return len(notes) - 1

    @Slot(str, int, float, int)
    @finite
    def moveNote(self, rid: str, i: int, t: float, pitch: int) -> None:
        if self._p is None:                                         # no song is open
            return
        self._before(("note", rid, i, "move"))
        r, notes = self._notes(rid)
        if notes is None or not 0 <= i < len(notes):
            return
        pitch = max(0, min(127, int(pitch)))
        changed_pitch = notes[i]["p"] != pitch
        notes[i]["t"], notes[i]["p"] = round(max(0.0, min(LONGEST, float(t))), 4), pitch
        self._keep()
        if changed_pitch:
            self._audition(r["track"], pitch, notes[i].get("v", 100))

    @Slot(str, int, float)
    @finite
    def resizeNote(self, rid: str, i: int, d: float) -> None:
        if self._p is None:                                         # no song is open
            return
        self._before(("note", rid, i, "size"))
        r, notes = self._notes(rid)
        if notes is not None and 0 <= i < len(notes):
            notes[i]["d"] = round(max(1 / 32, min(LONGEST, float(d))), 4)
            self._keep()

    @Slot(str, int)
    def removeNote(self, rid: str, i: int) -> None:
        if self._p is None:                                         # no song is open
            return
        self._before()
        r, notes = self._notes(rid)
        if notes is not None and 0 <= i < len(notes):
            notes.pop(i)
            self._keep()

    @Slot(str, int, int)
    def toggleStep(self, rid: str, pitch: int, step: int) -> None:
        """The drum grid: a sixteenth note on or off."""
        if self._p is None:                                         # no song is open
            return
        self._before()
        r, notes = self._notes(rid)
        if r is None:
            return
        t = step / 4
        # (a hit played in, or swung, isn't exactly on the sixteenth: within half a step it's this step's, shown and
        # taken off as such, rather than a second note added beside it)
        near = [(abs(n["t"] - t), k) for k, n in enumerate(notes) if n["p"] == pitch and abs(n["t"] - t) < 0.125 - 1e-6]
        hit = min(near)[1] if near else -1
        if hit >= 0:
            notes.pop(hit)
        else:
            notes.append({"t": t, "d": 0.25, "p": int(pitch), "v": 100})
            self._audition(r["track"], int(pitch), 100)
        self._keep()

    @Slot(str, float, float)
    @finite
    def quantize(self, rid: str, grid: float, strength: float = 1.0) -> None:
        if self._p is None:                                         # no song is open
            return
        self._before()
        r, notes = self._notes(rid)
        if notes is None or grid <= 0:
            return
        length = float(r.get("length", 0) or 0)
        for n in notes:
            q = round(n["t"] / grid) * grid
            n["t"] = round(n["t"] + (q - n["t"]) * max(0.0, min(1.0, strength)), 4)
            # (a note near the end rounded onto or past it would never play: it stays inside, a grid step from the end)
            if length > 0 and n["t"] >= length:
                n["t"] = round(max(0.0, length - grid), 4)
            n["t"] = max(0.0, n["t"])
        self._keep()

    # ---------------------------------------------------------------- mastering
    @Slot(str, str)
    def masterSong(self, character: str, target: str) -> None:
        """The mastering assistant: listen to the whole mix (in the background) and set the master to it."""
        if self._p is None or "master" in self._busy:
            return
        snap = json.loads(json.dumps(self._p))
        snap.setdefault("master", {}).pop("mastering", None)      # it listens to the mix as it is, unmastered
        self._busy.add("master")
        self.changed.emit()
        self.said.emit("Listening to your song…", False)

        def work():
            try:
                mix = se.render_song(snap, self._folder, tail=1.0)
                ref = (snap.get("master") or {}).get("reference")
                m = se.assist_master(mix, character, target, ref) if len(mix) > se.SR else None
            except Exception:                                 # noqa: BLE001
                mix, m = None, None

            def done():
                self._busy.discard("master")
                if m is None:
                    self.said.emit("There's not enough song to master yet.", True)
                else:
                    self._master_mix = mix
                    self._before()
                    self._p.setdefault("master", {})["mastering"] = m
                    self._keep()
                    self.said.emit(f"Mastered: {m['before']} → {m['after']} LUFS.", False)
                self.changed.emit()
            self._back.emit(done)
        threading.Thread(target=work, daemon=True).start()

    @Slot(str, "QVariant")
    def setMastering(self, key: str, value) -> None:
        """On or off (to hear the difference); a new character or loudness is worked out again from the same mix."""
        if self._p is None:                                         # no song is open
            return
        m = ((self._p or {}).get("master") or {}).get("mastering")
        if not m:
            return
        value = value.toVariant() if hasattr(value, "toVariant") else value
        if key == "on":
            self._before()
            m["on"] = bool(value)
            self._keep()
        elif key in ("character", "target"):
            character = value if key == "character" else m.get("character", "clean")
            target = value if key == "target" else m.get("target", "streaming")
            if getattr(self, "_master_mix", None) is None:
                self.masterSong(character, target)
                return
            if "master" in self._busy:
                return
            # (four mastering passes over the whole mix: in the background, as Master Song's are. On the window's
            # own thread they froze it for seconds on a long song.)
            mix, ref = self._master_mix, self._p["master"].get("reference")
            self._busy.add("master")
            self.changed.emit()

            def work():
                try:
                    fresh = se.assist_master(mix, character, target, ref)
                except Exception:                             # noqa: BLE001
                    fresh = None

                def done():
                    self._busy.discard("master")
                    now = ((self._p or {}).get("master") or {}).get("mastering")
                    if fresh is not None and now is not None:
                        fresh["on"] = now.get("on", True)
                        self._before()
                        self._p["master"]["mastering"] = fresh
                        self._keep()
                    self.changed.emit()
                self._back.emit(done)
            threading.Thread(target=work, daemon=True).start()

    @Slot()
    def removeMastering(self) -> None:
        if self._p is None:                                         # no song is open
            return
        if ((self._p or {}).get("master") or {}).get("mastering"):
            self._before()
            self._p["master"].pop("mastering")
            self._keep()

    masterBands = Property("QVariantList", lambda self: [b[3] for b in se.MASTER_BANDS], constant=True)
    mastering = Property(bool, lambda self: "master" in self._busy, notify=changed)

    # ---------------------------------------------------------------- pitch correction
    @Slot(str)
    def analyzePitch(self, rid: str) -> None:
        """Find the notes in a recording (in the background), to put them in tune."""
        if self._p is None:                                         # no song is open
            return
        r = self._r(rid)
        if r is None or r.get("kind") != "audio" or rid in self._busy:
            return
        if r.get("comp"):
            self.said.emit("Flatten the comp first: then its notes can be found.", True)
            return
        path = se.resolve(r.get("file", ""), self._folder)
        self._busy.add(rid)
        self.changed.emit()

        def work():
            try:
                notes = se.find_notes(se.load_audio(path))
            except Exception:                                 # noqa: BLE001
                notes = None

            def done():
                self._busy.discard(rid)
                r2 = self._r(rid)
                if r2 is not None and notes is not None:
                    self._before()
                    r2["tune"] = {"notes": notes, "amount": 0.0}
                    self._keep()
                    self.said.emit(("1 note found. Tune it" if len(notes) == 1 else f"{len(notes)} notes found. Tune them") + " to the key, or drag one where it should be.", False)
                elif notes is None:
                    self.said.emit("Couldn't read that recording.", True)
                self.changed.emit()
            self._back.emit(done)
        threading.Thread(target=work, daemon=True).start()

    @Slot(str, float)
    @finite
    def setTuneAmount(self, rid: str, amount: float) -> None:
        if self._p is None:                                         # no song is open
            return
        r = self._r(rid)
        if r is not None and r.get("tune"):
            self._before(("tune", rid))
            r["tune"]["amount"] = round(max(0.0, min(1.0, float(amount))), 2)
            self._keep()

    @Slot(str, int, float)
    @finite
    def moveTuneNote(self, rid: str, index: int, to: float) -> None:
        """A found note put on a pitch (a whole semitone), or back to following the key (to < 0)."""
        if self._p is None:                                         # no song is open
            return
        r = self._r(rid)
        notes = ((r or {}).get("tune") or {}).get("notes") or []
        if 0 <= index < len(notes):
            self._before(("tunenote", rid, index))
            if to < 0:
                notes[index].pop("to", None)
            else:
                notes[index]["to"] = int(round(max(0.0, min(127.0, float(to)))))
            self._keep()

    @Slot(str, result=str)
    def notesToMidi(self, rid: str) -> str:
        """The notes found in a recording, as a MIDI region on a new instrument track under it (where they were
        tuned to, when they were). Returns the new region's id."""
        if self._p is None:                                         # no song is open
            return ""
        r = self._r(rid)
        tune = (r or {}).get("tune") or {}
        if r is None or not tune.get("notes"):
            self.said.emit("Find the notes first.", True)
            return ""
        start, length = float(r["start"]), float(r["length"])
        here = self._tm().tempo_at(start)
        ratio = float(r.get("srcTempo") or here) / here if r.get("follow") else 1.0
        tm, off = self._tm(), float(r.get("offset", 0))
        sec0 = tm.seconds(start)
        key, mode = int(self._p.get("key", 0)), self._p.get("mode", "major")
        tuned = float(tune.get("amount", 0)) > 0
        notes = []
        for n in tune["notes"]:
            a, b = (float(n["s"]) - off) * ratio, (float(n["e"]) - off) * ratio
            if b <= 0:
                continue
            ba, bb = tm.beat(sec0 + max(0.0, a)) - start, tm.beat(sec0 + b) - start
            if ba >= length:
                continue
            pitch = se.tune_target(n, tune, key, mode) if (tuned or "to" in n) else float(n["p"])
            notes.append({"t": round(ba, 4), "d": round(max(1 / 32, min(bb, length) - ba), 4), "p": max(0, min(127, int(round(pitch)))), "v": 96})
        if not notes:
            self.said.emit("None of the notes are inside the region.", True)
            return ""
        self._before()
        src_track = self._t(r["track"]) or {}
        t = self._add_track("instrument", "grand", f"{src_track.get('name', 'Recording')[:18]} notes")
        order = [x["id"] for x in self._p["tracks"]]                   # just under the recording
        self._p["tracks"].insert(order.index(r["track"]) + 1, self._p["tracks"].pop(order.index(t["id"])))
        reg = {"id": self._id("r"), "track": t["id"], "start": start, "length": length, "kind": "midi", "name": "Notes", "notes": sorted(notes, key=lambda x: x["t"])}
        self._p["regions"].append(reg)
        self._sel_region, self._sel_track = reg["id"], t["id"]
        self._keep()
        self.said.emit(("1 note" if len(notes) == 1 else f"{len(notes)} notes") + " on a piano under the recording: pick any instrument for them.", False)
        return reg["id"]

    @Slot()
    def tapTempo(self) -> None:
        """Tap along: from the third tap, the tempo where the playhead is follows the taps (the last few)."""
        now = time.monotonic()
        taps = [x for x in getattr(self, "_taps", []) if now - x < 2.5]
        if taps and now - taps[-1] > 2.0:
            taps = []
        taps = (taps + [now])[-7:]
        self._taps = taps
        if len(taps) >= 3 and self._p is not None:
            gaps = np.diff(np.array(taps))
            bpm = round(max(30.0, min(300.0, 60.0 / float(np.median(gaps)))), 1)
            self.setTempoHere(bpm)                        # (a run of taps is one undo step: tempo changes run together)
        self.tapped.emit(len(taps))

    @Slot(str)
    def legato(self, rid: str) -> None:
        """Each note held until the next one starts (chords together); the last keeps its length."""
        if self._p is None:                                         # no song is open
            return
        self._before()
        r, notes = self._notes(rid)
        if r is None or not notes:
            self._undo.pop()
            return
        starts = sorted({float(n["t"]) for n in notes})
        for n in notes:
            later = [x for x in starts if x > float(n["t"]) + 1e-6]
            if later:
                n["d"] = round(later[0] - float(n["t"]), 4)
        self._keep()

    @Slot(str)
    def resetTune(self, rid: str) -> None:
        if self._p is None:                                         # no song is open
            return
        r = self._r(rid)
        if r is not None and r.get("tune"):
            self._before()
            r.pop("tune")
            self._keep()

    # ---------------------------------------------------------------- groove and controllers
    @Slot(str, str, float)
    @finite
    def setGroove(self, rid: str, key: str, value: float) -> None:
        """A region's swing (50–75 %), the grid it swings (1/8 or 1/16) and how human it plays (0–1), as it plays."""
        if self._p is None:                                         # no song is open
            return
        r = self._r(rid)
        if r is None or r.get("kind") == "audio" or key not in ("swing", "swingGrid", "humanize"):
            return
        self._before(("groove", rid, key))
        g = r.setdefault("groove", {})
        if key == "swing":
            g["swing"] = round(max(50.0, min(75.0, float(value))), 1)
        elif key == "swingGrid":
            g["swingGrid"] = 0.25 if float(value) < 0.4 else 0.5
        else:
            g["humanize"] = round(max(0.0, min(1.0, float(value))), 2)
        self._keep()

    @Slot(str, str, float, float)
    @finite
    def drawControl(self, rid: str, kind: str, t: float, value: float) -> None:
        """A point of a controller drawn in a region (sustain: down or up; bend: −1 to 1; mod wheel: 0 to 1), replacing
        one close by."""
        if self._p is None:                                         # no song is open
            return
        r = self._r(rid)
        if r is None or r.get("kind") == "audio" or kind not in ("sustain", "bend", "mod"):
            return
        t = round(max(0.0, min(float(r.get("length", 4)), float(t))), 4)
        v = (1.0 if value > 0.5 else 0.0) if kind == "sustain" else round(max(-1.0 if kind == "bend" else 0.0, min(1.0, float(value))), 3)
        self._before(("cc", rid, kind))
        pts = [p for p in (r.setdefault("cc", {}).get(kind) or []) if abs(p[0] - t) > 1 / 64]
        pts.append([t, v])
        r["cc"][kind] = sorted(pts)
        self._keep()

    @Slot(str, str)
    def clearControl(self, rid: str, kind: str) -> None:
        if self._p is None:                                         # no song is open
            return
        r = self._r(rid)
        if r is not None and (r.get("cc") or {}).get(kind):
            self._before()
            r["cc"].pop(kind)
            self._keep()

    @Slot(str, int, int)
    def setVelocity(self, rid: str, index: int, vel: int) -> None:
        if self._p is None:                                         # no song is open
            return
        r, notes = self._notes(rid)
        if notes is not None and 0 <= index < len(notes):
            self._before(("vel", rid, index))
            notes[index]["v"] = max(1, min(127, int(vel)))
            self._keep()

    @Slot(str, int)
    def transpose(self, rid: str, semis: int) -> None:
        if self._p is None:                                         # no song is open
            return
        self._before()
        r, notes = self._notes(rid)
        if notes is not None:
            for n in notes:
                n["p"] = max(0, min(127, n["p"] + int(semis)))
            self._keep()

    # ---------------------------------------------------------------- the transport
    def _frame(self, beats: float) -> int:
        return int(self._tm().seconds(beats) * se.SR)

    def _tm(self) -> "se.TempoMap":
        return se.TempoMap(self._p or {})

    def _mm(self) -> "se.MeterMap":
        return se.MeterMap(self._p or {})

    def _bar_len(self, at: float = 0.0) -> float:
        """A bar's length in beats (quarter notes) where `at` is."""
        mm = self._mm()
        return mm.bar_len(mm.sig_at(at))

    def _bar_starts(self, upto: float) -> list:
        return [b for b, _n, _s in self._mm().bars(max(0.0, upto) + 64)]

    def _bar_at(self, beat: float) -> float:
        """The start of the bar a beat is in."""
        return max([b for b in self._bar_starts(beat) if b <= beat + 1e-6] or [0.0])

    def _bar_round(self, beat: float) -> float:
        """The bar line nearest a beat."""
        return min(self._bar_starts(beat + 32), key=lambda b: abs(b - beat))

    def _bar_after(self, beat: float) -> float:
        """The first bar line after a beat."""
        return next((b for b in self._bar_starts(beat + 32) if b > beat + 1e-6), beat + self._bar_len(beat))

    def _bars_span(self, start: float, bars: int) -> float:
        """How many beats `bars` bars take from a bar line."""
        starts = [b for b in self._bar_starts(start + bars * 8 + 32) if b >= start - 1e-6]
        return (starts[bars] if len(starts) > bars else start + bars * self._bar_len(start)) - start

    def _restart_player(self) -> None:
        cyc = self._p.get("cycle") or {}
        cycle = (self._frame(cyc["start"]), self._frame(cyc["end"])) if cyc.get("on") else None
        self._player.start(self._p, self._folder, self._frame(self._pos), cycle, bool(self._p.get("metronome")) or self._recording, 0)

    @Slot()
    def play(self) -> None:
        if self._p is None or self._playing:
            return
        self._playing = True
        self._meter.reset()                                       # (the loudness of this playing, from where it starts)
        cyc = self._p.get("cycle") or {}
        cycle = (self._frame(cyc["start"]), self._frame(cyc["end"])) if cyc.get("on") else None
        self._player.start(self._p, self._folder, self._frame(self._pos), cycle, bool(self._p.get("metronome")), 0)
        self.changed.emit()

    @Slot()
    def stop(self) -> None:
        if self._p is None:                                         # no song is open
            return
        try:
            if self._recording:
                self._finish_recording()
        except OSError as err:                                      # a full or read-only disk: the take can't be kept
            self._recording = False
            self.said.emit(f"Couldn't keep the recording: {err.strerror or err}", True)
        finally:                                                    # whatever happened to the take, playing stops
            if self._playing:
                self._pos = self._tm().beat(self._player.song_frame() / se.SR)
                self._player.stop()
                self._playing = False
            self._levels = {}
            self.changed.emit()
            self.clockChanged.emit()

    def _player_failed(self, err: Exception) -> None:
        """The mixer couldn't make the song's sound: stop, and say so (it doesn't go quiet and play on)."""
        self.stop()
        self.said.emit(f"Playing stopped: part of the song couldn't be played ({type(err).__name__}: {err})"[:300], True)

    @Slot()
    def toggle(self) -> None:
        if self._p is None:                                         # no song is open
            return
        self.stop() if self._playing else self.play()

    @Slot(float)
    @finite
    def seek(self, beats: float) -> None:
        if self._p is None:                                         # no song is open
            return
        was = self._playing
        if was:
            self._player.stop()
            self._playing = False
        # (never past any song's end: playing from a place a million bars out would ask for all the memory there is)
        self._pos = max(0.0, min(100000.0, float(beats))) if math.isfinite(beats) else 0.0
        if was:
            self.play()
        self.clockChanged.emit()

    @Slot()
    def toStart(self) -> None:
        self.seek(0.0)

    def _tick(self) -> None:
        if self._playing and self._p is not None:
            f = self._player.song_frame()
            # (just started again, after an edit: nothing handed to the sound card yet, so it can't say where it is.
            # Read then, the playhead fell back to the song's start, and a cycle being recorded took that as coming
            # round, splitting the take.)
            if f >= 0 and self._player.settled():
                was = self._pos
                self._pos = self._tm().beat(f / se.SR)
                if self._recording and self._pos < was - 0.5 and (self._p.get("cycle") or {}).get("on"):
                    self._take_wrap()                          # round the cycle: the next take
            if not self._recording and not (self._p.get("cycle") or {}).get("on") and self._pos > se.song_length(self._p) + 4 and not self._held:
                self.stop()
                return
            self.clockChanged.emit()

    # ---------------------------------------------------------------- playing live and recording
    def _target_track(self) -> dict:
        t = self._t(self._sel_track)
        if t is None or t["kind"] == "audio":
            t = next((x for x in self._p.get("tracks", []) if x["kind"] != "audio"), None)
        return t

    def _audition(self, tid: str, pitch: int, vel: int) -> None:
        t = self._t(tid)
        if t is None or self._playing:
            return
        a = se.live_note(t.get("instrument") or {"id": "grand"}, pitch, vel, 0.35, self._folder)
        g = 10 ** (float(t.get("volume", 0)) / 20)
        self._player.play_live(f"aud{pitch}", a * g * 0.9)

    def _now(self) -> float:
        """Where the song is this moment, in beats: from the sound card's clock while playing (the playhead is only
        updated thirty times a second, so notes played were placed on that grid), else the playhead."""
        if self._playing and self._p is not None and self._player.settled():
            return self._tm().beat(self._player.song_frame() / se.SR)
        return self._pos

    @Slot(int, int)
    def noteOn(self, pitch: int, vel: int) -> None:
        if self._p is None or not 0 <= pitch <= 127:
            return
        vel = max(1, min(127, vel))
        t = self._target_track()
        if t is None or pitch in self._held:
            return
        chord = (t.get("midiFx") or {}).get("chord") or {}
        if chord.get("on"):                                  # the chord trigger plays live too
            ps = [n["p"] for n in se.apply_midi_fx([{"t": 0, "d": 1, "p": pitch, "v": vel}], {"chord": chord}, 1, int(self._p.get("key", 0)), self._p.get("mode", "major"))]
            parts = [se.live_note(t.get("instrument") or {"id": "grand"}, q, vel, 6.0, self._folder) for q in ps]
            n = max(len(x) for x in parts)
            stereo = any(x.ndim == 2 for x in parts)          # a plugin plays in stereo
            a = np.zeros((n, 2) if stereo else n, np.float32)
            for x in parts:
                a[:len(x)] += (x if x.ndim == 2 or not stereo else x[:, None]) * 0.7
        else:
            a = se.live_note(t.get("instrument") or {"id": "grand"}, pitch, vel, 6.0, self._folder)
        g = 10 ** (float(t.get("volume", 0)) / 20)
        self._player.play_live(f"key{pitch}", a * g * 0.9)
        self._held[pitch] = (self._now(), vel)
        self._held_at[pitch] = time.monotonic()

    @Slot(int)
    def noteOff(self, pitch: int) -> None:
        if self._p is None:                                         # no song is open
            return
        held = self._held.pop(pitch, None)
        self._held_at.pop(pitch, None)
        t = self._target_track()
        rel = float(se.settings((t or {}).get("instrument") or {}).get("release", 0.3)) if t else 0.3
        self._player.release_live(f"key{pitch}", int(rel * se.SR))
        if held and self._recording and self._rec and self._rec.get("kind") == "notes":
            start, vel = held
            self._rec["notes"].append({"t": start, "d": max(1 / 32, self._now() - start), "p": pitch, "v": vel})

    @Slot(str, result=int)
    def keyPitch(self, key: str) -> int:
        """Musical typing: A W S E D F T G Y H U J K O L P ; play a scale from C (octave from the window)."""
        return QWERTY.get(key.lower(), -1)

    @Slot()
    def record(self) -> None:
        """Record onto the armed track (or the selected one): notes for instruments, sound for audio tracks. A bar of
        clicks counts you in."""
        if self._p is None or self._recording:
            return
        t = next((x for x in self._p["tracks"] if x.get("arm")), None) or self._t(self._sel_track)
        if t is None:
            self.said.emit("Add a track to record onto.", True)
            return
        self._recording = True
        self._rec = {"track": t["id"], "start": self._pos, "kind": "sound" if t["kind"] == "audio" else "notes", "notes": [], "bytes": bytearray(),
                     "countIn": 0 if self._playing else int(self._p.get("countIn", 1)) * self._bar_len(self._pos)}
        if self._rec["kind"] == "sound":
            self._start_mic()
        if not self._playing:
            self._playing = True
            cyc = self._p.get("cycle") or {}
            cycle = (self._frame(cyc["start"]), self._frame(cyc["end"])) if cyc.get("on") else None
            self._player.start(self._p, self._folder, self._frame(self._pos), cycle, True, int(self._p.get("countIn", 1)))
        self.changed.emit()

    def _start_mic(self) -> None:
        if QAudioSink is None or self._demo or not sound_server():
            if not self._demo:
                self.said.emit("No sound system to record from.", True)
            return
        try:
            dev = QMediaDevices.defaultAudioInput()
            if dev.isNull():
                self.said.emit("No microphone was found.", True)
                return
            fmt = QAudioFormat()
            fmt.setSampleRate(se.SR)
            fmt.setChannelCount(1)
            fmt.setSampleFormat(QAudioFormat.SampleFormat.Float)
            # (the take is read as 48 kHz mono float: a microphone that won't record that would come out at another
            # speed, or as noise, so it isn't used, and that's said)
            if not dev.isFormatSupported(fmt):
                self.said.emit("The microphone won't record 48 kHz mono, so nothing can be recorded from it. Check the "
                               "input in Settings > Sound.", True)
                return
            self._mic = QAudioSource(dev, fmt, self)
            io = self._mic.start()
            got = self._mic.format()
            if io is None or got.sampleRate() != se.SR or got.channelCount() != 1 or got.sampleFormat() != QAudioFormat.SampleFormat.Float:
                self._mic.stop()
                self._mic = None
                self.said.emit("The microphone didn't start.", True)
                return
            if self._monitor:
                self._start_monitor(fmt)
            io.readyRead.connect(lambda: self._mic_read(io))
        except Exception as e:                               # noqa: BLE001
            self.said.emit(f"Couldn't use the microphone: {e}", True)

    def _finish_recording(self) -> None:
        rec, self._rec = self._rec, None
        self._recording = False
        if self._mic is not None:
            self._mic.stop()
            self._mic = None
        self._stop_monitor()
        if not rec:
            return
        end_at = self._now()
        for p in list(self._held):                           # notes still held end where the recording ends
            start, vel = self._held.pop(p)
            self._held_at.pop(p, None)
            rec["notes"].append({"t": start, "d": max(1 / 32, end_at - start), "p": p, "v": vel})
        if rec["kind"] == "sound":                            # the count-in was recorded too: skip it
            data = np.frombuffer(bytes(rec["bytes"])[:len(rec["bytes"]) // 4 * 4], np.float32)
            lead = int(rec.get("countIn", 0) * se.beats_to_s(1, self._tm().tempo_at(float(rec.get("start", 0)))) * se.SR)
            rec["audio"] = np.repeat(data[lead:, None], 2, axis=1)
        if self._finish_takes(rec):
            return
        start = self._bar_at(max(0.0, float(rec["start"])))
        end = max(self._pos, rec["start"] + 0.25)
        length = max(self._bar_len(start), self._bar_after(end) - start)
        if rec["kind"] == "notes":
            if not rec["notes"]:
                return
            self._before()
            notes = [dict(n, t=round(n["t"] - start, 4)) for n in rec["notes"] if n["t"] >= start]
            self._p["regions"].append({"id": self._id("r"), "track": rec["track"], "start": start, "length": length, "kind": "midi", "notes": notes, "name": "Recording"})
            self._keep()
            self.said.emit(f"Recorded {len(notes)} note{'s' if len(notes) != 1 else ''}.", False)
        else:
            data = rec["audio"]
            if len(data) < se.SR // 10:
                return
            self._add_audio_region(rec["track"], data, rec["start"], "Recording")

    @staticmethod
    def _unsaved() -> Path:
        """Where sounds go before there's a song folder: a folder of Tempo's own, private to you (it was the /tmp
        everyone on the computer shares, where they piled up)."""
        d = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "huginn" / "tempo" / "unsaved"
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        return d

    def _add_audio_region(self, tid: str, audio: np.ndarray, start: float, name: str) -> str:
        folder = (self._folder / "audio") if self._folder else self._unsaved()
        folder.mkdir(parents=True, exist_ok=True)
        fname = f"{re.sub(r'[^A-Za-z0-9]+', '-', name).strip('-') or 'sound'}-{uuid.uuid4().hex[:6]}.wav"
        se.write_wav(str(folder / fname), audio, 24)
        tm = self._tm()
        tempo = tm.tempo_at(float(start))
        self._before()
        r = {"id": self._id("r"), "track": tid, "start": round(float(start), 4),
             "length": round(tm.beat(tm.seconds(float(start)) + len(audio) / se.SR) - float(start), 4), "kind": "audio",
             "file": f"audio/{fname}" if self._folder else str(folder / fname), "offset": 0.0, "gain": 0.0, "name": name, "srcTempo": tempo}
        self._p["regions"].append(r)
        self._keep()
        return r["id"]

    def _listen_midi(self) -> None:
        """Every MIDI keyboard plugged in (raw ALSA MIDI devices), read in the background. Looked for again every few
        seconds (it was only at start: one plugged in later went unheard until Tempo was restarted); one unplugged
        lets its held notes go (their note-off will never come), and the list the window shows follows."""
        for path, th in list(self._midi_threads.items()):
            if not th.is_alive():
                del self._midi_threads[path]
        for dev in sorted(Path("/dev/snd").glob("midiC*D*")) if Path("/dev/snd").is_dir() else []:
            if str(dev) in self._midi_threads:
                continue

            def work(path=str(dev)):
                state = {}
                try:
                    with open(path, "rb", buffering=0) as fh:
                        while True:
                            data = fh.read(64)
                            if not data:
                                break
                            for kind, pitch, vel in parse_midi_bytes(state, data):
                                self._midi_in.emit(kind, pitch, vel)
                except OSError:
                    pass
                self._midi_in.emit("gone", 0, 0)                 # (unplugged: whatever it held is let go)
            th = threading.Thread(target=work, daemon=True)
            th.start()
            self._midi_threads[str(dev)] = th
        names = self._midi_list()
        if names != self._midi_names:
            self._midi_names = names
            self.midiChanged.emit()
        # a note held past a minute with no note-off (a cable pulled mid-note, a byte lost): let go
        for p, at in list(self._held_at.items()):
            if time.monotonic() - at > 60 and p in self._held:
                self._sustained.discard(p)
                self.noteOff(p)

    def _midi_event(self, kind: str, pitch: int, vel: int) -> None:
        """A keyboard's note or pedal. The sustain pedal holds notes let go while it's down (and records them that
        long); all-notes-off ends every held note. (Pitch bend and the mod wheel aren't played live: they're drawn in
        a region's lanes.)"""
        if kind == "on":
            if pitch in self._sustained:                      # struck again under the pedal: the old one ends first
                self._sustained.discard(pitch)
                self.noteOff(pitch)
            self.noteOn(pitch, vel)
        elif kind == "off":
            if self._pedal and pitch in self._held:
                self._sustained.add(pitch)
            else:
                self.noteOff(pitch)
        elif kind == "cc" and pitch == 64:
            self._pedal = vel >= 64
            if not self._pedal:
                for p in sorted(self._sustained):
                    self.noteOff(p)
                self._sustained.clear()
        elif (kind == "cc" and pitch in (120, 123)) or kind == "gone":   # all sound off / all notes off / unplugged
            self._pedal = False
            self._sustained.clear()
            for p in list(self._held):
                self.noteOff(p)

    midiChanged = Signal()

    @Property("QVariantList", notify=midiChanged)
    def midiInputs(self):
        if self._demo:
            return ["Arturia KeyStep 37"]
        return self._midi_list()

    def _midi_list(self) -> list:
        names = []
        for card in sorted(Path("/proc/asound").glob("card*")) if Path("/proc/asound").is_dir() else []:
            if list(card.glob("midi*")):
                try:
                    names.append((card / "id").read_text().strip())
                except OSError:
                    pass
        return names

    # ---------------------------------------------------------------- bringing things in, sending things out
    @Slot("QVariantList")
    def importFiles(self, urls) -> None:
        urls = urls.toVariant() if hasattr(urls, "toVariant") else urls
        for u in urls:
            if hasattr(u, "toLocalFile"):
                path = u.toLocalFile()
            else:
                path = QUrl(str(u)).toLocalFile() if str(u).startswith("file:") else str(u)
            low = path.lower()
            if low.endswith((".mid", ".midi")):
                self.importMidi(path)
            elif low.endswith(VIDEO) and probe_video(path):
                self.setVideo(path)
            else:
                a = se.load_audio(path)
                if a.size == 0:
                    self.said.emit(f"{Path(path).name} isn't a sound Tempo can read.", True)
                    continue
                if self._p is None:
                    self.newProject("empty", Path(path).stem)
                self._before()
                t = self._add_track("audio", "", Path(path).stem[:24])
                self._undo.pop()
                self._add_audio_region(t["id"], a, self._pos, Path(path).stem)

    @Slot(str)
    def importMidi(self, path: str) -> None:
        try:
            song = se.read_midi(Path(path).read_bytes())
        except (OSError, ValueError, IndexError, struct.error, ZeroDivisionError) as e:
            self.said.emit(f"Couldn't read that MIDI file: {e}", True)
            return
        if self._p is None:
            self.newProject("empty", Path(path).stem)
            self._p["tracks"] = []
            self._p["tempo"] = round(song["tempo"], 1)
            # a new song from the file: its tempo and time-signature changes too
            self._p["sig"] = [int(song["sig"][0]), int(song["sig"][1])]
            self._p["tempoChanges"] = song.get("tempoChanges") or []
            self._p["sigChanges"] = song.get("sigChanges") or []
        self._before()
        gm = {0: "grand", 1: "bright", 4: "epiano", 16: "organ", 25: "guitar", 33: "fingered", 38: "bass", 48: "strings", 61: "brass", 81: "lead", 89: "pad"}
        for tr in song["tracks"]:
            drums = tr["channel"] == 9
            nearest = gm[min(gm, key=lambda k: abs(k - tr["program"]))]
            inst = "drums" if drums else gm.get(tr["program"], nearest)
            t = self._add_track("instrument", inst, tr["name"] or se.INSTRUMENTS[inst]["name"])
            end = max(a + d for a, d, _p, _v in tr["notes"])
            bars = [b for b, _n, _s in self._mm().bars(end + 64)]
            length = next((b for b in bars if b > end), end)
            region = {"id": self._id("r"), "track": t["id"], "start": 0.0, "length": length, "kind": "midi", "name": tr["name"] or "MIDI",
                      "notes": [{"t": round(a, 4), "d": round(d, 4), "p": p, "v": v} for a, d, p, v in tr["notes"]]}
            ccs = {k: [pt for pt in v if 0 <= pt[0] <= length] for k, v in (tr.get("cc") or {}).items()}
            if any(ccs.values()):                            # the pedal, the mod wheel and bends, as drawn in the region
                region["cc"] = {k: v for k, v in ccs.items() if v}
            self._p["regions"].append(region)
        self._keep()
        self.said.emit(f"Brought in {len(song['tracks'])} track{'s' if len(song['tracks']) != 1 else ''} from {Path(path).name}.", False)

    def _exports(self) -> Path:
        d = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.MusicLocation) or Path.home() / "Music") / "Tempo Exports"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _free(self, folder: Path, base: str, ext: str) -> Path:
        out, n = folder / f"{base}{ext}", 2
        while out.exists():
            out, n = folder / f"{base} {n}{ext}", n + 1
        return out

    @Slot(str, result=str)
    def export(self, kind: str) -> str:
        """The song as a file in Music/Tempo Exports: wav, flac, mp3, ogg or m4a; "stems" (a WAV per track, in a
        folder) or "midi"."""
        if self._p is None or not self._p.get("regions"):
            self.said.emit("There's nothing to export yet.", True)
            return ""
        name = self._p.get("name", "Song")
        if self._demo:
            self.said.emit(f"Exported {name}.{kind}", False)
            return ""
        folder = self._exports()
        if kind == "midi":
            tracks, names = [], []
            for k, t in enumerate(self._p["tracks"]):
                notes = [(r["start"] + n["t"] + rep * r["length"], n["d"], n["p"], n.get("v", 100)) for r in self._p["regions"] if r["track"] == t["id"] and r.get("kind") != "audio"
                         for rep in range(int(r.get("loops", 1))) for n in r.get("notes") or [] if n["t"] < r["length"]]
                ccs = [(r["start"] + pt[0] + rep * r["length"], kind, pt[1]) for r in self._p["regions"] if r["track"] == t["id"] and r.get("kind") != "audio"
                       for rep in range(int(r.get("loops", 1))) for kind, pts in (r.get("cc") or {}).items() for pt in pts if pt[0] <= r["length"]]
                if notes:
                    kit = se.settings(t.get("instrument") or {}).get("engine") == "kit"
                    tracks.append({"channel": 9 if kit else min(15, len(tracks) + (1 if len(tracks) >= 9 else 0)), "program": se.INSTRUMENTS.get((t.get("instrument") or {}).get("id"), {}).get("program", 0),
                                   "notes": notes, "cc": sorted(ccs)})
                    names.append(t["name"])
            import huginn_store
            target = self._free(folder, name, ".mid")
            huginn_store.write_bytes(target, se.write_midi(tracks, float(self._p["tempo"]), tuple(self._p["sig"]), names=names, project=self._p), mode=None, preserve_mode=True)
            self.said.emit(f"Saved {target.name} in Music/Tempo Exports", False)
            return str(target)
        self.said.emit("Exporting…", False)
        snap = json.loads(json.dumps(self._p))
        folder_in = self._folder

        def work():
            try:
                if kind == "video":                            # the song under the film's picture
                    import huginn_store
                    v = snap.get("video") or {}
                    if not v.get("file") or not Path(v["file"]).is_file():
                        raise OSError("the film isn't where it was")
                    if not shutil.which("ffmpeg"):
                        raise OSError("it needs ffmpeg")
                    ext = Path(v["file"]).suffix.lower() if Path(v["file"]).suffix.lower() in (".mov", ".mkv") else ".mp4"
                    target = self._free(folder, name, ext)
                    wav = target.with_name(f".{target.stem}.{uuid.uuid4().hex[:8]}.song.wav")
                    se.write_wav(str(wav), se.render_song(snap, folder_in), 24)
                    try:
                        with huginn_store.staged_write(target, mode=None, preserve_mode=True, suffix=f".part{ext}") as tmp:
                            done = subprocess.run(mux_command(v["file"], str(wav), str(tmp), float(v.get("offset", 0)), float(v.get("duration", 0))),
                                                  capture_output=True, text=True, timeout=3600)
                            if done.returncode != 0 or not tmp.is_file() or tmp.stat().st_size == 0:
                                raise OSError((done.stderr.strip().splitlines() or ["ffmpeg stopped"])[-1][:140])
                    finally:
                        wav.unlink(missing_ok=True)
                    result = (str(target), f"Saved {target.name} in Music/Tempo Exports, the film with your music")
                elif kind == "stems":
                    out_dir = self._free(folder, f"{name} stems", "")
                    out_dir.mkdir(parents=True)
                    used = set()
                    try:
                        for t in snap["tracks"]:
                            if any(r["track"] == t["id"] for r in snap["regions"]):
                                safe = re.sub(r"[\\/:*?<>|]+", " ", t["name"]).strip() or t["id"]
                                stem, k = safe, 2
                                while stem.lower() in used:            # two tracks named alike: each keeps its own stem
                                    stem, k = f"{safe} {k}", k + 1
                                used.add(stem.lower())
                                se.write_wav(str(out_dir / f"{stem}.wav"), se.render_song(snap, folder_in, tracks=[t["id"]]), 24)
                    except BaseException:
                        shutil.rmtree(out_dir, ignore_errors=True)
                        raise
                    result = (str(out_dir), f"Saved the stems in Music/Tempo Exports/{out_dir.name}")
                elif kind == "iamf":                           # Eclipsa Audio: Opus in IAMF, in an MP4 (.m4a), with its loudness
                    import huginn_iamf
                    target = self._free(folder, name, ".m4a")
                    wav = target.with_name(f".{target.stem}.{uuid.uuid4().hex[:8]}.song.wav")
                    se.write_wav(str(wav), se.render_song(snap, folder_in), 24)
                    try:
                        good, why = huginn_iamf.make(str(wav), str(target), title=name)
                    finally:
                        wav.unlink(missing_ok=True)
                    result = (str(target), f"Saved {target.name} (Eclipsa Audio) in Music/Tempo Exports") if good else ("", f"Couldn't make Eclipsa Audio: {why}")
                else:
                    audio = se.render_song(snap, folder_in)
                    target = self._free(folder, name, "." + kind)
                    if kind == "wav":
                        se.write_wav(str(target), audio, 24)
                        good = True
                    else:
                        good = se.encode(audio, str(target), kind)
                    result = (str(target), f"Saved {target.name} in Music/Tempo Exports") if good else ("", "Couldn't make that kind of file (it needs ffmpeg).")
            except Exception as e:                           # noqa: BLE001
                result = ("", f"Couldn't export: {e}")
            self._back.emit(lambda: self._exported(result))
        threading.Thread(target=work, daemon=True).start()
        return "…"

    dragShelf = Property(QObject, lambda self: self.drag_shelf, constant=True)

    @Slot(int, str)
    def dragOut(self, ticket: int, region: str) -> None:
        huginn_tempo_drag.drag_out(self, ticket, region)

    @Slot(str)
    def copySound(self, region: str) -> None:
        huginn_tempo_drag.copy(self, region)

    def _exported(self, result) -> None:
        self._last_export = result[0]
        self.said.emit(result[1], not result[0])
        self.changed.emit()

    lastExport = Property(str, lambda self: getattr(self, "_last_export", ""), notify=changed)

    # ---------------------------------------------------------------- pass five: from a recording, notes and chords
    def _heard(self, r: dict) -> np.ndarray:
        """A region's sound as it plays in the song (its takes, comp, offset, tempo and tune), before the track's effects."""
        m = se.Mixer(json.loads(json.dumps(self._p)), self._folder)
        return m._region_audio(self._t(r["track"]) or {}, r)

    @Slot(str)
    def drumNotes(self, rid: str) -> None:
        """A drum recording's hits as notes on a drum track under it (kick, snare and hi-hat, as hard as they were hit),
        to play with another kit, or alongside to fill it out."""
        if self._p is None:
            return
        r = self._r(rid)
        if r is None or r.get("kind") != "audio" or f"drums:{rid}" in self._busy:
            if r is not None and r.get("kind") != "audio":
                self.said.emit("Drum notes come from a recording of drums.", True)
            return
        try:
            audio = self._heard(r)
        except Exception:                                     # noqa: BLE001
            self.said.emit("Couldn't read that recording.", True)
            return
        tm, start = self._tm(), float(r["start"])
        sec0 = tm.seconds(start)
        heard_len = min(float(r["length"]), LONGEST, tm.beat(sec0 + len(audio) / se.SR) - start + 1.0)   # (no longer than its sound)
        self._busy.add(f"drums:{rid}")
        self.changed.emit()

        def work():
            try:
                notes = se.hits_to_notes(se.drum_hits(audio), lambda t: tm.beat(sec0 + t), start)
            except Exception:                                 # noqa: BLE001
                notes = None

            def done():
                self._busy.discard(f"drums:{rid}")
                r2 = self._r(rid)
                if r2 is None or notes is None:
                    self.said.emit("Couldn't hear the drums in that.", True)
                elif not notes:
                    self.said.emit("No drum hits were heard in it.", True)
                else:
                    self._before()
                    src = self._t(r2["track"]) or {}
                    t = self._add_track("instrument", "drums", f"{src.get('name', 'Drums')[:18]} notes")
                    order = [x["id"] for x in self._p["tracks"]]             # just under the recording
                    self._p["tracks"].insert(order.index(r2["track"]) + 1, self._p["tracks"].pop(order.index(t["id"])))
                    reg = {"id": self._id("r"), "track": t["id"], "start": start, "length": round(max(1.0, heard_len), 4), "kind": "midi", "name": "Drum notes",
                           "notes": [n for n in notes if n["t"] < heard_len]}
                    self._p["regions"].append(reg)
                    self._sel_region, self._sel_track = reg["id"], t["id"]
                    self._keep()
                    count = {k: sum(1 for n in reg["notes"] if n["p"] == p) for k, p in se.DRUM_PITCH.items()}
                    self.said.emit(f"{len(reg['notes'])} hits on a drum track under it: {count['kick']} kick, {count['snare']} snare, {count['hat']} hi-hat. "
                                   "Pick any kit; the recording still plays (mute it to hear only the notes).", False)
                self.changed.emit()
            self._back.emit(done)
        threading.Thread(target=work, daemon=True).start()

    @Slot(str)
    def findChords(self, rid: str) -> None:
        """The chords of a region, beat by beat (a recording listened to, written notes read), shown over it."""
        if self._p is None:
            return
        r = self._r(rid)
        if r is None or f"chords:{rid}" in self._busy:
            return
        tm, start, length = self._tm(), float(r["start"]), min(float(r["length"]), LONGEST)    # (as Drums to Notes)
        beats = [float(b) for b in np.arange(0.0, length, 1.0)]
        if r.get("kind") != "audio":
            notes = [n for n in (r.get("notes") or []) if n["p"] >= 21]
            t = self._t(r["track"]) or {}
            if se.settings(t.get("instrument") or {}).get("engine") == "kit":
                self.said.emit("Drums have no chords.", True)
                return
            names = se.name_chords([se.notes_chroma(notes, b, b + 1.0) for b in beats])
            return self._chords_found(rid, se.merge_chords(beats, names))
        try:
            audio = self._heard(r)
        except Exception:                                     # noqa: BLE001
            self.said.emit("Couldn't read that recording.", True)
            return
        sec0 = tm.seconds(start)
        self._busy.add(f"chords:{rid}")
        self.changed.emit()

        def work():
            try:
                names = se.name_chords([se.chroma_of(audio, tm.seconds(start + b) - sec0, tm.seconds(start + b + 1.0) - sec0) for b in beats])
                found = se.merge_chords(beats, names)
            except Exception:                                 # noqa: BLE001
                found = None

            def done():
                self._busy.discard(f"chords:{rid}")
                if found is None:
                    self.said.emit("Couldn't hear chords in that.", True)
                    self.changed.emit()
                else:
                    self._chords_found(rid, found)
            self._back.emit(done)
        threading.Thread(target=work, daemon=True).start()

    def _chords_found(self, rid: str, found: list) -> None:
        r = self._r(rid)
        if r is None:
            return
        names = [c[1] for c in found if c[1]]
        if not names:
            self.said.emit("No chords were heard in it.", True)
            self.changed.emit()
            return
        self._before()
        r["chords"] = found
        self._keep()
        shown = " ".join(dict.fromkeys(names))
        self.said.emit(f"{len(names)} chord{'s' if len(names) != 1 else ''}: {shown[:80]}", False)

    @Slot(str, result=str)
    def chordsToTrack(self, rid: str) -> str:
        """The chords found in a region, played on a pad on a new track under it (a low root and the chord, held for
        each). Returns the new region's id."""
        if self._p is None:
            return ""
        r = self._r(rid)
        chords = (r or {}).get("chords") or []
        if r is None or not any(c[1] for c in chords):
            self.said.emit("Find the chords first.", True)
            return ""
        length = min(float(r["length"]), LONGEST, max(float(c[0]) for c in chords) + 64.0)
        notes = []
        for k, (b, name) in enumerate(chords):
            end = float(chords[k + 1][0]) if k + 1 < len(chords) else length
            if not name or end <= b:
                continue
            for p in se.chord_pitches(name):
                notes.append({"t": round(float(b), 4), "d": round(min(end, length) - float(b), 4), "p": p, "v": 78 if p < 48 else 70})
        self._before()
        src = self._t(r["track"]) or {}
        t = self._add_track("instrument", "pad", f"{src.get('name', 'Chords')[:18]} chords")
        order = [x["id"] for x in self._p["tracks"]]
        self._p["tracks"].insert(order.index(r["track"]) + 1, self._p["tracks"].pop(order.index(t["id"])))
        reg = {"id": self._id("r"), "track": t["id"], "start": float(r["start"]), "length": length, "kind": "midi", "name": "Chords", "notes": notes,
               "chords": [list(c) for c in chords]}
        self._p["regions"].append(reg)
        self._sel_region, self._sel_track = reg["id"], t["id"]
        self._keep()
        self.said.emit(f"The chords on a pad under it: {len(set(n['t'] for n in notes))} of them. Pick any instrument.", False)
        return reg["id"]

    # ---------------------------------------------------------------- pass five: mastering toward a song you like
    @Slot(str)
    def setReference(self, path: str) -> None:
        """A finished song to master toward: its balance and loudness are listened to (in the background), and it can
        be heard in place of yours, just as loud, to compare."""
        if self._p is None:
            return
        path = QUrl(path).toLocalFile() if str(path).startswith("file:") else str(path)
        if not path or not Path(path).is_file():
            self.said.emit("That song isn't there.", True)
            return
        if "reference" in self._busy:
            return
        snap = json.loads(json.dumps(self._p))
        snap.setdefault("master", {})["hearRef"] = False
        self._busy.add("reference")
        self.changed.emit()
        self.said.emit(f"Listening to {Path(path).name}…", False)

        def work():
            try:
                ref = se.load_audio(path)
                info = se.reference_of(ref) if len(ref) > se.SR * 2 else None
                song = se.render_song(snap, self._folder, tail=1.0) if snap.get("regions") else np.zeros((0, 2), np.float32)
                info["songLoud"] = round(se.loudness(song), 2) if info and len(song) > se.SR else (info or {}).get("loud", -14.0)
            except Exception:                                 # noqa: BLE001
                info = None

            def done():
                self._busy.discard("reference")
                if not info:
                    self.said.emit("Tempo can't read that as a song (or it's too short).", True)
                else:
                    self._before()
                    self._p.setdefault("master", {})["reference"] = dict(info, file=path, name=Path(path).stem[:60])
                    self._match_reference()
                    self._keep()
                    self.said.emit(f"{Path(path).stem[:40]}: {info['loud']} LUFS. Master toward it, or hear it in place of your song.", False)
                self.changed.emit()
            self._back.emit(done)
        threading.Thread(target=work, daemon=True).start()

    def _match_reference(self) -> None:
        """How much the reference is turned up or down to be just as loud as the song as it plays (mastered or not)."""
        m = self._p.get("master") or {}
        ref, mastering = m.get("reference"), m.get("mastering") or {}
        if ref:
            here = float(mastering["after"]) if mastering.get("on") and "after" in mastering else float(ref.get("songLoud", ref.get("loud", -14)))
            ref["match"] = round(max(-30.0, min(30.0, here - float(ref.get("loud", -14)))), 2)

    @Slot(bool)
    def hearReference(self, on: bool) -> None:
        """A/B: the reference in place of the song, at the same place and just as loud (playing goes on)."""
        if self._p is None or not (self._p.get("master") or {}).get("reference"):
            return
        self._before()                                           # (one undo step, like any other change)
        self._match_reference()
        self._p["master"]["hearRef"] = bool(on)
        self._keep()

    @Slot()
    def removeReference(self) -> None:
        if self._p is not None and (self._p.get("master") or {}).get("reference"):
            self._before()
            self._p["master"].pop("reference", None)
            self._p["master"].pop("hearRef", None)
            self._keep()

    hearingReference = Property(bool, lambda self: bool(((self._p or {}).get("master") or {}).get("hearRef")), notify=changed)
    referencing = Property(bool, lambda self: "reference" in self._busy, notify=changed)

    # ---------------------------------------------------------------- pass five: a film to score
    @Slot(str)
    def setVideo(self, path: str) -> None:
        """A film to write music to: its pictures follow the playhead in the Picture window, its sound comes in on a
        track of its own, and Export › Film puts the song under it."""
        path = QUrl(path).toLocalFile() if str(path).startswith("file:") else str(path)
        info = probe_video(path)
        if not info:
            self.said.emit("Tempo can't read that film (it needs ffmpeg).", True)
            return
        path = self._lasting(path)
        if not path:
            return
        if self._p is None:
            self.newProject("empty", Path(path).stem)
        self._before()
        self._p["video"] = dict(info, file=path, name=Path(path).name, offset=0.0)
        self._keep()
        self._make_pictures()
        if info["audio"]:
            sound = se.load_audio(path)
            if sound.size:
                t = self._add_track("audio", "", f"{Path(path).stem[:16]} sound")
                self._add_audio_region(t["id"], sound, 0.0, Path(path).stem)
                self._undo.pop()                             # (one undo takes the film and its sound away together)
        self.said.emit(f"{Path(path).name} is the song's picture: it follows the playhead.", False)

    def _make_pictures(self) -> None:
        v = (self._p or {}).get("video") or {}
        if not v.get("file") or self._demo:
            return
        out = picture_dir(v["file"])
        if (out / "done").is_file() or "picture" in self._busy:
            return
        rate = picture_rate(float(v.get("duration", 0)), float(v.get("fps", 25)))
        self._busy.add("picture")
        self.changed.emit()

        def work():
            import huginn_store
            try:
                out.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with huginn_store.locked(out.parent / f".{out.name}", wait=10.0):
                    if (out / "done").is_file():
                        ok = True
                    else:
                        out.mkdir(parents=True, exist_ok=True)           # (in the try: a folder that can't be made is said, not stuck)
                        ok = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", v["file"], "-vf", f"fps={rate:g},scale=-2:200", "-q:v", "5", str(out / "f%05d.jpg")],
                                            capture_output=True, timeout=7200).returncode == 0
                        if ok:
                            huginn_store.write_json(out / "done", {"rate": rate, "count": len(list(out.glob("f*.jpg")))}, mode=None)
            except (OSError, subprocess.SubprocessError):
                ok = False

            def done():
                self._busy.discard("picture")
                if not ok:
                    self.said.emit("Couldn't read the film's pictures.", True)
                self.changed.emit()
                self.clockChanged.emit()
            self._back.emit(done)
        threading.Thread(target=work, daemon=True).start()

    def _video_view(self) -> dict:
        v = (self._p or {}).get("video")
        if not v:
            return {}
        info = {}
        try:
            info = json.loads((picture_dir(v["file"]) / "done").read_text())
        except (OSError, ValueError):
            pass
        return {"name": v.get("name", ""), "duration": v.get("duration", 0), "offset": v.get("offset", 0.0), "fps": v.get("fps", 25),
                "ready": bool(info), "making": "picture" in self._busy, "there": Path(v.get("file", "")).is_file(), "width": v.get("width", 16), "height": v.get("height", 9)}

    video = Property("QVariantMap", _video_view, notify=changed)
    seconds = Property(float, lambda self: self._tm().seconds(self._pos) if self._p is not None else 0.0, notify=clockChanged)

    @Slot(float, result=str)
    def videoFrame(self, seconds: float) -> str:
        """The film's picture at a moment of the song (as a file:// address), "" before or after it."""
        v = (self._p or {}).get("video")
        if not v or not math.isfinite(seconds):
            return ""
        d = picture_dir(v["file"])
        try:
            info = json.loads((d / "done").read_text())
        except (OSError, ValueError):
            return ""
        at = seconds + float(v.get("offset", 0))
        if at < 0 or at > float(v.get("duration", 0)) + 0.05:
            return ""
        k = max(1, min(int(info.get("count", 1)), int(at * float(info.get("rate", 10))) + 1))
        f = d / f"f{k:05d}.jpg"
        try:
            if f.is_file() and f.stat().st_size > 2:
                with open(f, "rb") as fh:
                    if fh.read(2) == b"\xff\xd8":
                        return QUrl.fromLocalFile(str(f)).toString()
        except OSError:
            pass
        (d / "done").unlink(missing_ok=True)
        self._make_pictures()
        return ""

    @Slot(float)
    def setVideoOffset(self, seconds: float) -> None:
        """Where in the film the song starts (a film's opening titles before the music, say)."""
        v = (self._p or {}).get("video")
        if v and math.isfinite(seconds):
            self._before("videoOffset")
            v["offset"] = round(max(-3600.0, min(float(v.get("duration", 0)), float(seconds))), 3)
            self._keep()

    @Slot()
    def removeVideo(self) -> None:
        if self._p is not None and self._p.get("video"):
            self._before()
            self._p.pop("video")
            self._keep()

    # ---------------------------------------------------------------- for games (huginn_tempo_game.py has the sound of it)
    loudnessNow = Property("QVariantMap", lambda self: self._meter.read(), notify=clockChanged)
    gameBusy = Property(str, lambda self: self._game_busy, notify=changed)
    gameFormats = Property("QVariantList", lambda self: [{"id": k, "name": v[0]} for k, v in tg.FORMATS.items()], constant=True)

    @Slot()
    def resetLoudness(self) -> None:
        self._meter.reset()
        self.clockChanged.emit()

    @Slot(str, result="QVariantMap")
    def gameFolder(self, path: str) -> dict:
        """What a folder is, for the export sheet: a Godot or Unreal project (and where its sound goes), or just a folder."""
        path = _local_path(path)
        if not path:
            return {"kind": "", "root": "", "sound": "", "note": "", "there": False, "path": ""}
        here = Path(path).expanduser()
        return dict(tg.project_kind(here), there=here.is_dir(), path=str(here))

    def _game_items(self, opt: dict) -> list:
        """What an export makes: [{key, name, start, end (beats), tracks (ids, or None for the mix), loop}]."""
        p, what = self._p, str(opt.get("what") or "song")
        end, items = se.song_length(p), []
        used = [t for t in p["tracks"] if t["kind"] != "stack" and any(r["track"] == t["id"] for r in p["regions"])]
        if what == "regions":
            tid = str(opt.get("track") or self._sel_track)
            for r in sorted((r for r in p["regions"] if r["track"] == tid and not r.get("muted")), key=lambda r: r["start"]):
                items.append({"key": r["id"], "name": r.get("name") or (self._t(tid) or {}).get("name", "sound"), "start": float(r["start"]),
                              "end": float(r["start"]) + float(r["length"]) * max(1, int(r.get("loops", 1))), "tracks": [tid], "loop": False, "one": True})
        else:
            spans = [{"key": "song", "name": p.get("name", "Song"), "start": 0.0, "end": end, "loop": bool(opt.get("loop"))}]
            if what == "sections":
                spans = [{"key": sec["id"], "name": sec["name"], "start": float(sec["start"]), "end": float(sec["start"]) + float(sec["length"]),
                          "loop": bool(opt.get("loop")) and not re.search(r"intro|outro|end|sting|stinger", sec["name"], re.I)} for sec in self.sections if sec["start"] < end]
            for sp in spans:
                if opt.get("layers"):                              # one file per track: layers a game brings in and out
                    items += [dict(sp, key=f"{sp['key']}/{t['id']}", name=f"{sp['name']} {t['name']}", tracks=[t["id"]], of=sp["key"]) for t in used]
                else:
                    items.append(dict(sp, tracks=None))
        loops = opt.get("loops") if isinstance(opt.get("loops"), dict) else {}
        self._game_over = max(0, len(items) - tg.MAX_FILES)       # (past the most one export makes: said, not dropped quietly)
        seen, style, prefix = {}, ("as" if opt.get("names") == "as" else "snake"), str(opt.get("prefix") or "")[:40]
        for it in items[:tg.MAX_FILES]:
            if it.get("of", it["key"]) in loops and not it.get("one"):
                it["loop"] = bool(loops[it.get("of", it["key"])])
            stem = tg.engine_name(prefix + it["name"], style)
            seen[stem] = seen.get(stem, 0) + 1
            it["stem"] = stem
        count = {}
        for it in items[:tg.MAX_FILES]:                            # the same name twice: numbered (footstep_01, footstep_02)
            if seen[it["stem"]] > 1:
                count[it["stem"]] = count.get(it["stem"], 0) + 1
                it["stem"] += ("_%02d" if style == "snake" else " %02d") % count[it["stem"]]
        return items[:tg.MAX_FILES]

    def _game_dir(self, opt: dict) -> Path:
        typed = _local_path(str(opt.get("folder") or ""))
        return Path(typed).expanduser() if typed else self._exports() / tg.engine_name((self._p or {}).get("name", "Song") + " for a game", "as")

    @Slot("QVariantMap", result="QVariantList")
    def gamePlan(self, options) -> list:
        """The files an export would write, before it writes them: [{key, file, seconds, loop, canLoop}]."""
        if self._p is None:
            return []
        opt = dict(options.toVariant() if hasattr(options, "toVariant") else options)
        ext, tm = tg.FORMATS.get(str(opt.get("format")), tg.FORMATS["wav24"])[1], self._tm()
        plan = [{"key": it.get("of", it["key"]), "file": it["stem"] + ext, "seconds": round(tm.seconds(it["end"]) - tm.seconds(it["start"]), 2), "loop": it["loop"], "canLoop": not it.get("one")}
                for it in self._game_items(opt)]
        if getattr(self, "_game_over", 0):
            plan.append({"key": "", "file": f"…and {self._game_over} more, past the {tg.MAX_FILES} one export writes: export them by section or track",
                         "seconds": 0, "loop": False, "canLoop": False, "over": True})
        return plan

    @Slot("QVariantMap", result=str)
    def gameExport(self, options) -> str:
        """Write the song as a game takes it: the whole mix, each section, each track as a layer, or each region of a
        track (voice lines, sound effects), as files named for an engine, at one loudness, the loops joined end to
        start with their loop points written in. Files of the same name in the folder are replaced: exporting again
        into the game's folder is the point. Returns "" when under way, else why not."""
        if self._p is None or not self._p.get("regions"):
            return "There's nothing to export yet."
        if self._game_busy:
            return "An export is already under way."
        opt = dict(options.toVariant() if hasattr(options, "toVariant") else options)
        fmt = str(opt.get("format")) if opt.get("format") in tg.FORMATS else "wav24"
        try:
            rate = int(opt.get("rate") or se.SR)
        except (TypeError, ValueError):
            rate = se.SR
        rate = rate if rate in tg.RATES else se.SR
        how = str(opt.get("loud")) if opt.get("loud") in ("none", "peak", "lufs") else "none"
        try:
            target = max(-40.0, min(0.0, float(opt.get("target", -16.0 if how == "lufs" else -1.0))))
            tail = max(0.0, min(30.0, float(opt.get("tail", 2.0))))
        except (TypeError, ValueError):
            target, tail = (-16.0 if how == "lufs" else -1.0), 2.0
        mono = bool(opt.get("mono"))
        items = self._game_items(opt)
        over = self._game_over
        if not items:
            return "This track has no regions to export." if opt.get("what") == "regions" else "The song has no sections yet: add some (Sections), or export the whole song." if opt.get("what") == "sections" else "There's nothing to export yet."
        tm = self._tm()
        if any(tm.seconds(it["end"]) - tm.seconds(it["start"]) > tg.MAX_SECONDS for it in items):
            return "One of those files would be over an hour long."
        if fmt in ("ogg", "flac") and not tg.shutil.which("ffmpeg"):
            return "Ogg and FLAC files need ffmpeg."
        folder = self._game_dir(opt)
        if self._demo:
            self.said.emit(f"Would write {len(items)} file{'' if len(items) == 1 else 's'} to {folder}.", False)
            return ""
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as err:
            return f"That folder can't be made: {err.strerror or err}"
        if not os.access(folder, os.W_OK):
            return "That folder can't be written to."
        snap, folder_in, ext = json.loads(json.dumps(self._p)), self._folder, tg.FORMATS[fmt][1]
        self._game_busy = f"Exporting 0 of {len(items)}…"
        self.changed.emit()

        def work():
            import contextlib
            import huginn_store
            done, notes, gains = [], [], {}
            try:
                with contextlib.ExitStack() as stack:
                    for k, it in enumerate(items):
                        a0, a1 = tm.seconds(it["start"]), tm.seconds(it["end"])
                        body = int(round((a1 - a0) * se.SR))
                        ring = max(tail, 4.0) if it["loop"] else (0.6 if it.get("one") and tail > 0.6 else tail)

                        def draw(tracks):
                            return se.render_song(snap, folder_in, tracks=tracks, tail=ring, start_beats=it["start"], end_beats=it["end"])
                        def shape(a):                                   # (one channel is measured as one channel: what the file will hold)
                            a = tg.seamless(a, body) if it["loop"] else a
                            return tg.stereo(a.mean(axis=1)) if mono else a
                        audio = shape(draw(it["tracks"]))
                        if it.get("one"):                               # a voice line, an effect: its ringing kept, the silence after it not
                            loud = np.nonzero(np.abs(audio).max(axis=1) > 10 ** (-66 / 20))[0]
                            audio = audio[:max(body if len(loud) == 0 else min(len(audio), max(int(loud[-1]) + se.SR // 100, 1)), 1)]
                        if "of" in it:                                  # layers of one piece share one gain: the mix's, so they still add up to it
                            if it["of"] not in gains:
                                mix = draw(None)
                                gains[it["of"]] = tg.normalise(shape(mix), how, target, mono=mono)[1]
                            info = gains[it["of"]]
                            audio = (audio * (10 ** (info["gain"] / 20))).astype(np.float32)
                        else:
                            audio, info = tg.normalise(audio, how, target, mono=mono)
                        if info.get("note") and (it.get("of", it["key"]), info["note"]) not in notes:
                            notes.append((it.get("of", it["key"]), info["note"]))
                        target_file = folder / (it["stem"] + ext)
                        tmp = stack.enter_context(huginn_store.staged_write(target_file, mode=None, preserve_mode=True, suffix=f".part{ext}"))
                        if not tg.write(str(tmp), audio, fmt, rate, mono, (0.0, len(audio) / se.SR) if it["loop"] else None) or not tmp.is_file() or tmp.stat().st_size == 0:
                            raise OSError(f"{target_file.name} couldn't be written")
                        done.append(str(target_file))
                        self._back.emit(lambda n=k + 1: self._game_step(f"Exporting {n} of {len(items)}…"))
                kind = tg.project_kind(folder)
                text = f"Wrote {len(done)} file{'' if len(done) == 1 else 's'} to {folder}." + (f" {len(notes)} couldn't reach the loudness asked for without clipping." if notes else "")
                if over:
                    text += f" {over} more weren't written (one export writes {tg.MAX_FILES} at most): export them by section or track."
                if kind["kind"] and any(it["loop"] for it in items):
                    text += " " + kind["note"]
                result = (str(folder), text, False)
            except Exception as err:                                # noqa: BLE001 (whatever went wrong is said, and the window is let go)
                done.clear()
                result = ("", f"Couldn't export: {err}", True)
            self._back.emit(lambda: self._game_done(result, done))
        threading.Thread(target=work, daemon=True).start()
        return ""

    def _game_step(self, text: str) -> None:
        if self._game_busy:
            self._game_busy = text
            self.changed.emit()

    def _game_done(self, result, files) -> None:
        self._game_busy, self._game_files = "", list(files)
        if result[0]:
            self._last_export = result[0]
        self.said.emit(result[1], result[2])
        self.changed.emit()

    # ---- sound effects from numbers
    sfxKinds = Property("QVariantList", lambda self: [{"id": k, "name": n} for k, n in tg.SFX_KINDS], constant=True)
    sfxKnobs = Property("QVariantList", lambda self: [{"id": k, "name": n, "min": lo, "max": hi} for k, n, lo, hi in tg.SFX_KNOBS], constant=True)
    sfxWaves = Property("QVariantList", lambda self: list(tg.WAVES), constant=True)

    @Slot(str, result="QVariantMap")
    def sfxNew(self, kind: str) -> dict:
        """Another sound of a kind (a new one each time it's asked)."""
        self._sfx_seed += 1
        return tg.sfx_preset(kind if any(kind == k for k, _n in tg.SFX_KINDS) else "random", self._sfx_seed)

    @Slot("QVariantMap", result="QVariantMap")
    def sfxMutate(self, params) -> dict:
        self._sfx_seed += 1
        return tg.sfx_mutate(dict(params.toVariant() if hasattr(params, "toVariant") else params), self._sfx_seed)

    def _sfx_audio(self, params) -> np.ndarray:
        return tg.sfx(dict(params.toVariant() if hasattr(params, "toVariant") else params), 1)

    @Slot("QVariantMap", int, result="QVariantList")
    def sfxShape(self, params, count: int) -> list:
        """The sound's outline, for drawing: `count` heights from 0 to 1."""
        a = self._sfx_audio(params)
        return se.peaks(tg.stereo(a), max(8, min(600, int(count)))) if len(a) else []

    @Slot("QVariantMap", result=float)
    def sfxPlay(self, params) -> float:
        """Hear it. Returns its length in seconds."""
        a = self._sfx_audio(params)
        if len(a) and not self._demo:
            self._player.stop_live("preview")
            self._player.play_live("preview", a * 0.8)
        return round(len(a) / se.SR, 3)

    @Slot("QVariantMap", str, result=str)
    def sfxAdd(self, params, name: str) -> str:
        """Put the sound in the song at the playhead, on the selected sound track or a new one. Returns the region."""
        a = self._sfx_audio(params)
        if not len(a):
            self.said.emit("That sound has no length: raise Hold or Decay.", True)
            return ""
        name = re.sub(r"\s+", " ", re.sub(r"[\\/:*?\"<>|]+", " ", name or "")).strip()[:40] or "Effect"
        if self._p is None:
            self.newProject("empty", name)
        t = self._t(self._sel_track)
        if not t or t["kind"] != "audio":
            t = next((x for x in self._p["tracks"] if x["kind"] == "audio" and x["name"] == "Sound Effects"), None)
            if t is None:
                self._before()
                t = self._add_track("audio", "", "Sound Effects")
                t["reverb"] = 0.0
                self._undo.pop()
        rid = self._add_audio_region(t["id"], tg.stereo(a), self._pos, name)
        self.selectRegion(rid)
        return rid

    # ---- tools for a recording
    def _plain_audio(self, rid: str):
        """(region, its track, its sound as it plays without gain or fades, played seconds per source second) for a
        sound region that isn't a comp of takes; else (None, None, None, 1) and a word about why."""
        r = self._r(rid)
        if not r or r.get("kind") != "audio":
            return None, None, None, 1.0
        if r.get("comp") and r.get("takes"):
            self.said.emit("Flatten its takes first (Takes › Flatten).", True)
            return None, None, None, 1.0
        m = se.Mixer(self._p, self._folder)
        audio = m._region_audio(self._t(r["track"]), dict(r, gain=0.0, fadeIn=0.0, fadeOut=0.0))
        return r, self._t(r["track"]), np.asarray(audio, np.float32), m._take_audio(r, r.get("file", ""))[1]

    @Slot(str, float, float, result=int)
    @finite
    def stripSilence(self, rid: str, threshold: float, gap: float) -> int:
        """Cut a recording into a region for each stretch of sound, leaving out the silence between: one long take of
        voice lines becomes a region per line. Nothing is thrown away: each region can be dragged wider again.
        Returns how many regions there are now (0: nothing was done)."""
        if self._p is None:
            return 0
        r, _t, audio, ratio = self._plain_audio(rid)
        if r is None or int(r.get("loops", 1)) > 1:
            return 0
        spans = tg.sound_spans(audio, max(-80.0, min(-6.0, threshold or -45.0)), max(0.05, min(10.0, gap or 0.3)))
        if not spans:
            self.said.emit("There's no sound in that region above the level set.", True)
            return 0
        if len(spans) == 1 and spans[0][0] <= se.SR // 50 and spans[0][1] >= len(audio) - se.SR // 50:
            self.said.emit("There's no silence in it to take out.", False)
            return 0
        tm = self._tm()
        t0, off0, base = tm.seconds(float(r["start"])), float(r.get("offset", 0)), r.get("name") or "Take"
        self._before()
        made = []
        for k, (a, b) in enumerate(spans[:200]):
            piece = r if k == 0 else copy.deepcopy(made[0])
            if k:
                piece["id"] = self._id("r")
                self._p["regions"].append(piece)
            start = tm.beat(t0 + a / se.SR)
            piece.update(start=round(start, 4), length=round(max(0.01, tm.beat(t0 + b / se.SR) - start), 4), offset=round(off0 + a / se.SR / max(ratio, 1e-6), 5),
                         name=f"{base} {k + 1:02d}"[:60], fadeIn=0.0, fadeOut=0.0)
            piece.pop("loop", None)
            made.append(piece)
        self._keep()
        self.said.emit(f"{len(made)} regions, the silence between them left out.", False)
        return len(made)

    @Slot(str, result=float)
    def normalizeRegion(self, rid: str) -> float:
        """Set a recording's gain so its highest point is 1 dB under full. Returns the gain it was given (dB)."""
        if self._p is None:
            return 0.0
        r, _t, audio, _ratio = self._plain_audio(rid)
        if r is None or not len(audio):
            return 0.0
        peak = tg.true_peak(audio)
        if peak <= -100:
            self.said.emit("That region is silent.", True)
            return 0.0
        gain = round(max(-30.0, min(12.0, -1.0 - peak)), 1)
        self._before()
        r["gain"] = gain
        self._keep()
        if -1.0 - peak > 12.0:
            self.said.emit("It is very quiet: its gain is as high as a region's goes (12 dB).", False)
        return gain

    @Slot(str, int, float, float, result=int)
    @finite
    def makeVariations(self, rid: str, count: int, pitch: float, gain: float) -> int:
        """Several slightly different copies of a sound after it on its track, each its own file (a footstep, five
        ways). Returns how many were made."""
        if self._p is None:
            return 0
        r, _t, audio, _ratio = self._plain_audio(rid)
        if r is None or not len(audio):
            return 0
        count = max(1, min(32, int(count)))
        self._sfx_seed += 1
        sounds = tg.variations(audio * se.db(float(r.get("gain", 0))), count, self._sfx_seed, max(0.0, min(12.0, pitch)), max(0.0, min(12.0, gain)))
        tm, base = self._tm(), re.sub(r"\s+\d+$", "", r.get("name") or "Sound")
        at = tm.seconds(float(r["start"]) + float(r["length"])) + 0.25
        self._before()
        mark = self._undo[-1]
        for k, a in enumerate(sounds):
            self._add_audio_region(r["track"], a, tm.beat(at), f"{base} {k + 2:02d}"[:60])
            at += len(a) / se.SR + 0.25
        at_mark = next((i for i, u in enumerate(self._undo) if u is mark), None)
        if at_mark is not None:
            del self._undo[at_mark + 1:]                            # one step back takes them all away
        if not re.search(r"\s\d+$", r.get("name") or ""):
            r["name"] = f"{base} 01"[:60]
        self._keep()
        self.said.emit(f"{len(sounds)} variation{'' if len(sounds) == 1 else 's'} of “{base}” after it. Export for a Game › Regions writes them as files.", False)
        return len(sounds)

    # ---------------------------------------------------------------- undo
    @Slot()
    def undo(self) -> None:
        if self._p is None:                                         # no song is open
            return
        if self._undo:
            self._redo.append(copy.deepcopy(self._p))
            self._p = self._undo.pop()
            self._coalesce = None
            self._keep()

    @Slot()
    def redo(self) -> None:
        if self._p is None:                                         # no song is open
            return
        if self._redo:
            self._undo.append(copy.deepcopy(self._p))
            self._p = self._redo.pop()
            self._coalesce = None
            self._keep()

    @Slot(str)
    def editRegion(self, rid: str) -> None:
        """A sound region opened in the sound editor: what it plays (its take, if it has several), edited as a
        recording on its own, then put back (Done) as a new file in the song's folder."""
        if self._p is None:
            return
        r = self._r(rid)
        if not r or r.get("kind") != "audio":
            return
        if r.get("comp") and r.get("takes"):
            self.said.emit("Flatten its takes first (Takes › Flatten), then edit the sound.", True)
            return
        path = se.resolve(r.get("file", ""), self._folder)
        if not path or not Path(path).is_file():
            self.said.emit("That region's sound file isn't there.", True)
            return
        self.stop()
        self._editor.editRegion(rid, path, r.get("name") or Path(path).stem)

    def _region_edited(self, rid: str, path: str) -> None:
        r = self._r(rid) if self._p is not None else None
        if not r:
            return
        p = Path(path)
        rel = f"audio/{p.name}" if self._folder and p.parent == self._folder / "audio" else str(p)
        old = r.get("file")
        self._before()
        r["file"] = rel
        for tk in r.get("takes") or []:                              # the take it played is the edited one now
            if tk.get("file") == old:
                tk["file"] = rel
        for k in ("tune", "demoPeaks"):                               # found in the old sound: found again when asked
            r.pop(k, None)
        self._keep()
        self.said.emit("The region plays the edited sound now (undo puts the old one back).", False)

    def leaving(self) -> None:
        self._editor.leaving()
        self._player.stop()
        dirty = self._save_timer.isActive() or self._ver != getattr(self, "_saved_ver", self._ver)
        self._save_timer.stop()
        if dirty:
            self._write()
        self._release_lock()
        cf = getattr(self, "_crash_file", None)
        if cf is not None:
            try:
                if faulthandler.is_enabled():
                    faulthandler.disable()
            except Exception:                                  # noqa: BLE001
                pass
            try:
                cf.close()
            except OSError:
                pass
            self._crash_file = None
        for p in (getattr(self, "_open_mark", None), getattr(self, "_crash_log", None)):
            if p is not None:
                try:
                    p.unlink(missing_ok=True)                 # (closed properly: nothing to say next time)
                except OSError:
                    pass

    # ---------------------------------------------------------------- after a crash
    def _watch_crashes(self) -> None:
        global OPEN_MARK, CRASH_LOG
        said = last_time(consume=True)
        if said:
            QTimer.singleShot(1500, lambda: self.said.emit(said, True))
        runs = STATE.parent / "runs"
        self._run_id = f"{os.getpid()}-{uuid.uuid4().hex[:8]}"
        self._open_mark = runs / f"open-{self._run_id}.json"
        self._crash_log = runs / f"crash-{self._run_id}.log"
        OPEN_MARK, CRASH_LOG = self._open_mark, self._crash_log
        try:
            runs.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = os.open(str(self._crash_log), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
            self._crash_file = os.fdopen(fd, "w", encoding="utf-8")   # noqa: SIM115  (open for as long as Tempo is)
            faulthandler.enable(file=self._crash_file, all_threads=True)
        except OSError:
            self._crash_file = None
        self._marked = None
        self._mark_open()

    def _plugins_in_song(self) -> list:
        p, names = self._p or {}, []
        for t in list(p.get("tracks") or []) + [p.get("master") or {}]:
            inst = t.get("instrument") or {}
            if inst.get("id") == "plugin":
                names.append(str(inst.get("name") or inst.get("uri") or "a plugin"))
            names += [str(fx.get("name") or fx.get("uri") or "a plugin") for fx in t.get("effects") or []
                      if fx.get("kind") == "plugin" and fx.get("on", True)]
        return sorted(set(names))

    def _mark_open(self) -> None:
        """Tempo is open, with these plugins in the song (written again only when they change)."""
        if self._demo or not hasattr(self, "_marked"):         # (only once Tempo is watching for crashes)
            return
        names = self._plugins_in_song()
        if names == self._marked:
            return
        try:
            import huginn_store
            huginn_store.write_json(self._open_mark, {"pid": os.getpid(), "plugins": names}, mode=0o600)
            self._marked = names
        except OSError:
            pass

    # ---------------------------------------------------------------- the demo
    def _demo_song(self) -> None:
        self.newProject("songwriter", "Northern Lights")
        p = self._p
        p["tempo"], p["key"], p["mode"] = 96, 9, "minor"
        piano, bass, drums = p["tracks"]
        piano["volume"], bass["volume"] = -4.0, -5.0
        self._p["regions"] = []
        self._p["regions"].append({"id": "rd", "track": drums["id"], "start": 0.0, "length": 32.0, "kind": "drummer", "name": "Pop",
                                   "notes": se.drummer("pop", 0.55, 0.6, 8)})
        for k, (lp, tr, at) in enumerate((("keys-ballad", piano, 0), ("keys-ballad", piano, 16), ("bass-root", bass, 0), ("bass-walk", bass, 16))):
            r = {"id": f"rl{k}", "track": tr["id"], "start": float(at), "length": 16.0, "kind": "midi", "loop": lp, "name": "Verse" if at == 0 else "Chorus",
                 "notes": se.loop_notes(lp, 9, "minor")}
            self._p["regions"].append(r)
        pad = self._add_track("instrument", "pad", "Aurora Pad")
        pad["reverb"], pad["volume"] = 0.45, -8.0
        self._p["regions"].append({"id": "rp", "track": pad["id"], "start": 16.0, "length": 16.0, "kind": "midi", "loop": "pad-warm", "name": "Swell",
                                   "notes": se.loop_notes("pad-warm", 9, "minor")})
        lead = self._add_track("instrument", "lead", "Hook")
        lead["echo"], lead["volume"] = 0.25, -9.0
        lead["effects"].append({"kind": "delay", "params": {"time": 0.75}, "on": True})
        self._p["regions"].append({"id": "rh", "track": lead["id"], "start": 24.0, "length": 8.0, "kind": "midi", "name": "Hook",
                                   "notes": se.loop_notes("lead-hook", 9, "minor")[:12]})
        voice = self._add_track("audio", "", "Vocals")
        rng = np.random.default_rng(3)
        env = np.abs(np.sin(np.linspace(0, 40, 220))) * (0.4 + 0.6 * rng.random(220))
        takes = []
        for k in range(3):                                     # three takes, comped from the first and the last
            e2 = np.abs(np.sin(np.linspace(k, 40 + k * 3, 220))) * (0.35 + 0.65 * rng.random(220))
            takes.append({"name": f"Take {k + 1}", "file": f"/demo/vocals-{k + 1}.wav", "demoPeaks": [round(float(x), 3) for x in e2]})
        self._p["regions"].append({"id": "rv", "track": voice["id"], "start": 8.0, "length": 20.0, "kind": "audio", "file": "/demo/vocals.wav", "name": "Vocal takes",
                                   "demoPeaks": [round(float(x), 3) for x in env], "takes": takes, "take": 2, "comp": [[0.0, 8.0, 2], [8.0, 14.0, 0], [14.0, 20.0, 2]],
                                   "srcTempo": 96, "fadeIn": 0.4, "fadeOut": 1.2})
        bass["automation"] = {"volume": [[0, -12], [8, -5], [24, -5], [32, -2]]}
        # the pro bits: sections, a stack for the rhythm section, the bass ducking under the kick, a filter sweep
        p["sections"] = [{"id": "s1", "name": "Verse", "start": 0.0, "length": 16.0}, {"id": "s2", "name": "Chorus", "start": 16.0, "length": 16.0}]
        bass["effects"].append({"kind": "comp", "on": True, "params": {"key": drums["id"], "threshold": -32, "ratio": 8, "attack": 0.003, "release": 0.16, "makeup": 0}})
        lead["effects"].append({"kind": "filter", "params": {"cutoff": 600, "res": 1.4}, "on": True})
        lead["automation"] = {"fx.3.cutoff": [[24, 500], [28, 7000], [31, 2500]]}
        lead["lane"] = "fx.3.cutoff"
        lead["midiFx"] = {"arp": {"on": False, "mode": "up", "rate": 0.25, "octaves": 2, "gate": 0.8}}
        stack = {"id": "tstack", "kind": "stack", "name": "Rhythm", "instrument": {}, "volume": -1.0, "pan": 0.0, "mute": False, "solo": False, "arm": False,
                 "reverb": 0.05, "echo": 0.0, "effects": [{"kind": "eq", "params": {"low": 2}, "on": True}, {"kind": "comp", "params": {"ratio": 2, "threshold": -14}, "on": True}],
                 "automation": {}, "open": True}
        bass["output"], drums["output"] = stack["id"], stack["id"]
        tr = p["tracks"]
        tr.insert(tr.index(bass), stack)
        self._sel_track, self._sel_region = piano["id"], "rl1"
        self._pos = 17.5
        self._undo = []
