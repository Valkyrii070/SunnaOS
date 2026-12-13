#!/usr/bin/env python3
"""Code, round eleven: big files. Drives the real window (offscreen) and checks that Code's copy of a file keeps step with
the editor's own document as it is typed in, undone, pasted into and reloaded (a fuzz of random edits with emoji and
no-break spaces too), that places are worked out right, that only the line numbers in view are drawn, that a long
file is coloured after it shows exactly as all at once, and how long things take at 20,000 lines.
Usage: code_round11_test.py <kit root>   (QT_QPA_PLATFORM=offscreen; not as root)"""
import os, random, statistics, sys, tempfile, time
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("not as root: this test writes, renames and removes files")
home = tempfile.mkdtemp(prefix="code11-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache", XDG_DATA_HOME=home + "/data",
                  QT_QPA_PLATFORM="offscreen", HUGINN_SHOT_DELAY="900000")
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
sys.path[:0] = [SRC + "/apps", SRC + "/shell"]
from PySide6.QtCore import Q_ARG, QEvent, QEventLoop, QMetaObject, Qt, QTimer, qInstallMessageHandler
from PySide6.QtGui import QGuiApplication, QKeyEvent, QTextCursor, QTextDocument
import huginn_app as ha
import huginn_code as hc

passed = failed = 0
said = []


