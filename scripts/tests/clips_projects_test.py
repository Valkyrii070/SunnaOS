"""Clips, more than one project (phase 1): today's single project moved safely into Videos/Clips/Projects (copied,
read back, only then the old file renamed .moved); an unreadable one kept, nothing written over; a failed copy or
check leaves the old file alone; footage never touched; new, open, duplicate, rename, delete (to the Trash); one
project unchanged while another is edited; backups made and kept to 20; a job that finishes after a switch can't
change the new project; and no switching while a video is being made.
Everything happens in a scratch home folder: the real one is never touched.
Usage: clips_projects_test.py <kit>   (QT_QPA_PLATFORM=offscreen; not as root)"""
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

if os.geteuid() == 0:
    sys.exit("not as root: this test writes and removes files")
home = tempfile.mkdtemp(prefix="clipsprojects-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/data", XDG_CACHE_HOME=home + "/cache", XDG_CONFIG_HOME=home + "/config",
                  QT_QPA_PLATFORM="offscreen")
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
sys.path.insert(0, SRC + "/apps")
sys.path.insert(0, SRC + "/shell")
from PySide6.QtCore import QEventLoop  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
app = QGuiApplication(["x", "-platform", "offscreen"])
import huginn_clips as hc  # noqa: E402

ok = bad = 0


def check(name, cond, extra=""):
    global ok, bad
    if cond:
        ok += 1
        print("ok  ", name)
    else:
        bad += 1
        print("FAIL", name, extra, flush=True)


def wait(cond, secs=5):
    end = time.time() + secs
    while time.time() < end and not cond():
        app.processEvents(QEventLoop.AllEvents, 50)
        time.sleep(0.02)
    return cond()


scratch = Path(home).resolve()
root, store = hc.projects_root(), hc.STORE
if scratch not in root.resolve().parents or scratch not in store.resolve().parents:
    sys.exit(f"the projects folder ({root}) or state folder ({store}) isn't in the scratch home: stopping before anything is written")
check("projects go in Videos/Clips/Projects (in the scratch home)", root == Path(home) / "Videos" / "Clips" / "Projects", root)

for p in (patch.object(hc, "melt_has", return_value=False), patch.object(hc.Clips, "_show_frame"), patch.object(hc.Clips, "_refresh_media")):
    p.start()

footage = Path(home) / "footage" / "game.mp4"
footage.parent.mkdir()
footage.write_bytes(b"\0" * 4096)
foot_stat = (footage.stat().st_size, footage.stat().st_mtime_ns)
legacy = store / "project.json"


def fresh():
    shutil.rmtree(root, ignore_errors=True)
    shutil.rmtree(store, ignore_errors=True)
    store.mkdir(parents=True)


def film(name="Holiday edit", fid="c1"):
    p = hc.new_project(name)
    p["fpsPending"] = False
    p["media"] = [{"id": "m1", "path": str(footage), "name": "game.mp4", "kind": "video", "duration": 30.0, "width": 320, "height": 180,
                   "fps": 30, "audio": True, "bin": "Footage"}]
    p["clips"] = [hc.blank_clip(fid, "m1", "v1", 0.0, 0.0, 4.0)]
    p["next"] = 5
    return p


def folders():
    return sorted(d.name for d in root.glob("*.clips")) if root.is_dir() else []


def listen(c):
    said = []
    c.said.connect(lambda m, w: said.append(m))
    return said


data = json.dumps(film(), indent=1).encode("utf-8")       # (laid out unlike Clips' own saves: a copy, not a rewrite, is checked)

# ================================================================ moving today's project
fresh()
legacy.write_bytes(data)
c = hc.Clips(demo=False)
said = listen(c)
folder = root / "Holiday edit.clips"
check("today's project is copied to Videos/Clips/Projects/Holiday edit.clips", (folder / "project.json").is_file(), folders())
check("…byte for byte", (folder / "project.json").read_bytes() == data)
check("…the old file is kept as project.json.moved, unchanged", (store / "project.json.moved").read_bytes() == data and not legacy.exists())
check("…it opens the same (name, clips, footage)", c._root["name"] == "Holiday edit" and [x["id"] for x in c._root["clips"]] == ["c1"]
      and c._root["media"][0]["path"] == str(footage))
