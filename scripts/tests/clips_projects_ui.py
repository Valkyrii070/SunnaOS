"""Clips' Projects, in its window (a real start, not the demo, in a scratch home folder): the Projects button, New
Project (empty, and from a copy), the list, Open, Duplicate, Rename (a taken name refused), Delete (asked, then to the
Trash), the film's name box renaming on Enter, Backups… opening one as a new project, no switching while a video is
being made, no "Start Over" left, and no QML complaints. The card's buttons call the window's functions, which this
calls (clicks aren't reliable offscreen). The first project is checked byte for byte after the second is edited.
Usage: clips_projects_ui.py <kit>   (QT_QPA_PLATFORM=offscreen; not as root)"""
import json
import os
import sys
import tempfile
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("not as root: this test writes and removes files")
home = tempfile.mkdtemp(prefix="clipsprojui-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache", XDG_DATA_HOME=home + "/data",
                  QT_QPA_PLATFORM="offscreen", HUGINN_SHOT_DELAY="600000")
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
sys.path.insert(0, SRC + "/apps")
sys.path.insert(0, SRC + "/shell")
from PySide6.QtCore import QEventLoop, QMetaObject, QObject, Q_ARG, Q_RETURN_ARG, Qt, QTimer, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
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
    said = []
    b.said.connect(lambda m, w: said.append(m))

    def call(fn, *args):
        return QMetaObject.invokeMethod(root, fn, Qt.DirectConnection, Q_RETURN_ARG("QVariant"), *[Q_ARG("QVariant", a) for a in args])

    def sheet():
        s = root.property("sheet")
        s = s.toVariant() if hasattr(s, "toVariant") else s
        return s or {}

    def rows():
        f = root.findChild(QObject, "projList")
        return [k for k in f.property("contentItem").childItems() if k.property("modelData") is not None and k.property("visible")] if f else []

    check("the Projects button is there", root.findChild(QObject, "projectsBtn") is not None and root.findChild(QObject, "projectsBtn").property("visible") is True)
    b.addBin("First bin")
    settle()
    A = Path(b.projectPath)
    check("the first project is saved in its folder", A.parent == proj and (A / "project.json").is_file(), A)
    first = (A / "project.json").read_bytes()

    call("newProject")
    settle()
    check("New Project opens its card", sheet().get("kind") == "newProject")
    call("makeProject", "Second", "")
    settle()
    B = proj / "Second.clips"
    check("Make It: a new, empty project, opened", b.projectPath == str(B) and b.name == "Second" and not b._root["clips"] and sheet() == {}, b.projectPath)
    b.addBin("B bin")
    b.setProject("fps", 25)
    settle()
    check("the first project is byte for byte the same after the second is edited", (A / "project.json").read_bytes() == first)

    call("showProjects")
    settle()
    check("the Projects card lists both, the open one marked", sheet().get("kind") == "projects" and len(rows()) == 2
          and [r.property("modelData")["name"] for r in rows() if r.property("modelData")["open"]] == ["Second"], [r.property("modelData") for r in rows()])
    names = [r.property("name") for r in rows()]
    check("…each row is named for the screen reader", all(n and "edited" in n for n in names), names)
    call("openProject", str(A))
    settle()
    check("Open: the first project, exactly as it was", b.projectPath == str(A) and "First bin" in b._root["bins"] and b.fps == 30 and sheet() == {})

    call("newProject")
    call("makeProject", "Intro", str(A))
    settle()
    check("New Project from a copy of another", b.projectPath == str(proj / "Intro.clips") and "First bin" in b._root["bins"] and (A / "project.json").read_bytes() == first)

    call("showProjects")
    call("duplicateProject", str(B))
    settle()
    check("Duplicate: a copy beside it, and the list shows it", (proj / "Second copy.clips" / "project.json").is_file() and len(rows()) == 4, len(rows()))
    said.clear()
    check("Rename to a name that's taken is refused, and said", call("renameProject", str(B), "Intro") is False and B.is_dir()
          and any("already" in m for m in said), said)
    check("Rename", call("renameProject", str(B), "Boss fight") is True and (proj / "Boss fight.clips").is_dir() and not B.exists())
    root.setProperty("sheet", dict(sheet(), confirm=str(proj / "Boss fight.clips"), confirmName="Boss fight"))
    settle()
    trash_btn = root.findChild(QObject, "projTrashBtn")
    check("Delete asks first", trash_btn is not None and trash_btn.property("visible") is True)
    call("deleteProject", str(proj / "Boss fight.clips"))
    settle()
    check("…then it's in the Trash, and gone from the list", not (proj / "Boss fight.clips").exists()
          and (Path(home) / "data" / "Trash" / "files" / "Boss fight.clips").is_dir() and len(rows()) == 3, len(rows()))
    root.setProperty("sheet", None)
    settle()

    box = root.findChild(QObject, "filmName")
    box.setProperty("text", "Holiday")
    call("renameOpen", "Holiday")
    settle()
    check("the name box, on Enter: the project's folder renamed", b.projectPath == str(proj / "Holiday.clips") and b.name == "Holiday", b.projectPath)
    box.setProperty("text", "Second copy")
    call("renameOpen", "Second copy")
    settle()
    check("…a taken name: refused, and the box shows the name it has", b.projectPath == str(proj / "Holiday.clips") and box.property("text") == "Holiday", box.property("text"))

    here = b.projectPath
    call("showBackups", here, "Holiday")
    settle()
    listed = sheet().get("list") or []
    check("Backups… lists the project's backups", sheet().get("backupsOf") == here and len(listed) >= 1 and len(rows()) == len(listed), listed)
    call("restoreBackup", here, listed[0]["file"] if listed else "")
    settle()
    check("…choosing one opens it as a new project", b.projectPath.startswith(str(proj / "Holiday (from ")) and sheet() == {}, b.projectPath)

    b._export["busy"] = True
    was = b.projectPath
    call("showProjects")
    call("openProject", str(A))
    settle()
    check("while a video is being made: no list, no switching", sheet() == {} and b.projectPath == was)
    b._export["busy"] = False

    texts = []

    def walk(item):
        t = item.property("text")
        if isinstance(t, str):
            texts.append(t)
        for k in item.childItems():
            walk(k)
    walk(root.property("contentItem"))
    check("no Start Over left in the window", not any("Start Over" in t or "Start over" in t for t in texts))
    check("the projects in Videos/Clips/Projects, each with project.json", all((d / "project.json").is_file() for d in proj.glob("*.clips"))
          and json.loads((A / "project.json").read_text())["name"] == "My Movie")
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
