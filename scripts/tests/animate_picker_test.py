#!/usr/bin/env python3
"""Flipbook: Save As asks in the desktop's Save window (Picker), and writes to exactly the file that was agreed to.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/animate_picker_test.py .       (not as root)"""
import fcntl
import json

import picker_window as pw
from picker_window import HOME, check

FILMS, LOCKED = HOME / "films", HOME / "locked"
OLD, BUSY = FILMS / "Old.hanim", FILMS / "Busy.hanim"


def make_files():
    FILMS.mkdir()
    LOCKED.mkdir()
    LOCKED.chmod(0o555)
    OLD.write_text('{"old": true}')
    BUSY.write_text('{"busy": true}')


def mark(w, name):
    """Makes an unsaved change that can be found again in the file."""
    w.backend._doc["layers"][0]["name"] = name
    w.backend._dirty = True


def saved_mark(path):
    return json.loads(path.read_text())["layers"][0]["name"]


def save_as(w, path=None, meanwhile=None):
    if path:
        w.picker.will_choose(path, meanwhile)
    return w.asks("saveAs()")


def saving(w):
    w.backend.newDoc()
    w.backend.save()
    mark(w, "first")
    before = w.backend._path
    asked, said = save_as(w)
    check("Save As asks the desktop's Save window, with a name ready", len(asked) == 1 and asked[0][0] == "SaveFile"
          and asked[0][2]["current_name"].unpack() == "Untitled Animation.hanim", asked)
    check("a closed window saves nothing, and the changes are still unsaved", w.backend._path == before and w.backend._dirty and said == ""
          and sorted(p.name for p in FILMS.glob("*.hanim")) == ["Busy.hanim", "Old.hanim"], said)

    save_as(w, FILMS / "New #1")
    new = FILMS / "New #1.hanim"
    check("a new name, typed without its ending: written there, and it's the file worked on", saved_mark(new) == "first" and w.backend._path == new
          and not w.backend._dirty, w.backend._path)
    mark(w, "second")
    save_as(w, OLD)
    check("a file that was there, after Replace: that very file, not one beside it", saved_mark(OLD) == "second" and w.backend._path == OLD
          and not (FILMS / "Old 2.hanim").exists(), list(FILMS.iterdir()))
    mark(w, "third")
    save_as(w, OLD)
    check("…and again to the file that's open", saved_mark(OLD) == "third" and w.backend._path == OLD and not w.backend._dirty)

    mark(w, "fourth")
    with open(BUSY.with_name(".Busy.hanim.lock"), "w") as other_window:
        fcntl.flock(other_window, fcntl.LOCK_EX)
        _asked, said = save_as(w, BUSY)
    check("a file open in another window isn't replaced, and it's said", BUSY.read_text() == '{"busy": true}' and "open in another window" in said
          and w.backend._path == OLD and w.backend._dirty, said)
    _asked, said = save_as(w, LOCKED / "x.hanim")
    check("a folder that can't be written: said, and the changes are still unsaved", "Couldn't save" in said and w.backend._path == OLD and w.backend._dirty, said)
    w.backend.save()
    check("…and Ctrl+S still writes the file that's open", saved_mark(OLD) == "fourth")
    with open(OLD.with_name(".Old.hanim.lock")) as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            check("the replaced file is marked as open in this window", False)
        except BlockingIOError:
            check("the replaced file is marked as open in this window", True)

    _asked, said = save_as(w, new, meanwhile=w.backend.newDoc)
    check("another animation opened while choosing isn't written over the one that was named", saved_mark(new) == "first" and "nothing was saved" in said, said)


def demo(w):
    asked, said = save_as(w)
    check("the demo saves nothing and says so", not asked and "demo" in said, said)


pw.run("animate", make_files, [saving], [demo])