check("…the footage is where it was, untouched", footage.is_file() and (footage.stat().st_size, footage.stat().st_mtime_ns) == foot_stat)
check("…it's remembered as the last project", json.loads((store / "state.json").read_text())["last"] == str(folder))
check("…a backup is made as it opens", len(list((folder / "backups").glob("*.json*"))) == 1)
check("…and Clips says where it went", wait(lambda: any("Videos/Clips/Projects" in m for m in said)), said)
c.addBin("Extra")
check("edits are saved into the project's own file", "Extra" in json.loads((folder / "project.json").read_text())["bins"])
c2 = hc.Clips(demo=False)
check("the next start opens it again (nothing moved twice)", c2._file == folder / "project.json" and "Extra" in c2._root["bins"] and folders() == ["Holiday edit.clips"])

# ================================================================ an old file that can't be read
fresh()
legacy.write_bytes(b"{not json")
(store / "project.json.corrupt").write_bytes(b"an older one")
c = hc.Clips(demo=False)
said = listen(c)
check("an unreadable old file is kept as project.json.corrupt.2", (store / "project.json.corrupt.2").read_bytes() == b"{not json")
check("…the older .corrupt isn't written over", (store / "project.json.corrupt").read_bytes() == b"an older one")
check("…nothing is put in Projects, and a new film starts", folders() == [] and c._root["clips"] == [])
check("…and it's said", wait(lambda: any("couldn't be read" in m for m in said)), said)

# ================================================================ a copy or check that fails
for what, failing in (("copy", patch.object(hc, "write_atomic", side_effect=OSError(28, "No space left on device"))),
                      ("check", patch.object(hc, "read_back", return_value=b"something else"))):
    fresh()
    legacy.write_bytes(data)
    with failing:
        c = hc.Clips(demo=False)
    said = listen(c)
    check(f"a failed {what}: the old file stays where it was, unchanged", legacy.read_bytes() == data)
    check(f"…no .moved, and no half-made project left", not (store / "project.json.moved").exists() and folders() == [], folders())
    check(f"…Clips works from the old file, as before", c._file == legacy and c._root["name"] == "Holiday edit")
    check(f"…and says what happened ({what})", wait(lambda: any("Couldn't move your project" in m for m in said)), said)
c = hc.Clips(demo=False)
check("the next start tries again, and moves it", folders() == ["Holiday edit.clips"] and (store / "project.json.moved").read_bytes() == data)

# ================================================================ new, open, duplicate, rename, delete
fresh()
a = hc.Clips(demo=False)
check("opening Clips with no projects makes no empty folder", folders() == [])
a.addBin("A bin")
A = root / "My Movie.clips"
check("the first edit saves the new film in My Movie.clips", (A / "project.json").is_file() and a.projectPath == str(A))
first = (A / "project.json").read_bytes()
check("New Project: made and opened", a.newProject("Second", "") == "" and a._file == root / "Second.clips" / "project.json"
      and a._root["name"] == "Second" and a._root["clips"] == [])
check("…with its own undo (the other project's isn't there)", a._undo == [] and a._redo == [])
B = root / "Second.clips"
a.addBin("B bin")
a.setProject("fps", 25)
check("the first project is byte for byte the same after the second is edited", (A / "project.json").read_bytes() == first)
check("a name that's taken: Second 2", a.newProject("Second", "") == "" and (root / "Second 2.clips" / "project.json").is_file())
check("opening the first again: exactly as it was", a.openProject(str(A)) == "" and "A bin" in a._root["bins"] and a._root["fps"] == 30 and a._file == A / "project.json")
listed = a.projects()
check("the list: every project, the open one marked", sorted(p["name"] for p in listed) == ["My Movie", "Second", "Second 2"]
      and [p["name"] for p in listed if p["open"]] == ["My Movie"], listed)
b_bytes = (B / "project.json").read_bytes()
dup = a.duplicateProject(str(B))
check("Duplicate: 'Second copy', a copy of it", dup == str(root / "Second copy.clips") and "B bin" in json.loads(Path(dup, "project.json").read_text())["bins"]
      and json.loads(Path(dup, "project.json").read_text())["name"] == "Second copy", dup)
