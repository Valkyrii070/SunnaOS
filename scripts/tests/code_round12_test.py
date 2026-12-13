#!/usr/bin/env python3
"""Code, round twelve: Huginn AI across the project. Against a stand-in AI service (OpenAI's API, streaming, on
localhost) that looks at files the way a model would: what's sent with a question (and what never is), looking with
READ / FIND / LIST, the changes it offers file by file (placed exactly, or with the spaces at line ends and the
indentation not counting, else said so), putting them in as unsaved changes (what you typed meanwhile kept), a new
file, refusals (outside the project, .git, secrets), follow-ups, Stop, a new conversation, Huginn AI off; then the
panel in the real window. Usage: code_round12_test.py <kit root>   (not as root)"""
import json, os, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("not as root: this test writes and removes files")
home = tempfile.mkdtemp(prefix="code12-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache", XDG_DATA_HOME=home + "/data",
                  QT_QPA_PLATFORM="offscreen", HUGINN_SHOT_DELAY="900000", NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
sys.path[:0] = [SRC + "/apps", SRC + "/shell"]

passed = failed = 0


def ok(what, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok  ", what)
    else:
        failed += 1
        print("FAIL", what, str(extra)[:700], flush=True)


# ---------------------------------------------------------------- the stand-in service
class Service:
    """Replies come from `script`: a function of the messages asked with, giving the reply's text."""
    def __init__(self):
        self.asked, self.script, self.delay = [], (lambda msgs: "Hello."), 0.0
        svc = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):                                    # noqa: N802
                body = json.dumps({"data": [{"id": "stand-in"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):                                   # noqa: N802
                req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                svc.asked.append(req)
                text = svc.script(req["messages"])
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                try:
                    for k in range(0, len(text), 40):
                        if svc.delay:
                            time.sleep(svc.delay)
                        piece = json.dumps({"choices": [{"delta": {"content": text[k:k + 40]}}]})
                        self.wfile.write(f"data: {piece}\n\n".encode())
                        self.wfile.flush()
                    self.wfile.write(b"data: [DONE]\n\n")
                except (BrokenPipeError, ConnectionResetError):
                    pass
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.http.server_address[1]}/v1"


svc = Service()
cfgdir = Path(home) / "config" / "huginn"
cfgdir.mkdir(parents=True)
(cfgdir / "ai.json").write_text(json.dumps({"enabled": True, "provider": "custom", "custom": {"url": svc.url}, "models": {"custom": "stand-in"}}))

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtGui import QGuiApplication
UI = len(sys.argv) > 2 and sys.argv[2] == "ui"        # (the second run: the real window, which makes its own application)
app = None if UI else QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
import huginn_code as hc
import huginn_code_ai as hca


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def wait(cond, secs=15.0):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if cond():
            return True
        spin(30)
    return cond()


outside = Path(home) / "elsewhere.py"


def last_user(msgs):
    return [m["content"] for m in msgs if m["role"] == "user"][-1]


def script(msgs):
    u = last_user(msgs)
    if "The question:" in u and "clamp" in u and "=== " not in u:
        return "READ app/util.py\nREAD .env\nFIND clamp"
    if "=== app/util.py" in u:
        return ("clamp let a number through when lo > hi. I've made it swap them, and run() uses it as before.\n\n"
                "app/util.py\n<<<<<<< SEARCH\ndef clamp(v, lo, hi):\n    return max(lo, min(v, hi))\n=======\ndef clamp(v, lo, hi):\n    if lo > hi:\n        lo, hi = hi, lo\n    return max(lo, min(v, hi))\n>>>>>>> REPLACE\n\n"
                "app/main.py\n<<<<<<< SEARCH\ndef run(n):\n=======\ndef run(n: int) -> int:\n>>>>>>> REPLACE\n\n"
                "tests/test_util.py\n<<<<<<< SEARCH\n=======\nfrom app.util import clamp\n\n\ndef test_swapped():\n    assert clamp(5, 10, 0) == 5\n>>>>>>> REPLACE\n\n"
                f"{outside}\n<<<<<<< SEARCH\nx = 1\n=======\nx = 2\n>>>>>>> REPLACE\n\n"
                ".git/config\n<<<<<<< SEARCH\n[core]\n=======\n[core]\n  bad = 1\n>>>>>>> REPLACE\n\n"
                "README.md\n<<<<<<< SEARCH\n# Not what it says\n=======\n# Demo app\n>>>>>>> REPLACE\n")
    return "I don't know."


def backend_checks():
    # ---------------------------------------------------------------- reading what a model says
    P = hca.parse_answer
    said, edits = P("Done: see below.\n\n```python\napp/main.py\n<<<<<<< SEARCH\nx = 1\n=======\nx = 2\n>>>>>>> REPLACE\n```\n\n**`app/new.py`**\n<<<<<<< SEARCH\n=======\nprint('hi')\n>>>>>>> REPLACE\n")
    ok("an answer's words and its changes are told apart (code fences, bold and backticks round a name taken off)",
       said == "Done: see below." and edits == [("app/main.py", "x = 1", "x = 2"), ("app/new.py", "", "print('hi')")], (said, edits))
    ok("an answer cut short keeps the blocks that were whole", P("a.py\n<<<<<<< SEARCH\nq\n=======\nr\n>>>>>>> REPLACE\nb.py\n<<<<<<< SEARCH\nq\n===")[1] == [("a.py", "q", "r")])
    C = hca.commands_in
    ok("a reply that only looks: READ, READ with lines, FIND, LIST", C("READ app/main.py\nREAD app/util.py 10-40\nFIND parse_args\nLIST app") ==
       [("READ", "app/main.py"), ("READ", "app/util.py 10-40"), ("FIND", "parse_args"), ("LIST", "app")])
    ok("…and one that says a few words first, as models do, is looking too", C("Let me look at it.\nREAD app/main.py\nFIND clamp") == [("READ", "app/main.py"), ("FIND", "clamp")])
    ok("…but an answer that mentions reading, or has changes in it, is an answer", C("Read the docs first.\nThe answer is READ the docs.") == []
       and C("Done.\nREAD app/x.py\napp/x.py\n<<<<<<< SEARCH\na\n=======\nb\n>>>>>>> REPLACE") == [])
    pl = hca.place
    src = "def f(a):\n    if a:\n        return 1   \n    return 0\n"
    ok("placed exactly where it is", pl(src, "    return 0", "    return -1") == src.replace("return 0", "return -1"))
    ok("…or with spaces at line ends not counting", pl(src, "    if a:  \n        return 1", "    if a:\n        return 2") == "def f(a):\n    if a:\n        return 2\n    return 0\n")
    ok("…or the indentation not counting, the new lines indented as the file's are", pl(src, "if a:\n    return 1", "if a and a > 0:\n    return 1") == "def f(a):\n    if a and a > 0:\n        return 1\n    return 0\n")
    ok("…and not at all when it isn't there", pl(src, "return 7", "x") is None and pl(src, "", "x") is None)

    # ---------------------------------------------------------------- a project, and a conversation
    proj = Path(home) / "proj"
    (proj / "app").mkdir(parents=True)
    (proj / "app" / "main.py").write_text("from app.util import clamp\n\n\ndef run(n):\n    return clamp(n, 0, 10)\n")
    (proj / "app" / "util.py").write_text("def clamp(v, lo, hi):\n    return max(lo, min(v, hi))\n")
    (proj / ".env").write_text("API_TOKEN=hunter2-very-secret\n")
    (proj / "README.md").write_text("# Demo\n")
    outside.write_text("x = 1\n")

    c = hc.Code()
    c._client_for = lambda *a, **k: None                          # (no language helpers: their answers aren't what's tested)
    c.openFolder(str(proj))
    spin(200)
    c.openFile(str(proj / "app" / "main.py"))
    spin(100)
    pa = c.project
    i_main = next(k for k, t in enumerate(c.tabs) if t["name"] == "main.py")


    svc.script = script
    pa.ask("Is clamp right when lo is bigger than hi?", {"tab": i_main, "line": 3, "selected": ""})
    ok("asking: it's busy, and the question shows", pa.busy and pa.entries[0] == {"kind": "you", "text": "Is clamp right when lo is bigger than hi?"})
    ok("…and it answers", wait(lambda: not pa.busy, 20), pa.entries)
    first = svc.asked[0]["messages"]
    sys_text, q_text = first[0]["content"], last_user(first)
    ok("what's sent with the question: how to look and how to answer, the project's files by name, the open file and where the cursor is",
       "READ path" in sys_text and "<<<<<<< SEARCH" in sys_text and "app/util.py" in q_text and "app/main.py" in q_text and "def run(n):" in q_text and "line 4" in q_text, q_text[:400])
    ok("…and never what's in .env (its name only)", ".env" in q_text and "hunter2" not in json.dumps(svc.asked))
    second = last_user(svc.asked[1]["messages"])
    ok("it looked: the file it asked for came back whole; .env was refused; FIND found clamp where it is",
       "=== app/util.py\ndef clamp(v, lo, hi):" in second and ".env: left out" in second and "app/main.py:1: from app.util import clamp" in second, second[:600])
    kinds = [e["kind"] for e in pa.entries]
    ok("the panel shows what it looked at, the answer, what was sent where, and that there are changes",
       kinds == ["you", "look", "look", "look", "answer", "sent", "changes"] and pa.entries[1]["text"] == "Read app/util.py", pa.entries)
    ok("…the answer without its blocks", pa.entries[4]["text"].startswith("clamp let a number through") and "<<<<<<<" not in pa.entries[4]["text"])
    ok("…and what went to the service: the question, the file names, the open file and what it read (not .env)",
       pa.entries[5]["text"].startswith("Sent to Another service: your question, the names of its files") and "app/util.py" in pa.entries[5]["text"] and ".env" not in pa.entries[5]["text"], pa.entries[5])
    props = pa.proposals
    by = {p["rel"]: p for p in props}
    ok("six changes offered, one per file", len(props) == 6, [(p["rel"], p["state"]) for p in props])
    ok("app/util.py: waiting, 2 lines added", by["app/util.py"]["state"] == "waiting" and by["app/util.py"]["added"] == 2 and by["app/util.py"]["removed"] == 0, by["app/util.py"])
    ok("tests/test_util.py: a new file", by["tests/test_util.py"]["isNew"] and by["tests/test_util.py"]["state"] == "waiting")
    refused = [p for p in props if p["state"] == "failed" and "Outside the project" in p["why"]]
    ok("a file outside the project and one in .git: refused, and said so", len(refused) == 2 and str(outside) in [p["rel"] for p in refused], [(p["rel"], p["why"]) for p in props])
    ok("README.md: its change doesn't match the file, so it isn't offered to put in, and says so", by["README.md"]["state"] == "failed" and "don't match" in by["README.md"]["why"])
    rows = pa.reviewRows([p["rel"] for p in props].index("app/util.py"))
    ok("looking at one file's change: Code's diff, the lines added", any(r["kind"] == "add" and "lo, hi = hi, lo" in r["text"] for r in rows) and not any(r["kind"] == "del" for r in rows), rows[:6])
    rows = pa.reviewRows([p["rel"] for p in props].index("README.md"))
    ok("…one that doesn't match shows what it wanted (to copy from)", rows[0]["kind"] == "hunk" and any("# Demo app" in r["text"] for r in rows))
    # meanwhile, the person types in main.py
    c.edit(i_main, c.textOf(i_main) + "\n# mine\n")
    k_main = [p["rel"] for p in props].index("app/main.py")
    ok("putting one file's change in", pa.apply(k_main) == "" and pa.proposals[k_main]["state"] == "applied")
    ok("…placed in the file as it is now: what was typed meanwhile is kept", c.textOf(i_main).startswith("from app.util import clamp\n\n\ndef run(n: int) -> int:") and c.textOf(i_main).endswith("# mine\n"), c.textOf(i_main))
    ok("…as an unsaved change: nothing written yet", c._docs[i_main].dirty and (proj / "app" / "main.py").read_text().startswith("from app.util import clamp\n\n\ndef run(n):"))
    ok("…and doing it again does nothing", pa.apply(k_main) != "" and c.textOf(i_main).count("-> int") == 1)
    k_readme = [p["rel"] for p in props].index("README.md")
    pa.discard([p["rel"] for p in props].index("tests/test_util.py"))
    ok("leaving one: it's marked so, and nothing happens to it", pa.proposals[[p["rel"] for p in props].index("tests/test_util.py")]["state"] == "left" and not (proj / "tests").exists())
    said_all = pa.applyAll()
    ok("Apply All: the rest that can go in (util.py, opened for it), and says what didn't", "Put in 1 file" in said_all and "Not put in" not in said_all, said_all)
    i_util = next(k for k, t in enumerate(c.tabs) if t["name"] == "util.py")
    ok("…util.py now open with its change, unsaved", "lo, hi = hi, lo" in c.textOf(i_util) and c._docs[i_util].dirty and "lo, hi = hi" not in (proj / "app" / "util.py").read_text())
    ok("…README.md untouched, outside.py and .git never", (proj / "README.md").read_text() == "# Demo\n" and outside.read_text() == "x = 1\n" and pa.proposals[k_readme]["state"] == "failed")

    # ---------------------------------------------------------------- a follow-up, a new file, looking too long, Stop, a new conversation


    def script2(msgs):
        u = last_user(msgs)
        if "The question: Add a test" in u:
            return "tests/test_util.py\n<<<<<<< SEARCH\n=======\nfrom app.util import clamp\n\n\ndef test_swapped():\n    assert clamp(5, 10, 0) == 5\n>>>>>>> REPLACE"
        return "?"


    svc.script = script2
    n_asked = len(svc.asked)
    pa.ask("Add a test for that.", {"tab": i_util, "line": 0, "selected": "lo, hi"})
    wait(lambda: not pa.busy, 20)
    fu = svc.asked[n_asked]["messages"]
    ok("a follow-up carries the conversation before it (the question and the answer)", any(m["role"] == "assistant" and "clamp let a number through" in m["content"] for m in fu)
       and any(m["role"] == "user" and "Is clamp right" in m["content"] for m in fu), [m["role"] for m in fu])
    ok("…and what's selected goes with it", "Selected in it:\nlo, hi" in last_user(fu))
    k_new = [p["rel"] for p in pa.proposals].index("tests/test_util.py")
    ok("a new file: put in, made on disk and opened", pa.apply(k_new) == "" and (proj / "tests" / "test_util.py").read_text().startswith("from app.util import clamp")
       and any(t["name"] == "test_util.py" for t in c.tabs))
    svc.script = lambda msgs: "READ app/main.py" if "answer now" not in last_user(msgs) else "Here's what I have: nothing to change."
    n_asked = len(svc.asked)
    pa.ask("Keep looking", {"tab": i_main, "line": 0})
    wait(lambda: not pa.busy, 30)
    ok("a model that only looks is told to answer after six rounds, and does", len(svc.asked) - n_asked == 8 and pa.entries[-1]["kind"] in ("answer", "sent") and
       any(e["kind"] == "answer" and "nothing to change" in e["text"] for e in pa.entries), (len(svc.asked) - n_asked, pa.entries[-3:]))
    svc.script, svc.delay = (lambda msgs: "word " * 400), 0.05
    pa.ask("Write a lot", {"tab": i_main, "line": 0})
    ok("while it writes, the words show as they come", wait(lambda: pa.live.startswith("word word"), 10), pa.live[:40])
    pa.stop()
    ok("Stop: it stops, and says so", wait(lambda: not pa.busy, 10) and pa.entries[-1] == {"kind": "trouble", "text": "Stopped."}, pa.entries[-1:])
    svc.delay = 0
    pa.clear()
    ok("a new conversation: nothing shown, nothing remembered, nothing waiting", pa.entries == [] and pa._history == [] and pa.proposals == [])
    cfg = json.loads((cfgdir / "ai.json").read_text())
    (cfgdir / "ai.json").write_text(json.dumps(dict(cfg, enabled=False)))
    n_asked = len(svc.asked)
    pa.ask("Anything?", {"tab": i_main, "line": 0})
    ok("Sunna AI off: it says where to turn it on, and nothing is sent", pa.entries[-1]["kind"] == "trouble" and "Settings › AI" in pa.entries[-1]["text"] and len(svc.asked) == n_asked)
    (cfgdir / "ai.json").write_text(json.dumps(cfg))
    pa.clear()



# ---------------------------------------------------------------- the panel, in the real window
import huginn_app as ha
from PySide6.QtCore import qInstallMessageHandler
said_qml = []
qInstallMessageHandler(lambda kind, ctx, msg: said_qml.append(msg) if "qml" in msg.lower() and ("Error" in msg or "TypeError" in msg or "ReferenceError" in msg or "binding loop" in msg.lower()) else None)


def walk(item):
    yield item
    for k in item.childItems():
        yield from walk(k)


def ui(engine):
    global failed
    try:
        root = engine.rootObjects()[0]
        be = engine.rootContext().contextProperty("Backend")
        top = root.contentItem()

        def find(name):
            return next((it for it in walk(top) if it.objectName() == name), None)
        tool = find("rail-ai")
        ok("the rail has Sunna AI's tool when it's on", tool is not None and tool.isVisible())
        root.setProperty("panel", "ai")
        root.setProperty("side", True)
        spin(200)
        panel = find("askPanel")
        ok("its panel opens, with a box to ask in and what it runs on", panel is not None and panel.isVisible() and find("askBox") is not None and "Another service" in be.project.where, be.project.where)
        svc.script = script
        root.askProject("Is clamp right when lo is bigger than hi?")
        ok("asked from the window: answered, with the changes listed under it", wait(lambda: not be.project.busy and len(be.project.proposals) == 6, 20))
        spin(300)
        rows = [it for it in walk(top) if it.objectName() == "proposalRow" and it.isVisible()]
        ok("…one row per file, saying what each change does to it", len(rows) == 6, len(rows))
        root.reviewProposal(0)
        spin(200)
        sheet = root.property("sheet")
        ok("a row opens its change in Code's diff view, with Put In and Leave It", sheet is not None and sheet.toVariant()["kind"] == "diff" and find("putInBtn") is not None and find("putInBtn").isVisible())
        root.setProperty("sheet", None)
        ok("no QML complaints", not said_qml, said_qml[:4])
    except Exception:
        import traceback
        traceback.print_exc()
        failed += 1
    QGuiApplication.instance().quit()


class Engine(ha.QQmlApplicationEngine):
    def load(self, *a):
        super().load(*a)
        QTimer.singleShot(900, lambda: ui(self))


if UI:
    proj = Path(home) / "proj"
    (proj / "app").mkdir(parents=True)
    (proj / "app" / "main.py").write_text("from app.util import clamp\n\n\ndef run(n):\n    return clamp(n, 0, 10)\n")
    (proj / "app" / "util.py").write_text("def clamp(v, lo, hi):\n    return max(lo, min(v, hi))\n")
    (proj / "README.md").write_text("# Demo\n")
    ha.QQmlApplicationEngine = Engine
    sys.argv = ["huginn_app.py", "code", str(proj), "--shot", os.path.join(home, "shot.png")]
    try:
        ha.main()
    except SystemExit:
        pass
    if passed + failed == 0:                                       # (the window never came up: a QML error, say)
        print("FAIL the window didn't load")
        failed += 1
    print(f"{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)
backend_checks()
import subprocess
again = subprocess.run([sys.executable, __file__, SRC, "ui"], capture_output=True, text=True)
for line in again.stdout.splitlines():
    if line.startswith(("ok  ", "FAIL")):
        print(line)
        passed, failed = (passed + 1, failed) if line.startswith("ok") else (passed, failed + 1)
if again.returncode not in (0, 1) or "passed," not in again.stdout:
    failed += 1
    print("FAIL the window's run ended badly", again.stderr[-800:])
print(f"{passed} passed, {failed} failed")
sys.exit(1 if failed or passed < 40 else 0)
