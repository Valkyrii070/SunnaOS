"""Tempo's sound editor: one recording opened on its own and worked on a selection at a time, as Audacity does it.

    the document    the sound is a list of pieces of unchanging chunks (a piece table, as Audacity keeps "blocks"): a cut
                    or a paste only rearranges pieces, an effect makes new chunks for the part it changed, and undo is
                    the list as it was. Long recordings don't sit in memory: past a budget, new chunks are written to a
                    folder in the cache and read from there as needed. Everything is 48 kHz float, one or two channels;
                    the file's own rate and format are remembered for saving.
    labels          named spots and stretches that move with the sound around them (a cut before one moves it back)
    effects         each takes the selection (or everything) and gives the new sound; long stretches go a minute at a
                    time with some sound either side so filters settle, so an hour of sound is never all in memory.
                    Clean up: voice in one go, noise (learned from a quiet part, or found by itself), a noise gate, clicks, hum,
                    clipping, rumble, esses, a waveform off its centre, long pauses, bleeps. Volume: louder or quieter,
                    peaks, loudness (LUFS), fades, a compressor, a limiter. Tone, a graphic EQ, a telephone voice. Time and pitch:
                    speed, tempo, pitch, reverse, repeat. Space: echo and reverb. Make: tone, noise, silence. A box
                    drawn on the spectrogram quietens just those frequencies there.
    checks          the whole recording listened to: loudness, peaks and clipping, background noise, hum, clicks,
                    a waveform off centre, long pauses, two sides the same; each problem with the fix it needs
    recipes         steps saved to run again, on this recording or on many files at once (batch)
"""
from __future__ import annotations

import bisect
import json
import math
import os
import shutil
import subprocess
from struct import error as struct_error
import threading
import time
import uuid
import weakref
from fractions import Fraction
from pathlib import Path

import numpy as np

import huginn_tempo_engine as se

SR = se.SR
S = 256                                   # frames a summary row covers (min, max, sum of squares and sum, for drawing)
CHUNK = SR * 30                           # new sound is kept in chunks of at most half a minute
BLOCK_S = 60                              # effects run a minute at a time on long selections
SPILL = 256 << 20                         # bytes of new sound kept in memory before chunks go to the cache folder
KINDS = ("wav", "flac", "mp3", "ogg", "m4a", "opus")
EXT = {"wav": ".wav", "flac": ".flac", "mp3": ".mp3", "ogg": ".ogg", "m4a": ".m4a", "opus": ".opus"}
WRITES_OVER = (".wav", ".wave", ".flac", ".mp3", ".ogg", ".oga", ".opus", ".m4a", ".aac")   # what Save can write back in kind
READS = (".wav", ".wave", ".flac", ".mp3", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".aif", ".aiff", ".wma", ".mka", ".webm", ".caf", ".ac3")
USES = {                                  # what the recording is for: its loudness and the highest its peaks may go
    "podcast": {"name": "Podcast", "lufs": -16.0, "peak": -1.0, "floor": -55.0},
    "video": {"name": "Video", "lufs": -14.0, "peak": -1.0, "floor": -55.0},
    "audiobook": {"name": "Audiobook", "lufs": -19.0, "peak": -3.5, "floor": -60.0},
    "broadcast": {"name": "Radio and TV", "lufs": -23.0, "peak": -1.0, "floor": -55.0},
    "music": {"name": "Music", "lufs": -14.0, "peak": -1.0, "floor": -70.0},
}


def cache_root() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "huginn" / "tempo" / "editing"


def tidy_cache() -> None:
    """Editing folders left behind by a Tempo that didn't close (a crash, the power going): gone once a day old."""
    root = cache_root()
    try:
        for d in root.iterdir():
            pid = d.name.split("-", 1)[0]
            alive = pid.isdigit() and Path(f"/proc/{pid}").exists() and int(pid) != os.getpid()
            if not alive and time.time() - d.stat().st_mtime > 86400:
                shutil.rmtree(d, ignore_errors=True)
    except OSError:
        pass


def db(x: float) -> float:
    return 20 * math.log10(max(float(x), 1e-12))


def undb(d: float) -> float:
    return 10 ** (float(d) / 20)


# ------------------------------------------------------------------------------------------------ chunks and the piece table
class Chunk:
    """Sound that never changes once made: an array in memory, or a file in the editing folder read as needed."""
    __slots__ = ("a", "_sum", "__weakref__")

    def __init__(self, a: np.ndarray):
        self.a = a
        self._sum = None

    def __len__(self) -> int:
        return len(self.a)

    def summary(self):
        """(min, max, sum of squares, sum) of every S frames, each (rows, channels): a long stretch drawn quickly."""
        if self._sum is None:
            a, n = self.a, len(self.a)
            ch = a.shape[1]
            rows = -(-n // S)
            mins, maxs = np.zeros((rows, ch), np.float32), np.zeros((rows, ch), np.float32)
            ss, sm = np.zeros((rows, ch), np.float64), np.zeros((rows, ch), np.float64)
            step = 4096
            for r in range(0, rows, step):
                part = np.asarray(a[r * S:(r + step) * S], np.float32)
                k = -(-len(part) // S)
                if len(part) < k * S:                       # the last row: padded with its own last value (no false zero)
                    part = np.concatenate([part, np.repeat(part[-1:], k * S - len(part), axis=0)])
                blk = part.reshape(k, S, ch)
                mins[r:r + k], maxs[r:r + k] = blk.min(axis=1), blk.max(axis=1)
                ss[r:r + k] = (blk.astype(np.float64) ** 2).sum(axis=1)
                sm[r:r + k] = blk.sum(axis=1, dtype=np.float64)
            if rows and n % S:                              # the padding isn't sound: take it back out of the sums
                extra = rows * S - n
                last = np.asarray(a[-1], np.float64)
                ss[-1] -= extra * last ** 2
                sm[-1] -= extra * last
            self._sum = (mins, maxs, ss, sm)
        return self._sum


class Clip:
    """The sound as it is now: (chunk, offset, frames) pieces in order. Never changed: an edit makes a new Clip."""
    __slots__ = ("pieces", "starts", "length", "channels", "spec")

    def __init__(self, pieces, channels: int):
        self.spec = {}                                       # spectrogram columns worked out already (spectrogram())
        self.pieces = tuple(p for p in pieces if p[2] > 0)
        self.channels = int(channels)
        starts, at = [], 0
        for p in self.pieces:
            starts.append(at)
            at += p[2]
        self.starts, self.length = starts, at

    def __len__(self) -> int:
        return self.length

    def read(self, a: int, b: int) -> np.ndarray:
        """Frames a to b as one array (float32, frames × channels); outside the sound reads as silence."""
        a, b = int(a), int(b)
        out = np.zeros((max(0, b - a), self.channels), np.float32)
        if b <= a:
            return out
        lo, hi = max(0, a), min(self.length, b)
        if hi <= lo:
            return out
        i = max(0, bisect.bisect_right(self.starts, lo) - 1)
        pos = lo
        while pos < hi and i < len(self.pieces):
            ch, off, n = self.pieces[i]
            s0 = self.starts[i]
            take0, take1 = pos - s0, min(n, hi - s0)
            if take1 > take0:
                out[pos - a:pos - a + take1 - take0] = ch.a[off + take0:off + take1]
                pos += take1 - take0
            i += 1
        return out

    def cut(self, a: int, b: int) -> list:
        """The pieces covering frames a to b (no sound is copied)."""
        a, b = max(0, int(a)), min(self.length, int(b))
        if b <= a:
            return []
        out = []
        i = max(0, bisect.bisect_right(self.starts, a) - 1)
        while i < len(self.pieces) and self.starts[i] < b:
            ch, off, n = self.pieces[i]
            s0 = self.starts[i]
            x0, x1 = max(a, s0), min(b, s0 + n)
            if x1 > x0:
                out.append((ch, off + x0 - s0, x1 - x0))
            i += 1
        return out

    def splice(self, a: int, b: int, pieces) -> "Clip":
        return Clip(self.cut(0, a) + list(pieces) + self.cut(b, self.length), self.channels)

    def summary(self, a: int, b: int):
        """The summary rows covering frames a to b, as one set of arrays (rows a piece shares are approximate)."""
        parts = []
        for ch, off, n in self.cut(a, b):
            mins, maxs, ss, sm = ch.summary()
            r0, r1 = off // S, max(off // S + 1, -(-(off + n) // S))
            parts.append((mins[r0:r1], maxs[r0:r1], ss[r0:r1], sm[r0:r1]))
        if not parts:
            z = np.zeros((0, self.channels), np.float32)
            return z, z, z.astype(np.float64), z.astype(np.float64)
        return tuple(np.concatenate([p[k] for p in parts]) for k in range(4))

    def blocks(self, a: int, b: int, size: int = CHUNK):
        """Frames a to b a block at a time: (start, array)."""
        for s in range(int(a), int(b), size):
            yield s, self.read(s, min(int(b), s + size))


class Store:
    """Where new chunks go: memory up to a budget, then files in this editor's own cache folder."""

    def __init__(self, folder: Path = None):
        self.folder = folder
        self.mem = 0
        self.n = 0
        self._made = False

    def chunk(self, a: np.ndarray) -> Chunk:
        """A chunk of new sound. When nothing refers to it any more (an undo step dropped, a step of Clean Up Voice
        done with), its memory is counted back, or its file in the cache folder is deleted."""
        a = np.asarray(a, np.float32)
        if a.ndim == 1:
            a = a[:, None]
        # its own copy: a chunk never changes, so it can't share memory with an array the caller may still change
        # (a recording buffer, a test's array, a view of another chunk)
        a = np.array(a, np.float32, order="C", copy=True)
        if self.folder is not None and self.mem + a.nbytes > SPILL and a.nbytes > (1 << 20):
            try:
                if not self._made:
                    self.folder.mkdir(parents=True, exist_ok=True)
                    self._made = True
                self.n += 1
                path = self.folder / f"{self.n}.f32"
                a.tofile(path)
                c = Chunk(np.memmap(path, np.float32, "r", shape=a.shape))
                weakref.finalize(c, _unlink, str(path))
                return c
            except OSError:
                pass                                         # no room on the disk: keep it in memory after all
        self.mem += a.nbytes
        a.setflags(write=False)
        c = Chunk(a)
        weakref.finalize(c, self._freed, a.nbytes)
        return c

    def _freed(self, nbytes: int) -> None:
        self.mem = max(0, self.mem - nbytes)

    def pieces(self, a: np.ndarray) -> list:
        a = np.asarray(a, np.float32)
        if a.ndim == 1:
            a = a[:, None]
        return [(c, 0, len(c)) for c in (self.chunk(a[s:s + CHUNK]) for s in range(0, len(a), CHUNK))]

    def close(self) -> None:
        if self.folder is not None:
            shutil.rmtree(self.folder, ignore_errors=True)
            self._made = False


def _unlink(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


def new_store() -> Store:
    tidy_cache()
    return Store(cache_root() / f"{os.getpid()}-{uuid.uuid4().hex[:8]}")


# ------------------------------------------------------------------------------------------------ files
def probe(path: str) -> dict:
    """What a sound file is: {rate, channels, codec, bits, seconds, kind} ({} if ffprobe can't read it)."""
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                              "stream=codec_name,sample_rate,channels,bits_per_raw_sample,bits_per_sample,sample_fmt:format=duration,format_name",
                              "-of", "json", "--", path], capture_output=True, text=True, timeout=60)
        data = json.loads(out.stdout or "{}")
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}
    st = (data.get("streams") or [{}])[0]
    if not st.get("codec_name"):
        return {}
    bits = int(st.get("bits_per_raw_sample") or st.get("bits_per_sample") or 0)
    if not bits:
        bits = {"s16": 16, "s16p": 16, "s32": 32, "s32p": 32, "flt": 32, "fltp": 32}.get(st.get("sample_fmt", ""), 16)
    suffix = Path(path).suffix.lower()
    kind = {".wav": "wav", ".wave": "wav", ".flac": "flac", ".mp3": "mp3", ".ogg": "ogg", ".oga": "ogg", ".opus": "opus",
            ".m4a": "m4a", ".aac": "m4a"}.get(suffix, "wav")
    try:
        seconds = float((data.get("format") or {}).get("duration") or 0)
    except ValueError:
        seconds = 0.0
    return {"rate": int(st.get("sample_rate") or SR), "channels": int(st.get("channels") or 2), "codec": st["codec_name"],
            "bits": 24 if bits > 16 and kind in ("wav", "flac") and st.get("sample_fmt") not in ("flt", "fltp") else min(bits, 16) if bits else 16,
            "float": st.get("sample_fmt") in ("flt", "fltp") and kind == "wav", "seconds": seconds, "kind": kind}


