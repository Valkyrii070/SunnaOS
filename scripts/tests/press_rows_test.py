#!/usr/bin/env python3
"""Lists that could only be used with a mouse, used with one and then without: days, books, alarms, places, episodes, songs,
programs, files in an archive, Godot projects, the window's own three buttons, the Open and Save window and the live island.

Each runs on its own with sample content, offscreen. What a click, a double click, a right click and Ctrl or Shift did
they still do, and Tab reaches each list once, the arrows go along it, and Return, Space and the Menu key do the rest.
Usage: press_rows_test.py <repo root> [app ...]   (not as root)"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("not as root")
SRC = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
APPS = ["calendar", "books", "clock:alarms", "contacts", "maps", "podcasts", "godot", "music", "monitor", "archives", "easel", "chooser", "live"]
if sys.argv[2:3] != ["one"]:
    failed = total = 0
    for app in sys.argv[2:] or APPS:
        home = tempfile.mkdtemp(prefix="press-rows-")
        os.mkdir(home + "/r", 0o700)
        env = dict(os.environ, HOME=home, XDG_CONFIG_HOME=home + "/c", XDG_DATA_HOME=home + "/d", XDG_CACHE_HOME=home + "/k", XDG_STATE_HOME=home + "/s",
                   XDG_RUNTIME_DIR=home + "/r", QT_QPA_PLATFORM="offscreen", HUGINN_SHOT_DELAY="900000")
        try:
            r = subprocess.run([sys.executable, __file__, str(SRC), "one", app], capture_output=True, text=True, timeout=150, env=env)
            said = r.stdout + r.stderr
        except subprocess.TimeoutExpired as late:
            said = (late.stdout or b"").decode() + "\nFAIL " + app + ": took too long"
        lines = [line for line in said.splitlines() if line.startswith(("ok  ", "FAIL")) or ".qml:" in line or "Error" in line]
        print("\n".join(f"{app}: {line}" for line in lines))
        total += sum(line.startswith("ok  ") for line in lines)
        failed += sum(not line.startswith("ok  ") for line in lines) + ("finished" not in said)
        if "finished" not in said:
            print(f"FAIL {app}: didn't finish", said[-600:])
    print(f"{total} passed, {failed} failed")
    sys.exit(1 if failed else 0)

NAME, _, PAGE = sys.argv[3].partition(":")
sys.path[:0] = [str(SRC / "apps"), str(SRC / "shell")]
from PySide6.QtCore import QEventLoop, QPointF, Qt, QTimer, QUrl  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlEngine, QQmlExpression  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

K, LEFT, RIGHT, NONE = Qt.Key, Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier
CTRL, SHIFT = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier


def ok(what, cond, extra=""):
    print("ok  " if cond else "FAIL", what, "" if cond else str(extra)[:500], flush=True)


def settle(ms=120):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


class Window:
    def __init__(self, win):
        self.w = win
        win.requestActivate()
        settle(300)

    def js(self, code, item=None):
        e = QQmlExpression(QQmlEngine.contextForObject(item or self.w), item or self.w, code)
        v = e.evaluate()
        if e.hasError():
            print("FAIL js", code, e.error().toString(), flush=True)
        v = v[0] if isinstance(v, tuple) else v
        return v.toVariant() if hasattr(v, "toVariant") else v

    def items(self, want):
        out, todo = [], [self.w.contentItem()]
        while todo:
            at = todo.pop(0)
            if at.isVisible():
                if want(at):
                    out.append(at)
                todo[:0] = at.childItems()
        return out

    def rows(self):
        return self.items(lambda i: i.property("pressRow") is True and i.isEnabled())

    def named(self, name):
        return next((i for i in self.items(lambda i: i.objectName() == name or (i.property("name") == name and i.property("hovered") is not None))), None)

    def at(self):
        return self.w.activeFocusItem()

    def spot(self, item, dx=None, dy=None):
        return item.mapToScene(QPointF(item.width() / 2 if dx is None else dx, item.height() / 2 if dy is None else dy)).toPoint()

    def show(self, item):
        """Scrolls to it, as a person would first."""
        f = item.parentItem()
        while f is not None and f.property("contentY") is None:
            f = f.parentItem()
        if f is not None and f.property("contentHeight") > f.height():
            y = item.mapToItem(f.property("contentItem"), QPointF(0, 0)).y()
            f.setProperty("contentY", max(0, min(f.property("contentHeight") - f.height(), y - f.height() / 2)))
            settle(300)

    def still(self, item):
        """Waits for it to stop moving (a page sliding open), so a click lands on it and not where it was."""
        was, steady = None, 0
        for _ in range(40):
            steady = steady + 1 if self.spot(item) == was else 0
            if steady == 4:                                 # (a page can wait a moment before it slides)
                return
            was = self.spot(item)
            settle(40)

    def click(self, item, button=LEFT, mods=NONE, dx=None, dy=None):
        self.still(item)
        QTest.mouseClick(self.w, button, mods, self.spot(item, dx, dy))
        settle(450)                                         # (past the double-click time, so the next click is a click)

    def double(self, item, dx=None):
        p = self.spot(item, dx)
        QTest.mouseClick(self.w, LEFT, NONE, p)
        QTest.mouseDClick(self.w, LEFT, NONE, p)
        settle(450)

    def key(self, k, mods=NONE):
        QTest.keyClick(self.w, k, mods)
        settle()

    def tab_to_rows(self, limit=80):
        """Tab from where the window starts until it comes to a row: that row."""
        for _ in range(limit):
            self.key(K.Key_Tab)
            if self.at() is not None and self.at().property("pressRow") is True:
                return self.at()
        return None

    def stops(self, limit=120):
        """How many of the rows Tab stops at, going all the way round."""
        seen, first = set(), None
        for _ in range(limit):
            self.key(K.Key_Tab)
            i = self.at()
            if i is None:
                continue
            here = (i.mapToScene(QPointF(0, 0)).x(), i.mapToScene(QPointF(0, 0)).y(), i.width())
            if first is None:
                first = here
            elif here == first:
                break
            if i.property("pressRow") is True:
                seen.add(here)
        return len(seen)


def lights(t):
    """The window's close, minimise and fill buttons (every app has them)."""
    named = [i for i in t.items(lambda i: i.width() == 12 and i.height() == 12 and i.property("activeFocusOnTab")) if i.metaObject().indexOfMethod("press()") >= 0]
    ok("window: its three buttons are on the Tab way round", len(named) == 3, len(named))
    if len(named) == 3:
        named[2].forceActiveFocus()
        t.key(K.Key_Space)
        settle(200)
        ok("window: Space on the third fills the screen", t.js("maximised"))
        t.key(K.Key_Space)
        settle(200)
        ok("window: and again puts it back", not t.js("maximised"))
        t.click(named[2])
        ok("window: a click fills it too", t.js("maximised"))
        t.click(next(i for i in t.items(lambda i: i.width() == 12 and i.metaObject().indexOfMethod("press()") >= 0 and i.property("index") == 2)))
        ok("window: and a click puts it back", not t.js("maximised"))


