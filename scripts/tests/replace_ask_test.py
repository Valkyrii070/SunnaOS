#!/usr/bin/env python3
"""The Save window's "Replace it?": it's about one file, goes away when the name or the folder changes, and Replace only
ever takes that file. What the window answers an app with is checked too, as any app's Save window is this one.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/replace_ask_test.py .       (not as root)
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")
ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
home = Path(tempfile.mkdtemp(prefix="replace-ask-"))
pictures = home / "Pictures"
pictures.mkdir()
(home / "rt").mkdir(mode=0o700)
os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "c"), XDG_DATA_HOME=str(home / "d"), XDG_CACHE_HOME=str(home / "k"),
                  XDG_STATE_HOME=str(home / "s"), XDG_RUNTIME_DIR=str(home / "rt"), QT_QPA_PLATFORM="offscreen")
sys.path[:0] = [str(ROOT / "apps"), str(ROOT / "shell")]

from PySide6.QtCore import QMetaObject, QObject, QPointF, QUrl  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402

import huginn_portal  # noqa: E402
import huginn_shell  # noqa: E402

app = QGuiApplication([])
passed = failed = 0


def check(what, good, extra=""):
    global passed, failed
    passed, failed = passed + bool(good), failed + (not good)
    print("ok  " if good else "FAIL", what, "" if good else str(extra)[:400], flush=True)


_tokens, settings, theme = huginn_shell.make_theme(True, False, "", persist=False, app="files")
chooser, engine = huginn_portal.Chooser(), QQmlApplicationEngine()
for name, value in (("Theme", theme), ("Settings", settings), ("Chooser", chooser)):
    engine.rootContext().setContextProperty(name, value)
answers = []
chooser.finished.connect(lambda code, results: answers.append((code, {k: v.unpack() for k, v in results.items()})))


def start():
    """An app asks to save Old.txt, and the window is in the folder where both files are."""
    answers.clear()
    chooser.ask("save", "", "Save the text", {"current_name": "Old.txt", "filters": [("Text", [(0, "*.txt")])]})
    chooser.open(str(pictures))


def press_save(name):
    """The name typed and Save pressed: what the window asks then."""
    name_box.setProperty("text", name)
    QMetaObject.invokeMethod(window, "go")
    return window.property("ask")


def press_replace():
    QMetaObject.invokeMethod(window.findChild(QObject, "replaceYes"), "clicked")


try:
    for name in ("Old.txt", "Other.txt"):
        (pictures / name).write_text("keep me")
        (home / name).write_text("keep me")
    start()
    engine.load(QUrl.fromLocalFile(str(ROOT / "apps/qml/FileChooser.qml")))
    window = engine.rootObjects()[0]
    name_box = window.findChild(QObject, "name")

    check("Save on a file that's there asks first, and answers nothing yet", press_save("Old.txt") == "replace" and answers == [], answers)
    name_box.setProperty("text", "Other.txt")
    check("typing another name takes the question away", window.property("ask") == "")
    check("Save asks about that one", press_save("Other.txt") == "replace")
    chooser.open(str(home))
    check("going to another folder takes the question away", window.property("ask") == "")

    chooser.open(str(pictures))
    press_save("Old.txt")
    press_replace()
    uri = "file://" + str(pictures / "Old.txt")
    replaced = answers[0] if answers else None
    check("Replace answers once, with the file asked about", len(answers) == 1 and replaced[0] == 0 and replaced[1]["uris"] == [uri], answers)

    start()
    chooser.save("Old.txt")
    chooser.setName("Other.txt")
    chooser.open(str(home))
    chooser.replace()
    check("even if the name and folder changed without the window noticing", [a[1].get("uris") for a in answers] == [[uri]], answers)

    start()
    chooser.save("~/Old.txt")                               # a whole path typed in, not a name
    chooser.replace()
    check("a file named by its whole path is that file", [a[1].get("uris") for a in answers] == [["file://" + str(home / "Old.txt")]], answers)

    start()
    chooser.replace()
    check("Replace with nothing asked answers nothing", answers == [], answers)

    start()
    chooser.save("New.txt")
    check("any app gets the same kind of answer as before, replacing or not", answers[0][1].keys() == replaced[1].keys() == {"uris", "choices", "writable", "current_filter"}
          and {**answers[0][1], "uris": 0} == {**replaced[1], "uris": 0} and replaced[1]["writable"] is True and replaced[1]["current_filter"] == ("Text", [(0, "*.txt")]), answers)
    # a long way down, in a narrow window, asked by an app with a long name
    deep = home.joinpath(*["A folder with a long name"] * 4)
    deep.mkdir(parents=True)
    start()
    chooser._app = "org.example.An_App_With_A_Very_Long_Name_Indeed"
    chooser.open(str(deep))
    window.setProperty("width", 720)
    app.processEvents()
    top, path, crumbs, search = (window.findChild(QObject, name) for name in ("top", "path", "crumbs", "search"))
    left = path.mapToScene(QPointF(0, 0)).x()
    check("a long path ends before the search box", left + path.width() <= search.mapToScene(QPointF(0, 0)).x(), (left, path.width()))
    check("…and what shows of it is its end", path.width() > 40 and abs(crumbs.x() + crumbs.width() - path.width()) < 1, (crumbs.x(), crumbs.width()))
    check("…and it begins after the window's name", top.x() >= window.property("titleEnd"), (top.x(), window.property("titleEnd")))
    check("the window itself wrote nothing", sorted(p.name for p in pictures.iterdir()) == ["Old.txt", "Other.txt"]
          and all((folder / n).read_text() == "keep me" for folder in (pictures, home) for n in ("Old.txt", "Other.txt")))
finally:
    shutil.rmtree(home, ignore_errors=True)
print(f"{passed} passed, {failed} failed")
sys.stdout.flush()
os._exit(1 if failed else 0)
