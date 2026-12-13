#!/usr/bin/env python3
"""Studio version control: Git LFS (large files, and locks) and Perforce, in Forge and Files.

Git LFS is the real git-lfs, talking to a stand-in LFS server on 127.0.0.1 written here (the batch API for uploads and
downloads, and the locking API; who's asking is an X-Who header each clone sends). Two people, astrid and bob, each
with a clone of one repository. Perforce is a stand-in p4 (fake_p4.py) with one depot and two workspaces.
Usage: code_round14_test.py <kit root>   (not as root)"""
import hashlib, json, os, subprocess, sys, tempfile, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("not as root")
home = tempfile.mkdtemp(prefix="code14-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache", XDG_DATA_HOME=home + "/data", QT_QPA_PLATFORM="offscreen",
                  HUGINN_SHOT_DELAY="900000", NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost", GIT_TERMINAL_PROMPT="0",
                  GIT_AUTHOR_NAME="Astrid Berg", GIT_AUTHOR_EMAIL="astrid@example.com", GIT_COMMITTER_NAME="Astrid Berg", GIT_COMMITTER_EMAIL="astrid@example.com")
for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
    os.environ.pop(k, None)
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
sys.path[:0] = [SRC + "/apps", SRC + "/shell"]
UI = len(sys.argv) > 2 and sys.argv[2] == "ui"
passed = failed = 0


def ok(what, cond, extra=""):
    global passed, failed
    passed, failed = (passed + 1, failed) if cond else (passed, failed + 1)
    print("ok  " if cond else "FAIL", what, "" if cond else str(extra)[:600], flush=True)


# ---------------------------------------------------------------- a stand-in LFS server: objects, and locks
OBJECTS, LOCKS = {}, {}


