"""Animate's lip sync: a mouth shape for every frame of a line of dialogue, worked out from the sound itself, so it
works in any language and needs no speech recogniser.

Each frame of the sound is measured: how loud it is (against the line's own quiet and loud), whether it's voiced
(a vowel, a hum: few zero crossings) or hissed (s, sh, f: many, the energy high up), and for a voiced frame its first
two resonances, F1 and F2, found from a linear-prediction fit (LPC). F1 rises as the jaw opens (ee, oo low; ah high);
F2 rises as the tongue comes forward (oo, oh low; ee high). Both are taken against the speaker's own range, so a child
and a bass come out alike.

Two sets of mouths:
    cartoon   Rest, MBP (lips together), Ee (and s, t, k: teeth), Eh, Ah, Oh, Oo (and w), FV (teeth on the lip):
              the classic eight; Preston Blair's names (AI, E, O, U, WQ, etc, FV, MBP, L, rest) are understood too
    anime     Closed, Half, Open: mouth flaps, by loudness, the way anime does it
A pause of a frame or three in the middle of speech is the lips closing (MBP; a closed flap); a shape that would only
last one frame is held over from its neighbour (at least two frames each, so mouths don't flicker).

The mouth is a symbol whose frames are the shapes; its frames' labels say which is which (or, unlabelled, they're
taken in order). huginn_animate writes the keyframes."""
import math
import shutil
import subprocess

import numpy as np

RATE = 16000
CARTOON = ["rest", "mbp", "ee", "eh", "ah", "oh", "oo", "fv"]
ANIME = ["closed", "half", "open"]
NAMES = {"rest": "Rest", "mbp": "M B P", "ee": "Ee", "eh": "Eh", "ah": "Ah", "oh": "Oh", "oo": "Oo", "fv": "F V",
         "closed": "Closed", "half": "Half", "open": "Open"}
SAYS = {"rest": "silence", "mbp": "m, b, p", "ee": "ee, s, t, k", "eh": "eh, i, l", "ah": "ah, a, i", "oh": "oh, aw", "oo": "oo, w, q", "fv": "f, v",
        "closed": "silence, m, b, p", "half": "quiet sounds", "open": "loud sounds"}
# what a symbol frame's label can say for each shape (Preston Blair's names, Rhubarb-style ones, plain words)
ALIASES = {
    "rest": ["rest", "x", "idle", "neutral", "silence"],
    "mbp": ["mbp", "m", "b", "p", "lipstogether"],
    "ee": ["ee", "etc", "cdgknrstxyz", "s", "t", "i", "teeth"],
    "eh": ["eh", "e", "l", "ae"],
    "ah": ["ah", "ai", "a", "aa"],
    "oh": ["oh", "o", "aw"],
    "oo": ["oo", "u", "wq", "w", "q"],
    "fv": ["fv", "f", "v"],
    "closed": ["closed", "shut", "close", "mbp", "rest"],
    "half": ["half", "mid", "middle", "small"],
    "open": ["open", "wide", "big", "ah"],
}
FOLD = {"fv": "mbp", "oo": "oh", "oh": "ah", "ee": "eh", "eh": "ah", "mbp": "rest", "rest": "mbp", "ah": "eh",
        "half": "open", "open": "half", "closed": "half"}             # (a shape the mouth hasn't got: the nearest it has)


LONGEST_LINE = 20 * 60                                         # seconds of a sound lip sync reads (a scene's dialogue, not a podcast)


def read(path: str, most: float = LONGEST_LINE):
    """A sound as 16 kHz mono floats (ffmpeg reads any kind it knows), its first `most` seconds; None if it can't be
    read. (An hour of talk was a quarter of a gigabyte before anything was measured.)"""
    if not shutil.which("ffmpeg"):
        return None
    try:
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-t", f"{float(most):.3f}", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"],
                             capture_output=True, timeout=180).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    if not raw:
        return None
    return np.frombuffer(raw[: len(raw) - len(raw) % 2], dtype="<i2").astype(np.float32) / 32768.0


def _lpc(x: np.ndarray, order: int) -> np.ndarray:
    """Linear-prediction coefficients (autocorrelation, Levinson–Durbin)."""
    r = np.correlate(x, x, "full")[len(x) - 1: len(x) + order]
    if r[0] <= 1e-9:
        return None
    a = np.zeros(order + 1)
    a[0] = 1.0
    err = r[0]
    for i in range(1, order + 1):
        k = -(r[i] + np.dot(a[1:i], r[i - 1:0:-1])) / err
        a[1:i] = a[1:i] + k * a[i - 1:0:-1]
        a[i] = k
        err *= 1 - k * k
        if err <= 1e-12:
            return None
    return a