def calendar(t):
    first = t.js("Backend.selected")
    row = t.tab_to_rows()
    ok("month: Tab comes to the chosen day", row and row.property("modelData") and first in row.property("rowKey"), row and row.property("rowKey"))
    ok("month: which says its date", row and row.property("name").count(",") >= 1, row and row.property("name"))
    for key, by in ((K.Key_Right, 1), (K.Key_Down, 8), (K.Key_Left, 7), (K.Key_Up, 0), *[(K.Key_Down, 7 * (n + 1)) for n in range(6)]):
        t.key(key)
        want = t.js(f"Qt.formatDate(new Date(new Date('{first}T12:00:00').getTime() + {by} * 86400000), 'yyyy-MM-dd')")
        now = t.js("Backend.selected")
        ok(f"month: {key.name[4:]} goes to {by} days on, and the keyboard with it", now == want and t.at().property("rowKey") == "day:" + now, (now, want, t.at() and t.at().property("rowKey")))
    ok("month: Tab stops at one day, not at all of them", t.stops() == 1)
    other = next(r for r in t.rows() if r.property("rowKey")[4:] != t.js("Backend.selected"))
    key = other.property("rowKey")
    t.click(other)
    ok("month: a click chooses a day", "day:" + t.js("Backend.selected") == key, (key, t.js("Backend.selected")))
    t.js("setView('week')")
    settle()
    day = t.js("Backend.selected")
    here = next(r for r in t.rows() if day in r.property("rowKey"))
    here.forceActiveFocus()
    t.key(K.Key_Right)
    ok("week: Right goes to the next day, and the keyboard with it", t.js("Backend.selected") > day and t.at().property("rowKey") == "week:" + t.js("Backend.selected"), t.at().property("rowKey"))
    last = t.rows()[0]
    key = last.property("rowKey")
    t.click(last)
    ok("week: a click chooses a day", "week:" + t.js("Backend.selected") == key)
    lights(t)


