"""Tempo's sound editor in its window: the Graphic EQ's panel. It opens from the Tone tab with ten sliders side by
side, each named by its frequency for a screen reader; a preset moves them, the keyboard moves one, Reset puts them
back, and Apply changes the sound in one undo step. With SHOTS=<folder>, a picture of it.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/tempo_graphic_eq_ui.py .
"""
import os
import sys
import tempfile
import time

if hasattr(os, "geteuid") and os.geteuid() == 0:
    sys.exit("Run this as your own user, not as root.")

home = tempfile.mkdtemp(prefix="tempogequi-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache", XDG_DATA_HOME=home + "/data",
                  QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"), HUGINN_SHOT_DELAY="900000")
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
sys.path.insert(0, SRC + "/apps")
sys.path.insert(0, SRC + "/shell")
SHOTS = os.environ.get("SHOTS", "")

import numpy as np  # noqa: E402
from PySide6.QtCore import QObject, QTimer, Qt, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QAccessible, QGuiApplication  # noqa: E402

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


def find(root, name):
    """By objectName, through the items as drawn too (what a Repeater makes isn't always a QObject child)."""
    got = root.findChild(QObject, name)
    if got is not None:
        return got
    todo = [root.contentItem()] if hasattr(root, "contentItem") else []
    while todo:
        it = todo.pop()
        if it.objectName() == name:
            return it
        todo += it.childItems()
    return None


def steps(engine):
    root = engine.rootObjects()[0]
    root.resize(1400, 880)
    e = engine.rootContext().contextProperty("Backend").editor
    music = os.path.join(home, "Music")
    os.makedirs(music, exist_ok=True)
    src = os.path.join(music, "chord.wav")
    t = np.arange(SR * 4) / SR
    x = (0.2 * np.sin(2 * np.pi * 125 * t) + 0.1 * np.sin(2 * np.pi * 4000 * t)).astype(np.float32)
    d = ed.Doc.from_array(np.stack([x, x], axis=1))
    ed.write_clip(src, d.clip, "wav", SR, 24)
    d.close()

    def until(cond, secs=90):
        end = time.time() + secs
        while time.time() < end and not cond():
            yield 60

    e.openFile(src)
    yield from until(lambda: e.open and not e.busy)
    check("a recording opens in the editor", e.open)
    yield 300

    ui = find(root, "soundEditor")
    ui.setProperty("tab", "tone")
    yield 100
    names = [f["id"] for g in e.groups if g["id"] == "tone" for f in g["fx"]]
    check("the Graphic EQ is in the Tone list", "geq" in names, names)
    find(root, "fx-geq").clicked.emit()
    yield 200
    panel = find(root, "geqPanel")
    check("picking it shows its panel", ui.property("fxId") == "geq" and panel is not None and panel.property("visible") is True)

    faders = [find(root, "geq-" + k) for k in ed.GEQ_KEYS]
    check("ten sliders", all(f is not None and f.isVisible() for f in faders), [k for k, f in zip(ed.GEQ_KEYS, faders) if f is None])
    if not all(faders):
        QGuiApplication.instance().quit()
        return
    xs = [f.mapToScene(f.boundingRect().topLeft()).x() for f in faders]
    ys = {round(f.mapToScene(f.boundingRect().topLeft()).y()) for f in faders}
    check("side by side, lowest on the left", all(b > a + 20 for a, b in zip(xs, xs[1:])) and len(ys) == 1, (xs, ys))
    check("tall enough to use", min(f.height() for f in faders) >= 50, [f.height() for f in faders])
    acc = [QAccessible.queryAccessibleInterface(f) for f in faders]
    check("each is a slider to a screen reader, named by its frequency", all(a is not None and a.role() == QAccessible.Role.Slider for a in acc)
          and [a.text(QAccessible.Text.Name) for a in acc] == list(ed.GEQ_NAMES), [a.text(QAccessible.Text.Name) for a in acc if a])
    check("all at 0 to start", all(abs(f.property("value")) < 1e-9 for f in faders))
    check("the clip switch is named, and on", find(root, "geqFit").property("on") is True
          and QAccessible.queryAccessibleInterface(find(root, "geqFit")).text(QAccessible.Text.Name) == "Lower the volume so it doesn't clip")

    # a preset moves the sliders
    bass = find(root, "geqPreset-bass")
    check("the presets are there", all(find(root, "geqPreset-" + p) is not None for p in ("flat", "bass", "treble", "voice", "phone", "loudness")))
    bass.clicked.emit()
    yield 150
    want = [g for i, n, g in ed.GEQ_PRESETS if i == "bass"][0]
    got = [f.property("value") for f in faders]
    check("Bass Boost moves the sliders to its curve", got == [float(v) for v in want], got)
    check("…and reads as chosen", bass.property("on") is True and find(root, "geqPreset-flat").property("on") is False)
    if SHOTS:
        root.grabWindow().save(os.path.join(SHOTS, "geq-bass.png"))

    # the keyboard moves one half a decibel
    root.requestActivate()
    faders[5].forceActiveFocus()
    yield 50
    from PySide6.QtTest import QTest
    QTest.keyClick(root, Qt.Key.Key_Up)
    QTest.keyClick(root, Qt.Key.Key_Up)
    yield 100
    check("Up moves the focused slider up half a decibel at a time", abs(faders[5].property("value") - 1.0) < 1e-9,
          faders[5].property("value"))
    check("the preset no longer reads as chosen once a band moves", bass.property("on") is False)

    # Apply: one undo step
    before = e.doc().clip.read(0, e.length).copy()
    n_undo = len(e.doc().undo)
    find(root, "fxApply").clicked.emit()
    yield from until(lambda: not e.busy)
    yield 100
    check("Apply changes the sound, one undo step", len(e.doc().undo) == n_undo + 1 and e.undoName == "Graphic EQ"
          and not np.allclose(e.doc().clip.read(0, e.length), before, atol=1e-4), e.undoName)
    e.undo()
    yield 100
    check("undo puts it back", np.array_equal(e.doc().clip.read(0, e.length), before))

    # Reset
    find(root, "fxReset").clicked.emit()
    yield 100
    check("Reset puts every slider back to 0", all(abs(f.property("value")) < 1e-9 for f in faders) and find(root, "geqPreset-flat").property("on") is True)

    # other effects still get their usual settings
    find(root, "fx-tone").clicked.emit()
    yield 100
    check("the Tone effect still shows its own settings", find(root, "geqPanel").property("visible") is False)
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
sys.exit(1 if bad or ok < 15 else 0)
