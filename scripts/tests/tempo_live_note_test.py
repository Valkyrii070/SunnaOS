"""Tempo: a key pressed live sounds at once, even the first time. The first note of a General MIDI instrument (the
default Grand Piano among them) used to make all of that instrument's notes with FluidSynth before it sounded: two to
seven seconds with the window frozen (found by the app fuzz). Now a live key plays the instrument's stand-in synth
until its notes are ready, they're made in the background, and a song's instruments are made as soon as it opens.
Usage: tempo_live_note_test.py /src"""
import os, shutil, sys, tempfile, time
from pathlib import Path
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
home = Path(tempfile.mkdtemp(prefix="tempo-live-"))
os.environ.update(HOME=str(home), XDG_CACHE_HOME=str(home / ".cache"), XDG_CONFIG_HOME=str(home / ".config"),
                  XDG_DATA_HOME=str(home / ".local/share"), QT_QPA_PLATFORM="offscreen")
sys.path[:0] = [SRC + "/apps", SRC + "/shell"]
ok = bad = 0


def check(name, cond, extra=""):
    global ok, bad
    if cond:
        ok += 1
        print("ok  ", name)
    else:
        bad += 1
        print("FAIL", name, extra, flush=True)


import numpy as np
import huginn_tempo_engine as se
from scipy.signal import lfilter  # noqa: F401  (Tempo warms scipy as its window opens)
can_gm = bool(se.soundfont()) and bool(shutil.which("fluidsynth"))
print("FluidSynth and a SoundFont here:", can_gm)


def wait_ready(program, secs=90):
    end = time.time() + secs
    while time.time() < end and not se.gm_ready(program):
        time.sleep(0.05)
    return se.gm_ready(program)


# ---- the engine: a cold instrument never makes a live key wait
t0 = time.time()
a = se.live_note({"id": "grand"}, 60, 100, 6.0)
took = time.time() - t0
check("a live key on a piano not made yet sounds at once", took < 0.3 and a.size > 0 and float(np.abs(a).max()) > 0.01, took)
check("…and the piano's notes are being made in the background", se.gm_ready(0) or 0 in se._WARMING)
if can_gm:
    check("…ready a few seconds later", wait_ready(0))
    t0 = time.time()
    b = se.live_note({"id": "grand"}, 60, 100, 6.0)
    took = time.time() - t0
    real = se.instrument_note({"id": "grand"}, 60, 100, 6.0)
    check("then the key plays the real piano, still at once", took < 0.1 and b.shape == real.shape and np.allclose(b, real), took)
    check("a stand-in only until then (it isn't the piano)", a.shape != real.shape or not np.allclose(a[:len(real)], real))
check("instruments that aren't General MIDI are played as before", np.allclose(se.live_note({"id": "organ"}, 60, 100, 1.0), se.instrument_note({"id": "organ"}, 60, 100, 1.0)))
calls = []
real_warm = se.warm_gm
se.warm_gm = lambda program: calls.append(program)
se.warm_instruments([{"id": "grand"}, {"id": "strings"}, {"id": "pad"}, None, {"id": "plugin", "uri": "x"}])
se.warm_gm = real_warm
check("a song's instruments: only the General MIDI ones are made ahead (piano, strings; the default for none)", calls == [0, 48, 0], calls)

# ---- in the app: a new song warms its instruments, and the first key doesn't freeze the window
from PySide6.QtGui import QGuiApplication
app = QGuiApplication([])
import huginn_tempo as ht
se._GM.pop(33, None)                                     # Fingered Bass: not made yet in this run
song = ht.Tempo(False)
song.newProject("songwriter", "Fjord Song")
check("a new song starts making its General MIDI instruments (the bass here)", se.gm_ready(33) or 33 in se._WARMING)
bass = next(t for t in song._p["tracks"] if (t.get("instrument") or {}).get("id") == "fingered")
song.selectTrack(bass["id"])
t0 = time.time()
song.noteOn(40, 100)
took = time.time() - t0
song.noteOff(40)
check("the first key on it doesn't wait", took < 0.4, took)
if can_gm:
    check("…and the bass is ready soon after", wait_ready(33))
print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