def formants(x: np.ndarray, rate: int = RATE):
    """The first two resonances (Hz) of a voiced stretch, or (None, None)."""
    if len(x) < 256:
        return None, None
    x = np.append(x[0], x[1:] - 0.63 * x[:-1]) * np.hamming(len(x))     # (pre-emphasis lifts the higher resonances)
    a = _lpc(x, 2 + rate // 1000)
    if a is None:
        return None, None
    roots = [r for r in np.roots(a) if np.imag(r) > 0.01]
    found = []
    for r in roots:
        f = math.atan2(np.imag(r), np.real(r)) * rate / (2 * math.pi)
        bw = -rate / math.pi * math.log(max(1e-9, abs(r)))
        if 150 < f < 4500 and bw < 500:
            found.append(f)
    found.sort()
    if len(found) < 2:
        return None, None
    return found[0], found[1]


def measure(samples: np.ndarray, fps: int, rate: int = RATE) -> list:
    """Each frame of the sound: {db, zcr (zero crossings a sample), hiss (the share of energy above 3.5 kHz), f1, f2}."""
    per = rate / fps
    n = int(math.ceil(len(samples) / per))
    win = max(512, int(per))
    out = []
    for i in range(n):
        c = int((i + 0.5) * per)
        x = samples[max(0, c - win // 2): c + win // 2]
        if len(x) < 64:
            out.append({"db": -120.0, "zcr": 0.0, "hiss": 0.0, "f1": None, "f2": None})
            continue
        rms = float(np.sqrt(np.mean(x * x)))
        db = 20 * math.log10(max(rms, 1e-6))
        zcr = float(np.mean(np.abs(np.diff(np.signbit(x).astype(np.int8))))) if len(x) > 1 else 0.0
        spec = np.abs(np.fft.rfft(x * np.hanning(len(x)))) ** 2
        freqs = np.fft.rfftfreq(len(x), 1 / rate)
        total = float(spec.sum()) or 1e-12
        hiss = float(spec[freqs > 3500].sum()) / total
        f1 = f2 = None
        if zcr < 0.2 and hiss < 0.3:
            f1, f2 = formants(x, rate)
        out.append({"db": db, "zcr": zcr, "hiss": hiss, "f1": f1, "f2": f2})
    return out


def _norm(v, lo, hi):
    return 0.5 if v is None or hi - lo < 1e-6 else max(0.0, min(1.0, (v - lo) / (hi - lo)))


def shapes(frames: list, style: str = "cartoon", hold: int = 2) -> list:
    """A mouth shape for each measured frame."""
    if not frames:
        return []
    dbs = np.array([f["db"] for f in frames])
    floor, loud = float(np.percentile(dbs, 10)), float(np.percentile(dbs, 95))
    if loud - floor < 6:                                              # (no speech to speak of)
        return ["rest" if style == "cartoon" else "closed"] * len(frames)
    thr = max(floor + 0.28 * (loud - floor), -55.0)
    speaking = [f["db"] >= thr for f in frames]
    if style == "anime":
        out = []
        for f, on in zip(frames, speaking):
            lv = (f["db"] - thr) / max(1e-6, loud - thr)
            out.append("closed" if not on else "half" if lv < 0.55 else "open")
    else:
        voiced = [f for f, on in zip(frames, speaking) if on and f["f1"]]
        f1s = [f["f1"] for f in voiced] or [500.0]
        f2s = [f["f2"] for f in voiced] or [1500.0]
        f1lo, f1hi = float(np.percentile(f1s, 10)), float(np.percentile(f1s, 90))
        f2lo, f2hi = float(np.percentile(f2s, 10)), float(np.percentile(f2s, 90))
        out = []
        for f, on in zip(frames, speaking):
            if not on:
                out.append("rest")
            elif f["hiss"] >= 0.3 or f["zcr"] >= 0.3:                  # hissed: s, sh, t (teeth) or f, v
                out.append("ee" if f["hiss"] >= 0.45 else "fv")
            elif f["f1"] is None:
                out.append("eh")
            else:
                loudness = (f["db"] - thr) / max(1e-6, loud - thr)
                opened = 0.7 * _norm(f["f1"], f1lo, f1hi) + 0.3 * loudness
                front = _norm(f["f2"], f2lo, f2hi)
                if opened >= 0.66:
                    out.append("ah")
                elif opened >= 0.38:
                    out.append("eh" if front >= 0.5 else "oh")
                else:
                    out.append("ee" if front >= 0.6 else "oo" if front <= 0.35 else "eh")
    # a short pause inside speech is the lips closing
    closed = "mbp" if style == "cartoon" else "closed"
    rest = "rest" if style == "cartoon" else "closed"
    n = len(out)
    i = 0
    while i < n:
        if not speaking[i]:
            j = i
            while j < n and not speaking[j]:
                j += 1
            if i > 0 and j < n and j - i <= 3:
                for k in range(i, j):
                    out[k] = closed
            i = j
        else:
            i += 1
    # every shape lasts at least `hold` frames (lips closing may be quicker), so mouths don't flicker
    runs = []
    for s in out:
        if runs and runs[-1][0] == s:
            runs[-1][1] += 1
        else:
            runs.append([s, 1])
    merged = []
    for s, length in runs:
        if merged and length < hold and s not in (closed,) and merged[-1][0] != rest:
            merged[-1][1] += length
        elif merged and merged[-1][0] == s:
            merged[-1][1] += length
        else:
            merged.append([s, length])
    if len(merged) > 1 and merged[0][1] < hold and merged[0][0] not in (closed, rest):
        merged[1][1] += merged[0][1]
        merged.pop(0)
    out = [s for s, length in merged for _ in range(length)]
    return out


def _key(label: str) -> str:
    return "".join(ch for ch in label.lower() if ch.isalnum())


def mapping(labels: list, style: str) -> dict:
    """Which of the mouth symbol's frames shows each shape: {shape: frame}. labels: [(frame, label)] for each of its
    keyframes in order. By label where they say (exact names first, then the other names), otherwise in order; a
    shape the mouth hasn't got takes the nearest one it has."""
    want = CARTOON if style == "cartoon" else ANIME
    out = {}
    named = [(f, _key(lab)) for f, lab in labels if lab]
    for shape in want:                                                 # its own name first
        hit = next((f for f, k in named if k == _key(NAMES[shape]) or k == shape), None)
        if hit is not None:
            out[shape] = hit
    for shape in want:
        if shape in out:
            continue
        hit = next((f for f, k in named if k in ALIASES[shape] and f not in out.values()), None)
        if hit is not None:
            out[shape] = hit
    if not out:                                                        # unlabelled: in order
        frames = [f for f, _ in labels]
        for i, shape in enumerate(want):
            if i < len(frames):
                out[shape] = frames[i]
    for shape in want:                                                 # what's missing, folded onto what's there
        seen, s = set(), shape
        while s not in out and s not in seen and s in FOLD:
            seen.add(s)
            s = FOLD[s]
        if shape not in out:
            out[shape] = out.get(s, labels[0][0] if labels else 0)
    return out


def style_for(n_frames: int) -> str:
    """A mouth of three drawings or fewer flaps (anime); more, the cartoon set."""
    return "anime" if n_frames <= 3 else "cartoon"


# ---------------------------------------------------------------------------------------------- ready-made mouths
def _s(sid, kind, **kw):
    return dict({"id": sid, "kind": kind, "x": 0, "y": 0, "rot": 0, "sx": 1, "sy": 1, "opacity": 1, "fill": "", "stroke": "", "sw": 0}, **kw)


LIP, INSIDE, TEETH, TONGUE = "#7A3B2E", "#3A1612", "#FFFFFF", "#E86A6A"


def mouth_drawings(style: str) -> list:
    """A set of simple mouths, one drawing each, around their middle: (shape, [shapes])."""
    def opened(w, h, teeth=True, tongue=False, rounded=False):
        out = [_s("o", "ellipse", w=w, h=h, fill=INSIDE, stroke=LIP, sw=8)]
        if tongue:
            out.append(_s("t", "ellipse", y=h * 0.28, w=w * 0.55, h=h * 0.36, fill=TONGUE))
        if teeth and not rounded:
            out.append(_s("e", "rect", y=-h / 2 + 7, w=w * 0.62, h=min(14, h * 0.28), fill=TEETH))
        return out
    smile = [[-60, -4], [-30, 6], [0, 9], [30, 6], [60, -4]]
    if style == "anime":
        return [("closed", [_s("c", "path", pts=smile, stroke=LIP, sw=7)]),
                ("half", opened(92, 30, teeth=False)),
                ("open", opened(96, 64, teeth=False, tongue=True))]
    return [("rest", [_s("r", "path", pts=smile, stroke=LIP, sw=7)]),
            ("mbp", [_s("m", "path", pts=[[-56, 0], [-20, 3], [20, 3], [56, 0]], stroke=LIP, sw=11)]),
            ("ee", opened(124, 28)),
            ("eh", opened(108, 46)),
            ("ah", opened(104, 80, tongue=True)),
            ("oh", opened(70, 70, teeth=False)),
            ("oo", [_s("o", "ellipse", w=38, h=42, fill=INSIDE, stroke=LIP, sw=10)]),
            ("fv", [_s("l", "path", pts=[[-50, 6], [0, 14], [50, 6]], stroke=LIP, sw=10), _s("e", "rect", y=-2, w=60, h=16, fill=TEETH, stroke=LIP, sw=3)])]
