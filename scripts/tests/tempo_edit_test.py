"""Tempo's sound editor engine (huginn_tempo_edit), on recordings made here: a voice-like sound (a buzz through
formants, in syllables with pauses), and the same with hum, hiss, clicks and clipping added.

    python3 scripts/tests/tempo_edit_test.py <kit>
"""
import hashlib
import os
import sys
import tempfile
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
sys.path.insert(0, str(KIT / "apps"))
WORK = Path(tempfile.mkdtemp(prefix="tempo-edit-"))
os.environ["XDG_CACHE_HOME"] = str(WORK / "cache")
os.environ["XDG_DATA_HOME"] = str(WORK / "data")

import numpy as np  # noqa: E402
from scipy.signal import welch, butter, sosfilt  # noqa: E402

import huginn_tempo_edit as ed  # noqa: E402

SR = ed.SR
passed, failed = 0, []


def check(name, ok, detail=""):
    global passed
    if ok:
        passed += 1
        print("ok  ", name)
    else:
        failed.append(name)
        print("FAIL", name, detail)


def voice(seconds=8.0, seed=1, pauses=(), pitch=120.0):
    """A buzz through three formants, in syllables, with silent pauses at the (start, end) seconds given."""
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    t = np.arange(n) / SR
    f0 = pitch * (1 + 0.04 * np.sin(2 * np.pi * 0.7 * t))
    ph = 2 * np.pi * np.cumsum(f0) / SR
    buzz = sum(np.sin(k * ph) / k for k in range(1, 40))
    out = np.zeros(n)
    for fc, bw, g in ((700, 120, 1.0), (1200, 150, 0.6), (2600, 250, 0.3)):
        sos = butter(2, [fc - bw / 2, fc + bw / 2], "bandpass", fs=SR, output="sos")
        out += g * sosfilt(sos, buzz)
    syl = np.clip(np.sin(2 * np.pi * 3.1 * t + rng.random() * 6), 0, None) ** 0.6
    out *= syl
    for a, b in pauses:
        out[int(a * SR):int(b * SR)] = 0
    out /= np.abs(out).max()
    return (out * 0.5).astype(np.float32)


def band_db(x, f, width=3.0):
    fr, p = welch(x if x.ndim == 1 else x.mean(axis=1), SR, nperseg=1 << 15)
    sel = (fr > f - width) & (fr < f + width)
    return 10 * np.log10(p[sel].max())


def rms_db(x):
    return 20 * np.log10(max(np.sqrt(np.mean(np.asarray(x, np.float64) ** 2)), 1e-12))


def doc_of(x, name="t"):
    return ed.Doc.from_array(x[:, None] if x.ndim == 1 else x, name)


