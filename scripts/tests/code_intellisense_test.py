#!/usr/bin/env python3
"""Forge's code help (IntelliSense): documentation beside each suggestion (asked of the helper when it fills it in
later), the import a suggestion brings put at the top, the helper's own characters to suggest after, each use of the
name at the cursor as the helper knows it; with a made-up helper speaking the language-server protocol. Then
GDScript with no Godot editor open: Forge starts Godot itself, without a window, asks it, and stops it after (when
a Godot 4 is here to run: $GODOT4, else /tmp/rs/godot4/godot).
Usage: code_intellisense_test.py <kit root>   (QT_QPA_PLATFORM=offscreen; not as root)"""
import os, subprocess, sys, tempfile, textwrap, time
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("not as root")
home = tempfile.mkdtemp(prefix="intelli-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache", XDG_DATA_HOME=home + "/data",
                  QT_QPA_PLATFORM="offscreen", HUGINN_SHOT_DELAY="900000")
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
GODOT = os.environ.get("GODOT4", "/tmp/rs/godot4/godot")
sys.path[:0] = [SRC + "/apps", SRC + "/shell"]
WINDOW = "--window" in sys.argv                                     # (the second half: the real window, in a process of its own)
from PySide6.QtCore import QEvent, QEventLoop, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication, QKeyEvent  # noqa: E402
if not WINDOW:
    app = QGuiApplication([])
import huginn_code as hc  # noqa: E402

passed = failed = 0


