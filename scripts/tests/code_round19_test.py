#!/usr/bin/env python3
"""Forge, round nineteen: the studio setup, a checklist on Forge's start page for a game studio's first day (the
engine, Git, the project, a Steam Deck, a frame budget), shown the first time Forge opens without a project.

The engine is the real Godot 4 (GODOT4, default /tmp/rs/godot4/godot) and a stand-in Unreal folder; Git is the real
git, with a home of its own; the project is cloned by the real git from a repository made here (file://), and a new
project is loaded by the real Godot.
Usage: code_round19_test.py <kit root>   (not as root)"""
import json, os, subprocess, sys, tempfile, textwrap, time
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("not as root")
UI = len(sys.argv) > 2 and sys.argv[2] == "ui"
home = sys.argv[4] if UI else tempfile.mkdtemp(prefix="code19-")
GODOT = os.environ.get("GODOT4", "/tmp/rs/godot4/godot")
HAVE_GODOT = os.access(GODOT, os.X_OK)
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache", XDG_DATA_HOME=home + "/data", QT_QPA_PLATFORM="offscreen",
                  HUGINN_SHOT_DELAY="900000", HUGINN_GODOT=f"{GODOT} --headless" if HAVE_GODOT else "", GIT_TERMINAL_PROMPT="0",
                  UE_ROOT=home + "/UnrealEngine")
os.environ.pop("GIT_AUTHOR_NAME", None)
os.environ.pop("GIT_COMMITTER_NAME", None)
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
sys.path[:0] = [SRC + "/apps", SRC + "/shell"]
passed = failed = 0
said_qml = []
T = Path(home)


def ok(what, cond, extra=""):
    global passed, failed
    passed, failed = (passed + 1, failed) if cond else (passed, failed + 1)
    print("ok  " if cond else "FAIL", what, "" if cond else str(extra)[:900], flush=True)


def skip(what):
    print("ok   (skipped:", what + ")", flush=True)