class LFS(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/vnd.git-lfs+json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def who(self):
        return self.headers.get("X-Who", "nobody")

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def lock_json(self, l):
        return {"id": l["id"], "path": l["path"], "locked_at": l["at"], "owner": {"name": l["owner"]}}

    def do_POST(self):                                            # noqa: N802
        base = f"http://127.0.0.1:{self.server.server_address[1]}"
        path = self.path.split("?")[0].rstrip("/")
        req = json.loads(self.body() or b"{}")
        if path.endswith("/objects/batch"):
            out = []
            for o in req.get("objects", []):
                act = "upload" if req.get("operation") == "upload" else "download"
                if act == "download" and o["oid"] not in OBJECTS:
                    out.append(dict(o, error={"code": 404, "message": "Object does not exist"}))
                elif act == "upload" and o["oid"] in OBJECTS:
                    out.append(dict(o))
                else:
                    out.append(dict(o, authenticated=True, actions={act: {"href": f"{base}/objects/{o['oid']}"}}))
            return self.reply(200, {"transfer": "basic", "objects": out})
        if path.endswith("/locks/verify"):
            ours = [self.lock_json(l) for l in LOCKS.values() if l["owner"] == self.who()]
            theirs = [self.lock_json(l) for l in LOCKS.values() if l["owner"] != self.who()]
            return self.reply(200, {"ours": ours, "theirs": theirs})
        if path.endswith("/unlock"):
            lid = path.split("/")[-2]
            l = LOCKS.get(lid)
            if not l:
                return self.reply(404, {"message": "Lock not found"})
            if l["owner"] != self.who() and not req.get("force"):
                return self.reply(403, {"message": f"{l['path']} is locked by {l['owner']}"})
            del LOCKS[lid]
            return self.reply(200, {"lock": self.lock_json(l)})
        if path.endswith("/locks"):
            have = next((l for l in LOCKS.values() if l["path"] == req.get("path")), None)
            if have:
                return self.reply(409, {"lock": self.lock_json(have), "message": "already created lock"})
            l = {"id": uuid.uuid4().hex[:8], "path": req.get("path"), "owner": self.who(), "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
            LOCKS[l["id"]] = l
            return self.reply(201, {"lock": self.lock_json(l)})
        self.reply(404, {"message": "no"})

    def do_GET(self):                                             # noqa: N802
        path = self.path.split("?")[0].rstrip("/")
        if "/objects/" in path:
            data = OBJECTS.get(path.rsplit("/", 1)[-1])
            if data is None:
                return self.reply(404, {"message": "Object does not exist"})
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if path.endswith("/locks"):
            from urllib.parse import parse_qs, urlparse
            q = parse_qs(urlparse(self.path).query)
            rows = [self.lock_json(l) for l in LOCKS.values() if not q.get("path") or l["path"] == q["path"][0]]
            return self.reply(200, {"locks": rows})
        self.reply(404, {"message": "no"})

    def do_PUT(self):                                             # noqa: N802
        oid = self.path.split("?")[0].rsplit("/", 1)[-1]
        data = self.body()
        if hashlib.sha256(data).hexdigest() != oid:
            return self.reply(422, {"message": "wrong object"})
        OBJECTS[oid] = data
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()


srv = ThreadingHTTPServer(("127.0.0.1", 0), LFS)
threading.Thread(target=srv.serve_forever, daemon=True).start()
LFS_URL = f"http://127.0.0.1:{srv.server_address[1]}/studio.git/info/lfs"


def git(folder, *args, who=None, env=None, check=True):
    e = dict(os.environ, **(env or {}))
    if who:
        e.update(GIT_AUTHOR_NAME=who.title(), GIT_COMMITTER_NAME=who.title())
    out = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, env=e)
    if check and out.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {out.stderr}")
    return out


import huginn_vcs as vcs

subprocess.run(["git", "lfs", "install", "--skip-repo"], capture_output=True)      # the smudge and clean filters, for this test's home
bare = Path(home) / "studio.git"
git(home, "init", "-q", "--bare", "-b", "main", str(bare))
astrid = Path(home) / "astrid" / "Arena"
astrid.mkdir(parents=True)
git(astrid, "init", "-q", "-b", "main")
git(astrid, "remote", "add", "origin", str(bare))
git(astrid, "config", "http.extraHeader", "X-Who: astrid")
(astrid / "Arena.uproject").write_text('{"FileVersion": 3, "EngineAssociation": "5.6"}\n')
(astrid / "Content").mkdir()
(astrid / "Content" / "Hero.uasset").write_bytes(b"\x9e\x2a\x83\xc1" + os.urandom(3000))
(astrid / "Content" / "Arena.umap").write_bytes(b"\x9e\x2a\x83\xc1" + os.urandom(5000))
(astrid / "Content" / "Splash.png").write_bytes(b"\x89PNG\r\n\x1a\n" + os.urandom(2000))
(astrid / "arena.level").write_text("spawn 0 0\nspawn 10 4\n")
(astrid / "boss.level").write_text("boss 5 5\n")
(astrid / "README.md").write_text("# Arena\n")
(astrid / ".lfsconfig").write_text(f"[lfs]\n\turl = {LFS_URL}\n\tlocksverify = false\n")

if not UI:
    # ---- what to suggest, read before anything is tracked
    ok("an Unreal project is recognised by its .uproject", vcs.project_kind(astrid) == "unreal")
    sug = {r["pattern"]: r for r in vcs.suggestions(astrid)}
    ok("suggested for it: .uasset and .umap first, lockable and ticked, with how many there are",
       list(sug)[:2] == ["*.uasset", "*.umap"] and sug["*.uasset"]["lockable"] and sug["*.uasset"]["on"] and sug["*.uasset"]["here"] == 1
       and sug["*.png"]["on"] and not sug["*.png"]["lockable"] and not sug["*.wav"]["on"], {k: v for k, v in list(sug.items())[:6]})
    ok("reading .gitattributes: LFS patterns and which are lockable", vcs.parse_gitattributes("# art\n*.psd filter=lfs diff=lfs merge=lfs -text lockable\n*.txt text\n*.png filter=lfs diff=lfs merge=lfs -text\n")
       == [{"pattern": "*.psd", "lockable": True}, {"pattern": "*.png", "lockable": False}])
    ok("reading git lfs ls-files: here, and only a pointer", vcs.parse_ls_files("4d7a2146cf * Content/Hero.uasset\n9a1b2c3d4e - Content/Arena.umap\n")
       == [{"path": "Content/Hero.uasset", "here": True}, {"path": "Content/Arena.umap", "here": False}])
    ok("a pattern Forge won't write is refused", "isn't a pattern" in vcs.lfs_setup(astrid, [{"pattern": "*.x\nfilter=evil", "lockable": False}]))

    # ---- Forge sets Git LFS up
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])

    def spin(ms=80):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def until(cond, ms=8000):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            if cond():
                return True
            spin(60)
        return cond()

    import huginn_code as hcode
    said = []
    c = hcode.Code()
    # (you, allowing the project's own commands when Forge shows them: .huginn-run, tasks and launch entries)
    c.askTrust.connect(lambda info, cc=c: cc.trustAnswer(True))
    c._client_for = lambda *a, **k: None
    c.said.connect(lambda t, bad: said.append((t, bad)))
    c.openFolder(str(astrid))
    spin(300)
    until(lambda: c.vcs["kind"] == "git")
    v = c.vcs
    ok("Forge: a Git repository without LFS says so, and offers to set it up", v["kind"] == "git" and v["lfs"]["installed"] and not v["lfs"]["on"], v["lfs"])
    rows = c.lfsSuggest()
    pick = [r for r in rows if r["on"]] + [{"pattern": "*.level", "lockable": True, "on": True}]
    why = c.setUpLfs(pick)
    attrs = (astrid / ".gitattributes").read_text()
    ok("set up: Git LFS's hooks in the repository, and the patterns tracked, lockable ones marked", why == "" and "*.uasset filter=lfs diff=lfs merge=lfs -text lockable" in attrs
       and "*.png filter=lfs diff=lfs merge=lfs -text\n" in attrs and "*.level filter=lfs diff=lfs merge=lfs -text lockable" in attrs
       and (astrid / ".git" / "hooks" / "pre-push").exists(), why or attrs)
    git(astrid, "add", "-A")
    git(astrid, "commit", "-q", "-m", "Arena: first blockout")
    push = git(astrid, "push", "-q", "origin", "main", check=False)
    ok("pushed: the large files went to the LFS server, small pointers to Git", push.returncode == 0 and len(OBJECTS) == 5
       and b"version https://git-lfs.github.com/spec/v1" in subprocess.run(["git", "-C", str(bare), "show", "main:Content/Hero.uasset"], capture_output=True).stdout, push.stderr)
    c.refreshGit()
    c._vcs_refresh(network=True, wait=True)
    v = c.vcs
    ok("Forge now says: Git LFS, 5 files, all here, lockable patterns, no locks yet", v["lfs"]["on"] and v["lfs"]["files"] == 5 and v["lfs"]["missing"] == 0 and v["lfs"]["lockable"]
       and v["locks"] == [] and v["lockWhy"] == "", v)

    # ---- bob clones without downloading the large files
    bob = Path(home) / "bob" / "Arena"
    bob.parent.mkdir()
    clone = subprocess.run(["git", "clone", "-q", str(bare), str(bob)], capture_output=True, text=True, env=dict(os.environ, GIT_LFS_SKIP_SMUDGE="1"))
    git(bob, "config", "http.extraHeader", "X-Who: bob")
    git(bob, "lfs", "install", "--local")
    info = vcs.lfs_info(bob)
    ok("a clone that skipped them: Forge knows which are only pointers", clone.returncode == 0 and info["files"] == 5 and sorted(info["missing"]) ==
       sorted(["Content/Hero.uasset", "Content/Arena.umap", "Content/Splash.png", "arena.level", "boss.level"]), info)
    why = vcs.lfs_download(bob, ["Content/Hero.uasset"])
    info = vcs.lfs_info(bob)
    ok("download one: it arrives, the same bytes", why == "" and (bob / "Content/Hero.uasset").read_bytes() == (astrid / "Content/Hero.uasset").read_bytes()
       and "Content/Hero.uasset" not in info["missing"] and len(info["missing"]) == 4, why or info)
    ok("download the rest", vcs.lfs_download(bob) == "" and vcs.lfs_info(bob)["missing"] == [] and (bob / "boss.level").read_text() == "boss 5 5\n")

    # ---- locks
    ok("which files are lockable, asked of Git", vcs.lockable(bob, ["boss.level", "README.md", "Content/Hero.uasset", "Content/Splash.png"]) == {"boss.level", "Content/Hero.uasset"})
    ok("bob locks boss.level", vcs.lfs_lock(bob, "boss.level") == "" and any(l["path"] == "boss.level" and l["owner"] == "bob" for l in LOCKS.values()), LOCKS)
    locks, why = vcs.lfs_locks(astrid)
    ok("astrid sees it: bob's, not hers", why == "" and locks.get("boss.level", {}).get("who") == "bob" and locks["boss.level"]["mine"] is False, (locks, why))
    ok("she can't lock it as well: said plainly", vcs.lfs_lock(astrid, "boss.level") == "Someone already has boss.level locked.", vcs.lfs_lock(astrid, "boss.level"))
    ok("…nor unlock it without breaking the lock", vcs.lfs_unlock(astrid, "boss.level") != "" and any(l["path"] == "boss.level" for l in LOCKS.values()))

    # Forge, astrid's side: the editor
    c._vcs_refresh(network=True, wait=True)
    c.openFile(str(astrid / "boss.level"))
    spin(200)
    i = next(k for k, t in enumerate(c.tabs) if t["name"] == "boss.level")
    t = c.tabs[i]
    ok("a file bob has locked opens read-only, saying who has it", t["readOnly"] and "Locked by bob" in t["why"] and t["vcs"] == {"kind": "lfs", "state": "blocked", "text": "Locked by bob"}, t)
    c.openFile(str(astrid / "arena.level"))
    spin(200)
    j = next(k for k, t in enumerate(c.tabs) if t["name"] == "arena.level")
    t = c.tabs[j]
    ok("a lockable file nobody has: editable, and the status bar says changing it locks it", not t["readOnly"] and t["vcs"]["state"] == "needs" and "changing it locks it" in t["vcs"]["text"], t)
    said.clear()
    c.edit(j, "spawn 0 0\nspawn 10 4\nspawn 20 8\n")
    ok("starting to change it locks it for you", until(lambda: any(l["path"] == "arena.level" and l["owner"] == "astrid" for l in LOCKS.values())) and
       until(lambda: ("Locked arena.level for you", False) in said), (LOCKS, said))
    until(lambda: c.tabs[j]["vcs"].get("state") == "mine")
    ok("…and says it's yours", c.tabs[j]["vcs"] == {"kind": "lfs", "state": "mine", "text": "Locked by you"}, c.tabs[j]["vcs"])
    ok("saved", c.save(j) == "" and (astrid / "arena.level").read_text().endswith("spawn 20 8\n"))
    c.refreshGit()
    c._vcs_refresh(network=True, wait=True)
    v = c.vcs
    ok("the Changes panel: the changed file carries your lock; both locks listed, yours first", v["lockMap"].get("arena.level", {}).get("mine") is True
       and [(l["path"], l["mine"]) for l in v["locks"]] == [("arena.level", True), ("boss.level", False)] and c.isLockable("arena.level") and not c.isLockable("README.md"), v["locks"])
    ok("committing with the lock held works; unlocking a file with changes not committed is refused", c.unlockFile("arena.level", False) != "" and c.commitAll("More spawns") == "")        # (nothing staged: the window asks, then Commit All)
    ok("committed, it unlocks", c.unlockFile("arena.level", False) == "" and not any(l["path"] == "arena.level" for l in LOCKS.values()))
    ok("breaking bob's lock (asked first in the window) works too", c.unlockFile("boss.level", True) == "" and not LOCKS, LOCKS)
    c.close(i, True)
    c.openFile(str(astrid / "boss.level"))
    spin(200)
    i = next(k for k, t in enumerate(c.tabs) if t["name"] == "boss.level")
    ok("with the lock gone, the file opens editable again", not c.tabs[i]["readOnly"] and c.tabs[i]["vcs"]["state"] == "needs", c.tabs[i])
    c._docs[i].text = "boss 6 6\n"                          # (saved without a pause: locked first, then written)
    ok("saving a lockable file locks it first", c.save(i) == "" and any(l["path"] == "boss.level" and l["owner"] == "astrid" for l in LOCKS.values()))

    # Files: the folder's locks
    import huginn_app as ha
    files = ha.Files(astrid, persist=False)
    ok("Files: the folder in a repository with lockable files, and who has which", until(lambda: files.vcsKind == "lfs") and
       files.vcsMarks.get("boss.level", {}).get("mine") is True and files.vcsMarks["boss.level"]["text"] == "Locked by you", (files.vcsKind, files.vcsMarks))
    files.vcsRelease(str(astrid / "boss.level"))
    files_b = ha.Files(bob, persist=False)
    files_b.vcsClaim(str(bob / "arena.level"))
    ok("…Unlock and Lock from its menu", until(lambda: "boss.level" not in files.vcsMarks and any(l["path"] == "arena.level" and l["owner"] == "bob" for l in LOCKS.values())), LOCKS)
    files._vcs_look()
    ok("…and bob's lock shows on astrid's side, red, with his name", until(lambda: files.vcsMarks.get("arena.level", {}).get("text") == "Locked by bob" and not files.vcsMarks["arena.level"]["mine"]),
       files.vcsMarks)

    # ---------------------------------------------------------------- Perforce
    p4bin = Path(home) / "p4bin"
    p4bin.mkdir()
    (p4bin / "p4").write_text(f"#!/bin/sh\nexec {sys.executable} {SRC}/scripts/tests/fake_p4.py \"$@\"\n")
    (p4bin / "p4").chmod(0o755)
    os.environ["PATH"] = str(p4bin) + os.pathsep + os.environ["PATH"]
    state = Path(home) / "p4state.json"
    os.environ["FAKE_P4"] = str(state)
    ws_a, ws_b = Path(home) / "p4" / "astrid-ws", Path(home) / "p4" / "bob-ws"
    depot = {"//depot/Source/Game.cpp": {"rev": 3, "type": "text", "content": "int main() { return 0; }\n"},
             "//depot/Content/Hero.uasset": {"rev": 7, "type": "binary+l", "content": "UASSET-hero\n"},
             "//depot/Config/DefaultGame.ini": {"rev": 1, "type": "text", "content": "[/Script/Game]\nName=Arena\n"}}
    state.write_text(json.dumps({"depot": depot, "clients": {"astrid-ws": {"user": "astrid", "root": str(ws_a), "opened": {}, "have": {}},
                                                              "bob-ws": {"user": "bob", "root": str(ws_b), "opened": {}, "have": {}}}}))
    for who, w in (("astrid", ws_a), ("bob", ws_b)):
        w.mkdir(parents=True)
        subprocess.run(["p4", "sync"], cwd=w, env=dict(os.environ, P4USER=who, P4CLIENT=f"{who}-ws"), capture_output=True)
    os.environ.update(P4USER="astrid", P4CLIENT="astrid-ws")
    game = ws_a / "Source" / "Game.cpp"
    ok("the stand-in p4: synced, checked-in files read-only", game.read_text() == "int main() { return 0; }\n" and not os.access(game, os.W_OK))
    info = vcs.p4_info(ws_a)
    ok("a Perforce workspace is recognised: who, which workspace, its stream and server", info == {"user": "astrid", "client": "astrid-ws", "root": str(ws_a), "stream": "//studio/main",
                                                                                        "server": "ssl:perforce.example.test:1666"}, info)
    ok("…and a folder outside it isn't", vcs.p4_info(Path(home)) is None)
    st = vcs.p4_state(ws_a, str(ws_a / "Content" / "Hero.uasset"))
    ok("a +l file is exclusive", st["tracked"] and st["exclusive"] and st["opened"] == "", st)
    bob_env = dict(os.environ, P4USER="bob", P4CLIENT="bob-ws")
    subprocess.run(["p4", "edit", str(ws_b / "Content" / "Hero.uasset")], cwd=ws_b, env=bob_env, capture_output=True)

    c.openFolder(str(ws_a))
    spin(300)
    until(lambda: c.vcs["kind"] == "p4")
    v = c.vcs
    ok("Forge: the folder is a Perforce workspace, nothing checked out yet", v["kind"] == "p4" and v["p4"]["client"] == "astrid-ws" and v["p4files"] == [] and not c.isGit, v)
    c.openFile(str(game))
    spin(200)
    g = next(k for k, t in enumerate(c.tabs) if t["name"] == "Game.cpp")
    t = c.tabs[g]
    ok("a checked-in file opens editable (not “no permission”), the status bar says changing it checks it out", not t["readOnly"] and t["vcs"]["text"] == "Checked in · changing it checks it out", t)
    said.clear()
    c.edit(g, "int main() { return 1; }\n")
    ok("starting to change it checks it out", until(lambda: ("Checked out Game.cpp", False) in said) and os.access(game, os.W_OK), said)
    until(lambda: c.tabs[g]["vcs"].get("state") == "mine")
    ok("…the status bar says so, the panel lists it", c.tabs[g]["vcs"]["text"] == "Checked out" and [f["path"] for f in c.vcs["p4files"]] == ["Source/Game.cpp"]
       and c.vcs["p4files"][0]["action"] == "edit", (c.tabs[g]["vcs"], c.vcs["p4files"]))
    ok("saved", c.save(g) == "" and game.read_text() == "int main() { return 1; }\n")
    rows = c.p4Diff("Source/Game.cpp")
    ok("its diff against the depot", [r["kind"] for r in rows if r["kind"] in ("add", "del")] == ["del", "add"] and any("return 1" in r["text"] for r in rows), rows)
    hero = ws_a / "Content" / "Hero.uasset"
    ok("checking out a file bob has open exclusively: said who has it", c.p4Do("edit", "Content/Hero.uasset") == "bob has Hero.uasset checked out, and only one person can (an exclusive file).",
       c.p4Do("edit", "Content/Hero.uasset"))
    ok("locking what's checked out, and unlocking", c.p4Do("lock", "Source/Game.cpp") == "" and c.vcs["p4files"][0]["locked"] and c.p4Do("unlock", "Source/Game.cpp") == "" and not c.vcs["p4files"][0]["locked"])
    (ws_a / "Source" / "New.cpp").write_text("// new\n")
    cfg = ws_a / "Config" / "DefaultGame.ini"
    cfg.chmod(0o644)
    cfg.write_text("[/Script/Game]\nName=Arena Deluxe\n")
    found = c.p4Reconcile(False)
    ok("reconcile, first a look: a file added and one changed without checking out", sorted((r["path"], r["action"]) for r in found) == [("Config/DefaultGame.ini", "edit"), ("Source/New.cpp", "add")], found)
    c.p4Reconcile(True)
    ok("…then opened in Perforce", sorted((f["path"], f["action"]) for f in c.vcs["p4files"]) == [("Config/DefaultGame.ini", "edit"), ("Source/Game.cpp", "edit"), ("Source/New.cpp", "add")], c.vcs["p4files"])
    ok("reverting a file throws its change away and makes it read-only again", c.p4Do("revert", "Config/DefaultGame.ini") == "" and "Arena Deluxe" not in cfg.read_text() and not os.access(cfg, os.W_OK))
    ok("submit without a description: asked for one", c.p4Submit("  ", "default") == "Write a few words about what changed.")
    said.clear()
    ok("submit: the change goes in, its files read-only again, nothing checked out", c.p4Submit("Game returns 1; New.cpp", "default") == "" and c.vcs["p4files"] == []
       and json.loads(state.read_text())["depot"]["//depot/Source/New.cpp"]["rev"] == 1 and not os.access(game, os.W_OK) and ("Submitted change 101", False) in said, said)
    ok("…and the open file is guarded again, to check out on the next change", c.tabs[g]["vcs"]["text"] == "Checked in · changing it checks it out", c.tabs[g]["vcs"])
    st_ = json.loads(state.read_text())                          # bob submits a change to the .ini; astrid gets the latest
    st_["depot"]["//depot/Config/DefaultGame.ini"].update(rev=2, content="[/Script/Game]\nName=Arena\nMaxPlayers=8\n")
    state.write_text(json.dumps(st_))
    said.clear()
    c.p4Sync()
    ok("get latest: the changed file arrives", until(lambda: ("Got 1 file", False) in said) and "MaxPlayers=8" in cfg.read_text(), said)
    files_p = ha.Files(ws_a / "Content", persist=False)
    ok("Files: in a Perforce workspace, a file bob has checked out shows it", until(lambda: files_p.vcsKind == "p4" and files_p.vcsMarks.get("Hero.uasset", {}).get("who") == "bob")
       and files_p.vcsMarks["Hero.uasset"]["text"].startswith("Checked out by bob"), (files_p.vcsKind, files_p.vcsMarks))
    files_s = ha.Files(ws_a / "Source", persist=False)
    files_s.vcsClaim(str(game))
    ok("…Check Out from its menu, and Revert If Unchanged", until(lambda: files_s.vcsMarks.get("Game.cpp", {}).get("mine") is True)
       and (files_s.vcsRelease(str(game)) or True) and until(lambda: "Game.cpp" not in files_s.vcsMarks), files_s.vcsMarks)
    ok("no p4 installed: nothing is asked of Perforce", (lambda: (os.environ.__setitem__("PATH", os.environ["PATH"].replace(str(p4bin) + os.pathsep, "")), vcs.p4_info(ws_a))[1] is None)())
    os.environ["PATH"] = str(p4bin) + os.pathsep + os.environ["PATH"]


