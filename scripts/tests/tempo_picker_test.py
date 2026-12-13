#!/usr/bin/env python3
"""Tempo's export for a game asks for its folder in the desktop's own window (Picker).

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/tempo_picker_test.py .       (not as root)"""
import picker_window as pw
from picker_window import HOME, check

SPACED, GODOT, LOCKED = HOME / "sounds #1 ", HOME / "MyGame", HOME / "locked"      # (a folder's name can end in a space)
EXPORTS = HOME / "Music" / "Tempo Exports"
SHEET = 'sheet = "game"'


def make_files():
    for folder in (SPACED, GODOT, LOCKED):
        folder.mkdir()
    (GODOT / "project.godot").write_text("[application]\n")
    LOCKED.chmod(0o555)


def waits_for_export(w):
    for _ in range(600):                                    # a minute
        if not w.backend.property("gameBusy"):
            return
        w.spin(100)
    check("the export finishes", False)


def choosing(w):
    w.backend.newProject("empty", "Boss Fight")
    track = w.backend.property("tracks")[0]["id"]
    region = w.backend.addRegion(track, 0.0, 4.0)
    w.backend.addNote(region, 0.0, 60, 1.0, 100)
    w.js(SHEET)
    w.spin()
    asked, said = w.asks(lambda: w.click("gameFolder"))
    check("the folder is asked for in the desktop's window", len(asked) == 1 and asked[0][0] == "OpenFile" and asked[0][2]["directory"].unpack() is True, asked)
    check("a closed window leaves Music/Tempo Exports, and says nothing", shown(w) == "In Music/Tempo Exports" and said == "", (shown(w), said))
    w.picker.will_choose(GODOT)
    w.asks(lambda: w.click("gameFolder"))
    check("a Godot project is chosen, and known for one", shown(w) == f"In {GODOT}" and "A Godot project" in w.find("gameFolderNote").property("text"))
    w.asks(lambda: w.click("gameFolder"))
    check("closing the window the next time keeps it", shown(w) == f"In {GODOT}")
    w.click("gameSoundFolder")
    w.spin()
    check("its sound folder is one click away", shown(w) == f"In {GODOT / 'audio'}", shown(w))


def shown(w):
    return w.find("gameFolderShown").property("text")


def exporting(w):
    w.picker.will_choose(SPACED)
    w.asks(lambda: w.click("gameFolder"))
    w.asks(lambda: w.click("gameGo"))
    waits_for_export(w)
    check("the files go in exactly the folder chosen, a space at the end of its name and all", [f.name for f in SPACED.iterdir()] == ["boss_fight.wav"]
          and not SPACED.with_name("sounds #1").exists(), list(HOME.iterdir()))
    w.picker.will_choose(LOCKED)
    w.asks(lambda: w.click("gameFolder"))
    _asked, said = w.asks(lambda: w.click("gameGo"))
    check("a folder that can't be written to: said", "can't be written" in said and not list(LOCKED.iterdir()), said)
    w.click("gameFolderReset")
    w.spin()
    check("and back to Music/Tempo Exports", shown(w) == "In Music/Tempo Exports" and w.find("gameFolderReset") is None)
    w.asks(lambda: w.click("gameGo"))
    waits_for_export(w)
    check("where the files go then, as before", [f.name for f in EXPORTS.rglob("*.wav")] == ["boss_fight.wav"], list(EXPORTS.rglob("*")))


def in_demo(w):
    w.js(SHEET)
    w.spin()
    w.asks(lambda: w.click("gameFolder"))
    check("the demo keeps its own folder", shown(w) == "In Music/Tempo Exports")


pw.run("tempo", make_files, [choosing, exporting], demo=[in_demo])