check("…the original untouched, and the open project still open", (B / "project.json").read_bytes() == b_bytes and a._file == A / "project.json")
check("New Project from a copy (a template)", a.newProject("From template", str(B)) == "" and "B bin" in a._root["bins"] and a._root["name"] == "From template")
a.openProject(str(A))
check("Rename to a name that's taken is refused", a.renameProject(str(B), "My Movie") != "" and B.is_dir() and A.is_dir())
check("Rename: the folder and the name inside", a.renameProject(str(B), "Boss fight") == "" and not B.exists()
      and json.loads((root / "Boss fight.clips" / "project.json").read_text())["name"] == "Boss fight")
check("Rename the open project: it carries on there", a.renameProject(str(A), "Holiday") == "" and a._file == root / "Holiday.clips" / "project.json"
      and a._root["name"] == "Holiday" and json.loads((store / "state.json").read_text())["last"] == str(root / "Holiday.clips"))
check("a path outside Projects is refused (nothing moved)", a.deleteProject(home) != "" and a.openProject(str(footage.parent)) != ""
      and a.renameProject(str(footage.parent), "x") != "" and footage.is_file())
trash = Path(home) / "data" / "Trash" / "files"
check("Delete: to the Trash", a.deleteProject(str(root / "Second 2.clips")) == "" and not (root / "Second 2.clips").exists()
      and (trash / "Second 2.clips" / "project.json").is_file(), list(trash.glob("*")) if trash.is_dir() else "no Trash")
check("…the footage isn't touched", footage.is_file() and (footage.stat().st_size, footage.stat().st_mtime_ns) == foot_stat)
check("Delete the open project: another one opens", a.deleteProject(str(root / "Holiday.clips")) == "" and not (root / "Holiday.clips").exists()
      and a._file.parent.is_dir() and a._file.parent.name != "Holiday.clips", a._file)

# ================================================================ backups
bk = a._file.parent / "backups"
n0 = len(list(bk.glob("*.json*")))
check("a backup when a project opens", n0 >= 1, n0)
a.addBin("one more")
check("…not another one within ten minutes", len(list(bk.glob("*.json*"))) == n0)
for i in range(25):
    a._backed_at -= hc.BACKUP_EVERY                    # (ten minutes on)
    a.addBin(f"later {i}")
kept = list(bk.glob("*.json*"))
check("…then one every ten minutes, the newest 20 kept", len(kept) == 20, len(kept))
check("…the newest is the project as it is now", any(k.read_bytes() == a._file.read_bytes() for k in kept))

# ================================================================ work that finishes after a switch
X, Y = root / "Beats here.clips", root / "Other film.clips"
for f, name in ((X, "Beats here"), (Y, "Other film")):
    f.mkdir()
    (f / "project.json").write_text(json.dumps(film(name, "c1")), encoding="utf-8")
a.openProject(str(X))
gate = threading.Event()


def slow_beats(*_):
    gate.wait(10)
    return 120.0, [0.5, 1.0, 1.5]


class Ran:
    stdout = b"\0\0" * 100


with patch.object(hc, "beat_times", slow_beats), patch.object(hc.subprocess, "run", return_value=Ran()):
    a.markBeats("c1")                                     # (X's c1: the result comes back after Y is open)
    late, always = [], []
    a._bg(lambda: (gate.wait(10), "late")[1], late.append)
    a._bg(lambda: (gate.wait(10), "said")[1], always.append, always=True)
    check("switching while beats are being found", a.openProject(str(Y)) == "")
    y_bytes = (Y / "project.json").read_bytes()
    gate.set()
    wait(lambda: bool(always), 5)
    wait(lambda: False, 0.5)
check("a late beat result doesn't land on the new project's clip of the same id", not a._c("c1").get("beats"))
check("…and the new project's file is unchanged", (Y / "project.json").read_bytes() == y_bytes)
check("a late background result is set aside (one that must report still does)", late == [] and always == ["said"], (late, always))
check("the old project wasn't changed either", "beats" not in json.loads((X / "project.json").read_text())["clips"][0])

# ================================================================ no switching while a video is being made
a._export["busy"] = True
said = listen(a)
now, now_bytes = a._file, a._file.read_bytes()
check("Open is refused while exporting", a.openProject(str(X)) != "" and a._file == now)
check("New Project is refused while exporting", a.newProject("Nope", "") != "" and not (root / "Nope.clips").exists() and a._file == now)
check("deleting the open project is refused while exporting", a.deleteProject(str(now.parent)) != "" and now.is_file())
check("…the project is unchanged, and it's said", now.read_bytes() == now_bytes and any("Wait for the video" in m for m in said), said)
a._export["busy"] = False

