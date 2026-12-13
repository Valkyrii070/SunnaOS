"""Tempo's sound engine: instruments, drums, effects and the mix, in numpy, a block at a time.

    time            projects count in beats; the engine in samples (48 kHz, stereo, float)
    instruments     synthesisers (subtractive with unison and a filter that opens and closes, FM electric piano,
                    drawbar organ, plucked strings) and General MIDI instruments from a SoundFont, played through
                    FluidSynth once into a set of notes and then sampled, so they play instantly and live too
    drums           a kit made here, sound by sound (kick, snare, hats, clap, toms, cymbals, percussion), in three
                    flavours: Studio, Electronic (808-like) and Vintage
    regions         MIDI regions are drawn to audio once (and again only when they change); audio regions are decoded
                    once; a block of the song is the sum of whatever regions sound in it
    effects         on each track: EQ (three bands), compressor, drive, chorus, delay (in time with the song) and
                    a filter; sends to one shared reverb (partitioned convolution) and one shared echo; on the master
                    a limiter
    automation      every knob drawn over time: volume, pan, the sends and each effect's settings
    audio editing   gain, fades, reverse, transpose and following the song's tempo (a phase vocoder made here);
                    takes from cycle recording, and comps cut from them
    routing         track stacks (a bus with its own effects that tracks play into) and sidechain compression
                    (a track ducking under another, the kick pushing the bass down)
    sampler         any sound as an instrument across the keys (its pitch heard), and sounds of your own on drum pads
    MIDI effects    an arpeggiator and chord trigger in front of an instrument
    groove          swing and humanising, a region's own, as it plays (its notes stay where they were written)
    controllers     sustain pedal, pitch bend and mod wheel drawn in a region: to a plugin instrument as MIDI; Tempo's
                    own instruments hold notes on the pedal and bend and shake each note's playback, as samplers do
    freezing        a track's instrument and effects drawn once and played back from the file (its fader, pan and
                    sends stay live), until anything it depends on changes; bouncing puts the same on an audio track
    pitch           a recording's sung notes found (YIN every 10 ms, then split into notes) and put in tune: to the
                    song's key by an amount, or each where it's dragged; each note shifted on its own and crossfaded
    mastering       the mix listened to (loudness as streaming services measure it, ITU BS.1770; its balance of lows
                    and highs; its width) and the master set to it: EQ, a gentle glue compressor, width, gain to the
                    loudness asked for and a limiter that looks ahead, in one of three characters
    plugins         LV2 effects and instruments installed on the computer (huginn_tempo_lv2): an effect like any other
                    on a track, a stack or the master; an instrument drawn a region at a time, with its own tail
    files           WAV, FLAC, MP3, Ogg and AAC out (and stems); Standard MIDI Files in and out
"""
import hashlib
import json
import math
import os
import threading
import zipfile
import shutil
import struct
import subprocess
import wave
from pathlib import Path

import numpy as np


def lfilter(*args, **kwargs):  # noqa: F811 (it replaces itself with scipy's the first time it's called)
    """scipy's lfilter, imported when first needed (scipy.signal takes about a second to import). Tempo warms it up
    in the background once its window is showing, so the first note doesn't wait."""
    global lfilter
    from scipy.signal import lfilter as real
    lfilter = real
    return real(*args, **kwargs)


def warm_up() -> None:
    import threading
    threading.Thread(target=lambda: __import__("scipy.signal"), daemon=True, name="tempo-warm-up").start()

try:
    import huginn_tempo_lv2 as lv2
except Exception:                                   # noqa: BLE001  (no plugins: Tempo's own sounds still play)
    lv2 = None

SR = 48000
LONGEST = 2000.0      # beats: the longest region or note played (a MIDI region is drawn whole)
BLOCK = 1024
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "huginn" / "tempo"
SOUNDFONTS = ["/usr/share/sounds/sf2/FluidR3_GM.sf2", "/usr/share/sounds/sf2/default-GM.sf2", "/usr/share/sounds/sf2/TimGM6mb.sf2",
              "/usr/share/soundfonts/default.sf2", "/usr/share/soundfonts/FluidR3_GM.sf2"]
NOTE_NAMES = ["C", "C♯", "D", "E♭", "E", "F", "F♯", "G", "A♭", "A", "B♭", "B"]
DRUM_NAMES = {35: "Kick 2", 36: "Kick", 37: "Rim", 38: "Snare", 39: "Clap", 40: "Snare 2", 41: "Low tom", 42: "Closed hat", 43: "Low tom 2",
              44: "Pedal hat", 45: "Mid tom", 46: "Open hat", 47: "Mid tom 2", 48: "High tom", 49: "Crash", 50: "High tom 2", 51: "Ride",
              53: "Ride bell", 54: "Tambourine", 56: "Cowbell", 57: "Crash 2", 70: "Shaker", 75: "Claves"}
KIT_ROWS = [49, 51, 46, 42, 50, 47, 41, 39, 38, 37, 36, 54, 56]


def freq(pitch: float) -> float:
    return 440.0 * 2 ** ((pitch - 69) / 12)


def note_name(pitch: int) -> str:
    return f"{NOTE_NAMES[pitch % 12]}{pitch // 12 - 1}"


def beats_to_s(beats: float, tempo: float) -> float:
    return beats * 60.0 / tempo


def s_to_beats(s: float, tempo: float) -> float:
    return s * tempo / 60.0


def db(x: float) -> float:
    return 10 ** (x / 20)


def _num(v, lo: float, hi: float, default: float) -> float:
    """A number from a file, inside lo..hi (anything else: the default)."""
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    if isinstance(v, bool) or not math.isfinite(x):
        return default
    return max(lo, min(hi, x))


def _sig(v, default=None):
    """A time signature [beats, note] from a file: 1–32 beats of halves to thirty-second notes, else the default."""
    try:
        n, d = int(v[0]), int(v[1])
    except (TypeError, ValueError, IndexError, KeyError):
        return default
    return [n, d] if 1 <= n <= 32 and d in (1, 2, 4, 8, 16, 32) else default


def tidy_project(p) -> dict:
    """A song as read from its project.json, made safe to play: a tempo of 0, a signature over 0, a region a million
    beats long or a note dict missing its time can't stop it opening (or crash playing it later). What can't be made
    sense of is left out; anything that isn't a song at all raises ValueError."""
    if not isinstance(p, dict):
        raise ValueError("that isn't a Tempo song")
    p["tempo"] = _num(p.get("tempo", 120), 20.0, 400.0, 120.0)
    p["sig"] = _sig(p.get("sig"), [4, 4])
    try:
        p["key"] = int(p.get("key", 0)) % 12
    except (TypeError, ValueError):
        p["key"] = 0
    if p.get("mode") not in ("major", "minor"):
        p["mode"] = "major"
    p["sigChanges"] = [{**c, "beat": _num(c.get("beat"), 0.0, 1e6, 0.0), "sig": _sig(c.get("sig"))} for c in p.get("sigChanges") or []
                       if isinstance(c, dict) and _sig(c.get("sig")) is not None] if isinstance(p.get("sigChanges"), list) else []
    p["tempoChanges"] = [{**c, "beat": _num(c.get("beat"), 0.0, 1e6, 0.0), "bpm": _num(c.get("bpm"), 20.0, 400.0, p["tempo"])}
                         for c in p.get("tempoChanges") or [] if isinstance(c, dict)] if isinstance(p.get("tempoChanges"), list) else []
    cyc = p.get("cycle") if isinstance(p.get("cycle"), dict) else {}
    start = _num(cyc.get("start", 0), 0.0, 1e6, 0.0)
    end = _num(cyc.get("end", start + 16), 0.0, 1e6, start + 16)
    p["cycle"] = {**cyc, "on": bool(cyc.get("on")) and end > start, "start": start, "end": max(end, start + 0.25)}
    if not isinstance(p.get("master"), dict):
        p["master"] = {"volume": 0, "room": 1.8, "effects": []}
    if not isinstance(p["master"].get("effects", []), list):
        p["master"]["effects"] = []
    tracks = []
    for t in p.get("tracks") if isinstance(p.get("tracks"), list) else []:
        if isinstance(t, dict) and isinstance(t.get("id"), str) and t["id"] and isinstance(t.get("kind", "instrument"), str):
            t.setdefault("kind", "instrument")
            t.setdefault("name", "Track")
            if not isinstance(t.get("effects", []), list):
                t["effects"] = []
            t["effects"] = [f for f in t.get("effects", []) if isinstance(f, dict)]
            tracks.append(t)
    ids = {t["id"] for t in tracks}
    p["tracks"] = [t for i, t in enumerate(tracks) if t["id"] not in {x["id"] for x in tracks[:i]}]
    regions = []
    for r in p.get("regions") if isinstance(p.get("regions"), list) else []:
        if not (isinstance(r, dict) and isinstance(r.get("id"), str) and r.get("track") in ids):
            continue
        r["start"] = _num(r.get("start", 0), 0.0, 1e6, 0.0)
        r["length"] = _num(r.get("length", 4), 1 / 32, LONGEST, 4.0)
        if "loops" in r:
            r["loops"] = int(_num(r.get("loops"), 1, 256, 1))
        if r.get("kind", "midi") != "audio":
            notes = []
            for n in r.get("notes") if isinstance(r.get("notes"), list) else []:
                if not isinstance(n, dict) or not all(k in n for k in ("t", "d", "p")):
                    continue
                t0, d0 = _num(n["t"], 0.0, LONGEST, -1.0), _num(n["d"], 1 / 64, LONGEST, -1.0)
                if t0 < 0 or d0 < 0:
                    continue
                notes.append({**n, "t": t0, "d": d0, "p": int(_num(n["p"], 0, 127, 60)), "v": int(_num(n.get("v", 100), 1, 127, 100))})
            r["notes"] = notes
        regions.append(r)
    p["regions"] = regions
    return p


class TempoMap:
    """Where each beat falls in time, with the song's tempo changes ("tempoChanges": [{beat, bpm, glide}]): at each
    change the tempo jumps, or (glide) slides there evenly from the change before. Beats are quarter notes, as
    everywhere in Tempo. Exact both ways, glides included (a glide's time is a logarithm, its inverse an exponential)."""

    def __init__(self, project: dict):
        self.base = float(project.get("tempo", 120))
        pts = [(0.0, self.base, False)]
        for c in sorted(project.get("tempoChanges") or [], key=lambda c: float(c.get("beat", 0))):
            b = float(c.get("beat", 0))
            if b > pts[-1][0] + 1e-9:
                pts.append((b, max(20.0, min(400.0, float(c.get("bpm", self.base)))), bool(c.get("glide"))))
        self.pts = pts
        self.secs = [0.0]                             # the time at each change
        for i in range(1, len(pts)):
            self.secs.append(self.secs[-1] + self._span(i - 1, pts[i][0] - pts[i - 1][0]))

    @property
    def steady(self) -> bool:
        return len(self.pts) == 1

    def _seg(self, i: int):
        """Segment i (from change i to change i+1): its start beat, start tempo, and how fast the tempo moves (bpm a
        beat; 0 when steady until the next change)."""
        b0, t0, _ = self.pts[i]
        if i + 1 < len(self.pts) and self.pts[i + 1][2]:
            b1, t1, _ = self.pts[i + 1]
            return b0, t0, (t1 - t0) / (b1 - b0)
        return b0, t0, 0.0

    def _span(self, i: int, beats: float) -> float:
        _b0, t0, k = self._seg(i)
        if abs(k) < 1e-9:
            return beats * 60.0 / t0
        return 60.0 / k * math.log((t0 + k * beats) / t0)

    def _index(self, beat: float) -> int:
        i = 0
        while i + 1 < len(self.pts) and self.pts[i + 1][0] <= beat:
            i += 1
        return i

    def seconds(self, beat: float) -> float:
        if self.steady:
            return beat * 60.0 / self.base
        if beat <= 0:
            return beat * 60.0 / self.base
        i = self._index(beat)
        return self.secs[i] + self._span(i, beat - self.pts[i][0])

    def beat(self, seconds: float) -> float:
        if self.steady or seconds <= 0:
            return seconds * self.base / 60.0
        i = 0
        while i + 1 < len(self.secs) and self.secs[i + 1] <= seconds:
            i += 1
        b0, t0, k = self._seg(i)
        dt = seconds - self.secs[i]
        if abs(k) < 1e-9:
            return b0 + dt * t0 / 60.0
        return b0 + (t0 * math.exp(k * dt / 60.0) - t0) / k

    def tempo_at(self, beat: float) -> float:
        i = self._index(max(0.0, beat))
        b0, t0, k = self._seg(i)
        return t0 + k * (beat - b0)

    def span_key(self, b0: float, b1: float):
        """What decides the timing between two beats (for keeping drawn regions): the changes that touch it."""
        if self.steady:
            return self.base
        i0, i1 = self._index(b0), self._index(b1)
        return [b0 % 1e9, [list(p) for p in self.pts[max(0, i0):i1 + 2]]]

    def clock(self, start: float):
        """Seconds from `start` to `start + beats`: a region's own clock."""
        s0 = self.seconds(start)
        return lambda beats: self.seconds(start + beats) - s0


class MeterMap:
    """The song's bars, with its time-signature changes ("sigChanges": [{beat, sig}], each at the start of a bar).
    A bar is num × 4/den quarter-note beats: 6/8 is three."""

    def __init__(self, project: dict):
        first = list(project.get("sig") or [4, 4])
        self.pts = [(0.0, first)]
        for c in sorted(project.get("sigChanges") or [], key=lambda c: float(c.get("beat", 0))):
            b = float(c.get("beat", 0))
            if b > self.pts[-1][0] + 1e-9 and c.get("sig"):
                self.pts.append((b, [int(c["sig"][0]), int(c["sig"][1])]))

    @staticmethod
    def bar_len(sig) -> float:
        return int(sig[0]) * 4.0 / int(sig[1])

    def sig_at(self, beat: float) -> list:
        sig = self.pts[0][1]
        for b, sg in self.pts:
            if b <= beat + 1e-9:
                sig = sg
        return sig

    def bars(self, upto: float) -> list:
        """Each bar's start up to a beat: [(beat, bar number from 1, its signature)]."""
        out, n = [], 1
        for i, (b0, sig) in enumerate(self.pts):
            end = self.pts[i + 1][0] if i + 1 < len(self.pts) else upto + 1.0
            step = self.bar_len(sig)
            b = b0
            while b < end - 1e-9 and b <= upto + 1e-9:
                out.append((b, n, sig))
                n += 1
                b += step
        return out

    def where(self, beat: float):
        """(bar, beat in the bar, both from 1) of a beat."""
        bar, start, sig = 1, 0.0, self.pts[0][1]
        for b, n, sg in self.bars(beat):
            bar, start, sig = n, b, sg
        unit = 4.0 / int(sig[1])                      # a beat of this signature, in quarter notes
        return bar, int((beat - start) / unit + 1e-6) + 1


# ------------------------------------------------------------------------------------------------ envelopes and waves
def adsr(n: int, sr: int, a: float, d: float, s: float, r: float, held: int) -> np.ndarray:
    """An envelope n samples long: attack, decay to sustain while held, then release from wherever it got to."""
    env = np.empty(n, np.float32)
    held = max(1, min(held, n))
    na, nd = max(1, int(a * sr)), max(1, int(d * sr))
    t = np.arange(held, dtype=np.float32)
    on = np.where(t < na, t / na, s + (1 - s) * np.exp(-(t - na) / (nd / 4.0)))
    env[:held] = on
    level = float(on[-1])
    nr = n - held
    if nr > 0:
        env[held:] = level * np.exp(-np.arange(nr, dtype=np.float32) / max(1.0, r * sr / 5.0))
    return env


def polyblep(phase: np.ndarray, dt: float) -> np.ndarray:
    out = np.zeros_like(phase)
    lo = phase < dt
    x = phase[lo] / dt
    out[lo] = x + x - x * x - 1
    hi = phase > 1 - dt
    x = (phase[hi] - 1) / dt
    out[hi] = x * x + x + x + 1
    return out


def oscillator(kind: str, f: float, n: int, sr: int, start_phase: float = 0.0) -> np.ndarray:
    dt = f / sr
    phase = (start_phase + dt * np.arange(n, dtype=np.float64)) % 1.0
    if kind == "sine":
        return np.sin(2 * np.pi * phase).astype(np.float32)
    if kind == "triangle":
        return (4 * np.abs(phase - 0.5) - 1).astype(np.float32)
    if kind == "square":
        sq = np.where(phase < 0.5, 1.0, -1.0) + polyblep(phase, dt) - polyblep((phase + 0.5) % 1.0, dt)
        return sq.astype(np.float32)
    saw = 2 * phase - 1 - polyblep(phase, dt)
    return saw.astype(np.float32)


def biquad(kind: str, f: float, q: float = 0.707, gain_db: float = 0.0, sr: int = SR):
    """RBJ cookbook biquad coefficients (b, a)."""
    f = max(10.0, min(f, sr * 0.45))
    w = 2 * math.pi * f / sr
    cw, sw = math.cos(w), math.sin(w)
    alpha = sw / (2 * max(0.05, q))
    A = 10 ** (gain_db / 40)
    if kind == "lowpass":
        b = [(1 - cw) / 2, 1 - cw, (1 - cw) / 2]
        a = [1 + alpha, -2 * cw, 1 - alpha]
    elif kind == "highpass":
        b = [(1 + cw) / 2, -(1 + cw), (1 + cw) / 2]
        a = [1 + alpha, -2 * cw, 1 - alpha]
    elif kind == "bandpass":
        b = [alpha, 0, -alpha]
        a = [1 + alpha, -2 * cw, 1 - alpha]
    elif kind == "peak":
        b = [1 + alpha * A, -2 * cw, 1 - alpha * A]
        a = [1 + alpha / A, -2 * cw, 1 - alpha / A]
    elif kind == "lowshelf":
        sq = 2 * math.sqrt(A) * alpha
        b = [A * ((A + 1) - (A - 1) * cw + sq), 2 * A * ((A - 1) - (A + 1) * cw), A * ((A + 1) - (A - 1) * cw - sq)]
        a = [(A + 1) + (A - 1) * cw + sq, -2 * ((A - 1) + (A + 1) * cw), (A + 1) + (A - 1) * cw - sq]
    else:                                                      # highshelf
        sq = 2 * math.sqrt(A) * alpha
        b = [A * ((A + 1) + (A - 1) * cw + sq), -2 * A * ((A - 1) + (A + 1) * cw), A * ((A + 1) + (A - 1) * cw - sq)]
        a = [(A + 1) - (A - 1) * cw + sq, 2 * ((A - 1) - (A + 1) * cw), (A + 1) - (A - 1) * cw - sq]
    return np.array(b) / a[0], np.array(a) / a[0]


def filt(x: np.ndarray, kind: str, f: float, q: float = 0.707) -> np.ndarray:
    b, a = biquad(kind, f, q)
    return lfilter(b, a, x).astype(np.float32)


