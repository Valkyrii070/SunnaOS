"""Tempo's sound editor: the Graphic EQ (huginn_tempo_edit, effect "geq"), on sound made here: a steady tone at each
band's centre, measured before and after, and a long mixed recording to check the joins.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/tempo_graphic_eq_test.py .
"""
import os
import sys
import tempfile
from pathlib import Path

if hasattr(os, "geteuid") and os.geteuid() == 0:
    sys.exit("Run this as your own user, not as root.")

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
sys.path.insert(0, str(KIT / "apps"))
WORK = Path(tempfile.mkdtemp(prefix="tempo-geq-"))
os.environ["XDG_CACHE_HOME"] = str(WORK / "cache")
os.environ["XDG_DATA_HOME"] = str(WORK / "data")

import numpy as np  # noqa: E402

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


def tone(f, seconds=2.0, level=0.1, sr=SR):
    t = np.arange(int(seconds * sr)) / sr
    return (level * np.sin(2 * np.pi * f * t)).astype(np.float32)


def rms(x):
    return float(np.sqrt(np.mean(np.asarray(x, np.float64) ** 2)))


def band_gains(params, sr=SR):
    """What the EQ does to a steady tone at each band's centre (dB), measured on the sound itself after it has settled."""
    gains = [params.get(k, 0.0) for k in ed.GEQ_KEYS]
    out = []
    for f in ed.GEQ_HZ:
        x = tone(f, 2.0, sr=sr)[:, None]
        y = ed.geq_run(x, gains, 0.0, sr)
        s = slice(int(1.0 * sr), int(2.0 * sr))                 # the second second: long past the filters' start
        out.append(20 * np.log10(rms(y[s]) / rms(x[s])))
    return np.array(out)


def curve(values):
    return dict(zip(ed.GEQ_KEYS, [float(v) for v in values]))


check("there's a Graphic EQ among the tone effects", "geq" in ed.FX and ed.FX["geq"]["group"] == "tone")
fx = ed.FX.get("geq", {})
keys = [p["key"] for p in fx.get("params", [])]
check("ten bands, 31 Hz to 16 kHz, an octave apart", list(ed.GEQ_KEYS) == keys[:10] and len(ed.GEQ_HZ) == 10
      and abs(ed.GEQ_HZ[0] - 31.25) < 0.01 and ed.GEQ_HZ[-1] == 16000 and all(abs(b / a - 2) < 1e-9 for a, b in zip(ed.GEQ_HZ, ed.GEQ_HZ[1:])))
bands = [p for p in fx.get("params", []) if p["key"] in ed.GEQ_KEYS]
check("each band: −12 to +12 dB in half-decibel steps, 0 to start", all(p["min"] == -12 and p["max"] == 12 and p["step"] == 0.5 and p["default"] == 0
                                                                       for p in bands) and len(bands) == 10)
check("the volume after it, and the switch that stops clipping (on to start)", "gain" in keys and ed.defaults("geq")["fit"] is True)
check("settings out of range are pulled in, to the half decibel's range", ed.clean_params("geq", {"g1k": 40, "g31": -99})["g1k"] == 12
      and ed.clean_params("geq", {"g31": -99})["g31"] == -12)

# ---- each band on its own, and the bands together, land on their settings at the centres
worst = max((abs(band_gains({k: g})[i] - g), k, g) for i, k in enumerate(ed.GEQ_KEYS) for g in (12.0, -12.0))
check("each band alone, at +12 and −12, gives its setting at its centre (±1 dB)", worst[0] <= 1.0, f"{worst[1]} at {worst[2]:+.0f} dB: off by {worst[0]:.2f}")

rng = np.random.default_rng(11)
mixed = {"zigzag": [12, -12] * 5, "steps": [-12, -9, -6, -3, 0, 3, 6, 9, 12, 12], "random": list(np.round(rng.uniform(-12, 12, 10) * 2) / 2)}
for name, values in mixed.items():
    got = band_gains(curve(values))
    err = np.abs(got - np.array(values, float)).max()
    check(f"all ten together ({name}) land within 1 dB at every centre", err <= 1.0, f"worst {err:.2f} dB: {np.round(got, 2)}")

for sr in (44100, 96000):
    got = band_gains(curve(mixed["random"]), sr)
    err = np.abs(got - np.array(mixed["random"], float)).max()
    check(f"the same at {sr / 1000:g} kHz", err <= 1.0, f"worst {err:.2f} dB")

# ---- presets
presets = {p["id"]: p for p in fx.get("presets", [])}
check("the presets are there", {"flat", "bass", "treble", "voice", "phone", "loudness"} <= set(presets), sorted(presets))
for pid, pr in presets.items():
    check(f"preset {pr['name']}: every band within its range, all ten set", set(pr["gains"]) == set(ed.GEQ_KEYS)
          and all(-12 <= v <= 12 for v in pr["gains"].values()))
for pid in ("bass", "treble", "voice", "phone", "loudness"):
    if pid in presets:
        want = np.array([presets[pid]["gains"][k] for k in ed.GEQ_KEYS])
        got = band_gains(presets[pid]["gains"])
        check(f"preset {presets[pid]['name']} gives its curve (±1 dB at each centre)", np.abs(got - want).max() <= 1.0,
              f"{np.round(got, 1)} for {want}")
if "bass" in presets and "treble" in presets:
    lo, hi = band_gains(presets["bass"]["gains"]), band_gains(presets["treble"]["gains"])
    check("Bass Boost raises the lows, Treble Boost the highs", lo[1] > 4 and abs(lo[8]) < 0.5 and hi[8] > 4 and abs(hi[1]) < 0.5)