def ok(what, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
    else:
        failed += 1
        print("FAIL", what, str(extra)[:600], flush=True)


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def wait(cond, secs=15.0):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if cond():
            return True
        spin(40)
    return cond()


# ================================================================================ a made-up helper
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
    while True:
        m = read()
        meth, rid = m.get("method"), m.get("id")
        if meth == "initialize":
            send({"jsonrpc": "2.0", "id": rid, "result": {"capabilities": {"textDocumentSync": 1, "documentHighlightProvider": True,
                  "completionProvider": {"triggerCharacters": [".", ":"], "resolveProvider": True}}}})
        elif meth == "textDocument/completion":
            send({"jsonrpc": "2.0", "id": rid, "result": {"isIncomplete": False, "items": [
                {"label": "path_join", "kind": 3, "detail": "def path_join(*parts) -> str", "documentation": {"kind": "markdown", "value": "Join **parts**.\\n```py\\npath_join('a')\\n```"}},
                {"label": "listdir", "kind": 3, "data": 7},
                {"label": "getcwd", "kind": 3, "additionalTextEdits": [{"range": {"start": {"line": 0, "character": 0}, "end": {"line": 0, "character": 0}}, "newText": "import os\\n"}]}]}})
        elif meth == "completionItem/resolve":
            it = m["params"]
            if it.get("label") == "listdir":
                it = dict(it, detail="def listdir(path='.') -> list", documentation="The names in a folder.",
                          additionalTextEdits=[{"range": {"start": {"line": 0, "character": 0}, "end": {"line": 0, "character": 0}}, "newText": "from os import listdir\\n"}])
            send({"jsonrpc": "2.0", "id": rid, "result": it})
        elif meth == "textDocument/documentHighlight":
            send({"jsonrpc": "2.0", "id": rid, "result": [{"range": {"start": {"line": 1, "character": 0}, "end": {"line": 1, "character": 5}}},
                                                          {"range": {"start": {"line": 2, "character": 6}, "end": {"line": 2, "character": 11}}}]})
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

def trusting(be):
    """Forge asks before a folder's language helpers first start: the answer is yes."""
    if getattr(be, "_lsp_trust_wait", None):
        be.trustAnswer(True)


def helpers(be, lang):
    """The helpers Forge has running for a language, in any folder."""
    return [c for k, c in be._servers.items() if c and (k == lang or k[1] == lang)]


if WINDOW:
    import huginn_app as ha
    proj = Path(home) / "win"
    proj.mkdir()
    (proj / "main.py").write_text("\ncount = 1\nprint(count)\n\n")

    def walk(item):
        yield item
        for k in item.childItems():
            yield from walk(k)

    def checks(engine):
        root = engine.rootObjects()[0]
        be = engine.rootContext().contextProperty("Backend")
        be.openFile(str(proj / "main.py"), True, -1, 0)
        trusting(be)
        spin(400)

        def find(name):
            return next((it for it in walk(root.contentItem()) if it.objectName() == name and it.isVisible()), None)
        e = find("editor")
        root.requestActivate()
        e.forceActiveFocus()
        k = next(n for n, d in enumerate(be._docs) if d.path.endswith("main.py"))
        wait(lambda: be._client_for(be._docs[k], start=False) is not None and be._client_for(be._docs[k], start=False).up, 15)
        e.setProperty("cursorPosition", len("\ncount = 1\nprint(count)\n"))
        for ch in "li":
            for t in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
                QGuiApplication.sendEvent(root, QKeyEvent(t, Qt.Key.Key_L if ch == "l" else Qt.Key.Key_I, Qt.KeyboardModifier.NoModifier, ch))
            spin(30)
        ok("window: suggestions pop up as you type", wait(lambda: root.property("comp") is not None and len(root.property("comp").toVariant() if hasattr(root.property("comp"), "toVariant") else root.property("comp")) > 0, 10))
        ok("window: the highlighted one's documentation beside the list, filled in by the helper",
           wait(lambda: find("compDoc") is not None and (find("compDocText") is not None and find("compDocText").property("text") == "The names in a folder."), 10),
           find("compDocText") and find("compDocText").property("text"))
        for t in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QGuiApplication.sendEvent(root, QKeyEvent(t, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier, "\r"))
        ok("window: taking it puts the name in, and its import at the top", wait(lambda: be._docs[k].text.startswith("from os import listdir\n") and "listdir" in be._docs[k].text.split("\n")[4], 10),
           be._docs[k].text[:120])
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
    sys.argv = ["huginn_app.py", "code", str(proj), "--shot", os.path.join(home, "shot.png")]
    try:
        ha.main()
    except SystemExit:
        pass
    print(f"{passed} passed, {failed} failed")
    sys.exit(1 if failed or passed < 3 else 0)

proj = Path(home) / "proj"
proj.mkdir()
(proj / "main.py").write_text("\ncount = 1\nprint(count)\nos.\n")
be = hc.Code()
be.openFolder(str(proj))
be.openFile(str(proj / "main.py"), True, -1, 0)
trusting(be)
i = next(n for n, d in enumerate(be._docs) if d.path.endswith("main.py"))
d = be._docs[i]
c = be._client_for(d)
ok("the helper starts and says what it can do", wait(lambda: c.up, 15))
got = []
be.completions.connect(lambda tab, items: got.append((tab, items)))
info_got = []
be.completionInfo.connect(lambda tab, key, detail, doc: info_got.append((tab, key, detail, doc)))
be.complete(i, 3, 3)
ok("suggestions come", wait(lambda: got, 10))
items = {x["label"]: x for x in got[-1][1]} if got else {}
ok("…each with a key, and the documentation it came with, as plain text", items.get("path_join", {}).get("doc", "").startswith("Join **parts**.")
   and "```" not in items["path_join"]["doc"] and all("key" in x for x in items.values()), items.get("path_join"))
ok("…one that brings an import says so", items.get("getcwd", {}).get("more") is True and items.get("listdir", {}).get("more") is False)
be.describe(i, items["listdir"]["key"])
ok("documentation the helper fills in later is asked for when highlighted", wait(lambda: any(x[1] == items["listdir"]["key"] for x in info_got), 10)
   and next(x for x in info_got if x[1] == items["listdir"]["key"])[2:] == ("def listdir(path='.') -> list", "The names in a folder."), info_got)
hl = []
be.highlighted.connect(lambda tab, t, ranges: hl.append((tab, t, ranges)))
be.highlights(i, 3, 2, 41)
lines = be._docs[i].text.split("\n")
ok("each use of the name, as offsets, with the asking's number", wait(lambda: hl, 10) and hl[-1][1] == 41
   and [be._docs[i].text[a:a + n] for a, n in hl[-1][2]] == ["count", "count"], hl[-1:] and [be._docs[i].text[a:a + n] for a, n in hl[-1][2]])
be.completionPicked(i, items["getcwd"]["key"])
ok("picking a suggestion that needs an import puts it at the top", wait(lambda: be._docs[i].text.startswith("import os\n"), 5), be._docs[i].text[:40])
be.complete(i, 4, 3)
wait(lambda: len(got) >= 2, 10)
items = {x["label"]: x for x in got[-1][1]}
be.completionPicked(i, items["listdir"]["key"])
ok("…and one whose import comes only when asked for, too", wait(lambda: be._docs[i].text.startswith("from os import listdir\n"), 5), be._docs[i].text[:60])
be.completionPicked(i, "999"); be.describe(i, "nonsense")
ok("a key that isn't one does nothing", be._docs[i].text.count("import") == 2)
ok("the helper's own characters to suggest after (and only those)", be.isTrigger(i, ":") and be.isTrigger(i, ".") and not be.isTrigger(i, "x") and not be.isTrigger(i, " ")
   and not be.isTrigger(i, "::"))
ok("…it can highlight a name's uses", be.helperCan(i, "highlight") and be.helperCan(i, "resolve") and not be.helperCan(i, "nonsense"))
ok("doc_text: Markdown's fences gone, long text cut", hc.doc_text({"value": "```gd\nfunc x()\n```\n\n\n\nok"}) == "func x()\n\nok"
   and len(hc.doc_text("x" * 5000)) == 1501 and hc.doc_text(None) == "" and hc.doc_text(5) == "")
c.proc.kill()
c.proc.waitForFinished(3000)

# ================================================================================ GDScript, no Godot editor open
import huginn_lsp_tcp as tcp  # noqa: E402
ok("a free port Godot takes for its helper", 1025 <= tcp.free_port() <= 49150)
if os.access(GODOT, os.X_OK):
    game = Path(home) / "game"
    game.mkdir()
    (game / "project.godot").write_text('config_version=5\n\n[application]\n\nconfig/name="Lantern"\nconfig/features=PackedStringArray("4.7")\n')
    (game / "player.gd").write_text("extends Node2D\n\nvar speed := 200.0\n\nfunc _ready() -> void:\n\tvar v := Vector2(1, 2)\n\tv.\n")
    os.environ["HUGINN_GODOT"] = GODOT
    be2 = hc.Code()
    be2.openFolder(str(game))
    be2.openFile(str(game / "player.gd"), True, -1, 0)
    trusting(be2)
    k = next(n for n, d in enumerate(be2._docs) if d.path.endswith("player.gd"))
    asked2 = []
    be2.askTrust.connect(lambda what: asked2.append(dict(what)))
    ok("an untrusted project: Godot isn't started, Forge asks first (it runs the project's own code)", be2._client_for(be2._docs[k]) is None
       and "allow" in be2._server_note.get("GDScript", "") and getattr(be2, "_trust_wait", None) is not None, be2._server_note)
    be2.trustAnswer(True)
    c2 = be2._client_for(be2._docs[k], start=False)
    ok("no editor open: Forge starts Godot itself, without a window, as the helper", c2 is not None and "--headless" in c2.argv and "--lsp-port" in c2.argv
       and "--start" in c2.argv and "starting Godot" in be2._server_note.get("GDScript", ""), c2 and c2.argv)
    ok("…it answers (the first time, after importing the project)", wait(lambda: c2.up, 150), be2._server_note.get("GDScript"))
    ok("…and says it's Godot in the background", be2._server_note.get("GDScript") == "Godot (in the background)", be2._server_note.get("GDScript"))
    got2 = []
    be2.completions.connect(lambda tab, items: got2.append(items))
    be2.complete(k, 6, 3)
    ok("GDScript suggestions with only Forge open: Vector2's own", wait(lambda: got2, 30) and any(x["label"] in ("normalized", "length", "x") for x in got2[-1]),
       [x["label"] for x in (got2[-1] if got2 else [])][:20])
    pid = c2.proc.processId()
    def godots():
        return subprocess.run(["pgrep", "-f", f"lsp-port {c2.argv[c2.argv.index('--lsp-port') + 1]}$"], capture_output=True, text=True).stdout.split()
    ok("…a Godot is running for it meanwhile", bool(godots()))
    c2.proc.terminate()
    c2.proc.waitForFinished(5000)
    ok("…and goes when its conversation ends", wait(lambda: not godots(), 15), godots())
    c3 = be2._client_for(be2._docs[k])
    ok("…started again on the next file opened", c3 is not None and c3 is not c2)
    wait(lambda: subprocess.run(["pgrep", "-f", f"lsp-port {c3.argv[c3.argv.index('--lsp-port') + 1]}$"], capture_output=True, text=True).stdout.split(), 10)
    c3.proc.kill(); c3.proc.waitForFinished(3000)
    ok("…and goes when Forge's side is killed outright (its Godot isn't left running)", wait(lambda: not subprocess.run(["pgrep", "-f", f"lsp-port {c3.argv[c3.argv.index('--lsp-port') + 1]}$"], capture_output=True, text=True).stdout.split(), 15))
    os.environ.pop("HUGINN_GODOT")
else:
    print("(no Godot 4 here: the GDScript part is left out)")
if os.access(GODOT, os.X_OK):
    other = Path(home) / "theirs"
    other.mkdir()
    (other / "project.godot").write_text('config_version=5\n[application]\nconfig/name="Theirs"\n')
    (other / "a.gd").write_text("extends Node\n")
    (other / "b.gd").write_text("extends Node\n")
    os.environ["HUGINN_GODOT"] = GODOT
    be4 = hc.Code()
    asked4 = []
    be4.askTrust.connect(lambda what: asked4.append(dict(what)))
    be4.openFolder(str(other))
    be4.openFile(str(other / "a.gd"), True, -1, 0)
    trusting(be4)
    ok("the question names what runs", len(asked4) == 1 and "@tool" in asked4[0]["what"] and "--editor" in asked4[0]["command"], asked4)
    be4.trustAnswer(False)
    be4.openFile(str(other / "b.gd"), True, -1, 0)
    ok("…said no: not asked again on the next file, and nothing started", len(asked4) == 1 and not helpers(be4, "GDScript"))
    from forge_qml import build_qt as hb2
    b = hb2.Builder(trust=lambda what, cmd, retry: asked4.append({"what": what, "command": cmd}) and False)
    b.set_root(other)
    b.refresh()
    b.run("godot:import")
    ok("the build's Godot tasks ask the same question (an import runs the project's code)", b._proc is None and asked4[-1]["command"] == hb2.godot_trust_text(other))
    os.environ.pop("HUGINN_GODOT")
import huginn_lsp_tcp as tcp2  # noqa: E402
import socket as _s  # noqa: E402
sk = _s.socket(); sk.bind(("127.0.0.1", 0)); sk.listen(1)
someone = subprocess.Popen(["sleep", "30"])
ok("the helper's port is checked to be the helper's own (not another program that took it)",
   tcp2.listener_is(sk.getsockname()[1], os.getpid()) and not tcp2.listener_is(sk.getsockname()[1], someone.pid))
someone.kill(); sk.close()
game3 = Path(home) / "old"
game3.mkdir()
(game3 / "project.godot").write_text("config_version=4\n")
(game3 / "a.gd").write_text("extends Node\n")
be3 = hc.Code()
be3.openFolder(str(game3))
be3.openFile(str(game3 / "a.gd"), True, -1, 0)
trusting(be3)
ok("a Godot 3 project still asks for its editor (Godot 3 has no windowless helper)", be3._client_for(be3._docs[-1]) is None
   and "open the project in Godot" in be3._server_note.get("GDScript", ""), be3._server_note)

r = subprocess.run([sys.executable, "-W", "ignore", __file__, SRC, "--window"], capture_output=True, text=True, timeout=300)
last = (r.stdout.strip().splitlines() or [""])[-1]
for line in r.stdout.splitlines():
    if line.startswith("FAIL"):
        print(line)
try:
    wp, wf = int(last.split()[0]), int(last.split()[2])
except (ValueError, IndexError):
    wp, wf = 0, 1
    print("FAIL the window part didn't finish", r.stdout[-800:], r.stderr[-1500:])
passed, failed = passed + wp, failed + wf + (1 if r.returncode and not wf else 0)
print(f"{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