# ------------------------------------------------------------------------------------------------ instruments
INSTRUMENTS = {
    # name, family, how it's made, its sound
    "grand": {"name": "Grand Piano", "family": "Keyboards", "engine": "gm", "program": 0, "fallback": "epiano"},
    "bright": {"name": "Bright Piano", "family": "Keyboards", "engine": "gm", "program": 1, "fallback": "epiano"},
    "epiano": {"name": "Electric Piano", "family": "Keyboards", "engine": "fm", "ratio": 1.0, "index": 3.2, "idecay": 1.2, "attack": 0.002, "decay": 1.6, "sustain": 0.25, "release": 0.4},
    "organ": {"name": "Rock Organ", "family": "Keyboards", "engine": "organ", "bars": [0.8, 1.0, 0.6, 0.0, 0.5, 0.0, 0.3, 0.2], "attack": 0.004, "decay": 0.1, "sustain": 1.0, "release": 0.06},
    "pad": {"name": "Warm Pad", "family": "Synths", "engine": "sub", "osc": "saw", "voices": 3, "detune": 14, "attack": 0.5, "decay": 0.8, "sustain": 0.85, "release": 1.4,
            "cutoff": 1400, "env": 1600, "res": 0.9, "octave": 0},
    "strings": {"name": "Strings", "family": "Orchestral", "engine": "gm", "program": 48, "fallback": "pad"},
    "lead": {"name": "Bright Lead", "family": "Synths", "engine": "sub", "osc": "square", "voices": 2, "detune": 8, "attack": 0.004, "decay": 0.25, "sustain": 0.7, "release": 0.2,
             "cutoff": 2600, "env": 4200, "res": 1.4, "octave": 0},
    "bass": {"name": "Deep Bass", "family": "Bass", "engine": "sub", "osc": "saw", "voices": 1, "detune": 0, "sub": 0.6, "attack": 0.003, "decay": 0.3, "sustain": 0.5, "release": 0.12,
             "cutoff": 380, "env": 1500, "res": 1.1, "octave": 0},
    "fingered": {"name": "Fingered Bass", "family": "Bass", "engine": "gm", "program": 33, "fallback": "bass"},
    "pluck": {"name": "Plucked Synth", "family": "Synths", "engine": "pluck", "damp": 0.996, "bright": 0.6, "release": 0.25},
    "guitar": {"name": "Acoustic Guitar", "family": "Guitar", "engine": "gm", "program": 25, "fallback": "pluck"},
    "brass": {"name": "Brass", "family": "Orchestral", "engine": "gm", "program": 61, "fallback": "lead"},
    "drums": {"name": "Studio Kit", "family": "Drums", "engine": "kit", "kit": "studio"},
    "electronic": {"name": "Electronic Kit", "family": "Drums", "engine": "kit", "kit": "electronic"},
    "vintage": {"name": "Vintage Kit", "family": "Drums", "engine": "kit", "kit": "vintage"},
    "sampler": {"name": "Sampler", "family": "Sampler", "engine": "sampler", "file": "", "root": 60, "mode": "held", "attack": 0.002, "release": 0.15,
                "start": 0.0, "end": 1.0, "tune": 0.0},
}
SMART = {   # the Smart Controls each kind of instrument has: [key, name, low, high]
    "sub": [["cutoff", "Brightness", 120, 9000], ["res", "Resonance", 0.5, 6], ["attack", "Attack", 0.001, 2.0], ["release", "Release", 0.02, 4.0], ["detune", "Width", 0, 40]],
    "fm": [["index", "Bark", 0.2, 8], ["idecay", "Ring", 0.1, 4], ["decay", "Sustain", 0.2, 4], ["release", "Release", 0.05, 2]],
    "organ": [["bar0", "Sub", 0, 1], ["bar1", "Body", 0, 1], ["bar2", "Octave", 0, 1], ["bar4", "Twelfth", 0, 1], ["bar6", "Sparkle", 0, 1]],
    "pluck": [["damp", "Sustain", 0.98, 0.9995], ["bright", "Brightness", 0.1, 1.0], ["release", "Release", 0.05, 1.5]],
    "gm": [["tone", "Tone", -1, 1], ["release", "Release", 0.05, 2.0]],
    "kit": [["tune", "Tuning", -6, 6], ["decay", "Length", 0.4, 1.8], ["punch", "Punch", 0, 1]],
    "sampler": [["start", "Start", 0, 0.95], ["end", "End", 0.05, 1], ["attack", "Attack", 0.001, 1.0], ["release", "Release", 0.01, 3.0], ["tune", "Fine tune", -1, 1]],
}


def settings(inst: dict) -> dict:
    """An instrument's sound: its kind's defaults with the track's own changes over them."""
    base = dict(INSTRUMENTS.get(inst.get("id", "grand"), INSTRUMENTS["grand"]))
    base.update({k: v for k, v in inst.items() if k != "id"})
    return base


def soundfont() -> str:
    return next((f for f in SOUNDFONTS if os.path.isfile(f)), "")


_GM = {}
_GM_LOCK = threading.Lock()


def gm_samples(program: int) -> dict:
    """Every note of a General MIDI instrument, played once by FluidSynth into one file and cut into notes:
    {pitch: mono float32}. Cached on disk. {} when there's no FluidSynth or SoundFont."""
    if program in _GM:
        return _GM[program]
    with _GM_LOCK:                                             # two renders at once: one makes it, the other waits
        return _gm_samples(program)


def _gm_samples(program: int) -> dict:
    if program in _GM:
        return _GM[program]
    sf = soundfont()
    if not sf or not shutil.which("fluidsynth"):
        _GM[program] = {}
        return {}
    CACHE.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha1(f"{sf}|{os.path.getsize(sf)}|{program}|v2".encode()).hexdigest()[:16]
    npz = CACHE / f"gm-{program}-{key}.npz"
    if npz.exists():
        try:
            data = np.load(npz)
            _GM[program] = {int(k): data[k] for k in data.files}
            return _GM[program]
        except (OSError, ValueError, EOFError, zipfile.BadZipFile):   # half-written, or damaged: made again
            npz.unlink(missing_ok=True)
    pitches = list(range(21, 109, 3))                          # every third key: the rest are tuned from neighbours
    hold, gap = 2.0, 3.0
    notes = [(i * gap, hold, p, 100) for i, p in enumerate(pitches)]
    mid = CACHE / f"gm-{program}.{os.getpid()}.{threading.get_ident()}.mid"     # (each process its own: never another's half)
    wav = mid.with_suffix(".wav")
    try:
        mid.write_bytes(write_midi([{"channel": 0, "program": program, "notes": notes}], 120.0, (4, 4), in_seconds=True))
        done = subprocess.run(["fluidsynth", "-ni", "-g", "0.8", "-r", str(SR), "-F", str(wav), sf, str(mid)], capture_output=True, timeout=300)
        if done.returncode != 0:                                # a failed render isn't cached as the instrument
            raise OSError("fluidsynth couldn't render the instrument")
        audio = read_wav(str(wav)).mean(axis=1)
    except (OSError, subprocess.SubprocessError, ValueError, struct.error):
        mid.unlink(missing_ok=True)
        wav.unlink(missing_ok=True)
        _GM[program] = {}
        return {}
    out = {}
    for i, p in enumerate(pitches):
        a = int(i * gap * SR)
        seg = audio[a:a + int(gap * SR)].astype(np.float32)
        if seg.size:
            out[p] = seg
    try:
        tmp = CACHE / f"gm-{program}-{key}.{os.getpid()}.tmp.npz"       # whole, or not there at all
        np.savez_compressed(tmp, **{str(k): v for k, v in out.items()})
        os.replace(tmp, npz)
    except OSError:
        pass
    mid.unlink(missing_ok=True)
    wav.unlink(missing_ok=True)
    _GM[program] = out
    return out


_WARMING = set()


def gm_ready(program: int) -> bool:
    """Are this General MIDI instrument's notes made (or known not to be possible)? Then a note costs nothing."""
    return program in _GM


def warm_gm(program: int) -> None:
    """Make an instrument's notes in the background: the first time, FluidSynth takes two to seven seconds, which a key
    pressed live must never wait for. Cheap when they're made or being made."""
    if program in _GM or program in _WARMING:
        return
    _WARMING.add(program)

    def run():
        try:
            gm_samples(program)
        except Exception:                                    # noqa: BLE001  (a stand-in plays until it works)
            pass
        finally:
            _WARMING.discard(program)
    threading.Thread(target=run, daemon=True, name=f"tempo-gm-{program}").start()


def warm_instruments(insts) -> None:
    """Every General MIDI instrument a song uses, made in the background (a song opened, a track's instrument changed)."""
    for inst in insts:
        s = settings(inst or {"id": "grand"})
        if (inst or {}).get("id") != "plugin" and s.get("engine") == "gm":
            warm_gm(int(s.get("program", 0)))


def live_note(inst: dict, pitch: int, vel: int, dur: float, base: Path = None) -> np.ndarray:
    """instrument_note for a key pressed now. It never waits for an instrument still being made: until its notes are
    ready the key plays the instrument's own stand-in (the piano's is the electric piano), and making them starts."""
    inst = inst or {"id": "grand"}
    s = settings(inst)
    if inst.get("id") != "plugin" and s.get("engine") == "gm" and not gm_ready(int(s.get("program", 0))):
        warm_gm(int(s.get("program", 0)))
        return synth_note(dict(INSTRUMENTS[s.get("fallback", "epiano")]), pitch, vel, dur)
    return instrument_note(inst, pitch, vel, dur, base)


def resample(x: np.ndarray, ratio: float) -> np.ndarray:
    """x played `ratio` times faster (linear interpolation: fine across a few semitones)."""
    n = int(len(x) / ratio)
    if n < 2:
        return x[:1]
    pos = np.arange(n) * ratio
    i = pos.astype(np.int64)
    frac = (pos - i).astype(np.float32)
    i = np.minimum(i, len(x) - 2)
    return x[i] * (1 - frac) + x[i + 1] * frac


def gm_note(s: dict, pitch: int, vel: int, dur: float, sr: int = SR) -> np.ndarray:
    samples = gm_samples(int(s.get("program", 0)))
    if not samples:
        return synth_note(dict(INSTRUMENTS[s.get("fallback", "epiano")]), pitch, vel, dur, sr)
    near = min(samples, key=lambda p: abs(p - pitch))
    x = resample(samples[near], 2 ** ((pitch - near) / 12)) if near != pitch else samples[near]
    rel = float(s.get("release", 0.3))
    n = min(len(x), int((dur + rel) * sr))
    x = x[:n].copy()
    held = min(n, int(dur * sr))
    if n > held:
        x[held:] *= np.exp(-np.arange(n - held, dtype=np.float32) / max(1.0, rel * sr / 5.0))
    tone = float(s.get("tone", 0))
    if tone < -0.01:
        x = filt(x, "lowpass", 800 + (1 + tone) * 12000)
    elif tone > 0.01:
        x = x + tone * 0.6 * filt(x, "highpass", 2500)
    return (x * (vel / 100.0) ** 1.2).astype(np.float32)


def synth_note(s: dict, pitch: int, vel: int, dur: float, sr: int = SR) -> np.ndarray:
    """One note from a synthesiser, with its release tail. Mono float32."""
    eng = s.get("engine", "sub")
    if eng == "gm":
        return gm_note(s, pitch, vel, dur, sr)
    rel = float(s.get("release", 0.2))
    n = max(16, int((dur + rel) * sr))
    held = int(dur * sr)
    amp = (vel / 127.0) ** 1.3
    f = freq(pitch + 12 * int(s.get("octave", 0)))
    if eng == "fm":
        t = np.arange(n, dtype=np.float32) / sr
        index = float(s.get("index", 3)) * (0.4 + vel / 127) * np.exp(-t / max(0.05, float(s.get("idecay", 1.0))))
        y = np.sin(2 * np.pi * f * t + index * np.sin(2 * np.pi * f * float(s.get("ratio", 1.0)) * t))
        y += 0.25 * np.sin(2 * np.pi * f * 2 * t) * np.exp(-t * 3)
        env = adsr(n, sr, float(s.get("attack", 0.002)), float(s.get("decay", 1.5)), float(s.get("sustain", 0.25)), rel, held)
        return (y * env * amp * 0.5).astype(np.float32)
    if eng == "organ":
        t = np.arange(n, dtype=np.float32) / sr
        bars = list(s.get("bars", [0.8, 1, 0.6, 0, 0.5, 0, 0.3, 0.2]))
        for k in range(8):
            if f"bar{k}" in s:
                bars[k] = float(s[f"bar{k}"])
        ratios = [0.5, 1, 2, 3, 4, 5, 6, 8]
        y = sum(b * np.sin(2 * np.pi * f * r * t) for b, r in zip(bars, ratios) if b > 0 and f * r < sr / 2)
        env = adsr(n, sr, float(s.get("attack", 0.004)), 0.1, 1.0, rel, held)
        return (y * env * amp * 0.22 * (1 + 0.04 * np.sin(2 * np.pi * 6.0 * t))).astype(np.float32)
    if eng == "pluck":
        period = max(2, int(round(sr / f)))
        noise = np.random.default_rng(pitch * 7 + vel).uniform(-1, 1, period).astype(np.float32)
        noise = filt(noise, "lowpass", 1500 + float(s.get("bright", 0.6)) * 12000)
        damp = float(s.get("damp", 0.996))
        out = np.zeros(n + period, np.float32)
        out[:period] = noise
        k = period
        while k < n:                                           # Karplus-Strong, a period at a time
            m = min(period, n - k)
            prev = out[k - period:k - period + m + 1]
            out[k:k + m] = damp * 0.5 * (prev[:m] + prev[1:m + 1] if len(prev) > m else prev[:m] * 2)
            k += m
        y = out[:n]
        if n > held:
            y[held:] *= np.exp(-np.arange(n - held, dtype=np.float32) / max(1.0, rel * sr / 5.0))
        return (y * amp * 0.8).astype(np.float32)
    # subtractive: detuned oscillators (and a sub), a filter that opens with the envelope
    voices = max(1, int(s.get("voices", 1)))
    det = float(s.get("detune", 0))
    y = np.zeros(n, np.float32)
    rng = np.random.default_rng(pitch)
    for v in range(voices):
        cents = 0 if voices == 1 else det * (2 * v / (voices - 1) - 1)
        y += oscillator(s.get("osc", "saw"), f * 2 ** (cents / 1200), n, sr, rng.random())
    y /= voices ** 0.7
    if float(s.get("sub", 0)) > 0:
        y += float(s["sub"]) * oscillator("sine", f / 2, n, sr)
    env = adsr(n, sr, float(s.get("attack", 0.01)), float(s.get("decay", 0.3)), float(s.get("sustain", 0.7)), rel, held)
    fenv = adsr(n, sr, float(s.get("attack", 0.01)) * 0.6, float(s.get("decay", 0.3)), 0.25, rel, held)
    cut = float(s.get("cutoff", 2000))
    q = float(s.get("res", 0.9))
    closed = filt(y, "lowpass", cut, q)
    opened = filt(y, "lowpass", min(sr * 0.45, cut + float(s.get("env", 1500)) * (0.5 + vel / 254)), q)
    y = closed + (opened - closed) * fenv                     # the filter envelope, as a blend
    return (y * env * amp * 0.45).astype(np.float32)


# ---- the drum kit
_KITS = {}


def _decay(n: int, secs: float) -> np.ndarray:
    return np.exp(-np.arange(n, dtype=np.float32) / (secs * SR / 5.0))


def drum_sound(kit: str, pitch: int, tune: float = 0.0, length: float = 1.0, punch: float = 0.5) -> np.ndarray:
    """One drum of a kit, made from sines and noise."""
    key = (kit, pitch, round(tune, 2), round(length, 2), round(punch, 2))
    if key in _KITS:
        return _KITS[key]
    rng = np.random.default_rng(pitch * 31 + len(kit))
    tf = 2 ** (tune / 12)
    L = length
    elec, vint = kit == "electronic", kit == "vintage"

    def tone(f0, f1, secs, sweep=0.04):
        n = int(secs * SR)
        t = np.arange(n, dtype=np.float32) / SR
        fr = (f1 + (f0 - f1) * np.exp(-t / sweep)) * tf
        return np.sin(2 * np.pi * np.cumsum(fr) / SR).astype(np.float32), n

    def noise(secs):
        n = int(secs * SR)
        return rng.uniform(-1, 1, n).astype(np.float32), n
    if pitch in (35, 36):
        y, n = tone(160 if not elec else 120, 48 if not elec else 42, (0.45 if not elec else 1.1) * L, 0.035 if not elec else 0.06)
        y = y * _decay(n, (0.42 if not elec else 1.0) * L)
        click, m = noise(0.006)
        y[:m] += click * (0.3 + 0.5 * punch)
        if elec:
            y = np.tanh(y * (1.5 + punch * 2)) / np.tanh(1.5 + punch * 2)
        y *= 1.0
    elif pitch in (38, 40):
        body, n = tone(220, 180, 0.2 * L, 0.02)
        nz, _ = noise(0.25 * L)
        nz = filt(nz, "bandpass", 3500 if not vint else 2200, 0.7)
        nz = nz[:n] if len(nz) >= n else np.pad(nz, (0, n - len(nz)))
        y = body * _decay(n, 0.12 * L) * (0.6 if not elec else 0.4) + nz * _decay(n, 0.22 * L) * (0.9 + 0.5 * punch)
    elif pitch == 37:
        y, n = tone(800, 600, 0.05)
        y = y * _decay(n, 0.04)
        y += filt(noise(0.05)[0], "highpass", 2000) * _decay(n, 0.02) * 0.6
    elif pitch == 39:
        nz, n = noise(0.3 * L)
        nz = filt(nz, "bandpass", 1500, 1.2)
        env = np.zeros(n, np.float32)
        for k, off in enumerate((0, 0.011, 0.023, 0.034)):
            a = int(off * SR)
            env[a:] += _decay(n - a, 0.012 if k < 3 else 0.2 * L)
        y = nz * env * 2.5
    elif pitch in (42, 44, 46):
        secs = {42: 0.07, 44: 0.05, 46: 0.45}[pitch] * L
        nz, n = noise(secs)
        if not vint:                                          # metallic: square partials over noise
            t = np.arange(n, dtype=np.float32) / SR
            metal = sum(np.sign(np.sin(2 * np.pi * f * tf * t)) for f in (205, 304, 369, 522, 540, 800)) / 6
            nz = 0.6 * nz + 0.6 * metal
        y = filt(filt(nz, "highpass", 7000 if not vint else 5000), "highpass", 6000) * _decay(n, secs * 0.9) * 0.9
    elif pitch in (41, 43, 45, 47, 48, 50):
        f0 = {41: 90, 43: 105, 45: 125, 47: 145, 48: 170, 50: 200}[pitch]
        y, n = tone(f0 * 1.6, f0, 0.5 * L, 0.05)
        y = y * _decay(n, 0.4 * L) + filt(noise(0.5 * L)[0][:n], "lowpass", 2000) * _decay(n, 0.05) * 0.2
    elif pitch in (49, 57, 51, 53):
        secs = (2.2 if pitch in (49, 57) else 1.4) * L
        nz, n = noise(secs)
        t = np.arange(n, dtype=np.float32) / SR
        partials = (340, 510, 777, 1045, 1430, 2210) if pitch in (49, 57) else (530, 820, 1270, 2110, 3170)
        metal = sum(np.sin(2 * np.pi * f * tf * t + k) for k, f in enumerate(partials)) / len(partials)
        mix = (0.75 * nz + 0.5 * metal) if pitch in (49, 57) else (0.3 * nz + 0.8 * metal)
        y = filt(mix, "highpass", 3000 if pitch in (49, 57) else 2000) * _decay(n, secs * (0.8 if pitch in (49, 57) else 0.6)) * 0.55
        if pitch == 53:
            y = y * 0.6 + np.sin(2 * np.pi * 2400 * tf * t) * _decay(n, 0.6) * 0.3
    elif pitch == 54:
        nz, n = noise(0.25)
        y = filt(nz, "highpass", 6000) * _decay(n, 0.18) * 0.7
    elif pitch == 56:
        n = int(0.3 * SR)
        t = np.arange(n, dtype=np.float32) / SR
        y = (np.sign(np.sin(2 * np.pi * 562 * tf * t)) + np.sign(np.sin(2 * np.pi * 845 * tf * t))) * 0.25
        y = filt(y, "bandpass", 900, 1.5) * _decay(n, 0.2) * 1.5
    elif pitch == 70:
        nz, n = noise(0.12)
        y = filt(nz, "highpass", 5000) * np.sin(np.linspace(0, np.pi, n)).astype(np.float32) * 0.6
    elif pitch == 75:
        y, n = tone(2500, 2500, 0.06)
        y = y * _decay(n, 0.04)
    else:
        y, n = tone(freq(pitch), freq(pitch), 0.3)
        y = y * _decay(n, 0.2)
    if vint:
        y = filt(y, "lowpass", 7000)
        y = np.tanh(y * 1.4) / np.tanh(1.4)
    y = np.asarray(y, np.float32) * 0.8
    _KITS[key] = y
    return y