def books(t):
    asked = []
    t.js("Backend").open = asked.append
    row = t.tab_to_rows()
    ok("Tab comes to the first book", row and row == t.rows()[0] and row.property("name"))
    t.key(K.Key_Right)
    ok("Right goes to the next", t.at() == t.rows()[1])
    t.key(K.Key_Left)
    t.key(K.Key_End)
    ok("End goes to the last", t.at() == t.rows()[-1])
    t.key(K.Key_Return)
    ok("Return opens it", asked == [t.js("modelData.path", t.at())], asked)
    asked.clear()
    t.click(t.rows()[0])
    ok("a click opens one", asked == [t.js("modelData.path", t.rows()[0])], asked)


def clock(t):
    t.js("page = 'Alarms'; Backend.saveAlarm('', '7:30', [], 'Up')")
    settle(200)
    row = t.tab_to_rows()
    ok("Tab comes to an alarm, which says what it is", row and "Alarm, " in row.property("name"), row and row.property("name"))
    t.key(K.Key_Return)
    ok("Return opens it to change", t.js("sheet && sheet.kind") == "alarm")
    t.js("sheet = null")
    settle()
    t.click(t.rows()[0], dx=30)
    ok("a click opens it to change", t.js("sheet && sheet.kind") == "alarm")
    t.js("sheet = null")
    settle()
    was = t.js("Backend.alarms[0].on")
    row = t.rows()[0]
    t.click(row, dx=row.width() - 30)
    ok("its switch still only turns it on and off", t.js("Backend.alarms[0].on") != was and not t.js("sheet"))


def contacts(t):
    row = t.tab_to_rows()
    ok("Tab comes to the first letter there is", row and row.property("modelData") == t.js("firstLetter"), row and row.property("name"))
    t.key(K.Key_Down)
    ok("Down goes to the next one with people", t.at() == t.rows()[1])
    t.key(K.Key_End)
    ok("End to the last", t.at() == t.rows()[-1])
    before = t.js("list.contentY")
    t.key(K.Key_Return)
    moved = t.js("list.contentY")
    ok("Return goes there", moved > before or t.js("list.contentHeight <= list.height"), (before, moved))
    t.click(t.rows()[0])
    ok("a click on the first comes back", t.js("list.contentY") < moved or moved == before, (before, moved, t.js("list.contentY")))
    ok("Tab stops at one letter", t.stops() == 1)


def maps(t):
    shown, b = [], t.js("Backend")
    b._results = [{"name": n, "detail": "A street", "lat": 51.0 + i, "lon": 0.1, "kind": "place"} for i, n in enumerate(("One", "Two"))]
    b.changed.emit()
    b.moved.connect(lambda lat, *_: shown.append(lat))
    settle()
    rows = t.rows()
    ok("places found are rows", len(rows) >= 1, len(rows))
    if not rows:
        return
    row = t.tab_to_rows()
    ok("Tab comes to a place, named", row and row.property("modelData"))
    t.key(K.Key_Return)
    ok("Return shows it", len(shown) == 1, shown)
    t.key(K.Key_Tab)
    t.key(K.Key_Space)
    ok("its own buttons are the next Tab stops, and don't show it: From Here starts the trip there", len(shown) == 1 and b._from.get("name") == "One", b._from)
    t.click(next(i for i in t.items(lambda i: i.property("hovered") is not None and i.property("pressRow") is None and t.js("wordsIn(this, 0)", i) == "To Here")))
    ok("and To Here ends it there by a click", b._to.get("name") == "One" and len(shown) == 1, b._to)
    t.click(t.rows()[1], dy=10)
    ok("a click shows it", len(shown) == 2, shown)