def read_pieces(path: str, store: Store, info: dict = None, progress=None, cancel=None) -> tuple:
    """A sound file as pieces at 48 kHz: (pieces, channels, info). Raises ValueError if it can't be read."""
    if not os.path.isfile(path):
        raise ValueError("it isn't there any more")
    info = info or probe(path)
    if not info:
        if Path(path).suffix.lower() in (".wav", ".wave") and not shutil.which("ffprobe"):   # no ffmpeg: Tempo reads WAV itself
            try:
                a = se.read_wav(path)
            except (OSError, ValueError, struct_error) as err:
                raise ValueError("it isn't a sound Tempo can read") from err
            ch = 1 if np.array_equal(a[:, 0], a[:, 1]) else 2
            a = a[:, :ch]
            return store.pieces(a), ch, {"rate": SR, "channels": ch, "codec": "pcm", "bits": 24, "seconds": len(a) / SR, "kind": "wav"}
        raise ValueError("it isn't a sound Tempo can read")
    ch = 1 if info["channels"] == 1 else 2
    try:
        proc = subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", "-i", path, "-map", "0:a:0", "-f", "f32le", "-ac", str(ch), "-ar", str(SR), "-"],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except OSError as err:
        raise ValueError(f"it couldn't be read ({err})") from err
    pieces, got = [], 0
    want = max(1.0, info.get("seconds", 0) * SR)
    size = CHUNK * ch * 4
    try:
        while True:
            if cancel is not None and cancel():
                proc.kill()
                raise ValueError("cancelled")
            raw = proc.stdout.read(size)
            if not raw:
                break
            while len(raw) % (4 * ch) and len(raw) < size:          # a short read: keep reading up to whole frames
                more = proc.stdout.read(size - len(raw))
                if not more:
                    break
                raw += more
            a = np.frombuffer(raw[:len(raw) // (4 * ch) * (4 * ch)], np.float32).reshape(-1, ch)
            if len(a):
                c = store.chunk(a)
                pieces.append((c, 0, len(c)))
                got += len(a)
                if progress:
                    progress(min(0.99, got / want))
    finally:
        proc.stdout.close()
        proc.wait()
    if not pieces:
        raise ValueError("there's no sound in it")
    return pieces, ch, info


def _codec_args(kind: str, bits: int, rate: int) -> list:
    if kind == "wav":
        return ["-c:a", {16: "pcm_s16le", 24: "pcm_s24le", 32: "pcm_f32le"}.get(bits, "pcm_s24le")]
    if kind == "flac":
        return ["-c:a", "flac", "-sample_fmt", "s16" if bits <= 16 else "s32"] + (["-bits_per_raw_sample", "24"] if bits > 16 else [])
    if kind == "mp3":
        return ["-c:a", "libmp3lame", "-q:a", "1"]
    if kind == "ogg":
        return ["-c:a", "libvorbis", "-q:a", "7"]
    if kind == "m4a":
        return ["-c:a", "aac", "-b:a", "256k"]
    if kind == "opus":
        return ["-c:a", "libopus", "-b:a", "160k"]
    raise ValueError(f"Tempo can't write {kind} files")


def write_clip(target: str, clip: Clip, kind: str = "wav", rate: int = SR, bits: int = 24, channels: int = 0,
               a: int = 0, b: int = None, progress=None, *, preserve_samples: bool = False) -> None:
    """Frames a to b of a clip saved as a file (written beside it under a hidden name, then put in place, so a file
    being replaced is never half written)."""
    b = clip.length if b is None else min(int(b), clip.length)
    a = max(0, int(a))
    channels = channels or clip.channels
    rate = SR if kind == "opus" else int(rate or SR)
    target = Path(target)
    tmp = target.with_name(f".{target.stem}.saving-{uuid.uuid4().hex[:6]}{target.suffix or EXT.get(kind, '.wav')}")

    def shaped(x):
        if channels == 1 and x.shape[1] == 2:
            return x.mean(axis=1, keepdims=True)
        if channels == 2 and x.shape[1] == 1:
            return np.repeat(x, 2, axis=1)
        return x
    try:
        if shutil.which("ffmpeg"):
            cmd = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "f32le", "-ar", str(SR), "-ac", str(channels), "-i", "-"]
            if rate != SR:
                cmd += ["-ar", str(rate)]
            cmd += _codec_args(kind, bits, rate)
            if preserve_samples:
                cmd += ["-rf64", "auto"]
            cmd += [str(tmp)]
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                for s, x in clip.blocks(a, b):
                    samples = shaped(x)
                    if not preserve_samples:
                        samples = np.clip(samples, -1, 1)
                    proc.stdin.write(np.ascontiguousarray(samples, dtype="<f4").tobytes())
                    if progress:
                        progress((s - a) / max(1, b - a))
                proc.stdin.close()
            except BrokenPipeError:
                pass
            err = proc.stderr.read().decode(errors="replace").strip()
            if proc.wait() != 0:
                raise OSError(err.splitlines()[-1] if err else "ffmpeg couldn't write it")
        elif kind == "wav":
            _write_wav(tmp, clip, a, b, channels, shaped, floating=preserve_samples)
        else:
            raise OSError("saving that kind of file needs ffmpeg")
        if not tmp.is_file() or tmp.stat().st_size == 0:
            raise OSError("export wrote an empty file")
        import huginn_store
        sfd = os.open(str(tmp), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            os.fsync(sfd)
        finally:
            os.close(sfd)
        os.replace(tmp, target)
        huginn_store._fsync_dir(target.parent)
    finally:
        if tmp.exists():
            tmp.unlink()


def _write_wav(path: Path, clip: Clip, a: int, b: int, channels: int, shaped, *, floating: bool = False) -> None:
    import struct
    n = b - a
    align = channels * (4 if floating else 3)
    size = n * align
    if size > 0xffffffff - 36:
        raise OSError("this recording is too large for the built-in WAV writer")
    with open(path, "wb") as fh:
        fh.write(b"RIFF" + struct.pack("<I", 36 + size) + b"WAVE")
        fh.write(b"fmt " + struct.pack("<IHHIIHH", 16, 3 if floating else 1, channels, SR, SR * align, align, 32 if floating else 24))
        fh.write(b"data" + struct.pack("<I", size))
        for _s, x in clip.blocks(a, b):
            if floating:
                fh.write(np.ascontiguousarray(shaped(x), dtype="<f4").tobytes())
                continue
            v = (np.clip(shaped(x), -1, 1) * 8388607).astype(np.int32).reshape(-1)
            out = np.empty((v.size, 3), np.uint8)
            out[:, 0], out[:, 1], out[:, 2] = v & 0xFF, (v >> 8) & 0xFF, (v >> 16) & 0xFF
            fh.write(out.tobytes())
        fh.flush()
        os.fsync(fh.fileno())


# ------------------------------------------------------------------------------------------------ measuring
def _kweighted(x: np.ndarray, zi=None):
    from scipy.signal import lfilter
    if zi is None:
        zi = [np.zeros((2, x.shape[1])), np.zeros((2, x.shape[1]))]
    y, z0 = lfilter(*se.K_SHELF, x.astype(np.float64), axis=0, zi=zi[0])
    y, z1 = lfilter(*se.K_HP, y, axis=0, zi=zi[1])
    return y, [z0, z1]


def loudness_of(clip: Clip, a: int = 0, b: int = None) -> float:
    """Integrated loudness of frames a to b in LUFS (ITU-R BS.1770), a block at a time: an hour is never in memory."""
    b = clip.length if b is None else min(int(b), clip.length)
    hop = SR // 10
    zi, bins, carry = None, [], np.zeros((0, clip.channels))
    for _s, x in clip.blocks(a, b, SR * 20):
        y, zi = _kweighted(x, zi)
        y = np.concatenate([carry, y ** 2])
        k = len(y) // hop
        bins.append(y[:k * hop].reshape(k, hop, -1).sum(axis=1).sum(axis=1))
        carry = y[k * hop:]
    e = np.concatenate(bins) if bins else np.zeros(0)
    if len(e) < 4:
        return -70.0
    z = (e[:-3] + e[1:-2] + e[2:-1] + e[3:]) / (4 * hop)           # 400 ms blocks, a quarter apart
    lk = -0.691 + 10 * np.log10(np.maximum(z, 1e-12))
    z = z[lk > -70]
    if not len(z):
        return -70.0
    rel = -0.691 + 10 * np.log10(z.mean()) - 10
    z = z[(-0.691 + 10 * np.log10(np.maximum(z, 1e-12))) > rel]
    return float(-0.691 + 10 * np.log10(z.mean())) if len(z) else -70.0


def loudness_array(x: np.ndarray) -> float:
    return loudness_of(Clip([(Chunk(np.asarray(x, np.float32)), 0, len(x))], x.shape[1])) if len(x) else -70.0


def true_peak(x: np.ndarray) -> float:
    """The highest the sound goes between its samples (four times oversampled), as a level 0..∞."""
    if not len(x):
        return 0.0
    from scipy.signal import resample_poly
    peak = float(np.abs(x).max())
    for s in range(0, len(x), SR * 10):
        part = x[max(0, s - 32):s + SR * 10 + 32]
        peak = max(peak, float(np.abs(resample_poly(part, 4, 1, axis=0)).max()))
    return peak


def peak_of(clip: Clip, a: int = 0, b: int = None) -> np.ndarray:
    """The highest sample of each channel, from the summaries."""
    mins, maxs, _ss, _sm = clip.summary(a, clip.length if b is None else b)
    if not len(mins):
        return np.zeros(clip.channels)
    return np.maximum(np.abs(mins).max(axis=0), np.abs(maxs).max(axis=0))


def true_peak_of(clip: Clip, a: int = 0, b: int = None) -> float:
    """The true peak of frames a to b: oversampled only around the loudest places (found from the summaries)."""
    b = clip.length if b is None else min(int(b), clip.length)
    mins, maxs, _ss, _sm = clip.summary(a, b)
    if not len(mins):
        return 0.0
    row = np.maximum(np.abs(mins), np.abs(maxs)).max(axis=1)
    top = float(row.max())
    near = np.flatnonzero(row >= top * 0.89)[:400]
    best = top
    for r in near:
        s = a + int(r) * S
        best = max(best, true_peak(clip.read(max(a, s - S), min(b, s + 2 * S))))
    return best


def levels(clip: Clip, a: int = 0, b: int = None, rows: int = 8) -> np.ndarray:
    """Level in dB of each `rows` summary rows (8 rows ≈ 43 ms), both channels together."""
    _mins, _maxs, ss, _sm = clip.summary(a, clip.length if b is None else b)
    if not len(ss):
        return np.zeros(0)
    e = ss.sum(axis=1)
    k = len(e) // rows
    if k == 0:
        return np.array([10 * math.log10(max(e.sum() / (len(e) * S * clip.channels), 1e-12))])
    e = e[:k * rows].reshape(k, rows).sum(axis=1) / (rows * S * clip.channels)
    return 10 * np.log10(np.maximum(e, 1e-12))


def noise_floor(clip: Clip, a: int = 0, b: int = None) -> float:
    """The level of the background in dB: the quiet stretches that hold steady (room noise, hiss), not the quiet ends
    of sounds rising and falling. −120 when there's no steady background to measure (digital silence between
    sounds, or one steady sound all through)."""
    lv = levels(clip, a, b, 8)                                  # about 43 ms a value
    if len(lv) < 5:
        return -120.0
    live = lv > -100
    if live.mean() < 0.05:
        return -120.0
    d = np.abs(np.diff(lv))
    steady = np.zeros(len(lv), bool)
    steady[1:-1] = (d[:-1] < 3.0) & (d[1:] < 3.0)
    quiet = lv[steady & live]
    if len(quiet) < max(3, 0.02 * live.sum()):
        return -120.0
    floor = float(np.percentile(quiet, 10))
    top = float(np.percentile(lv[live], 90))
    return floor if floor < top - 12.0 else -120.0


def spectrum(x: np.ndarray, points: int = 160) -> list:
    """Average level by frequency, on a log scale from 20 Hz: [[Hz, dB], …]."""
    from scipy.signal import welch
    if len(x) < 64:
        return []
    m = x.mean(axis=1) if x.ndim == 2 else x
    f, p = welch(m, SR, nperseg=min(8192, 1 << int(math.log2(len(m)))), scaling="spectrum")
    want = np.geomspace(20, SR / 2 * 0.98, points)
    v = np.interp(want, f, 10 * np.log10(np.maximum(p * 2, 1e-14)))
    return [[round(float(a), 1), round(float(b), 1)] for a, b in zip(want, v)]


def sample_windows(clip: Clip, seconds: float = 10.0, count: int = 6) -> np.ndarray:
    """A few stretches spread through a long recording, joined (the whole thing when it's short)."""
    n = int(seconds * SR)
    if clip.length <= n * count:
        return clip.read(0, clip.length)
    starts = np.linspace(0, clip.length - n, count).astype(int)
    return np.concatenate([clip.read(s, s + n) for s in starts])


def find_hum(x: np.ndarray) -> tuple:
    """(50 or 60, how far it stands out in dB), or (0, 0) when there's no mains hum to speak of."""
    from scipy.signal import welch
    if len(x) < SR:
        return 0, 0.0
    m = x.mean(axis=1) if x.ndim == 2 else x
    f, p = welch(m, SR, nperseg=1 << 15, scaling="spectrum")
    d = 10 * np.log10(np.maximum(p * 2, 1e-20))          # a steady tone reads as its own level here (dBFS)
    rms = 10 * math.log10(max(float(np.mean(m.astype(np.float64) ** 2)), 1e-20))
    best = (0, 0.0)
    for base in (50, 60):
        score, loudest = [], -200.0
        for h in range(1, 6):
            fc = base * h
            near = (f > fc - 2) & (f < fc + 2)
            # hum is a needle: right beside it (3 to 12 Hz off) it's gone. A voice's harmonic landing on the same
            # frequency wanders with its pitch, so its sides stay up
            around = ((f > fc - 12) & (f < fc - 3)) | ((f > fc + 3) & (f < fc + 12))
            if near.any() and around.any():
                score.append(d[near].max() - np.median(d[around]))
                loudest = max(loudest, float(d[near].max()))
        s = float(np.mean(sorted(score)[-3:])) if score else 0.0         # the three clearest harmonics
        # and loud enough to hear: what's left after hum has been taken out stands out against a recording whose
        # noise has been lowered too, but far too quietly to matter
        if s > best[1] and loudest > max(-80.0, rms - 50.0):
            best = (base, s)
    return best if best[1] >= 8.0 else (0, 0.0)


# ------------------------------------------------------------------------------------------------ spectra in pieces
NFFT, HOP = 2048, 512
WIN = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(NFFT) / NFFT)).astype(np.float32)     # periodic Hann: sums are flat


def stft(x: np.ndarray) -> np.ndarray:
    """One channel's spectra, a frame every HOP frames (padded so every sample is covered evenly)."""
    xp = np.pad(np.asarray(x, np.float32), (NFFT, NFFT))
    m = 1 + (len(xp) - NFFT) // HOP
    idx = np.arange(NFFT)[None, :] + HOP * np.arange(m)[:, None]
    return np.fft.rfft(xp[idx] * WIN, axis=1)


