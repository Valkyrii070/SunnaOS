"""Easel saves in the background: the window stays free, what's done meanwhile is kept and still counts as unsaved, two
saves never overlap, closing waits, and a save that fails says so and leaves the old file.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/easel_background_save_test.py .
"""
import os
import sys
if os.geteuid() == 0:
    sys.exit("run this as an ordinary user")
import json  # noqa: E402
import tempfile  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

home = tempfile.mkdtemp(prefix="easelsave-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/d", XDG_CONFIG_HOME=home + "/c", XDG_CACHE_HOME=home + "/cache", XDG_RUNTIME_DIR=home)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
SRC = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
sys.path[:0] = [str(SRC / "apps"), str(SRC / "shell")]

import numpy as np  # noqa: E402
from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv[:1])
import huginn_easel as ez  # noqa: E402
import huginn_easel_ui as eu  # noqa: E402

passed = failed = 0


def ok(label, good, detail=""):
    global passed, failed
    passed, failed = passed + bool(good), failed + (not good)
    print(("ok   " if good else "FAIL ") + label + ("" if good else f"   {detail}"), flush=True)


def until(test, seconds=20.0):
    end = time.monotonic() + seconds
    while not test() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)
    return bool(test())


real = ez.Document.save_easel
gate, begun, writing = threading.Event(), threading.Event(), []
most = 0


def slow(self, path):
    """save_easel, held open until the test lets it go."""
    global most
    writing.append(path)
    most = max(most, len(writing))
    begun.set()
    gate.wait(20)
    try:
        real(self, path)
    finally:
        writing.remove(path)


def hold():
    gate.clear()
    begun.clear()
    ez.Document.save_easel = slow


def let_go():
    gate.set()
    ez.Document.save_easel = real


alive = []                                   # (every Easel made here is kept: Python may tidy one away on the saving thread)


def picture(name="", w=200, h=150):
    e, msgs, kept = eu.Easel(False, ""), [], []
    alive.append(e)
    e.said.connect(lambda m, bad: msgs.append((m, bad)))
    e.kept.connect(kept.append)
    e.newDoc(w, h, "#FFFFFF")
    if name:
        assert e.saveAs(f"{home}/{name}")
        msgs.clear()
        kept.clear()
    return e, msgs, kept


def colour(path, k=0):
    return ez.Document.load_easel(str(path)).layers[k]["image"].pixelColor(5, 5).name()


def paint(e, c, push=True):
    l = e.doc.layers[0]
    if push:
        e._push("Paint")
    l["image"].fill(QColor(c))
    e.doc.touch(l)


# ================================================================ the window is free, and edits made meanwhile stay
e, msgs, kept = picture("one.easel")
one = Path(home) / "one.easel"
paint(e, "#ff0000")
ok("painted on: unsaved", e.dirty and not e.saving)
hold()
t = time.monotonic()
ok("Save says it has begun…", e.save() is True)
ok("…and comes back at once, with the file still being written", time.monotonic() - t < 1 and begun.wait(5) and e.saving and not kept)
ok("…the old file is still there, whole", colour(one) == "#ffffff")
ok("not marked saved before it is", e.dirty and not msgs)
paint(e, "#00ff00")
let_go()
ok("then it's done, and said", until(lambda: kept) and kept == [True] and any("Saved" in m for m, _ in msgs), (kept, msgs))
ok("the file has the picture as it was when Save was pressed", colour(one) == "#ff0000", colour(one))
ok("what was painted meanwhile is kept, and still unsaved", e.doc.layers[0]["image"].pixelColor(5, 5).name() == "#00ff00" and e.dirty and not e.saving)
e.undo()
ok("Undo back to what was saved: saved", not e.dirty)
e.redo()
ok("Redo: unsaved", e.dirty)
e.save()
ok("saved again: the newer picture, and nothing unsaved", until(lambda: len(kept) == 2) and colour(one) == "#00ff00" and not e.dirty)

# a slider still moving when Ctrl+S is pressed: the rest of its drag is the same step of Undo, but not in the file
lid = e.doc.layers[0]["id"]
e.setLayer(lid, "opacity", 0.9)
hold()
e.save()
begun.wait(5)
n = len(e._undo)
e.setLayer(lid, "opacity", 0.4)
let_go()
until(lambda: len(kept) == 3)
ok("a slider dragged on through a save: one step, and what came after the save is unsaved",
   len(e._undo) == n and e.dirty and abs(ez.Document.load_easel(str(one)).layers[0]["opacity"] - 0.9) < 1e-6, (len(e._undo), n, e.dirty))
e.save()
until(lambda: len(kept) == 4)
ok("…and saving again has it", not e.dirty and abs(ez.Document.load_easel(str(one)).layers[0]["opacity"] - 0.4) < 1e-6)
e.startTransform()
e._xform["cx"] += 60
e.save()
ok("Save with a free transform open: what's on screen is what's saved", until(lambda: len(kept) == 5) and e._xform is None and not e.dirty
   and ez.Document.load_easel(str(one)).layers[0]["image"].pixelColor(5, 5).alpha() == 0)

# ================================================================ two saves of one file never overlap
e, msgs, kept = picture("two.easel")
two = Path(home) / "two.easel"
most = 0
hold()
for c in ("#110000", "#220000", "#330000", "#440000"):
    paint(e, c)
    e.save()
