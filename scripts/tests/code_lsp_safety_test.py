#!/usr/bin/env python3
"""Forge and what language helpers may do (safety audit F05 and F06). A made-up helper asks, unasked, for changes
(workspace/applyEdit): to a file outside the project (not made, and it's told "not applied"), to one inside (made,
as an unsaved tab, never straight to disk), through a link or ".." that leads out (refused), and to an open file that
changed on disk since its tab read it (refused). Changes Forge makes itself for a rename are written only inside the
project, only with the earlier version kept (not over 2 MB), and not over a file that changed meanwhile. Then Godot's
port: what listens there is spoken to only if it's yours. Temporary home and project folders only.
Usage: code_lsp_safety_test.py <kit root>   (QT_QPA_PLATFORM=offscreen; not as root)"""
import json, os, socket, sys, tempfile, textwrap, time
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("not as root")
home = tempfile.mkdtemp(prefix="lspsafe-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache", XDG_DATA_HOME=home + "/data",
                  QT_QPA_PLATFORM="offscreen", HUGINN_SHOT_DELAY="900000")
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
sys.path[:0] = [SRC + "/apps", SRC + "/shell"]
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
app = QGuiApplication([])
import huginn_code as hc  # noqa: E402
import huginn_code_more as more  # noqa: E402
import huginn_lsp_tcp as tcp  # noqa: E402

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


# ================================================================================ a made-up helper that asks for changes
ASK = Path(home) / "ask"
ASK.mkdir()
FAKE = Path(home) / "fakelsp.py"
FAKE.write_text(textwrap.dedent('''
    import json, os, sys, threading, time
    ASK = sys.argv[1]
    lock = threading.Lock()
    def read():
        head = b""
        while not head.endswith(b"\\r\\n\\r\\n"):
            c = sys.stdin.buffer.read(1)
            if not c:
                os._exit(0)
            head += c
        n = int([l for l in head.split(b"\\r\\n") if l.lower().startswith(b"content-length")][0].split(b":")[1])
        return json.loads(sys.stdin.buffer.read(n))
    def send(msg):
        body = json.dumps(msg).encode()
        with lock:
            sys.stdout.buffer.write(b"Content-Length: %d\\r\\n\\r\\n" % len(body) + body)
            sys.stdout.buffer.flush()
    def asker():
        sent = set()
        while True:
            for f in sorted(os.listdir(ASK)):
                if f.endswith(".json") and f not in sent:
                    sent.add(f)
                    with open(os.path.join(ASK, f)) as fh:
                        edit = json.load(fh)
                    send({"jsonrpc": "2.0", "id": 1000 + int(f[:-5]), "method": "workspace/applyEdit", "params": {"edit": edit}})
            time.sleep(0.05)
    threading.Thread(target=asker, daemon=True).start()
    while True:
        m = read()
        meth, rid = m.get("method"), m.get("id")
        if meth is None and isinstance(rid, int) and rid >= 1000:            # Forge's answer to a change asked for
            with open(os.path.join(ASK, "%d.reply" % (rid - 1000)), "w") as fh:
                json.dump(m.get("result"), fh)
        elif meth == "initialize":
            send({"jsonrpc": "2.0", "id": rid, "result": {"capabilities": {"textDocumentSync": 1}}})
        elif meth == "shutdown":
            send({"jsonrpc": "2.0", "id": rid, "result": None})
        elif meth == "exit":
            os._exit(0)
        elif rid is not None:
            send({"jsonrpc": "2.0", "id": rid, "result": None})
'''))
info = list(hc.LANGS["Python"])
info[5] = [[sys.executable, str(FAKE), str(ASK)]]
hc.LANGS["Python"] = tuple(info)

proj = Path(home) / "proj"
(proj / "sub").mkdir(parents=True)
outside = Path(home) / "outside"
outside.mkdir()
secret = outside / "secret.txt"
SECRET = "keep me\n"
secret.write_text(SECRET)
(proj / "main.py").write_text("count = 1\nprint(count)\n")
(proj / "other.py").write_text("value = 2\n")
(proj / "link.txt").symlink_to(secret)                                  # a link in the project to a file outside it
(proj / "out").symlink_to(outside, target_is_directory=True)           # …and to a folder outside it

def trusting(be):
    """Forge asks before a folder's language helpers first start: the answer is yes."""
    if getattr(be, "_lsp_trust_wait", None):
        be.trustAnswer(True)


def helpers(be, lang):
    """The helpers Forge has running for a language, in any folder."""
    return [c for k, c in be._servers.items() if c and (k == lang or k[1] == lang)]


