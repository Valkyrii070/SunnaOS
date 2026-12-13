"""Clips' Projects and New Project, driven in the real window (a real start, not the demo, in a scratch home folder),
with real clicks and keys where offscreen Qt takes them: the Projects button and Ctrl+O open the list, which shows
the projects there are; New Project (the button, Ctrl+N and the one in the Projects card) and opening another project
never lose the last edit, even when the switch comes at once: a step of a drag not yet written, a title being typed,
the film's name being typed. Then the same while the video plays, and while a video is being made (refused, and said).
It caught two things: a title's words typed just before opening another project were lost (they're kept a moment
later, and that moment came after the switch), and after Make It the keys stayed in the closed card's hidden name box,
so Ctrl+O, Ctrl+N and every other shortcut did nothing until something was clicked. Each time the first project is opened again from the list and the edit checked.
Usage: clips_projects_flow_ui.py <kit>   (QT_QPA_PLATFORM=offscreen; not as root)"""
import json
import os
import sys
import tempfile
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("not as root: this test writes and removes files")
home = tempfile.mkdtemp(prefix="clipsflow-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache", XDG_DATA_HOME=home + "/data",
                  QT_QPA_PLATFORM="offscreen", HUGINN_SHOT_DELAY="600000")
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
sys.path.insert(0, SRC + "/apps")
sys.path.insert(0, SRC + "/shell")
from PySide6.QtCore import QEventLoop, QMetaObject, QObject, QPointF, Q_ARG, Q_RETURN_ARG, Qt, QTimer, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
import huginn_app as ha  # noqa: E402
import huginn_clips as hc  # noqa: E402

ok = bad = 0
complaints = []


def check(name, cond, extra=""):
    global ok, bad
    if cond:
        ok += 1
        print("ok  ", name)
    else:
        bad += 1
        print("FAIL", name, extra, flush=True)


def heard(kind, ctx, msg):
    if "Clips.qml" in msg or ("qml" in msg.lower() and ("Error" in msg or "TypeError" in msg or "ReferenceError" in msg)):
        complaints.append(msg)


qInstallMessageHandler(heard)


