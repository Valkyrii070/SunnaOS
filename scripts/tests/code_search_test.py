#!/usr/bin/env python3
"""Forge, round 22 (search and going places as VS Code does): files to include and to exclude in the project
search (VS Code's way of writing them); unsaved changes searched as they are in their tabs; only the open files;
Preserve Case; Go to Implementations, Type Definition and Declaration (several places listed, one jumped to); and
the find bar's Find in Selection, Preserve Case, a pattern's $1 in the replacement, and Replace All as one undo.
Usage: code_search_test.py <kit root>   (QT_QPA_PLATFORM=offscreen; not as root)"""
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
WINDOW = "--window" in sys.argv
if os.geteuid() == 0:
    sys.exit("not as root: this test writes and removes files")
home = os.environ.get("CODESEARCH_HOME") or tempfile.mkdtemp(prefix="codesearch-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/data", XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache",
                  QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"))
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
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


proj = Path(home) / "proj"
if not WINDOW:
    for rel, text in {"scenes/level1.gd": "var enemy = 1\n", "scenes/level1.tscn": "[node name=\"enemy\"]\n", "addons/gut/enemy.gd": "enemy\n",
                      "src/Enemy.cs": "class Enemy {}\n", "src/sub/enemy.py": "enemy = Enemy()\n", "README.md": "Fight the enemy.\n"}.items():
        (proj / rel).parent.mkdir(parents=True, exist_ok=True)
        (proj / rel).write_text(text)

    # ================================================================================ the scope, as VS Code writes it
    for text, want in (("levels", ["**/levels/**"]), ("*.gd", ["**/*.gd"]), ("./src", ["src/**"]), ("*.{gd,tscn}", ["**/*.gd", "**/*.tscn"]),
                       ("a/, b", ["**/a/**", "**/b/**"]), ("src/**/*.cs", ["**/src/**/*.cs"]), ("  ", []), ("./", [])):
        ok(f"files to include {text!r}: {want}", hc.scope_globs(text) == want, hc.scope_globs(text))
    for rel, inc, exc, want in (("scenes/level1.gd", "scenes", "", True), ("src/sub/enemy.py", "scenes", "", False), ("addons/gut/enemy.gd", "*.gd", "addons", False),
                                ("scenes/level1.tscn", "*.{gd,tscn}", "", True), ("src/sub/enemy.py", "./src", "", True), ("x/src/a.py", "./src", "", False)):
        ok(f"{rel} with include {inc!r} and exclude {exc!r}: {'in' if want else 'out'}", hc.in_scope(rel, hc.scope_globs(inc), hc.scope_globs(exc)) == want)
    for found, new, want in (("ENEMY", "boss", "BOSS"), ("Enemy", "boss", "Boss"), ("enemy", "Boss", "boss"), ("eNeMy", "boss", "boss"), ("E", "boss", "Boss"), ("42", "x", "x")):
        ok(f"Preserve Case: {found} → {want}", hc.same_case(found, new) == want, hc.same_case(found, new))

    def paths(hits):
        return sorted({h["path"] for h in hits})
    for rg in (True, False):
        real = shutil.which
        if not rg:
            shutil.which = lambda n, *a, **k: None if n == "rg" else real(n, *a, **k)
        how = "ripgrep" if rg else "without ripgrep"
        ok(f"{how}: the scope narrows the search to the folder named", paths(hc.search_files(proj, "enemy", False, False, False, include=hc.scope_globs("scenes")))
           == ["scenes/level1.gd", "scenes/level1.tscn"])
        ok(f"{how}: …or to the files of a kind, with a folder left out", paths(hc.search_files(proj, "enemy", False, False, False, include=hc.scope_globs("*.gd"), exclude=hc.scope_globs("addons")))
           == ["scenes/level1.gd"])
        ok(f"{how}: …and without one, everything", len(paths(hc.search_files(proj, "enemy", False, False, False))) == 6)
        shutil.which = real

    # ================================================================================ Forge's search
    be = hc.Code()
    be.openFolder(str(proj))
    done = []
    be.searchDone.connect(lambda: done.append(1))

    def search(q, include="", exclude="", only=False, case=False):
        be.setSearchScope(include, exclude, only, False)
        done.clear()
        be.search(q, case, False, False)
        wait(lambda: not be._searching, 10)
        return be._results
    ok("Forge's search with files to exclude", paths(search("enemy", exclude="addons, *.md")) == ["scenes/level1.gd", "scenes/level1.tscn", "src/Enemy.cs", "src/sub/enemy.py"])
    gd = proj / "scenes/level1.gd"
    be.openFile(str(gd), True, -1, 0)
    k = next(n for n, d in enumerate(be._docs) if d.path == str(gd))
    d = be._docs[k]
    new = "var enemy = 1\nvar boss_enemy = 2  # unsaved\n"
    be._took(d, new, len("var enemy = 1\n"), "", "var boss_enemy = 2  # unsaved\n")
    ok("(the tab now has changes not saved)", d.dirty and gd.read_text() == "var enemy = 1\n")
    hits = [h for h in search("enemy") if h["path"] == "scenes/level1.gd"]
    ok("unsaved changes are searched as they are in their tab (not the disk's copy)", [(h["line"], h["col"]) for h in hits] == [(0, 4), (1, 9)], hits)
    other = search("unsaved")
    ok("…words only the tab has are found", [(h["path"], h["line"]) for h in other] == [("scenes/level1.gd", 1)], other)
    only = search("enemy", only=True)
    ok("only the open files: just this tab's matches, said so", paths(only) == ["scenes/level1.gd"] and "open files" in be._results_title, (paths(only), be._results_title))
    py = proj / "src/sub/enemy.py"
    be.openFile(str(py), True, -1, 0)
    be.setSearchScope("./src", "", False, True)
    done.clear()
    be.search("enemy", True, False, False)
    wait(lambda: not be._searching, 10)
    ready, told = [], []
    be.replaceReady.connect(ready.append)
    be.replaceDone.connect(told.append)
    be.replacePreview("enemy", "boss", True, False, False)
    wait(lambda: ready)
    pv = ready[-1] if ready else {"places": 0, "files": 0}
    ok("Replace All in the scope only", pv["places"] == 1 and pv["files"] == 1, pv)
    be.setSearchScope("./src", "", False, True)
    be.search("enemy", False, False, False)
    wait(lambda: not be._searching, 10)
    ready.clear()
    be.replacePreview("enemy", "boss", False, False, False)
    wait(lambda: ready)
    be.replaceAll()
    wait(lambda: told)
    n = told[-1]["title"] if told else ""
    j = next(n for n, d in enumerate(be._docs) if d.path == str(py))
    ok("…with Preserve Case: enemy → boss and Enemy → Boss in the same line", n == "Replaced 3 places in 2 files" and be._docs[j].text == "boss = Boss()\n" and (proj / "src/Enemy.cs").read_text() == "class Boss {}\n",
       (n, be._docs[j].text, (proj / "src/Enemy.cs").read_text()))
    be.leaving()

    # ================================================================================ going places, with a helper
    FAKE = Path(home) / "fakelsp.py"
    FAKE.write_text(textwrap.dedent('''
        import json, sys
        def read():
            head = b""
            while not head.endswith(b"\\r\\n\\r\\n"):
                c = sys.stdin.buffer.read(1)
                if not c:
                    sys.exit(0)
                head += c
            n = int([l for l in head.split(b"\\r\\n") if l.lower().startswith(b"content-length")][0].split(b":")[1])
            return json.loads(sys.stdin.buffer.read(n))
        def send(msg):
            body = json.dumps(msg).encode()
            sys.stdout.buffer.write(b"Content-Length: %d\\r\\n\\r\\n" % len(body) + body)
            sys.stdout.buffer.flush()
        def loc(uri, l, a, b):
            return {"uri": uri, "range": {"start": {"line": l, "character": a}, "end": {"line": l, "character": b}}}
        uri = ""
        while True:
            m = read()
            meth, rid = m.get("method"), m.get("id")
            if meth == "initialize":
                send({"jsonrpc": "2.0", "id": rid, "result": {"capabilities": {"textDocumentSync": 1, "definitionProvider": True, "implementationProvider": True,
                      "typeDefinitionProvider": True}}})
            elif meth == "textDocument/didOpen":
                uri = m["params"]["textDocument"]["uri"]
            elif meth == "textDocument/implementation":
                send({"jsonrpc": "2.0", "id": rid, "result": [loc(uri, 3, 6, 11), loc(uri, 6, 6, 11)]})
            elif meth == "textDocument/typeDefinition":
                send({"jsonrpc": "2.0", "id": rid, "result": [{"targetUri": uri, "targetRange": {"start": {"line": 0, "character": 0}, "end": {"line": 1, "character": 0}},
                                                                "targetSelectionRange": {"start": {"line": 0, "character": 6}, "end": {"line": 0, "character": 11}}}]})
            elif meth == "textDocument/definition":
                send({"jsonrpc": "2.0", "id": rid, "result": [loc(uri, 0, 6, 11), loc(uri, 0, 6, 11), loc(uri, 9, 4, 9)]})
            elif meth == "shutdown":
                send({"jsonrpc": "2.0", "id": rid, "result": None})
            elif meth == "exit":
                sys.exit(0)
            elif rid is not None:
                send({"jsonrpc": "2.0", "id": rid, "result": None})
    '''))
    info = list(hc.LANGS["Python"])
    info[5] = [[sys.executable, str(FAKE)]]
    hc.LANGS["Python"] = tuple(info)
    nav = Path(home) / "nav"
    nav.mkdir()
    shapes = nav / "shapes.py"
    shapes.write_text("class Shape:\n    def area(self): ...\n\nclass Square(Shape):\n    def area(self): return 4\n\nclass Round(Shape):\n    def area(self): return 3\n\nShape = None\n")
    be = hc.Code()
    be.openFolder(str(nav))
    be.openFile(str(shapes), True, -1, 0)
    for _ in range(5):                                    # Forge asks before a folder's helpers first start, one folder at a time: yes
        if getattr(be, "_lsp_trust_wait", None):
            be.trustAnswer(True)
    i = next(n for n, d in enumerate(be._docs) if d.path == str(shapes))
    c = be._client_for(be._docs[i])
    ok("the made-up helper starts", wait(lambda: c and c.up, 15))
    shown, jumps = [], []
    be.resultsShown.connect(lambda: shown.append(1))
    be.jump.connect(lambda tab, line, col: jumps.append((tab, line, col)))
    be.goTo(i, 1, 9, "implementation")
    ok("Ctrl+F12: several implementations are listed in the Search panel, named for what they implement",
       wait(lambda: shown, 10) and [(h["line"], h["col"]) for h in be._results] == [(3, 6), (6, 6)] and "2 implementations of “area”" == be._results_title
       and be._results[0]["text"].startswith("class Square"), (be._results, be._results_title))
    be.goTo(i, 1, 9, "typeDefinition")
    ok("Go to Type Definition: one place (a link, as clangd sends them) is jumped to", wait(lambda: jumps and jumps[-1][1:] == (0, 6), 10), jumps)
    shown.clear()
    be.goTo(i, 1, 9, "definition")
    ok("F12 with more than one definition (the same place twice counted once): listed, not the first picked", wait(lambda: shown, 10)
       and [(h["line"], h["col"]) for h in be._results] == [(0, 6), (9, 4)], be._results)
    said = []
    be.said.connect(lambda m, w: said.append(m))
    be.goTo(i, 1, 9, "declaration")
    ok("a helper that doesn't know declarations says so", wait(lambda: said, 5) and "declarations" in said[-1], said)
    be.leaving()

# ================================================================================ the window: the find bar
if WINDOW:
    import huginn_app as ha
    from PySide6.QtCore import QEvent, Qt  # noqa: E402
    from PySide6.QtGui import QKeyEvent  # noqa: E402
    wproj = Path(home) / "win"
    wproj.mkdir(exist_ok=True)
    TEXT = "enemy Enemy ENEMY\nhp=3 mp=7\nother enemy\n"
    (wproj / "notes.txt").write_text(TEXT)

    def walk(item):
        yield item
        for k in item.childItems():
            yield from walk(k)

    def checks(engine):
        root = engine.rootObjects()[0]
        be = engine.rootContext().contextProperty("Backend")

        def find(name):
            return next((it for it in walk(root.contentItem()) if it.objectName() == name and it.isVisible()), None)

        def key(k, mods=Qt.KeyboardModifier.NoModifier, text=""):
            for t in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
                QGuiApplication.sendEvent(root, QKeyEvent(t, k, mods, text))
            spin(60)
        be.openFile(str(wproj / "notes.txt"), True, -1, 0)
        spin(600)
        k = next(n for n, d in enumerate(be._docs) if d.path.endswith("notes.txt"))
        ed = find("editor")
        root.requestActivate()
        ed.forceActiveFocus()
        ed.setProperty("selectionStart", 0)
        QTimer.singleShot(0, lambda: None)
        from PySide6.QtCore import QMetaObject, Q_ARG  # noqa: E402
        QMetaObject.invokeMethod(ed, "select", Q_ARG("int", 0), Q_ARG("int", len("enemy Enemy ENEMY\nhp")))
        spin(100)
        key(Qt.Key.Key_H, Qt.KeyboardModifier.ControlModifier)
        spin(200)
        ok("window: Ctrl+H with lines selected finds within them (Find in Selection on by itself, as VS Code)", root.property("findScope") is not None and find("findInSelection").property("on") is True,
           root.property("findScope"))
        fb = find("findBox")
        fb.setProperty("text", "enemy")
        spin(200)
        m = root.property("matches")
        m = m.toVariant() if hasattr(m, "toVariant") else m
        ok("window: …three matches, all in the selection", len(m) == 3, m)
        find("replaceBox").setProperty("text", "boss")
        fb.forceActiveFocus()
        key(Qt.Key.Key_P, Qt.KeyboardModifier.AltModifier)
        ok("window: Alt+P turns Preserve Case on", find("findPreserve").property("on") is True)
        QMetaObject.invokeMethod(root, "replaceEvery")
        spin(300)
        ok("window: Replace All keeps each one's case, and leaves the rest of the file alone",
           be._docs[k].text == "boss Boss BOSS\nhp=3 mp=7\nother enemy\n", be._docs[k].text)
        ed.forceActiveFocus()
        key(Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        spin(300)
        ok("window: …and one Ctrl+Z takes all of it back", be._docs[k].text == TEXT, be._docs[k].text)
        fb.forceActiveFocus()
        key(Qt.Key.Key_L, Qt.KeyboardModifier.AltModifier)
        key(Qt.Key.Key_P, Qt.KeyboardModifier.AltModifier)
        key(Qt.Key.Key_R, Qt.KeyboardModifier.AltModifier)
        ok("window: Alt+L turns Find in Selection off, Alt+R patterns on", root.property("findScope") is None and find("findInSelection").property("on") is False)
        fb.setProperty("text", r"(\w+)=(\d+)")
        find("replaceBox").setProperty("text", "$2 $1")
        spin(150)
        QMetaObject.invokeMethod(root, "replaceEvery")
        spin(300)
        ok("window: a pattern's $1 and $2 are filled in the replacement", be._docs[k].text.split("\n")[1] == "3 hp 7 mp", be._docs[k].text)
        key(Qt.Key.Key_Escape)
        root.setProperty("side", True)
        root.setProperty("panel", "search")
        spin(200)
        more = find("searchMore")
        ok("window: the search panel's … shows files to include and to exclude", more is not None and find("searchInclude") is None)
        QMetaObject.invokeMethod(more, "clicked")
        spin(200)
        ok("window: …there they are, and the open-files and Preserve Case switches", find("searchInclude") is not None and find("searchExclude") is not None
           and find("searchOpenOnly") is not None and find("searchPreserve") is not None)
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
                   env=dict(os.environ, HUGINN_SHOT_DELAY="60000", CODESEARCH_HOME=home))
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