be = hc.Code()
be.openFolder(str(proj))
be.openFile(str(proj / "main.py"), True, -1, 0)
trusting(be)
said = []
be.said.connect(lambda text, bad: said.append(text))
d = next(x for x in be._docs if x.path.endswith("main.py"))
c = be._client_for(d)
ok("the made-up helper starts", wait(lambda: c is not None and c.up, 15))

asked = [0]


def ask(edit):
    """The helper asks for this change, unasked: what Forge answered (None if it didn't)."""
    asked[0] += 1
    n = asked[0]
    (ASK / f"{n}.json").write_text(json.dumps(edit))
    reply = ASK / f"{n}.reply"
    wait(reply.exists, 10)
    spin(100)
    return json.loads(reply.read_text()) if reply.exists() else None


def put(uri, text="HACKED\n"):
    return {"changes": {uri: [{"range": {"start": {"line": 0, "character": 0}, "end": {"line": 0, "character": 0}}, "newText": text}]}}


def applied(r):
    return isinstance(r, dict) and r.get("applied") is True


# ---- outside the project: not written, and the helper is told so
r = ask(put(secret.as_uri()))
ok("a change to a file outside the project isn't made", secret.read_text() == SECRET, secret.read_text())
ok("…and the helper is told it wasn't (applied: false)", isinstance(r, dict) and r.get("applied") is False, r)
ok("…and isn't opened in a tab either", not any(x.path == str(secret) for x in be._docs))

# ---- inside the project: made, as an unsaved tab (nothing written without you saving)
r = ask(put((proj / "other.py").as_uri(), "# fixed\n"))
tab = next((x for x in be._docs if x.path == str((proj / "other.py").resolve())), None)
ok("a change to a closed file inside the project is made", applied(r) and tab is not None and tab.text.startswith("# fixed\n"), (r, tab and tab.text))
ok("…as an unsaved tab: the file on disk isn't written until you save", (proj / "other.py").read_text() == "value = 2\n" and tab is not None and tab.dirty)
r = ask(put(d.uri, "# top\n"))
ok("a change to an open file inside the project is made in its tab", applied(r) and d.text.startswith("# top\n"), (r, d.text[:30]))

# ---- links and ".." that lead out of the project
r = ask(put((proj / "link.txt").as_uri()))
ok("a link in the project to a file outside it: refused", not applied(r) and secret.read_text() == SECRET, r)
r = ask(put((proj / "out" / "secret.txt").as_uri()))
ok("a linked folder that leads outside: refused", not applied(r) and secret.read_text() == SECRET, r)
r = ask(put("file://" + str(proj) + "/sub/../../outside/secret.txt"))
ok("a path with .. that leads outside: refused", not applied(r) and secret.read_text() == SECRET, r)
ok("nothing outside the project ended up in a tab", not any(os.path.realpath(x.path) == str(secret.resolve()) for x in be._docs),
   [x.path for x in be._docs])

# ---- some inside, some outside: none of it is made
before = tab.text if tab else ""
r = ask({"changes": {(proj / "other.py").as_uri(): put("x")["changes"]["x"], secret.as_uri(): put("x")["changes"]["x"]}})
ok("a change partly outside the project isn't made at all, and says so", not applied(r) and tab is not None and tab.text == before and secret.read_text() == SECRET, r)

# ---- creating, renaming or deleting files: not made, not claimed
r = ask({"documentChanges": [{"kind": "create", "uri": (proj / "new.py").as_uri()}]})
ok("a change that would create a file isn't claimed as made", not applied(r) and not (proj / "new.py").exists(), r)

# ---- an open file that changed on disk since its tab read it
d.text = d.text + "# mine, unsaved\n"                                   # (unsaved work in the tab, so it isn't read again)
(proj / "main.py").write_text("changed elsewhere\n")
st = os.stat(proj / "main.py")
os.utime(proj / "main.py", (st.st_atime, st.st_mtime + 30))
mine = d.text
r = ask(put(d.uri, "# from the helper\n"))
ok("a change to a file that changed on disk since it was read is refused", not applied(r) and d.text == mine
   and (proj / "main.py").read_text() == "changed elsewhere\n", (r, d.text[:40]))
ok("Forge says why a change wasn't made", any("outside the open project" in s for s in said) and any("changed on disk" in s for s in said), said[-4:])