_PLUGIN_NOTES = {}


def plugin_note(inst: dict, pitch: int, vel: int, dur: float) -> np.ndarray:
    """A plugin instrument's note, stereo; kept, as the keyboard asks for the same notes again and again."""
    key = json.dumps([inst.get("uri"), inst.get("params"), int(pitch), int(vel) // 8, round(dur, 2)], sort_keys=True)
    a = _PLUGIN_NOTES.get(key)
    if a is None:
        a = lv2.render_notes(inst.get("uri", ""), inst.get("params") or {}, [[0.0, dur, int(pitch), int(vel)]], dur, tail=2.5) \
            if lv2 is not None else np.zeros((int(dur * SR), 2), np.float32)
        if len(_PLUGIN_NOTES) > 256:
            _PLUGIN_NOTES.clear()
        _PLUGIN_NOTES[key] = a
    return a


def instrument_note(inst: dict, pitch: int, vel: int, dur: float, base: Path = None) -> np.ndarray:
    if inst.get("id") == "plugin":
        return plugin_note(inst, pitch, vel, dur)
    s = settings(inst)
    if s.get("engine") == "kit":
        pad = (s.get("pads") or {}).get(str(pitch))
        if pad:                                                # a sound of your own on this pad
            x = sample_mono(pad, base)
            if x.size:
                tune = float(s.get("tune", 0))
                x = resample(x, 2 ** (tune / 12)) if abs(tune) > 0.01 else x
                return (x * (vel / 110.0)).astype(np.float32)
        return drum_sound(s.get("kit", "studio"), pitch, float(s.get("tune", 0)), float(s.get("decay", 1.0)), float(s.get("punch", 0.5))) * (vel / 110.0)
    if s.get("engine") == "sampler":
        return sampler_note(s, pitch, vel, dur, base)
    return synth_note(s, pitch, vel, dur)


# ---- the sampler: any sound across the keys
_SAMPLES = {}


SOUND_FILES = (".wav", ".wave", ".flac", ".mp3", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".aif", ".aiff", ".wma", ".mka",
               ".webm", ".caf", ".ac3", ".aifc", ".w64", ".mp4", ".mov", ".mkv", ".avi", ".m4v", ".mpg", ".mpeg")   # (a film's sound too)


def resolve(path: str, base: Path = None) -> str:
    """A sound a song names, as a path to read: inside the song's folder when it's given there ("audio/take.wav"),
    never out of it by "..": "" for one that would be. One named in full (a sound dropped in from elsewhere) is read
    only if it's a sound file by its name. (A song from someone else could name any file this account can read, and
    it was rendered into the mix and any export as noise: a way to carry a file out.)"""
    if not path:
        return path
    if base is not None and not os.path.isabs(path):
        root = os.path.normpath(str(base))
        full = os.path.normpath(os.path.join(root, path))
        return full if full == root or full.startswith(root + os.sep) else ""
    return path if os.path.splitext(path)[1].lower() in SOUND_FILES else ""


def sample_mono(path: str, base: Path = None) -> np.ndarray:
    full = resolve(path, base)
    try:
        st = os.stat(full)
    except OSError:
        return np.zeros(0, np.float32)
    key = (full, st.st_mtime, st.st_size)
    if key not in _SAMPLES:
        a = load_audio(full)
        _SAMPLES[key] = a.mean(axis=1).astype(np.float32) if a.size else np.zeros(0, np.float32)
    return _SAMPLES[key]


def detect_pitch(x: np.ndarray, sr: int = SR) -> float:
    """The note a sound plays (as a MIDI pitch with a fraction), from its loudest steady part: the difference
    function of YIN, its first dip under a threshold, refined between samples. 0 when there's no clear pitch."""
    if x.size < sr // 20:
        return 0.0
    win = int(0.12 * sr)                                       # long enough for a few periods of a low bass note
    hop = win // 2
    if x.size > win:
        energy = np.array([float((x[k:k + win] ** 2).mean()) for k in range(0, x.size - win, hop)])
        k0 = int(np.argmax(energy)) * hop
    else:
        k0 = 0
    seg = x[k0:k0 + win].astype(np.float64)
    seg = seg - seg.mean()
    W = len(seg) // 2
    if W < 64 or not np.any(seg):
        return 0.0
    tau_min, tau_max = int(sr / 1500), min(W - 1, int(sr / 40))
    nfft = 1
    while nfft < 2 * len(seg):
        nfft *= 2
    F = np.fft.rfft(seg, nfft)
    A = np.fft.rfft(seg[:W], nfft)
    ac = np.fft.irfft(F * np.conj(A), nfft)[:W + 1]            # sum over the first W samples of x[j] x[j + tau]
    cs = np.cumsum(np.concatenate([[0.0], seg ** 2]))
    taus = np.arange(W + 1)
    d = cs[W] - cs[0] + (cs[taus + W] - cs[taus]) - 2 * ac                  # the difference function
    d[0] = 0
    cmnd = np.ones_like(d)
    run = np.cumsum(d[1:])
    cmnd[1:] = d[1:] * np.arange(1, W + 1) / np.maximum(run, 1e-12)
    tau = 0
    for t in range(tau_min, tau_max):
        if cmnd[t] < 0.15:
            while t + 1 < tau_max and cmnd[t + 1] < cmnd[t]:
                t += 1
            tau = t
            break
    if tau == 0:
        t = tau_min + int(np.argmin(cmnd[tau_min:tau_max]))
        if cmnd[t] > 0.4:
            return 0.0
        tau = t
    a, b, c = cmnd[tau - 1], cmnd[tau], cmnd[tau + 1] if tau + 1 < len(cmnd) else cmnd[tau]
    shift = 0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) != 0 else 0.0
    f0 = sr / (tau + shift)
    return 69 + 12 * math.log2(f0 / 440.0)


def sampler_note(s: dict, pitch: int, vel: int, dur: float, base: Path = None) -> np.ndarray:
    """The sample played at `pitch`: tuned from its root, trimmed to its start and end, held for the note (and
    let go with the release) or played to its end in one shot."""
    x = sample_mono(s.get("file", ""), base)
    if not x.size:
        return np.zeros(16, np.float32)
    a, b = float(s.get("start", 0)), float(s.get("end", 1))
    x = x[int(len(x) * max(0.0, min(a, 0.99))):max(int(len(x) * max(a + 0.01, min(1.0, b))), 2)]
    ratio = 2 ** ((pitch - float(s.get("root", 60)) + float(s.get("tune", 0))) / 12)
    y = resample(x, ratio) if abs(ratio - 1) > 1e-4 else x.copy()
    y = y.astype(np.float32)
    att = int(float(s.get("attack", 0.002)) * SR)
    if att > 1:
        y[:att] *= np.linspace(0, 1, min(att, len(y)), dtype=np.float32)[:len(y[:att])]
    if s.get("mode", "held") == "held":
        rel = float(s.get("release", 0.15))
        held = int(dur * SR)
        n = min(len(y), held + int(rel * SR))
        y = y[:n]
        if n > held:
            y[held:] *= np.linspace(1, 0, n - held, dtype=np.float32)
    return (y * (vel / 100.0) ** 1.2).astype(np.float32)


# ---- MIDI effects: chords and the arpeggiator, between the notes and the instrument
CHORD_SHAPES = {"major": [0, 4, 7], "minor": [0, 3, 7], "power": [0, 7, 12], "sus": [0, 5, 7], "seventh": [0, 4, 7, 10], "octaves": [0, 12]}
ARP_MODES = {"up": "Up", "down": "Down", "updown": "Up and down", "played": "As played", "random": "Random"}


def apply_midi_fx(notes: list, mfx: dict, length: float, key: int = 0, mode: str = "major") -> list:
    """Notes after the track's MIDI effects. `chord` turns each note into a chord (a fixed shape, or "key": the
    chord of the song's key that note starts); `arp` plays what's held one note at a time at `rate` beats, over
    `octaves`, each `gate` of a step long."""
    mfx = mfx or {}
    ch = mfx.get("chord") or {}
    if ch.get("on"):
        out = []
        scale = SCALES.get(mode, SCALES["major"])
        for n in notes:
            p = int(n["p"])
            if ch.get("shape", "major") == "key":
                deg = (p - key) % 12
                k = min(range(7), key=lambda i: abs(scale[i] - deg))      # the nearest step of the scale
                ivs = [0] + [(scale[(k + j) % 7] + 12 * ((k + j) // 7)) - scale[k] for j in (2, 4)]
            else:
                ivs = CHORD_SHAPES.get(ch.get("shape", "major"), [0, 4, 7])
            out += [dict(n, p=p + iv) for iv in ivs if 0 <= p + iv < 128]
        notes = out
    arp = mfx.get("arp") or {}
    if arp.get("on") and notes:
        rate = max(1 / 16, float(arp.get("rate", 0.25)))
        octs = max(1, min(4, int(arp.get("octaves", 1))))
        gate = max(0.05, min(1.0, float(arp.get("gate", 0.8))))
        order = arp.get("mode", "up")
        rng = np.random.default_rng(int(arp.get("seed", 3)))
        out, step, last = [], 0, ()
        t = 0.0
        while t < length - 1e-6:
            held = [n for n in notes if float(n["t"]) <= t + 1e-6 < float(n["t"]) + float(n["d"])]
            if held:
                key_set = tuple(sorted(int(n["p"]) for n in held))
                if not last:
                    step = 0
                last = key_set
                if order == "played":
                    base = [int(n["p"]) for n in sorted(held, key=lambda q: (float(q["t"]), int(q["p"])))]
                else:
                    base = sorted({int(n["p"]) for n in held})
                pat = [p + 12 * o for o in range(octs) for p in base]
                if order == "down":
                    pat = pat[::-1]
                elif order == "updown" and len(pat) > 2:
                    pat = pat + pat[-2:0:-1]
                p = int(rng.choice(pat)) if order == "random" else pat[step % len(pat)]
                vel = max(int(n.get("v", 100)) for n in held)
                if p < 128:
                    out.append({"t": round(t, 4), "d": round(rate * gate, 4), "p": p, "v": vel})
                step += 1
            else:
                last = ()
            t += rate
        notes = out
    return notes


# ------------------------------------------------------------------------------------------------ regions to audio
_REGIONS = {}


def region_key(region: dict, inst: dict, tempo: float, extra=None) -> str:
    return hashlib.sha1(json.dumps([region.get("notes"), region.get("length"), inst, tempo, region.get("kind"), extra,
                                    region.get("groove"), region.get("cc"), region.get("id") if (region.get("groove") or {}).get("humanize") else None],
                                   sort_keys=True).encode()).hexdigest()


# ---- groove and controllers
BEND_RANGE = 2.0                                      # semitones a full pitch bend goes, as on most keyboards
VIBRATO = (5.5, 0.6)                                  # the mod wheel's vibrato at full: Hz, semitones


def groove_notes(notes: list, region: dict) -> list:
    """A region's notes as its groove plays them: swing (the off-beats of the grid late: 50% straight, 66% triplets,
    75% dotted) and humanising (timing and strength a little off, the same each time it plays)."""
    g = region.get("groove") or {}
    pct = max(50.0, min(75.0, float(g.get("swing", 50))))
    grid = float(g.get("swingGrid", 0.5))
    hum = max(0.0, min(1.0, float(g.get("humanize", 0))))
    if pct <= 50.01 and hum <= 0:
        return notes
    import random
    rnd = random.Random(f"{region.get('id', '')}:{g.get('seed', 0)}")
    out = []
    for n in notes:
        n = dict(n)
        t = float(n["t"])
        k = round(t / grid)
        if pct > 50.01 and k % 2 == 1 and abs(t - k * grid) < grid * 0.12:
            t += grid * (2 * pct / 100 - 1)
        if hum > 0:
            t += rnd.gauss(0, 0.022 * hum)
            n["v"] = int(max(1, min(127, int(n.get("v", 100)) + rnd.gauss(0, 9 * hum))))
        n["t"] = max(0.0, t)
        out.append(n)
    return out


def control_curve(points: list, beats, default: float = 0.0, step: bool = False) -> np.ndarray:
    """A controller drawn in a region ([[beat, value]]) at the given beats: lines between points (steps for the
    pedal), held before the first and after the last."""
    beats = np.asarray(beats, np.float64)
    if not points:
        return np.full(beats.shape, default)
    pts = sorted(points)
    xs, ys = np.array([p[0] for p in pts], np.float64), np.array([p[1] for p in pts], np.float64)
    if step:
        idx = np.searchsorted(xs, beats, side="right") - 1
        return np.where(idx >= 0, ys[np.clip(idx, 0, len(ys) - 1)], default)
    return np.interp(beats, xs, ys)


def sustained(notes: list, pedal: list, length: float) -> list:
    """Notes held by the sustain pedal: one let go while it's down sounds on until it comes up."""
    if not pedal:
        return notes
    pts = sorted(pedal)
    out = []
    for n in notes:
        end = float(n["t"]) + float(n["d"])
        down = [v for b, v in pts if b <= end]
        if down and down[-1] > 0.5:
            up = next((b for b, v in pts if b > end and v <= 0.5), length)
            n = dict(n, d=max(float(n["d"]), up - float(n["t"])))
        out.append(n)
    return out


def bend_note(a: np.ndarray, t_beat: float, clock, cc: dict) -> np.ndarray:
    """A note bent and shaken as it plays (pitch bend, the mod wheel's vibrato), by reading it faster and slower."""
    n = len(a)
    if n < 2:
        return a
    s0 = clock(t_beat)
    step = 64                                         # worked out every 64 samples, smoothed between
    secs = s0 + np.arange(0, n + step, step) / SR
    # the beats those moments fall on (the region's clock is monotonic: inverted by interpolation)
    probe = np.linspace(0, max(1.0, t_beat + 64), 512)
    probe_s = np.array([clock(b) for b in probe])
    beats = np.interp(secs, probe_s, probe)
    semis = control_curve(cc.get("bend") or [], beats) * BEND_RANGE
    mod = control_curve(cc.get("mod") or [], beats)
    if np.any(mod > 0):
        semis = semis + mod * VIBRATO[1] * np.sin(2 * np.pi * VIBRATO[0] * (secs - s0))
    if not np.any(np.abs(semis) > 1e-4):
        return a
    rate = np.interp(np.arange(n), np.arange(0, n + step, step), 2 ** (semis / 12))
    pos = np.concatenate([[0.0], np.cumsum(rate[:-1])])
    pos = pos[pos < n - 1]
    if a.ndim == 1:
        return np.interp(pos, np.arange(n), a).astype(np.float32)
    return np.stack([np.interp(pos, np.arange(n), a[:, c]) for c in range(a.shape[1])], axis=1).astype(np.float32)


def control_events(cc: dict, clock, length: float) -> list:
    """A region's controllers as MIDI for a plugin instrument: (seconds, message), lines sent every 10 ms."""
    evs = []
    for b, v in sorted(cc.get("sustain") or []):
        evs.append((clock(b), bytes([0xB0, 64, 127 if v > 0.5 else 0])))
    for kind in ("bend", "mod"):
        pts = sorted(cc.get(kind) or [])
        if not pts:
            continue
        s_end = clock(min(length, pts[-1][0] + 0.001))
        s = clock(max(0.0, pts[0][0]))
        last = None
        probe = np.linspace(0, length, 256)
        probe_s = np.array([clock(b) for b in probe])
        while s <= s_end + 1e-9:
            v = float(control_curve(pts, [float(np.interp(s, probe_s, probe))])[0])
            if kind == "bend":
                val = int(round(8192 + max(-1.0, min(1.0, v)) * 8191))
                msg = bytes([0xE0, val & 0x7F, (val >> 7) & 0x7F])
            else:
                msg = bytes([0xB0, 1, int(round(max(0.0, min(1.0, v)) * 127))])
            if msg != last:
                evs.append((s, msg))
                last = msg
            s += 0.01
    return sorted(evs, key=lambda e: e[0])


def render_midi_region(region: dict, inst: dict, tempo, base: Path = None, mfx: dict = None, key: int = 0, mode: str = "major",
                       clock=None) -> np.ndarray:
    """A MIDI region as mono audio, from its start to its last note's tail (stereo from a plugin instrument). Cached
    until anything in it changes. `clock`: seconds into the region for beats into it, where the tempo changes under
    it (TempoMap.clock); `tempo` then says what it depends on, for keeping it."""
    if clock is None:
        bpm = float(tempo)
        clock = lambda b: beats_to_s(b, bpm)          # noqa: E731
    if inst.get("id") == "plugin":
        return _plugin_region(region, inst, tempo, mfx, key, mode, clock)
    use_fx = bool(mfx) and region.get("kind") != "drummer" and settings(inst).get("engine") != "kit"
    cache = region_key(region, inst, tempo, [mfx, key, mode, str(base)] if use_fx or settings(inst).get("engine") in ("sampler", "kit") else None)
    if cache in _REGIONS:
        return _REGIONS[cache]
    rlen = max(0.0, min(LONGEST, float(region.get("length", 4))))    # (a region from a file can say anything)
    length_s = clock(rlen)
    pieces = []
    end = int(length_s * SR)
    notes = groove_notes(region.get("notes") or [], region)
    if use_fx:
        notes = apply_midi_fx(notes, mfx, float(region.get("length", 4)), key, mode)
    cc = region.get("cc") or {}
    notes = sustained(notes, cc.get("sustain") or [], rlen)
    bends = bool(cc.get("bend") or cc.get("mod"))
    for nt in notes:
        t = float(nt["t"])
        if not t < rlen or t < 0:
            continue
        d = min(float(nt["d"]), rlen - t)
        sound = instrument_note(inst, max(0, min(127, int(nt["p"]))), max(1, min(127, int(nt.get("v", 100)))), clock(t + max(0.01, d)) - clock(t), base)
        if bends:
            sound = bend_note(sound, t, clock, cc)
        at = int(clock(t) * SR)
        pieces.append((at, sound))
        end = max(end, at + len(sound))
    out = np.zeros(end, np.float32)
    for at, sound in pieces:
        out[at:at + len(sound)] += sound
    if len(_REGIONS) > 400:
        _REGIONS.clear()
    _REGIONS[cache] = out
    return out


def _plugin_region(region: dict, inst: dict, tempo, mfx: dict, key: int, mode: str, clock) -> np.ndarray:
    """A region through a plugin instrument: every note in one pass as MIDI (so it plays its own voices, glides and
    tails), stereo."""
    cache = region_key(region, inst, tempo, [mfx, key, mode, "plugin"])
    if cache in _REGIONS:
        return _REGIONS[cache]
    length = max(0.0, min(LONGEST, float(region.get("length", 4))))
    notes = groove_notes(region.get("notes") or [], region)
    if mfx and region.get("kind") != "drummer":
        notes = apply_midi_fx(notes, mfx, length, key, mode)
    evs = []
    for nt in notes:
        t = float(nt["t"])
        if 0 <= t < length:
            d = min(float(nt["d"]), length - t)
            evs.append([clock(t), clock(t + max(0.01, d)) - clock(t), int(nt["p"]), int(nt.get("v", 100))])
    secs = clock(length)
    ctl = control_events(region.get("cc") or {}, clock, length)
    out = lv2.render_notes(inst.get("uri", ""), inst.get("params") or {}, evs, secs, tail=4.0, controls=ctl) if lv2 is not None and evs \
        else np.zeros((max(1, int(secs * SR)), 2), np.float32)
    if len(_REGIONS) > 400:
        _REGIONS.clear()
    _REGIONS[cache] = out
    return out


_AUDIO = {}
AUDIO_BUDGET = 1 << 30                                     # sound files kept read, at most (bytes)


def read_wav(path: str) -> np.ndarray:
    """A WAV file as float32 stereo at its own rate (PCM 16/24/32 or float)."""
    with open(path, "rb") as fh:
        data = fh.read()
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError("not a WAV file")
    pos, fmt, raw = 12, None, None
    while pos + 8 <= len(data):
        cid, size = data[pos:pos + 4], struct.unpack("<I", data[pos + 4:pos + 8])[0]
        body = data[pos + 8:pos + 8 + size]
        if cid == b"fmt ":
            if len(body) < 16:
                raise ValueError("broken WAV file")
            fmt = struct.unpack("<HHIIHH", body[:16])
        elif cid == b"data":
            raw = body
        pos += 8 + size + (size & 1)
    if fmt is None or raw is None:
        raise ValueError("broken WAV file")
    tag, ch, rate, _, align, bits = fmt
    if ch < 1 or rate < 1 or (tag != 3 and bits not in (8, 16, 24, 32)):
        raise ValueError("a WAV file Tempo can't read")
    if tag == 3:
        a = np.frombuffer(raw[:len(raw) // 4 * 4], np.float32)
    elif bits == 16:
        a = np.frombuffer(raw[:len(raw) // 2 * 2], np.int16).astype(np.float32) / 32768
    elif bits == 24:
        b = np.frombuffer(raw[:len(raw) // 3 * 3], np.uint8).reshape(-1, 3).astype(np.int32)
        a = ((b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)) << 8 >> 8).astype(np.float32) / 8388608
    elif bits == 32:
        a = np.frombuffer(raw[:len(raw) // 4 * 4], np.int32).astype(np.float32) / 2147483648
    else:
        a = (np.frombuffer(raw, np.uint8).astype(np.float32) - 128) / 128
    a = a[:len(a) // ch * ch].reshape(-1, ch)
    if ch == 1:
        a = np.repeat(a, 2, axis=1)
    return a[:, :2].copy()


def load_audio(path: str) -> np.ndarray:
    """Any sound file as float32 stereo at 48 kHz (ffmpeg decodes what WAV reading can't). Cached."""
    try:
        st = os.stat(path)
    except OSError:
        return np.zeros((0, 2), np.float32)
    key = (path, st.st_mtime, st.st_size)
    if key in _AUDIO:
        return _AUDIO[key]
    out = None
    try:
        with wave.open(path) as w:
            if w.getframerate() == SR:
                out = read_wav(path)
    except (wave.Error, EOFError, ValueError, OSError, struct.error):
        out = None
    if out is None:
        try:
            # A one-channel file is asked for as one channel and put on both sides at full level here, as read_wav does:
            # ffmpeg's own mono-to-stereo makes each side 3 dB quieter, so the same recording came in at two levels
            # depending on its sample rate.
            try:
                probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=channels", "-of", "csv=p=0", path],
                                       capture_output=True, text=True, timeout=30).stdout.strip()
            except (OSError, subprocess.SubprocessError):
                probe = ""
            ch = 1 if probe.split(",")[0].strip() == "1" else 2
            raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "f32le", "-ac", str(ch), "-ar", str(SR), "-"], capture_output=True, timeout=600).stdout
            out = np.frombuffer(raw[:len(raw) // (4 * ch) * (4 * ch)], np.float32).reshape(-1, ch)
            out = np.repeat(out, 2, axis=1) if ch == 1 else out.copy()
        except (OSError, subprocess.SubprocessError):
            out = np.zeros((0, 2), np.float32)
    _AUDIO[key] = out
    while len(_AUDIO) > 1 and sum(a.nbytes for a in _AUDIO.values()) > AUDIO_BUDGET:   # the oldest read go first
        _AUDIO.pop(next(iter(_AUDIO)))
    return out


def resample_stereo(x: np.ndarray, ratio: float) -> np.ndarray:
    if x.ndim == 1:
        return resample(x, ratio)
    return np.stack([resample(x[:, c], ratio) for c in range(x.shape[1])], axis=1)


def stretch(x: np.ndarray, ratio: float, N: int = 2048) -> np.ndarray:
    """x made `ratio` times longer without changing its pitch: a phase vocoder (each frame's spectrum keeps its
    magnitudes; the phases run on at each partial's own frequency), with the phases of the bins around each peak
    locked to it so chords and voices stay clear. Mono or stereo float32."""
    if abs(ratio - 1) < 1e-3 or x.shape[0] < N:
        return x.astype(np.float32)
    if x.ndim == 2:
        return np.stack([stretch(x[:, c], ratio, N) for c in range(x.shape[1])], axis=1)
    H = N // 4
    win = np.hanning(N).astype(np.float32)
    xp = np.concatenate([np.zeros(N, np.float32), x.astype(np.float32), np.zeros(N, np.float32)])
    M = 1 + (len(xp) - N) // H
    idx = np.arange(N)[None, :] + H * np.arange(M)[:, None]
    X = np.fft.rfft(xp[idx] * win, axis=1)
    mag, ph = np.abs(X), np.angle(X)
    bins = np.arange(N // 2 + 1)
    omega = 2 * np.pi * bins * H / N
    dphi = ph[1:] - ph[:-1] - omega
    dphi -= 2 * np.pi * np.round(dphi / (2 * np.pi))
    adv = omega + dphi                                          # how far each bin's phase turns in one hop
    steps = np.arange(0, M - 1, 1 / ratio)
    i = steps.astype(np.int64)
    f = (steps - i)[:, None]
    m_out = (1 - f) * mag[i] + f * mag[i + 1]
    run = np.vstack([ph[:1], ph[0] + np.cumsum(adv[i[:-1]], axis=0)])
    # lock each bin to the peak it belongs to (identity phase locking): bins keep their offset from the peak
    a_now = ph[i]
    peaks_mask = np.zeros_like(m_out, bool)
    peaks_mask[:, 1:-1] = (m_out[:, 1:-1] > m_out[:, :-2]) & (m_out[:, 1:-1] >= m_out[:, 2:])
    owner = np.where(peaks_mask, bins[None, :], -1)
    # the nearest peak for each bin: fill forward and back, then take the closer
    fwd = np.maximum.accumulate(np.where(owner >= 0, owner, -1), axis=1)
    rev_owner = np.where(owner >= 0, owner, N)
    back = np.minimum.accumulate(rev_owner[:, ::-1], axis=1)[:, ::-1]
    use_back = (fwd < 0) | ((back < N) & ((back - bins[None, :]) < (bins[None, :] - fwd)))
    near = np.where(use_back, back, fwd)
    near = np.clip(near, 0, N // 2)
    rows = np.arange(len(steps))[:, None]
    locked = run[rows, near] + (a_now - a_now[rows, near])
    Y = m_out * np.exp(1j * locked)
    frames = np.fft.irfft(Y, n=N, axis=1).astype(np.float32) * win
    K = len(frames)
    out = np.zeros(K * H + N, np.float32)
    for r in range(4):                                          # frames four apart don't overlap: add them as one long strip
        sel = frames[r::4]
        if len(sel):
            strip = sel.reshape(-1)
            out[r * H:r * H + len(strip)] += strip
    out /= 1.5                                                  # Hann windows at a quarter overlap add up to 1.5
    a = int(round(N * ratio))
    return out[a:a + int(round(len(x) * ratio))]


def pitch_shift(x: np.ndarray, semis: float, ratio: float = 1.0) -> np.ndarray:
    """x moved `semis` semitones (and made `ratio` times longer): stretched, then played faster to match."""
    f = 2 ** (semis / 12)
    if abs(f - 1) < 1e-4:
        return stretch(x, ratio)
    return resample_stereo(stretch(x, ratio * f), f)


_PROCESSED = {}

# ---- pitch correction
MAJOR, MINOR = [0, 2, 4, 5, 7, 9, 11], [0, 2, 3, 5, 7, 8, 10]


def pitch_track(x: np.ndarray, hop: int = 480, win: int = 2048, fmin: float = 70.0, fmax: float = 1000.0):
    """A recording's pitch every `hop` samples (10 ms): YIN on every frame at once (its difference function through
    FFTs), the first dip under 0.15 followed to its bottom and refined between samples. Gives (MIDI pitch with a
    fraction or 0 where there's none, loudness) for each frame."""
    mono = (x.mean(axis=1) if x.ndim == 2 else x).astype(np.float64)
    frames = max(0, 1 + (len(mono) - win) // hop)
    pitch, level = np.zeros(frames), np.zeros(frames)
    W = win // 2
    tmin, tmax = max(2, int(SR / fmax)), min(W - 2, int(SR / fmin))
    nfft = 1 << int(math.ceil(math.log2(2 * win)))
    for c0 in range(0, frames, 256):
        m = min(256, frames - c0)
        idx = (c0 + np.arange(m))[:, None] * hop + np.arange(win)[None, :]
        F = mono[idx]
        F = F - F.mean(axis=1, keepdims=True)
        level[c0:c0 + m] = np.sqrt((F ** 2).mean(axis=1))
        ac = np.fft.irfft(np.fft.rfft(F, nfft) * np.conj(np.fft.rfft(F[:, :W], nfft)), nfft)[:, :W + 1]
        cs = np.concatenate([np.zeros((m, 1)), np.cumsum(F ** 2, axis=1)], axis=1)
        taus = np.arange(W + 1)
        d = (cs[:, W] - cs[:, 0])[:, None] + (cs[:, taus + W] - cs[:, taus]) - 2 * ac
        d[:, 0] = 0
        cm = np.ones_like(d)
        cm[:, 1:] = d[:, 1:] * np.arange(1, W + 1) / np.maximum(np.cumsum(d[:, 1:], axis=1), 1e-12)
        band = cm[:, tmin:tmax]
        below = band < 0.15
        has = below.any(axis=1)
        tau = np.where(has, np.argmax(below, axis=1), np.argmin(band, axis=1)) + tmin
        rows = np.arange(m)
        for _ in range(64):                           # down to the bottom of the dip
            step = (tau + 1 < tmax) & (cm[rows, np.minimum(tau + 1, W)] < cm[rows, tau])
            if not step.any():
                break
            tau = tau + step
        conf = cm[rows, tau]
        a, b, c = cm[rows, tau - 1], cm[rows, tau], cm[rows, tau + 1]
        den = a - 2 * b + c
        shift = np.where(np.abs(den) > 1e-12, 0.5 * (a - c) / np.where(np.abs(den) > 1e-12, den, 1), 0.0)
        f0 = SR / (tau + np.clip(shift, -1, 1))
        ok = conf < 0.3
        pitch[c0:c0 + m] = np.where(ok, 69 + 12 * np.log2(np.maximum(f0, 1) / 440.0), 0.0)
    return pitch, level


def find_notes(x: np.ndarray, hop: int = 480, win: int = 2048) -> list:
    """The notes sung (or played) in a recording: [{s, e (seconds), p (its pitch, the middle of how it was sung),
    curve: [[seconds, pitch]] a point every 30 ms}]."""
    pitch, level = pitch_track(x, hop, win)
    if not len(pitch):
        return []
    quiet = max(float(level.max()) * 0.06, 1e-4)
    voiced = (pitch > 0) & (level > quiet)
    # a little smoothing of the line (a median of five), only over sung frames
    sm = pitch.copy()
    for i in range(2, len(pitch) - 2):
        w = pitch[i - 2:i + 3][voiced[i - 2:i + 3]]
        if voiced[i] and len(w) >= 3:
            sm[i] = float(np.median(w))
    t = (np.arange(len(pitch)) * hop + win / 2) / SR
    notes, cur, gap = [], [], 0

    def close():
        if len(cur) >= 6:                             # 60 ms or more
            ps = sm[cur]
            curve = [[round(float(t[i]), 3), round(float(sm[i]), 2)] for i in cur[::3]]
            notes.append({"s": round(float(t[cur[0]] - hop / SR), 3), "e": round(float(t[cur[-1]] + hop / SR), 3),
                          "p": round(float(np.median(ps)), 2), "curve": curve})
    for i in range(len(pitch)):
        if voiced[i]:
            if cur and abs(sm[i] - float(np.median(sm[cur[-8:]]))) > 0.7:
                close()
                cur = []
            cur.append(i)
            gap = 0
        else:
            gap += 1
            if gap > 4 and cur:
                close()
                cur = []
    close()
    return notes


def tune_target(n: dict, tune: dict, key: int, mode: str) -> float:
    """Where a note goes: where it was dragged, else toward the nearest note of the key by the amount asked."""
    if n.get("to") is not None:
        return float(n["to"])
    scale = [(key + k) % 12 for k in (MINOR if mode == "minor" else MAJOR)]
    p = float(n["p"])
    best = min((round(p) + d for d in range(-2, 3) if (round(p) + d) % 12 in scale), key=lambda q: abs(q - p))
    return p + (best - p) * max(0.0, min(1.0, float(tune.get("amount", 0))))


_TUNED = {}


def tuned(x: np.ndarray, tune: dict, key: int = 0, mode: str = "major", path: str = "") -> np.ndarray:
    """A recording with its notes put in tune: each note shifted on its own (the phase vocoder, then played at the
    speed that keeps its length), crossfaded in over 20 ms; between notes, as it was."""
    notes = tune.get("notes") or []
    out = x.copy()
    pad, fade = int(0.03 * SR), int(0.02 * SR)
    for n in notes:
        semis = tune_target(n, tune, key, mode) - float(n["p"])
        if abs(semis) < 0.02:
            continue
        a, b = max(0, int(float(n["s"]) * SR) - pad), min(len(x), int(float(n["e"]) * SR) + pad)
        if b - a < fade * 3:
            continue
        ck = (path, a, b, round(semis, 3))
        seg = _TUNED.get(ck)
        if seg is None:
            src = x[a:b]
            seg = pitch_shift(src, semis) if src.ndim == 2 else pitch_shift(src[:, None], semis)[:, 0]
            if len(seg) < b - a:
                seg = np.concatenate([seg, np.zeros((b - a - len(seg),) + seg.shape[1:], np.float32)])
            seg = seg[:b - a].astype(np.float32)
            if len(_TUNED) > 2000:
                _TUNED.clear()
            _TUNED[ck] = seg
        env = np.ones(b - a, np.float32)
        env[:fade] = np.linspace(0, 1, fade)
        env[-fade:] = np.linspace(1, 0, fade)
        env = env[:, None] if out.ndim == 2 else env
        out[a:b] = out[a:b] * (1 - env) + seg * env
    return out


def processed_audio(path: str, reverse: bool = False, semis: float = 0.0, ratio: float = 1.0, tune: dict = None,
                    key_note: int = 0, mode: str = "major") -> np.ndarray:
    """A sound file put in tune, reversed, transposed and stretched, as asked. Cached."""
    a = load_audio(path)
    tuning = bool(tune and tune.get("notes") and (float(tune.get("amount", 0)) > 0 or any(n.get("to") is not None for n in tune["notes"])))
    if not a.size or (not reverse and abs(semis) < 0.01 and abs(ratio - 1) < 1e-3 and not tuning):
        return a
    try:
        st = os.stat(path)
        key = (path, st.st_mtime, st.st_size, bool(reverse), round(semis, 2), round(ratio, 4),
               json.dumps([[n["s"], n["e"], n["p"], n.get("to")] for n in tune["notes"]] + [tune.get("amount"), key_note, mode]) if tuning else "")
    except OSError:
        return a
    if key in _PROCESSED:
        return _PROCESSED[key]
    if tuning:
        a = tuned(a, tune, key_note, mode, path)
    out = a[::-1].copy() if reverse else a
    if abs(semis) >= 0.01 or abs(ratio - 1) >= 1e-3:
        out = pitch_shift(out, semis, ratio)
    if len(_PROCESSED) > 24:
        _PROCESSED.clear()
    _PROCESSED[key] = out.astype(np.float32)
    return _PROCESSED[key]


def peaks(audio: np.ndarray, count: int) -> list:
    if audio.size == 0 or count <= 0:
        return []
    mono = np.abs(audio).max(axis=1) if audio.ndim == 2 else np.abs(audio)
    step = max(1, len(mono) // count)
    m = mono[:step * (len(mono) // step)].reshape(-1, step).max(axis=1)
    return [round(float(v), 3) for v in m[:count]]


# ------------------------------------------------------------------------------------------------ effects (one block at a time)
class Eq:
    def __init__(self, p: dict):
        self.set(p)

    def set(self, p: dict):
        self.p = p
        self.coef = [biquad("lowshelf", float(p.get("lowF", 120)), 0.7, float(p.get("low", 0))),
                     biquad("peak", float(p.get("midF", 1000)), float(p.get("midQ", 0.9)), float(p.get("mid", 0))),
                     biquad("highshelf", float(p.get("highF", 6000)), 0.7, float(p.get("high", 0)))]
        if float(p.get("cut", 0)) > 20:
            self.coef.insert(0, biquad("highpass", float(p["cut"]), 0.707))
        old = getattr(self, "zi", None)                         # a knob turned while playing keeps the filters' state
        self.zi = old if old is not None and len(old) == len(self.coef) else [np.zeros((2, 2)) for _ in self.coef]

    def run(self, x: np.ndarray) -> np.ndarray:
        for k, (b, a) in enumerate(self.coef):
            if np.allclose(b, a):
                continue
            x, self.zi[k] = lfilter(b, a, x, axis=0, zi=self.zi[k])
        return x


class Compressor:
    """RMS level followed with its own attack and release (a quick follower and a slow one, whichever is higher:
    the quick one catches a hit, the slow one holds it as it lets go), a gain curve with a soft knee. With a `key`
    track it listens to that track instead (sidechain: the bass ducking under the kick)."""

    def __init__(self, p: dict):
        self.set(p)
        self.za = None
        self.zr = None
        self.reduction = 0.0

    def set(self, p: dict):
        self.p = p
        self.key = p.get("key") or ""                           # sidechain: listen to this track instead
        self.thr, self.ratio = float(p.get("threshold", -18)), max(1.0, float(p.get("ratio", 3)))
        self.makeup = float(p.get("makeup", 0))
        rel = max(0.01, float(p.get("release", 0.15)))
        att = max(0.0005, float(p.get("attack", 0.01)))
        self.ca = math.exp(-1 / (SR * att))
        self.cr = math.exp(-1 / (SR * rel))

    def run(self, x: np.ndarray, key: np.ndarray = None) -> np.ndarray:
        src = key if key is not None and len(key) == len(x) else x
        sq = (src * src).mean(axis=1) if src.ndim == 2 else src * src
        if self.za is None:
            self.za = np.zeros(1)
            self.zr = np.zeros(1)
        fast, self.za = lfilter([1 - self.ca], [1, -self.ca], sq, zi=self.za)
        slow, self.zr = lfilter([1 - self.cr], [1, -self.cr], sq, zi=self.zr)
        ms = np.maximum(fast, slow)
        level = 10 * np.log10(np.maximum(ms, 1e-10))
        over = level - self.thr
        knee = 6.0
        gr = np.where(over <= -knee / 2, 0.0, np.where(over >= knee / 2, over * (1 - 1 / self.ratio),
                                                         (1 - 1 / self.ratio) * (over + knee / 2) ** 2 / (2 * knee)))
        self.reduction = float(gr.max()) if gr.size else 0.0
        return x * (10 ** ((self.makeup - gr) / 20))[:, None].astype(np.float32)


class Drive:
    def __init__(self, p: dict):
        self.set(p)

    def set(self, p: dict):
        self.p = p
        self.g = 1 + float(p.get("amount", 0.4)) * 12
        self.tone = biquad("lowpass", 1500 + float(p.get("tone", 0.5)) * 12000)
        self.mix = float(p.get("mix", 1.0))
        if getattr(self, "zi", None) is None:
            self.zi = np.zeros((2, 2))

    def run(self, x):
        y = np.tanh(x * self.g) / math.tanh(self.g) * 0.8
        y, self.zi = lfilter(self.tone[0], self.tone[1], y, axis=0, zi=self.zi)
        return x * (1 - self.mix) + y * self.mix


class Delay:
    """An echo in time with the song: `time` in beats; the repeats bounce between left and right when `pingpong`."""

    def __init__(self, p: dict, tempo: float):
        self.tempo = tempo
        self.set(p)

    def set(self, p: dict):
        self.p = p
        d = max(BLOCK, int(beats_to_s(float(p.get("time", 0.75)), self.tempo) * SR))
        self.fb, self.mix = min(0.92, float(p.get("feedback", 0.35))), float(p.get("mix", 0.25))
        self.pp = bool(p.get("pingpong", True))
        if getattr(self, "d", None) != d:                       # only a new time empties the echoes
            self.d = d
            self.buf = np.zeros((self.d + BLOCK * 2, 2), np.float32)
            self.w = 0
            self.zi = np.zeros((2, 2))
        self.lp = biquad("lowpass", float(p.get("tone", 5000)))

    def run(self, x):
        n = len(x)
        L = len(self.buf)
        idx = (self.w + np.arange(n)) % L
        rd = (self.w - self.d + np.arange(n)) % L
        echo = self.buf[rd]
        echo, self.zi = lfilter(self.lp[0], self.lp[1], echo, axis=0, zi=self.zi)
        fbk = echo[:, ::-1] if self.pp else echo
        self.buf[idx] = x + fbk * self.fb
        self.w = (self.w + n) % L
        return x + echo * self.mix


class Chorus:
    def __init__(self, p: dict):
        self.set(p)
        self.buf = np.zeros((4096, 2), np.float32)
        self.w = 0
        self.ph = 0.0

    def set(self, p: dict):
        self.p = p
        self.rate, self.depth, self.mix = float(p.get("rate", 0.8)), float(p.get("depth", 0.5)), float(p.get("mix", 0.4))

    def run(self, x):
        n = len(x)
        L = len(self.buf)
        idx = (self.w + np.arange(n)) % L
        self.buf[idx] = x
        t = self.ph + np.arange(n) / SR
        out = np.empty_like(x)
        for c, off in ((0, 0.0), (1, 0.25)):
            dly = (0.012 + 0.006 * self.depth * np.sin(2 * np.pi * (self.rate * t + off))) * SR
            pos = (self.w + np.arange(n) - dly) % L
            i = pos.astype(np.int64)
            fr = (pos - i).astype(np.float32)
            out[:, c] = self.buf[i, c] * (1 - fr) + self.buf[(i + 1) % L, c] * fr
        self.w = (self.w + n) % L
        self.ph = float(t[-1] + 1 / SR) % 1000
        return x * (1 - self.mix * 0.5) + out * self.mix


class Filter:
    def __init__(self, p: dict):
        self.set(p)

    def set(self, p: dict):
        self.p = p
        self.coef = biquad(p.get("mode", "lowpass"), float(p.get("cutoff", 2000)), float(p.get("res", 0.9)))
        if getattr(self, "zi", None) is None:
            self.zi = np.zeros((2, 2))

    def run(self, x):
        y, self.zi = lfilter(self.coef[0], self.coef[1], x, axis=0, zi=self.zi)
        return y


EFFECTS = {"eq": ("EQ", Eq, {"low": 0, "mid": 0, "high": 0, "lowF": 120, "midF": 1000, "highF": 6000, "cut": 0}),
           "comp": ("Compressor", Compressor, {"threshold": -18, "ratio": 3, "attack": 0.01, "release": 0.15, "makeup": 3}),
           "drive": ("Drive", Drive, {"amount": 0.35, "tone": 0.5, "mix": 1.0}),
           "chorus": ("Chorus", Chorus, {"rate": 0.8, "depth": 0.5, "mix": 0.4}),
           "delay": ("Delay", Delay, {"time": 0.75, "feedback": 0.35, "mix": 0.25, "pingpong": True, "tone": 5000}),
           "filter": ("Filter", Filter, {"mode": "lowpass", "cutoff": 2000, "res": 0.9})}


# what each effect's knobs go between, for automation lanes: [low, high, unit]
PARAM_RANGES = {"eq": {"low": [-15, 15, "dB"], "mid": [-15, 15, "dB"], "high": [-15, 15, "dB"], "cut": [0, 400, "Hz"]},
                "comp": {"threshold": [-50, 0, "dB"], "ratio": [1, 20, ":1"], "makeup": [0, 18, "dB"]},
                "drive": {"amount": [0, 1, ""], "tone": [0, 1, ""], "mix": [0, 1, ""]},
                "chorus": {"rate": [0.1, 5, "Hz"], "depth": [0, 1, ""], "mix": [0, 1, ""]},
                "delay": {"feedback": [0, 0.9, ""], "mix": [0, 1, ""], "tone": [500, 12000, "Hz"]},
                "filter": {"cutoff": [40, 16000, "Hz"], "res": [0.5, 8, ""]}}
PARAM_NAMES = {"low": "Low", "mid": "Middle", "high": "High", "cut": "Low cut", "threshold": "Threshold", "ratio": "Ratio", "makeup": "Make-up",
               "amount": "Amount", "tone": "Tone", "mix": "Mix", "rate": "Rate", "depth": "Depth", "feedback": "Feedback", "cutoff": "Cutoff", "res": "Resonance"}


# ---- mastering
# K-weighting at 48 kHz (ITU-R BS.1770): a shelf for the head, then a high-pass
K_SHELF = (np.array([1.53512485958697, -2.69169618940638, 1.19839281085285]), np.array([1.0, -1.69065929318241, 0.73248077421585]))
K_HP = (np.array([1.0, -2.0, 1.0]), np.array([1.0, -1.99004745483398, 0.99007225036621]))
MASTER_BANDS = [("lowshelf", 110.0, 0.7, "Lows"), ("peak", 450.0, 0.8, "Low mids"), ("peak", 3200.0, 0.9, "Presence"), ("highshelf", 10000.0, 0.7, "Air")]
# a balanced modern mix, each band's level against the whole (dB): falling about 4.5 dB an octave
BALANCE = [0.0, -3.5, -12.5, -19.0]
CHARACTERS = {"clean": {"ratio": 1.6, "attack": 0.03, "drive": 0.0}, "warm": {"ratio": 1.8, "attack": 0.03, "drive": 0.35},
              "punchy": {"ratio": 2.4, "attack": 0.045, "drive": 0.1}}
TARGETS = {"streaming": -14.0, "loud": -9.0, "podcast": -16.0}


def loudness(x: np.ndarray) -> float:
    """Integrated loudness in LUFS (ITU-R BS.1770: K-weighted, 400 ms blocks overlapping by three quarters, gated at
    -70 LUFS and 10 LU under the ungated loudness)."""
    if x.ndim == 1:
        x = x[:, None]
    y = lfilter(*K_HP, lfilter(*K_SHELF, x.astype(np.float64), axis=0), axis=0)
    blk, hop = int(0.4 * SR), int(0.1 * SR)
    if len(y) < blk:
        return -70.0
    sq = np.cumsum(np.concatenate([np.zeros((1, y.shape[1])), y ** 2]), axis=0)
    starts = np.arange(0, len(y) - blk + 1, hop)
    z = ((sq[starts + blk] - sq[starts]) / blk).sum(axis=1)
    lk = -0.691 + 10 * np.log10(np.maximum(z, 1e-12))
    z = z[lk > -70]
    if not len(z):
        return -70.0
    rel = -0.691 + 10 * np.log10(z.mean()) - 10
    z = z[(-0.691 + 10 * np.log10(np.maximum(z, 1e-12))) > rel]
    return float(-0.691 + 10 * np.log10(z.mean())) if len(z) else -70.0


def band_levels(x: np.ndarray) -> list:
    """Each mastering band's level against the whole mix, in dB (from the averaged spectrum)."""
    mono = (x.mean(axis=1) if x.ndim == 2 else x).astype(np.float64)
    if len(mono) < 8192:
        return [0.0] * len(MASTER_BANDS)
    N = 8192
    frames = mono[:len(mono) // N * N].reshape(-1, N)
    loud = frames[np.argsort((frames ** 2).mean(axis=1))[len(frames) // 4:]] if len(frames) > 3 else frames   # the quiet quarter left out
    spec = (np.abs(np.fft.rfft(loud * np.hanning(N), axis=1)) ** 2).mean(axis=0)
    f = np.fft.rfftfreq(N, 1 / SR)
    edges = [(30, 160), (250, 800), (2000, 5000), (8000, 16000)]
    total = spec[(f >= 30) & (f <= 16000)].sum()
    return [10 * math.log10(max(spec[(f >= a) & (f < b)].sum(), 1e-20) / max(total, 1e-20)) for a, b in edges]


class Mastering:
    """The master as the assistant set it: EQ, glue compression, width, gain, a little warmth if asked, and a limiter
    looking 5 ms ahead so nothing passes the ceiling."""

    def __init__(self, m: dict):
        self.on = bool(m.get("on"))
        self.eq = [biquad(kind, f, q, float(g)) for (kind, f, q, _n), g in zip(MASTER_BANDS, m.get("eq") or [0, 0, 0, 0])]
        self.zi = [None] * len(self.eq)
        ch = CHARACTERS.get(m.get("character", "clean"), CHARACTERS["clean"])
        self.comp = Compressor({"threshold": float(m.get("threshold", -18)), "ratio": ch["ratio"], "attack": ch["attack"], "release": 0.25})
        self.width = float(m.get("width", 1.0))
        self.gain = 10 ** (float(m.get("gain", 0)) / 20)
        self.drive = ch["drive"]
        self.ceiling = 10 ** (float(m.get("ceiling", -1.0)) / 20)
        self.look = int(0.005 * SR)
        self.buf = np.zeros((self.look, 2), np.float32)
        self.g = 1.0

    def run(self, x: np.ndarray) -> np.ndarray:
        if not self.on or not len(x):
            return x
        y = x.astype(np.float64)
        for i, (b, a) in enumerate(self.eq):
            if self.zi[i] is None:
                self.zi[i] = np.zeros((2, 2))
            y, self.zi[i] = lfilter(b, a, y, axis=0, zi=self.zi[i])
        y = self.comp.run(y.astype(np.float32))
        if abs(self.width - 1) > 1e-3:
            mid, side = (y[:, 0] + y[:, 1]) / 2, (y[:, 0] - y[:, 1]) / 2 * self.width
            y = np.stack([mid + side, mid - side], axis=1)
        y = y * self.gain
        if self.drive > 0:                            # warmth: a soft tape-like curve, its level kept
            d = 1 + 3 * self.drive
            y = np.tanh(y * d) / np.tanh(d)
        return self._limit(y.astype(np.float32))

    def _limit(self, y: np.ndarray) -> np.ndarray:
        """Look ahead 5 ms: the gain comes down before a peak arrives (worked out every 16 samples), and lets go over
        80 ms. The sound comes out 5 ms late."""
        z = np.concatenate([self.buf, y])
        n = len(y)
        peak = np.abs(z).max(axis=1)
        need = np.minimum(1.0, self.ceiling / np.maximum(peak, 1e-9))
        step = 16
        pts = np.arange(0, n + step, step)
        g = np.empty(len(pts))
        rel = 1 - math.exp(-step / (0.08 * SR))
        cur = self.g
        for k, i in enumerate(pts):                    # the lowest gain needed in the next 5 ms
            lo = float(need[min(i, len(need) - 1):min(i + self.look + step, len(need))].min()) if i < len(need) else 1.0
            cur = lo if lo < cur else cur + (min(1.0, lo) - cur) * rel
            g[k] = cur
        self.g = cur
        gain = np.interp(np.arange(n), pts, g)
        out = z[:n] * gain[:, None]
        self.buf = z[n:]
        return np.clip(out, -self.ceiling, self.ceiling).astype(np.float32)


def reference_of(x: np.ndarray) -> dict:
    """What a reference song is to the mastering assistant: its loudness and its balance (each band against the
    whole), and its width."""
    if x.ndim == 1:
        x = np.stack([x, x], axis=1)
    mid, side = (x[:, 0] + x[:, 1]) / 2, (x[:, 0] - x[:, 1]) / 2
    return {"loud": round(loudness(x), 2), "bands": [round(v, 2) for v in band_levels(x)],
            "width": round(float(np.sqrt((side.astype(np.float64) ** 2).mean() / max((mid.astype(np.float64) ** 2).mean(), 1e-12))), 3)}


def assist_master(mix: np.ndarray, character: str = "clean", target: str = "streaming", reference: dict = None) -> dict:
    """What the mastering assistant sets for a mix: each band toward a balanced mix (at most 4 dB either way), the
    width brought toward healthy (a mix nearly mono opened a little, a very wide one narrowed), the compressor's
    threshold just under the mix's loud parts, and the gain that gets the loudness asked for (checked by running it
    through, then put right). With a reference song, its balance is the one to move toward (further: 80 % of the
    way, at most 6 dB), and "reference" as the target means as loud as it is."""
    levels = band_levels(mix)
    balance, share, most = (reference["bands"], 0.8, 6.0) if reference and reference.get("bands") else (BALANCE, 0.6, 4.0)
    eq = [round(max(-most, min(most, (want - got) * share)), 1) for want, got in zip(balance, levels)]
    mid, side = (mix[:, 0] + mix[:, 1]) / 2, (mix[:, 0] - mix[:, 1]) / 2
    ratio = float(np.sqrt((side ** 2).mean() / max((mid ** 2).mean(), 1e-12)))
    width = 1.15 if ratio < 0.08 else 0.9 if ratio > 0.6 else 1.0
    loud_rms = 20 * math.log10(max(float(np.percentile(np.sqrt((mix.astype(np.float64) ** 2).mean(axis=1)[:len(mix) // 256 * 256].reshape(-1, 256).mean(axis=1)), 90)), 1e-6))
    m = {"on": True, "character": character, "target": target, "eq": eq, "width": width, "threshold": round(loud_rms - 4, 1), "ceiling": -1.0, "gain": 0.0,
         "before": round(loudness(mix), 1)}
    want = TARGETS.get(target, -14.0)
    if target == "reference" and reference:
        want = max(-24.0, min(-6.0, float(reference.get("loud", -14.0))))
    if reference:
        m["toReference"] = True
    for _ in range(3):                                # gain, measured through the whole chain, put right
        out = Mastering(m).run(mix)
        got = loudness(out)
        if got <= -69:
            break
        m["gain"] = round(max(-12.0, min(24.0, m["gain"] + (want - got))), 2)
    m["after"] = round(loudness(Mastering(m).run(mix)), 1)
    m["bands"] = [round(v, 1) for v in levels]
    return m


def make_effect(fx: dict, tempo: float):
    kind = fx.get("kind")
    if kind == "plugin":
        return lv2.Effect(fx.get("uri", ""), fx.get("params") or {}) if lv2 is not None else None
    if kind not in EFFECTS:
        return None
    params = dict(EFFECTS[kind][2])
    params.update(fx.get("params") or {})
    return Delay(params, tempo) if kind == "delay" else EFFECTS[kind][1](params)


def impulse(seconds: float, damp: float = 0.5, seed: int = 7) -> np.ndarray:
    """A room for the reverb: stereo noise dying away, darker as it goes, with a few early reflections."""
    n = int(max(0.2, seconds) * SR)
    rng = np.random.default_rng(seed)
    t = np.arange(n, dtype=np.float32) / SR
    env = np.exp(-6.9 * t / seconds).astype(np.float32)
    ir = rng.standard_normal((n, 2)).astype(np.float32) * env[:, None]
    dark = filt(ir[:, 0], "lowpass", 9000 - damp * 6000), filt(ir[:, 1], "lowpass", 9000 - damp * 6000)
    mix = np.clip(t / (seconds * 0.6), 0, 1)[:, None]
    ir = ir * (1 - mix) + np.stack(dark, 1) * mix
    for k, (ms, g) in enumerate(((11, 0.7), (17, 0.5), (23, 0.45), (31, 0.35), (43, 0.3))):
        i = int(ms * SR / 1000)
        ir[i, k % 2] += g
    ir[: int(0.004 * SR)] = 0
    return (ir / np.sqrt((ir ** 2).sum(axis=0))).astype(np.float32) * 1.6


class Reverb:
    """Convolution with a room, in blocks: the room cut into block-long pieces whose spectra wait in a line, so each
    block costs one small FFT and a sum of products (uniformly partitioned convolution)."""

    def __init__(self, seconds: float = 1.8, damp: float = 0.5):
        ir = impulse(seconds, damp)
        parts = int(math.ceil(len(ir) / BLOCK))
        ir = np.pad(ir, ((0, parts * BLOCK - len(ir)), (0, 0)))
        self.H = np.stack([np.fft.rfft(ir[k * BLOCK:(k + 1) * BLOCK], n=2 * BLOCK, axis=0) for k in range(parts)])   # (P, B+1, 2)
        self.X = np.zeros_like(self.H)
        self.prev = np.zeros((BLOCK, 2), np.float32)
        self.k = 0

    def run(self, x: np.ndarray) -> np.ndarray:
        n = len(x)
        if n < BLOCK:
            x = np.pad(x, ((0, BLOCK - n), (0, 0)))
        frame = np.concatenate([self.prev, x])
        self.prev = x
        self.X = np.roll(self.X, 1, axis=0)
        self.X[0] = np.fft.rfft(frame, axis=0)
        Y = (self.X * self.H).sum(axis=0)
        y = np.fft.irfft(Y, n=2 * BLOCK, axis=0)[BLOCK:]
        return y[:n].astype(np.float32)


# ------------------------------------------------------------------------------------------------ the mix
def automation_curve(points: list, beats0: float, beats1: float, n: int, default: float) -> np.ndarray:
    if not points:
        return np.full(n, default, np.float32)
    pts = sorted(points)
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return np.interp(np.linspace(beats0, beats1, n, endpoint=False), xs, ys).astype(np.float32)


class Mixer:
    """The song, a block at a time: each track's regions, its effects, volume, pan and sends; the reverb and echo;
    the master and its limiter. Effects keep their state from block to block, and across a seek: a cycle coming round
    lets the reverb and echo ring on into its start, as a room would, and nothing is built again at the seam. (Seeking
    used to build every effect, the reverb's impulse included, again: a burst of work exactly at the loop point.) A
    new place to play from is a new Mixer (the player makes one each time it starts)."""

    def __init__(self, project: dict, audio_dir: Path = None):
        self.audio_dir = audio_dir
        self._comps = {}                                          # comped regions put together once, not every block
        self.load(project)
        self.levels = {}
        self.pos = 0

    def load(self, project: dict) -> None:
        for _i, _f, fx in [x for fxs in getattr(self, "fx", {}).values() for x in fxs] + list(getattr(self, "master_fx", [])):
            close = getattr(fx, "close", None)                   # plugins started for the last load are let go
            if callable(close):
                try:
                    close()
                except Exception:                                 # noqa: BLE001
                    pass
        self.p = project
        self.tempo = float(project.get("tempo", 120))            # where the song starts (echoes keep time with it)
        self.tm = TempoMap(project)
        self.frozen = {}
        for t in project.get("tracks", []):                       # frozen tracks still as frozen: from their files
            f = t.get("frozen") or {}
            if f.get("file") and f.get("key") == freeze_key(project, t, self.audio_dir):
                try:
                    a = load_audio(resolve(f["file"], self.audio_dir))
                except Exception:                                 # noqa: BLE001  (gone: played live)
                    a = None
                if a is not None and len(a):                      # a missing or empty recording plays live, not silent
                    self.frozen[t["id"]] = a
        self.fx = {}
        for t in project.get("tracks", []):
            self.fx[t["id"]] = [(i, f, make_effect(f, self.tempo)) for i, f in enumerate(t.get("effects", [])) if f.get("on", True)]
        m = project.get("master") or {}
        self.reverb = Reverb(float(m.get("room", 1.8)), float(m.get("damp", 0.5)))
        self.echo = Delay({"time": float(m.get("echoTime", 0.75)), "feedback": float(m.get("echoFeedback", 0.4)), "mix": 1.0, "pingpong": True}, self.tempo)
        self.master_fx = [(i, f, make_effect(f, self.tempo)) for i, f in enumerate(m.get("effects", [])) if f.get("on", True)]
        self.mastering = Mastering(m.get("mastering") or {})
        self.lim_gain = 1.0
        self.ref, ref = None, m.get("reference") or {}
        if m.get("hearRef") and ref.get("file"):              # the reference song heard in the song's place, as loud as the song
            try:
                a = load_audio(resolve(ref["file"], self.audio_dir))
                if len(a):                                    # a reference that's gone: the song plays, not silence
                    self.ref = (a if a.ndim == 2 else np.stack([a, a], axis=1)) * db(float(ref.get("match", 0)))
            except Exception:                                 # noqa: BLE001  (gone: the song plays)
                self.ref = None

    def seek(self, sample: int, fresh: bool = False) -> None:
        """Play from `sample` on; `fresh`: the effects started afresh too (built again from the song)."""
        self.pos = max(0, int(sample))
        if fresh:
            self.load(self.p)

    def _take_audio(self, r: dict, file: str) -> np.ndarray:
        """A take's sound as the region plays it: reversed, transposed and following the tempo, as the region says."""
        here = self.tm.tempo_at(float(r.get("start", 0)))
        ratio = float(r.get("srcTempo") or here) / here if r.get("follow") else 1.0
        tune = r.get("tune") if file == r.get("file") else None        # put in tune: the region's own recording (not a comp's takes)
        return processed_audio(resolve(file, self.audio_dir), bool(r.get("reverse")), float(r.get("transpose", 0)), ratio,
                               tune, int(self.p.get("key", 0)), self.p.get("mode", "major")), ratio

    def _region_audio(self, track: dict, r: dict, at_beat: float = None):
        start = float(r.get("start", 0)) if at_beat is None else at_beat
        clock = self.tm.clock(start)
        if r.get("kind") == "audio":
            length = int(clock(float(r.get("length", 4))) * SR)
            if r.get("comp") and r.get("takes"):               # a comp: pieces of several takes, crossfaded
                key = json.dumps([r.get("id"), round(start, 6), length, r.get("comp"), r.get("takes"), r.get("offset"), r.get("reverse"),
                                  r.get("transpose"), r.get("follow"), r.get("srcTempo"), r.get("tune")], sort_keys=True, default=str)
                comps = self.__dict__.setdefault("_comps", {})
                a = comps.get(key)
                if a is None:
                    a = self._comp_audio(r, clock, length)
                    if len(comps) >= 8:
                        comps.pop(next(iter(comps)))
                    comps[key] = a
            else:
                src, ratio = self._take_audio(r, r.get("file", ""))
                off = int(float(r.get("offset", 0)) * ratio * SR)
                a = src[off:off + length]
            g = db(float(r.get("gain", 0)))
            if g != 1.0:
                a = a * g
            fi, fo = int(float(r.get("fadeIn", 0)) * SR), int(float(r.get("fadeOut", 0)) * SR)
            if fi or fo:
                a = a.copy()
                if fi:
                    a[:fi] *= np.linspace(0, 1, min(fi, len(a)))[:, None]
                if fo:
                    a[-fo:] *= np.linspace(1, 0, min(fo, len(a)))[:, None]
            return a
        return render_midi_region(r, track.get("instrument") or {"id": "grand"}, self.tm.span_key(start, start + float(r.get("length", 4))),
                                  self.audio_dir, track.get("midiFx"), int(self.p.get("key", 0)), self.p.get("mode", "major"), clock)

    def _comp_audio(self, r: dict, clock, length: int) -> np.ndarray:
        """A comped region's sound, pieces of its takes crossfaded."""
        a = np.zeros((length, 2), np.float32)
        xf = int(0.005 * SR)
        for b0, b1, k in r["comp"]:
            take = r["takes"][max(0, min(len(r["takes"]) - 1, int(k)))]
            src, ratio = self._take_audio(r, take.get("file", ""))
            off = int(float(take.get("offset", r.get("offset", 0))) * ratio * SR)
            s0, s1 = int(clock(float(b0)) * SR), min(length, int(clock(float(b1)) * SR))
            sa, sb = max(0, s0 - xf // 2), min(length, s1 + xf // 2)
            piece = src[off + sa:off + sb]
            if not len(piece):
                continue
            env = np.ones(len(piece), np.float32)
            if sa > 0:
                env[:min(xf, len(env))] = np.linspace(0, 1, min(xf, len(env)))
            if sb < length:
                env[-min(xf, len(env)):] = np.minimum(env[-min(xf, len(env)):], np.linspace(1, 0, min(xf, len(env))))
            a[sa:sa + len(piece)] += piece * env[:, None]
        return a

    def track_block(self, track: dict, s0: int, n: int) -> np.ndarray:
        """One track's sound for samples [s0, s0+n), before its effects: stereo. (A frozen track's, after them.)"""
        out = np.zeros((n, 2), np.float32)
        frozen = self.frozen.get(track["id"]) if hasattr(self, "frozen") else None
        if frozen is not None:
            piece = frozen[s0:s0 + n]
            out[:len(piece)] = piece if piece.ndim == 2 else piece[:, None]
            return out
        for r in self.p.get("regions", []):
            if r.get("track") != track["id"] or r.get("muted"):
                continue
            reps = max(1, int(r.get("loops", 1)))
            beats = float(r.get("length", 4))
            for k in range(reps):
                b = float(r["start"]) + k * beats             # each time round has its own place on the tempo map
                at = int(self.tm.seconds(b) * SR)
                if at >= s0 + n:
                    break
                audio = None
                # a cheap test before drawing it: does this region (with its tail) reach the block at all?
                if int(self.tm.seconds(b + beats) * SR) + int(6 * SR) < s0:
                    continue
                audio = self._region_audio(track, r, b)
                end = at + len(audio)
                if end <= s0:
                    continue
                a, b = max(s0, at), min(s0 + n, end)
                piece = audio[a - at:b - at]
                if piece.ndim == 1:
                    out[a - s0:b - s0] += piece[:, None]
                else:
                    out[a - s0:b - s0] += piece
        return out

    def _automate(self, t: dict, fxs: list, b0: float, b1: float) -> None:
        """Effects whose knobs are drawn over time: set to where the line is in the middle of this block."""
        auto = t.get("automation") or {}
        if not any(k.startswith("fx.") for k in auto):
            return
        mid = (b0 + b1) / 2
        for i, f, fx in fxs:
            if fx is None:
                continue
            keys = {k.split(".", 2)[2]: v for k, v in auto.items() if k.startswith(f"fx.{i}.") and v}
            if not keys:
                continue
            p = dict(fx.defaults) if f["kind"] == "plugin" else dict(EFFECTS[f["kind"]][2])
            p.update(f.get("params") or {})
            for k, pts in keys.items():
                pts = sorted(pts)
                p[k] = float(np.interp(mid, [q[0] for q in pts], [q[1] for q in pts]))
            if p != getattr(fx, "p", None):
                fx.set(p)

    def _run_fxs(self, owner: dict, fxs: list, x: np.ndarray, raw: dict, b0: float, b1: float) -> np.ndarray:
        """`fxs` over `x`. With knobs drawn over time, a block is run in quarters, each set to where the line is in
        its middle: set once a block (21 ms), a sweep of a gain or a filter stepped audibly, a zipper."""
        drawn = any(k.startswith("fx.") and v for k, v in (owner.get("automation") or {}).items())
        pieces = 4 if drawn and len(x) >= 256 else 1
        edges = [round(len(x) * i / pieces) for i in range(pieces + 1)]
        out = []
        for i in range(pieces):
            a, b = edges[i], edges[i + 1]
            if a == b:
                continue
            seg = x[a:b]
            if drawn:
                self._automate(owner, fxs, b0 + (b1 - b0) * a / len(x), b0 + (b1 - b0) * b / len(x))
            for _i, _f, fx in fxs:
                if fx is None:
                    continue
                if isinstance(fx, Compressor) and fx.key:
                    key = raw.get(fx.key)
                    seg = fx.run(seg, key[a:b] if key is not None and pieces > 1 else key)
                else:
                    seg = fx.run(seg)
            out.append(seg)
        return out[0] if len(out) == 1 else np.concatenate(out) if out else x

    def _strip(self, t: dict, x: np.ndarray, raw: dict, b0: float, b1: float, n: int):
        """A track's channel strip: its effects (a compressor may listen to another track), then volume and pan,
        all as drawn over time. Gives the sound after the fader, and the send amounts."""
        fxs = self.fx.get(t["id"], []) if t["id"] not in getattr(self, "frozen", {}) else []   # frozen: in the file already
        x = self._run_fxs(t, fxs, x, raw, b0, b1)
        auto = t.get("automation") or {}
        vol = automation_curve(auto.get("volume"), b0, b1, n, float(t.get("volume", 0)))
        pan = automation_curve(auto.get("pan"), b0, b1, n, float(t.get("pan", 0)))
        g = (10 ** (vol / 20)).astype(np.float32)
        ang = (np.clip(pan, -1, 1) + 1) * np.pi / 4
        x = x * np.stack([np.cos(ang) * g * 1.4142, np.sin(ang) * g * 1.4142], axis=1)
        rv = automation_curve(auto.get("reverb"), b0, b1, n, float(t.get("reverb", 0)))
        ec = automation_curve(auto.get("echo"), b0, b1, n, float(t.get("echo", 0)))
        return x, rv, ec

    def render(self, n: int = BLOCK) -> np.ndarray:
        """The next n samples of the whole song (stereo float32), and each track's level for the meters. Tracks in a
        stack play into it; the stack's own effects and fader shape them together."""
        s0 = self.pos
        b0, b1 = self.tm.beat(s0 / SR), self.tm.beat((s0 + n) / SR)
        tracks = self.p.get("tracks", [])
        stacks = {t["id"]: t for t in tracks if t.get("kind") == "stack"}
        soloed = {t["id"] for t in tracks if t.get("solo")}
        solo_on = bool(soloed)

        def audible(t):
            if t.get("mute"):
                return False
            if not solo_on or t["id"] in soloed:
                return True
            if t.get("output") in soloed:                       # its stack is soloed
                return True
            return t.get("kind") == "stack" and any(o.get("output") == t["id"] and o["id"] in soloed for o in tracks)

        if self.ref is not None:                       # A/B: the reference where the song is, at the same place
            out = np.zeros((n, 2), np.float32)
            piece = self.ref[s0:s0 + n]
            out[:len(piece)] = piece
            self.levels = {"master": float(np.abs(out).max()) if out.size else 0.0}
            self.pos += n
            return np.clip(out, -1.0, 1.0)
        raw = {t["id"]: self.track_block(t, s0, n) for t in tracks if t.get("kind") != "stack"}
        bus = {sid: np.zeros((n, 2), np.float32) for sid in stacks}
        mix = np.zeros((n, 2), np.float32)
        rev = np.zeros((n, 2), np.float32)
        ech = np.zeros((n, 2), np.float32)
        for t in tracks:
            if t.get("kind") == "stack":
                continue
            x, rv, ec = self._strip(t, raw[t["id"]], raw, b0, b1, n)
            heard = audible(t)
            self.levels[t["id"]] = float(np.abs(x).max()) if heard and x.size else 0.0
            if not heard:
                continue
            (bus[t["output"]] if t.get("output") in bus else mix)[:] += x
            rev += x * rv[:, None]
            ech += x * ec[:, None]
        for sid, st in stacks.items():
            x, rv, ec = self._strip(st, bus[sid], raw, b0, b1, n)
            heard = audible(st)
            self.levels[sid] = float(np.abs(x).max()) if heard and x.size else 0.0
            if not heard:
                continue
            mix += x
            rev += x * rv[:, None]
            ech += x * ec[:, None]
        mix += self.reverb.run(rev) * 0.9 + self.echo.run(ech) * 0.8
        mix = self._run_fxs(self.p.get("master") or {}, self.master_fx, mix, {}, b0, b1)
        mix *= db(float((self.p.get("master") or {}).get("volume", 0)))
        if self.mastering.on:                          # the assistant's master, its own limiter last
            mix = self.mastering.run(mix)
            self.levels["master"] = float(np.abs(mix).max()) if mix.size else 0.0
            self.pos += n
            return mix
        # a limiter that never lets the peak past -0.3 dBFS, easing back over a quarter second
        peak = float(np.abs(mix).max()) if mix.size else 0.0
        target = min(1.0, 0.966 / peak) if peak > 0 else 1.0
        new = target if target < self.lim_gain else self.lim_gain + (1.0 - self.lim_gain) * min(1.0, n / (0.25 * SR))
        ramp = np.linspace(self.lim_gain, new, n, dtype=np.float32)[:, None]
        mix = np.clip(mix * ramp, -0.98, 0.98)
        self.lim_gain = new
        self.levels["master"] = float(np.abs(mix).max()) if mix.size else 0.0
        self.pos += n
        return mix


def song_length(project: dict) -> float:
    """In beats: where the last region ends (with its loops)."""
    end = 0.0
    for r in project.get("regions", []):
        end = max(end, float(r["start"]) + float(r.get("length", 4)) * max(1, int(r.get("loops", 1))))
    return end


def render_song(project: dict, audio_dir: Path = None, tracks: list = None, tail: float = 2.0, start_beats: float = 0.0, end_beats: float = None) -> np.ndarray:
    """The whole song (or only some tracks: stems), as stereo float32 at 48 kHz, with `tail` seconds for echoes."""
    p = json.loads(json.dumps(project))
    if tracks is not None:
        wanted = set(tracks)
        for t in p.get("tracks", []):                          # a stack plays when any track asked for goes into it
            if t.get("kind") == "stack" and any(o.get("output") == t["id"] for o in p["tracks"] if o["id"] in wanted):
                wanted.add(t["id"])
        for t in p.get("tracks", []):
            t["mute"] = t["id"] not in wanted
            t["solo"] = False
    tm = TempoMap(p)
    end = song_length(p) if end_beats is None else end_beats
    total = int((tm.seconds(end) - tm.seconds(start_beats) + tail) * SR)
    m = Mixer(p, audio_dir)
    m.seek(int(tm.seconds(start_beats) * SR))
    out = np.zeros((max(0, total), 2), np.float32)
    k = 0
    while k < total:
        n = min(BLOCK, total - k)
        out[k:k + n] = m.render(BLOCK)[:n]
        k += n
    return out


def _files_in(thing) -> list:
    """Every file a region or an instrument names ("file" anywhere in it)."""
    out = []
    if isinstance(thing, dict):
        for k, v in thing.items():
            if k == "file" and isinstance(v, str) and v:
                out.append(v)
            elif isinstance(v, (dict, list)):
                out += _files_in(v)
    elif isinstance(thing, list):
        for v in thing:
            out += _files_in(v)
    return out


def freeze_key(project: dict, t: dict, audio_dir: Path = None) -> str:
    """What a track's frozen sound depends on: its regions, instrument, effects and their drawn knobs, the song's key
    (loops follow it) and timing; the tracks its sidechain listens to, whole (their instruments and effects too, not
    only their regions); and each sound file any of them plays, by its size and when it changed (one edited where it
    is). Its fader, pan and sends aren't in it: they stay live."""
    regions = [r for r in project.get("regions", []) if r.get("track") == t["id"]]
    auto = {k: v for k, v in (t.get("automation") or {}).items() if k.startswith("fx.")}
    keys = {(f.get("params") or {}).get("key") for f in t.get("effects", [])} - {None, ""}
    others = [r for r in project.get("regions", []) if r.get("track") in keys]       # what its sidechain listens to
    sources = [{k: v for k, v in x.items() if k in ("instrument", "effects", "midiFx", "kind", "automation")}
               for x in project.get("tracks", []) if x.get("id") in keys]
    files = []
    for f in sorted(set(_files_in([regions, others, t.get("instrument"), sources]))):
        try:
            st = os.stat(resolve(f, audio_dir))
            files.append([f, st.st_size, st.st_mtime_ns])
        except OSError:
            files.append([f, None, None])
    return hashlib.sha1(json.dumps([regions, t.get("instrument"), t.get("effects"), auto, t.get("midiFx"), others, project.get("tempo"),
                                    project.get("tempoChanges"), project.get("key"), project.get("mode"), t.get("kind"), sources, files],
                                   sort_keys=True, default=str).encode()).hexdigest()


def render_track(project: dict, tid: str, audio_dir: Path = None, tail: float = 4.0) -> np.ndarray:
    """A track's own sound for the whole song: its instrument and effects (their knobs as drawn), not its fader, pan
    or sends. What freezing and bouncing keep."""
    p = json.loads(json.dumps(project))
    t = next((x for x in p.get("tracks", []) if x["id"] == tid), None)
    if t is None:
        return np.zeros((0, 2), np.float32)
    t.update(volume=0.0, pan=0.0, reverb=0.0, echo=0.0, mute=False, solo=False, frozen=None, output="")
    t["automation"] = {k: v for k, v in (t.get("automation") or {}).items() if k.startswith("fx.")}
    keys = {(f.get("params") or {}).get("key") for f in t.get("effects", [])} - {None, ""}
    p["tracks"] = [t] + [x for x in p["tracks"] if x["id"] in keys]
    m = Mixer(p, audio_dir)
    tm = m.tm
    mine = [r for r in p.get("regions", []) if r.get("track") == tid]
    end = max([float(r["start"]) + float(r.get("length", 4)) * max(1, int(r.get("loops", 1))) for r in mine] or [0.0])
    total = int((tm.seconds(end) + tail) * SR)
    out = np.zeros((max(0, total), 2), np.float32)
    k = 0
    while k < total:
        n = min(BLOCK, total - k)
        b0, b1 = tm.beat(k / SR), tm.beat((k + n) / SR)
        raw = {x["id"]: m.track_block(x, k, n) for x in p["tracks"]}
        x, _rv, _ec = m._strip(t, raw[tid], raw, b0, b1, n)
        out[k:k + n] = x
        k += n
    # the tail, cut where it's died away
    loud = np.nonzero(np.abs(out).max(axis=1) > 1e-5)[0] if len(out) else []
    return out[:int(loud[-1]) + 1] if len(loud) else out[:0]


def write_wav(path: str, audio: np.ndarray, bits: int = 24) -> None:
    """A stereo WAV, written beside the file, flushed and moved into place: a full disk leaves the old file (or none),
    never half of one."""
    import tempfile
    import huginn_store
    a = np.asarray(audio, np.float32)
    if a.ndim == 1:
        a = a[:, None]
    if a.ndim != 2 or a.shape[1] not in (1, 2):
        raise ValueError(f"a sound is frames × 1 or 2 channels, not {a.shape}")
    if a.shape[1] == 1:
        a = np.repeat(a, 2, axis=1)
    a = np.clip(np.nan_to_num(a, nan=0.0, posinf=1.0, neginf=-1.0), -1, 1)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target_mode = huginn_store._target_mode(target, None, True, False)
    fd, part = tempfile.mkstemp(dir=str(target.parent), prefix=f".{target.name}.", suffix=".part.wav")
    try:
        try:
            huginn_store._set_mode(fd, target_mode)
            with os.fdopen(fd, "wb") as fh:
                fd = -1
                _write_wav_stream(fh, a, bits)
                fh.flush()
                os.fsync(fh.fileno())
        finally:
            if fd >= 0:
                os.close(fd)
        if not os.path.isfile(part) or os.path.getsize(part) == 0:
            raise OSError("WAV couldn't be written")
        os.replace(part, target)
        huginn_store._fsync_dir(target.parent)
    except BaseException:
        Path(part).unlink(missing_ok=True)
        raise


def _write_wav_stream(fh, a: np.ndarray, bits: int) -> None:
    if bits == 16:
        data = (a * 32767).astype("<i2").tobytes()
    else:
        v = (a * 8388607).astype(np.int32).reshape(-1)
        b = np.empty((v.size, 3), np.uint8)
        b[:, 0], b[:, 1], b[:, 2] = v & 0xFF, (v >> 8) & 0xFF, (v >> 16) & 0xFF
        data = b.tobytes()
    align = 2 * bits // 8
    fh.write(b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVE")
    fh.write(b"fmt " + struct.pack("<IHHIIHH", 16, 1, 2, SR, SR * align, align, bits))
    fh.write(b"data" + struct.pack("<I", len(data)) + data)


def encode(audio: np.ndarray, target: str, kind: str) -> bool:
    """FLAC, MP3, Ogg or AAC through ffmpeg (raw float in, so nothing is lost on the way)."""
    import huginn_store
    codec = {"flac": ["-c:a", "flac"], "mp3": ["-c:a", "libmp3lame", "-b:a", "256k"], "ogg": ["-c:a", "libvorbis", "-q:a", "7"],
             "m4a": ["-c:a", "aac", "-b:a", "256k"]}.get(kind)
    if not codec or not shutil.which("ffmpeg"):
        return False
    raw = np.ascontiguousarray(audio, np.float32).tobytes()
    try:
        with huginn_store.staged_write(target, mode=None, preserve_mode=True, suffix=f".part.{kind}") as tmp:
            r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "-"] + codec + [str(tmp)],
                               input=raw, capture_output=True, timeout=900)
            if r.returncode != 0 or not tmp.is_file() or tmp.stat().st_size == 0:
                raise OSError("ffmpeg encode failed")
    except (OSError, subprocess.SubprocessError):
        return False
    return True


# ------------------------------------------------------------------------------------------------ MIDI files
def _vlq(n: int) -> bytes:
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append(0x80 | (n & 0x7F))
        n >>= 7
    return bytes(reversed(out))


def write_midi(tracks: list, tempo: float, sig=(4, 4), in_seconds: bool = False, names: list = None, project: dict = None) -> bytes:
    """A Standard MIDI File (type 1). tracks: [{channel, program, notes: [(start, dur, pitch, vel)], cc: [(start,
    kind, value)]}] in beats (or seconds with in_seconds); cc kinds: sustain (0 or 1), mod (0..1), bend (−1..1). With `project`, its tempo changes (a glide as small steps, an eighth of a beat
    apart: MIDI has no glides) and time-signature changes go in too."""
    ppq = 480
    conv = (lambda x: x * tempo / 60.0) if in_seconds else (lambda x: x)
    head = b"MThd" + struct.pack(">IHHH", 6, 1, len(tracks) + 1, ppq)
    cond = [(0, 0, b"\xFF\x51\x03" + int(60_000_000 / tempo).to_bytes(3, "big")),
            (0, 1, b"\xFF\x58\x04" + bytes([sig[0], int(math.log2(sig[1])), 24, 8]))]
    if project is not None:
        tm, mm = TempoMap(project), MeterMap(project)
        for i in range(1, len(tm.pts)):
            b1, bpm, glide = tm.pts[i]
            if glide:
                b0 = tm.pts[i - 1][0]
                steps = max(1, int((b1 - b0) * 8))
                for k in range(1, steps):
                    b = b0 + (b1 - b0) * k / steps
                    cond.append((int(round(b * ppq)), 0, b"\xFF\x51\x03" + int(60_000_000 / tm.tempo_at(b)).to_bytes(3, "big")))
            cond.append((int(round(b1 * ppq)), 0, b"\xFF\x51\x03" + int(60_000_000 / bpm).to_bytes(3, "big")))
        for b, sg in mm.pts[1:]:
            cond.append((int(round(b * ppq)), 1, b"\xFF\x58\x04" + bytes([int(sg[0]), int(math.log2(int(sg[1]))), 24, 8])))
    cond.sort(key=lambda e: (e[0], e[1]))
    meta, last = b"", 0
    for tick, _k, ev in cond:
        meta += _vlq(tick - last) + ev
        last = tick
    meta += b"\x00\xFF\x2F\x00"
    chunks = [b"MTrk" + struct.pack(">I", len(meta)) + meta]
    for k, t in enumerate(tracks):
        ch = int(t.get("channel", 0)) & 0x0F
        events = []
        for st, d, p, v in t["notes"]:
            a = int(round(conv(st) * ppq))
            b = int(round(conv(st + d) * ppq))
            p, v = max(0, min(127, int(p))), max(1, min(127, int(v)))      # (clamped: velocity 128 isn't a note-off)
            events.append((a, 2, bytes([0x90 | ch, p, v])))
            events.append((max(a + 1, b), 0, bytes([0x80 | ch, p, 0])))
        for st, kind, v in t.get("cc") or []:                   # the pedal, the mod wheel and pitch bend
            tick = int(round(conv(st) * ppq))
            if kind == "sustain":
                events.append((tick, 1, bytes([0xB0 | ch, 64, 127 if float(v) > 0.5 else 0])))
            elif kind == "mod":
                events.append((tick, 1, bytes([0xB0 | ch, 1, max(0, min(127, int(round(float(v) * 127))))])))
            elif kind == "bend":
                val = max(0, min(16383, 8192 + int(round(float(v) * 8191))))
                events.append((tick, 1, bytes([0xE0 | ch, val & 0x7F, val >> 7])))
        events.sort(key=lambda e: (e[0], e[1]))
        body = b""
        if names and k < len(names):
            nm = names[k].encode()[:120]
            body += b"\x00\xFF\x03" + _vlq(len(nm)) + nm
        body += b"\x00" + bytes([0xC0 | ch, int(t.get("program", 0)) & 0x7F])
        last = 0
        for tick, _, ev in events:
            body += _vlq(tick - last) + ev
            last = tick
        body += b"\x00\xFF\x2F\x00"
        chunks.append(b"MTrk" + struct.pack(">I", len(body)) + body)
    return head + b"".join(chunks)


def read_midi(data: bytes) -> dict:
    """A Standard MIDI File -> {tempo, sig, tempoChanges, sigChanges, tracks: [{name, channel, program, notes:
    [(start, dur, pitch, vel)], cc: {sustain, mod, bend: [[beat, value]]}}]} with times in beats: the first tempo
    and signature, and the changes after them."""
    if data[:4] != b"MThd" or len(data) < 14:
        raise ValueError("not a MIDI file")
    _, fmt, ntrk, div = struct.unpack(">IHHH", data[4:14])
    ppq = div if not div & 0x8000 else 480
    if ppq <= 0:
        raise ValueError("a MIDI file with no beat length")
    pos = 14
    tempo, sig = 120.0, (4, 4)
    tempos, sigs = [], []                             # (beat, bpm), (beat, (num, den)) wherever they come
    out = []
    for _ in range(ntrk):
        if data[pos:pos + 4] != b"MTrk":
            break
        size = struct.unpack(">I", data[pos + 4:pos + 8])[0]
        chunk = data[pos + 8:pos + 8 + size]
        pos += 8 + size
        i, tick, status = 0, 0, 0
        name, program, chans = "", 0, {}
        on = {}
        notes = []
        cc = {}
        while i < len(chunk):
            delta = 0
            while True:
                b = chunk[i]
                i += 1
                delta = (delta << 7) | (b & 0x7F)
                if not b & 0x80:
                    break
            tick += delta
            b = chunk[i]
            if b & 0x80:
                status = b
                i += 1
            if status == 0xFF:
                kind = chunk[i]
                i += 1
                ln = 0
                while True:
                    c = chunk[i]
                    i += 1
                    ln = (ln << 7) | (c & 0x7F)
                    if not c & 0x80:
                        break
                body = chunk[i:i + ln]
                i += ln
                if kind == 0x51 and ln == 3 and len(body) == 3 and int.from_bytes(body, "big") > 0:     # (0 µs a beat: left out)
                    tempos.append((tick / ppq, max(20.0, min(400.0, 60_000_000 / int.from_bytes(body, "big")))))
                elif kind == 0x58 and ln >= 2 and len(body) >= 2 and 1 <= body[0] <= 32 and body[1] <= 5:
                    sigs.append((tick / ppq, (body[0], 2 ** body[1])))
                elif kind == 0x03:
                    name = body.decode(errors="replace")
                status = 0
            elif status in (0xF0, 0xF7):
                ln = 0
                while True:
                    c = chunk[i]
                    i += 1
                    ln = (ln << 7) | (c & 0x7F)
                    if not c & 0x80:
                        break
                i += ln
            else:
                hi, ch = status & 0xF0, status & 0x0F
                nb = 1 if hi in (0xC0, 0xD0) else 2
                d = chunk[i:i + nb]
                i += nb
                chans[ch] = chans.get(ch, 0) + 1
                if hi == 0xC0:
                    program = d[0]
                elif hi == 0xB0 and d[0] == 64:
                    cc.setdefault("sustain", []).append([round(tick / ppq, 4), 1.0 if d[1] >= 64 else 0.0])
                elif hi == 0xB0 and d[0] == 1:
                    cc.setdefault("mod", []).append([round(tick / ppq, 4), round(d[1] / 127, 3)])
                elif hi == 0xE0:
                    cc.setdefault("bend", []).append([round(tick / ppq, 4), round(max(-1.0, min(1.0, ((d[0] | d[1] << 7) - 8192) / 8191)), 3)])
                elif hi == 0x90 and d[1] > 0:
                    on.setdefault((ch, d[0]), []).append((tick, d[1]))
                elif hi == 0x80 or (hi == 0x90 and d[1] == 0):
                    if on.get((ch, d[0])):
                        t0, v = on[(ch, d[0])].pop(0)
                        notes.append((t0 / ppq, max(1, tick - t0) / ppq, d[0], v))
        if notes:
            ch = max(chans, key=chans.get) if chans else 0
            out.append({"name": name, "channel": ch, "program": program, "notes": sorted(notes), "cc": cc})
    tempos.sort(key=lambda x: x[0])
    sigs.sort(key=lambda x: x[0])
    if tempos and tempos[0][0] < 1e-6:
        tempo = tempos[0][1]
    if sigs and sigs[0][0] < 1e-6:
        sig = sigs[0][1]
    changes, last = [], tempo
    for b, bpm in tempos:
        if b > 1e-6 and abs(bpm - last) > 0.05:
            changes.append({"beat": round(b, 4), "bpm": round(bpm, 2)})
            last = bpm
    meters, lastsig = [], tuple(sig)
    for b, sg in sigs:
        if b > 1e-6 and tuple(sg) != lastsig:
            meters.append({"beat": round(b, 4), "sig": [int(sg[0]), int(sg[1])]})
            lastsig = tuple(sg)
    return {"tempo": tempo, "sig": sig, "tempoChanges": changes, "sigChanges": meters, "tracks": out}


# ------------------------------------------------------------------------------------------------ loops and the drummer
SCALES = {"major": [0, 2, 4, 5, 7, 9, 11], "minor": [0, 2, 3, 5, 7, 8, 10]}
PROGRESSIONS = {"pop": [0, 4, 5, 3], "ballad": [0, 5, 3, 4], "minor": [0, 5, 2, 6], "uplift": [3, 4, 0, 5]}
DRUM_STYLES = {
    # per 16 steps: kick, snare, hat (velocity 0..1)
    "pop": ([1, 0, 0, 0, 0, 0, 0, .6, 1, 0, .5, 0, 0, 0, 0, 0], [0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0], [.8, .4, .7, .4] * 4),
    "rock": ([1, 0, 0, 0, 0, 0, 0, 0, 1, 0, 1, 0, 0, 0, 0, 0], [0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0], [.9, 0, .7, 0] * 4),
    "hiphop": ([1, 0, 0, 0, 0, 0, 0, 1, 0, 0, 1, 0, 0, 0, 0, 0], [0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, .3], [.8, .3, .6, .3, .8, .3, .6, .5] * 2),
    "house": ([1, 0, 0, 0] * 4, [0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0], [0, 0, .9, 0] * 4),
    "funk": ([1, 0, 0, .7, 0, 0, 1, 0, 0, 0, .6, 0, 0, .5, 0, 0], [0, 0, 0, 0, 1, 0, 0, .3, 0, .3, 0, 0, 1, 0, 0, .4], [.8, .5] * 8),
    "trap": ([1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0], [0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0], [.8, .5, .8, .5, .8, .5, .8, .5, .8, .4, .6, .3, .8, .5, .9, .7]),
}


def drummer(style: str, complexity: float, loudness: float, bars: int, beats_per_bar: float = 4, fills: float = 0.5, seed: int = 1) -> list:
    """A drum part as notes: the style's groove, busier with complexity (ghost notes, open hats, extra kicks),
    harder with loudness (ride instead of hats, stronger hits), and a fill at the end of every fourth bar.
    `beats_per_bar` in quarter notes, as the song's bars are (3.5 in 7/8): the grid follows it, the groove going on
    round its sixteen steps in a longer bar, so each bar starts where the song's does (7/8 was played as 4/4, and
    drifted a half beat a bar)."""
    kick, snare, hat = DRUM_STYLES.get(style, DRUM_STYLES["pop"])
    rng = np.random.default_rng(seed)
    notes = []
    beats_per_bar = max(0.25, float(beats_per_bar))
    steps = max(1, int(round(beats_per_bar * 4)))
    vel = lambda v: int(max(1, min(127, (45 + 70 * loudness) * v + rng.integers(-6, 7))))
    for bar in range(bars):
        base = bar * beats_per_bar
        fill = fills > 0.05 and bar % 4 == 3
        for s in range(steps):
            k16 = s % 16
            t = base + s / 4
            in_fill = fill and s >= steps - (4 if fills < 0.5 else 8)
            if in_fill:
                tom = [50, 48, 47, 45, 43, 41][(s - (steps - 8)) % 6]
                if s % 2 == 0 or complexity > 0.6:
                    notes.append({"t": t, "d": 0.25, "p": tom if s % 4 else 38, "v": vel(0.9)})
                continue
            if kick[k16] > 0 and (kick[k16] >= 0.6 or complexity > 0.35):
                notes.append({"t": t, "d": 0.25, "p": 36, "v": vel(kick[k16])})
            elif complexity > 0.75 and k16 in (3, 11) and rng.random() < complexity - 0.6:
                notes.append({"t": t, "d": 0.25, "p": 36, "v": vel(0.5)})
            if snare[k16] > 0 and (snare[k16] >= 0.5 or complexity > 0.45):
                notes.append({"t": t, "d": 0.25, "p": 38 if style not in ("house", "trap") or snare[k16] < 1 else 39, "v": vel(snare[k16])})
            elif complexity > 0.55 and k16 % 2 == 1 and rng.random() < (complexity - 0.5) * 0.5:
                notes.append({"t": t, "d": 0.25, "p": 38, "v": vel(0.25)})          # ghost notes
            hv = hat[k16]
            if hv == 0 and complexity > 0.65 and rng.random() < complexity - 0.3:
                hv = 0.35                                       # busier: the hats fill in the sixteenths
            if hv > 0 and (hv >= 0.5 or complexity > 0.3):
                pitch = 51 if loudness > 0.75 and style in ("rock", "pop") else (46 if complexity > 0.7 and k16 in (6, 14) else 42)
                notes.append({"t": t, "d": 0.25, "p": pitch, "v": vel(hv)})
        if bar % 8 == 0 and loudness > 0.4:
            notes.append({"t": base, "d": 0.5, "p": 49, "v": vel(0.9)})
    return notes


def chord_notes(key: int, mode: str, degree: int, octave: int = 4, size: int = 3) -> list:
    sc = SCALES.get(mode, SCALES["major"])
    root = 12 * (octave + 1) + key
    return [root + sc[(degree + 2 * k) % 7] + 12 * ((degree + 2 * k) // 7) for k in range(size)]


LOOPS = [
    # id, name, family, instrument, style, bars
    ("drums-pop", "Pop Groove", "Drums", "drums", "pop", 4), ("drums-rock", "Rock Steady", "Drums", "drums", "rock", 4),
    ("drums-hiphop", "Boom Bap", "Drums", "vintage", "hiphop", 4), ("drums-house", "Four on the Floor", "Drums", "electronic", "house", 4),
    ("drums-funk", "Funk Pocket", "Drums", "drums", "funk", 4), ("drums-trap", "Trap Rolls", "Drums", "electronic", "trap", 4),
    ("bass-root", "Root Bass", "Bass", "bass", "root", 4), ("bass-walk", "Walking Bass", "Bass", "fingered", "walk", 4),
    ("bass-octave", "Octave Pulse", "Bass", "bass", "octave", 4),
    ("keys-pop", "Pop Chords", "Keys", "grand", "pop", 4), ("keys-ballad", "Ballad Piano", "Keys", "grand", "ballad", 4),
    ("keys-epiano", "Soul Keys", "Keys", "epiano", "minor", 4), ("organ-rock", "Rock Organ", "Keys", "organ", "pop", 4),
    ("pad-warm", "Warm Pad", "Synth", "pad", "ballad", 4), ("pad-uplift", "Uplifting Pad", "Synth", "pad", "uplift", 4),
    ("arp-pluck", "Pluck Arpeggio", "Synth", "pluck", "pop", 4), ("lead-hook", "Synth Hook", "Synth", "lead", "minor", 4),
    ("strings-swell", "String Swell", "Strings", "strings", "ballad", 4),
]


def loop_notes(loop_id: str, key: int = 0, mode: str = "major", beats_per_bar: float = 4) -> list:
    """A loop's notes in the song's key: drum grooves, bass lines and chord parts made from a chord progression.
    Their figures are a 4/4 bar's: a longer bar plays them again to its end (it used to fall quiet after the fourth
    beat), a shorter one cuts them off at its end."""
    lp = next((x for x in LOOPS if x[0] == loop_id), None)
    if lp is None:
        return []
    beats_per_bar = max(0.25, float(beats_per_bar))

    def across(figure):
        """(t, d, *rest) of a four-beat figure, again every four beats to the bar's end, none past it."""
        off = 0.0
        while off < beats_per_bar - 1e-6:
            for t, d, *rest in figure:
                if off + t < beats_per_bar - 1e-6:
                    yield (off + t, min(d, beats_per_bar - off - t), *rest)
            off += 4.0
    _, _, fam, _inst, style, bars = lp
    if fam == "Drums":
        return drummer(style, 0.55, 0.6, bars, beats_per_bar, fills=0.4, seed=int(hashlib.sha256(loop_id.encode()).hexdigest()[:4], 16))   # (the same loop every time Tempo starts)
    prog = PROGRESSIONS.get(style if style in PROGRESSIONS else "pop", PROGRESSIONS["pop"])
    notes = []
    for bar in range(bars):
        deg = prog[bar % len(prog)]
        base = bar * beats_per_bar
        if fam == "Bass":
            root = chord_notes(key, mode, deg, 2, 1)[0]
            if style == "walk":
                sc = SCALES[mode]
                for b in range(int(math.ceil(beats_per_bar - 1e-6))):
                    p = root + [0, sc[2], sc[4], sc[5] if b % 4 == 3 else sc[4]][b % 4]
                    notes.append({"t": base + b, "d": min(0.9, beats_per_bar - b), "p": p, "v": 96})
            elif style == "octave":
                for e in range(int(math.ceil(beats_per_bar * 2 - 1e-6))):
                    notes.append({"t": base + e / 2, "d": 0.4, "p": root + (12 if e % 2 else 0), "v": 100 if e % 2 == 0 else 84})
            else:
                for t, d, fifth in across(((0, 1.5, 0), (1.5, 0.5, 0), (2, 1.5, 0), (3.5, 0.5, 7))):
                    notes.append({"t": base + t, "d": d, "p": root + fifth, "v": 100})
        elif loop_id.startswith("arp"):
            ch = chord_notes(key, mode, deg, 4, 3) + [chord_notes(key, mode, deg, 5, 1)[0]]
            for s in range(int(round(beats_per_bar * 4))):
                notes.append({"t": base + s / 4, "d": 0.24, "p": ch[[0, 1, 2, 3, 2, 1][s % 6]], "v": 88 if s % 4 else 104})
        elif loop_id.startswith("lead"):
            sc = SCALES[mode]
            motif = [(0, 0.5, 4), (0.5, 0.5, 2), (1, 1, 0), (2.5, 0.5, 2), (3, 1, 4)] if bar % 2 == 0 else [(0, 1, 5), (1, 0.5, 4), (1.5, 0.5, 2), (2, 2, 0)]
            for t, d, s_ in across(motif):
                notes.append({"t": base + t, "d": d, "p": 12 * 6 + key + sc[(deg + s_) % 7], "v": 100})
        else:                                                   # chords: held (pads, strings) or played in a rhythm (keys)
            ch = chord_notes(key, mode, deg, 4, 3) + ([chord_notes(key, mode, deg, 3, 1)[0]] if fam != "Strings" else [])
            if fam in ("Synth", "Strings") or style == "ballad":
                for p in ch:
                    notes.append({"t": base, "d": beats_per_bar - 0.05, "p": p, "v": 84})
            else:
                for t, d in across(((0, 1.4), (1.5, 0.45), (2, 1.4), (3.5, 0.45))):
                    for p in ch:
                        notes.append({"t": base + t, "d": d, "p": p, "v": 90 if t % 4 in (0, 2) else 72})
    return notes



# ------------------------------------------------------------------ pass five: drums into notes, chords, picture
DRUM_PITCH = {"kick": 36, "snare": 38, "hat": 42}
OFFSET_DRUMS = 850                                         # where in its frame a found onset is (measured on Tempo's own kit)
BAND_EDGES = np.geomspace(30.0, 16000.0, 41)                 # forty bands, even to the ear


def _band_powers(mono: np.ndarray, N: int, hop: int, sr: int = SR) -> np.ndarray:
    """The power in each of forty log-spaced bands, frame by frame (worked in pieces, so a long song needs little memory)."""
    f = np.fft.rfftfreq(N, 1 / sr)
    which = np.digitize(f, BAND_EDGES) - 1
    keep = (which >= 0) & (which < len(BAND_EDGES) - 1)
    M = np.zeros((len(f), len(BAND_EDGES) - 1))
    M[np.nonzero(keep)[0], which[keep]] = 1.0
    starts = np.arange(0, max(0, len(mono) - N), hop)
    win = np.hanning(N)
    out = np.zeros((len(starts), M.shape[1]))
    for k in range(0, len(starts), 2048):
        idx = starts[k:k + 2048][:, None] + np.arange(N)[None, :]
        spec = np.abs(np.fft.rfft(mono[idx] * win, axis=1)) ** 2
        out[k:k + len(idx)] = spec @ M
    return out


def _proto(centre: float, width: float) -> np.ndarray:
    c = np.sqrt(BAND_EDGES[:-1] * BAND_EDGES[1:])
    return np.exp(-((np.log(c) - math.log(centre)) / width) ** 2)


def drum_hits(x: np.ndarray, sr: int = SR) -> list:
    """The hits in a drum recording: [(seconds, "kick" | "snare" | "hat", strength 0..1)]. Onsets from the rise in
    forty bands; each onset's new sound split between a kick, a snare and a hi-hat (non-negative least squares on
    their spectra, which are first guessed and then learnt from the recording itself), so hits on the same moment
    are each found."""
    from scipy.optimize import nnls
    mono = (x.mean(axis=1) if x.ndim == 2 else x).astype(np.float64)
    N, hop = 1024, 256
    if len(mono) < N * 2:
        return []
    mono = np.concatenate([np.zeros(2 * N), mono, np.zeros(N)])    # (a hit right at the start has a silence before it)
    B = _band_powers(mono, N, hop, sr)
    L = 10 * np.log10(B + 1e-10)
    rise = np.maximum(0.0, L[2:] - np.maximum(L[1:-1], L[:-2]))
    nov = np.concatenate([[0.0, 0.0], (rise * (L[2:] > L.max() - 75)).sum(axis=1)])
    if nov.max() <= 0:
        return []
    from scipy.ndimage import median_filter
    floor = median_filter(nov, size=31) + 0.12 * np.percentile(nov, 99.5)
    peaks = [i for i in range(2, len(nov) - 6) if nov[i] > floor[i] and nov[i] == nov[max(0, i - 3):i + 4].max()]
    onsets = []
    for i in peaks:                                    # no two within 30 ms
        if onsets and (i - onsets[-1]) * hop / sr < 0.03:
            if nov[i] > nov[onsets[-1]]:
                onsets[-1] = i
            continue
        onsets.append(i)
    if not onsets:
        return []
    # each onset's new sound, as power (sounds at the same moment add up as power, so they can be told apart)
    D = np.array([np.maximum(0.0, B[i:i + 6].max(axis=0) - B[max(0, i - 3):i].mean(axis=0)) for i in onsets])
    # first guesses: a kick is low (50-200 Hz), a snare's crack is noise round 2-7 kHz over a body, a hat is all highs
    T = np.stack([_proto(90, 0.5) ** 2, _proto(210, 0.3) ** 2 + 0.8 * _proto(4500, 0.6) ** 2, _proto(11000, 0.4) ** 2])
    T = T / np.linalg.norm(T, axis=1, keepdims=True)
    c = np.sqrt(BAND_EDGES[:-1] * BAND_EDGES[1:])
    room = np.stack([c < 1500, (c > 120) & (c < 9000), c > 5000]).astype(float)   # what each may learn: a kick's click isn't a hat
    for _round in range(4):                            # the kit's own sound, learnt from its clearest hits
        A = np.array([nnls(T.T, d)[0] for d in D])
        parts = A[:, :, None] * T[None, :, :]
        share = (parts ** 2).sum(axis=2) / np.maximum((parts ** 2).sum(axis=(1, 2))[:, None], 1e-20)
        fresh = []
        for k in range(3):
            clear = share[:, k] > 0.8
            if clear.sum() >= 2:
                v = (D[clear] / np.maximum(np.linalg.norm(D[clear], axis=1, keepdims=True), 1e-12)).mean(axis=0)
                v = v * room[k]
                fresh.append(0.5 * T[k] + 0.5 * v / max(np.linalg.norm(v), 1e-12))
            else:
                fresh.append(T[k])
        T = np.stack(fresh)
        T = T / np.linalg.norm(T, axis=1, keepdims=True)
    A = np.array([nnls(T.T, d)[0] for d in D])
    parts = A[:, :, None] * T[None, :, :]
    share = (parts ** 2).sum(axis=2) / np.maximum((parts ** 2).sum(axis=(1, 2))[:, None], 1e-20)
    # what each drum leaves in the others' parts on its own (a kick's click in the hat's): the least of it over the
    # hits where that drum leads, taken away before deciding what else was hit there
    lead = share.argmax(axis=1)
    leak = np.zeros((3, 3))
    for a in range(3):
        mine = (lead == a) & (share[:, a] > 0.5)
        if mine.sum():
            for b in range(3):
                if b != a:
                    r = A[mine, b] / np.maximum(A[mine, a], 1e-12)
                    leak[a, b] = float(np.percentile(r, 10) if len(r) >= 5 else r.min())
    rest = A - A @ leak                                # (leak[a, b]: how much of b one of a brings)
    out = []
    for k, name in enumerate(("kick", "snare", "hat")):
        mine = (lead == k) & (share[:, k] > 0.5)
        strong = float(np.percentile(A[mine, k], 75)) if mine.any() else 0.0
        if strong <= 0:
            continue
        for j, i in enumerate(onsets):
            if rest[j, k] > 0.2 * strong:                  # (power: a hit half as hard is a quarter of it)
                t = max(0.0, (i * hop + OFFSET_DRUMS - 2 * N) / sr)
                out.append((round(t, 4), name, round(float(min(1.0, rest[j, k] / strong)), 3)))
    return sorted(out)


def hits_to_notes(hits: list, beat_of, start_beat: float) -> list:
    """Drum hits as notes for a drum track's region, in beats from its start (velocity from how hard)."""
    out = []
    for t, name, strength in hits:
        b = beat_of(t) - start_beat
        if b >= 0:
            out.append({"t": round(b, 4), "d": 0.25, "p": DRUM_PITCH[name], "v": int(round(45 + 82 * max(0.0, min(1.0, strength))))})
    return out


CHORD_ROOTS = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]


def chroma_of(x: np.ndarray, t0: float, t1: float, sr: int = SR) -> np.ndarray:
    """How much of each of the twelve notes sounds between two moments (60 Hz to 1.2 kHz, every octave alike)."""
    mono = (x.mean(axis=1) if x.ndim == 2 else x).astype(np.float64)
    a, b = int(max(0.0, t0) * sr), int(max(0.0, t1) * sr)
    seg = mono[a:b]
    out = np.zeros(12)
    N = 8192
    if len(seg) < N // 2:
        return out
    if len(seg) < N:
        seg = np.pad(seg, (0, N - len(seg)))
    f = np.fft.rfftfreq(N, 1 / sr)
    use = (f >= 60) & (f <= 1200)
    pc = (np.round(12 * np.log2(f[use] / 440.0) + 69).astype(int)) % 12
    tilt = (f[use] / 100.0) ** -0.3                    # the notes' own pitches count a little more than their overtones
    for s in range(0, len(seg) - N + 1, N // 2):
        mag = np.abs(np.fft.rfft(seg[s:s + N] * np.hanning(N)))[use]
        mag = mag * (mag > 0.05 * mag.max())               # (peaks: the noise between notes says nothing)
        out += np.bincount(pc, weights=mag * tilt, minlength=12)
    return out


def notes_chroma(notes: list, b0: float, b1: float) -> np.ndarray:
    """The same from written notes: each note for as long as it sounds between two beats, by how hard it's played."""
    out = np.zeros(12)
    for n in notes:
        a, e = float(n["t"]), float(n["t"]) + float(n["d"])
        over = min(e, b1) - max(a, b0)
        if over > 0:
            out[int(n["p"]) % 12] += over * (0.4 + int(n.get("v", 100)) / 127) * (1.6 if int(n["p"]) < 52 else 1.0)
    return out


def _templates() -> list:
    """Major and minor triads as they sound: each note with its overtones (an E's fifth overtone is a G#, which
    mustn't make E minor sound major)."""
    over = [(round(12 * math.log2(h)) % 12, 0.6 ** (h - 1)) for h in range(1, 7)]
    out = []
    for r in range(12):
        for minor in (False, True):
            v = np.zeros(12)
            for note, w in ((r, 1.0), ((r + (3 if minor else 4)) % 12, 0.9), ((r + 7) % 12, 0.8)):
                for step, hw in over:
                    v[(note + step) % 12] += w * hw
            out.append((CHORD_ROOTS[r] + ("m" if minor else ""), v / np.linalg.norm(v)))
    return out


def name_chords(chromas: list, stay: float = 0.08) -> list:
    """The chord of each stretch (major and minor triads), choosing the best path through them all: a change has to be
    worth a little more than staying, so a passing note doesn't make a chord. "" where nothing sounds."""
    tpl = _templates()
    T = np.stack([v for _n, v in tpl])
    loud = [float(np.linalg.norm(c)) for c in chromas]
    top = max(loud + [1e-12])
    # a quiet stretch (a chord dying away) counts for less than one where it's struck
    scores = [(T @ (c / max(np.linalg.norm(c), 1e-12))) * math.sqrt(loud[k] / top) for k, c in enumerate(chromas)]
    n = len(chromas)
    if not n:
        return []
    best, back = scores[0].copy(), []
    for k in range(1, n):
        stay_or_move = best[:, None] - stay * (1 - np.eye(len(tpl)))
        back.append(stay_or_move.argmax(axis=0))
        best = stay_or_move.max(axis=0) + scores[k]
    path = [int(best.argmax())]
    for b in reversed(back):
        path.append(int(b[path[-1]]))
    path.reverse()
    # nothing where it's quiet, or where what sounds isn't like a chord at all (drums, noise: every note a little)
    return [tpl[i][0] if loud[k] > 0.08 * top and scores[k][i] / max(math.sqrt(loud[k] / top), 1e-9) > 0.72 else "" for k, i in enumerate(path)]


def merge_chords(starts: list, names: list) -> list:
    """[[beat, name]], one entry where each chord starts; "" where a silence starts (so the chord before it ends)."""
    out, prev = [], ""
    for b, name in zip(starts, names):
        if name != prev and (name or prev):
            out.append([round(float(b), 4), name])
        prev = name
    return out


def chord_pitches(name: str) -> list:
    """The notes to play a chord with: its root low (an octave and more under middle C), then the chord near it."""
    minor = name.endswith("m")
    root = CHORD_ROOTS.index(name[:-1] if minor else name)
    base = 60 + root if root < 6 else 48 + root
    return [36 + root, base, base + (3 if minor else 4), base + 7]