e._autosave()
ok("saves asked for during a save wait: one being written, one kept waiting", len(e._saves) == 2, len(e._saves))
let_go()
ok("…never two at once, and the last one wins", until(lambda: not e._saves) and most == 1 and colour(two) == "#440000" and not e.dirty, (most, colour(two)))
ok("nothing half-written is left beside it", not [p.name for p in Path(home).iterdir() if ".saving" in p.name])
other, _m, other_kept = picture("")
paint(other, "#0000aa")
hold()
paint(e, "#550000")
e.save()
other.keepAs(str(two))
begun.wait(5)
time.sleep(0.1)
ok("another picture saved over the same file waits too", most == 1 and len(writing) == 1)
let_go()
ok("…and both are done", until(lambda: len(other_kept) == 1 and not e._saves) and colour(two) == "#0000aa")

# a first save under a name, and Ctrl+S before it's done: the same file, not "where should it go?"
e, msgs, kept = picture()
ok("a picture with no place yet: Save says so", e.save() is False and not e._saves)
hold()
(Path(home) / "new place").mkdir()
e.keepAs(home + "/new place/first")
ok("Ctrl+S while its first save is going: the same file", e.save() is True and e._saves[-1]["path"] == home + "/new place/first.easel")
let_go()
ok("…and then it's the picture's file", until(lambda: not e._saves) and e.doc.path == home + "/new place/first.easel" and e.docName == "first.easel")

# ================================================================ failures
e, msgs, kept = picture("bad.easel")
bad = Path(home) / "bad.easel"
before = bad.read_bytes()
paint(e, "#123456")


def full(img, quick=False):
    raise OSError(28, "No space left on device")


packed = ez.png_packed
ez.png_packed = full
e.save()
ok("a full disk: said, and not marked saved", until(lambda: kept) and kept == [False] and msgs == [("Couldn't save: No space left on device", True)] and e.dirty, (kept, msgs))
ez.png_packed = packed
ok("…the old file is as it was, with nothing beside it", bad.read_bytes() == before and not list(Path(home).glob(".bad*")))
ok("saveAs, which waits, says no as well", e.saveAs("/proc/nowhere/x.easel") is False and e.doc.path == str(bad))
e.save()
ok("and once there's room it saves", until(lambda: len(kept) == 3) and kept[-1] and colour(bad) == "#123456" and not e.dirty)

# ================================================================ closing, and the recovery copy
e, msgs, kept = picture("close.easel")
paint(e, "#abcdef")
hold()
e.save()
begun.wait(5)
threading.Timer(0.3, let_go).start()
e.leaving()
ok("Easel closing during a save: waits for it", colour(home + "/close.easel") == "#abcdef" and not e._saves and not e.dirty and kept == [True])

copies = lambda: sorted(p.name for p in eu.RECOVERY.glob("*")) if eu.RECOVERY.is_dir() else []  # noqa: E731
paint(e, "#fedcba")
hold()
t = time.monotonic()
e._autosave()
ok("the recovery copy is made in the background too, and isn't a save", time.monotonic() - t < 1 and begun.wait(5) and not e.saving and e.dirty)
e.closeDoc()
let_go()
ok("closed while its copy was being written: no copy is left", until(lambda: not e._saves) and copies() == [], copies())
e, msgs, kept = picture("copy.easel")
paint(e, "#fedcba")
e._autosave()
until(lambda: not e._saves)
about = json.loads((eu.RECOVERY / f"{e._doc_key}.json").read_text(encoding="utf-8"))
ok("a copy, and what it's a copy of; the picture is still its own file's, and unsaved",
   len(copies()) == 2 and about == {"name": "copy.easel", "was": home + "/copy.easel"} and e.doc.path == home + "/copy.easel" and e.dirty and not msgs and not kept)
e._autosave()
ok("nothing new: no second copy", not e._saves)
paint(e, "#010203")
hold()
e._autosave()
e.save()
let_go()
ok("saved while the copy was being written: saved, and no copy is left", until(lambda: not e._saves) and not e.dirty and copies() == [] and colour(home + "/copy.easel") == "#010203", copies())

# a folder being worked through (it borrows the open picture's place) while the picture is being saved
paint(e, "#111213")
hold()
e.save()
begun.wait(5)
folder = Path(home) / "folder"
folder.mkdir()
ez.new_image(40, 30, "#808080").save(str(folder / "a.png"))
e._actions = [{"name": "Nothing", "steps": []}]
e.batch(0, str(folder))
app.processEvents()
let_go()
ok("a save that ends while a folder is being worked through: the picture comes back saved", until(lambda: not e._saves and e._batch is None) and not e.dirty
   and e.doc.path == home + "/copy.easel")

# ================================================================ a real, large picture: how long the window stands still
W, H = 5000, 4000
e, msgs, kept = picture("", W, H)
for k in range(3):
    e.addLayer("pixel")
    noise = np.random.default_rng(k).integers(0, 255, (H // 8, W // 8, 4), np.uint8)
    e.doc.layers[-1]["image"] = ez.array_to_image(np.kron(noise, np.ones((8, 8, 1), np.uint8)).copy())
    e.doc.touch(e.doc.layers[-1])
gaps, last = [], [time.perf_counter()]


def tick():
    now = time.perf_counter()
    gaps.append(now - last[0])
    last[0] = now


ticker = QTimer(interval=1)
ticker.timeout.connect(tick)
ticker.start()
t = time.perf_counter()
last[0] = t
e.keepAs(home + "/large.easel")
until(lambda: kept, 120)
took = time.perf_counter() - t
ok(f"a 20-megapixel picture of four layers: {took * 1000:.0f} ms to save, the window never still for longer than {max(gaps) * 1000:.0f} ms",
   kept == [True] and max(gaps) < max(0.25, took / 2), (took, max(gaps)))
ticker.stop()
back = ez.Document.load_easel(home + "/large.easel")
ok("…and it reads back exactly", all(np.array_equal(ez.image_to_array(a["image"]), ez.image_to_array(b["image"])) for a, b in zip(e.doc.layers, back.layers)))

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
