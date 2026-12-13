#!/usr/bin/env python3
"""Tempo's rows of buttons never lie over each other, however narrow the window and however long the song's name.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/tempo_rows_test.py .       (not as root)"""
import math
import struct
import wave

import picker_window as pw
from picker_window import HOME, check

WIDTHS = (1064, 1280, 1366, 1400, 1920)                    # (1064: beside another window on a 1280 screen)
# Narrower than the window can be made, but about the room the top row has in one that fills a 1280 screen, where it shares
# that row with the top bar's own islands.
FILLED = 880
LONG = "The long way home from the harbour, second version with strings"
RECORDING = HOME / f"{LONG}.wav"
ROWS = ("addIsland", "undoIsland", "zoomIsland", "regionIsland", "sectionActions", "drawer", "benchTabs", "rollTools")


def make_files():
    with wave.open(str(RECORDING), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(48000)
        out.writeframes(b"".join(struct.pack("<h", int(9000 * math.sin(i / 20))) for i in range(48000)))


def box(item):
    corner = item.mapToScene(item.boundingRect().topLeft())
    return corner.x(), corner.y(), corner.x() + item.width(), corner.y() + item.height()


def crossing(islands):
    """The pairs of these (name, box) that lie over each other."""
    return [(one, other) for k, (one, a) in enumerate(islands) for other, b in islands[k + 1:]
            if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]]


def islands(w, transport):
    """Each island showing above the arrangement or the recording, and that pane itself."""
    title_end, tool_start, top = w.js("titleEnd"), w.js("toolStart"), w.js("topY")
    found = [("title", (w.js("liftLeft"), top, title_end, top + 40)), ("tools", (tool_start, top, w.root.width() - 12, top + 40))]
    for name in (transport, "arrange", "edPane", *ROWS):
        item = w.find(name)
        if item is not None:
            found.append((name, box(item)))
    return found


def toolbar(w):
    items = w.js("toolbar")                                 # (a QML list: it has a count and places, and no more)
    return [items.at(k) for k in range(items.count())]


def buttons(w):
    """Every button showing in the rows, as the toolbar and the islands list them."""
    found = [item for item in toolbar(w) if item.isVisible()]
    for name in ROWS:
        island = w.find(name)
        if island is not None and name != "drawer":
            rows = [child for child in island.childItems() if child.metaObject().className().startswith("QQuickRow")]
            found += [child for child in (rows or [island])[0].childItems() if child.isVisible() and child.property("tip") is not None]
    return found


def fits(w, what, transport="transport", widths=WIDTHS):
    for width in widths:
        w.root.setWidth(width)
        w.spin(350)                                         # (the arrangement takes a moment to make room for the drawer)
        found = islands(w, transport)
        check(f"{what}, {width} wide: nothing lies over anything else", not crossing(found), (crossing(found), found))
        outside = [name for name, (left, _top, right, _bottom) in found if left < 0 or right > width]
        check(f"{what}, {width} wide: nothing runs out of the window", not outside, outside)
        unnamed = [b for b in buttons(w) if not (b.property("text") or b.property("tip"))]
        check(f"{what}, {width} wide: a button without its words says what it is", not unnamed, len(unnamed))
        bare = [b.property("icon") for b in toolbar(w) if b.isVisible() and not b.property("text")]
        check(f"{what}, {width} wide: no two of the toolbar's bare icons are the same", len(bare) == len(set(bare)) and "" not in bare, bare)


def a_song(w):
    w.backend.newProject("empty", "My Song")
    w.js('sheet = ""')
    track = w.backend.property("tracks")[0]["id"]
    region = w.backend.addRegion(track, 0.0, 16.0)
    section = w.backend.addSection("Verse", 0.0, 8.0)
    w.backend.selectRegion(region)
    w.spin()
    missing = {"transport", "addIsland", "zoomIsland", "regionIsland", "benchTabs", "rollTools"} - {name for name, _box in islands(w, "transport")}
    check("every row is showing, to be looked at", not missing, missing)
    fits(w, "a short name")
    words = [b.property("text") for b in toolbar(w) if b.isVisible() and b.property("word")]
    check("with plenty of room every button has its words", len(words) == 6 and all(words), words)
    w.backend.rename(LONG)
    fits(w, "a long name", widths=(FILLED, *WIDTHS))
    w.js('drawer = "loops"')
    fits(w, "the loops open")
    w.js(f'selSection = "{section}"')
    fits(w, "a section picked")
    w.js('drawer = ""; selSection = ""')


def moving_down(w):
    w.root.setWidth(1064)
    w.spin(300)
    transport, arrange, tools = (box(w.find(name)) for name in ("transport", "arrange", "arrangeTools"))
    check("where the top row can't hold the transport it has a row of its own, and the rest moves down", transport[1] > 52 and tools[1] > transport[3] and arrange[1] > tools[3],
          (transport, tools, arrange))
    w.root.setWidth(1920)
    w.spin(300)
    check("and it goes back up when there's room", box(w.find("transport"))[1] == 10 and box(w.find("arrange"))[1] == 122)


def the_tips(w):
    over = [(row, pane) for row, pane in (("arrangeTools", "arrange"), ("arrangeActions", "arrange"), ("benchTabs", "pianoRoll")) if w.find(row).z() <= w.find(pane).z()]
    check("a button's tip isn't under the pane below it", not over, over)


def the_sound_editor(w):
    w.backend.property("editor").openFile(str(RECORDING))
    for _ in range(100):
        w.spin(100)
        if w.js("editing") and w.find("edTransport") is not None:
            break
    fits(w, "a recording", "edTransport", (FILLED, *WIDTHS))


pw.run("tempo", make_files, [a_song, moving_down, the_tips, the_sound_editor])