# ================================================================ phase 2: backups restored, the name box, moved footage
a.openProject(str(X))
listed = a.backups(str(X))
check("a project's backups, newest first", len(listed) >= 1 and all(k in listed[0] for k in ("file", "when")) and listed[0]["when"].startswith("today"), listed)
bfile = Path(listed[0]["file"])
b_before, x_before = bfile.read_bytes(), (X / "project.json").read_bytes()
check("restoring a backup outside the project's backups folder is refused", a.restoreBackup(str(X), str(Y / "project.json")) != "" and a._file == X / "project.json")
a._export["busy"] = True
check("restoring is refused while exporting", a.restoreBackup(str(X), str(bfile)) != "" and a._file == X / "project.json")
a._export["busy"] = False
check("Backups…: a backup opens as a new project", a.restoreBackup(str(X), str(bfile)) == "" and a._file.parent.name.startswith("Beats here (from ")
      and a._root["name"] == a._file.parent.name[:-len(".clips")] and [x["id"] for x in a._root["clips"]] == ["c1"], a._file)
check("…the project and the backup are untouched", bfile.read_bytes() == b_before and (X / "project.json").read_bytes() == x_before)
check("…and it's listed", any(p["name"].startswith("Beats here (from ") and p["open"] for p in a.projects()))
a.openProject(str(X))
said = listen(a)
check("the name box (on Enter): the open project and its folder renamed", a.renameOpen("Beat test") == "" and a._file == root / "Beat test.clips" / "project.json"
      and a._root["name"] == "Beat test" and not X.exists())
X = root / "Beat test.clips"
a.setProject("name", "Other film")                     # (the name as it's typed, saved before Enter)
check("…a name that's taken is refused and the film's name goes back", a.renameOpen("Other film") != "" and a._root["name"] == "Beat test"
      and json.loads((X / "project.json").read_text())["name"] == "Beat test" and Y.is_dir())
check("…the folder's own name: nothing renamed", a.renameOpen("Beat test") == "" and a._file == X / "project.json")
gone = root / "Gone footage.clips"
gone.mkdir()
lost = film("Gone footage")
lost["media"][0]["path"] = str(Path(home) / "moved-away.mp4")
(gone / "project.json").write_text(json.dumps(lost), encoding="utf-8")
said.clear()
a.openProject(str(gone))
check("opening a project whose footage has moved says so at once", any("1 file isn't where it was" in m and "Find Missing" in m for m in said), said)
said.clear()
a.openProject(str(X))
check("…and nothing is said when it's all there", not any("isn't where" in m or "aren't where" in m for m in said), said)

# ================================================================ a film named before anything is in it
new = hc.Clips()
for folder in root.glob("*.clips"):
    shutil.rmtree(folder)
(store / "state.json").unlink(missing_ok=True)
new._release_lock()
new = hc.Clips()
check("a new film has no folder until it's saved", not new._file.parent.exists() and not list(root.glob("*.clips")), new._file)
check("…named first thing: its folder is made with that name", new.renameOpen("Northern lights") == ""
      and new._file == root / "Northern lights.clips" / "project.json" and new._file.is_file() and new._root["name"] == "Northern lights", new._file)
check("…and it's the only one", [p.name for p in root.glob("*.clips")] == ["Northern lights.clips"])
new.deleteProject(str(new._file.parent))
(root / "Taken.clips").mkdir()
check("…a name that's taken is refused, and that folder is left alone", new.renameOpen("Taken") != "" and new._root["name"] != "Taken"
      and not list((root / "Taken.clips").iterdir()))

# ================================================================ the demo never touches disk
before = sorted(str(p) for p in root.rglob("*")) + sorted(str(p) for p in store.rglob("*"))
d = hc.Clips(demo=True)
check("the demo lists three made-up projects", len(d.projects()) == 3)
d.newProject("Demo two", "")
d.addBin("demo bin")
check("…its backups are made up too", len(d.backups("/demo/Tromsø, November.clips")) == 2 and d.restoreBackup("/demo/x.clips", "/demo/b1.json") == "")
d.renameOpen("Demo three")
check("…and writes nothing", sorted(str(p) for p in root.rglob("*")) + sorted(str(p) for p in store.rglob("*")) == before)

shutil.rmtree(home, ignore_errors=True)
print(f"\n{ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
