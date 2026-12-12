#!/usr/bin/env python3
"""Forge, round 21 (reading code as VS Code does): brackets coloured by depth; names coloured by what the language's
helper says they are (semantic tokens), kept with their lines as lines come and go; the selection grown and shrunk
(the helper's ranges, or Forge's own ladder); a box of text selected with Shift+Alt+drag; who calls what and the
types above and below, as a tree; CodeLens (▶ Run Test, the helper's references and commands). A made-up helper
stands in for clangd and rust-analyzer.
Usage: code_reading_test.py <kit root>   (QT_QPA_PLATFORM=offscreen; not as root)"""
import json
import os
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
home = os.environ.get("CODEREAD_HOME") or tempfile.mkdtemp(prefix="coderead-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/data", XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache",
                  QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"))
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication, QTextDocument  # noqa: E402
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


GAME = '''def hit(target, amount):
    target.hp -= amount
    return shout(target)

def shout(who):
    return who.name

def wave():
    hit(Slime(), 3)

def test_hit():
    assert hit
'''
COLOURS = {"key": "#C792EA", "comment": "#6B7385", "string": "#A5D6A7", "number": "#F78C6C", "type": "#7FDBCA", "func": "#82AAFF", "deco": "#FF8FA3",
           "head": "#7C8CFF", "param": "#F2C38F", "prop": "#B2CCD6", "ns": "#FFCB6B", "enumm": "#F78C6C", "plain": "#D4D4D4",
           "br0": "#FFD700", "br1": "#DA70D6", "br2": "#179FFF"}

# ================================================================================ a made-up helper
FAKE = Path(home) / "fakelsp.py"
LOG = Path(home) / "fakelsp.log"
FAKE.write_text(textwrap.dedent('''
    import json, sys
    LOG = sys.argv[1]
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
    def rng(l, a, b, l2=None):
        return {"start": {"line": l, "character": a}, "end": {"line": l if l2 is None else l2, "character": b}}
    def item(name, line, a, b, uri):
        return {"name": name, "kind": 12, "uri": uri, "range": rng(line, 0, 40), "selectionRange": rng(line, a, b), "detail": "game"}
    TYPES = ["parameter", "function", "property", "variable", "class", "keyword"]
    uri = ""
    while True:
        m = read()
        meth, rid = m.get("method"), m.get("id")
        with open(LOG, "a") as f:
            f.write(json.dumps([meth, m.get("params")]) + "\\n")
        if meth == "initialize":
            send({"jsonrpc": "2.0", "id": rid, "result": {"capabilities": {"textDocumentSync": 1,
                  "semanticTokensProvider": {"legend": {"tokenTypes": TYPES, "tokenModifiers": ["declaration"]}, "full": True},
                  "selectionRangeProvider": True, "callHierarchyProvider": True, "typeHierarchyProvider": True,
                  "codeLensProvider": {"resolveProvider": True}, "executeCommandProvider": {"commands": ["fake.doIt"]}}}})
        elif meth == "textDocument/didOpen":
            uri = m["params"]["textDocument"]["uri"]
        elif meth == "textDocument/semanticTokens/full":
            toks = [(0, 4, 3, 1), (0, 8, 6, 0), (0, 16, 6, 0), (1, 4, 6, 0), (1, 11, 2, 2), (1, 17, 6, 0), (2, 11, 5, 1), (2, 17, 6, 0), (8, 8, 5, 4), (0, 0, 3, 5)]
            data, pl, pc = [], 0, 0
            for (l, c, n, t) in sorted(toks):
                data += [l - pl, c - pc if l == pl else c, n, t, 0]
                pl, pc = l, c
            send({"jsonrpc": "2.0", "id": rid, "result": {"data": data}})
        elif meth == "textDocument/selectionRange":
            r = {"range": rng(1, 17, 23), "parent": {"range": rng(1, 4, 23), "parent": {"range": rng(1, 4, 24, 2), "parent": {"range": rng(0, 0, 24, 2)}}}}
            send({"jsonrpc": "2.0", "id": rid, "result": [r]})
        elif meth == "textDocument/prepareCallHierarchy":
            send({"jsonrpc": "2.0", "id": rid, "result": [item("hit", 0, 4, 7, uri)]})
        elif meth == "callHierarchy/incomingCalls":
            got = m["params"]["item"]["name"]
            send({"jsonrpc": "2.0", "id": rid, "result": [{"from": item("wave", 7, 4, 8, uri), "fromRanges": [rng(8, 4, 7)]}] if got == "hit" else []})
        elif meth == "callHierarchy/outgoingCalls":
            send({"jsonrpc": "2.0", "id": rid, "result": [{"to": item("shout", 4, 4, 9, uri), "fromRanges": [rng(2, 11, 16)]}]})
        elif meth == "textDocument/prepareTypeHierarchy":
            send({"jsonrpc": "2.0", "id": rid, "result": [item("Enemy", 0, 4, 7, uri)]})
        elif meth == "typeHierarchy/subtypes":
            send({"jsonrpc": "2.0", "id": rid, "result": [item("Slime", 8, 8, 13, uri)]})
        elif meth == "typeHierarchy/supertypes":
            send({"jsonrpc": "2.0", "id": rid, "result": [item("Actor", 0, 0, 3, uri)]})
        elif meth == "textDocument/codeLens":
            send({"jsonrpc": "2.0", "id": rid, "result": [
                {"range": rng(0, 4, 7), "command": {"title": "2 references", "command": "editor.action.showReferences",
                                                    "arguments": [uri, {"line": 0, "character": 4}, [{"uri": uri, "range": rng(8, 4, 7)}, {"uri": uri, "range": rng(11, 11, 14)}]]}},
                {"range": rng(0, 4, 7), "data": 1},
                {"range": rng(4, 4, 9), "command": {"title": "Only VS Code can", "command": "vscode.somethingOfItsOwn"}}]})
        elif meth == "codeLens/resolve":
            send({"jsonrpc": "2.0", "id": rid, "result": dict(m["params"], command={"title": "Do it", "command": "fake.doIt", "arguments": [1]})})
        elif meth == "shutdown":
            send({"jsonrpc": "2.0", "id": rid, "result": None})
        elif meth == "exit":
            sys.exit(0)
        elif rid is not None:
            send({"jsonrpc": "2.0", "id": rid, "result": None})
'''))
info = list(hc.LANGS["Python"])
info[5] = [[sys.executable, str(FAKE), str(LOG)]]
hc.LANGS["Python"] = tuple(info)


def asked(method):
    try:
        return [json.loads(x) for x in LOG.read_text().splitlines() if json.loads(x)[0] == method]
    except (OSError, ValueError):
        return []


if not WINDOW:
    # ============================================================================ brackets by depth
    st = hc.CodeStyler(None, "C", COLOURS)
    spans, state = st.scan("a(b[c]{d})", -1)
    ok("brackets: each pair in the colour of its depth, closers matching their openers",
       [k for _, _, k in spans if k.startswith("br")] == ["br0", "br1", "br1", "br1", "br1", "br0"], spans)
    spans, state = st.scan("x = f(g(", -1)
    spans2, _ = st.scan("    1, 2))", state)
    ok("…carried to the next line (the depth rides in the line's state)", [k for _, _, k in spans2 if k.startswith("br")] == ["br1", "br0"] and state == 16, (spans2, state))
    spans, _ = hc.CodeStyler(None, "Python", COLOURS).scan('x = "(" + y  # )', -1)
    ok("…not in strings or comments", not [k for _, _, k in spans if k.startswith("br")], spans)
    spans, state = st.scan("/* ( */ (", -1)
    ok("…nor in a block comment, and one that's still open keeps its depth", [k for _, _, k in spans if k.startswith("br")] == ["br0"] and state == 8, (spans, state))
    st2 = hc.CodeStyler(None, "C", {k: v for k, v in COLOURS.items() if not k.startswith("br")})
    ok("…and none at all when switched off (Settings: Colour matching brackets)", not [k for _, _, k in st2.scan("a(b)", -1)[0] if k.startswith("br")])
    spans, state = st.scan("/* open", -1)
    spans2, state2 = st.scan("still */ (x", state)
    ok("a block comment across lines still works with the depth in the state", spans2[0] == (0, 8, "comment") and state2 == 8, (spans2, state2))
    py = hc.CodeStyler(None, "Python", COLOURS)
    _, s1 = py.scan('f("""', -1)
    s2sp, s2 = py.scan('inside ( """)', s1)
    ok("…and Python's triple quotes too", s1 == 2 + 8 and s2sp[0][2] == "string" and [k for _, _, k in s2sp if k.startswith("br")] == ["br0"] and s2 == 0, (s1, s2sp, s2))

    # ============================================================================ semantic tokens decoded
    types = ["parameter", "function", "property", "variable", "class"]
    lines = ["def hit(target):", "    😀 = target.hp"]
    got = hc.decode_semantic([0, 4, 3, 1, 0, 0, 4, 6, 0, 0, 1, 9, 6, 0, 0, 0, 7, 2, 2, 0, 0, 3, 1, 9, 0], types, lines)
    ok("semantic tokens decoded: relative places, UTF-16 columns made the line's own, unknown types left out",
       got == {0: [(4, 3, "func"), (8, 6, "param")], 1: [(8, 6, "param"), (15, 2, "prop")]}, got)
    ok("…and nonsense is taken calmly", hc.decode_semantic([0, "x", 3, 1, 0], types, lines) == {} and hc.decode_semantic([0, 0, 3], types, lines) == {})

    qd = QTextDocument(GAME)
    sty = hc.CodeStyler(qd, "Python", COLOURS)
    g_lines = GAME.split("\n")
    n = sty.set_semantic({0: [(8, 6, "param"), (4, 3, "func")], 1: [(11, 2, "prop")]}, g_lines)

    from PySide6.QtGui import QTextCharFormat  # noqa: E402

    def fmt_at(line, col):
        for r in qd.findBlockByNumber(line).layout().formats():
            if r.start <= col < r.start + r.length:
                return QTextCharFormat(r.format)
        return None
    f = fmt_at(0, 9)
    ok("the helper's colours are laid over the line: a parameter in its colour, slanted", n == 2 and f is not None and f.fontItalic() and f.foreground().color().name() == "#f2c38f",
       (n, f and f.foreground().color().name()))
    ok("…a property in its", fmt_at(1, 11) is not None and fmt_at(1, 11).foreground().color().name() == "#b2ccd6")
    ok("…and the rest still as the line reads (def is a key word)", fmt_at(0, 0) is not None and fmt_at(0, 0).foreground().color().name() == "#c792ea")
    sty.shift(0, 2)
    ok("lines added above: what the helper said moves down with its lines", sorted(sty.sem) == [0, 3], sorted(sty.sem))
    sty.shift(0, -2)
    cur = qd.findBlockByNumber(1)
    from PySide6.QtGui import QTextCursor  # noqa: E402
    tc = QTextCursor(cur)
    tc.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    tc.insertText("  # changed")
    spin(50)
    f = fmt_at(1, 11)
    ok("a line changed since the helper said: its colours wait for it to say again (not laid on the wrong letters)",
       f is None or f.foreground().color().name() != "#b2ccd6", f and f.foreground().color().name())
    big = "\n".join(f"x{n} = {n}" for n in range(300))
    qd2 = QTextDocument(big)
    sty2 = hc.CodeStyler(qd2, "Python", COLOURS)
    n = sty2.set_semantic({k: [(0, 1 + len(str(k)), "param")] for k in range(300)}, big.split("\n"))
    ok("many lines at once are coloured together (one layout), every one of them", n == 300 and all(
        any(QTextCharFormat(r.format).fontItalic() for r in list(qd2.findBlockByNumber(k).layout().formats())) for k in (0, 150, 299)))
    n = sty2.set_semantic({k: [(0, 1 + len(str(k)), "param")] for k in range(300)}, big.split("\n"))
    ok("…and asked again with nothing new, nothing is done", n == 0)

    # ============================================================================ Forge with the helper
    proj = Path(home) / "proj"
    proj.mkdir()
    gf = proj / "game.py"
    gf.write_text(GAME)
    be = hc.Code()
    be.openFolder(str(proj))
    be.openFile(str(gf), True, -1, 0)
    if getattr(be, "_lsp_trust_wait", None):              # Forge asks before the folder's helpers first start: yes
        be.trustAnswer(True)
    i = next(n for n, x in enumerate(be._docs) if x.path == str(gf))
    d = be._docs[i]
    c = be._client_for(d)
    ok("the made-up helper starts", wait(lambda: c and c.up, 15))
    qd3 = QTextDocument(d.text)
    d.styler = hc.CodeStyler(qd3, "Python", COLOURS)
    be.semantic(i)
    ok("Forge asks it what each name is, and colours them", wait(lambda: 0 in d.styler.sem, 10) and d.styler.sem[0][1] == ((4, 3, "func"), (8, 6, "param"), (16, 6, "param"))
       and d.styler.sem[1][1] == ((4, 6, "param"), (11, 2, "prop"), (17, 6, "param")), d.styler.sem.get(0))
    ok("…a key word the helper calls one is left to Forge's own colours", all(k != "key" for _, _, k in d.styler.sem.get(0, ("", ()))[1]))
    be.semantic(i)
    spin(300)
    ok("…not asked again while nothing has changed", len(asked("textDocument/semanticTokens/full")) == 1, len(asked("textDocument/semanticTokens/full")))
    new = "\n" + d.text
    be._took(d, new, 0, "", "\n")
    ok("a line added at the top: the colours move down with their lines", sorted(d.styler.sem)[:2] == [1, 2], sorted(d.styler.sem))
    be.semantic(i)
    ok("…and the text changed, so it's asked again", wait(lambda: len(asked("textDocument/semanticTokens/full")) == 2, 10))
    be._took(d, GAME, 0, "\n", "")

    got = []
    be.selectionRanges.connect(lambda tab, r: got.append((tab, r)))
    be.askSelectionRanges(i, 1, 18)
    ok("the helper's ranges around a place, from the innermost out", wait(lambda: got, 10) and got[-1] == (i, [[1, 17, 1, 23], [1, 4, 1, 23], [1, 4, 2, 24], [0, 0, 2, 24]]), got)
    ok("…offered to the editor only where the helper has them", be.helperCan(i, "selection") and be.helperCan(i, "calls") and be.helperCan(i, "types"))

    be.showHierarchy(i, 0, 5, "calls")
    h = lambda: be.hierarchy   # noqa: E731
    ok("Shift+Alt+H: the calls to it, as a tree: the function, then who calls it, shown where the call is",
       wait(lambda: len(h()["rows"]) == 2, 10) and h()["way"] == "in" and h()["title"] == "hit" and h()["rows"][1]["name"] == "wave" and h()["rows"][1]["line"] == 8
       and h()["rows"][1]["depth"] == 1 and h()["rows"][1]["rel"] == "game.py", h())
    be.expandHierarchy(h()["rows"][1]["key"])
    ok("…opening a caller asks for its callers; none is said so (no arrow)", wait(lambda: h()["rows"][1]["open"] and h()["rows"][1]["none"], 10), h()["rows"])
    be.expandHierarchy(h()["rows"][0]["key"])
    ok("…closing a row folds what's under it", len(h()["rows"]) == 1 and not h()["rows"][0]["open"])
    be.flipHierarchy()
    ok("…turned round: what it calls, shown where that's defined", wait(lambda: len(h()["rows"]) == 2, 10) and h()["way"] == "out" and h()["rows"][1]["name"] == "shout"
       and h()["rows"][1]["line"] == 4, h()["rows"])
    be.showHierarchy(i, 0, 5, "types")
    ok("the types below a type", wait(lambda: h()["way"] == "sub" and len(h()["rows"]) == 2 and h()["rows"][1]["name"] == "Slime", 10), h())
    be.flipHierarchy()
    ok("…and above it", wait(lambda: h()["way"] == "super" and len(h()["rows"]) == 2 and h()["rows"][1]["name"] == "Actor", 10), h())
    be.closeHierarchy()
    ok("…closed: the Search panel's results again", h()["rows"] == [])

    lenses = []
    be.lensed.connect(lambda tab, rows: lenses.append((tab, rows)))
    be._tests = [{"id": "game.py::test_hit", "name": "test_hit", "file": "game.py", "line": 10, "group": "game.py", "status": "failed"},
                 {"id": "other.py::test_x", "name": "test_x", "file": "other.py", "line": 1, "group": "other.py", "status": ""}]
    be.codeLenses(i)
    ok("CodeLens: ▶ Run Test on this file's test (how it went beside it), the helper's references and its own command (resolved first); one only VS Code can do is left out",
       wait(lambda: lenses, 10) and [(r["line"], r["title"]) for r in lenses[-1][1]] == [(0, "2 references"), (0, "Do it"), (10, "✗ Run Test")], lenses[-1:] and lenses[-1][1])
    keys = {r["title"]: r["key"] for r in lenses[-1][1]} if lenses else {}
    ran = []
    be.runTests = lambda ids: ran.append(list(ids))
    ok("…▶ Run Test runs that test", be.useLens(keys.get("✗ Run Test", "")) == "tests" and ran == [["game.py::test_hit"]], ran)
    ok("…the references are listed in the Search panel", be.useLens(keys.get("2 references", "")) == "search" and [(x["line"], x["text"].strip()) for x in be._results] == [(8, "hit(Slime(), 3)"), (11, "assert hit")],
       be._results)
    be.useLens(keys.get("Do it", ""))
    ok("…and the helper's own command is asked of it", wait(lambda: any(x[1] == {"command": "fake.doIt", "arguments": [1]} for x in asked("workspace/executeCommand")), 10))
    ok("…a key that isn't one does nothing", be.useLens("nonsense") == "")
    import huginn_vscode as vsc  # noqa: E402
    ok("the new settings: brackets, colours by meaning, CodeLens (on to start with)", all(vsc.DEFAULTS[k] is True for k in
       ("editor.bracketPairColorization.enabled", "editor.semanticHighlighting.enabled", "editor.codeLens")))
    be.leaving()

# ================================================================================ the window
if WINDOW:
    import huginn_app as ha
    from PySide6.QtCore import QEvent, QMetaObject, QPointF, Qt, Q_ARG, Q_RETURN_ARG  # noqa: E402
    from PySide6.QtGui import QKeyEvent, QMouseEvent  # noqa: E402
    wproj = Path(home) / "win"
    wproj.mkdir(exist_ok=True)
    (wproj / "game.py").write_text(GAME)
    C_SRC = "int f(int a) {\n    return g(a + 1);\n}\n\nint table[3] = {\n    one, two, three };\n"
    (wproj / "box.c").write_text(C_SRC)

    def walk(item):
        yield item
        for k in item.childItems():
            yield from walk(k)

    def checks(engine):
        root = engine.rootObjects()[0]
        be = engine.rootContext().contextProperty("Backend")

        def find(name, shown=True):
            return next((it for it in walk(root.contentItem()) if it.objectName() == name and (it.isVisible() or not shown)), None)

        def finds(name):
            return [it for it in walk(root.contentItem()) if it.objectName() == name and it.isVisible()]

        def key(k, mods=Qt.KeyboardModifier.NoModifier, text=""):
            for t in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
                QGuiApplication.sendEvent(root, QKeyEvent(t, k, mods, text))
            spin(60)
        be.openFile(str(wproj / "box.c"), True, -1, 0)
        spin(600)
        ed = find("editor")
        root.requestActivate()
        ed.forceActiveFocus()
        at = C_SRC.index("a + 1")
        ed.setProperty("cursorPosition", at)
        sel = lambda: C_SRC[ed.property("selectionStart"):ed.property("selectionEnd")]   # noqa: E731
        steps = []
        for _ in range(5):
            key(Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.AltModifier)
            steps.append(sel())
        ok("window: Shift+Alt+Right grows the selection (no helper for C here: Forge's own ladder)",
           steps == ["a", "a + 1", "(a + 1)", "g(a + 1)", "return g(a + 1);"], steps)
        key(Qt.Key.Key_Left, Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.AltModifier)
        key(Qt.Key.Key_Left, Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.AltModifier)
        ok("window: …Shift+Alt+Left shrinks it back the way it came", sel() == "(a + 1)", sel())

        def rect(pos):
            r = QMetaObject.invokeMethod(ed, "positionToRectangle", Q_RETURN_ARG("QRectF"), Q_ARG("int", pos))
            return r
        box = find("boxSelect")
        a, b = rect(C_SRC.index("one") + 0), rect(C_SRC.index("int table") + len("int table"))
        p1 = box.mapToScene(QPointF(b.x() - 2, b.y() + b.height() / 2))
        p2 = box.mapToScene(QPointF(a.x() + 1, a.y() + a.height() / 2))
        mods = Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.AltModifier
        QGuiApplication.sendEvent(root, QMouseEvent(QEvent.Type.MouseButtonPress, p1, p1, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, mods))
        QGuiApplication.sendEvent(root, QMouseEvent(QEvent.Type.MouseMove, p2, p2, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, mods))
        QGuiApplication.sendEvent(root, QMouseEvent(QEvent.Type.MouseButtonRelease, p2, p2, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, mods))
        spin(200)
        v = next(it for it in walk(root.contentItem()) if it.isVisible() and it.property("growStack") is not None and it.property("path") == str(wproj / "box.c"))
        extra = v.property("extra")
        extra = extra.toVariant() if hasattr(extra, "toVariant") else extra
        texts = [C_SRC[min(c["a"], c["p"]):max(c["a"], c["p"])] for c in extra] + [sel()]
        ok("window: Shift+Alt+drag selects a box: the same columns on each line", texts == ["table", "one, "], (texts, extra))
        key(Qt.Key.Key_Escape)

        be.openFile(str(wproj / "game.py"), True, -1, 0)
        if getattr(be, "_lsp_trust_wait", None):
            be.trustAnswer(True)
        spin(400)
        k = next(n for n, d in enumerate(be._docs) if d.path.endswith("game.py"))
        c = be._client_for(be._docs[k])
        wait(lambda: c and c.up, 15)
        root.setProperty("tip", "")
        be._tests = [{"id": "game.py::test_hit", "name": "test_hit", "file": "game.py", "line": 10, "group": "game.py", "status": "passed"}]
        be.testsChanged.emit()
        ok("window: the lenses are drawn beside their lines", wait(lambda: sorted(it.childItems()[0].property("text") for it in finds("lens")) == ["2 references", "Do it", "✓ Run Test"], 10),
           [it.childItems()[0].property("text") for it in finds("lens")])
        ok("window: the helper's colours reach the editor's own text", wait(lambda: 0 in getattr(be._docs[k].styler, "sem", {}), 10),
           (getattr(be._docs[k], "sem_asked", None), be._docs[k].version, be.options, len(asked("textDocument/semanticTokens/full"))))
        root.setProperty("side", True)
        root.setProperty("panel", "search")
        be.showHierarchy(k, 0, 5, "calls")
        ok("window: the call hierarchy shows in the Search panel as a tree", wait(lambda: find("hierList") is not None and find("hierList").property("count") == 2, 10))
        hin, hout = find("hierIn"), find("hierOut")
        ok("window: …with Callers and Calls to choose between", hin is not None and hin.property("on") is True and hout.property("text") == "Calls")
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

# the window, in a process of its own (one QGuiApplication each); --shot's picture waits until the checks are done
w = subprocess.run([sys.executable, "-u", "-W", "ignore", __file__, str(KIT), "--window"], capture_output=True, text=True, timeout=600,
                   env=dict(os.environ, HUGINN_SHOT_DELAY="60000", CODEREAD_HOME=home))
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
