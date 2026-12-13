#!/usr/bin/env python3
"""Forge, round 23 (speed in big files and a busy terminal): a file with a line of tens of thousands of characters
(a minified .json or .js) opens at once, its long lines cut and read-only, with Format It (JSON) and Open It Whole;
the cut text never reaches the file; such a line isn't coloured (as VS Code); the tab list is worked out once per
change; the editor's width grows in steps, not a letter at a time (each change of width lays out every line again);
the terminal's lines go to QML a row at a time; and ligatures are off unless asked for.
Usage: code_speed_test.py <kit root>   (QT_QPA_PLATFORM=offscreen; not as root)"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
WINDOW = "--window" in sys.argv
if os.geteuid() == 0:
    sys.exit("not as root: this test writes and removes files")
home = os.environ.get("CODESPEED_HOME") or tempfile.mkdtemp(prefix="codespeed-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/data", XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache",
                  QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"))
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
from PySide6.QtCore import QEventLoop, QObject, QTimer, Signal  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
app = None if WINDOW else QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
import huginn_code as hc  # noqa: E402

passed = failed = 0


def ok(what, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok  ", what)
    else:
        failed += 1
        print("FAIL", what, str(extra)[:700], flush=True)


def spin(ms=50):
    lp = QEventLoop()
    QTimer.singleShot(ms, lp.quit)
    lp.exec()


def wait(cond, secs=15.0):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if cond():
            return True
        spin(40)
    return bool(cond())


DATA = {"items": [{"id": n, "name": f"item {n}", "tags": ["a", "b"]} for n in range(3000)]}
ONE_LINE = json.dumps(DATA)                                    # about 130,000 characters on one line
COLOURS = {"key": "#C792EA", "comment": "#6B7385", "string": "#A5D6A7", "number": "#F78C6C", "type": "#7FDBCA", "func": "#82AAFF",
           "deco": "#FF8FA3", "head": "#7C8CFF", "param": "#F2C38F", "prop": "#B2CCD6", "ns": "#FFCB6B", "enumm": "#F78C6C",
           "plain": "#D4D4D4", "br0": "#FFD700", "br1": "#DA70D6", "br2": "#179FFF"}

if not WINDOW:
    proj = Path(home) / "proj"
    (proj / "tabbed").mkdir(parents=True)
    (proj / "data.json").write_text(ONE_LINE)
    (proj / "tabbed" / "data.json").write_text(ONE_LINE)
    (proj / "tabbed" / ".editorconfig").write_text("root = true\n\n[*.json]\nindent_style = tab\n")
    broken = "[" + "1, " * 9000 + "oops]"                      # one long line that isn't JSON
    (proj / "broken.json").write_text(broken)
    (proj / "mixed.txt").write_text("short\n" + "x" * 30000 + "\nafter\n")

    # ============================================================================ cutting long lines
    print("== long lines")
    ok("a text with no long line is shown as it is", hc.cut_long("a\nb\n") == "a\nb\n")
    exact = "y" * hc.LONG_LINE
    ok("a line of exactly the limit isn't cut", hc.cut_long(exact) == exact)
    cut = hc.cut_long("short\n" + "x" * 30000 + "\nafter\n")
    rows = cut.split("\n")
    ok("a longer line is cut at 4,000 characters, saying how many more there are",
       rows[1] == "x" * hc.SHOWN_OF_LONG + "  … 26,000 more characters on this line", rows[1][-60:])
    ok("…and the lines stay where they were (the same count, the others untouched)", len(rows) == 4 and rows[0] == "short" and rows[2] == "after")

    be = hc.Code()
    be.openFile(str(proj / "data.json"), True, -1, 0)
    i = next(n for n, d in enumerate(be._docs) if d.path.endswith("proj/data.json"))
    d = be._docs[i]
    tab = be.property("tabs")[i]
    ok("a one-line JSON file of 130,000 characters opens cut and read-only", tab["cut"] is True and tab["readOnly"] is True, tab)
    ok("…saying how long its longest line is", tab["longest"] == len(ONE_LINE), tab["longest"])
    shown = be.textOf(i)
    ok("…the editor is given 4,000 characters of it, not all", len(shown) < 4100 and shown.endswith("more characters on this line"), len(shown))
    ok("…while the file's own text is whole and unchanged", d.text == ONE_LINE and not d.dirty)
    be.multiEdit(i, [[0, 1, "X"]])
    ok("an edit at the editor's offsets is refused while cut (they'd land in the wrong place)", d.text == ONE_LINE and not d.dirty)
    from PySide6.QtGui import QTextCursor, QTextDocument  # noqa: E402
    q = QTextDocument()
    q.setPlainText(shown)
    d.qdoc, d.unsynced = q, False
    QTextCursor(q).insertText("Z")
    be._doc_changed(d, 0, 0, 1)
    ok("nothing in the editor's cut text is taken as typing", d.text == ONE_LINE and not d.dirty)
    d.qdoc = None

    # the tab list: worked out once for many reads, again after a change
    calls = []
    real_tab = be._tab
    be._tab = lambda doc: calls.append(doc) or real_tab(doc)
    be._changed()
    for _ in range(25):
        be.property("tabs")
    ok("the tab list is worked out once for 25 reads, not 25 times", len(calls) == len(be._docs), len(calls))
    be._changed()
    be.property("tabs")
    ok("…and again after something changes", len(calls) == 2 * len(be._docs), len(calls))
    be._tab = real_tab

    be.showWhole(i)
    ok("Open It Whole: the editor is given all of it, and it can be edited",
       be.textOf(i) == ONE_LINE and be.property("tabs")[i]["readOnly"] is False and be.property("tabs")[i]["cut"] is False)
    ok("…and it's still the file as it was (nothing to save)", not d.dirty)

    be.openFile(str(proj / "tabbed" / "data.json"), True, -1, 0)
    j = next(n for n, d in enumerate(be._docs) if d.path.endswith("tabbed/data.json"))
    v0 = be._docs[j].version
    why = be.formatLong(j)
    ok("Format It lays a one-line JSON out a value to a line", why == "" and be._docs[j].text.count("\n") > 3000, why)
    ok("…with the project's own indentation (.editorconfig: tabs)", be._docs[j].text.startswith('{\n\t"items": [\n\t\t{'), be._docs[j].text[:40])
    ok("…as a change not yet saved, no longer cut or read-only",
       be._docs[j].dirty and be._docs[j].version > v0 and be.property("tabs")[j]["readOnly"] is False, be.property("tabs")[j])
    ok("…and it's the same data", json.loads(be._docs[j].text) == DATA)
    be.openFile(str(proj / "data.json"), True, -1, 0)
    be.formatLong(i)
    ok("…two spaces where the project says nothing", be._docs[i].text.startswith('{\n  "items": [\n    {'), be._docs[i].text[:40])

    be.openFile(str(proj / "broken.json"), True, -1, 0)
    k = next(n for n, d in enumerate(be._docs) if d.path.endswith("broken.json"))
    why = be.formatLong(k)
    ok("a long line that isn't JSON: Format It says why it can't, and changes nothing",
       "isn't JSON" in why and be._docs[k].text == broken and be.property("tabs")[k]["cut"] is True, why)

    be.openFile(str(proj / "mixed.txt"), True, -1, 0)
    m = next(n for n, d in enumerate(be._docs) if d.path.endswith("mixed.txt"))
    ok("any kind of file with such a line is cut too (a line of a text file)", be.property("tabs")[m]["cut"] is True
       and be.textOf(m).split("\n")[2] == "after")

    # ============================================================================ colouring
    print("== colouring")
    st = hc.CodeStyler(None, "JSON", COLOURS)
    spans, state = st.scan('{"a": 1, "b": [true, null]}' * 1000, -1)
    ok("a line over 20,000 characters isn't coloured (VS Code's rule)", spans == [] and state == -1, len(spans))
    spans, _ = st.scan('{"a": 1, "b": [true, null]}' * 500, -1)
    ok("…one of 13,500 still is (as far as 10,000 characters)", len(spans) > 100 and max(a + n for a, n, _k in spans) <= hc.CodeStyler.LONG, len(spans))

    # ============================================================================ ligatures
    print("== ligatures")
    ok("ligatures are off by default (shaping a long file with them is twice as slow)", be.property("options")["ligatures"] is False)
    be.setSetting("editor.fontLigatures", True)
    ok("…and on when editor.fontLigatures is", be.property("options")["ligatures"] is True)
    be.setSetting("editor.fontLigatures", False)
    qml = (KIT / "apps" / "qml" / "Code.qml").read_text()
    ok("the editor's font follows it", 'font.features: win.fontFeatures' in qml and '"calt": 0, "liga": 0' in qml)

    # ============================================================================ the terminal's rows
    print("== the terminal")
    import huginn_app as ha
    model = ha.ShellRows()
    seen = []
    model.modelReset.connect(lambda: seen.append("reset"))
    model.rowsRemoved.connect(lambda p, a, b: seen.append(("gone", a, b)))
    model.rowsInserted.connect(lambda p, a, b: seen.append(("in", a, b)))
    model.dataChanged.connect(lambda a, b, r=None: seen.append(("redrawn", a.row(), b.row())))
    rows = [f"line {n}" for n in range(10)]
    model.update(rows)
    seen.clear()
    new = rows[3:] + ["line 10", "line 11", "line 12"]
    model.update(new, dropped=3, added_at=10, added=3)
    ok("lines gone off the top and come in at the end: removed and inserted, nothing else redrawn",
       seen == [("gone", 0, 2), ("in", 7, 9)] and model.rowCount() == 10, seen)
    ok("…the model holds the new lines", [model.data(model.index(n), ha.ShellRows.LINE) for n in range(10)] == new)
    seen.clear()
    again = list(new)
    again[9] = "line 12 and more"
    model.update(again)
    ok("one line redrawn: that row alone is said to have changed", seen == [("redrawn", 9, 9)], seen)
    seen.clear()
    twelve = again + ["line 13", "line 14"]
    model.update(twelve, dropped=1, added_at=10, added=5)            # (10 - 1 + 5 isn't 12: start again)
    ok("figures that don't add up start the list again, not a wrong one", seen == ["reset"] and model.rowCount() == 12, seen)
    seen.clear()
    model.update(list(twelve))
    ok("…the same lines told again: nothing redrawn", seen == [], seen)
    ok("QML reads each row as `line`", model.roleNames() == {ha.ShellRows.LINE: b"line"})

    class Look(QObject):
        changed = Signal()
        dark = True
    look = Look()
    sh = ha.Shell(look, run=["sh -c 'seq 1 20000; echo done-$((6*7))'"])
    if sh.rows is None:                                  # the Terminal's screen is pyte's (python3-pyte, in the image)
        print("skip a terminal taking in 20,000 lines: pyte isn't installed here")
    else:
        resets = []
        sh.rows.modelReset.connect(lambda: resets.append(1))
        t0 = time.monotonic()
        gone = []
        sh.closed.connect(lambda: gone.append(1))
        wait(lambda: gone, 60)
        spin(300)
        took = time.monotonic() - t0
        shown = [sh.rows.data(sh.rows.index(n), ha.ShellRows.LINE) for n in range(sh.rows.rowCount())]
        ok("20,000 lines printed in a terminal are taken in a few seconds", gone and took < 20, f"{took:.1f} s")
        ok("…the list holds what's kept (3,000 lines of history and the screen), ending with the last",
           sh.rows.rowCount() <= 3000 + 30 and any("done-42" in r for r in shown[-30:]), (sh.rows.rowCount(), shown[-3:]))
        ok("…and it was told a few rows at a time, not started again for each", len(resets) <= 2, len(resets))
        ok("the list and Terminal's own lines agree", shown == sh.property("lines"))
    qml_t = (KIT / "apps" / "qml" / "Terminal.qml").read_text()
    ok("Terminal and Forge's terminal draw from the model", "model: Backend.rows" in qml_t and "termBox.sh.rows" in qml)

# ================================================================================ the window
if WINDOW:
    import huginn_app as ha
    from PySide6.QtCore import QEvent, QMetaObject, Qt  # noqa: E402
    from PySide6.QtGui import QKeyEvent  # noqa: E402
    wproj = Path(home) / "win"
    wproj.mkdir(exist_ok=True)
    (wproj / "one.json").write_text(ONE_LINE)
    (wproj / "two.json").write_text(ONE_LINE)
    LONG_PY = "".join(f"value_{n} = compute({n})  # {'step ' * 60}end\n" for n in range(3000))   # lines wider than the window
    (wproj / "long.py").write_text(LONG_PY)

    def walk(item):
        yield item
        for k in item.childItems():
            yield from walk(k)

    def checks(engine):
        root = engine.rootObjects()[0]
        be = engine.rootContext().contextProperty("Backend")

        def find(name):
            return next((it for it in walk(root.contentItem()) if it.objectName() == name and it.isVisible()), None)

        def key(k, text=""):
            for t in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
                QGuiApplication.sendEvent(root, QKeyEvent(t, k, Qt.KeyboardModifier.NoModifier, text))
            spin(60)

        t0 = time.monotonic()
        be.openFile(str(wproj / "one.json"), True, -1, 0)
        wait(lambda: find("editor") is not None and (find("editor").property("length") or 0) > 1000, 20)
        took = time.monotonic() - t0
        ed = find("editor")
        ok("window: a one-line JSON of 130,000 characters opens at once", took < 3, f"{took:.1f} s")
        ok("window: …read-only, its line shown cut", ed.property("readOnly") is True and ed.property("length") < 4100, ed.property("length"))
        ok("window: …with a notice, Format It and Open It Whole", find("cutBar") is not None and find("cutFormat") is not None and find("cutWhole") is not None)
        QMetaObject.invokeMethod(find("cutWhole"), "clicked")
        wait(lambda: (find("editor").property("length") or 0) > 100000, 20)
        ed = find("editor")
        ok("window: Open It Whole shows all of it, editable, and the notice goes",
           ed.property("length") == len(ONE_LINE) and ed.property("readOnly") is False and find("cutBar") is None, ed.property("length"))

        be.openFile(str(wproj / "two.json"), True, -1, 0)
        wait(lambda: find("cutFormat") is not None, 20)
        QMetaObject.invokeMethod(find("cutFormat"), "clicked")
        wait(lambda: (find("editor").property("lineCount") or 0) > 1000, 30)
        ed = find("editor")
        k = next(n for n, d in enumerate(be._docs) if d.path.endswith("two.json"))
        ok("window: Format It lays it out in the editor, as an unsaved change",
           ed.property("lineCount") > 1000 and ed.property("readOnly") is False and be._docs[k].dirty, ed.property("lineCount"))

        be.openFile(str(wproj / "long.py"), True, -1, 0)
        wait(lambda: (find("editor").property("lineCount") or 0) >= 3000, 20)
        spin(400)
        ed = find("editor")
        root.requestActivate()
        ed.forceActiveFocus()
        doc = next(d for d in be._docs if d.path.endswith("long.py"))
        ed.setProperty("cursorPosition", len(LONG_PY) - 1)                   # the end of the last (longest) line
        spin(100)
        w0, c0 = ed.property("width"), ed.property("contentWidth")
        for ch in "abc":
            key(Qt.Key.Key_A, ch)
        spin(100)
        ok("window: typing at the end of the longest line leaves the editor's width as it was (no laying out again)",
           ed.property("width") == w0 and ed.property("contentWidth") > c0, (w0, ed.property("width"), c0, ed.property("contentWidth")))
        ok("window: …the width has room to spare", ed.property("wideAs") >= ed.property("contentWidth") + 20, (ed.property("wideAs"), ed.property("contentWidth")))
        ok("window: …the editor is wider than the window here (the case that laid it all out again)", w0 > root.property("width"), (w0, root.property("width")))
        ok("window: …and the letters went in", doc.text.endswith("endabc\n"), doc.text[-30:])
        QGuiApplication.instance().quit()

    def run(engine):
        global failed
        try:
            checks(engine)
        except Exception:                                          # noqa: BLE001
            import traceback
            traceback.print_exc()
            failed += 1
            QGuiApplication.instance().quit()

    class Engine(ha.QQmlApplicationEngine):
        def load(self, *a):
            super().load(*a)
            QTimer.singleShot(900, lambda: run(self))
    ha.QQmlApplicationEngine = Engine
    sys.argv = ["huginn_app.py", "code", str(wproj), "--shot", os.path.join(home, "shot.png")]
    try:
        ha.main()
    except SystemExit:
        pass
    print(f"{passed} passed, {failed} failed")
    sys.exit(1 if failed or passed < 4 else 0)

w = subprocess.run([sys.executable, "-u", "-W", "ignore", __file__, str(KIT), "--window"], capture_output=True, text=True, timeout=600,
                   env=dict(os.environ, HUGINN_SHOT_DELAY="60000", CODESPEED_HOME=home))
for line in w.stdout.splitlines():
    if line.startswith(("ok  ", "FAIL")):
        print(line)
        if line.startswith("ok  "):
            passed += 1
        else:
            failed += 1
if w.returncode != 0 and "FAIL" not in w.stdout:
    failed += 1
    print("FAIL the window's checks didn't run:", (w.stdout + w.stderr)[-2500:])
print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
