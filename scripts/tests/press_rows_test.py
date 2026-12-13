#!/usr/bin/env python3
"""Lists that could only be used with a mouse, used with one and then without: days, books, alarms, places, episodes,
songs, files in an archive, Godot projects, and the window's own three buttons.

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
APPS = ["calendar", "books", "clock:alarms", "contacts", "maps", "podcasts", "godot", "music", "archives", "easel"]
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
from PySide6.QtCore import QEventLoop, QPointF, Qt, QTimer  # noqa: E402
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


CHECKS = {"calendar": calendar, "books": books, "clock": clock, "contacts": contacts, "maps": maps, "podcasts": podcasts, "godot": godot, "music": music,
          "archives": archives, "easel": easel}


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


import huginn_app as ha

class Engine(ha.QQmlApplicationEngine):
    def load(self, *a):
        super().load(*a)
        QTimer.singleShot(1500, lambda: run(self))
ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", NAME, "--demo"] + (["--page", PAGE] if PAGE else [])
ha.main()