def istft(X: np.ndarray, n: int) -> np.ndarray:
    frames = np.fft.irfft(X, n=NFFT, axis=1).astype(np.float32) * WIN
    out = np.zeros(len(frames) * HOP + NFFT, np.float32)
    for r in range(NFFT // HOP):                            # frames NFFT apart don't overlap: added as one strip each
        sel = frames[r::NFFT // HOP]
        if len(sel):
            strip = sel.reshape(-1)
            out[r * HOP:r * HOP + len(strip)] += strip
    out /= 1.5                                              # Hann² at a quarter hop adds up to 1.5
    return out[NFFT:NFFT + n]


def noise_profile(x: np.ndarray, quiet: bool = True) -> np.ndarray:
    """The noise's power at each frequency, per channel (channels × bins, in dB). With `quiet`, from the quietest
    tenth of the frames only (the pauses between words), so it can be found in a recording that isn't only noise."""
    out = []
    for c in range(x.shape[1]):
        X = stft(x[:, c])
        p = (np.abs(X) ** 2)[2:-2] if len(X) > 8 else np.abs(X) ** 2
        if quiet and len(p) > 20:
            e = p.sum(axis=1)
            live = e > 1e-14 * NFFT                          # digital silence isn't noise
            if live.sum() > 10:
                p = p[live]
                e = e[live]
            p = p[e <= np.percentile(e, 10)]
        out.append(10 * np.log10(np.maximum(p.mean(axis=0), 1e-20)))
    return np.array(out)


# ------------------------------------------------------------------------------------------------ the effects
class Ctx:
    """What an effect is told besides its sound: where that sound sits in the selection, what was measured
    beforehand, and where to say what it did."""

    def __init__(self, total: int = 0, progress=None, cancel=None):
        self.total = total                    # frames in the selection
        self.at = 0                           # where x[0] is, counted from the selection's start (negative in the margin)
        self.found = {}                       # measured before the effect ran (a noise profile, the hum's frequency)
        self.said = []
        self.progress = progress or (lambda f: None)
        self.cancelled = cancel or (lambda: False)
        self.mapper = None                    # for effects that change the length: old offset → new offset

    def say(self, text: str) -> None:
        if text and text not in self.said:
            self.said.append(text)


def _sos_run(sos, x):
    from scipy.signal import sosfilt
    return sosfilt(sos, x, axis=0).astype(np.float32)


def fx_gain(x, ctx, db=3.0):
    return x * np.float32(undb(db))


def fx_normalize(x, ctx, peak=-1.0, dc=True, each=False):
    p = ctx.found.get("peaks")
    mean = ctx.found.get("means") if dc else None
    y = x - mean.astype(np.float32) if mean is not None else x
    if p is None:
        return y
    top = p if each else np.full_like(p, p.max())
    g = np.where(top > 1e-6, undb(peak) / np.maximum(top, 1e-6), 1.0).astype(np.float32)
    return y * g[None, :]


def _prep_normalize(doc, a, b, p, ctx):
    peaks = peak_of(doc.clip, a, b).astype(np.float64)
    if p.get("dc", True):
        _mins, _maxs, _ss, sm = doc.clip.summary(a, b)
        means = sm.sum(axis=0) / max(1, b - a)
        ctx.found["means"] = means
        peaks = np.maximum(peaks - np.abs(means), 1e-9)
    ctx.found["peaks"] = peaks
    if peaks.max() < 1e-6:
        ctx.say("It's silent: there's nothing to raise.")
    else:
        ctx.say(f"Peaks set to {p.get('peak', -1):.1f} dB ({db(undb(p.get('peak', -1)) / peaks.max()):+.1f} dB).")
    return p


def limiter(x: np.ndarray, ceiling: float = -1.0, release: float = 0.08, look: float = 0.005) -> np.ndarray:
    """Peaks held under `ceiling` dB (true peaks, four times oversampled): the gain comes down just before a peak
    (looking ahead) and goes back up over `release` seconds."""
    from scipy.ndimage import maximum_filter1d, uniform_filter1d
    from scipy.signal import resample_poly
    if not len(x):
        return x
    c = undb(ceiling)
    env = np.abs(x).max(axis=1).astype(np.float64)
    if len(x) > 8:                                          # between the samples too
        over = np.abs(resample_poly(x, 4, 1, axis=0)).max(axis=1)
        env = np.maximum(env, over[:len(env) * 4].reshape(-1, 4).max(axis=1)[:len(env)] if len(over) >= len(env) * 4 else env)
    if env.max() <= c:
        return x
    L = max(2, int(look * SR))
    att = np.maximum(0.0, 1.0 - c / np.maximum(env, 1e-9))
    att = maximum_filter1d(att, size=L, origin=-(L // 2))   # each frame takes the most needed in the L after it
    lr = -1.0 / max(1.0, release * SR)                       # release: the attenuation falls away no faster than this
    k = np.arange(len(att), dtype=np.float64)
    with np.errstate(divide="ignore"):
        la = np.log(np.maximum(att, 1e-12))
    att = np.exp(np.maximum.accumulate(la - k * lr) + k * lr)
    att = np.where(att < 1e-9, 0.0, att)
    att = uniform_filter1d(att, size=L, origin=(L - 1) // 2, mode="nearest")   # an average of the L before: smooth, and full at the peak
    y = x * (1.0 - att)[:, None].astype(np.float32)
    return np.clip(y, -c, c)


def fx_limit(x, ctx, ceiling=-1.0, release=80.0):
    return limiter(x, ceiling, release / 1000.0)


def fx_loudness(x, ctx, target=-16.0, ceiling=-1.0):
    g = ctx.found.get("gain", 0.0)
    return limiter(x * np.float32(undb(g)), ceiling)


def _prep_loudness(doc, a, b, p, ctx):
    if b - a < SR // 2:
        ctx.say("Loudness needs at least half a second of sound.")
        ctx.found["gain"] = 0.0
        return p
    now = loudness_of(doc.clip, a, b)
    if now <= -69:
        ctx.say("It's silent: there's nothing to make louder.")
        ctx.found["gain"] = 0.0
        return p
    ctx.found["gain"] = max(-40.0, min(40.0, float(p.get("target", -16)) - now))
    ctx.found["before"] = now
    return p


def _fade_curve(t: np.ndarray, shape: str) -> np.ndarray:
    t = np.clip(t, 0, 1)
    if shape == "straight":
        return t
    if shape == "gentle":
        return np.sin(t * np.pi / 2)
    return 0.5 - 0.5 * np.cos(t * np.pi)


def fx_fadein(x, ctx, shape="smooth"):
    t = (ctx.at + np.arange(len(x))) / max(1, ctx.total)
    return x * _fade_curve(t, shape).astype(np.float32)[:, None]


def fx_fadeout(x, ctx, shape="smooth"):
    t = 1 - (ctx.at + np.arange(len(x))) / max(1, ctx.total)
    return x * _fade_curve(t, shape).astype(np.float32)[:, None]


def fx_compress(x, ctx, threshold=-20.0, ratio=3.0, attack=10.0, release=150.0, makeup=0.0):
    c = se.Compressor({"threshold": threshold, "ratio": ratio, "attack": attack / 1000.0, "release": release / 1000.0, "makeup": makeup})
    return c.run(x.astype(np.float32))


def fx_tone(x, ctx, lowcut=0.0, bass=0.0, mid=0.0, midf=1000.0, treble=0.0, highcut=0.0):
    from scipy.signal import butter, lfilter
    y = x.astype(np.float64)
    if lowcut >= 20:
        y = _sos_run(butter(2, lowcut, "highpass", fs=SR, output="sos"), y)
    for kind, f, q, g in (("lowshelf", 120.0, 0.7, bass), ("peak", midf, 0.9, mid), ("highshelf", 6000.0, 0.7, treble)):
        if abs(g) >= 0.05:
            bb, aa = se.biquad(kind, f, q, g)
            y = lfilter(bb, aa, y, axis=0)
    if 1000 <= highcut * 1000 < SR / 2:
        y = _sos_run(butter(2, highcut * 1000, "lowpass", fs=SR, output="sos"), y)
    return np.asarray(y, np.float32)


GEQ_HZ = tuple(1000.0 * 2.0 ** k for k in range(-5, 5))     # ten octaves: 31.25 Hz … 16 kHz
GEQ_KEYS = ("g31", "g63", "g125", "g250", "g500", "g1k", "g2k", "g4k", "g8k", "g16k")
GEQ_NAMES = ("31 Hz", "63 Hz", "125 Hz", "250 Hz", "500 Hz", "1 kHz", "2 kHz", "4 kHz", "8 kHz", "16 kHz")
GEQ_Q = math.sqrt(2)                                          # an octave wide, so neighbours meet about halfway
GEQ_PRESETS = (                                               # (id, name, dB at each band, lowest first)
    ("flat", "Flat", (0, 0, 0, 0, 0, 0, 0, 0, 0, 0)),
    ("bass", "Bass Boost", (6, 6, 5, 3, 1, 0, 0, 0, 0, 0)),
    ("treble", "Treble Boost", (0, 0, 0, 0, 0, 1, 2, 4, 6, 6)),
    ("voice", "Voice", (-12, -9, -4, -1, 0, 1, 3, 4, 2, 0)),
    ("phone", "Telephone", (-12, -12, -12, -6, 0, 3, 3, 0, -12, -12)),
    ("loudness", "Loudness", (6, 5, 3, 0, -1, 0, 0, 2, 4, 3)),
    ("lessbass", "Less Bass", (-8, -7, -5, -3, -1, 0, 0, 0, 0, 0)),
    ("lesstreble", "Less Treble", (0, 0, 0, 0, 0, 0, -1, -3, -6, -8)),
)


def _peak_db(f: float, g: float, at: np.ndarray, sr: int) -> np.ndarray:
    """What one RBJ peaking filter does (dB) at the frequencies `at`."""
    bb, aa = se.biquad("peak", f, GEQ_Q, g, sr)
    z = np.exp(-1j * 2 * np.pi * np.asarray(at, np.float64) / sr)
    h = (bb[0] + bb[1] * z + bb[2] * z * z) / (aa[0] + aa[1] * z + aa[2] * z * z)
    return 20 * np.log10(np.maximum(np.abs(h), 1e-12))


def geq_design(gains, sr: int = SR) -> np.ndarray:
    """The Graphic EQ's filters (second-order sections) for ten band settings in dB. Neighbouring bands overlap, so
    each filter's own gain is worked out (a few rounds of correction) for the whole chain to land on the setting at
    every band's centre. All flat: no filters at all."""
    hz = [f for f in GEQ_HZ if f < sr * 0.45]                 # (at 32 kHz and below the top band has no room)
    want = np.zeros(len(hz))
    given = [float(g) for g in gains][:len(hz)]
    want[:len(given)] = given
    if not np.any(np.abs(want) >= 0.01):
        return np.zeros((0, 6))
    jac = np.stack([_peak_db(f, 1.0, hz, sr) for f in hz], axis=1)   # each band's reach into the others, per dB
    g = want.copy()
    for _ in range(20):
        err = want - sum(_peak_db(f, gk, hz, sr) for f, gk in zip(hz, g))
        if np.abs(err).max() < 0.005:
            break
        g = np.clip(g + np.linalg.solve(jac, err), -30.0, 30.0)
    sos = []
    for f, gk in zip(hz, g):
        if abs(gk) >= 1e-4:
            bb, aa = se.biquad("peak", f, GEQ_Q, float(gk), sr)
            sos.append(list(bb) + list(aa))
    return np.array(sos, np.float64).reshape(-1, 6)


def geq_run(x: np.ndarray, gains, out_db: float = 0.0, sr: int = SR) -> np.ndarray:
    """The ten bands one after another, worked in 64-bit float; all flat at 0 dB gives the sound back untouched."""
    sos = geq_design(gains, sr)
    if not len(sos) and abs(out_db) < 1e-9:
        return x
    y = _sos_run(sos, x.astype(np.float64)) if len(sos) else np.asarray(x, np.float32)
    return y * np.float32(undb(out_db)) if abs(out_db) >= 1e-9 else y


def fx_geq(x, ctx, gain=0.0, fit=True, **bands):
    y = geq_run(x, [bands.get(k, 0.0) for k in GEQ_KEYS], gain)
    lower = ctx.found.get("fit", 1.0) if fit else 1.0
    return y * np.float32(lower) if lower < 1.0 else y


def _prep_geq(doc, a, b, p, ctx):
    """With "Lower the volume so it doesn't clip": the result measured first (a minute at a time, as it will be made),
    and if any peak would go over 0 dB, all of it lowered so the highest sits at −1 dB."""
    if not p.get("fit", True):
        return p
    gains = [p.get(k, 0.0) for k in GEQ_KEYS]
    margin = int(FX["geq"]["margin"] * SR)
    top = 0.0
    for s in range(a, b, BLOCK_S * SR):
        if ctx.cancelled():
            raise InterruptedError
        e = min(b, s + BLOCK_S * SR)
        m0, m1 = max(0, s - margin), min(doc.length, e + margin)
        y = geq_run(doc.clip.read(m0, m1), gains, p.get("gain", 0.0))[s - m0:s - m0 + (e - s)]
        if len(y):
            top = max(top, float(np.abs(y).max()))
    if top > 1.0:
        ctx.found["fit"] = undb(-1.0) / top
        ctx.say(f"Lowered by {db(top / undb(-1.0)):.1f} dB so it doesn't clip.")
    return p


def fx_phone(x, ctx, amount=100.0):
    from scipy.signal import butter
    band = _sos_run(butter(4, [300, 3400], "bandpass", fs=SR, output="sos"), x.astype(np.float64))
    band = np.tanh(band * 2.2) / math.tanh(2.2)
    m = amount / 100.0
    return (x * (1 - m) + band * m * 1.4).astype(np.float32)


def fx_dc(x, ctx):
    from scipy.signal import butter
    return _sos_run(butter(1, 8, "highpass", fs=SR, output="sos"), x)


def fx_rumble(x, ctx, below=80.0):
    from scipy.signal import butter
    return _sos_run(butter(4, max(20.0, below), "highpass", fs=SR, output="sos"), x)


def fx_hum(x, ctx, mains="auto", harmonics=8):
    from scipy.signal import iirnotch, sosfiltfilt, tf2sos
    base = int(ctx.found.get("hum", 0)) if mains == "auto" else int(mains)
    if not base:
        return x
    y = x.astype(np.float64)
    sos = []
    for h in range(1, int(harmonics) + 1):
        f = base * h
        if f >= SR / 2 - 100:
            break
        b, a = iirnotch(f, f / 2.5, SR)                     # 2.5 Hz wide at every harmonic
        sos.append(tf2sos(b, a))
    if sos:
        y = sosfiltfilt(np.vstack(sos), y, axis=0)
    return y.astype(np.float32)


def _prep_hum(doc, a, b, p, ctx):
    if p.get("mains", "auto") == "auto":
        base, level = find_hum(sample_windows(Clip(doc.clip.cut(a, b), doc.clip.channels)))
        ctx.found["hum"] = base
        ctx.say(f"Took out {base} Hz hum." if base else "There's no hum in it to take out.")
    else:
        ctx.say(f"Took out {int(p['mains'])} Hz hum.")
    return p


def fx_gate(x, ctx, threshold=-40.0, amount=24.0, attack=10.0, hold=50.0, release=100.0):
    """Noise Gate, as Audacity's: wherever the sound's level stays under `threshold` dB (either side) it's turned
    down by `amount` dB. The gate opens fully `attack` ms before a sound starts (it looks ahead), stays open `hold`
    ms after it ends, then closes over `release` ms; above the threshold nothing is changed."""
    from scipy.ndimage import maximum_filter1d, uniform_filter1d
    if not len(x):
        return x
    ms = uniform_filter1d(np.square(x, dtype=np.float64), size=max(1, int(0.01 * SR)), axis=0)   # the level over 10 ms, as
    o = (ms.max(axis=1) >= undb(threshold) ** 2).astype(np.float64)            # Shorten Pauses measures it; 1: open
    h = int(hold / 1000.0 * SR)
    if h > 0 and o.any():
        o = maximum_filter1d(o, size=h + 1, origin=h // 2)                      # each frame open if one up to `h` before it was
    k = np.arange(len(o), dtype=np.float64)
    r = 1.0 / max(1.0, release / 1000.0 * SR)                                   # closing: no faster than this a frame
    t = 1.0 / max(1.0, attack / 1000.0 * SR)                                    # opening, ahead of the sound
    after = np.maximum.accumulate(o + k * r) - k * r
    before = (np.maximum.accumulate(o[::-1] + k * t) - k * t)[::-1]
    opened = np.clip(np.maximum(after, before), 0.0, 1.0)
    g = 10 ** (-float(amount) * (1.0 - opened) / 20.0)
    return (x * g[:, None]).astype(np.float32)


def fx_noise(x, ctx, amount=12.0, sensitivity=50.0, smoothing=50.0, profile="auto"):
    from scipy.ndimage import maximum_filter1d, uniform_filter1d
    prof = ctx.found.get("profile")
    if prof is None:
        return x
    sens = 4.0 + 10.0 * sensitivity / 100.0
    fb = 1 + 2 * int(round(1 + 4 * smoothing / 100.0))     # bins averaged across
    out = np.empty_like(x)
    for c in range(x.shape[1]):
        X = stft(x[:, c])
        P = 10 * np.log10(np.maximum(np.abs(X) ** 2, 1e-20))
        N = prof[min(c, len(prof) - 1)]
        att = np.where(P < N[None, :] + sens, -float(amount), 0.0)
        att = maximum_filter1d(att, size=5, axis=0)         # a sound keeps its frequencies open a moment either side
        att = uniform_filter1d(att, size=fb, axis=1)
        att = uniform_filter1d(att, size=3, axis=0)
        out[:, c] = istft(X * (10 ** (att / 20)), len(x))
    return out


def _prep_noise(doc, a, b, p, ctx):
    prof = doc.noise if (p.get("profile") == "learned" and doc.noise is not None) else None
    if prof is None:
        prof = noise_profile(sample_windows(Clip(doc.clip.cut(a, b), doc.clip.channels), 15.0, 6))
        ctx.say(f"Lowered the noise by {p.get('amount', 12):.0f} dB (found in the quietest parts).")
    else:
        ctx.say(f"Lowered the noise by {p.get('amount', 12):.0f} dB (as learned).")
    if prof.shape[0] != doc.clip.channels:
        prof = np.repeat(prof[:1], doc.clip.channels, axis=0)
    ctx.found["profile"] = prof
    return p


def _acorr(x: np.ndarray, p: int) -> np.ndarray:
    n = len(x)
    if n <= p:
        return np.zeros(p + 1)
    f = np.fft.rfft(x, 1 << int(math.ceil(math.log2(2 * n))))
    return np.fft.irfft(f * np.conj(f))[:p + 1]


def _ar(r: np.ndarray, p: int) -> np.ndarray:
    from scipy.linalg import solve_toeplitz
    r = r.copy()
    r[0] *= 1.0001                                          # a little white noise keeps it solvable
    if r[0] <= 1e-15:
        return np.zeros(p)
    try:
        return solve_toeplitz(r[:p], r[1:p + 1])
    except (np.linalg.LinAlgError, ValueError):
        return np.zeros(p)


def find_clicks(x: np.ndarray, sensitivity: float = 5.0, longest: float = 3.0, order: int = 20) -> list:
    """Clicks in one channel: [(first, after last)]. Each 2048-frame block is predicted from its own sound (linear
    prediction), forwards and backwards; a click is where both miss by far more than they usually do. (Forwards
    alone, a click's miss trails on for a few samples after it; backwards, before it. Where both miss is the click.)"""
    from scipy.signal import lfilter
    x = np.asarray(x, np.float64)
    n = len(x)
    B = 2048
    k = 4.0 + (10.0 - float(sensitivity)) * 1.3            # sensitivity 10 → 4× the usual miss; 1 → 15.7×
    flagged = np.zeros(n, bool)
    resid = np.zeros(n)
    for s in range(0, n, B):
        e_end = min(n, s + B)
        m0, m1 = max(0, s - order), min(n, e_end + order)
        seg = x[m0:m1]
        if len(seg) <= order * 2 or not seg.any():
            continue
        a = _ar(_acorr(seg * np.hanning(len(seg)), order), order)
        c = np.r_[1.0, -a]
        fwd = np.abs(lfilter(c, [1.0], seg))
        bwd = np.abs(lfilter(c, [1.0], seg[::-1])[::-1])
        both = np.minimum(fwd, bwd)[s - m0:e_end - m0]
        scale = max(np.median(both) * 1.4826, 2e-5)        # (in digital silence any click stands out)
        flagged[s:e_end] = both > k * scale
        resid[s:e_end] = both
    if not flagged.any():
        return []
    idx = np.flatnonzero(flagged)
    runs, start, prev = [], idx[0], idx[0]
    for i in idx[1:]:
        if i - prev > 4:                                    # flags close together are one click
            runs.append((start, prev + 1))
            start = i
        prev = i
    runs.append((start, prev + 1))
    most = max(2, int(longest / 1000.0 * SR))
    out = []
    for a, b in runs:
        if b - a > most:
            continue
        # a click stands alone: a voice's own pulses come every few milliseconds at much the same size, so a miss
        # with others nearly as big within 10 ms either side is the voice, not a click
        near = np.r_[resid[max(0, a - 480):max(0, a - 12)], resid[min(n, b + 12):min(n, b + 480)]]
        if len(near) and resid[a:b].max() < 2.0 * near.max():
            continue
        out.append((max(0, a - 2), min(n, b + 2)))
    return out


def lsar_fill(x: np.ndarray, i: int, j: int, order: int = 24) -> None:
    """Frames i to j of one channel filled in from the sound either side (least-squares autoregressive
    interpolation): what the sound around it would most likely have done there. In place."""
    m = j - i
    K = max(3 * order, 2 * m + order)
    s0, s1 = max(0, i - K), min(len(x), j + K)
    seg = np.asarray(x[s0:s1], np.float64).copy()
    gi, gj = i - s0, j - s0
    if gi < order or len(seg) - gj < order:                 # too near the end: a straight line between the sides
        left = seg[gi - 1] if gi > 0 else (seg[gj] if gj < len(seg) else 0.0)
        right = seg[gj] if gj < len(seg) else left
        x[i:j] = np.linspace(left, right, m + 2)[1:-1]
        return
    r = _acorr(seg[:gi], order) + _acorr(seg[gj:], order)
    a = _ar(r, order)
    c = np.r_[1.0, -a]
    L = len(seg)
    rows = L - order
    C = np.zeros((rows, L))
    t = np.arange(rows)
    for q in range(order + 1):
        C[t, t + order - q] = c[q]
    known = np.ones(L, bool)
    known[gi:gj] = False
    su, *_ = np.linalg.lstsq(C[:, ~known], -C[:, known] @ seg[known], rcond=None)
    x[i:j] = su


def fx_clicks(x, ctx, sensitivity=5.0, longest=3.0):
    y = np.array(x, np.float32)
    fixed = 0
    for c in range(y.shape[1]):
        for a, b in find_clicks(y[:, c], sensitivity, longest):
            lsar_fill(y[:, c], a, b)
            fixed += 1
    ctx.found["clicks"] = ctx.found.get("clicks", 0) + fixed
    return y


def fx_clipping(x, ctx, level=99.0):
    from scipy.interpolate import CubicSpline
    y = np.array(x, np.float64)
    fixed = 0
    for c in range(y.shape[1]):
        v = y[:, c]
        top = float(np.abs(v).max()) if len(v) else 0.0
        if top < 0.05:
            continue
        hit = np.abs(v) >= top * level / 100.0
        idx = np.flatnonzero(hit)
        if not len(idx):
            continue
        breaks = np.flatnonzero(np.diff(idx) > 1)
        starts, ends = np.r_[idx[0], idx[breaks + 1]], np.r_[idx[breaks], idx[-1]] + 1
        for a, b in zip(starts, ends):
            if b - a < 3 or b - a > 2000:
                continue
            left = [k for k in range(a - 1, max(-1, a - 40), -1) if not hit[k]][:6][::-1]
            right = [k for k in range(b, min(len(v), b + 40)) if not hit[k]][:6]
            if len(left) < 2 or len(right) < 2:
                continue
            pts = np.array(left + right)
            fill = CubicSpline(pts, v[pts])(np.arange(a, b))
            sign = np.sign(v[a])
            fill = sign * np.minimum(np.maximum(sign * fill, top), top * 4)      # never under the flat top it replaces
            v[a:b] = fill
            fixed += 1
    ctx.found["clipped"] = ctx.found.get("clipped", 0) + fixed
    peak = float(np.abs(y).max()) if len(y) else 0.0
    if peak > undb(-1.0):                                   # the peaks put back go over the top: bring it all down
        y *= undb(-1.0) / peak
        ctx.found["lowered"] = min(ctx.found.get("lowered", 0.0), db(undb(-1.0) / peak))
    return y.astype(np.float32)


def fx_esses(x, ctx, amount=6.0, freq=5500.0):
    from scipy.signal import butter, lfilter, sosfiltfilt
    # the hiss band split off without shifting its phase, so what's left (the sound minus the band) holds none of it
    band = sosfiltfilt(butter(2, freq, "highpass", fs=SR, output="sos"), x.astype(np.float64), axis=0)
    pw = (band ** 2).mean(axis=1)
    full = (x.astype(np.float64) ** 2).mean(axis=1)
    att, rel = math.exp(-1 / (SR * 0.001)), math.exp(-1 / (SR * 0.06))
    eb = np.maximum(lfilter([1 - att], [1, -att], pw), lfilter([1 - rel], [1, -rel], pw))
    ef = lfilter([1 - rel], [1, -rel], full)
    share = 10 * np.log10(np.maximum(eb, 1e-14) / np.maximum(ef, 1e-14))   # how much of the sound is the hiss band
    lvl = 10 * np.log10(np.maximum(eb, 1e-14))
    thr = ctx.found.get("esses", -40.0)
    red = np.clip(lvl - thr, 0, amount) * np.clip((share + 10) / 7, 0, 1)      # only while the hiss band is most of the sound
    g = (10 ** (-red / 20))[:, None]
    return (x - band + band * g).astype(np.float32)


def _prep_esses(doc, a, b, p, ctx):
    from scipy.signal import butter
    x = sample_windows(Clip(doc.clip.cut(a, b), doc.clip.channels))
    band = _sos_run(butter(2, float(p.get("freq", 5500)), "highpass", fs=SR, output="sos"), x)
    blk = SR // 50
    k = len(x) // blk * blk
    full = (x[:k].astype(np.float64) ** 2).reshape(-1, blk, x.shape[1]).mean(axis=(1, 2))
    live = full[full > 1e-8]
    # an S is a problem when the hiss band gets near the voice's own level: the threshold is 12 dB under the
    # voice's usual level (a vowel's own highs sit 20 dB or more under it, so they're left alone)
    ctx.found["esses"] = 10 * math.log10(np.median(live)) - 12 if len(live) else -40.0
    del band
    return p


def fx_spectral(x, ctx, low=1000.0, high=4000.0, db=-30.0):
    """The frequencies between `low` and `high` quietened by `db`, inside the selection only (soft at its edges)."""
    out = np.empty_like(x)
    freqs = np.fft.rfftfreq(NFFT, 1 / SR)
    lo, hi = min(low, high), max(low, high)
    edge = max(15.0, (hi - lo) * 0.08)
    fmask = np.clip(np.minimum((freqs - lo + edge) / edge, (hi + edge - freqs) / edge), 0, 1)
    frames = None
    for c in range(x.shape[1]):
        X = stft(x[:, c])
        if frames is None:                                   # which frames are in the selection (the margins aren't)
            centre = np.arange(len(X)) * HOP - NFFT // 2 + ctx.at          # each frame's middle, in the selection
            tm = np.clip(np.minimum((centre + HOP * 2) / (HOP * 2), (ctx.total + HOP * 2 - centre) / (HOP * 2)), 0, 1)
            frames = tm[:, None] * fmask[None, :]
        g = 1.0 - frames * (1.0 - undb(db))
        out[:, c] = istft(X * g, len(x))
    return out


def fx_bleep(x, ctx, freq=1000.0, volume=-12.0):
    n = len(x)
    t = (ctx.at + np.arange(n)) / SR
    tone = np.sin(2 * np.pi * freq * t) * undb(volume)
    edge = min(n // 2, int(0.005 * SR))
    env = np.ones(n)
    if edge:
        env[:edge] = np.linspace(0, 1, edge)
        env[-edge:] = np.linspace(1, 0, edge)
    return np.repeat((tone * env).astype(np.float32)[:, None], x.shape[1], axis=1)


def fx_echo(x, ctx, delay=0.35, feedback=40.0, mix=50.0):
    from scipy.signal import oaconvolve
    d = max(1, int(delay * SR))
    fb = min(0.9, feedback / 100.0)
    reps = max(1, min(40, int(math.log(0.001) / math.log(max(fb, 0.01))) + 1))
    h = np.zeros(d * reps + 1, np.float32)
    for k in range(1, reps + 1):
        h[k * d] = fb ** (k - 1)
    wet = oaconvolve(x, h[:, None], axes=0)[:len(x)]
    return (x + wet * (mix / 100.0)).astype(np.float32)


def fx_reverb(x, ctx, room=1.6, mix=25.0, dark=50.0):
    from scipy.signal import oaconvolve
    ir = se.impulse(float(room), dark / 100.0)
    ir = ir[:, :x.shape[1]] if x.shape[1] == 2 else ir[:, :1]
    wet = np.stack([oaconvolve(x[:, c], ir[:, c % ir.shape[1]])[:len(x)] for c in range(x.shape[1])], axis=1)
    m = mix / 100.0
    return (x * (1 - m * 0.5) + wet * m).astype(np.float32)


def make_tone(n, ch, ctx, wave="sine", freq=440.0, volume=-12.0):
    v = se.oscillator(wave, float(freq), n, SR) * undb(volume)
    return np.repeat(v.astype(np.float32)[:, None], ch, axis=1)


def make_noise(n, ch, ctx, colour="pink", volume=-24.0):
    rng = np.random.default_rng()
    w = rng.standard_normal((n, ch))
    if colour == "pink" and n > 16:
        f = np.fft.rfftfreq(n, 1 / SR)
        W = np.fft.rfft(w, axis=0)
        W[1:] /= np.sqrt(f[1:] / 20.0)[:, None]
        W[0] = 0
        w = np.fft.irfft(W, n=n, axis=0)
    elif colour == "brown":
        from scipy.signal import lfilter
        w = lfilter([1.0], [1.0, -0.997], w, axis=0)
        w -= w.mean(axis=0)
    rms = np.sqrt((w ** 2).mean()) or 1.0
    return (w / rms * undb(volume)).astype(np.float32)


def make_silence(n, ch, ctx):
    return np.zeros((n, ch), np.float32)


def _rate_fraction(r: float) -> Fraction:
    return Fraction(r).limit_denominator(400)


# ------------------------------------------------------------------------------------------------ the list
def P(key, name, default, lo=None, hi=None, step=None, unit="", choices=None, toggle=False, log=False, about=""):
    d = {"key": key, "name": name, "default": default, "unit": unit, "about": about}
    if choices:
        d["choices"] = [list(c) for c in choices]
    elif toggle:
        d["toggle"] = True
    else:
        d.update(min=lo, max=hi, step=step or (hi - lo) / 100.0, log=log)
    return d


SHAPES = (("smooth", "Smooth"), ("straight", "Straight"), ("gentle", "Gentle"))
FX = {
    # clean up
    "voice": {"name": "Clean Up Voice", "group": "clean", "icon": "sparkle", "doc": "voice",
              "about": "Everything a spoken recording usually needs, in one go: rumble and hum out, the noise lowered, clicks fixed, esses softened, and the loudness set for where it's going.",
              "params": [P("target", "For", "podcast", choices=[(k, v["name"]) for k, v in USES.items()] + [("keep", "Keep Its Level")]),
                         P("strength", "How much", "normal", choices=(("light", "Light"), ("normal", "Normal"), ("strong", "Strong")))]},
    "noise": {"name": "Reduce Noise", "group": "clean", "icon": "wind", "fn": fx_noise, "prep": _prep_noise, "margin": 0.2, "blend": True,
              "about": "Lowers a steady background (hiss, fans, air conditioning, traffic). It finds the noise in the quietest parts by itself, or select some noise alone and press Learn the Noise first.",
              "params": [P("amount", "Lower it by", 12.0, 3, 36, 1, "dB"), P("sensitivity", "Sensitivity", 50.0, 0, 100, 1, "%"),
                         P("smoothing", "Smoothing", 50.0, 0, 100, 1, "%"),
                         P("profile", "Noise", "auto", choices=(("auto", "Find It"), ("learned", "As Learned")))]},
    "gate": {"name": "Noise Gate", "group": "clean", "icon": "volumelow", "fn": fx_gate, "margin": 2.2, "blend": True,
             "about": "Turns down everything quieter than a level: the room, breaths and lip noise between the words, a headphone's spill between lines. Sound above the level is left exactly as it was.",
             "params": [P("threshold", "Quieter than", -40.0, -80, -10, 1, "dB"), P("amount", "Lower it by", 24.0, 3, 100, 1, "dB", about="100: silence"),
                        P("attack", "Opens", 10.0, 0, 100, 1, "ms", about="this long before a sound"), P("hold", "Stays open", 50.0, 0, 1000, 5, "ms"),
                        P("release", "Closes over", 100.0, 1, 1000, 5, "ms")]},
    "clicks": {"name": "Remove Clicks", "group": "clean", "icon": "bolt", "fn": fx_clicks, "margin": 0.05,
               "about": "Finds short clicks, pops and crackle (a vinyl record, a mouth click, a bad cable) and fills each in from the sound either side.",
               "params": [P("sensitivity", "Sensitivity", 5.0, 1, 10, 0.5), P("longest", "Longest click", 3.0, 0.5, 10, 0.5, "ms")]},
    "hum": {"name": "Remove Hum", "group": "clean", "icon": "sine", "fn": fx_hum, "prep": _prep_hum, "margin": 1.0, "blend": True,
            "about": "Takes out mains hum (50 Hz in Europe, 60 Hz in the Americas) and its harmonics, and nothing else.",
            "params": [P("mains", "Mains", "auto", choices=(("auto", "Find It"), ("50", "50 Hz"), ("60", "60 Hz"))),
                       P("harmonics", "Harmonics", 8, 1, 20, 1)]},
    "clipping": {"name": "Repair Clipping", "group": "clean", "icon": "clipwave", "fn": fx_clipping, "margin": 0.01, "whole": True,
                 "about": "Where the sound was too loud and got cut off flat, draws the tops of the waves back in, then brings the whole thing down so they fit.",
                 "params": [P("level", "Flat above", 99.0, 90, 100, 0.5, "% of the peak")]},
    "rumble": {"name": "Cut Rumble", "group": "clean", "icon": "lowcut", "fn": fx_rumble, "margin": 0.3, "blend": True,
               "about": "Takes out low rumble: footsteps through a mic stand, wind, traffic, handling noise.",
               "params": [P("below", "Below", 80.0, 20, 300, 5, "Hz")]},
    "esses": {"name": "Soften Esses", "group": "clean", "icon": "type", "fn": fx_esses, "prep": _prep_esses, "margin": 0.1, "blend": True,
              "about": "Tames sharp S and SH sounds that stab at the ear, only while they're happening.",
              "params": [P("amount", "At most", 6.0, 1, 18, 0.5, "dB"), P("freq", "From", 5500.0, 3000, 10000, 100, "Hz")]},
    "dc": {"name": "Centre the Waveform", "group": "clean", "icon": "aligncenter", "fn": fx_dc, "margin": 0.5,
           "about": "A waveform sitting off its centre line (a fault of some microphones) put back on it, so fades and cuts don't click.", "params": []},
    "pauses": {"name": "Shorten Pauses", "group": "clean", "icon": "cut", "doc": "pauses", "length": True,
               "about": "Long silences cut down to a length you choose: a slow interview made snappier, nothing else touched.",
               "params": [P("threshold", "Quieter than", -40.0, -70, -15, 1, "dB"), P("longer", "Longer than", 1.0, 0.2, 10, 0.1, "s"),
                          P("keep", "Shorten to", 0.5, 0.05, 3, 0.05, "s")]},
    "bleep": {"name": "Bleep It Out", "group": "clean", "icon": "volumeoff", "fn": fx_bleep, "noise": False,
              "about": "The selection replaced by a bleep (a word that shouldn't go out).",
              "params": [P("freq", "Pitch", 1000.0, 200, 4000, 10, "Hz"), P("volume", "Level", -12.0, -40, 0, 1, "dB")]},
    # volume
    "gain": {"name": "Louder or Quieter", "group": "volume", "icon": "volumehigh", "fn": fx_gain,
             "about": "Everything selected made louder or quieter by the same amount.",
             "params": [P("db", "Change", 3.0, -30, 30, 0.5, "dB")]},
    "normalize": {"name": "Normalise Peaks", "group": "volume", "icon": "expand", "fn": fx_normalize, "prep": _prep_normalize,
                  "about": "The loudest point set to a level, the rest following (with the waveform put back on its centre too).",
                  "params": [P("peak", "Peaks at", -1.0, -24, 0, 0.1, "dB"), P("dc", "Centre the waveform", True, toggle=True),
                             P("each", "Each side on its own", False, toggle=True)]},
    "loudness": {"name": "Set Loudness", "group": "volume", "icon": "gauge", "fn": fx_loudness, "prep": _prep_loudness, "margin": 0.01, "whole": True,
                 "about": "How loud it sounds, set the way podcasts, streaming services and broadcasters measure it (LUFS), with the peaks kept under a ceiling.",
                 "params": [P("target", "Loudness", -16.0, -36, -6, 0.5, "LUFS"), P("ceiling", "Peaks under", -1.0, -6, 0, 0.1, "dB")]},
    "fadein": {"name": "Fade In", "group": "volume", "icon": "fadein", "fn": fx_fadein, "params": [P("shape", "Shape", "smooth", choices=SHAPES)],
               "about": "From silence up to full across the selection."},
    "fadeout": {"name": "Fade Out", "group": "volume", "icon": "fadeout", "fn": fx_fadeout, "params": [P("shape", "Shape", "smooth", choices=SHAPES)],
                "about": "From full down to silence across the selection."},
    "compress": {"name": "Compressor", "group": "volume", "icon": "shrink", "fn": fx_compress, "margin": 1.0,
                 "about": "Loud parts brought down so quiet parts can come up: a voice that stays the same level, a performance that sits forward.",
                 "params": [P("threshold", "Above", -20.0, -50, 0, 0.5, "dB"), P("ratio", "Ratio", 3.0, 1, 20, 0.1, ":1"),
                            P("attack", "Attack", 10.0, 0.5, 100, 0.5, "ms", log=True), P("release", "Release", 150.0, 10, 1000, 5, "ms", log=True),
                            P("makeup", "Then louder by", 0.0, 0, 24, 0.5, "dB")]},
    "limit": {"name": "Limiter", "group": "volume", "icon": "shield", "fn": fx_limit, "margin": 0.2,
              "about": "Peaks held under a ceiling and nothing else changed.",
              "params": [P("ceiling", "Ceiling", -1.0, -12, 0, 0.1, "dB"), P("release", "Release", 80.0, 10, 500, 5, "ms", log=True)]},
    # tone
    "tone": {"name": "Tone", "group": "tone", "icon": "sliders", "fn": fx_tone, "margin": 0.3, "blend": True,
             "about": "Bass, middle and treble, and the very lows or highs cut away.",
             "params": [P("lowcut", "Cut below", 0.0, 0, 400, 5, "Hz", about="0: nothing cut"), P("bass", "Bass", 0.0, -18, 18, 0.5, "dB"),
                        P("mid", "Middle", 0.0, -18, 18, 0.5, "dB"), P("midf", "Middle at", 1000.0, 200, 5000, 10, "Hz", log=True),
                        P("treble", "Treble", 0.0, -18, 18, 0.5, "dB"), P("highcut", "Cut above", 0.0, 0, 20, 0.5, "kHz", about="0: nothing cut")]},
    "geq": {"name": "Graphic EQ", "group": "tone", "icon": "spectrum", "fn": fx_geq, "prep": _prep_geq, "margin": 1.0, "blend": True,
            "about": "Ten sliders, one an octave from the deepest bass to the airiest treble, each up or down by as much as 12 dB. "
                     "Start from a preset (Bass Boost, Voice, Telephone…) and adjust.",
            "params": [P(k, n, 0.0, -12, 12, 0.5, "dB") for k, n in zip(GEQ_KEYS, GEQ_NAMES)]
            + [P("gain", "Then louder or quieter by", 0.0, -12, 12, 0.5, "dB"),
               P("fit", "Lower the volume so it doesn't clip", True, toggle=True)],
            "bands": [{"key": k, "name": n, "hz": f} for k, n, f in zip(GEQ_KEYS, GEQ_NAMES, GEQ_HZ)],
            "presets": [{"id": i, "name": n, "gains": dict(zip(GEQ_KEYS, [float(v) for v in g]))} for i, n, g in GEQ_PRESETS]},
    "phone": {"name": "Telephone", "group": "tone", "icon": "phone", "fn": fx_phone, "margin": 0.2, "blend": True,
              "about": "A voice heard down a phone line or an old radio: for a call in a story, a memory, a walkie-talkie.",
              "params": [P("amount", "Amount", 100.0, 0, 100, 1, "%")]},
    # time and pitch
    "speed": {"name": "Speed", "group": "time", "icon": "next", "doc": "speed", "length": True,
              "about": "Played faster or slower, the pitch going with it (a tape sped up).",
              "params": [P("percent", "Speed", 100.0, 25, 400, 1, "%", log=True)]},
    "tempo": {"name": "Change Tempo", "group": "time", "icon": "clock", "doc": "stretch", "length": True,
              "about": "Faster or slower without changing the pitch.",
              "params": [P("percent", "Tempo", 100.0, 50, 200, 1, "%", log=True)]},
    "pitch": {"name": "Change Pitch", "group": "time", "icon": "music", "doc": "stretch",
              "about": "Higher or lower without changing how long it lasts.",
              "params": [P("semis", "Semitones", 0.0, -12, 12, 0.5)]},
    "reverse": {"name": "Reverse", "group": "time", "icon": "flip", "doc": "reverse", "about": "Played backwards.", "params": []},
    "repeat": {"name": "Repeat", "group": "time", "icon": "repeat", "doc": "repeat", "length": True,
               "about": "The selection played again straight after itself.", "params": [P("times", "More times", 1, 1, 32, 1)]},
    # space
    "echo": {"name": "Echo", "group": "space", "icon": "podcast", "fn": fx_echo, "noise": False,
             "about": "Repeats that fade away: a canyon, a dream, a voice in a hall.",
             "params": [P("delay", "Every", 0.35, 0.02, 2, 0.01, "s"), P("feedback", "Each one at", 40.0, 0, 90, 1, "%"), P("mix", "Echoes", 50.0, 0, 100, 1, "%")]},
    "reverb": {"name": "Reverb", "group": "space", "icon": "home", "fn": fx_reverb, "noise": False,
               "about": "A room around the sound, from a small studio to a cathedral.",
               "params": [P("room", "Room", 1.6, 0.2, 6, 0.1, "s"), P("mix", "Amount", 25.0, 0, 100, 1, "%"), P("dark", "Darkness", 50.0, 0, 100, 1, "%")]},
    # make
    "maketone": {"name": "Tone", "group": "make", "icon": "sine", "make": make_tone,
                 "about": "A steady tone: a test signal, a beep, a hum for a sci-fi door.",
                 "params": [P("wave", "Wave", "sine", choices=(("sine", "Sine"), ("square", "Square"), ("saw", "Saw"), ("triangle", "Triangle"))),
                            P("freq", "Pitch", 440.0, 20, 12000, 1, "Hz", log=True), P("volume", "Level", -12.0, -60, 0, 1, "dB"),
                            P("seconds", "Length", 2.0, 0.05, 120, 0.05, "s", about="when nothing is selected")]},
    "makenoise": {"name": "Noise", "group": "make", "icon": "wind", "make": make_noise,
                  "about": "Noise to fill or mask: white (hiss), pink (rain, a waterfall) or brown (rumbling wind).",
                  "params": [P("colour", "Colour", "pink", choices=(("white", "White"), ("pink", "Pink"), ("brown", "Brown"))),
                             P("volume", "Level", -24.0, -60, 0, 1, "dB"), P("seconds", "Length", 5.0, 0.05, 600, 0.05, "s", about="when nothing is selected")]},
    "makesilence": {"name": "Silence", "group": "make", "icon": "pause", "make": make_silence,
                    "about": "Silence, put in where the cursor is (or replacing the selection).",
                    "params": [P("seconds", "Length", 1.0, 0.05, 600, 0.05, "s", about="when nothing is selected")]},
    # drawn on the spectrogram
    "spectral": {"name": "Quieten These Frequencies", "group": "spectral", "icon": "eraser", "fn": fx_spectral, "margin": 0.1,
                 "about": "Just the box drawn on the spectrogram quietened: a phone ringing, a cough, a squeak under a voice.",
                 "params": [P("db", "By", -30.0, -80, 0, 1, "dB"), P("low", "From", 1000.0, 20, 24000, 1, "Hz"), P("high", "To", 4000.0, 20, 24000, 1, "Hz")]},
}
GROUPS = [("clean", "Clean Up"), ("volume", "Volume"), ("tone", "Tone"), ("time", "Time & Pitch"), ("space", "Space"), ("make", "Make")]


def defaults(fid: str) -> dict:
    return {p["key"]: p["default"] for p in FX[fid]["params"]}


def clean_params(fid: str, params: dict) -> dict:
    """An effect's settings with every value of the right kind and inside its range."""
    out = defaults(fid)
    for p in FX[fid]["params"]:
        v = (params or {}).get(p["key"], out[p["key"]])
        if "choices" in p:
            v = str(v) if str(v) in [c[0] for c in p["choices"]] else p["default"]
        elif p.get("toggle"):
            v = bool(v)
        else:
            try:
                v = float(v)
            except (TypeError, ValueError):
                v = float(p["default"])
            if not math.isfinite(v):
                v = float(p["default"])
            v = min(p["max"], max(p["min"], v))
            if isinstance(p["default"], int) and not isinstance(p["default"], bool):
                v = int(round(v))
        out[p["key"]] = v
    return out


VOICE = {"light": {"noise": 6, "noise_max": 12, "sens": 40, "clicks": 3.5, "esses": 0, "comp": 0},       # noise: the least and most it lowers
         "normal": {"noise": 10, "noise_max": 24, "sens": 50, "clicks": 5, "esses": 4, "comp": 2.0},
         "strong": {"noise": 14, "noise_max": 32, "sens": 60, "clicks": 6.5, "esses": 6, "comp": 3.0}}


# ------------------------------------------------------------------------------------------------ the document
class Doc:
    """One recording being edited: its sound (a Clip), labels, undo, and where it came from."""

    def __init__(self, clip: Clip, store: Store, info: dict = None, path: str = "", name: str = ""):
        self.clip, self.store, self.info, self.path = clip, store, dict(info or {}), path
        self.name = name or (Path(path).stem if path else "Untitled")
        self.labels = []                       # [{id, a, b, text}] in frames
        self.undo, self.redo = [], []
        self.version = 0
        self.saved = 0                         # the version last saved
        self.noise = None                      # a learned noise profile
        self.steps = []                        # the effects run, in order, to save as a recipe

    @classmethod
    def open(cls, path: str, store: Store = None, progress=None, cancel=None) -> "Doc":
        store = store or new_store()
        pieces, ch, info = read_pieces(path, store, None, progress, cancel)
        for c, _o, _n in pieces:                   # summaries made now, while reading, so the first drawing is quick
            c.summary()
        return cls(Clip(pieces, ch), store, info, path)

    @classmethod
    def from_array(cls, a: np.ndarray, name: str = "Untitled", store: Store = None) -> "Doc":
        store = store or new_store()
        a = np.asarray(a, np.float32)
        if a.ndim == 1:
            a = a[:, None]
        info = {"rate": SR, "channels": a.shape[1], "codec": "pcm", "bits": 24, "seconds": len(a) / SR, "kind": "wav"}
        return cls(Clip(store.pieces(a), a.shape[1]), store, info, "", name)

    @property
    def length(self) -> int:
        return self.clip.length

    @property
    def channels(self) -> int:
        return self.clip.channels

    @property
    def dirty(self) -> bool:
        return self.version != self.saved

    def close(self) -> None:
        self.undo, self.redo = [], []
        self.store.close()

    # ---- undo
    def _commit(self, name: str, clip: Clip, labels: list = None, sel=None) -> None:
        self.undo.append((name, self.clip, [dict(lb) for lb in self.labels], sel, self.version))
        del self.undo[:-200]
        self.redo.clear()
        self.clip = clip
        if labels is not None:
            self.labels = labels
        self._next_version()

    def _next_version(self) -> None:
        self._last_version = getattr(self, "_last_version", self.version) + 1
        self.version = self._last_version

    def undo_step(self):
        """Back one step. The document's version goes back with it, so undoing to what was saved isn't "edited"."""
        if not self.undo:
            return None
        name, clip, labels, sel, version = self.undo.pop()
        step = None
        if self.steps and self.steps[-1].get("_v") == len(self.undo) + 1:      # the effect undone is no longer a step
            step = self.steps.pop()
        self.redo.append((name, self.clip, [dict(lb) for lb in self.labels], sel, self.version, step))
        self.clip, self.labels = clip, labels
        self.version = version
        return name, sel

    def redo_step(self):
        """Forward one step again: its sound, its labels, and (an effect) its place in the recipe."""
        if not self.redo:
            return None
        name, clip, labels, sel, version, step = self.redo.pop()
        self.undo.append((name, self.clip, [dict(lb) for lb in self.labels], sel, self.version))
        self.clip, self.labels = clip, labels
        self.version = version
        if step is not None:
            self.steps.append(step)
        return name, sel

    # ---- labels
    def _moved_labels(self, a: int, b: int, new_len: int, mapper=None) -> list:
        """Labels after frames a..b were replaced by new_len frames: after it they move with the end; inside it
        they're squeezed or stretched with it (or follow `mapper`)."""
        delta = new_len - (b - a)

        def move(p, inside=False):
            if inside and mapper is not None and a <= p <= b:     # a label over the stretch: both its ends follow it
                return a + int(mapper(p - a))
            if p <= a:
                return p
            if p >= b:
                return p + delta
            if mapper is not None:
                return a + int(mapper(p - a))
            return a + int(round((p - a) * new_len / max(1, b - a)))
        out = []
        for lb in self.labels:
            inside = lb["a"] < b and lb["b"] > a
            na, nb = move(lb["a"], inside), move(lb["b"], inside)
            if lb["b"] > lb["a"] and nb <= na and new_len == 0 and a < lb["a"] and lb["b"] < b:
                continue                                    # a stretch label whose sound was cut away goes with it
            out.append(dict(lb, a=min(na, nb), b=max(na, nb)))         # (reversed: its ends change places)
        return out

    def add_label(self, a: int, b: int, text: str = "") -> dict:
        lb = {"id": uuid.uuid4().hex[:8], "a": int(max(0, min(a, self.length))), "b": int(max(0, min(max(a, b), self.length))), "text": text[:120]}
        labels = sorted([dict(x) for x in self.labels] + [lb], key=lambda x: (x["a"], x["b"]))
        self._commit("Add Label", self.clip, labels)
        return lb

    def set_label(self, lid: str, **change) -> None:
        labels = [dict(x) for x in self.labels]
        before = [dict(x) for x in labels]
        for lb in labels:
            if lb["id"] == lid:
                if "text" in change:
                    lb["text"] = str(change["text"])[:120]
                if "a" in change:
                    lb["a"] = int(max(0, min(change["a"], self.length)))
                if "b" in change:
                    lb["b"] = int(max(lb["a"], min(change["b"], self.length)))
        if labels != before:
            self._commit("Change Label", self.clip, sorted(labels, key=lambda x: (x["a"], x["b"])))

    def remove_label(self, lid: str) -> None:
        if any(x["id"] == lid for x in self.labels):
            self._commit("Remove Label", self.clip, [dict(x) for x in self.labels if x["id"] != lid])

    # ---- edits
    def replace(self, name: str, a: int, b: int, pieces, mapper=None, sel=None) -> int:
        """Frames a..b replaced by these pieces (one undo step). Returns how long the new part is."""
        a, b = max(0, int(a)), min(self.length, int(b))
        n = sum(p[2] for p in pieces)
        self._commit(name, self.clip.splice(a, b, pieces), self._moved_labels(a, b, n, mapper), sel)
        return n

    def delete(self, a: int, b: int) -> None:
        self.replace("Delete", a, b, [])

    def copy(self, a: int, b: int) -> Clip:
        return Clip(self.clip.cut(a, b), self.channels)

    def paste(self, a: int, b: int, clip: Clip) -> int:
        pieces = clip.pieces
        if clip.channels != self.channels:                   # a mono copy into stereo (or the other way)
            x = clip.read(0, clip.length)
            x = np.repeat(x, 2, axis=1) if self.channels == 2 else x.mean(axis=1, keepdims=True)
            pieces = self.store.pieces(x)
        return self.replace("Paste", a, b, pieces)

    def silence(self, a: int, b: int) -> None:
        self.replace("Silence", a, b, self.store.pieces(np.zeros((b - a, self.channels), np.float32)))

    def trim(self, a: int, b: int) -> None:
        """Keep only frames a..b."""
        a, b = max(0, int(a)), min(self.length, int(b))
        start = a

        def move(lb):
            return dict(lb, a=min(b - start, max(0, lb["a"] - start)), b=min(b - start, max(0, lb["b"] - start)))
        labels = [move(lb) for lb in self.labels if lb["b"] >= a and lb["a"] <= b]
        self._commit("Trim", Clip(self.clip.cut(a, b), self.channels), labels)

    def duplicate(self, a: int, b: int) -> None:
        self.replace("Duplicate", b, b, self.clip.cut(a, b))

    def insert(self, at: int, x: np.ndarray, name: str = "Insert") -> int:
        x = np.asarray(x, np.float32)
        if x.ndim == 1:
            x = x[:, None]
        if x.shape[1] != self.channels:
            x = np.repeat(x[:, :1], 2, axis=1) if self.channels == 2 else x.mean(axis=1, keepdims=True)
        return self.replace(name, at, at, self.store.pieces(x))

    def set_channels(self, ch: int, swap: bool = False) -> None:
        """Make it mono (both sides mixed), stereo (one side on both) or swap its sides."""
        pieces = []
        for _s, x in self.clip.blocks(0, self.length):
            if swap and x.shape[1] == 2:
                x = x[:, ::-1]
            elif ch == 1 and x.shape[1] == 2:
                x = x.mean(axis=1, keepdims=True)
            elif ch == 2 and x.shape[1] == 1:
                x = np.repeat(x, 2, axis=1)
            pieces += self.store.pieces(x)
        name = "Swap Sides" if swap else "Make Mono" if ch == 1 else "Make Stereo"
        self._commit(name, Clip(pieces, 2 if swap else ch), [dict(lb) for lb in self.labels])
        if self.noise is not None and self.noise.shape[0] != self.channels:
            self.noise = np.repeat(self.noise.mean(axis=0, keepdims=True), self.channels, axis=0)

    def learn_noise(self, a: int, b: int) -> bool:
        if b - a < NFFT * 2:
            return False
        self.noise = noise_profile(self.clip.read(a, b), quiet=False)
        return True

    # ---- effects
    def render(self, fid: str, a: int, b: int, params: dict, ctx: Ctx = None) -> tuple:
        """An effect worked out on frames a..b without changing the document: (pieces, mapper, ctx)."""
        fx = FX[fid]
        p = clean_params(fid, params)
        a, b = max(0, int(a)), min(self.length, int(b))
        ctx = ctx or Ctx()
        ctx.total = b - a
        if fx.get("make"):
            n = (b - a) if b > a else int(p.pop("seconds", 1.0) * SR)
            p.pop("seconds", None)
            return self.store.pieces(fx["make"](n, self.channels, ctx, **p)), None, ctx
        if fx.get("doc"):
            return getattr(self, "_fx_" + fx["doc"])(fid, a, b, p, ctx)
        if b <= a:
            return [], None, ctx
        if fx.get("prep"):
            p = fx["prep"](self, a, b, p, ctx)
        return self._run_blocks(fx, a, b, p, ctx), None, ctx

    def _run_blocks(self, fx: dict, a: int, b: int, p: dict, ctx: Ctx) -> list:
        """A length-keeping effect run a minute at a time, each minute with some sound either side so filters and
        followers have settled by the time they reach it (and so the joins can't be heard)."""
        fn = fx["fn"]
        margin = int(float(fx.get("margin", 0.0)) * SR)
        if fid_echoes(fx):
            margin = max(margin, int(SR * (float(p.get("delay", 0)) * 40 + float(p.get("room", 0)))))
        block = BLOCK_S * SR
        out = []
        whole = fx.get("whole") and b - a <= SR * 600            # these want to see everything at once if it fits
        size = (b - a) if whole else block
        for s in range(a, b, size):
            if ctx.cancelled():
                raise InterruptedError
            e = min(b, s + size)
            m0, m1 = max(0, s - margin), min(self.length, e + margin)
            x = self.clip.read(m0, m1)
            ctx.at = m0 - a
            y = fn(x, ctx, **p)
            y = np.asarray(y, np.float32)[s - m0:s - m0 + (e - s)]
            if fx.get("blend") and (a > 0 or b < self.length):  # soft joins where the change meets the untouched sound
                y = self._blend_edges(y, s, e, a, b)
            out += self.store.pieces(y)
            ctx.progress((e - a) / max(1, b - a))
        return out

    def _blend_edges(self, y: np.ndarray, s: int, e: int, a: int, b: int) -> np.ndarray:
        n = min(int(0.004 * SR), len(y) // 2)
        if n < 2:
            return y
        y = y.copy()
        if s == a and a > 0:
            orig = self.clip.read(s, s + n)
            w = np.linspace(0, 1, n, dtype=np.float32)[:, None]
            y[:n] = orig * (1 - w) + y[:n] * w
        if e == b and b < self.length:
            orig = self.clip.read(e - n, e)
            w = np.linspace(1, 0, n, dtype=np.float32)[:, None]
            y[-n:] = orig * (1 - w) + y[-n:] * w
        return y

    def prepare(self, fid: str, a: int, b: int, params: dict, ctx: Ctx = None) -> dict:
        """An effect worked out, not yet kept (it can be, in another thread: nothing in the document changes):
        a change for commit(). With nothing selected, effects take the whole recording; the makers put their sound
        in where the cursor is."""
        fx = FX[fid]
        if not fx.get("make") and b <= a:
            a, b = 0, self.length
        if fid == "loudness":
            p = clean_params(fid, params)
            return self._prepare_loudness(a, b, p["target"], p["ceiling"], ctx)
        pieces, mapper, ctx = self.render(fid, a, b, params, ctx)
        keep = bool(fx.get("make") or pieces or fx.get("length"))
        n = sum(q[2] for q in pieces)
        return {"name": fx["name"], "a": a, "b": b, "pieces": pieces, "mapper": mapper, "sel": (a, a + n), "keep": keep,
                "step": {"fx": fid, "params": clean_params(fid, params)}, "ctx": ctx, "base": self.clip}

    def commit(self, change: dict) -> Ctx:
        """A prepared change kept (one undo step), unless the sound changed under it meanwhile."""
        ctx = change["ctx"]
        if not change["keep"] or change["base"] is not self.clip:
            return ctx
        n = self.replace(change["name"], change["a"], change["b"], change["pieces"], change["mapper"], change["sel"])
        self.steps.append(dict(change["step"], _v=len(self.undo)))
        ctx.found["length"] = n
        return ctx

    def apply(self, fid: str, a: int, b: int, params: dict, ctx: Ctx = None) -> Ctx:
        return self.commit(self.prepare(fid, a, b, params, ctx))

    def _prepare_loudness(self, a: int, b: int, target: float, ceiling: float, ctx: Ctx = None) -> dict:
        """Set Loudness, checked and corrected once (a limiter that bites takes a little loudness away)."""
        ctx = ctx or Ctx()
        pieces, _m, ctx = self.render("loudness", a, b, {"target": target, "ceiling": ceiling}, ctx)
        change = {"name": "Set Loudness", "a": a, "b": b, "pieces": pieces, "mapper": None, "sel": (a, b), "keep": bool(pieces),
                  "step": {"fx": "loudness", "params": {"target": target, "ceiling": ceiling}}, "ctx": ctx, "base": self.clip}
        if not pieces or ctx.found.get("gain", 0.0) == 0.0 and ctx.said:
            change["keep"] = False
            return change
        tmp = Clip(pieces, self.channels)
        now = loudness_of(tmp)
        if abs(now - target) > 0.3 and now > -60:
            work = Doc(tmp, self.store)
            change["pieces"], _m, _c = work.render("loudness", 0, work.length, {"target": target, "ceiling": ceiling}, Ctx())
            now = loudness_of(Clip(change["pieces"], self.channels))
        ctx.said = [f"Loudness set to {now:.1f} LUFS (it was {ctx.found.get('before', now):.1f})."]
        return change

    def apply_loudness(self, a: int, b: int, target: float, ceiling: float, ctx: Ctx = None) -> Ctx:
        if b <= a:
            a, b = 0, self.length
        return self.commit(self._prepare_loudness(a, b, target, ceiling, ctx))

    # effects that work on the pieces themselves
    def _fx_reverse(self, fid, a, b, p, ctx):
        out = []
        for s in range(b, a, -CHUNK):
            out += self.store.pieces(self.clip.read(max(a, s - CHUNK), s)[::-1])
        return out, (lambda off: (b - a) - off), ctx

    def _fx_repeat(self, fid, a, b, p, ctx):
        part = self.clip.cut(a, b)
        times = int(p.get("times", 1))
        ctx.say(f"Played {times + 1} times.")
        return part * (times + 1), None, ctx                       # (labels in it cover every time it plays)

    def _fx_speed(self, fid, a, b, p, ctx):
        from scipy.signal import resample_poly
        fr = _rate_fraction(100.0 / float(p.get("percent", 100)))
        up, down = fr.numerator, fr.denominator
        if up == down:
            return self.clip.cut(a, b), None, ctx
        block = max(down, (SR * 20) // down * down)
        margin = down * max(1, (SR // 10) // down)
        out = []
        for s in range(a, b, block):
            e = min(b, s + block)
            m0, m1 = max(a, s - margin), min(b, e + margin)
            y = resample_poly(self.clip.read(m0, m1), up, down, axis=0)
            k0 = (s - m0) * up // down
            k1 = k0 + -(-(e - s) * up // down)
            out += self.store.pieces(y[k0:k1])
            ctx.progress((e - a) / max(1, b - a))
        n = sum(q[2] for q in out)
        return out, (lambda off: off * n / max(1, b - a)), ctx

    def _fx_stretch(self, fid, a, b, p, ctx):
        """Tempo (pitch kept) or pitch (length kept), twenty seconds at a time, the joins crossfaded."""
        ratio = 100.0 / float(p.get("percent", 100)) if fid == "tempo" else 1.0
        semis = float(p.get("semis", 0)) if fid == "pitch" else 0.0
        if abs(ratio - 1) < 1e-3 and abs(semis) < 0.01:
            return self.clip.cut(a, b), None, ctx
        block, over = SR * 20, SR // 4
        out, tail = [], None
        for s in range(a, b, block):
            e = min(b, s + block)
            x = self.clip.read(s, min(b, e + over))
            y = se.pitch_shift(x, semis, ratio) if semis else se.stretch(x, ratio)
            y = np.asarray(y, np.float32)
            if y.ndim == 1:
                y = y[:, None]
            if tail is not None:                             # the last block's overhang faded into this one's start
                k = min(len(tail), len(y))
                w = np.linspace(0, 1, k, dtype=np.float32)[:, None]
                y[:k] = tail[:k] * (1 - w) + y[:k] * w
            keep = int(round((e - s) * ratio)) if e < b else len(y)
            tail = y[keep:] if e < b else None
            out += self.store.pieces(y[:keep])
            ctx.progress((e - a) / max(1, b - a))
        n = sum(q[2] for q in out)
        return out, (lambda off: off * n / max(1, b - a)), ctx

    def _fx_pauses(self, fid, a, b, p, ctx):
        """Silences longer than `longer` seconds cut down to `keep` (half kept at each end of the pause)."""
        lv = levels(self.clip, a, b, 4)                      # about 21 ms a value
        step = 4 * S
        quiet = lv < float(p.get("threshold", -40))
        longest, keep = float(p.get("longer", 1.0)) * SR, float(p.get("keep", 0.5)) * SR
        cuts, run = [], None
        for k, q in enumerate(np.r_[quiet, False]):
            if q and run is None:
                run = k
            elif not q and run is not None:
                s0, s1 = a + run * step, min(b, a + k * step)
                if s1 - s0 > longest:
                    half = int(keep / 2)
                    cuts.append((s0 + half, s1 - half))
                run = None
        if not cuts:
            ctx.say("No pauses that long to shorten.")
            return self.clip.cut(a, b), None, ctx
        out, at = [], a
        for c0, c1 in cuts:
            out += self.clip.cut(at, c0)
            at = c1
        out += self.clip.cut(at, b)
        gone = sum(c1 - c0 for c0, c1 in cuts)
        rel = [(c0 - a, c1 - a) for c0, c1 in cuts]

        def mapper(off):
            removed = 0
            for c0, c1 in rel:
                if off >= c1:
                    removed += c1 - c0
                elif off > c0:
                    return c0 - removed
            return off - removed
        ctx.say(f"Shortened {len(cuts)} pause{'s' if len(cuts) != 1 else ''}, {gone / SR:.1f} seconds less.")
        return out, mapper, ctx

    def _fx_voice(self, fid, a, b, p, ctx):
        """Clean Up Voice: the steps one after the other, on a scratch document, then kept as one change."""
        if b <= a:
            return [], None, ctx
        v = VOICE.get(p.get("strength", "normal"), VOICE["normal"])
        work = Doc(Clip(self.clip.cut(a, b), self.channels), self.store)
        work.noise = self.noise
        said = []
        use = USES.get(p.get("target", "podcast"))
        # how much the noise has to come down: to under the quiet a recording for this use should have, once the
        # loudness has been raised (within what the strength allows)
        floor = noise_floor(work.clip)
        now = loudness_of(work.clip) if work.length >= SR // 2 else -70.0
        raise_by = (use["lufs"] - now) if use and now > -60 else 0.0
        need = floor + raise_by - (use["floor"] if use else -60.0) + 4.0
        amount = float(min(v["noise_max"], max(v["noise"], round(need))))
        steps = [("dc", {}), ("rumble", {"below": 70.0}), ("hum", {"mains": "auto"}), ("clicks", {"sensitivity": v["clicks"]}),
                 ("noise", {"amount": amount, "sensitivity": v["sens"], "profile": "learned" if self.noise is not None else "auto"})]
        if v["esses"]:
            steps.append(("esses", {"amount": v["esses"]}))
        if v["comp"]:
            steps.append(("compress", {"threshold": -26.0, "ratio": v["comp"], "attack": 12.0, "release": 220.0}))
        if use:
            steps.append(("loudness", {"target": use["lufs"], "ceiling": use["peak"]}))
        else:
            steps.append(("limit", {"ceiling": -1.0}))
        for k, (sid, sp) in enumerate(steps):
            if ctx.cancelled():
                raise InterruptedError
            sub = Ctx(progress=lambda f, k=k: ctx.progress((k + f) / len(steps)), cancel=ctx.cancelled)
            if sid == "hum":
                base, _lvl = find_hum(sample_windows(work.clip))
                if not base:
                    continue
                sub.found["hum"] = base
                pieces, _m, sub = work.render(sid, 0, work.length, dict(sp, mains=str(base)), sub)
                said.append(f"took out {base} Hz hum")
            else:
                pieces, _m, sub = work.render(sid, 0, work.length, sp, sub)
            if sid == "clicks" and sub.found.get("clicks"):
                said.append(f"fixed {sub.found['clicks']} click{'s' if sub.found['clicks'] != 1 else ''}")
            if sid == "noise":
                said.append(f"lowered the noise by {sp['amount']:.0f} dB")
            work.clip = Clip(pieces, work.channels)
            if sid == "loudness":                            # once more, so the limiter's bite is made up for
                now = loudness_of(work.clip)
                if abs(now - use["lufs"]) > 0.3 and now > -60:
                    pieces, _m, _c = work.render("loudness", 0, work.length, sp, Ctx())
                    work.clip = Clip(pieces, work.channels)
                said.append(f"set it to {use['lufs']:.0f} LUFS for {use['name'].lower()}")
        ctx.say(("Cleaned up: " + ", ".join(said) + ".") if said else "Cleaned up.")
        return list(work.clip.pieces), None, ctx

    # ---- checking
    def check(self, use: str = "podcast") -> dict:
        """The recording listened to, and what (if anything) it needs: {stats, findings}."""
        u = USES.get(use, USES["podcast"])
        c = self.clip
        stats = {"seconds": c.length / SR, "channels": c.channels}
        if c.length < SR // 4:
            return {"stats": stats, "findings": []}
        found = []
        peaks = peak_of(c)
        top = float(peaks.max())
        stats["peak"] = round(db(top), 1)
        stats["truePeak"] = round(db(true_peak_of(c)), 1)
        lufs = loudness_of(c) if c.length >= SR // 2 else -70.0
        stats["lufs"] = round(lufs, 1)
        _mins, _maxs, ss, sm = c.summary(0, c.length)
        means = sm.sum(axis=0) / max(1, c.length)
        stats["dc"] = round(float(np.abs(means).max()) * 100, 2)
        lv = levels(c, 0, c.length, 8)
        floor = noise_floor(c)
        stats["floor"] = round(floor, 1)
        # clipping: flat tops at the very top
        clipped = 0
        if top >= 0.98:
            for _s, x in c.blocks(0, c.length):
                hit = np.abs(x) >= top * 0.999
                for ch in range(x.shape[1]):
                    h = hit[:, ch].astype(np.int8)
                    d = np.diff(np.r_[0, h, 0])
                    starts, ends = np.flatnonzero(d == 1), np.flatnonzero(d == -1)
                    clipped += int(((ends - starts) >= 3).sum())
        stats["clipped"] = clipped
        sample = sample_windows(c, 10.0, 6)
        hum, hum_db = find_hum(sample)
        stats["hum"] = hum
        clicks = sum(len(find_clicks(sample[:, ch], 5.0, 3.0)) for ch in range(sample.shape[1])) / sample.shape[1]
        per_min = clicks / max(1e-6, len(sample) / SR / 60)
        stats["clicksPerMinute"] = round(per_min, 1)
        same = c.channels == 2 and float(np.abs(sample[:, 0] - sample[:, 1]).max()) < 1e-4 if len(sample) else False
        stats["sameSides"] = bool(same)
        quiet_at = max(floor + 10, -50.0) if floor > -119 else -60.0
        pauses, run = 0, 0
        for q in np.r_[lv < quiet_at, False]:
            if q:
                run += 1
            else:
                if run * 8 * S > 2 * SR:
                    pauses += 1
                run = 0
        stats["pauses"] = pauses

        def add(fid, sev, title, detail, fx=None, params=None):
            found.append({"id": fid, "severity": sev, "title": title, "detail": detail, "fx": fx or "", "params": params or {}})
        if clipped:
            add("clipping", "fix", f"Clipped in {clipped} place{'s' if clipped != 1 else ''}",
                "It was recorded too loud and the tops of the waves are cut off flat, which crackles.", "clipping", {})
        if hum:
            add("hum", "fix", f"Hum at {hum} Hz", f"Mains hum, {hum_db:.0f} dB above the sound around it.", "hum", {"mains": str(hum)})
        if floor > u["floor"] and lufs > -60 and floor > -119:
            amount = float(max(6, min(24, round((floor - u["floor"]) + 6))))
            add("noise", "fix", f"Background noise at {floor:.0f} dB", f"Noticeable between the words (quiet for {u['name'].lower()} is under {u['floor']:.0f} dB).",
                "noise", {"amount": amount})
        if per_min >= 3:
            add("clicks", "fix", f"About {per_min:.0f} clicks a minute", "Short clicks or crackle in the sound.", "clicks", {})
        if stats["dc"] >= 0.5:
            add("dc", "fix", "Off its centre line", f"The waveform sits {stats['dc']:.1f}% off centre, so cuts and fades can click.", "dc", {})
        if lufs > -60 and abs(lufs - u["lufs"]) > 1.0:
            word = "quieter" if lufs < u["lufs"] else "louder"
            add("loudness", "fix", f"{lufs:.1f} LUFS: {word} than {u['name'].lower()}", f"{u['name']} is usually {u['lufs']:.0f} LUFS, peaks under {u['peak']:.0f} dB.",
                "loudness", {"target": u["lufs"], "ceiling": u["peak"]})
        elif stats["truePeak"] > u["peak"] + 0.05:
            add("peaks", "fix", f"Peaks at {stats['truePeak']:.1f} dB", f"Higher than {u['peak']:.0f} dB: some players will distort them.", "limit", {"ceiling": u["peak"]})
        if pauses >= 3:
            add("pauses", "tip", f"{pauses} pauses longer than 2 seconds", "Shorten Pauses can tighten them up.", "pauses", {})
        if same:
            add("mono", "tip", "Both sides are the same", "It's really mono: Make Mono halves the file's size and nothing is lost.", "mono", {})
        if not [f for f in found if f["severity"] == "fix"]:
            add("good", "good", "Sounds clean", f"Nothing needs fixing for {u['name'].lower()}.")
        return {"stats": stats, "findings": found}

    def find_sounds(self, threshold: float = -40.0, gap: float = 0.5, a: int = 0, b: int = None) -> list:
        """Where there is sound, split at pauses of at least `gap` seconds: [(start, end)]."""
        b = self.length if b is None else b
        lv = levels(self.clip, a, b, 2)
        step = 2 * S
        loud = lv >= threshold
        spans, run, quiet = [], None, 0
        need = int(gap * SR / step)
        for k, on in enumerate(np.r_[loud, False]):
            if on:
                if run is None:
                    run = k
                quiet = 0
            elif run is not None:
                quiet += 1
                if quiet > need or k == len(loud):
                    spans.append((a + run * step, min(b, a + (k - quiet + 1) * step)))
                    run, quiet = None, 0
        return [(max(a, s - SR // 50), min(b, e + SR // 50)) for s, e in spans if e - s >= SR // 20]


def fid_echoes(fx: dict) -> bool:
    return fx.get("fn") in (fx_echo, fx_reverb)


# ------------------------------------------------------------------------------------------------ drawing
def columns(clip: Clip, v0: float, v1: float, width: int):
    """For drawing frames v0..v1 across `width` pixels: (mins, maxs, rms), each (width, channels); columns past the
    end of the sound are NaN."""
    width = max(1, int(width))
    spp = (v1 - v0) / width
    ch = clip.channels
    nan = np.full((width, ch), np.nan, np.float32)
    mins, maxs, rms = nan.copy(), nan.copy(), nan.copy()
    a, b = int(max(0, math.floor(v0))), int(min(clip.length, math.ceil(v1)))
    if b <= a:
        return mins, maxs, rms
    x0 = int(max(0, math.floor((a - v0) / spp)))
    x1 = int(min(width, math.ceil((b - v0) / spp)))
    if x1 <= x0:
        return mins, maxs, rms
    if spp >= S:
        mi, ma, ss, _sm = clip.summary(a, b)
        rows = len(mi)
        edges = np.linspace(0, rows, x1 - x0 + 1)
        idx = np.minimum(edges[:-1].astype(int), rows - 1)
        mins[x0:x1] = np.minimum.reduceat(mi, idx, axis=0)
        maxs[x0:x1] = np.maximum.reduceat(ma, idx, axis=0)
        cnt = np.diff(np.r_[idx, rows]).clip(1)[:, None]
        rms[x0:x1] = np.sqrt(np.add.reduceat(ss, idx, axis=0) / (cnt * S)).astype(np.float32)
    else:
        x = clip.read(a, b)
        edges = (np.arange(x0, x1 + 1) * spp + v0 - a)
        idx = np.clip(edges[:-1].astype(int), 0, len(x) - 1)
        mins[x0:x1] = np.minimum.reduceat(x, idx, axis=0)
        maxs[x0:x1] = np.maximum.reduceat(x, idx, axis=0)
        cnt = np.diff(np.r_[idx, len(x)]).clip(1)[:, None]
        rms[x0:x1] = np.sqrt(np.add.reduceat(x.astype(np.float64) ** 2, idx, axis=0) / cnt).astype(np.float32)
    return mins, maxs, rms


def mel(f):
    return 2595.0 * np.log10(1.0 + np.asarray(f, np.float64) / 700.0)


def unmel(m):
    return 700.0 * (10 ** (np.asarray(m, np.float64) / 2595.0) - 1.0)


TOP_MEL = float(mel(SR / 2))


def freq_at(frac: float) -> float:
    """The frequency at a height on the spectrogram (0 the bottom, 1 the top)."""
    return float(unmel(max(0.0, min(1.0, frac)) * TOP_MEL))


def frac_of(f: float) -> float:
    return float(mel(max(0.0, f)) / TOP_MEL)


def spectrogram(clip: Clip, v0: float, v1: float, width: int, height: int) -> np.ndarray:
    """Level (0..1) by frequency (rows, the bottom first, on a mel scale) and time (columns) for frames v0..v1.
    Columns sit on a grid of this zoom and are kept with the sound (it never changes: an edit is a new Clip), so
    scrolling works out only the columns newly in view: every scroll or zoom step ran every column's FFT again."""
    width, height = max(1, int(width)), max(1, int(height))
    spp = max(1e-6, (v1 - v0) / width)
    n = 2048 if spp > 256 else 1024
    k0 = int(math.floor(v0 / spp))
    keys = range(k0, k0 + width)
    spec = getattr(clip, "spec", None)
    if spec is None:                                        # (a stand-in with no room for it: worked out each time)
        centres = (np.arange(k0, k0 + width) + 0.5) * spp
        return _spec_columns(clip, centres, n, height).T
    if len(spec) > 6:
        spec.clear()
    cols = spec.setdefault((round(spp, 6), n, height), {})
    need = [k for k in keys if k not in cols]
    if need:
        if len(cols) + len(need) > 40000:
            cols.clear()
            need = list(keys)
        got = _spec_columns(clip, (np.array(need, np.float64) + 0.5) * spp, n, height)
        for k, col in zip(need, got):
            cols[k] = col
    return np.stack([cols[k] for k in keys], axis=1)


def _spec_columns(clip: Clip, centres: np.ndarray, n: int, height: int) -> np.ndarray:
    """Spectrogram columns at frames `centres`: (columns × height), 0..1."""
    width = len(centres)
    half = n // 2
    win = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(n) / n)).astype(np.float32)
    lo, hi = int(max(0, centres.min() - half)), int(min(clip.length, centres.max() + half))
    if hi <= lo:
        return np.zeros((width, height), np.float32)
    if (hi - lo) <= SR * 120:                                 # read once and take frames from it
        x = clip.read(lo, hi).mean(axis=1)
        xp = np.pad(x, (half, half))
        starts = np.clip((centres - lo).astype(int), 0, len(x))
        frames = xp[starts[:, None] + np.arange(n)[None, :]]
    else:                                                   # zoomed out on a long recording: a frame at a time
        frames = np.stack([clip.read(int(cc) - half, int(cc) + half).mean(axis=1) for cc in centres])
    spec = np.abs(np.fft.rfft(frames * win, axis=1)) / (win.sum() / 2)
    lv = 20 * np.log10(np.maximum(spec, 1e-9))
    rows_f = unmel((np.arange(height) + 0.5) / height * TOP_MEL)
    bins = np.clip(rows_f / (SR / 2) * (n // 2), 0, n // 2)
    b0 = np.floor(bins).astype(int)
    b1 = np.minimum(b0 + 1, n // 2)
    t = (bins - b0)[None, :]
    img = lv[:, b0] * (1 - t) + lv[:, b1] * t                # width × height
    past = (centres < 0) | (centres >= clip.length)
    out = np.clip((img + 110.0) / 100.0, 0, 1).astype(np.float32)
    out[past, :] = 0
    return out


# ------------------------------------------------------------------------------------------------ recipes and batches
BUILTIN_RECIPES = [
    {"id": "podcast", "name": "Podcast Voice", "about": "Clean Up Voice, set to −16 LUFS.", "steps": [{"fx": "voice", "params": {"target": "podcast", "strength": "normal"}}]},
    {"id": "audiobook", "name": "Audiobook", "about": "Clean Up Voice for an audiobook: −19 LUFS, peaks under −3.5 dB.",
     "steps": [{"fx": "voice", "params": {"target": "audiobook", "strength": "normal"}}]},
    {"id": "even", "name": "Even Out Loudness", "about": "Every file set to −16 LUFS, so they play at one level.",
     "steps": [{"fx": "loudness", "params": {"target": -16.0, "ceiling": -1.0}}]},
    {"id": "convert", "name": "Just Convert", "about": "Nothing changed: each file saved in the format chosen.", "steps": []},
]


def recipes_file() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "huginn" / "tempo" / "recipes.json"


def load_recipes() -> list:
    try:
        own = json.loads(recipes_file().read_text())
    except (OSError, ValueError):
        own = []
    out = []
    for r in own if isinstance(own, list) else []:
        if isinstance(r, dict) and r.get("name") and isinstance(r.get("steps"), list):
            steps = [{"fx": s["fx"], "params": clean_params(s["fx"], s.get("params") or {})} for s in r["steps"]
                     if isinstance(s, dict) and s.get("fx") in FX and not FX[s["fx"]].get("make") and s["fx"] != "spectral"]
            out.append({"id": str(r.get("id") or uuid.uuid4().hex[:8]), "name": str(r["name"])[:60], "about": str(r.get("about", ""))[:200], "steps": steps, "own": True})
    return [dict(r, own=False) for r in BUILTIN_RECIPES] + out


def save_recipe(name: str, steps: list) -> dict:
    own = [r for r in load_recipes() if r.get("own")]
    steps = [{"fx": s["fx"], "params": clean_params(s["fx"], s.get("params") or {})} for s in steps
             if s.get("fx") in FX and not FX[s["fx"]].get("make") and s["fx"] != "spectral"]
    about = ", then ".join(FX[s["fx"]]["name"] for s in steps)
    r = {"id": uuid.uuid4().hex[:8], "name": name.strip()[:60] or "My Recipe", "about": about, "steps": steps}
    own = [x for x in own if x["name"] != r["name"]] + [r]
    import huginn_store
    huginn_store.write_json(recipes_file(), [{k: v for k, v in x.items() if k != "own"} for x in own], mode=None, indent=1)
    return dict(r, own=True)


def delete_recipe(rid: str) -> None:
    own = [r for r in load_recipes() if r.get("own") and r["id"] != rid]
    path = recipes_file()
    if path.exists():
        path.write_text(json.dumps([{k: v for k, v in x.items() if k != "own"} for x in own], indent=1))


def run_steps(doc: Doc, steps: list, progress=None, cancel=None) -> list:
    """A recipe's steps on the whole of a document. Returns what each said."""
    said = []
    for k, st in enumerate(steps):
        sub = Ctx(progress=(lambda f, k=k: progress((k + f) / max(1, len(steps)))) if progress else None, cancel=cancel)
        if st["fx"] == "loudness":
            p = clean_params("loudness", st.get("params"))
            sub = doc.apply_loudness(0, doc.length, p["target"], p["ceiling"], sub)
        else:
            sub = doc.apply(st["fx"], 0, doc.length, st.get("params") or {}, sub)
        said += sub.said
    return said


def batch_target(src: Path, kind: str, folder: str = "Cleaned") -> Path:
    out_dir = src.parent / folder
    ext = EXT.get(kind) if kind != "same" else (src.suffix.lower() if src.suffix.lower() in EXT.values() else ".wav")
    target = out_dir / (src.stem + ext)
    k = 2
    while target.exists():
        target = out_dir / f"{src.stem} ({k}){ext}"
        k += 1
    return target


def run_batch(paths: list, recipe: dict, kind: str = "same", progress=None, cancel=None, one_done=None) -> list:
    """A recipe run on many files, each saved into a "Cleaned" folder beside it (the originals are never touched).
    Returns [{name, ok, said, target}]."""
    results = []
    for i, path in enumerate(paths):
        if cancel is not None and cancel():
            break
        src = Path(path)
        res = {"name": src.name, "ok": False, "said": "", "target": ""}
        store = new_store()
        try:
            def step(f, i=i):
                if progress:
                    progress((i + f) / max(1, len(paths)))
            doc = Doc.open(str(src), store, lambda f: step(f * 0.2), cancel)
            said = run_steps(doc, recipe.get("steps") or [], lambda f: step(0.2 + f * 0.6), cancel)
            k = kind if kind in KINDS else (doc.info.get("kind") if doc.info.get("kind") in KINDS else "wav")
            target = batch_target(src, k)
            target.parent.mkdir(parents=True, exist_ok=True)
            write_clip(str(target), doc.clip, k, doc.info.get("rate", SR) if k != "opus" else SR, max(16, int(doc.info.get("bits", 24))), doc.channels,
                       progress=lambda f: step(0.8 + f * 0.2))
            res.update(ok=True, said=" ".join(said), target=str(target))
        except InterruptedError:
            res["said"] = "Stopped."
            results.append(res)
            break
        except (ValueError, OSError) as err:
            res["said"] = f"Couldn't do it: {err}"
        finally:
            store.close()
        results.append(res)
        if one_done:
            one_done(res)
    return results


class Job:
    """Work in the background with a way to stop it and to know how far it's got."""

    def __init__(self, work, done, name: str = ""):
        self.name = name
        self.frac = 0.0
        self.stop = False
        self.result = None
        self.error = None
        self._done = done

        def run():
            try:
                self.result = work(self)
            except InterruptedError:
                self.error = "stopped"
            except Exception as err:                         # noqa: BLE001 (said to the person, not raised)
                import traceback
                traceback.print_exc()
                self.error = str(err) or type(err).__name__
            self._done(self)
        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def progress(self, f: float) -> None:
        self.frac = max(0.0, min(1.0, float(f)))

    def cancelled(self) -> bool:
        return self.stop