def podcasts(t):
    row = t.tab_to_rows()
    ok("Tab comes to the episodes", row and row.property("name"))
    second = t.js("Backend.episodes[1].id")
    t.key(K.Key_Down)
    ok("Down goes to the next", t.at().property("rowKey") == "episode:" + str(second), t.at().property("rowKey"))
    t.key(K.Key_Tab)
    keep = t.at()
    ok("Tab goes to its Keep, which shows", t.js("wordsIn(this, 0)", keep) == "Keep" and keep.property("opacity") == 1, t.js("wordsIn(this, 0)", keep))
    t.key(K.Key_Tab)
    was = t.js("Backend.episodes[1].played")
    t.key(K.Key_Space)
    ok("and to Played, which Space presses", t.js("Backend.episodes[1].played") != was)
    ok("the list is made again, and the keyboard is still on that episode", t.at() and t.at().property("rowKey") == "episode:" + str(second), t.at())
    t.key(K.Key_Return)
    ok("Return plays it", t.js("now.id") == second, t.js("now.id"))
    other = next(r for r in t.rows() if r.property("rowKey") != "episode:" + str(second))
    key = other.property("rowKey")
    t.click(other, dx=200)
    ok("a click plays one", "episode:" + str(t.js("now.id")) == key)


def godot(t):
    asked = []
    t.js("Backend").openProject = asked.append
    row = t.tab_to_rows()
    ok("Tab comes to a project", row and row.objectName().startswith("project-"))
    name = row.objectName()
    t.key(K.Key_Menu)
    ok("the Menu key asks what to open it with, and the keyboard goes there", t.js("menuFor !== null") and t.at().property("pressRow") and t.at() != row)
    t.key(K.Key_Escape)
    ok("Escape closes that, and the keyboard is back on the project", t.js("menuFor === null") and t.at().objectName() == name)
    t.click(row, RIGHT, dx=100)
    ok("a right click asks too", t.js("menuFor !== null"))
    t.js("menuFor = null")


def music(t):
    t.js("view = 'library'")
    settle()
    row = t.tab_to_rows()
    ok("Tab comes to the songs", row and row.property("index") == 0)
    t.key(K.Key_Down)
    t.key(K.Key_Down)
    ok("the arrows choose as they go", t.js("selected") == 2 and t.at().property("index") == 2, t.js("selected"))
    t.key(K.Key_Return)
    ok("Return plays it", t.js("current") == 2, t.js("current"))
    t.click(t.rows()[0], dx=100)
    ok("a click chooses and doesn't play", t.js("selected") == 0 and t.js("current") == 2)
    t.key(K.Key_Down)
    ok("and the arrows go on from there, as before", t.js("selected") == 1)
    t.double(t.rows()[3], dx=100)
    ok("a double click plays", t.js("current") == 3, t.js("current"))
    t.w.contentItem().forceActiveFocus()
    ok("Tab stops at one song", t.stops() == 1)


def monitor(t):
    settle(1500)
    row = t.tab_to_rows()
    ok("Tab comes to the apps", row and row.property("rowKey").startswith("app:"), row)
    t.key(K.Key_Down)
    key = t.at().property("rowKey")
    settle(4500)
    ok("the list is made again every moment, and the keyboard stays on its row", t.at() and t.at().property("rowKey") == key, (key, t.at() and t.at().property("rowKey")))
    t.key(K.Key_Space)
    ok("Space chooses it", t.js("picked && 'app:' + picked.key") == key)
    t.key(K.Key_Menu)
    ok("the Menu key opens its menu, and the keyboard goes there", t.js("menuFor !== null") and t.at().property("pressRow") is True and t.at().property("rowKey") == "")
    t.key(K.Key_Escape)
    ok("Escape closes it, and the keyboard comes back to the row", t.js("menuFor === null") and t.at() and t.at().property("rowKey") == key, t.at() and t.at().property("rowKey"))
    many = t.js("sections[0].rows.filter(function (r) { return r.count > 1 }).map(function (r) { return r.key })")
    if many:
        def line():
            return next(r for r in t.rows() if r.property("rowKey") == "app:" + many[0])
        t.js(f"picked = null; unfold({many[0]!r}, false)")
        t.double(line(), dx=200)
        ok("a double click unfolds an app", t.js(f"open[{many[0]!r}] === true"))
        line().forceActiveFocus()
        t.key(K.Key_Left)
        ok("Left folds it", t.js(f"!open[{many[0]!r}]"))
        t.key(K.Key_Right)
        ok("and Right unfolds it", t.js(f"open[{many[0]!r}] === true"))
        t.key(K.Key_Down)
        ok("Down goes into its processes", t.at().property("rowKey").startswith("kid:"), t.at().property("rowKey"))
        t.click(line(), dx=14)
        ok("its arrow folds it, and chooses nothing", t.js(f"!open[{many[0]!r}]"))
    t.click(t.rows()[0], RIGHT, dx=200)
    ok("a right click chooses and opens the menu", t.js("menuFor !== null && picked !== null"))
    t.js("menuFor = null; view = 'procs'")
    settle(1500)
    ok("processes: Tab comes to the first", t.tab_to_rows() is not None)
    t.key(K.Key_Down)
    t.key(K.Key_Down)
    key = t.at().property("rowKey")
    settle(4500)
    ok("processes: the keyboard stays on its row as the numbers change", t.at() and t.at().property("rowKey") == key, (key, t.at() and t.at().property("rowKey")))
    t.key(K.Key_Return)
    ok("processes: Return chooses it", t.js("picked && 'proc:' + picked.pid") == key)
    row = t.rows()[1]
    key = row.property("rowKey")
    t.click(row, RIGHT, dx=100)
    ok("processes: a right click chooses and opens the menu", t.js("menuFor !== null && 'proc:' + picked.pid") == key)