def put(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8")
    return path


def git(where, *args, env=None):
    return subprocess.run(["git", "-C", str(where)] + list(args), capture_output=True, text=True, env=env)


if not UI:
    import huginn_code_studio as st
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])

    def spin(ms=80):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def until(cond, ms=20000):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            if cond():
                return True
            spin(60)
        return cond()

    # ---- the pieces
    ok("repository names from addresses", [st.repo_name(u) for u in ("https://git.example.studio/team/lantern-keeper.git", "git@host:team/Crude Empires.git",
                                                                      "ssh://git@host:2222/game", "file:///srv/git/demo.git/")] == ["lantern-keeper", "Crude Empires", "game", "demo"])
    ok("addresses Forge takes, and ones it doesn't", all(st.URL.match(u) for u in ("https://git.example.studio/a/b.git", "git@host:a/b.git", "ssh://h/x", "file:///tmp/x.git"))
       and not any(st.URL.match(u) for u in ("lantern keeper", "ftp://x/y", "", "https://")))
    ok("a sign-in wanted, told apart from other failures", st.AUTH.search("fatal: could not read Username for 'https://git.example.studio': terminal prompts disabled")
       and st.AUTH.search("git@host: Permission denied (publickey).") and not st.AUTH.search("fatal: repository 'x' not found"))
    proj = T / "scenes"
    put(proj / "project.godot", 'config_version=5\n\n[application]\nrun/main_scene="uid://cmain123"\n')
    put(proj / "levels/forest.tscn", '[gd_scene load_steps=2 format=3 uid="uid://cmain123"]\n\n[node name="Forest" type="Node2D"]\n')
    put(proj / ".godot/imported/x.tscn", '[gd_scene format=3 uid="uid://cmain123"]\n')
    ok("the main scene: a uid:// found among the scenes (not in Godot's own folder)", st.main_scene(proj) == "res://levels/forest.tscn")
    (proj / "project.godot").write_text('config_version=5\n\n[application]\nrun/main_scene="res://levels/forest.tscn"\n')
    ok("…a res:// one, and none when it's not there", st.main_scene(proj) == "res://levels/forest.tscn"
       and ((proj / "project.godot").write_text('config_version=5\n\n[application]\nrun/main_scene="res://gone.tscn"\n') or st.main_scene(proj) == ""))
    if HAVE_GODOT:
        g = st.godot_found()
        ok("Godot found, its version asked of it", g.get("version") == "4.7.2" and g.get("where") == "this computer", g)
    put(T / "UnrealEngine/Engine/Build/BatchFiles/Linux/Build.sh", "#!/bin/sh\n")
    put(T / "UnrealEngine/Engine/Build/Build.version", '{"MajorVersion": 5, "MinorVersion": 6, "PatchVersion": 1}\n')
    u = st.unreal_found()
    ok("Unreal Engine found, its version read", u.get("version") == "5.6" and u["root"] == str(T / "UnrealEngine"), u)

    # ---- Forge, the first time, no project
    import huginn_code as hcode
    said = []
    c = hcode.Code()
    c._client_for = lambda *a, **k: None
    c.said.connect(lambda t, b: said.append(t))
    until(lambda: c.studio.property("state").get("looked"), 20000)
    s = c.studio.property("state")
    steps = {x["id"]: x for x in s["steps"]}
    ok("the first open, no project: the checklist shows, five steps", s["showing"] and [x["id"] for x in s["steps"]] == ["engine", "git", "project", "deck", "budget"], s)
    ok("…the engine found (Godot here, Unreal in its folder), so the next step is the one open", steps["engine"]["done"] and "Godot 4.7.2 from this computer" in steps["engine"]["text"]
       and "Unreal Engine 5.6 in ~/UnrealEngine" in steps["engine"]["text"] and s["current"] == "git" and s["doneCount"] == 1, (steps["engine"], s["current"]))
    ok("…a frame budget waits for the project", not steps["budget"]["enabled"] and "Once the project's here" in steps["budget"]["text"])
    c.studio.skipStep("git"); c.studio.skipStep("nonsense")
    s = c.studio.property("state")
    steps = {x["id"]: x for x in s["steps"]}
    ok("Skip on one step: only it is skipped, the setup stays, and the next step opens", steps["git"]["skipped"] and s["showing"] and s["current"] == "project"
       and s["skippedCount"] == 1 and not s["allDone"] and not any(steps[k]["skipped"] for k in ("engine", "project", "deck", "budget")), s["current"])
    c.studio.unskipStep("git")
    s = c.studio.property("state")
    ok("…Set Up brings it back, open", not {x["id"]: x for x in s["steps"]}["git"]["skipped"] and s["current"] == "git" and s["skippedCount"] == 0)
    c.studio.pick("git")                                         # (closed again, as the test goes on from here)
    ok("Git: a name and an e-mail are asked for", c.studio.saveGit("Astrid Berg", "not-an-address") .startswith("A name, and an e-mail")
       and c.studio.saveGit("", "astrid@example.com").startswith("A name"))
    ok("…saved for every repository (git's own settings)", c.studio.saveGit("Astrid Berg", "astrid@example.com") == ""
       and subprocess.run(["git", "config", "--global", "user.email"], capture_output=True, text=True).stdout.strip() == "astrid@example.com")
    until(lambda: {x["id"]: x for x in c.studio.property("state")["steps"]}["git"]["done"], 10000)
    s = c.studio.property("state")
    ok("…and the step's done, the project next", s["current"] == "project" and "Astrid Berg · astrid@example.com" in s["steps"][1]["text"], s["steps"][1])
    # the studio's repository, to clone
    origin = T / "server" / "lantern-keeper"
    put(origin / "project.godot", 'config_version=5\n\n[application]\nconfig/name="Lantern Keeper"\nrun/main_scene="res://main.tscn"\n')
    put(origin / "main.gd", 'extends Node2D\n\nfunc _ready():\n\tprint("lantern lit")\n')
    put(origin / "main.tscn", '[gd_scene format=3]\n\n[ext_resource type="Script" path="res://main.gd" id="1"]\n\n[node name="Main" type="Node2D"]\nscript = ExtResource("1")\n')
    put(origin / "icon.svg", '<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"><rect width="8" height="8" fill="#5B5BF7"/></svg>\n')
    put(origin / ".gitignore", ".godot/\n")
    git(origin, "init", "-q", "-b", "main")
    git(origin, "add", "-A")
    git(origin, "commit", "-qm", "the game")
    bare = T / "server" / "lantern-keeper.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(origin), str(bare)], check=True)
    ok("a clone with an address that isn't one is refused, saying why", c.studio.clone("lantern keeper", "~/Games").startswith("That doesn't look like"))
    ok("…a clone starts", c.studio.clone(f"file://{bare}", "~/Games") == "" and c.studio.property("state")["clone"]["text"].startswith("Cloning into ~/Games/lantern-keeper"))
    opened = until(lambda: c._root is not None and c._root.name == "lantern-keeper", 30000)
    game = T / "Games" / "lantern-keeper"
    ok("…cloned into ~/Games, opened in Forge", opened and (game / "project.godot").is_file() and c.studio.property("state")["clone"]["progress"] == 100)
    asked = []
    c.askTrust.connect(lambda what: asked.append(dict(what)))
    if HAVE_GODOT:
        until(lambda: c._build._proc is None, 5000)
        ok("…a cloned project's import runs its own code, so Forge asks first, and nothing has run yet",
           getattr(c, "_trust_wait", None) is not None and not (game / ".godot/imported").is_dir() and c._build._proc is None)
        c.trustAnswer(True)
    imported = until(lambda: c._build._proc is None and (game / ".godot").is_dir(), 90000) if HAVE_GODOT else True
    ok("…and once allowed, a Godot project never opened in Godot gets its assets imported (so it runs)", imported and (not HAVE_GODOT or (game / ".godot/imported").is_dir()),
       c._build.output()[-400:])
    s = c.studio.property("state")
    steps = {x["id"]: x for x in s["steps"]}
    ok("the checklist goes on with the project open (no file open yet): the project done, the frame budget can be added",
       s["showing"] and steps["project"]["done"] and steps["project"]["text"] == "Lantern Keeper in ~/Games" and steps["budget"]["enabled"]
       and steps["budget"]["text"] == "main.tscn at 60 fps, checked with the tests" and s["current"] == "deck", (s["current"], steps["budget"]))
    ok("a clone into a folder that's there: said, with Open It", c.studio.clone(f"file://{bare}", "~/Games") == "" and c.studio.property("state")["clone"].get("there")
       and "is there already" in c.studio.property("state")["clone"]["text"])
    c.studio.clone("https://127.0.0.1:9/nobody/game.git", str(T / "elsewhere"))
    until(lambda: c.studio.property("state")["clone"].get("failed"), 20000)
    cl = c.studio.property("state")["clone"]
    ok("a clone that fails: why, in git's words, and nothing left behind", cl["failed"] and not cl["auth"] and cl["text"].startswith("Couldn't clone it")
       and not (T / "elsewhere" / "game").exists(), cl)
    term = []
    c.studio.wantsTerminal.connect(lambda cmd: term.append(cmd))
    c.studio._clone.update(auth=True)
    c.studio.cloneInTerminal()
    ok("…one that wants a sign-in can be run in Forge's terminal instead, where you sign in", term == [f"git clone https://127.0.0.1:9/nobody/game.git {T}/elsewhere/game"], term)
    # a frame budget
    ok("the frame budget step: the main scene at 60 fps, added to budgets.toml and found by the tests", c.studio.addBudget() == ""
       and 'scene = "res://main.tscn"' in (game / "budgets.toml").read_text() and until(lambda: any(t["kind"] == "budgets" for t in c.property("tests")), 15000))
    import huginn_remote_deck as rd
    rd.remember(rd.entry("steamdeck.local", "deck", 22, name="steamdeck", what="Steam Deck OLED"))
    c.decks.changed.emit()
    s = c.studio.property("state")
    ok("a Deck paired: every step done, the project is ready", s["allDone"] and s["doneCount"] == 5 and s["deck"] == "steamdeck" and s["project"] == "Lantern Keeper"
       and s["scene"] == "res://main.tscn" and "on the Deck" in s["steps"][4]["text"], s["steps"])
    c.studio.close()
    ok("closed: it doesn't show again, and stays so (Forge's state)", not c.studio.property("state")["showing"] and json.loads(
        (T / "data/huginn/code.json").read_text()).get("studio", {}).get("closed"))
    c.studio.reopen()
    ok("Studio Setup brings it back", c.studio.property("state")["showing"])
    from forge_core import build as hb
    ok("a game project's Build has Studio Setup…", any(t["id"] == "setup:studio" for t in hb.tasks(game)))
    asked = []
    c.askStudio.connect(lambda: asked.append(1))
    c._tools_wanted("studio")
    ok("…which opens the checklist (over open files too)", asked == [1])
    # a project that isn't a game: not shown there
    plain = T / "notes-tool"
    put(plain / "README.md", "# notes\n")
    c.openFolder(str(plain))
    spin(200)
    ok("a folder that isn't a game project: Forge's usual start page", not c.studio.property("state")["showing"])
    # a new Godot project
    ok("a new project: a name is asked for, and one that's there is said", c.studio.newProject("", "~/Games").startswith("A name")
       and c.studio.newProject("lantern-keeper", "~/Games").endswith("is there already."))
    ok("…made and opened", c.studio.newProject("Crude Empires", "~/Games") == "" and c._root == T / "Games" / "Crude Empires")
    made = T / "Games" / "Crude Empires"
    pg = (made / "project.godot").read_text()
    ok("…a Godot 4 project for this Godot, the Steam Deck's window, a main scene, Git (with LFS when it's here)",
       'config/name="Crude Empires"' in pg and 'config/features=PackedStringArray("4.7", "Forward Plus")' in pg and "window/size/viewport_width=1280" in pg
       and "window/size/viewport_height=800" in pg and (made / "main.tscn").is_file() and (made / ".git").is_dir() and ".godot/" in (made / ".gitignore").read_text()
       and "* text=auto eol=lf" in (made / ".gitattributes").read_text(), pg)
    if HAVE_GODOT:
        put(made / "check.gd", 'extends SceneTree\nfunc _init():\n\tprint("NAME ", ProjectSettings.get_setting("application/config/name"), " ",\n'
                               '\t\tProjectSettings.get_setting("display/window/size/viewport_width"), "x", ProjectSettings.get_setting("display/window/size/viewport_height"),\n'
                               '\t\t" MAIN ", load(ProjectSettings.get_setting("application/run/main_scene")).instantiate().name)\n\tquit()\n')
        out = subprocess.run([GODOT, "--headless", "--path", str(made), "-s", "res://check.gd"], capture_output=True, text=True, timeout=120).stdout
        ok("…and Godot loads it: its name, 1280×800, its main scene", "NAME Crude Empires 1280x800 MAIN Main" in out, out[-300:])
        (made / "check.gd").unlink()
    # skipped: Forge's usual start page, and it stays skipped
    c.studio.skip()
    c2 = hcode.Code()
    c2._client_for = lambda *a, **k: None
    ok("skipped: not shown again, even in a new window", not c2.studio.property("state")["showing"])
    c2.studio.reopen()
    until(lambda: c._build._proc is None, 60000)              # (the new project's import)

    # ---- the window
    proc = subprocess.run([sys.executable, __file__, SRC, "ui", str(game), home], capture_output=True, text=True, timeout=300, env=dict(os.environ))
    for line in proc.stdout.splitlines():
        if line.startswith(("ok  ", "FAIL")):
            print(line, flush=True)
            passed, failed = (passed + 1, failed) if line.startswith("ok") else (passed, failed + 1)
    if "passed," not in proc.stdout:
        failed += 1
        print("FAIL the window's checks didn't finish:", proc.stderr[-1500:])
    print(f"{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)


def ui(engine):
    from PySide6.QtCore import QEventLoop, QMetaObject, QTimer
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
        """The one showing, when there are several (each step's row has its own)."""
        found = [it for it in walk(root.contentItem()) if it.objectName() == name]
        return next((it for it in found if it.isVisible()), found[0] if found else None)

    def texts(item):
        return [str(it.property("text")) for it in walk(item) if it.isVisible() and it.property("text") is not None]

    def shot(root, name):
        if os.environ.get("SHOT_DIR"):
            root.grabWindow().save(os.path.join(os.environ["SHOT_DIR"], name))
    try:
        root = engine.rootObjects()[0]
        be = engine.rootContext().contextProperty("Backend")
        studio = be.property("studio")
        for _ in range(100):
            spin(100)
            if studio.property("state").get("looked"):
                break
        view = find(root, "studioView")
        st = studio.property("state")
        ok("the project open, every step done: the checklist says it's ready, with Run the Game", view is not None and view.isVisible() and st["allDone"]
           and "Lantern Keeper is ready" in texts(view) and find(root, "studioRun").isVisible(), texts(view)[:10] if view else None)
        shot(root, "forge-studio-done.png")
        # as it is on a studio's first day: no project, nothing set
        subprocess.run(["git", "config", "--global", "--unset", "user.email"], capture_output=True)
        import huginn_remote_deck as rd
        rd.forget("steamdeck")
        be.closeFolder() if hasattr(be, "closeFolder") else None
        studio.refresh()
        for _ in range(60):
            spin(100)
            if not studio.property("state")["steps"][1]["done"]:
                break
        studio.pick("project")
        root.setProperty("studioTab", "clone")
        spin(300)
        names = texts(view)
        ok("a step opens in place: the project's Clone from Git, New Godot Project, Open a Folder", find(root, "studioProject").isVisible()
           and find(root, "cloneUrl").isVisible() and "Clone from Git" in names and "New Godot Project" in names and "Open a Folder" in names, names[:30])
        shot(root, "forge-studio-project.png")
        studio.pick("git")
        spin(300)
        ok("…Git's: name and e-mail fields, filled with what's there", find(root, "gitName").isVisible() and find(root, "gitMail").isVisible()
           and find(root, "gitName").property("text") == "Astrid Berg", find(root, "gitName").property("text") if find(root, "gitName") else None)
        shot(root, "forge-studio-git.png")
        QMetaObject.invokeMethod(find(root, "studioSkip"), "clicked")
        spin(300)
        ok("Skip Setup: Forge's usual start page", not view.isVisible() if be.property("tabs") == [] else True)
        ok("no QML complaints", not said_qml, said_qml[:4])
    except Exception:
        import traceback
        ok("the window's checks ran through", False, traceback.format_exc()[-700:].replace("\n", " | "))
    QGuiApplication.instance().quit()


if UI:
    import huginn_app as ha
    from PySide6.QtCore import QTimer as _QTimer, qInstallMessageHandler
    qInstallMessageHandler(lambda kind, ctx, msg: said_qml.append(msg) if "qml" in msg.lower() and ("Error" in msg or "TypeError" in msg or "ReferenceError" in msg
                                                                                                     or "binding loop" in msg.lower()) else None)

    class Engine(ha.QQmlApplicationEngine):
        def load(self, *a):
            super().load(*a)
            _QTimer.singleShot(900, lambda: ui(self))
    ha.QQmlApplicationEngine = Engine
    UI_WHERE = sys.argv[3]
    sys.argv = ["huginn_app.py", "code", UI_WHERE, "--shot", os.path.join(home, "shot.png")]
    try:
        ha.main()
    except SystemExit:
        pass
    if passed + failed == 0:
        print("FAIL the window didn't load")
        failed += 1
    print(f"{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)
