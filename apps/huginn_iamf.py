"""Eclipsa Audio (IAMF, the Alliance for Open Media's immersive audio): playing it in Music and Video, and making it in
Tempo and Clips.

Playing. Qt's player can't render IAMF: it would play one substream of it. It also mixes whatever it plays down to the
output's channels before PipeWire sees it, so 3D sound for headphones would only ever get stereo. So:
- libiamf's renderer (/usr/libexec/huginn/iamfdec, built into the image) renders the file's mix to 7.1.4 once, into a
  cache: lossless WavPack, or Opus at 64 kbit/s a channel for anything over 20 minutes;
- the app's player keeps playing the file with its own sound off, for the picture and the clock;
- `Eclipsa` follows it. From the same place, the cached 7.1.4 goes straight to PipeWire (ffmpeg into pw-cat, 12
  channels), which fits it to the output. Speakers get their own layout; headphones with 3D sound hear all twelve
  speakers around them.

Making. FFmpeg's IAMF muxer, Opus. The substreams are the layout's channels in IAMF's order: coupled pairs (front,
side, back, top front, top back), then the centre and the LFE. Then an audio element, and a mix presentation that
carries the loudness measured on the way.
"""
import hashlib
import json
import os
import re
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot

IAMFDEC = "/usr/libexec/huginn/iamfdec"
RENDER_LAYOUT = "9"                                      # iamfdec's sound system J: 7.1.4
POSITIONS = ["FL", "FR", "FC", "LFE", "SL", "SR", "RL", "RR", "TFL", "TFR", "TRL", "TRR"]   # J's channels, as PipeWire names them
LOSSLESS_UP_TO = 20 * 60                                 # seconds
CACHE_LIMIT = 8 << 30
LATENCY_MS = 80
DRIFT_MS = 250

# what an export's channels are, and its substreams (PipeWire positions) in IAMF's order
LAYOUTS = {2: "stereo", 6: "5.1", 8: "7.1", 12: "7.1.4"}
SUBSTREAMS = {"stereo": [["FL", "FR"]],
              "5.1": [["FL", "FR"], ["SL", "SR"], ["FC"], ["LFE"]],
              "7.1": [["FL", "FR"], ["SL", "SR"], ["RL", "RR"], ["FC"], ["LFE"]],
              "7.1.4": [["FL", "FR"], ["SL", "SR"], ["RL", "RR"], ["TFL", "TFR"], ["TRL", "TRR"], ["FC"], ["LFE"]]}
FF_LAYOUT = {"stereo": "stereo", "5.1": "5.1(side)", "7.1": "7.1", "7.1.4": "7.1.4"}
FF_LABEL = {2: "stereo", 6: "5.1(side)", 8: "7.1", 12: "7.1.4"}   # (only to name an input's channels for pan, which picks them by number)