def archives(t):
    import zipfile
    made = Path(os.environ["HOME"]) / "box.zip"
    with zipfile.ZipFile(made, "w") as z:
        for n in ("a/one.txt", "a/two.txt", "b.txt", "c.txt"):
            z.writestr(n, "words")
    t.js(f"Backend.open({str(made)!r})")
    settle(800)
    names = [r.property("modelData") for r in t.rows()]
    ok("what's inside is rows", len(names) == 3, len(names))
    t.click(t.rows()[1])
    ok("a click chooses", t.js("picked") == "b.txt", t.js("picked"))
    t.double(t.rows()[0])
    ok("a double click goes into a folder", len(t.rows()) == 2, len(t.rows()))
    t.js("Backend.enter('')")
    settle()
    row = t.tab_to_rows()
    ok("Tab comes to the first", row == t.rows()[0])
    t.key(K.Key_Down)
    ok("Down chooses the next", t.js("picked") == "b.txt")
    t.key(K.Key_Up)
    t.key(K.Key_Return)
    settle()
    ok("Return goes into a folder, and the keyboard to its first", len(t.rows()) == 2 and t.at() == t.rows()[0], (len(t.rows()), t.at()))


def easel(t):
    ok("opens", True)


def chooser(t):
    home = Path(os.environ["HOME"]) / "stuff"
    (home / "folder").mkdir(parents=True)
    (home / "folder" / "in.txt").write_text("x")
    for n in ("a.txt", "b.txt", "c.txt", "d.txt", "e.txt", "f.txt", "g.txt", "h.txt"):
        (home / n).write_text("x")
    c, got = t.chooser, []
    c.finished.connect(lambda code, res: got.append((code, sorted(u.rsplit("/", 1)[1] for u in (res["uris"].unpack() if "uris" in res else [])))))

    def ask(mode="open", **more):
        from gi.repository import GLib
        got.clear()
        c.ask(mode, "org.x", "Pick", {"multiple": GLib.Variant("b", True), "current_folder": GLib.Variant("ay", bytes(home) + b"\0"), **more})
        settle(400)
        t.w.requestActivate()
        settle(200)

    def row(n):
        return next((r for r in t.items(lambda i: i.property("modelData") is not None and i.property("on") is not None and str(i.property("name")).startswith(n + ",")) if r.isVisible()), None)

    def picked():
        return sorted(p.rsplit("/", 1)[1] for p in t.js("pickedPaths"))

    t.w.setWidth(880)                                       # (narrower than where the preview shows: it would move the pictures under a double click)
    for grid in (False, True):
        how = "pictures: " if grid else "list: "
        ask()
        c.setGrid(grid)
        settle(300)
        ok(how + "opens with nothing chosen and no ring", picked() == [] and t.at() is not None and t.at().property("modelData") is None, t.at())
        t.click(row("b.txt"))
        ok(how + "a click chooses one", picked() == ["b.txt"], picked())
        t.click(row("d.txt"), mods=CTRL)
        ok(how + "Ctrl adds one", picked() == ["b.txt", "d.txt"], picked())
        t.click(row("d.txt"), mods=CTRL)
        ok(how + "and takes it away", picked() == ["b.txt"], picked())
        t.click(row("b.txt"))
        t.click(row("e.txt"), mods=SHIFT)
        ok(how + "Shift chooses all between", picked() == ["b.txt", "c.txt", "d.txt", "e.txt"], picked())
        t.click(row("a.txt"))
        ok(how + "clicking shows no ring", t.at().property("modelData") is None)
        t.key(K.Key_Right if grid else K.Key_Down)
        ok(how + "the arrow goes on from the click, with the ring", picked() == ["b.txt"] and t.at() == row("b.txt"), picked())
        t.key(K.Key_Right if grid else K.Key_Down, SHIFT)
        t.key(K.Key_Right if grid else K.Key_Down, SHIFT)
        ok(how + "Shift and the arrow choose more each time", picked() == ["b.txt", "c.txt", "d.txt"], picked())
        t.key(K.Key_Space)
        ok(how + "Space chooses the one it's on", picked() == ["d.txt"], picked())
        t.key(K.Key_Home)
        ok(how + "Home goes to the first", picked() == ["folder"], picked())
        t.key(K.Key_Return)
        settle(300)
        ok(how + "Return goes into a folder", c.property("folder") == str(home / "folder"), c.property("folder"))
        t.key(K.Key_Down)
        ok(how + "where the arrows go on working", picked() == ["in.txt"], picked())
        t.key(K.Key_Backspace)
        settle(300)
        ok(how + "Backspace goes up", c.property("folder") == str(home), c.property("folder"))
        t.double(row("folder"))
        ok(how + "a double click goes into a folder", c.property("folder") == str(home / "folder"))
        c.up()
        settle(300)
        t.click(row("b.txt"))
        t.key(K.Key_Return)
        settle(300)
        ok(how + "Return answers with what's chosen", got == [(0, ["b.txt"])], got)
        ask()
        t.double(row("c.txt"))
        settle(200)
        ok(how + "a double click answers with a file", got == [(0, ["c.txt"])], got)
        ask()
        for _ in range(60):
            t.key(K.Key_Tab)
            if t.at() is not None and t.at().property("modelData") is not None and t.at().property("index") is not None and str(t.at().property("name")).startswith("folder,"):
                break
        ok(how + "Tab comes to the files", t.at() == row("folder"), t.at())
        t.key(K.Key_Tab)
        ok(how + "and goes on past them", t.at().property("name") is None or ", " not in str(t.at().property("name")), t.at() and t.at().property("name"))
        t.key(K.Key_Escape)
        settle(200)
        ok(how + "Escape cancels", got and got[0][0] == 1, got)
    ask()
    c.setGrid(False)
    settle(300)
    size = t.named("sort-size")
    t.click(size)
    ok("a heading sorts by a click", c.property("sort") == "size", c.property("sort"))
    t.named("sort-name").forceActiveFocus()
    t.key(K.Key_Space)
    ok("and by Space", c.property("sort") == "name", c.property("sort"))
    c.cancel()
    from gi.repository import GLib
    ask("save", current_name=GLib.Variant("s", "new.txt"))
    ok("saving starts in the name", t.at().property("cursorPosition") is not None)
    t.click(row("b.txt"))
    ok("a click on a file takes its name", t.js("nameBox.text") == "b.txt")
    t.double(row("b.txt"))
    settle(200)
    ok("a double click on one asks before replacing", t.js("ask") == "replace" and not got)
    t.js("ask = ''")
    t.click(row("a.txt"))
    t.key(K.Key_Return)
    ok("Return on one asks too", t.js("ask") == "replace" and not got)
    c.cancel()