# ---------------------------------------------------------------- the window
said_qml = []


def ui(engine):
    global failed
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtGui import QGuiApplication

    def spin(ms=80):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def walk(item):
        yield item
        for k in item.childItems():
            yield from walk(k)

    def find(root, name):
        return next((it for it in walk(root.contentItem()) if it.objectName() == name), None)
    try:
        root = engine.rootObjects()[0]
        be = engine.rootContext().contextProperty("Backend")
        for _ in range(60):
            spin(100)
            if be.vcs["kind"] == "git" and be.vcs["lfs"]["on"]:
                break
        root.setProperty("panel", "git")
        root.setProperty("side", True)
        spin(400)
        strip = find(root, "lfsStrip")
        texts = [str(it.property("text")) for it in walk(strip)] if strip else []
        ok("the Changes panel's Git LFS strip: files, and locks", strip is not None and strip.isVisible() and "Git LFS" in texts and any(t.startswith("5 files · ") and "lock" in t for t in texts), texts)
        be.openFile(str(Path(where) / "arena.level"))                 # (bob has it locked, from the Files check)
        pill, words = None, []
        for _ in range(50):
            spin(100)
            pill = find(root, "vcsPill")
            words = [str(it.property("text")) for it in walk(pill)] if pill else []
            if pill is not None and pill.isVisible() and any("Locked by bob" in w for w in words):
                break
        if os.environ.get("SHOT_DIR"):
            root.grabWindow().save(os.path.join(os.environ["SHOT_DIR"], "forge-lfs.png"))
        ok("the status bar says who has the file locked", pill is not None and pill.isVisible() and any("Locked by bob" in w for w in words),
           [(it.metaObject().className(), str(it.property("text")), it.isVisible()) for it in walk(pill)] if pill else None)
        root.setProperty("sheet", {"kind": "lfs", "rows": be.lfsSuggest(), "on": True})
        spin(300)
        lst = find(root, "lfsList")
        ok("the Git LFS sheet lists what to keep, with what's kept already", lst is not None and lst.isVisible() and lst.property("count") > 10)
        if os.environ.get("SHOT_DIR"):
            root.grabWindow().save(os.path.join(os.environ["SHOT_DIR"], "forge-lfs-sheet.png"))
        from PySide6.QtQml import QJSValue
        root.setProperty("sheet", QJSValue(QJSValue.SpecialValue.NullValue))
        be.openFolder(where_p4)                                       # a Perforce workspace
        panel = None
        for _ in range(60):
            spin(100)
            panel = find(root, "p4Panel")
            if panel is not None and panel.isVisible():
                break
        be.openFile(str(Path(where_p4) / "Source" / "Game.cpp"))
        spin(800)
        ok("in a Perforce workspace the Changes panel is Perforce's: the workspace, Submit, Get Latest", panel is not None and panel.isVisible()
           and find(root, "p4Submit") is not None and find(root, "p4Sync") is not None and not find(root, "lfsStrip").isVisible())
        if os.environ.get("SHOT_DIR"):
            root.grabWindow().save(os.path.join(os.environ["SHOT_DIR"], "forge-p4.png"))
        ok("no QML complaints", not said_qml, said_qml[:4])
    except Exception:
        import traceback
        traceback.print_exc()
        failed += 1
    QGuiApplication.instance().quit()