# ================================================================================ changes Forge writes itself (rename)
(proj / "closed.py").write_text("old_name = 1\n")
n = be.apply_edits({str(proj / "closed.py"): put("x", "new_name = 1\n")["changes"]["x"]})
ok("a rename's change to a closed file in the project is written", n == 1 and (proj / "closed.py").read_text().startswith("new_name = 1\n") and getattr(be, "_edits_all", None) is True,
   (proj / "closed.py").read_text())
ok("…with what it held kept in its earlier versions first", any(more.history_list(str((proj / "closed.py").resolve()))))
n = be.apply_edits({str(secret): put("x")["changes"]["x"]})
ok("a rename's change outside the project isn't written", n == 0 and secret.read_text() == SECRET and getattr(be, "_edits_all", None) is False)
n = be.apply_edits({str(proj / "sub" / ".." / ".." / "outside" / "secret.txt"): put("x")["changes"]["x"]})
ok("…nor through ..", n == 0 and secret.read_text() == SECRET)
big = proj / "big.txt"
big.write_text(("x" * 99 + "\n") * 22000)                                # 2.2 MB: no earlier version can be kept
n = be.apply_edits({str(big): put("x")["changes"]["x"]})
ok("a file too big to keep an earlier version of isn't written", n == 0 and not big.read_text().startswith("HACKED") and getattr(be, "_edits_all", None) is False)
keep = getattr(more, "history_kept", more.history_keep)


def meanwhile(path, text):                                               # someone changes the file while Forge works on it
    ok_ = keep(path, text)
    with open(path, "a") as fh:
        fh.write("# theirs\n")
    return ok_


more.history_kept = meanwhile
n = be.apply_edits({str(proj / "closed.py"): put("x", "# rename\n")["changes"]["x"]})
more.history_kept = keep
ok("a closed file that changed on disk while it was read isn't written over", n == 0 and (proj / "closed.py").read_text().endswith("# theirs\n")
   and "# rename" not in (proj / "closed.py").read_text())

# ================================================================================ Godot's port
mine_of = getattr(tcp, "listener_mine", None)
ok("there is a check of who owns a port's listener", callable(mine_of))
lsn = socket.socket()
lsn.bind(("127.0.0.1", 0))
lsn.listen(4)
lsn.setblocking(False)
port = lsn.getsockname()[1]
ok("a listener you started is yours", callable(mine_of) and mine_of(port))
real_uid = os.getuid
os.getuid = lambda: real_uid() + 4242                                    # as if another user owned it
ok("a listener another user owns isn't", callable(mine_of) and not mine_of(port))
os.getuid = real_uid
free = tcp.free_port()
ok("a port nothing listens on isn't trusted", callable(mine_of) and not mine_of(free))

def heard(secs=0.3) -> bytes:
    """What was sent to the listener (a bare "is anyone there?" connection sends nothing)."""
    got, end = b"", time.monotonic() + secs
    while time.monotonic() < end:
        spin(50)
        try:
            conn = lsn.accept()[0]
        except BlockingIOError:
            continue
        conn.settimeout(0.5)
        try:
            got += conn.recv(65536)
        except OSError:
            pass
        conn.close()
    return got


# the bridge on its own refuses a listener that isn't yours, before speaking to it
if callable(mine_of):
    tcp.listener_mine = lambda p: False
argv = sys.argv
sys.argv = ["huginn_lsp_tcp.py", "127.0.0.1", str(port)]
code = tcp.main() if callable(mine_of) else 0
sys.argv = argv
tcp.listener_mine = mine_of
ok("the bridge doesn't speak to a listener that isn't yours", code == 1 and heard() == b"", code)

# Forge, with a GDScript file open and something not yours on Godot's port: no helper, and it says why
gd = list(hc.LANGS["GDScript"])
gd[5] = [[gd[5][0][0], gd[5][0][1], "127.0.0.1", str(port)]]
hc.LANGS["GDScript"] = tuple(gd)
tcp.listener_mine = lambda p: False
(proj / "player.gd").write_text("extends Node\n")
said.clear()
be.openFile(str(proj / "player.gd"), True, -1, 0)
spin(1500)
tcp.listener_mine = mine_of
ok("Forge doesn't speak to a Godot port that isn't yours", not helpers(be, "GDScript"), helpers(be, "GDScript"))
ok("…and says so in plain words", any("isn't yours" in s for s in said) and "isn't trusted" in be._server_note.get("GDScript", ""), (said, be._server_note.get("GDScript")))
ok("…and nothing of yours is sent to it", heard(2.0) == b"")
lsn.close()

for cl in list(be._servers.values()):
    if cl:
        cl.stop()
print(f"{passed} passed, {failed} failed")
sys.exit(1 if failed or passed < 20 else 0)