def live(t):
    """The shell's live island, opened: its buttons, and what else is going on."""
    did, back = t.did, t.bus
    for what, want in (("Answer", ("call", "answer")), ("Decline", ("call", "decline")), ("On my way", ("call", "reply:On my way"))):
        b = t.named(what) or next((i for i in t.items(lambda i: i.property("hovered") is not None and t.js("wordsIn(this, 0)", i) == what)), None)
        ok(f"a call: there's {what}", b is not None)
        if b is None:
            continue
        for how in ("click", "Return", "Space"):
            did.clear()
            b.forceActiveFocus()
            t.click(b) if how == "click" else t.key(getattr(K, "Key_" + how))
            ok(f"a call: {how} on {what} does it, once", did == [want], did)
    row = next((i for i in t.items(lambda i: i.property("modelData") and i.property("k") == "playing")), None)
    ok("also happening: the song is there", row is not None)
    for _ in range(12):
        t.key(K.Key_Tab)
        if t.at() == row:
            break
    ok("Tab comes to it", t.at() == row)
    t.key(K.Key_Return)
    settle(500)
    ok("and Return opens the island on it", t.named("Pause") is not None)
    for what, act in (("Previous", "previous"), ("Pause", "playpause"), ("Next", "next")):
        for how in ("click", "Return"):
            did.clear()
            b = t.named(what)
            b.forceActiveFocus()
            t.click(b) if how == "click" else t.key(K.Key_Return)
            ok(f"a song: {how} on {what}", did == [("song", act)], did)
    call = next((i for i in t.items(lambda i: i.property("modelData") and i.property("k") == "call")), None)
    t.click(call)
    ok("a click on the call goes back to it", t.named("Answer") is not None)
    ok("(nothing else was asked of it)", back.opened == [])


