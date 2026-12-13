"""Tempo's sound editor: the Noise Gate (huginn_tempo_edit, effect "gate"), on sound made here: loud tone bursts (the
words) with a quiet hiss under everything and a soft breath-like puff between them.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/tempo_gate_test.py .
"""
import os
import sys
import tempfile
from pathlib import Path

if hasattr(os, "geteuid") and os.geteuid() == 0:
    sys.exit("Run this as your own user, not as root.")

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
sys.path.insert(0, str(KIT / "apps"))
WORK = Path(tempfile.mkdtemp(prefix="tempo-gate-"))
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


def rms_db(x):
    return 20 * np.log10(max(np.sqrt(np.mean(np.asarray(x, np.float64) ** 2)), 1e-12))


def sec(s):
    return int(s * SR)


# 6 s: words at 0.5–1.5 s and 3–4 s (−10 dB tone), a breath at 2–2.4 s (−34 dB noise), hiss at −60 dB all through
rng = np.random.default_rng(7)
n = sec(6)
t = np.arange(n) / SR
hiss = 0.001 * rng.standard_normal(n)
words = np.zeros(n)
for a, b in ((0.5, 1.5), (3.0, 4.0)):
    words[sec(a):sec(b)] = 0.45 * np.sin(2 * np.pi * 220 * t[sec(a):sec(b)])
breath = np.zeros(n)
breath[sec(2.0):sec(2.4)] = 0.02 * rng.standard_normal(sec(0.4))
x = (words + breath + hiss).astype(np.float32)
stereo = np.stack([x, x * 0.8], axis=1)

check("there's a Noise Gate among the clean-up effects", "gate" in ed.FX and ed.FX["gate"]["group"] == "clean")

if "gate" in ed.FX:
    d = ed.Doc.from_array(stereo, "gate")
    ctx = d.apply("gate", 0, 0, {"threshold": -30.0, "amount": 30.0, "attack": 10.0, "hold": 50.0, "release": 100.0})
    y = d.clip.read(0, d.length)
    check("one undo step, the same length", len(d.undo) == 1 and d.length == n, f"undo {len(d.undo)}, length {d.length}")
    q0, q1 = sec(4.5), sec(5.8)                                 # long after the last word: fully closed
    check("the hiss between words is 30 dB lower", abs((rms_db(y[q0:q1, 0]) - rms_db(stereo[q0:q1, 0])) + 30.0) < 0.5,
          f"{rms_db(stereo[q0:q1, 0]):.1f} → {rms_db(y[q0:q1, 0]):.1f} dB")
    b0, b1 = sec(2.0), sec(2.4)
    check("the breath (under the level) is 30 dB lower", rms_db(y[b0:b1, 0]) < rms_db(stereo[b0:b1, 0]) - 29.0,
          f"{rms_db(stereo[b0:b1, 0]):.1f} → {rms_db(y[b0:b1, 0]):.1f} dB")
    w0, w1 = sec(0.5), sec(1.5)
    check("the words are left exactly as they were", np.allclose(y[w0:w1], stereo[w0:w1], atol=1e-6),
          f"largest change {np.abs(y[w0:w1] - stereo[w0:w1]).max():.2e}")
    check("both sides gated together (the right stays 0.8 of the left)", np.allclose(y[:, 1], y[:, 0] * 0.8, atol=1e-6))
    # opening ahead of a word, staying open after it, then closing over the release
    g = np.abs(y[:, 0]) / np.maximum(np.abs(stereo[:, 0]), 1e-9)
    pre = g[sec(3.0) - sec(0.004):sec(3.0)]
    check("it's open before the word starts (it looks ahead)", np.median(pre) > 0.9, f"gain {np.median(pre):.3f}")
    held = g[sec(4.0) + sec(0.01):sec(4.0) + sec(0.045)]
    check("it stays open for the hold after the word", np.median(held) > 0.99, f"gain {np.median(held):.3f}")
    mid = g[sec(4.0) + sec(0.05) + sec(0.045):sec(4.0) + sec(0.05) + sec(0.055)]
    check("then closes gradually over the release", 0.04 < np.median(mid) < 0.95, f"gain {np.median(mid):.3f}")
    check("nothing gets louder", np.all(np.abs(y) <= np.abs(stereo) + 1e-6))
    d.undo_step()
    check("undo brings the hiss back", np.array_equal(d.clip.read(0, d.length), stereo))

    # silence: "Lower it by" at the top of its range
    d = ed.Doc.from_array(stereo, "gate")
    d.apply("gate", 0, 0, {"threshold": -30.0, "amount": 100.0})
    check("at 100 dB the gaps are silent", rms_db(d.clip.read(q0, q1)) < -150, f"{rms_db(d.clip.read(q0, q1)):.1f} dB")

    # a selection: only it is touched, with soft joins
    d = ed.Doc.from_array(stereo, "gate")
    d.apply("gate", sec(4.5), sec(5.5), {"threshold": -30.0, "amount": 30.0})
    y = d.clip.read(0, d.length)
    check("outside the selection nothing changes", np.array_equal(y[:sec(4.5)], stereo[:sec(4.5)]) and np.array_equal(y[sec(5.5):], stereo[sec(5.5):]))
    check("inside it the hiss is lower", rms_db(y[sec(4.6):sec(5.4), 0]) < rms_db(stereo[sec(4.6):sec(5.4), 0]) - 25)

    # a long recording (run a minute at a time) gives the same as one run
    long = np.tile(x, 25)[:, None]                              # 150 s
    d = ed.Doc.from_array(long, "long")
    d.apply("gate", 0, 0, {"threshold": -30.0, "amount": 30.0, "hold": 300.0, "release": 600.0})
    whole = ed.fx_gate(long, ed.Ctx(), threshold=-30.0, amount=30.0, hold=300.0, release=600.0)
    check("a minute at a time joins exactly", np.allclose(d.clip.read(0, d.length), whole, atol=1e-6),
          f"largest difference {np.abs(d.clip.read(0, d.length) - whole).max():.2e}")

    check("settings out of range are pulled in", ed.clean_params("gate", {"amount": 500, "threshold": 99})["amount"] == 100
          and ed.clean_params("gate", {"threshold": 99})["threshold"] == -10)
    check("it says nothing went wrong on silence", len(ed.fx_gate(np.zeros((100, 2), np.float32), ed.Ctx())) == 100 and ctx is not None)

print(f"\n{passed} passed, {len(failed)} failed")
if failed:
    print("failed:", ", ".join(failed))
    sys.exit(1)
