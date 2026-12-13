#!/usr/bin/env python3
"""Games: a game of your own is chosen in the desktop's Open window (Picker), and only a program can be one.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/games_picker_test.py .       (not as root)"""
import os

import picker_window as pw
from picker_window import HOME, check

WINDOWS_GAME, LINUX_GAME = HOME / "Star Boat #1" / "StarBoat.exe", HOME / "lantern" / "lantern"
NOT_MARKED, LETTER = HOME / "downloads" / "Moon.x86_64", HOME / "letter"


def make_files():
    for path in (WINDOWS_GAME, LINUX_GAME, NOT_MARKED, LETTER):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
        path.chmod(0o755 if path == LINUX_GAME else 0o644)
    os.mkfifo(HOME / "pipe.exe")


def shelf(w):
    return [g["exe"] for g in w.backend._own]


def adding(w):
    asked, said = w.asks(lambda: w.click("", "Add a Game"))
    check("Add a Game asks the desktop's window for a file", len(asked) == 1 and asked[0][0] == "OpenFile" and "directory" not in asked[0][2], asked)
    check("…that can show every file, since a Linux game may have no ending", asked and ("Every file", [(0, "*")]) in asked[0][2]["filters"].unpack())
    check("a closed window adds nothing, says nothing and opens nothing", shelf(w) == [] and said == "" and w.js('sheet === "" && !profile'), said)

    for path, why in ((LETTER, "isn't a program"), (HOME, "isn't a file"), (HOME / "pipe.exe", "isn't a file"), (HOME / "gone.exe", "isn't a file")):
        w.picker.will_choose(path)
        _asked, said = w.asks("openAdd()")
        check(f"{path.name if path != HOME else 'a folder'}: {why}, so it isn't added", why in said and shelf(w) == [] and not w.js("profile"), said)

    for path in (WINDOWS_GAME, LINUX_GAME, NOT_MARKED):
        w.picker.will_choose(path)
        _asked, said = w.asks("openAdd()")
        check(f"{path.name} is added, and its profile opens", shelf(w)[-1:] == [str(path)] and w.js("profile") and "Added" in said, said)
        w.js("profile = false")
    before = shelf(w)
    w.picker.will_choose(LINUX_GAME)
    _asked, said = w.asks("openAdd()")
    check("one that's there already isn't added twice: it's shown", shelf(w) == before and "already" in said and w.js("cur.name") == "lantern" and w.js("profile"), said)


def demo(w):
    w.picker.will_choose(WINDOWS_GAME)
    w.asks("openAdd()")
    check("the demo adds nothing", shelf(w) == [g for g in shelf(w) if g != str(WINDOWS_GAME)] and not w.js("profile"))


def outside():
    import huginn_games
    check("Games' own folder browser is gone", not any(hasattr(huginn_games.Games, name) for name in ("browse", "browseUp", "listing", "folder")))


pw.run("games", make_files, [adding], [demo], outside)