CHECKS = {"live": live, "calendar": calendar, "books": books, "clock": clock, "contacts": contacts, "maps": maps, "podcasts": podcasts, "godot": godot, "music": music,
          "monitor": monitor, "archives": archives, "easel": easel, "chooser": chooser}


def run(engine_or_window, **more):
    try:
        w = engine_or_window.rootObjects()[0] if hasattr(engine_or_window, "rootObjects") else engine_or_window
        t = Window(w)
        for k, v in more.items():
            setattr(t, k, v)
        CHECKS[NAME](t)
    except Exception as err:                                # noqa: BLE001 (said as a failure)
        import traceback
        ok("ran through", False, repr(err) + traceback.format_exc()[-400:].replace("\n", " | "))
    print("finished", flush=True)
    os._exit(0)


if NAME == "chooser":
    import huginn_portal as hp
    import huginn_shell
    from PySide6.QtQml import QQmlApplicationEngine
    app = QGuiApplication([])
    _tokens, settings, theme = huginn_shell.make_theme(True, False, "", persist=False, app="files")
    ch = hp.Chooser()
    engine = QQmlApplicationEngine()
    for k, v in {"Theme": theme, "Settings": settings, "Chooser": ch}.items():
        engine.rootContext().setContextProperty(k, v)
    engine.load(QUrl.fromLocalFile(str(SRC / "apps/qml/FileChooser.qml")))
    QTimer.singleShot(300, lambda: run(engine, chooser=ch))
    app.exec()
elif NAME == "live":
    import huginn_shell
    from PySide6.QtCore import Property, QObject, Signal, Slot
    from PySide6.QtQuick import QQuickView
    app = QGuiApplication([])
    _tokens, settings, theme = huginn_shell.make_theme(True, False, "", persist=False, app="files")
    CALL = {"id": "call", "kind": "call", "title": "Freya", "sub": "Calling", "replies": ["On my way"], "app": "Phone",
            "actions": [{"id": "decline", "label": "Decline", "tone": "danger"}, {"id": "answer", "label": "Answer", "tone": "go"}]}
    SONG = {"id": "song", "kind": "playing", "title": "North", "sub": "The Band", "playing": True, "length": 200000, "position": 1000, "app": "Music"}

    class Live(QObject):
        changed = Signal()
        did, opened = [], []
        main = Property("QVariantMap", lambda self: CALL, notify=changed)
        others = Property("QVariantList", lambda self: [SONG], notify=changed)

        @Slot(str, str)
        def act(self, which, what):
            self.did.append((which, what))

        @Slot(str, result=str)
        def openApp(self, which):
            self.opened.append(which)
            return ""

        @Slot(str)
        def refresh(self, which):
            pass

        @Slot(str, float)
        def seek(self, which, to):
            pass

    view, bus = QQuickView(), Live()
    for k, v in {"Theme": theme, "Settings": settings, "Live": bus}.items():
        view.rootContext().setContextProperty(k, v)
    view.setSource(QUrl.fromLocalFile(str(SRC / "shell/qml/LivePanel.qml")))
    view.rootObject().setProperty("shown", True)
    view.show()
    QTimer.singleShot(900, lambda: run(view, did=bus.did, bus=bus))
    app.exec()
else:
    import huginn_app as ha

    class Engine(ha.QQmlApplicationEngine):
        def load(self, *a):
            super().load(*a)
            QTimer.singleShot(1500, lambda: run(self))
    ha.QQmlApplicationEngine = Engine
    sys.argv = ["huginn_app.py", NAME, "--demo"] + (["--page", PAGE] if PAGE else [])
    ha.main()
