#!/usr/bin/env python3
"""Shortcuts: the file or folder a step opens is chosen in the desktop's window (Picker), or still typed, with {drive} and ~.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/shortcuts_picker_test.py .       (not as root)"""
import datetime
import json

import picker_window as pw
from picker_window import HOME, check

PLANS, FOLDER, ODD = HOME / "Plans #1?.odt", HOME / "Work ", HOME / "{date}.txt"      # (odd names, but real ones)
TODAY = HOME / f"{datetime.date.today().isoformat()}.txt"
SAVED = HOME / "data/huginn/shortcuts.json"


def make_files():
    FOLDER.mkdir()
    for path in (PLANS, ODD, TODAY):
        path.write_text("x")


def steps(w):
    return w.backend._list[0]["steps"]


def choosing(w):
    ident = w.backend.create()
    for _ in range(2):
        w.backend.addStep(ident, "file")
    w.backend.addStep(ident, "command")
    w.spin(300)
    empty = [{"do": "file"}, {"do": "file"}, {"do": "command"}]
    asked, said = w.asks(lambda: w.click("chooseFile"))
    check("Choose a File asks the desktop's window for a file", len(asked) == 1 and "directory" not in asked[0][2], asked)
    check("a closed window changes nothing", steps(w) == empty and said == "", (steps(w), said))
    w.picker.will_choose(PLANS)
    w.asks(lambda: w.click("chooseFile"))
    check("the chosen file is the step's, and is saved", steps(w)[0]["path"] == str(PLANS) and steps(w)[1:] == empty[1:]
          and json.loads(SAVED.read_text())["shortcuts"][0]["steps"][0]["path"] == str(PLANS), steps(w))
    check("…and its name shows on the step", w.js("cur.chain[0]") == "Open " + PLANS.name, w.js("cur.chain[0]"))
    w.picker.will_choose(FOLDER)
    asked, _said = w.asks(lambda: w.click("chooseFolder"))
    check("Choose a Folder asks for a folder, and takes it exactly as it's named", asked[0][2]["directory"].unpack() and steps(w)[0]["path"] == str(FOLDER), steps(w))

    was = json.dumps(steps(w))
    w.picker.will_choose(PLANS, meanwhile=lambda: w.backend.moveStep(ident, 0, 1))
    _asked, said = w.asks(lambda: w.click("chooseFile"))
    check("a step moved while choosing: no other step gets the file, and it's said", "nothing was changed" in said
          and json.dumps([steps(w)[1], steps(w)[0], steps(w)[2]]) == was, (steps(w), said))
    w.picker.will_choose(PLANS, meanwhile=lambda: w.backend.remove(ident))
    _asked, said = w.asks(lambda: w.click("chooseFile"))
    check("a shortcut deleted while choosing stays deleted", w.backend._list == [] and "nothing was changed" in said, said)


def demo(w):
    before = SAVED.read_bytes()
    ident = w.backend.create()
    w.backend.addStep(ident, "file")
    w.spin()
    w.picker.will_choose(PLANS)
    w.asks(lambda: w.click("chooseFile"))
    check("the demo leaves your shortcuts alone", SAVED.read_bytes() == before)


def outside():
    from PySide6.QtCore import QCoreApplication

    import huginn_shortcuts as hs
    app = QCoreApplication.instance() or QCoreApplication([])
    opened = []
    hs._start = opened.append

    def opens(step):
        opened.clear()
        hs.run_step(step, {"date": datetime.date.today().isoformat(), "drive": str(HOME)})
        return opened[0][1]
    shortcuts = hs.Shortcuts()
    ident = shortcuts.create()
    shortcuts.addStep(ident, "file")
    step = shortcuts._find(ident)["steps"][0]
    check("a file really called {date}.txt is the one that opens", app is not None and shortcuts.setStepFile(ident, 0, "", str(ODD)) == "" and opens(step) == str(ODD), opened)
    shortcuts.setStep(ident, 0, {"path": "{drive}/{date}.txt"})
    check("typed, {drive} and {date} still mean the drive and today", opens(step) == str(TODAY), opened)
    check("…and ~ is still your home folder, in shortcuts made before too", opens({"do": "file", "path": "~/" + PLANS.name}) == str(PLANS), opened)


pw.run("shortcuts", make_files, [choosing], [demo], outside)