def ok(what, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok  ", what)
    else:
        failed += 1
        print("FAIL", what, str(extra)[:600], flush=True)


def heard(kind, ctx, msg):
    if "qml" in msg.lower() and ("Error" in msg or "TypeError" in msg or "ReferenceError" in msg or "Unable to assign" in msg or "binding loop" in msg.lower()):
        said.append(msg)
qInstallMessageHandler(heard)


def spin(ms=100):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def wait(cond, secs=10.0):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if cond():
            return True
        spin(30)
    return cond()


def walk(item):
    yield item
    for k in item.childItems():
        yield from walk(k)


proj = Path(home) / "proj"
proj.mkdir()
(proj / "small.py").write_text("def area(w, h):\n    return w * h\n\n\nclass Shop:\n    def add(self, item):\n        self.items.append(item)\n\n\nprint(area(2, 3))\n")
(proj / "spaces.py").write_text("price\u00a0= 1  # a no-break space stays one\nname = 'café \U0001F600'\n")
(proj / "ten.py").write_text("".join(f"line_{n} = {n}\n" for n in range(10)))
(proj / "disk.txt").write_text("first\n")
(proj / "README.md").write_text("# Title\n\nSome *words*.\n")


def gen(n):
    out, i = [], 0
    while len(out) < n:
        out += [f"def handler_{i}(event, ctx=None):", f'    """Handle event number {i}."""', f"    total = sum(x * {i % 7 + 1} for x in range(event.count))",
                f"    if total > {i * 3}:", f"        return {{'id': {i}, 'total': total, 'name': \"handler_{i}\"}}", "    return None", ""]
        i += 1
    return "\n".join(out[:n]) + "\n"


(proj / "big.py").write_text(gen(20000))
(proj / "long.py").write_text(gen(12000))


def checks(engine):
    root = engine.rootObjects()[0]
    top = root.contentItem()
    be = engine.rootContext().contextProperty("Backend")
    keep = []                                                  # (Python's handles on the editors' documents live as long as these)

    def tab(name):
        return next(k for k, t in enumerate(be.tabs) if t["name"] == name)

    def editor():
        eds = [it for it in walk(top) if it.objectName() == "editor" and it.isVisible()]
        return eds[0] if eds else None

    def view_of(e):
        it = e
        while it is not None and it.property("mdShown") is None:
            it = it.parentItem()
        return it

    def doc_of(e):
        qd = e.property("textDocument")
        keep.append(qd)
        return qd.textDocument()

    def raw(e):
        return hc.Code._doc_text(doc_of(e))

    def open_(name):
        be.openFile(str(proj / name), True, -1, 0)
        spin(250)
        e = editor()
        root.requestActivate()
        e.forceActiveFocus()
        spin(50)
        return tab(name), e

    def key(k, text="", mods=Qt.KeyboardModifier.NoModifier):
        for t in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QGuiApplication.sendEvent(root, QKeyEvent(t, k, mods, text))
        QGuiApplication.processEvents()

    def typ(s):
        for ch in s:
            key(Qt.Key.Key_Return if ch == "\n" else getattr(Qt.Key, "Key_" + ch.upper(), Qt.Key.Key_Space) if ch.isalnum() else Qt.Key.Key_unknown, "\r" if ch == "\n" else ch)

    CTRL, SHIFT, ALT = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.AltModifier

    def call(item, name, *args):                               # (the editor's own methods, as QML calls them)
        QMetaObject.invokeMethod(item, name, Qt.ConnectionType.DirectConnection, *[Q_ARG(int, a) if isinstance(a, int) else Q_ARG(str, a) for a in args])

    # ---- keeping step as you type
    i, e = open_("small.py")
    ok("a file opens in the editor, and Code's copy and the editor's document are the same", raw(e) == be.textOf(i) and "def area" in raw(e))
    v0 = be._docs[i].version
    e.setProperty("cursorPosition", raw(e).index("):") + 2)
    key(Qt.Key.Key_End)
    key(Qt.Key.Key_Return, "\r")
    typ("x = (y")
    spin(50)
    t = be.textOf(i)
    ok("typing: Enter keeps the indentation, a bracket is closed for you, and Code's copy follows letter by letter",
       "def area(w, h):\n    x = (y)\n    return w * h" in t and t == raw(e), t[:80])
    ok("…each change counted once (the colouring that follows each key doesn't count)", be._docs[i].version - v0 == 7, be._docs[i].version - v0)
    key(Qt.Key.Key_Backspace)
    key(Qt.Key.Key_Backspace)
    ok("Backspace between a pair of brackets takes both", "    x = \n" in be.textOf(i) and be.textOf(i) == raw(e), be.textOf(i)[:60])
    for _ in range(3):
        key(Qt.Key.Key_Z, "", CTRL)
    ok("Undo: back, in step", be.textOf(i) == raw(e) and be.textOf(i) != t)
    key(Qt.Key.Key_Z, "", CTRL | SHIFT)
    ok("Redo: forward, in step", be.textOf(i) == raw(e))
    e.setProperty("cursorPosition", raw(e).index("self, item") + 7)
    key(Qt.Key.Key_D, "", CTRL)
    key(Qt.Key.Key_D, "", CTRL)
    typ("q")
    ok("several cursors typing at once: both places changed, in step", "add(self, q)" in be.textOf(i) and "self.qs.append" in be.textOf(i) and be.textOf(i) == raw(e), be.textOf(i)[40:200])
    key(Qt.Key.Key_Escape)
    e.setProperty("cursorPosition", raw(e).index("print("))
    key(Qt.Key.Key_Up, "", ALT)
    ok("a line moved (Alt+Up): in step", be.textOf(i) == raw(e) and "print(area(2, 3))\n\n" in be.textOf(i))
    key(Qt.Key.Key_Slash, "/", CTRL)
    ok("a line commented (Ctrl+/): in step", "# print(area(2, 3))" in be.textOf(i) and be.textOf(i) == raw(e))
    e.setProperty("cursorPosition", 0)
    call(e, "insert", 0, "# pasted\n" * 4000)
    ok("a big paste (36,000 characters): in step", be.textOf(i) == raw(e) and be.textOf(i).count("# pasted") == 4000)
    call(e, "selectAll")
    key(Qt.Key.Key_Delete)
    ok("everything selected and deleted: in step (empty)", be.textOf(i) == raw(e) == "")
    key(Qt.Key.Key_Z, "", CTRL)
    ok("…and Undo brings it back", be.textOf(i) == raw(e) and "# pasted" in be.textOf(i))

    # ---- a fuzz of random edits, Undo and Redo, emoji and no-break spaces among them
    doc = doc_of(e)
    random.seed(11)
    bits = ["x", "\n", "\n\n    ", "\U0001F600", "\u00a0", "\t", "é", "a\U0001F600b", "", "def f():\n    pass\n", "'''", "\U0001F680x"]
    bad, last = [], be._docs[i].version
    for step in range(400):
        n = doc.characterCount() - 1
        r = random.random()
        if r < 0.12:
            doc.undo()
        elif r < 0.2:
            doc.redo()
        else:
            c = QTextCursor(doc)
            at = random.randint(0, n)
            c.setPosition(at)
            c.setPosition(min(n, at + random.choice([0, 0, 1, 2, 7, 60])), QTextCursor.MoveMode.KeepAnchor)
            c.insertText(random.choice(bits))
        if be.textOf(i) != raw(e):
            bad.append(step)
        if be._docs[i].version < last:
            bad.append(("version went back", step))
        last = be._docs[i].version
    ok("400 random edits, Undo and Redo (emoji, no-break spaces, tabs, line breaks): Code's copy never out of step", not bad, bad[:5])
    d = be._docs[i]
    ok("…and whether there's unsaved work is right", d.dirty == (d.text != d.saved))

    # ---- places, asked of the document (as the editor counts: an emoji is two)
    text = raw(e)
    lines = text.split("\n")
    starts, at16 = [], 0
    for ln in lines:
        starts.append(at16)
        at16 += len(ln.encode("utf-16-le")) // 2 + 1
    total16 = at16 - 1
    wrong = []
    for _ in range(300):
        p = random.randint(0, total16)
        ln = max(k for k in range(len(starts)) if starts[k] <= p)
        if be.lineColOf(i, p) != [ln, p - starts[ln]]:
            wrong.append(("lineCol", p))
        end = starts[ln] + len(lines[ln].encode("utf-16-le")) // 2
        if be.lineSpan(i, p) != [starts[ln], end]:
            wrong.append(("span", p))
        col = random.randint(0, 6)
        if be.posOf(i, ln, col) != min(total16, starts[ln] + col):
            wrong.append(("pos", ln, col))
    ok("a place's line and column, a line's start and end, a line and column's place: all right (300 tries)", not wrong, wrong[:5])

    # ---- a no-break space is kept (Code once turned them into spaces at the first key)
    i, e = open_("spaces.py")
    key(Qt.Key.Key_End, "", CTRL)
    typ("z")
    be.save(i, False)
    data = (proj / "spaces.py").read_bytes().decode("utf-8")
    ok("a no-break space and an emoji are saved as they were, with what was typed", "price\u00a0= 1" in data and "\U0001F600" in data and data.rstrip("\n").endswith("z"), repr(data[-30:]))

    # ---- breakpoints move with their lines
    i, e = open_("ten.py")
    be.toggleBreakpoint(i, 5)
    e.setProperty("cursorPosition", be.posOf(i, 1, 0))
    key(Qt.Key.Key_End)
    key(Qt.Key.Key_Return, "\r")
    ok("a line added above a breakpoint moves it down", be.breakpointsOf(i) == [6], be.breakpointsOf(i))
    e.setProperty("cursorPosition", be.posOf(i, 6, 0))
    key(Qt.Key.Key_End)
    key(Qt.Key.Key_Return, "\r")
    ok("…a line added under it leaves it where it is", be.breakpointsOf(i) == [6], be.breakpointsOf(i))
    e.setProperty("cursorPosition", be.posOf(i, 3, 0))
    key(Qt.Key.Key_Backspace)
    ok("…two lines above it joined: up one", be.breakpointsOf(i) == [5] and be.textOf(i) == raw(e), be.breakpointsOf(i))

    # ---- a file changed on disk, with nothing typed in it here
    i, e = open_("disk.txt")
    (proj / "disk.txt").write_text("second\nversion\n")
    ok("a file changed by something else is taken again, and nothing counts as typed", wait(lambda: raw(e) == "second\nversion\n") and be.textOf(i) == raw(e) and not be._docs[i].dirty,
       (raw(e), be.textOf(i), be._docs[i].dirty, be._watch.files()))
    e.setProperty("cursorPosition", 0)
    typ("x")
    ok("…typing in it after: in step", be.textOf(i) == raw(e) == "xsecond\nversion\n")

    # ---- Markdown as it reads: its text is taken only while it's shown
    i, e = open_("README.md")
    v = view_of(e)
    ok("Markdown's preview, hidden: it holds no copy of the text", v.property("mdCopy") == "")
    root.setProperty("mdPreview", True)
    spin(100)
    ok("…shown: it reads the text", v.property("mdCopy") == raw(e), (v.property("mdShown"), v.property("mdCopy"), raw(e)))
    typ("Z")
    ok("…and again a moment after typing", wait(lambda: v.property("mdCopy") == raw(e), 3))
    root.setProperty("mdPreview", False)

    # ---- a long file: shown at once, coloured a slice at a time after (the same colours)
    t0 = time.perf_counter()
    i, e = open_("long.py")
    shown_after = time.perf_counter() - t0
    st = be._docs[i].styler
    ok("a long file (12,000 lines) is shown with its colouring still to come", st.lazy and raw(e) == be.textOf(i), (st.lazy, st.frontier, shown_after))   # (on a busy machine the slices may all be done by now)
    ok("…and it's all coloured soon after", wait(lambda: st.frontier is None, 60))
    ref = QTextDocument()
    ref.documentLayout()
    ref_styler = hc.CodeStyler(ref, "Python", {k: f.foreground().color().name() for k, f in st.fmt.items()}, grammar=st.tm)   # (the same grammar, if it has one)
    ref.setPlainText(raw(e))
    spin(50)
    wait(lambda s=ref_styler: s.frontier is None, 60)                 # (a grammar hands a long run of lines to the pass too)

    def fmts(block):
        return [(r.start, r.length, r.format.foreground().color().name(), r.format.fontWeight(), r.format.fontItalic()) for r in block.layout().formats()], block.userState()
    a, b, diff = doc_of(e).firstBlock(), ref.firstBlock(), 0
    while a.isValid() and b.isValid():
        diff += fmts(a) != fmts(b)
        a, b = a.next(), b.next()
    ok("…exactly as coloured all at once (every one of 12,000 lines)", diff == 0, diff)
    del ref_styler

    # ---- only the line numbers in view are drawn
    gutter = next(it for it in walk(top) if it.objectName() == "gutter" and it.isVisible())
    nums = gutter.property("text").split("\n")
    ok("the line numbers drawn are those in view, not 12,000", 20 < len(nums) < 200 and nums[0] == "1", (len(nums), nums[:3]))
    key(Qt.Key.Key_End, "", CTRL)
    spin(150)
    nums = gutter.property("text").split("\n")
    ok("…at the end, the last of them is the last line", nums[-1] == str(12001) and len(nums) < 200, nums[-3:])
    be.foldAt(i, 7)                                           # (handler_1's body, lines 8 to 12)
    spin(100)
    e.setProperty("cursorPosition", 0)
    spin(150)
    nums = gutter.property("text").split("\n")
    ok("…and a fold's hidden lines are left out of them", "8" in nums and "9" not in nums and "13" not in nums and "14" in nums, nums[:16])
    be.unfoldAll(i)

    # ---- how long things take on 20,000 lines (the last version: a minute to open, 0.6 s a key)
    t0 = time.perf_counter()
    i, e = open_("big.py")
    opened = time.perf_counter() - t0
    e.setProperty("cursorPosition", raw(e).index("handler_1500("))
    spin(300)
    keys, moves = [], []
    for _ in range(12):
        a = time.perf_counter()
        key(Qt.Key.Key_X, "x")
        keys.append(time.perf_counter() - a)
        spin(40)
    for _ in range(12):
        a = time.perf_counter()
        key(Qt.Key.Key_Down)
        moves.append(time.perf_counter() - a)
        spin(20)
    print(f"     20,000 lines: open {opened:.2f} s, a key {statistics.median(keys) * 1000:.0f} ms, the cursor down a line {statistics.median(moves) * 1000:.1f} ms")
    ok("20,000 lines open in under 6 s (it was a minute)", opened < 6, opened)
    ok("…a key takes under 60 ms (it was 580)", statistics.median(keys) < 0.06, keys)
    ok("…moving the cursor under 15 ms (it was 90)", statistics.median(moves) < 0.015, moves)
    ok("…and every letter is in Code's copy", be.textOf(i) == raw(e) and be.textOf(i).count("xxxxxxxxxxxx") == 1)

    # ---- worked out beside the window for a long file: the outline (breadcrumbs, sticky lines) and the folds
    d = be._docs[i]
    heard_far = []
    be.farDone.connect(lambda k: heard_far.append(k))
    line = be.lineColOf(i, e.property("cursorPosition"))[0]
    def owner(n):                                              # the function line n is in, read off the text
        ls = be.textOf(i).split("\n")
        while not ls[n].startswith("def "):
            n -= 1
        return ls[n][4:ls[n].index("(")]
    want = owner(line)
    wait(lambda: bool(be.crumbsAt(i, line)), 10)
    ok("breadcrumbs in a long file (past its 500th function): the one the cursor is in", [c["name"] for c in be.crumbsAt(i, line)][-1:] == [want], (want, be.crumbsAt(i, line)))
    e.setProperty("cursorPosition", 0)
    typ("\n\n\n")
    stale = be.crumbsAt(i, line + 3)
    ok("…straight after typing, the last outline serves (nothing is worked out while keys come)", stale is not None)
    ok("…then, a moment after, it's worked out again beside the window and the window is told",
       wait(lambda: heard_far and [c["name"] for c in be.crumbsAt(i, line + 3)][-1:] == [want], 10), (heard_far[:3], be.crumbsAt(i, line + 3)))
    ok("folds of a long file come the same way", wait(lambda: d.far_folds[0] == d.version and len(be.foldRanges(i)) > 1000, 10))
    a = time.perf_counter()
    ln = be.textOf(i).split("\n").index("def handler_1(event, ctx=None):")
    got = be._word_completions(d, ln, 8)                       # ("def hand" typed so far)
    took = time.perf_counter() - a
    ok("word suggestions in a long file come from the lines near the cursor, quickly", any(w["label"].startswith("handler_") for w in got) and took < 0.5, took)

    # ---- the minimap of a long file shows all of it (a line in every so many)
    img = hc.MinimapProvider(be).requestImage(f"{i}/0", None, None)
    ok("the minimap of 20,000 lines covers the whole file in at most 3,000 rows (a line in every 7)", img.height() == 2 * len(range(0, d.text.count("\n") + 1, 7)), img.height())

    # ---- a big Python file's syntax checked in another process
    other = hc.Code()                                          # (no language helper here: this tab's would answer instead)
    other._client_for = lambda *a, **k: None
    other._servers = {}
    far = hc.Doc(str(proj / "far.py"))
    far.lang, far.text = "Python", "x = 1\n" * 40000 + "def broken(:\n"
    other._docs.append(far)
    other._lint_far(far)
    ok("a big Python file is checked by another Python: its mistake found, on its line", wait(lambda: bool(far.problems) and far.problems[0]["line"] == 40000, 30), far.problems[:1])
    far.text += "\n"
    far.version += 1
    other._lint_far(far)
    far.text, far.version = "x = 1\n" * 40000, far.version + 1
    other._lint_far(far)
    ok("…an answer for a text since changed is dropped, and the fixed text is clean", wait(lambda: not far.problems and far.lint_proc is None, 30), far.problems[:1])

    ok("no QML complaints", not said, said[:5])
    QGuiApplication.instance().quit()


def run(engine):
    global failed
    try:
        checks(engine)
    except Exception:                                          # (a check that breaks ends the run, not hangs it)
        import traceback
        traceback.print_exc()
        failed += 1
        QGuiApplication.instance().quit()


class Engine(ha.QQmlApplicationEngine):
    def load(self, *a):
        super().load(*a)
        QTimer.singleShot(900, lambda: run(self))


ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", "code", str(proj), "--shot", os.path.join(home, "shot.png")]
try:
    ha.main()
except SystemExit:
    pass
print(f"{passed} passed, {failed} failed")
sys.exit(1 if failed or passed < 30 else 0)
