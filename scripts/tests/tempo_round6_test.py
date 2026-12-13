#!/usr/bin/env python3
"""Tempo, the bug hunt's findings: songs from a file that can't break it, the mixer thread that stops when told,
a keyboard's SysEx and pedal, notes kept on the keyboard, the sound editor's labels, recipe and saved mark, and the
pencil across both sides.
Usage: tempo_round6_test.py <kit root>   (QT_QPA_PLATFORM=offscreen; not as root)"""
import json
import os
import struct
import sys
import tempfile
import time
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root: this test writes and removes files")
home = tempfile.mkdtemp(prefix="tempo6-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/data", XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache",
                  QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"))
for d in ("Music", "Videos"):
    os.makedirs(os.path.join(home, d), exist_ok=True)
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
import numpy as np  # noqa: E402
import huginn_tempo_engine as se  # noqa: E402
import huginn_tempo_edit as ed  # noqa: E402

SR = se.SR
passed = failed = 0


def ok(what, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok  ", what)
    else:
        failed += 1
        print("FAIL", what, extra, flush=True)


# ================================================================ the sound editor: chunks are the editor's own
x = (np.arange(SR, dtype=np.float32) / SR)[:, None]
d = ed.Doc.from_array(x)
x[:] = 7.0                                             # the caller changes its array afterwards
ok("a recording's sound is its own: changing the array it came from changes nothing", float(d.clip.read(0, d.length).max()) < 1.0)
y = np.arange(SR * 2, dtype=np.float32)[:, None] / (SR * 2)
d = ed.Doc.from_array(y)
c = d.copy(0, SR // 4)
d.paste(SR, SR, c)
ok("paste puts the copy in (exactly)", np.array_equal(d.clip.read(SR, SR + SR // 4), y[:SR // 4]))
d.undo_step()
ok("undo gives the sound back exactly", np.array_equal(d.clip.read(0, d.length), y))

# ---- labels through Reverse and Repeat
d = ed.Doc.from_array(np.random.default_rng(1).normal(0, 0.1, (SR * 2, 1)).astype(np.float32))
d.add_label(0, SR // 2, "first half")
d.apply("reverse", 0, SR, {})
lb = next(x_ for x_ in d.labels if x_["text"] == "first half")
ok("Reverse: a label on the first half now covers the last half, where that sound plays", (lb["a"], lb["b"]) == (SR // 2, SR), (lb["a"], lb["b"]))
d = ed.Doc.from_array(np.random.default_rng(2).normal(0, 0.1, (SR * 2, 1)).astype(np.float32))
d.add_label(0, SR // 2, "all of it")
d.apply("repeat", 0, SR // 2, {"times": 2})
lb = next(x_ for x_ in d.labels if x_["text"] == "all of it")
ok("Repeat: a label over the selection covers every time it plays", (lb["a"], lb["b"]) == (0, 3 * SR // 2), (lb["a"], lb["b"]))

# ---- redo brings the recipe step back; undoing to what was saved isn't "edited"
d = ed.Doc.from_array(np.random.default_rng(3).normal(0, 0.1, (SR, 1)).astype(np.float32))
d.saved = d.version
d.apply("reverse", 0, SR // 2, {})
ok("an effect is a step of the recipe", [s_["fx"] for s_ in d.steps] == ["reverse"])
ok("…and the recording is edited", d.dirty)
d.undo_step()
ok("undone: not a step any more", d.steps == [])
ok("undone back to what was saved: not edited", not d.dirty)
d.redo_step()
ok("redone: the step is back in the recipe", [s_["fx"] for s_ in d.steps] == ["reverse"], d.steps)
ok("…and it's edited again", d.dirty)
d.saved = d.version
n = len(d.undo)
lid = d.add_label(0, 10, "x")["id"]
d.set_label(lid, text="x")
ok("renaming a label to its own name isn't an undo step", len(d.undo) == n + 1)
d.remove_label("no-such-label")
ok("removing a label that isn't there isn't one either", len(d.undo) == n + 1)

# ================================================================ a keyboard's bytes
st = {}
import huginn_tempo as ht  # noqa: E402
got = ht.parse_midi_bytes(st, bytes([0x90, 60, 100, 0xF0, 0x7E, 0x10, 0x40, 0x41, 0x42, 0xF7, 62, 90, 0x90, 61, 70]))
ok("a SysEx dump in the middle: passed over whole, no running status after it, the next note heard", got == [("on", 60, 100), ("on", 61, 70)], got)
got = ht.parse_midi_bytes(st, bytes([0x90, 64, 80, 0xF2, 0x10, 0x20, 65, 70]))
ok("song position: two bytes of its own, not a note (and the note before it is heard)", got == [("on", 64, 80)], got)
got = ht.parse_midi_bytes({}, bytes([0xB0, 64, 127, 0xE0, 0x00, 0x40, 0xF8, 0x80, 60, 0]))
ok("the pedal, a bend (centred) and a note-off, with a clock byte between", got == [("cc", 64, 127), ("bend", 0, 0), ("off", 60, 0)], got)
got = ht.parse_midi_bytes({}, bytes([0x91, 60, 0x7F, 0xFE, 61, 0x7F]))
ok("running status over active sensing (channel 2 too)", got == [("on", 60, 127), ("on", 61, 127)], got)

# ================================================================ songs from files
for bad in ([], "song", 3):
    try:
        se.tidy_project(bad)
        ok(f"not a song ({type(bad).__name__}): refused", False)
    except ValueError:
        ok(f"not a song ({type(bad).__name__}): refused", True)
p = se.tidy_project({"tempo": 0, "sig": [4, 0], "cycle": {"on": True}, "tempoChanges": [{"beat": "x", "bpm": float("nan")}, 5],
                     "sigChanges": [{"beat": 8, "sig": [7, 3]}, {"beat": 16, "sig": [3, 4]}],
                     "tracks": [{"id": "t1", "kind": "instrument"}, {"kind": "audio"}, "junk"],
                     "regions": [{"id": "r1", "track": "t1", "start": -4, "length": 1e9, "notes": [{"t": 0, "d": 1, "p": 200, "v": 900}, {"d": 1, "p": 60}]},
                                 {"id": "r2", "track": "nobody", "start": 0, "length": 4}]})
ok("tempo 0 becomes a tempo", p["tempo"] == 20.0)
ok("a 4/0 signature becomes 4/4", p["sig"] == [4, 4])
ok("a signature change in 7/3 is left out, 3/4 kept", [c["sig"] for c in p["sigChanges"]] == [[3, 4]])
ok("tempo changes that aren't numbers are made safe", all(20 <= c["bpm"] <= 400 for c in p["tempoChanges"]) and len(p["tempoChanges"]) == 1)
ok("a cycle with no start or end gets them", p["cycle"]["end"] > p["cycle"]["start"] >= 0)
ok("a track with no id, and junk, are left out", [t["id"] for t in p["tracks"]] == ["t1"])
r = p["regions"]
ok("a region on a track that isn't there is left out", [x_["id"] for x_ in r] == ["r1"])
ok("a region a billion beats long is at most the longest", r[0]["length"] == se.LONGEST and r[0]["start"] == 0)
ok("notes: pitch and velocity kept in range, a note with no time left out", r[0]["notes"] == [{"t": 0.0, "d": 1.0, "p": 127, "v": 127}], r[0]["notes"])
mm = se.MeterMap(p)
ok("…and the song plays: its bars can be counted", len(mm.bars(64)) > 0)

# ================================================================ sound files
wavp = Path(home) / "mono.wav"
se.write_wav(str(wavp), np.zeros(4800, np.float32) + 0.25, 16)
a = se.read_wav(str(wavp))
ok("a one-channel sound is written as a stereo file it reads back from (not half as long)", a.shape == (4800, 2) and abs(float(a[100, 1]) - 0.25) < 1e-3, a.shape)
bad = Path(home) / "bad.wav"
bad.write_bytes(b"RIFF" + struct.pack("<I", 20) + b"WAVE" + b"fmt " + struct.pack("<I", 4) + b"\x01\x00\x00\x00" + b"data" + struct.pack("<I", 0))
try:
    se.read_wav(str(bad))
    ok("a WAV with a cut-off header: refused with ValueError", False)
except ValueError:
    ok("a WAV with a cut-off header: refused with ValueError", True)
ok("…and loading it gives no sound instead of a crash", se.load_audio(str(bad)).shape[0] == 0)
zero = Path(home) / "zero.wav"
zero.write_bytes(b"RIFF" + struct.pack("<I", 36) + b"WAVE" + b"fmt " + struct.pack("<IHHIIHH", 16, 1, 0, SR, 0, 0, 16) + b"data" + struct.pack("<I", 4) + b"\0\0\0\0")
ok("a WAV that says it has no channels: no sound, no crash", se.load_audio(str(zero)).shape[0] == 0)
keep = Path(home) / "keep.wav"
se.write_wav(str(keep), np.zeros((480, 2), np.float32), 24)
size = keep.stat().st_size
try:
    se.write_wav(str(keep), np.zeros((480, 3), np.float32), 24)
except ValueError:
    pass
ok("a write that fails leaves the file that was there", keep.stat().st_size == size and not list(Path(home).glob("keep.wav.*.part")))
mid = se.write_midi([{"channel": 0, "program": 0, "notes": [(0.0, 1.0, 140, 128)]}], 120.0, (4, 4))
ok("MIDI export: velocity 128 is 127 (not 0, a note-off), pitch 140 is 127", bytes([0x90, 127, 127]) in mid and bytes([0x90, 12, 0]) not in mid)
try:
    se.read_midi(b"MThd\x00\x00")
    ok("a MIDI file cut off in its header: refused", False)
except ValueError:
    ok("a MIDI file cut off in its header: refused", True)
z = bytearray(se.write_midi([{"channel": 0, "program": 0, "notes": [(0.0, 1.0, 60, 100)]}], 120.0, (4, 4)))
i = z.find(b"\xFF\x51\x03")
z[i + 3:i + 6] = b"\x00\x00\x00"
song = se.read_midi(bytes(z))
ok("a MIDI file whose tempo is 0 µs a beat: read, at a tempo", 20 <= song["tempo"] <= 400, song["tempo"])

# ================================================================ the mixer
proj = {"tempo": 120, "sig": [4, 4], "tracks": [{"id": "t1", "kind": "audio", "name": "A", "volume": 0, "effects": [],
                                                  "frozen": {"file": "freeze/gone.wav", "key": ""}}],
        "regions": [], "master": {"volume": 0, "effects": [], "reference": {"file": "gone.wav"}, "hearRef": True}}
proj["tracks"][0]["frozen"]["key"] = se.freeze_key(proj, proj["tracks"][0])
m = se.Mixer(proj, Path(home))
ok("a frozen track whose recording is gone plays live (not silence)", "t1" not in m.frozen)
ok("a reference that's gone: the song plays", m.ref is None)
take = Path(home) / "take.wav"
se.write_wav(str(take), np.sin(np.arange(SR * 4) / 20.0)[:, None].repeat(2, 1).astype(np.float32) * 0.3, 24)
comp = {"id": "rc", "track": "t1", "kind": "audio", "start": 0.0, "length": 8.0, "file": str(take), "offset": 0.0,
        "takes": [{"file": str(take)}, {"file": str(take)}], "comp": [[0.0, 4.0, 0], [4.0, 8.0, 1]]}
proj2 = {"tempo": 120, "sig": [4, 4], "tracks": [{"id": "t1", "kind": "audio", "name": "A", "effects": []}], "regions": [comp],
         "master": {"volume": 0, "effects": []}}
m = se.Mixer(proj2, Path(home))
a1 = m._region_audio(proj2["tracks"][0], comp)
t0 = time.time()
for _ in range(50):
    a2 = m._region_audio(proj2["tracks"][0], comp)
ok("a comped region is put together once, not every block", a1 is a2 and time.time() - t0 < 0.5, time.time() - t0)
big = {"id": "rb", "track": "t1", "kind": "midi", "start": 0.0, "length": 1e7, "notes": [{"t": 0, "d": 1e7, "p": 60, "v": 100}]}
t0 = time.time()
a = se.render_midi_region(big, {"id": "grand"}, 120.0)
ok("a region and a note ten million beats long: drawn at most as long as the longest region", len(a) <= int((se.LONGEST * 0.5 + 10) * SR), len(a))

# ================================================================ the backend
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])


def spin(ms):
    lp = QEventLoop()
    QTimer.singleShot(ms, lp.quit)
    lp.exec()


T = ht.Tempo()
T._demo = False
said = []
T.said.connect(lambda text, bad: said.append(text))
T.newProject("empty", "Lighthouse")
spin(100)
tid = T.addTrack("instrument", "grand")
rid = T.addRegion(tid, 0.0, 1e6)
ok("a region asked for a million beats long is made the longest a region can be", T._r(rid)["length"] == 2000.0, T._r(rid)["length"])
i = T.addNote(rid, 0.0, 130, 1e6, 100)
ok("a note above the keyboard goes on its top key (not wrapped to the bottom)", T._r(rid)["notes"][i]["p"] == 127, T._r(rid)["notes"][i])
ok("…and no longer than the longest", T._r(rid)["notes"][i]["d"] <= 2000.0)
T.moveNote(rid, i, 0.0, -3)
ok("dragged below the keyboard: its lowest key", T._r(rid)["notes"][i]["p"] == 0)
T._p["tempoChanges"] = [{"beat": 8.0, "bpm": 100.0}, {"beat": 16.0, "bpm": 140.0}]
k = T.setTempoChange(0, "beat", 20.0)
ok("a tempo change moved past another: where it is now is said", k == 1 and T._p["tempoChanges"][k]["bpm"] == 100.0, (k, T._p["tempoChanges"]))
T._p["cycle"] = {"on": True, "start": 16.0, "end": 24.0}
T._p.setdefault("sections", []).append({"id": "s1", "start": 0.0, "length": 8.0, "name": "Intro"})
T.duplicateSection("s1")
ok("duplicating a section moves the tempo changes after it", [c["beat"] for c in T._p["tempoChanges"]] == [24.0, 28.0], T._p["tempoChanges"])
ok("…and the cycle", (T._p["cycle"]["start"], T._p["cycle"]["end"]) == (24.0, 32.0), T._p["cycle"])
held = []
T.noteOn = lambda p_, v_: (held.append(("on", p_)), T._held.__setitem__(p_, (0.0, v_)))
T.noteOff = lambda p_: (held.append(("off", p_)), T._held.pop(p_, None))
T._midi_event("on", 60, 100)
T._midi_event("cc", 64, 127)
T._midi_event("off", 60, 0)
ok("with the pedal down, a key let go keeps sounding", held == [("on", 60)], held)
T._midi_event("cc", 64, 0)
ok("…until the pedal comes up", held == [("on", 60), ("off", 60)], held)
T._midi_event("on", 62, 90)
T._midi_event("cc", 123, 0)
ok("all notes off ends a held note", held[-1] == ("off", 62) and not T._held, held)
del T.noteOn, T.noteOff

# ---- a song from a file that isn't one
songs = Path(home) / "songs"
bad_song = songs / "Broken.tempo"
bad_song.mkdir(parents=True)
(bad_song / "project.json").write_text("[1, 2, 3]")
before = T._p
said.clear()
T.openProject(str(bad_song))
ok("a project.json that isn't a song: said, and the open song stays", T._p is before and any("Couldn't open" in s_ for s_ in said), said)
odd = songs / "Odd.tempo"
odd.mkdir()
(odd / "project.json").write_text(json.dumps({"tempo": 0, "sig": [4, 0], "tracks": [{"id": "a", "kind": "instrument", "name": "Piano"}],
                                              "regions": [{"id": "r", "track": "a", "start": 0, "length": 4, "notes": [{"t": 0, "d": 1, "p": 60}]}]}))
T.openProject(str(odd))
ok("a song with tempo 0 and a 4/0 signature opens", T._p is not before and T._p["tempo"] == 20.0 and T._p["sig"] == [4, 4])
ok("…and its bars can be drawn", len(T._bar_starts(32)) > 0)
state = Path(home) / "data" / "huginn" / "tempo"
state.mkdir(parents=True, exist_ok=True)
(state / "state.json").write_text('"not a dict"')
T2 = ht.Tempo()
ok("a state file that isn't a dict doesn't stop Tempo starting", T2 is not None)

# ---- the mixer thread: a failure is said; an old thread can't add blocks
T.newProject("empty", "Breaks")
spin(50)
t1 = T.addTrack("instrument", "grand")
r1 = T.addRegion(t1, 0.0, 4.0)
T.addNote(r1, 0.0, 60, 1.0, 100)
said.clear()
orig = se.Mixer.render
se.Mixer.render = lambda self, n: (_ for _ in ()).throw(RuntimeError("a region it can't play"))
T.play()
end = time.time() + 5
while time.time() < end and T._playing:
    spin(30)
se.Mixer.render = orig
ok("a render error stops playing and says so (not a silent song that plays on)", not T._playing and any("Playing stopped" in s_ for s_ in said), said[-2:])
P = T._player
P.start(T._p, T._folder, 0, None, False, 0)
g0 = P.gen
P.stop()
ok("stopping makes the old thread's blocks unwanted", P.gen != g0)

# ---- stop() finishes stopping when the take can't be written
T.play()
spin(50)
T._recording = True
T._finish_recording = lambda: (_ for _ in ()).throw(OSError(28, "No space left on device"))
said.clear()
T.stop()
del T._finish_recording
ok("a take that can't be written: playing still stops, and it's said", not T._playing and not T._recording and any("Couldn't keep the recording" in s_ for s_ in said), said)

# ================================================================ the sound editor window's backend
E = T._editor
E._set_doc(ed.Doc.from_array(np.zeros((SR, 2), np.float32), "Two sides"))
E.drawBegin()
for f in range(100, 140):
    E.drawTo(f, 0.5, 0)
for f in range(140, 180):
    E.drawTo(f, -0.5, 1)
v_mid = E._doc.version
E.drawEnd()
xs = E._doc.clip.read(100, 180)
ok("the pencil across from the left lane to the right keeps what it drew on the left", float(xs[:40, 0].min()) > 0.4 and float(xs[40:, 1].max()) < -0.4, (xs[:3], xs[-3:]))
ok("…as one undo step", E._doc.undo[-1][0] == "Draw")
ok("…with a version of its own (not one used while drawing)", E._doc.version > v_mid)
E._last = ("reverse", {})
E._set_doc(ed.Doc.from_array(np.zeros((SR, 1), np.float32), "Another"))
ok("Repeat Last forgets the last recording's effect when another opens", E._last is None)
aif = Path(home) / "voice.aif"
aif.write_bytes(b"FORM")
dd = ed.Doc.from_array(np.zeros((SR, 1), np.float32), "voice")
dd.path, dd.info["kind"] = str(aif), "wav"
E._set_doc(dd)
copies = []
E.saveCopy = lambda *a_: copies.append(a_)
said.clear()
E.said.connect(lambda t_, b_: said.append(t_))
E.save()
del E.saveCopy
ok("Save on an AIFF: the original isn't written over with WAV bytes; a copy is made, and it's said",
   aif.read_bytes() == b"FORM" and copies and copies[0][0] == "wav" and any("can't write" in s_ for s_ in said), (copies, said))

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