def run(argv: list, timeout: float = 60) -> tuple:
    try:
        r = subprocess.run([str(a) for a in argv], capture_output=True, text=True, errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout, r.stderr
    except (OSError, subprocess.TimeoutExpired) as err:
        return 1, "", str(err)


RUN = run                                                # tests put a stand-in here


def cache_dir() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "huginn" / "eclipsa"


# ---------------------------------------------------------------------------------------------- what a file is
def probe(path: str) -> dict:
    """{"duration", "video", "mp4"} if the file's sound is IAMF (FFmpeg sees its stream groups), else {}."""
    code, out, _ = RUN(["ffprobe", "-v", "error", "-show_stream_groups", "-show_streams", "-show_format", "-of", "json", path], 30)
    if code != 0:
        return {}
    try:
        info = json.loads(out)
    except ValueError:
        return {}
    if not any("IAMF" in str(g.get("type", "")) for g in info.get("stream_groups") or []):
        return {}
    fmt = info.get("format") or {}
    try:
        duration = float(fmt.get("duration") or 0)
    except ValueError:
        duration = 0.0
    return {"duration": duration, "video": any(s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")
                                               for s in info.get("streams") or []),
            "mp4": "mp4" in str(fmt.get("format_name", "")) or "mov" in str(fmt.get("format_name", ""))}


def cache_path(path: str) -> Path:
    st = os.stat(path)
    key = hashlib.sha1(f"{os.path.realpath(path)}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:20]
    return cache_dir() / f"{key}.mka"


def prune(keep: Path = None, limit: int = CACHE_LIMIT) -> None:
    """Oldest first, until the cache is under its limit (never the one just made)."""
    files = sorted((f for f in cache_dir().glob("*.mka") if f != keep), key=lambda f: f.stat().st_atime)
    total = sum(f.stat().st_size for f in files) + (keep.stat().st_size if keep and keep.exists() else 0)
    for f in files:
        if total <= limit:
            break
        total -= f.stat().st_size
        f.unlink(missing_ok=True)


def render(path: str, info: dict, progress=None) -> Path:
    """The file's mix rendered to 7.1.4 (iamfdec into a pipe, FFmpeg into the cache); the cached copy if there is one."""
    out = cache_path(path)
    if out.is_file() and out.stat().st_size > 0:
        os.utime(out)
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="render-", dir=out.parent) as tmp:
        fifo = Path(tmp) / "mix.wav"
        part = Path(tmp) / "mix.mka"
        os.mkfifo(fifo)
        codec = ["-c:a", "wavpack"] if 0 < info.get("duration", 0) <= LOSSLESS_UP_TO else ["-c:a", "libopus", "-mapping_family", "255", "-b:a", "768k"]
        dec = subprocess.Popen([IAMFDEC, "-i1" if info.get("mp4") else "-i0", "-o3", str(fifo), "-s" + RENDER_LAYOUT, path],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        enc = subprocess.Popen(["ffmpeg", "-nostdin", "-v", "error", "-y", "-progress", "pipe:1", "-f", "wav", "-i", str(fifo)] + codec + [str(part)],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace")
        duration = max(0.001, info.get("duration", 0))
        for line in enc.stdout:
            m = re.match(r"out_time_us=(\d+)", line)
            if m and progress:
                progress(min(0.99, int(m.group(1)) / 1e6 / duration))
        err = enc.stderr.read()
        enc.wait()
        try:
            dec.wait(30)
        except subprocess.TimeoutExpired:
            dec.kill()
        if enc.returncode != 0 or not part.is_file() or part.stat().st_size == 0:
            raise OSError((err.strip().splitlines() or [f"the renderer stopped ({dec.returncode})"])[-1][:160])
        os.replace(part, out)
    prune(keep=out)
    return out


# ---------------------------------------------------------------------------------------------- making it
def loudness(audio: str) -> tuple:
    """(integrated loudness in LUFS, true peak in dBTP) of a file's sound, by FFmpeg's EBU R128 meter."""
    code, _out, err = RUN(["ffmpeg", "-nostdin", "-v", "info", "-i", audio, "-map", "0:a:0", "-af", "ebur128=peak=true", "-f", "null", "-"], 3600)
    summary = err[err.rfind("Summary:"):] if "Summary:" in err else ""
    i = re.search(r"I:\s*(-?[\d.]+|-inf)\s*LUFS", summary)
    p = re.search(r"Peak:\s*(-?[\d.]+|-inf)\s*dBFS", summary)
    val = lambda m: max(-127.0, float(m.group(1))) if m and m.group(1) != "-inf" else -127.0   # noqa: E731
    return (val(i), val(p)) if code == 0 else (-23.0, -1.0)


def make_args(audio: str, positions: list, target: str, video: str = None, kbps_per_channel: int = 96, title: str = "Mix",
              lufs: float = 0.0, peak: float = 0.0) -> list:
    """FFmpeg's arguments for `audio` (channels at `positions`, PipeWire's names) as Eclipsa Audio in `target` (.mp4,
    or .iamf for the bare stream), with `video`'s picture copied in if given (video and audio may be one file)."""
    layout = LAYOUTS.get(len(positions))
    if layout is None or sorted(sum(SUBSTREAMS[layout], [])) != sorted(positions):
        raise ValueError(f"Eclipsa Audio is made from stereo, 5.1, 7.1 or 7.1.4, not {len(positions)} channels ({', '.join(positions)})")
    subs = SUBSTREAMS[layout]
    args = ["ffmpeg", "-nostdin", "-v", "error", "-y"]
    if video and video != audio:
        args += ["-i", video, "-i", audio]
        a, v = 1, 0
    else:
        args += ["-i", audio]
        a, v = 0, (0 if video else None)
    chain = [f"[{a}:a:0]channelmap=map={'|'.join(str(i) for i in range(len(positions)))}:channel_layout={FF_LABEL[len(positions)]},"
             f"aresample=48000,asplit={len(subs)}" + "".join(f"[x{i}]" for i in range(len(subs)))] if len(subs) > 1 else \
        [f"[{a}:a:0]aresample=48000[x0]"]
    for i, sub in enumerate(subs):
        picks = "|".join(f"c{k}=c{positions.index(p)}" for k, p in enumerate(sub))
        chain.append(f"[x{i}]pan={'stereo' if len(sub) == 2 else 'mono'}|{picks}[s{i}]")
    args += ["-filter_complex", ";".join(chain)]
    first = 0
    if v is not None:
        args += ["-map", f"{v}:v:0", "-c:v", "copy"]
        first = 1
    for i, sub in enumerate(subs):
        args += ["-map", f"[s{i}]", f"-c:a:{i}", "libopus", f"-b:a:{i}", f"{kbps_per_channel * len(sub)}k"]
    streams = ":".join(f"st={first + i}" for i in range(len(subs)))
    args += ["-stream_group", f"type=iamf_audio_element:id=1:{streams},layer=ch_layout={FF_LAYOUT[layout]}"]
    label = re.sub(r"[^A-Za-z0-9_]+", "_", title).strip("_") or "Mix"
    loud = f":integrated_loudness={lufs:.2f}:digital_peak={peak:.2f}"
    layouts = "|".join(f"layout=sound_system={s}{loud}" for s in dict.fromkeys(["stereo", FF_LAYOUT[layout]]))
    args += ["-stream_group", f"type=iamf_mix_presentation:id=2:stg=0:annotations=en-us={label},"
                              f"submix=parameter_id=100:parameter_rate=48000|element=stg=0:parameter_id=101:parameter_rate=48000:annotations=en-us={label}|{layouts}"]
    for i in range(len(subs)):
        args += ["-streamid", f"{first + i}:{i}"]
    suffix = Path(str(target)).suffix.lower()
    if suffix in (".mp4", ".m4a", ".mov"):                # (MP4 itself: FFmpeg's .m4a muxer, ipod, doesn't take IAMF)
        args += ["-movflags", "+faststart", "-f", "mp4"]
    elif suffix == ".iamf":
        args += ["-f", "iamf"]
    return args + [str(target)]


def make(audio: str, target: str, positions: list = None, video: str = None, title: str = "Mix") -> tuple:
    """Eclipsa Audio from `audio` (its channels named by `positions`; stereo if not given): (True, "") or (False, why)."""
    positions = positions or ["FL", "FR"]
    lufs, peak = loudness(audio)
    tmp = Path(target).with_name(f".{Path(target).stem}.iamf-part{Path(target).suffix}")
    try:
        args = make_args(audio, positions, str(tmp), video=video, title=title, lufs=lufs, peak=peak)
    except ValueError as err:
        return False, str(err)
    code, _out, err = RUN(args, 7200)
    if code != 0 or not tmp.is_file() or tmp.stat().st_size == 0:
        tmp.unlink(missing_ok=True)
        return False, (err.strip().splitlines() or ["ffmpeg stopped"])[-1][:160]
    os.replace(tmp, target)
    return True, ""


# ---------------------------------------------------------------------------------------------- following an app's player
class Eclipsa(QObject):
    """What Music and Video's engine talks to: open() with each new file; sync() a few times a second while it's
    Eclipsa Audio (the player's state, place, speed and volume); the engine turns its own sound off while active."""
    changed = Signal()
    _back = Signal(object)

    def __init__(self, app: str = "Sunna", parent=None):
        super().__init__(parent)
        self._app = app
        self._active, self._status, self._file, self._cache = False, "", "", None
        self._pipe = None                                 # (ffmpeg, pw-cat, started at, from ms, rate, volume, muted)
        self._gen = 0
        self._volume_job = None
        self._back.connect(lambda fn: fn())

    active = Property(bool, lambda self: self._active, notify=changed)
    status = Property(str, lambda self: self._status, notify=changed)
    ready = Property(bool, lambda self: self._cache is not None, notify=changed)

    def _set(self, **kw) -> None:
        for k, v in kw.items():
            setattr(self, "_" + k, v)
        self.changed.emit()

    @Slot(str)
    def open(self, url: str) -> None:
        self.stop()
        self._gen += 1
        gen = self._gen
        path = url[7:] if url.startswith("file://") else url
        from urllib.parse import unquote
        path = unquote(path)
        self._set(active=False, status="", file=path, cache=None)
        if not path or not os.path.isfile(path) or not os.access(IAMFDEC, os.X_OK):
            return

        def work():
            info = probe(path)
            if not info:
                return
            self._back.emit(lambda: gen == self._gen and self._set(active=True, status="Preparing Eclipsa Audio…"))
            try:
                cached = render(path, info, lambda share: self._back.emit(
                    lambda: gen == self._gen and self._set(status=f"Preparing Eclipsa Audio… {round(share * 100)}%")))
                self._back.emit(lambda: gen == self._gen and self._set(cache=cached, status="Eclipsa Audio"))
            except OSError as err:
                why = f"Eclipsa Audio couldn't be played: {err}"
                self._back.emit(lambda: gen == self._gen and self._set(active=False, status=why))
        threading.Thread(target=work, daemon=True).start()

    def _expected(self) -> float:
        _ff, _pw, t0, from_ms, rate, _v, _m = self._pipe
        return from_ms + (time.monotonic() - t0) * 1000 * rate

    @Slot(bool, float, float, float, bool)
    def sync(self, playing: bool, position_ms: float, rate: float, volume: float, muted: bool) -> None:
        if not self._active or self._cache is None:
            return
        if self._pipe and self._pipe[1].poll() is not None:
            self._pipe = None                             # (it ended: the file's end, or PipeWire went away)
        if not playing:
            self.stop()
            return
        rate = rate if 0.25 <= rate <= 4 else 1.0
        if self._pipe is None or abs(self._pipe[4] - rate) > 0.01 or abs(self._expected() - position_ms) > DRIFT_MS:
            self._start(position_ms, rate, volume, muted)
        elif abs(self._pipe[5] - volume) > 0.01 or self._pipe[6] != muted:
            self._pipe = self._pipe[:5] + (volume, muted)
            self._volume(0.0 if muted else volume)

    def _start(self, position_ms: float, rate: float, volume: float, muted: bool) -> None:
        self.stop()
        at = max(0.0, (position_ms + LATENCY_MS * rate) / 1000)
        tempo = []
        r = rate
        while abs(r - 1) > 0.01:                          # (atempo takes 0.5 to 2 at a time)
            step = min(2.0, max(0.5, r))
            tempo.append(f"atempo={step:.4f}")
            r /= step
        ff = subprocess.Popen(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{at:.3f}", "-i", str(self._cache)] + (["-af", ",".join(tempo)] if tempo else [])
                              + ["-f", "s16le", "-ar", "48000", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        props = "{ node.name = \"huginn-eclipsa\" application.name = \"%s\" media.name = \"%s\" media.role = \"%s\" }" % (
            self._app, Path(self._file).stem.replace('"', "'")[:80], "Movie" if self._app == "Video" else "Music")
        pw = subprocess.Popen(["pw-cat", "--playback", "--raw", "--rate", "48000", "--channels", str(len(POSITIONS)), "--channel-map", ",".join(POSITIONS),
                               "--format", "s16", "--latency", f"{LATENCY_MS}ms", "--volume", f"{0.0 if muted else volume:.3f}", "-P", props, "-"],
                              stdin=ff.stdout, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        ff.stdout.close()
        self._pipe = (ff, pw, time.monotonic(), position_ms, rate, volume, muted)

    def _volume(self, level: float) -> None:
        """The stream's volume, as the app's slider moves (through PulseAudio's view of it: one look a time)."""
        if self._volume_job and self._volume_job.is_alive():
            return

        def set_it():
            code, out, _ = RUN(["pactl", "-f", "json", "list", "sink-inputs"], 5)
            try:
                for s in json.loads(out) if code == 0 else []:
                    if (s.get("properties") or {}).get("node.name") == "huginn-eclipsa":
                        RUN(["pactl", "set-sink-input-volume", str(s["index"]), f"{round(level * 100)}%"], 5)
            except (ValueError, KeyError, TypeError):
                pass
        self._volume_job = threading.Thread(target=set_it, daemon=True)
        self._volume_job.start()

    @Slot()
    def stop(self) -> None:
        if self._pipe:
            ff, pw = self._pipe[0], self._pipe[1]
            for p in (pw, ff):
                if p.poll() is None:
                    p.terminate()
            for p in (pw, ff):
                try:
                    p.wait(2)
                except subprocess.TimeoutExpired:
                    p.kill()
            self._pipe = None