def settle(ms=150):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def checks(engine):
    root = engine.rootObjects()[0]
    b = engine.rootContext().contextProperty("Backend")
    proj = hc.projects_root()
    if Path(home).resolve() not in proj.resolve().parents:
        print(f"the projects folder ({proj}) isn't in the scratch home: stopping before anything is written")
        QGuiApplication.instance().exit(2)
        return
    root.requestActivate()
    settle(300)

    def call(fn, *args):
        return QMetaObject.invokeMethod(root, fn, Qt.DirectConnection, Q_RETURN_ARG("QVariant"), *[Q_ARG("QVariant", a) for a in args])

    def sheet():
        s = root.property("sheet")
        s = s.toVariant() if hasattr(s, "toVariant") else s
        return s or {}

    def items(want, under=None):
        found = []

        def walk(it):
            if want(it):
                found.append(it)
            for k in it.childItems():
                walk(k)
        walk(under or root.property("contentItem"))
        return found

    def rows():
        f = root.findChild(QObject, "projList")
        return [k for k in f.property("contentItem").childItems() if k.property("modelData") is not None and k.property("visible")] if f else []

    def click(item):
        """A real mouse click in the middle of an item."""
        p = item.mapToScene(QPointF(item.property("width") / 2, item.property("height") / 2)).toPoint()
        QTest.mouseMove(root, p)
        QTest.mousePress(root, Qt.LeftButton, Qt.NoModifier, p)
        QTest.qWait(20)
        QTest.mouseRelease(root, Qt.LeftButton, Qt.NoModifier, p)

    def key(k, mods=Qt.ControlModifier):
        QTest.keyClick(root, k, mods)

    def typed(text):
        for ch in text:
            QTest.keyClick(root, ch)

    def button(text):
        """The visible button in the card that says `text`."""
        card = [i for i in items(lambda i: i.property("text") == text and i.property("visible") is True and i.property("primary") is not None)]
        return card[-1] if card else None

    def disk(folder):
        return json.loads((Path(folder) / "project.json").read_text(encoding="utf-8"))

    def close():
        """A card closed as a person does (Escape). (Setting the window's sheet from here makes it undefined, not
        null, and the card's dimmed backdrop would stay over the window.)"""
        key(Qt.Key_Escape, Qt.NoModifier)
        settle(50)

    def reopen(path):
        """Back to a project the way a person goes: Ctrl+O, then its row in the list."""
        key(Qt.Key_O)
        settle()
        row = [r for r in rows() if r.property("modelData")["path"] == str(path)]
        if row:
            click(row[0])
            settle()
        return bool(row) and b.projectPath == str(path)

    n = [0]

    def make(how):
        """A new project, started `how` ("button", "keys", "card": the New Project button in the Projects list) and
        named in its card, with no wait before it."""
        n[0] += 1
        if how == "button":
            close()
            b.pick("", False)
            settle(50)
            nb = root.findChild(QObject, "newProjectBtn")
            scroll = nb.parentItem()                         # (the inspector, scrolled down to it as a person would)
            while scroll is not None and scroll.property("contentY") is None:
                scroll = scroll.parentItem()
            top = scroll.property("contentItem").mapFromItem(nb, QPointF(0, 0)).y()
            scroll.setProperty("contentY", max(0.0, top + nb.property("height") + 10 - scroll.property("height")))
            settle(50)
            click(nb)
        elif how == "keys":
            key(Qt.Key_N)
        else:
            key(Qt.Key_O)
            QTest.qWait(10)
            click(button("New Project"))
        QTest.qWait(10)
        started = sheet().get("kind") == "newProject"
        typed(f"Next {n[0]}")
        click(button("Make It"))
        settle(30)
        return started and b.projectPath == str(proj / f"Next {n[0]}.clips")

    # ---- 2a: the list
    b.addBin("A bin")
    settle()
    A = Path(b.projectPath)
    pb = root.findChild(QObject, "projectsBtn")
    check("the Projects button is there", pb is not None and pb.property("visible") is True)
    click(pb)
    settle()
    check("a click on Projects opens the list, the project there marked open", sheet().get("kind") == "projects"
          and [r.property("modelData")["name"] for r in rows()] == [A.name[:-6]] and rows()[0].property("modelData")["open"], sheet())
    close()
    settle()

    # ---- 2b: New Project, at once after an edit, three ways
    for how in ("button", "keys", "card"):
        b.addBin(f"bin before {how}")
        ok_new = make(how)
        check(f"New Project ({how}): its card, then the new project open", ok_new, (sheet(), b.projectPath))
        key(Qt.Key_O)
        settle()
        listed = sorted(r.property("modelData")["name"] for r in rows())
        check(f"…Ctrl+O lists it with the others ({how})", listed == sorted(d.name[:-6] for d in proj.glob("*.clips")) and f"Next {n[0]}" in listed, listed)
        close()
        check(f"…the first project opened again from the list ({how})", reopen(A), b.projectPath)
        check(f"…and the first project has the edit made just before ({how})", f"bin before {how}" in b._root["bins"]
              and f"bin before {how}" in disk(A)["bins"], b._root["bins"])

    def stand_title():
        """A title on the first project, picked, with its tab open; its words box."""
        if b.projectPath != str(A):
            reopen(A)
        tid = b.addTitle("lower", 0.0)
        b.pick(tid, False)
        root.setProperty("tab", "title")
        settle()
        box = [i for i in items(lambda i: i.property("many") is not None and i.property("lines") == 3 and i.property("visible") is True)]
        return tid, box[0] if box else None

    # a step of a drag (the letter size dragged: only the first step is written at once)
    tid, _ = stand_title()
    b.set(tid, "style.size", 60)
    b.set(tid, "style.size", 77)
    check("a drag's last step is still waiting to be written", b._save_soon.isActive())
    make("keys")
    reopen(A)
    check("New Project at once after a drag: the drag's last step kept", b._c(tid) and b._c(tid)["style"]["size"] == 77, b._c(tid) and b._c(tid)["style"])

    # a title being typed, then straight to the Projects button and another project (Ctrl+O waits while typing)
    tid, box = stand_title()
    check("the title's words box is there", box is not None)
    if box is not None:
        QMetaObject.invokeMethod(box, "focusIn")
        typed("Hello there")
        check("…the words are in the box as typed", "Hello there" in box.property("many"), box.property("many"))
        click(pb)
        QTest.qWait(10)
        other = [r for r in rows() if r.property("modelData")["path"] != str(A)]
        click(other[0]) if other else None
        settle(30)
        moved = b.projectPath != str(A)
        settle(700)
        reopen(A)
        c = b._c(tid)
        check("a title typed, then another project opened at once: the words kept", moved and c and "Hello there" in c["text"], c and c["text"])
        check("…and only in the first project's file", any("Hello there" in (x.get("text") or "") for x in disk(A)["clips"])
              and not any("Hello there" in (x.get("text") or "") for d in proj.glob("Next*.clips") for x in disk(d)["clips"]))

    # the film's name being typed, then New Project
    b.pick("", False)
    settle()
    film = root.findChild(QObject, "filmName")
    QMetaObject.invokeMethod(film, "focusIn")
    key(Qt.Key_A)
    typed("Fjords")
    make("button")
    settle(800)
    check("the film's name typed, then New Project: the first project is called that", (proj / "Fjords.clips").is_dir()
          and disk(proj / "Fjords.clips")["name"] == "Fjords", sorted(d.name for d in proj.glob("*.clips")))
    check("…and the new project kept its own name", b.name == f"Next {n[0]}" and disk(b.projectPath)["name"] == f"Next {n[0]}", b.name)
    A = proj / "Fjords.clips"

    # ---- while the video plays
    reopen(A)
    b.addBin("bin while playing")
    b.toggle()
    settle(50)
    was_playing = b.playing
    make("keys")
    check("New Project while the video plays: done, and the playing stopped", was_playing and not b.playing, (was_playing, b.playing))
    reopen(A)
    check("…the edit made while it played is kept", "bin while playing" in b._root["bins"] and "bin while playing" in disk(A)["bins"])

    # ---- while a video is being made: refused, said, nothing switched
    b.addBin("bin while exporting")
    b._export["busy"] = True
    b.changed.emit()
    toast = items(lambda i: i.property("bad") is not None and i.property("text") is not None and "say" in [
        bytes(i.metaObject().method(m).name()).decode() for m in range(i.metaObject().methodCount())])
    here = b.projectPath
    for how, go in (("Ctrl+N", lambda: key(Qt.Key_N)), ("Ctrl+O", lambda: key(Qt.Key_O)), ("the Projects button", lambda: click(pb))):
        if toast:
            toast[0].setProperty("text", "")
        go()
        settle()
        check(f"while a video is being made, {how}: refused and said, the project stays", sheet() == {} and b.projectPath == here
              and bool(toast) and "Wait for the video" in toast[0].property("text"), (sheet(), toast and toast[0].property("text")))
    call("makeProject", "Nope", "")
    call("openProject", str(proj / "Next 1.clips"))
    check("…New Project and Open refuse too, if called", b.projectPath == here and not (proj / "Nope.clips").exists())
    b._export["busy"] = False
    b.changed.emit()
    check("…and the edit is saved", "bin while exporting" in disk(A)["bins"])

    # ---- 2c: opening another project from the list keeps the latest edit
    b.addBin("bin before opening")
    tid, _ = stand_title()
    b.set(tid, "style.size", 61)
    b.set(tid, "style.size", 88)
    key(Qt.Key_O)
    settle(20)
    other = [r for r in rows() if r.property("modelData")["path"] != str(A)]
    click(other[0])
    settle(20)
    check("Open from the list: the other project open", b.projectPath != str(A))
    reopen(A)
    c = b._c(tid)
    check("…and the first one kept its last edit and its drag", "bin before opening" in disk(A)["bins"] and c and c["style"]["size"] == 88)
    key(Qt.Key_O)
    settle()
    check("Ctrl+O lists every project there is", len(rows()) == len(list(proj.glob("*.clips"))) and len(rows()) >= 6,
          (len(rows()), len(list(proj.glob("*.clips")))))
    close()
    check("no QML complaints", not complaints, complaints[:5])
    QGuiApplication.instance().quit()


class Engine(ha.QQmlApplicationEngine):
    def load(self, *a):
        super().load(*a)
        QTimer.singleShot(600, lambda: checks(self))


ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", "clips", "--shot", os.path.join(home, "shot.png")]
try:
    ha.main()
except SystemExit:
    pass
print(f"\n{ok} passed, {bad} failed")
sys.exit(1 if bad or ok < 20 else 0)