# ---------------------------------------------------------------- the piece table, undo and labels
x = np.arange(SR * 3, dtype=np.float32)[:, None] / (SR * 3)
d = doc_of(x)
d.add_label(SR * 2, SR * 2, "after")
d.add_label(SR // 2, SR, "inside")
d.delete(SR // 4, SR * 3 // 4)
check("delete shortens", d.length == SR * 3 - SR // 2)
check("a label after a cut moves back with the sound", [lb["a"] for lb in d.labels if lb["text"] == "after"] == [SR * 2 - SR // 2])
check("a label the cut runs into keeps the sound it still has", [(lb["a"], lb["b"]) for lb in d.labels if lb["text"] == "inside"] == [(SR // 4, SR // 2)])
clip = d.copy(0, SR // 4)
d.paste(SR, SR, clip)
check("paste lengthens", d.length == SR * 3 - SR // 4)
check("pasted sound is the copy", np.array_equal(d.clip.read(SR, SR + SR // 4), x[:SR // 4]), f"len {len(d.clip.read(SR, SR + SR // 4))} vs {len(x[:SR // 4])}, first differences at {np.flatnonzero(np.asarray(d.clip.read(SR, SR + SR // 4)).ravel()[:min(np.asarray(d.clip.read(SR, SR + SR // 4)).size, np.asarray(x[:SR // 4]).size)] != np.asarray(x[:SR // 4]).ravel()[:min(np.asarray(d.clip.read(SR, SR + SR // 4)).size, np.asarray(x[:SR // 4]).size)])[:5]}; numpy {np.__version__}")
for _ in range(4):
    d.undo_step()
check("undo goes all the way back", d.length == SR * 3 and np.array_equal(d.clip.read(0, d.length), x) and not d.labels, f"length {d.length}, labels {d.labels}; " + f"len {len(d.clip.read(0, d.length))} vs {len(x)}, first differences at {np.flatnonzero(np.asarray(d.clip.read(0, d.length)).ravel()[:min(np.asarray(d.clip.read(0, d.length)).size, np.asarray(x).size)] != np.asarray(x).ravel()[:min(np.asarray(d.clip.read(0, d.length)).size, np.asarray(x).size)])[:5]}; numpy {np.__version__}")
d.redo_step()
d.redo_step()
check("redo comes forward again", len(d.labels) == 2)
d2 = doc_of(x)
d2.trim(SR, SR * 2)
check("trim keeps only the selection", d2.length == SR and np.array_equal(d2.clip.read(0, SR), x[SR:SR * 2]), f"length {d2.length}; " + f"len {len(d2.clip.read(0, SR))} vs {len(x[SR:SR * 2])}, first differences at {np.flatnonzero(np.asarray(d2.clip.read(0, SR)).ravel()[:min(np.asarray(d2.clip.read(0, SR)).size, np.asarray(x[SR:SR * 2]).size)] != np.asarray(x[SR:SR * 2]).ravel()[:min(np.asarray(d2.clip.read(0, SR)).size, np.asarray(x[SR:SR * 2]).size)])[:5]}; numpy {np.__version__}")
d2.duplicate(0, SR // 2)
check("duplicate puts a copy straight after", d2.length == SR + SR // 2 and np.array_equal(d2.clip.read(SR // 2, SR), x[SR:SR + SR // 2]), f"length {d2.length}; " + f"len {len(d2.clip.read(SR // 2, SR))} vs {len(x[SR:SR + SR // 2])}, first differences at {np.flatnonzero(np.asarray(d2.clip.read(SR // 2, SR)).ravel()[:min(np.asarray(d2.clip.read(SR // 2, SR)).size, np.asarray(x[SR:SR + SR // 2]).size)] != np.asarray(x[SR:SR + SR // 2]).ravel()[:min(np.asarray(d2.clip.read(SR // 2, SR)).size, np.asarray(x[SR:SR + SR // 2]).size)])[:5]}; numpy {np.__version__}")
d2.silence(0, 100)
check("silence", not d2.clip.read(0, 100).any() and d2.length == SR + SR // 2)
st = doc_of(np.stack([x[:, 0], -x[:, 0]], 1))
st.set_channels(1)
check("make mono mixes the sides", st.channels == 1 and np.abs(st.clip.read(0, st.length)).max() < 1e-6)
st.undo_step()
st.set_channels(2, swap=True)
check("swap sides", np.array_equal(st.clip.read(0, 10)[:, 0], -x[:10, 0]), f"{st.clip.read(0, 10)[:, 0][:4]} vs {-x[:4, 0]}; numpy {np.__version__}")
check("reading past the end is silence", d.clip.read(d.length - 5, d.length + 5)[5:].sum() == 0)

# ---------------------------------------------------------------- long recordings go to disk, and come back
old_spill = ed.SPILL
ed.SPILL = 1 << 20
big = doc_of(np.sin(np.arange(SR * 90) * 0.01).astype(np.float32))
spilled = [c for c, _o, _n in big.clip.pieces if isinstance(c.a, np.memmap)]
check("past the memory budget, chunks are kept on disk", len(spilled) >= 2, f"{len(spilled)}")
check("and read back exactly", np.allclose(big.clip.read(SR * 40, SR * 40 + 1000)[:, 0], np.sin(np.arange(SR * 40, SR * 40 + 1000) * 0.01), atol=1e-6))
folder = big.store.folder
files_before = len(list(folder.glob("*.f32")))
big.apply("gain", 0, big.length, {"db": -6})
check("an effect over a long stretch keeps it right", np.allclose(big.clip.read(SR * 70, SR * 70 + 50)[:, 0], np.sin(np.arange(SR * 70, SR * 70 + 50) * 0.01) * ed.undb(-6), atol=1e-5))
del spilled
big.undo.clear()                                            # nothing refers to the old sound now: its files go
import gc  # noqa: E402
gc.collect()
files_after = len(list(folder.glob("*.f32")))
check("chunks nothing refers to any more are deleted from the disk", files_after <= files_before, f"{files_before} → {files_after}")
big.close()
check("closing deletes the editing folder", not folder.exists())
ed.SPILL = old_spill

# ---------------------------------------------------------------- files in and out
for kind, bits in (("wav", 16), ("wav", 24), ("flac", 24), ("mp3", 16), ("ogg", 16), ("m4a", 16), ("opus", 16)):
    v = voice(2.0)
    dv = doc_of(v)
    path = WORK / f"out-{bits}.{kind}"
    ed.write_clip(str(path), dv.clip, kind, 44100, bits)
    back = ed.Doc.open(str(path))
    info = back.info
    lossy = kind in ("mp3", "ogg", "m4a", "opus")
    same_len = abs(back.length - dv.length) < (SR // 10 if lossy else 4)
    check(f"{kind} {bits}-bit: written and read back", path.exists() and same_len and back.channels == 1 and (info["rate"] == 44100 or kind == "opus"),
          f"len {back.length} vs {dv.length}, ch {back.channels}, rate {info['rate']}")
    if not lossy:
        err = np.abs(back.clip.read(0, dv.length)[:, 0] - v).max()
        check(f"{kind} {bits}-bit: the sound comes back", err < (2e-3 if bits == 16 else 2e-4), f"{err}")
    back.close()
    dv.close()
check("no half-written files are left beside them", not list(WORK.glob(".*saving*")))
try:
    ed.Doc.open(str(WORK / "nothing.wav"))
    check("a file that isn't there says so", False)
except ValueError:
    check("a file that isn't there says so", True)
(WORK / "junk.mp3").write_bytes(b"not a sound at all" * 100)
try:
    ed.Doc.open(str(WORK / "junk.mp3"))
    check("a file that isn't sound says so", False)
except ValueError:
    check("a file that isn't sound says so", True)

# ---------------------------------------------------------------- hum
v = voice(8.0)
t = np.arange(len(v)) / SR
hum = sum(0.02 / k * np.sin(2 * np.pi * 60 * k * t) for k in (1, 2, 3, 5))
dh = doc_of((v + hum).astype(np.float32))
base, level = ed.find_hum(dh.clip.read(0, dh.length))
check("hum is found, and which mains", base == 60 and level > 8, f"{base} {level:.1f}")
check("a clean recording has no hum", ed.find_hum(v[:, None])[0] == 0)
before = {f: band_db(dh.clip.read(0, dh.length), f) for f in (60, 120, 180)}
voice_before = band_db(dh.clip.read(0, dh.length), 700, 60)
ctx = dh.apply("hum", 0, 0, {"mains": "auto"})
after = {f: band_db(dh.clip.read(0, dh.length), f) for f in (60, 120, 180)}
voice_after = band_db(dh.clip.read(0, dh.length), 700, 60)
check("hum comes down by at least 20 dB at each harmonic", all(before[f] - after[f] > 20 for f in before), f"{before} {after}")
check("the voice itself is untouched", abs(voice_before - voice_after) < 1.0, f"{voice_before:.1f} → {voice_after:.1f}")
check("it says what it took out", any("60 Hz" in s for s in ctx.said), ctx.said)

# ---------------------------------------------------------------- noise
rng = np.random.default_rng(5)
v = voice(10.0, pauses=((2.0, 3.0), (6.0, 7.0)))
noisy = (v + rng.standard_normal(len(v)) * 10 ** (-48 / 20)).astype(np.float32)
dn = doc_of(noisy)
pause = slice(int(2.2 * SR), int(2.8 * SR))
talk = slice(int(4.0 * SR), int(5.5 * SR))
n0, t0 = rms_db(noisy[pause]), rms_db(noisy[talk])
dn.apply("noise", 0, 0, {"amount": 12})
y = dn.clip.read(0, dn.length)[:, 0]
check("noise found by itself comes down by about the amount asked", n0 - rms_db(y[pause]) > 9, f"{n0:.1f} → {rms_db(y[pause]):.1f}")
check("the voice keeps its level", abs(t0 - rms_db(y[talk])) < 1.0, f"{t0:.1f} → {rms_db(y[talk]):.1f}")
dn.undo_step()
check("learning the noise needs a little of it", not dn.learn_noise(0, 100) and dn.learn_noise(int(2.1 * SR), int(2.9 * SR)))
dn.apply("noise", 0, 0, {"amount": 18, "profile": "learned"})
y = dn.clip.read(0, dn.length)[:, 0]
check("noise as learned comes down further when asked", n0 - rms_db(y[pause]) > 14, f"{n0:.1f} → {rms_db(y[pause]):.1f}")

# ---------------------------------------------------------------- clicks
v = voice(6.0, seed=3)
clicked = v.copy()
spots = np.linspace(SR // 3, len(v) - SR // 3, 24).astype(int) + rng.integers(0, 200, 24)
for k, s in enumerate(spots):
    w = 1 + k % 4
    clicked[s:s + w] += (0.6 if k % 2 else -0.6) * np.hanning(w + 2)[1:-1]
dc = doc_of(clicked)
ctx = dc.apply("clicks", 0, 0, {"sensitivity": 5})
y = dc.clip.read(0, dc.length)[:, 0]
misses = [float(np.abs(y[s - 5:s + 10] - v[s - 5:s + 10]).max()) for s in spots]
check("clicks are found", ctx.found.get("clicks", 0) >= 22, f"{ctx.found.get('clicks')}")
check("and filled in close to what was there", sum(m < 0.05 for m in misses) >= 22 and max(misses) < 0.2, [round(m, 3) for m in misses])
clean = doc_of(v)
clean.apply("clicks", 0, 0, {"sensitivity": 5})
changed = np.mean(np.abs(clean.clip.read(0, clean.length)[:, 0] - v) > 1e-4)
check("a clean voice is left alone (its own pulses aren't clicks)", changed < 0.002, f"{changed:.4%}")

# ---------------------------------------------------------------- clipping
t = np.arange(SR) / SR
true = 1.5 * np.sin(2 * np.pi * 220 * t) * np.hanning(SR)
clipped = np.clip(true, -1, 1).astype(np.float32)
dk = doc_of(clipped)
ctx = dk.apply("clipping", 0, 0, {})
y = dk.clip.read(0, dk.length)[:, 0]
scale = np.abs(y).max() / 1.5
miss_before = np.abs(clipped - true / 1.5 * np.abs(clipped).max()).max()
miss_after = np.abs(y - true * scale).max()
check("clipped tops are drawn back in", ctx.found.get("clipped", 0) > 20 and miss_after < miss_before * 0.35, f"{ctx.found.get('clipped')} {miss_before:.3f} → {miss_after:.3f}")
check("and the whole is brought down to fit", np.abs(y).max() <= ed.undb(-1.0) + 1e-4)

# ---------------------------------------------------------------- loudness, peaks, the limiter
v = voice(12.0) * 0.1
dl = doc_of(v)
ctx = dl.apply_loudness(0, 0, -16.0, -1.0)
y = dl.clip.read(0, dl.length)
got = ed.loudness_array(y)
check("loudness lands on the target", abs(got + 16) < 0.5, f"{got:.2f}")
check("and its peaks stay under the ceiling", ed.db(ed.true_peak(y)) <= -0.9, f"{ed.db(ed.true_peak(y)):.2f}")
check("the loudness meter agrees with Tempo's own", abs(ed.loudness_array(y) - __import__('huginn_tempo_engine').loudness(np.repeat(y, 2, axis=1)) + 3.01) < 0.1)
hot = (np.sin(2 * np.pi * 997 * np.arange(SR) / SR) * 2.0).astype(np.float32)[:, None]
lim = ed.limiter(hot, -1.0)
check("the limiter holds true peaks under its ceiling", ed.db(ed.true_peak(lim)) <= -0.95, f"{ed.db(ed.true_peak(lim)):.2f}")
quiet = (hot * 0.1).astype(np.float32)
check("and leaves sound under it alone", np.array_equal(ed.limiter(quiet, -1.0), quiet))
dp = doc_of(v)
dp.apply("normalize", 0, 0, {"peak": -3.0})
check("normalise sets the highest point", abs(ed.db(np.abs(dp.clip.read(0, dp.length)).max()) + 3.0) < 0.05)

# ---------------------------------------------------------------- fades, gain over a selection
df = doc_of(np.ones((SR, 1), np.float32) * 0.5)
df.apply("fadein", 0, SR // 2, {"shape": "smooth"})
df.apply("fadeout", SR // 2, SR, {"shape": "straight"})
y = df.clip.read(0, SR)[:, 0]
check("fade in from silence", abs(y[0]) < 1e-6 and abs(y[SR // 2 - 1] - 0.5) < 1e-3)
check("fade out to silence", abs(y[-1]) < 1e-3 and abs(y[SR // 2] - 0.5) < 1e-3)
dg = doc_of(np.ones((SR * 150, 1), np.float32) * 0.25)
dg.apply("gain", SR * 10, SR * 140, {"db": 6})
y = dg.clip.read(0, dg.length)[:, 0]
check("an effect on a long selection changes only the selection", np.allclose(y[:SR * 10], 0.25) and np.allclose(y[SR * 10:SR * 140], 0.25 * ed.undb(6)) and np.allclose(y[SR * 140:], 0.25))
dr = doc_of(voice(130.0, pitch=150.0))
one = dr.clip.read(0, dr.length)
whole = ed.fx_rumble(one, ed.Ctx(), 100.0)
dr.apply("rumble", 0, dr.length, {"below": 100})
step = dr.clip.read(0, dr.length)
seam = np.abs(step[SR * 60 - 200:SR * 60 + 200] - whole[SR * 60 - 200:SR * 60 + 200]).max()
check("a filter run a minute at a time can't be told from one run", seam < 1e-4, f"{seam:.2e}")

# ---------------------------------------------------------------- pauses
v = voice(10.0, pauses=((2.0, 5.0), (6.0, 6.3)))
dz = doc_of(v)
dz.add_label(int(8 * SR), int(8 * SR), "late")
ctx = dz.apply("pauses", 0, 0, {"threshold": -40, "longer": 1.0, "keep": 0.5})
gone = (10 * SR - dz.length) / SR
check("a long pause is shortened, a short one kept", 2.3 < gone < 2.7, f"{gone:.2f} s")
check("labels after it move up with the sound", abs(dz.labels[0]["a"] / SR - (8 - gone)) < 0.05, dz.labels)
check("it says how much", any("pause" in s for s in ctx.said), ctx.said)

# ---------------------------------------------------------------- time and pitch
tone = np.sin(2 * np.pi * 440 * np.arange(SR * 2) / SR).astype(np.float32)


def peak_hz(y):
    f, p = welch(y[:, 0] if y.ndim == 2 else y, SR, nperseg=8192)
    return f[np.argmax(p)]


ds = doc_of(tone)
ds.apply("speed", 0, 0, {"percent": 200})
check("double speed: half as long, an octave up", abs(ds.length - SR) < 4 and abs(peak_hz(ds.clip.read(0, ds.length)) - 880) < 8, f"{ds.length} {peak_hz(ds.clip.read(0, ds.length)):.0f}")
dt = doc_of(tone)
dt.apply("tempo", 0, 0, {"percent": 50})
check("half tempo: twice as long, same pitch", abs(dt.length - SR * 4) < SR // 50 and abs(peak_hz(dt.clip.read(0, dt.length)) - 440) < 8,
      f"{dt.length} {peak_hz(dt.clip.read(0, dt.length)):.0f}")
dq = doc_of(tone)
dq.apply("pitch", 0, 0, {"semis": 12})
check("an octave up: same length", abs(dq.length - SR * 2) < SR // 50 and abs(peak_hz(dq.clip.read(0, dq.length)) - 880) < 10,
      f"{dq.length} {peak_hz(dq.clip.read(0, dq.length)):.0f}")
dlong = doc_of(np.sin(2 * np.pi * 330 * np.arange(SR * 50) / SR).astype(np.float32))
dlong.apply("tempo", 0, 0, {"percent": 80})
y = dlong.clip.read(0, dlong.length)[:, 0]
env = np.abs(y).reshape(-1, 480)[:-10].max(axis=1)
check("a long stretch in pieces has no gaps at the joins", abs(dlong.length - SR * 62.5) < SR // 10 and env[10:].min() > 0.5, f"{dlong.length / SR:.2f} s, min {env[10:].min():.2f}")
dv = doc_of(voice(3.0))
orig = dv.clip.read(0, dv.length)
dv.apply("reverse", 0, 0, {})
check("reverse", np.array_equal(dv.clip.read(0, dv.length), orig[::-1]))
dv.apply("repeat", 0, 0, {"times": 2})
check("repeat", dv.length == len(orig) * 3)

# ---------------------------------------------------------------- esses, telephone, echo, reverb, makers
v = voice(4.0)
s_noise = np.zeros(len(v))
for a in (0.5, 1.7, 2.9):
    k = int(a * SR)
    s_noise[k:k + SR // 6] = rng.standard_normal(SR // 6) * 0.25
hiss = sosfilt(butter(4, 6000, "highpass", fs=SR, output="sos"), s_noise)
de = doc_of((v + hiss).astype(np.float32))
de.apply("esses", 0, 0, {"amount": 8})
y = de.clip.read(0, de.length)[:, 0]
burst = slice(int(1.7 * SR) + 500, int(1.7 * SR) + SR // 6 - 500)
calm = slice(int(1.2 * SR), int(1.5 * SR))
check("esses are softened", rms_db((v + hiss)[burst]) - rms_db(y[burst]) > 3, f"{rms_db((v + hiss)[burst]) - rms_db(y[burst]):.1f} dB")
check("and the rest isn't", abs(rms_db((v + hiss)[calm]) - rms_db(y[calm])) < 0.5)
hissy = (rng.standard_normal(SR * 2) * 0.03).astype(np.float32)
dph = doc_of(hissy)
dph.apply("phone", 0, 0, {})
y = dph.clip.read(0, dph.length)
check("telephone keeps only the phone's band", band_db(y, 100, 20) < band_db(y, 1000, 20) - 20 and band_db(y, 9000, 200) < band_db(y, 1000, 20) - 20,
      f"{band_db(y, 100, 20):.0f} {band_db(y, 1000, 20):.0f} {band_db(y, 9000, 200):.0f}")
imp = np.zeros((SR * 2, 1), np.float32)
imp[1000] = 1
dec = doc_of(imp)
dec.apply("echo", 0, 0, {"delay": 0.25, "feedback": 50, "mix": 100})
y = dec.clip.read(0, dec.length)[:, 0]
check("echo repeats and fades", abs(y[1000 + SR // 4] - 1.0) < 1e-3 and abs(y[1000 + SR // 2] - 0.5) < 1e-3)
drv = doc_of(imp)
drv.apply("reverb", 0, 0, {"room": 1.0, "mix": 50})
y = drv.clip.read(0, drv.length)[:, 0]
check("reverb leaves a tail", np.abs(y[1000 + SR // 4:1000 + SR // 2]).max() > 1e-3)
dm = doc_of(voice(1.0))
dm.apply("maketone", SR // 2, SR // 2, {"seconds": 0.5, "freq": 1000})
check("a tone is put in at the cursor", dm.length == SR + SR // 2 and abs(peak_hz(dm.clip.read(SR // 2, SR)) - 1000) < 8)
dm.apply("makesilence", 0, SR // 4, {})
check("silence replaces a selection", dm.length == SR + SR // 2 and not dm.clip.read(0, SR // 4).any())
dm.apply("makenoise", 0, 0, {"seconds": 1.0, "colour": "pink", "volume": -20})
check("noise is made at the level asked", dm.length == SR * 5 // 2 and abs(rms_db(dm.clip.read(0, SR)) + 20) < 0.5)
db2 = doc_of(voice(2.0))
db2.apply("bleep", SR // 2, SR, {"freq": 1000})
check("a bleep replaces the word", abs(peak_hz(db2.clip.read(SR // 2 + 300, SR - 300)) - 1000) < 8)

# ---------------------------------------------------------------- the spectrogram box
t = np.arange(SR * 3) / SR
mix = (0.3 * np.sin(2 * np.pi * 500 * t) + 0.3 * np.sin(2 * np.pi * 3000 * t)).astype(np.float32)
dsp = doc_of(mix)
dsp.apply("spectral", SR, SR * 2, {"low": 2500, "high": 3500, "db": -40})
y = dsp.clip.read(0, dsp.length)
inside = y[int(1.2 * SR):int(1.8 * SR)]
outside = y[int(0.2 * SR):int(0.8 * SR)]
check("the box's frequencies come down inside it", band_db(mix[int(1.2 * SR):int(1.8 * SR)], 3000, 20) - band_db(inside, 3000, 20) > 30)
check("other frequencies inside it don't", abs(band_db(mix[int(1.2 * SR):int(1.8 * SR)], 500, 20) - band_db(inside, 500, 20)) < 1.0)
check("and nothing outside it changes", np.allclose(outside[:, 0], mix[int(0.2 * SR):int(0.8 * SR)], atol=1e-6))

# ---------------------------------------------------------------- Clean Up Voice, and the check
v = voice(14.0, pauses=((3.0, 4.0), (8.0, 9.0)), seed=7) * 0.12
t = np.arange(len(v)) / SR
dirty = v + sum(0.004 / k * np.sin(2 * np.pi * 50 * k * t) for k in (1, 2, 3)) + rng.standard_normal(len(v)) * 10 ** (-62 / 20)
dirty = dirty.astype(np.float32)
dd = doc_of(dirty)
report = dd.check("podcast")
ids = {f["id"] for f in report["findings"]}
check("the check hears the hum, the noise and the low level", {"hum", "noise", "loudness"} <= ids, ids)
check("the check reads the loudness", abs(report["stats"]["lufs"] - ed.loudness_array(dirty[:, None])) < 0.1)
ctx = dd.apply("voice", 0, 0, {"target": "podcast", "strength": "normal"})
y = dd.clip.read(0, dd.length)
check("Clean Up Voice: loudness for a podcast", abs(ed.loudness_array(y) + 16) < 0.7, f"{ed.loudness_array(y):.2f}")
check("Clean Up Voice: the hum is gone", band_db(y, 50) < band_db(y, 700, 60) - 45, f"{band_db(y, 50):.1f} vs {band_db(y, 700, 60):.1f}")
check("Clean Up Voice: says what it did", any("50 Hz" in s and "noise" in s and "LUFS" in s for s in ctx.said), ctx.said)
check("Clean Up Voice is one undo step", dd.undo_step()[0] == "Clean Up Voice" and dd.length == len(dirty))
dd.redo_step()
after = dd.check("podcast")
check("afterwards the check finds nothing to fix", not [f for f in after["findings"] if f["severity"] == "fix"], (after["findings"], report["stats"], after["stats"]))
clipped_doc = doc_of(np.clip(voice(3.0) * 3, -1, 1))
check("the check hears clipping", "clipping" in {f["id"] for f in clipped_doc.check()["findings"]})
t = np.arange(SR * 6) / SR
tone_only = doc_of((0.3 * np.sin(2 * np.pi * 220 * t) * np.clip(np.sin(2 * np.pi * 1.5 * t), 0, None)).astype(np.float32))
check("a clean sound that rises and falls isn't called noisy", "noise" not in {f["id"] for f in tone_only.check("music")["findings"]}
      and ed.noise_floor(tone_only.clip) < -100, ed.noise_floor(tone_only.clip))
check("…but steady hiss between words is measured", abs(ed.noise_floor(doc_of(noisy).clip) + 48) < 4, ed.noise_floor(doc_of(noisy).clip))
mono_in_stereo = doc_of(np.repeat(voice(3.0)[:, None], 2, axis=1))
check("the check sees two sides the same", "mono" in {f["id"] for f in mono_in_stereo.check()["findings"]})

# ---------------------------------------------------------------- finding sounds, drawing
v = voice(6.0, pauses=((1.5, 2.6), (3.6, 4.7)))
dfs = doc_of(v)
spans = dfs.find_sounds(-40, 0.5)
check("sounds are found between the pauses", len(spans) == 3, spans)
mins, maxs, rms = ed.columns(dfs.clip, -SR, dfs.length + SR, 800)
check("drawing: columns past the ends are empty", np.isnan(maxs[:50]).all() and np.isnan(maxs[-50:]).all())
check("drawing: the loudest column is the loudest sound", abs(np.nanmax(maxs) - v.max()) < 0.01)
mins2, maxs2, _ = ed.columns(dfs.clip, SR, SR + 400, 800)
check("drawing zoomed in to the samples", np.allclose(maxs2[::2, 0], v[SR:SR + 400], atol=1e-6))
img = ed.spectrogram(dfs.clip, 0, dfs.length, 600, 200)
row = int(ed.frac_of(700) * 200)
check("the spectrogram shows the voice where it is", img.shape == (200, 600) and img[row - 3:row + 3, 50:100].mean() > img[row - 3:row + 3, 170:240].mean() + 0.2)
check("frequency and height go both ways", abs(ed.freq_at(ed.frac_of(3000.0)) - 3000) < 0.5)

# ---------------------------------------------------------------- recipes and batches
dr = doc_of(voice(3.0))
dr.apply("rumble", 0, 0, {"below": 90})
dr.apply("gain", 0, 0, {"db": -2})
r = ed.save_recipe("My Voice", dr.steps)
names = [x["name"] for x in ed.load_recipes()]
check("a recipe is saved from the steps taken", "My Voice" in names and [s["fx"] for s in r["steps"]] == ["rumble", "gain"])
dr.undo_step()
check("an effect undone is no longer a step", [s["fx"] for s in dr.steps] == ["rumble"])
ed.delete_recipe(r["id"])
check("and deleted", "My Voice" not in [x["name"] for x in ed.load_recipes()])
src = WORK / "batch"
src.mkdir()
for k in range(2):
    ed.write_clip(str(src / f"take{k}.wav"), doc_of(voice(4.0, seed=k) * (0.05 + 0.2 * k)).clip, "wav", 48000, 24)
hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in src.glob("*.wav")}
even = next(x for x in ed.load_recipes() if x["id"] == "even")
res = ed.run_batch([str(p) for p in sorted(src.glob("*.wav"))], even, "flac")
outs = sorted((src / "Cleaned").glob("*.flac"))
check("a batch saves each file into Cleaned", all(x["ok"] for x in res) and len(outs) == 2, res)
levels_out = [ed.loudness_array(ed.Doc.open(str(p)).clip.read(0, SR * 4)) for p in outs]
check("each at the recipe's loudness", all(abs(lv + 16) < 0.7 for lv in levels_out), levels_out)
check("and the originals are untouched", hashes == {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in src.glob("*.wav")})
res2 = ed.run_batch([str(src / "take0.wav")], even, "flac")
check("a second batch never writes over the first", Path(res2[0]["target"]).name == "take0 (2).flac")
check("settings out of range are pulled in", ed.clean_params("gain", {"db": 999})["db"] == 30 and ed.clean_params("noise", {"profile": "x"})["profile"] == "auto"
      and ed.clean_params("gain", {"db": float("nan")})["db"] == 3.0)

print(f"\n{passed} passed, {len(failed)} failed")
if failed:
    print("failed:", ", ".join(failed))
    sys.exit(1)
