"""Tempo's sound editor in its window: open a recording, check it, fix it, cut and undo, the spectrogram box, the
pencil, labels, save in place and as copies, a recipe on many files, and a song's region edited and put back.
With SHOTS=<folder>, pictures of it on the way.

    python3 scripts/tests/tempo_editor_ui.py <kit>
"""
import os
import sys
import tempfile
import time

home = tempfile.mkdtemp(prefix="tempoedui-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache", XDG_DATA_HOME=home + "/data",
                  QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"), HUGINN_SHOT_DELAY="900000")
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
sys.path.insert(0, SRC + "/apps")
sys.path.insert(0, SRC + "/shell")
SHOTS = os.environ.get("SHOTS", "")

import numpy as np  # noqa: E402
from PySide6.QtCore import QObject, QTimer, Qt, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

import huginn_app as ha  # noqa: E402
import huginn_tempo_edit as ed  # noqa: E402

SR = ed.SR
ok = bad = 0
said = []


def check(name, cond, extra=""):
    global ok, bad
    if cond:
        ok += 1
        print("ok  ", name, flush=True)
    else:
        bad += 1
        print("FAIL", name, extra, flush=True)


def heard(kind, ctx, msg):
    if "TempoEditor.qml" in msg or "Tempo.qml" in msg or ("qml" in msg.lower() and ("TypeError" in msg or "ReferenceError" in msg)):
        said.append(msg)


qInstallMessageHandler(heard)


def voice(seconds, seed=1, hum=0.0, noise=-70.0, level=0.15):
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    t = np.arange(n) / SR
    ph = 2 * np.pi * np.cumsum(120 * (1 + 0.04 * np.sin(2 * np.pi * 0.7 * t))) / SR
    from scipy.signal import butter, sosfilt
    buzz = sum(np.sin(k * ph) / k for k in range(1, 36))
    v = sum(g * sosfilt(butter(2, [fc - 60, fc + 60], "bandpass", fs=SR, output="sos"), buzz) for fc, g in ((700, 1), (1200, 0.6), (2600, 0.3)))
    v *= np.clip(np.sin(2 * np.pi * 2.9 * t), 0, None) ** 0.6
    v[int(n * 0.4):int(n * 0.55)] = 0
    v = v / np.abs(v).max() * level
    v += sum(hum / k * np.sin(2 * np.pi * 60 * k * t) for k in (1, 2, 3)) + rng.standard_normal(n) * 10 ** (noise / 20)
    return v.astype(np.float32)


def write(path, x, kind="wav", rate=44100, bits=16):
    d = ed.Doc.from_array(x)
    ed.write_clip(path, d.clip, kind, rate, bits)
    d.close()


def find(root, name):
    return root.findChild(QObject, name)


def shot(root, name):
    if SHOTS:
        root.grabWindow()
        root.grabWindow().save(os.path.join(SHOTS, name + ".png"))


def steps(engine):
    """The test, a step at a time: each `yield n` lets the window run for n ms (work in the background finishes
    through the real event loop)."""
    root = engine.rootObjects()[0]
    root.resize(1400, 880)
    b = engine.rootContext().contextProperty("Backend")
    e = b.editor
    music = os.path.join(home, "Music")
    os.makedirs(music, exist_ok=True)
    src = os.path.join(music, "interview.wav")
    write(src, voice(12.0, hum=0.01, noise=-52))

    def idle():
        return not e.busy

    def until(cond, secs=90):
        end = time.time() + secs
        while time.time() < end and not cond():
            yield 60
        return

    # ---- opening
    e.openFile(src)
    yield from until(lambda: e.open and idle())
    check("a recording opens in the editor", e.open and e.name == "interview")
    yield 300
    check("the window shows the editor, not the song", root.property("editing") is True and find(root, "soundEditor").property("visible") is True
          and find(root, "transport").property("visible") is False and find(root, "arrange").property("visible") is False)
    check("its kind is shown as it is", e.info.get("rate") == 44100 and e.info.get("channels") == 1 and e.info.get("kind") == "WAV", e.info)
    check("the heading is the recording's name", "interview" in root.property("heading"))
    yield from until(lambda: bool(e.report.get("findings")) and idle())
    ids = {f["id"] for f in e.report.get("findings", [])}
    check("the check finds the hum, the noise and the low level", {"hum", "noise", "loudness"} <= ids, ids)
    check("its four readings are shown", len(e.report.get("tiles", [])) == 4 and find(root, "checkPane").property("visible") is True)
    shot(root, "1-check")

    # ---- selecting, cutting, undo
    n0 = e.length
    e.select(SR * 1, SR * 2)
    yield 100
    check("a selection is shown", find(root, "edSelection").property("visible") is True and e.selInfo.get("has") is True)
    e.cut()
    yield 100
    check("cut takes it out", e.length == n0 - SR and e.hasClip)
    e.paste()
    yield 100
    check("paste puts it back in", e.length == n0)
    e.undo()
    e.undo()
    yield 100
    check("undo, twice, back to where it was", e.length == n0 and not e.canUndo)
    e.redo()
    yield 100
    check("redo", e.length == n0 - SR and e.redoName == "Paste")
    e.undo()
    from PySide6.QtTest import QTest
    root.requestActivate()
    QTest.keyClick(root, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    yield 100
    check("Ctrl+A selects it all", e.selA == 0 and e.selB == e.length)
    QTest.keyClick(root, Qt.Key.Key_Escape)
    yield 100
    check("Escape lets go", e.selA == e.selB)

    # ---- fixing what the check found
    e.fix("hum")
    yield from until(idle)
    yield 100
    check("Fix takes the hum out", e.undoName == "Remove Hum" and ed.find_hum(e.doc().clip.read(0, e.length))[0] == 0)
    yield from until(lambda: not e.report.get("stale") and idle(), 20)
    check("and the check runs again", "hum" not in {f["id"] for f in e.report.get("findings", [])}, e.report.get("findings"))
    e.apply("voice", {"target": "podcast", "strength": "normal"})
    yield from until(idle)
    got = ed.loudness_of(e.doc().clip)
    check("Clean Up Voice sets it for a podcast", abs(got + 16) < 0.8 and e.undoName == "Clean Up Voice", f"{got:.2f}")
    yield from until(lambda: not e.report.get("stale") and idle(), 20)
    yield 200
    shot(root, "2-cleaned")
    check("then the check has nothing to fix", not [f for f in e.report.get("findings", []) if f["severity"] == "fix"], e.report.get("findings"))

    # ---- the effects tab, preview, repeat
    ui = find(root, "soundEditor")
    ui.setProperty("tab", "volume")
    yield 100
    check("the effects of a kind are listed", find(root, "fxPane").property("visible") is True)
    check("…with the chosen one's settings", find(root, "fxPanel").property("visible") is True and ui.property("fxId") in ("gain", "noise"))
    e.select(SR * 3, SR * 4)
    e.apply("gain", {"db": -6})
    yield from until(idle)
    a = e.doc().clip.read(SR * 3, SR * 4)
    e.undo()
    yield 50
    b0 = e.doc().clip.read(SR * 3, SR * 4)
    check("an effect on the selection, and undone", np.allclose(a, b0 * ed.undb(-6), atol=1e-5))
    e.repeatLast()
    yield from until(idle)
    check("Ctrl+R runs it again", e.undoName == "Louder or Quieter")
    e.undo()
    was = (e.undoName, e.redoName, e.length, e.version)
    e.preview("fadeout", {"shape": "smooth"})
    yield from until(idle)
    yield 100
    check("preview plays without changing anything", (e.undoName, e.redoName, e.length, e.version) == was)
    e.stop()

    # ---- the spectrogram box
    ui.setProperty("mode", "both")
    ui.setProperty("tool", "box")
    yield 150
    wave = find(root, "waveView")
    check("both views: the spectrogram has room", wave.property("specHeight") > 50)
    e.selectBox(SR * 5, SR * 7, 2000, 4000)
    yield 120
    check("a box offers to quieten just those frequencies", find(root, "boxIsland").property("visible") is True and e.specHigh == 4000)
    shot(root, "3-spectrogram-box")
    e.apply("spectral", {"db": -40})
    yield from until(idle)
    check("Remove takes those frequencies out there", e.undoName == "Quieten These Frequencies")

    # ---- the pencil
    ui.setProperty("tool", "draw")
    ui.setProperty("mode", "wave")
    e.setView(SR * 6, SR * 6 + 200)
    yield 120
    before = e.doc().clip.read(SR * 6 + 50, SR * 6 + 60)[:, 0].copy()
    e.drawBegin()
    e.drawTo(SR * 6 + 50, 0.5, 0)
    e.drawTo(SR * 6 + 59, 0.5, 0)
    e.drawEnd()
    yield 100
    drawn = e.doc().clip.read(SR * 6 + 50, SR * 6 + 60)[:, 0]
    check("drawing sets the samples, one undo step", np.allclose(drawn, 0.5) and e.undoName == "Draw")
    shot(root, "4-drawing")
    e.undo()
    yield 50
    check("and undone", np.allclose(e.doc().clip.read(SR * 6 + 50, SR * 6 + 60)[:, 0], before))
    ui.setProperty("tool", "select")
    e.zoomFit()

    # ---- labels
    e.selectNone()
    e.labelSounds(-40, 0.4)
    yield 100
    check("a label for each stretch of sound", len(e.labels) >= 2, len(e.labels))
    ui.setProperty("tab", "labels")
    yield 100
    check("the labels are listed", find(root, "labelsPane").property("visible") is True)
    first = e.labels[0]
    e.renameLabel(first["id"], "Question")
    e.pickLabel(first["id"])
    yield 100
    check("a label renamed, and picking it selects what it covers", e.labels[0]["text"] == "Question" and e.selA == first["a"] and e.selB == first["b"])
    e.saveCopy("flac", "interview", "labels", 24, 0, 0)
    yield from until(idle)
    made = sorted(p for p in os.listdir(music) if p.startswith("interview - ") and p.endswith(".flac"))
    check("each label saved as its own file", len(made) == len([lb for lb in e.labels if lb["b"] > lb["a"]]) and "interview - Question.flac" in made, made)

    # ---- saving
    e.saveCopy("mp3", "interview", "all", 0, 0, 0)
    yield from until(idle)
    check("a copy beside it, never over anything", os.path.exists(os.path.join(music, "interview.mp3")))
    e.save()
    yield from until(idle)
    back = ed.Doc.open(src)
    check("Save writes over the file in its own format", not e.dirty and back.info["rate"] == 44100 and back.channels == 1
          and abs(ed.loudness_of(back.clip) + 16) < 1.0, (back.info, ed.loudness_of(back.clip)))
    back.close()

    # ---- recipes and many files
    e.saveRecipe("Interview")
    yield 50
    r = next((x for x in e.recipes if x["name"] == "Interview"), None)
    check("the steps taken saved as a recipe", r is not None and r["steps"] >= 2, e.recipes)
    batch = os.path.join(home, "Batch")
    os.makedirs(batch)
    for k in range(2):
        write(os.path.join(batch, f"take{k}.wav"), voice(4.0, seed=k + 3, level=0.05 + 0.1 * k))
    e.runBatch([os.path.join(batch, f"take{k}.wav") for k in range(2)], "even", "mp3")
    yield from until(lambda: not e.batch.get("running"), 120)
    res = e.batch.get("results") or []
    check("a recipe on many files saves each into Cleaned", len(res) == 2 and all(x["ok"] for x in res)
          and sorted(os.listdir(os.path.join(batch, "Cleaned"))) == ["take0.mp3", "take1.mp3"], res)
    e.deleteRecipe(r["id"])

    # ---- closing with changes asks first
    e.apply("gain", {"db": -1})
    yield from until(idle)
    from PySide6.QtQml import QQmlExpression, qmlContext
    QQmlExpression(qmlContext(root), root, "win.leaveEditor()").evaluate()
    yield 100
    check("closing with changes asks whether to save", root.property("edSheet") == "close" and find(root, "edSheet").property("visible") is True)
    shot(root, "5-closing")
    root.setProperty("edSheet", "")
    e.close()
    yield 150
    check("closed: the song is back", root.property("editing") is False and find(root, "arrange").property("visible") is True)

    # ---- a song's region, edited and put back
    b._demo = False
    rec = os.path.join(home, "line.wav")
    write(rec, voice(3.0, seed=9), rate=48000, bits=24)
    regions_before = {r["id"] for r in b._p["regions"]}
    b.importFiles([rec])
    yield 100
    rid = next(r["id"] for r in b._p["regions"] if r["id"] not in regions_before)
    old_file = b._r(rid)["file"]
    b.editRegion(rid)
    yield from until(lambda: e.open and idle())
    check("a song's region opens in the editor", e.open and e.region == rid)
    yield 100
    check("…with Back to the Song and Done", find(root, "edSave").property("text") == "Done" and find(root, "edClose").property("text") == "Back to the Song")
    shot(root, "6-region")
    e.apply("fadein", {"shape": "smooth"})
    yield from until(idle)
    e.save()                                           # (Done)
    yield from until(lambda: not e.open, 30)
    yield 100
    new_file = b._r(rid)["file"]
    check("Done puts the edited sound back into the region", new_file != old_file and os.path.exists(new_file) and "-edit-" in new_file, new_file)
    b.undo()
    yield 50
    check("and the song's undo puts the old one back", b._r(rid)["file"] == old_file)
    for f in (rec, new_file, old_file):
        if f.startswith("/tmp/") and os.path.exists(f):
            os.unlink(f)

    # ---- a new recording with no sound system
    e.newRecording()
    yield 100
    check("a new recording opens empty (no microphone here)", e.open and e.length == 0 and not e.recording)
    e.close()
    yield 100
    check("no QML complaints", not said, said[:6])
    QGuiApplication.instance().quit()


def drive(engine):
    it = steps(engine)

    def step():
        try:
            ms = next(it)
        except StopIteration:
            return
        except Exception:                                 # noqa: BLE001
            import traceback
            traceback.print_exc()
            global bad
            bad += 1
            QGuiApplication.instance().quit()
            return
        QTimer.singleShot(int(ms or 0), step)
    step()


class Engine(ha.QQmlApplicationEngine):
    def load(self, *a):
        super().load(*a)
        QTimer.singleShot(600, lambda: drive(self))


ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", "tempo", "--demo", "--shot", os.path.join(home, "shot.png")]
try:
    ha.main()
except SystemExit:
    pass
print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad or ok < 40 else 0)