# ---- flat leaves the sound alone
n = SR * 4
t = np.arange(n) / SR
music = (0.3 * np.sin(2 * np.pi * 110 * t) + 0.15 * np.sin(2 * np.pi * 1760 * t) + 0.02 * rng.standard_normal(n)).astype(np.float32)
stereo = np.stack([music, np.roll(music, 300) * 0.7], axis=1)
d = ed.Doc.from_array(stereo, "flat")
d.apply("geq", 0, 0, ed.defaults("geq"))
check("Flat leaves the sound exactly as it was", np.array_equal(d.clip.read(0, d.length), stereo) and d.length == n)
d = ed.Doc.from_array(stereo, "flat")
d.apply("geq", 0, 0, presets["flat"]["gains"] if "flat" in presets else {})
check("…the Flat preset too", np.array_equal(d.clip.read(0, d.length), stereo))

# ---- one undo step, stereo kept apart
d = ed.Doc.from_array(stereo, "geq")
p = dict(ed.defaults("geq"), g125=6.0, g4k=-6.0, fit=False)
ctx = d.apply("geq", 0, 0, p)
y = d.clip.read(0, d.length)
check("one undo step, named, the same length", len(d.undo) == 1 and d.undo[-1][0] == "Graphic EQ" and d.length == n, f"undo {len(d.undo)}")
check("it changed the sound", not np.allclose(y, stereo, atol=1e-4))
check("each side worked on its own (the right is the left's echo, still)", np.allclose(y[2000:, 1], np.roll(y[:, 0], 300)[2000:] * 0.7, atol=2e-3))
d.undo_step()
check("undo brings it back exactly", np.array_equal(d.clip.read(0, d.length), stereo) and len(d.undo) == 0)
d.redo_step()
check("redo does it again", np.array_equal(d.clip.read(0, d.length), y))

# ---- mono, and a selection with soft joins
dm = ed.Doc.from_array(music, "mono")
dm.apply("geq", SR, 3 * SR, dict(ed.defaults("geq"), g1k=9.0))
ym = dm.clip.read(0, dm.length)
check("mono works, and outside the selection nothing changes", ym.shape == (n, 1) and np.array_equal(ym[:SR, 0], music[:SR])
      and np.array_equal(ym[3 * SR:, 0], music[3 * SR:]))
check("inside it the sound is different", not np.allclose(ym[int(1.5 * SR):int(2.5 * SR), 0], music[int(1.5 * SR):int(2.5 * SR)], atol=1e-3))

# ---- clipping
loud = np.stack([tone(63, 3.0, 0.8), tone(63, 3.0, 0.8)], axis=1)
boost = dict(ed.defaults("geq"), g31=12.0, g63=12.0, g125=12.0)
d = ed.Doc.from_array(loud, "loud")
ctx = d.apply("geq", 0, 0, boost)
y = d.clip.read(0, d.length)
check("Lower the volume (on): the peaks stay under 0 dBFS", np.abs(y).max() <= 1.0, f"peak {20 * np.log10(np.abs(y).max()):+.2f} dBFS")
check("…at −1 dB, and it says by how much", abs(20 * np.log10(np.abs(y).max()) + 1.0) < 0.05 and any("clip" in s for s in ctx.said), ctx.said)
d = ed.Doc.from_array(loud, "loud")
d.apply("geq", 0, 0, dict(boost, fit=False))
check("with it off, a +12 dB boost goes over (what the switch is for)", np.abs(d.clip.read(0, d.length)).max() > 1.0)
d = ed.Doc.from_array(stereo, "quiet")
d.apply("geq", 0, 0, dict(ed.defaults("geq"), g1k=3.0))
y_on = d.clip.read(0, d.length)
check("…and when nothing would clip, it doesn't lower anything",
      np.allclose(y_on, ed.geq_run(stereo, [3.0 if k == "g1k" else 0 for k in ed.GEQ_KEYS]), atol=1e-6))
d = ed.Doc.from_array(stereo, "gain")
d.apply("geq", 0, 0, dict(ed.defaults("geq"), gain=-6.0))
check("Then louder or quieter by −6 dB, the bands flat: exactly half", np.allclose(d.clip.read(0, d.length), stereo * ed.undb(-6), atol=1e-6))

# ---- a long recording, worked a minute at a time, gives the same as one run
long = np.tile(stereo, (38, 1))                                 # 152 s
p = dict(ed.defaults("geq"), **curve([9, 6, 3, -3, -6, 2, 4, -4, 8, -8]), fit=False)
d = ed.Doc.from_array(long, "long")
d.apply("geq", 0, 0, p)
whole = ed.fx_geq(long, ed.Ctx(), **{k: v for k, v in p.items()})
diff = np.abs(d.clip.read(0, d.length) - whole).max()
check("a minute at a time joins exactly", diff <= 1e-6, f"largest difference {diff:.2e}")
d = ed.Doc.from_array(long * 3.0, "long-loud")
ctx = d.apply("geq", 0, 0, dict(p, fit=True))
y = d.clip.read(0, d.length)
check("on a long, loud one too the peaks stay under 0 dBFS", np.abs(y).max() <= 1.0, f"peak {np.abs(y).max():.3f}")

# ---- in a recipe
steps = [{"fx": "geq", "params": dict(ed.defaults("geq"), g8k=-6.0)}]
d = ed.Doc.from_array(stereo, "recipe")
ed.run_steps(d, steps)
check("it runs as a step of a recipe", len(d.undo) == 1 and not np.allclose(d.clip.read(0, d.length), stereo, atol=1e-4))
check("on silence it gives silence", np.array_equal(ed.fx_geq(np.zeros((100, 2), np.float32), ed.Ctx(), g1k=6.0), np.zeros((100, 2), np.float32)))

print(f"\n{passed} passed, {len(failed)} failed")
if failed:
    print("failed:", ", ".join(failed))
    sys.exit(1)
