#!/usr/bin/env python3
"""How Code feels on a long file, in the real window (offscreen): opening it, typing, moving the cursor, Enter, Undo,
and how long until all of it is coloured. Usage: code_big_check.py <kit root> [lines, default 20000]   (not as root)
Prints timings; checks nothing (code_round11_test.py does)."""
import os, statistics, sys, tempfile, time

if os.geteuid() == 0:
    sys.exit("not as root")
home = tempfile.mkdtemp(prefix="codebig-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/c", XDG_DATA_HOME=home + "/d", XDG_CACHE_HOME=home + "/k",
                  QT_QPA_PLATFORM="offscreen", HUGINN_SHOT_DELAY="900000")
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
LINES = int(sys.argv[2]) if len(sys.argv) > 2 else 20000
sys.path[:0] = [SRC + "/apps", SRC + "/shell"]
from PySide6.QtCore import QElapsedTimer, QEvent, QEventLoop, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QKeyEvent
import huginn_app as ha


def gen(n):
    out, i = [], 0
    while len(out) < n:
        out += [f"def handler_{i}(event, ctx=None):", f'    """Handle event number {i}."""', f"    total = sum(x * {i % 7 + 1} for x in range(event.count))",
                f"    if total > {i * 3}:", f"        return {{'id': {i}, 'total': total, 'name': \"handler_{i}\"}}", "    return None", ""]
        i += 1
    return "\n".join(out[:n]) + "\n"


FILE = os.path.join(home, "long.py")
with open(FILE, "w") as f:
    f.write(gen(LINES))


def spin(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


class Stall:
    """The longest the window went without answering, while watched (a 2 ms tick)."""
    def __init__(self):
        self.t, self.clock = QTimer(), QElapsedTimer()
        self.t.setInterval(2)
        self.t.timeout.connect(self.tick)

    def start(self):
        self.worst, self.last = 0, 0
        self.clock.start()
        self.t.start()

    def tick(self):
        now = self.clock.elapsed()
        self.worst, self.last = max(self.worst, now - self.last), now

    def stop(self):
        self.tick()
        self.t.stop()
        return self.worst


def walk(item):
    yield item
    for k in item.childItems():
        yield from walk(k)


def go(engine):
    root = engine.rootObjects()[0]
    be = engine.rootContext().contextProperty("Backend")

    def key(k, text="", mods=Qt.KeyboardModifier.NoModifier):
        for t in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QGuiApplication.sendEvent(root, QKeyEvent(t, k, mods, text))

    def timed(k, text="", mods=Qt.KeyboardModifier.NoModifier, n=10, gap=50):
        out = []
        for _ in range(n):
            a = time.perf_counter()
            key(k, text, mods)
            QGuiApplication.processEvents()
            out.append((time.perf_counter() - a) * 1000)
            spin(gap)
        return statistics.median(out), max(out)

    st = Stall()
    a = time.perf_counter()
    be.openFile(FILE, True, -1, 0)
    shown = time.perf_counter() - a
    styler = be._docs[0].styler
    st.start()
    while getattr(styler, "frontier", None) is not None:
        spin(50)
    coloured, worst = time.perf_counter() - a, st.stop()
    edit = next(it for it in walk(root.contentItem()) if it.objectName() == "editor" and it.isVisible())
    root.requestActivate()
    edit.forceActiveFocus()
    edit.setProperty("cursorPosition", be.posOf(0, LINES // 2, 0))
    spin(1500)
    print(f"{LINES} lines ({os.path.getsize(FILE) / 1e6:.1f} MB), on {os.cpu_count()} cores")
    print(f"  opening it: shown after {shown * 1000:.0f} ms; all coloured after {coloured * 1000:.0f} ms (the window answering within {worst} ms meanwhile)")
    print("  a letter typed in the middle: %.0f ms (slowest %.0f)" % timed(Qt.Key.Key_X, "x"))
    st.start()
    spin(2000)
    print(f"  …the work after typing stops: the window answers within {st.stop()} ms")
    print("  the cursor down a line: %.1f ms (slowest %.1f)" % timed(Qt.Key.Key_Down))
    print("  Enter: %.0f ms (slowest %.0f)" % timed(Qt.Key.Key_Return, "\r", n=5, gap=100))
    print("  Undo: %.0f ms (slowest %.0f)" % timed(Qt.Key.Key_Z, "", Qt.KeyboardModifier.ControlModifier, n=5, gap=100))
    a = time.perf_counter()
    key(Qt.Key.Key_End, "", Qt.KeyboardModifier.ControlModifier)
    QGuiApplication.processEvents()
    print(f"  to the end (Ctrl+End): {(time.perf_counter() - a) * 1000:.0f} ms")
    QGuiApplication.instance().quit()


class Engine(ha.QQmlApplicationEngine):
    def load(self, *a):
        super().load(*a)
        QTimer.singleShot(400, lambda: go(self))


ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", "code", "--shot", os.path.join(home, "shot.png")]
try:
    ha.main()
except SystemExit:
    pass