if UI:
    import huginn_app as ha
    from PySide6.QtCore import QTimer as _QTimer, qInstallMessageHandler
    qInstallMessageHandler(lambda kind, ctx, msg: said_qml.append(msg) if "qml" in msg.lower() and ("Error" in msg or "TypeError" in msg or "ReferenceError" in msg or "binding loop" in msg.lower()) else None)

    class Engine(ha.QQmlApplicationEngine):
        def load(self, *a):
            super().load(*a)
            _QTimer.singleShot(900, lambda: ui(self))
    ha.QQmlApplicationEngine = Engine
    where, where_p4 = sys.argv[3], sys.argv[4]
    sys.argv = ["huginn_app.py", "code", where, "--shot", os.path.join(home, "shot.png")]
    try:
        ha.main()
    except SystemExit:
        pass
    if passed + failed == 0:
        print("FAIL the window didn't load")
        failed += 1
    print(f"{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)

# the window, on astrid's repository (with its LFS server still answering here)
proc = subprocess.Popen([sys.executable, __file__, SRC, "ui", str(astrid), str(ws_a)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
out, err = proc.communicate(timeout=240)
for line in out.splitlines():
    if line.startswith(("ok  ", "FAIL")):
        print(line)
        passed, failed = (passed + 1, failed) if line.startswith("ok") else (passed, failed + 1)
if "passed," not in out:
    failed += 1
    print("FAIL the window's run ended badly", err[-800:])
print(f"{passed} passed, {failed} failed")
sys.exit(1 if failed or passed < 50 else 0)
