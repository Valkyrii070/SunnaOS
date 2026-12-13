"""Files: pulling on a file or a selection starts a drag that other apps and folders can take, and the list answers the
mouse again afterwards. With no screen a drag ends as soon as it begins: what it offers is checked, not where it lands.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/files_drag_test.py .
"""
import os
import stat
import sys
import tempfile
import time
import traceback
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

if os.geteuid() == 0:
    sys.exit("run this as an ordinary user")
home = Path(tempfile.mkdtemp(prefix="files-drag-"))
os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "config"), XDG_CACHE_HOME=str(home / "cache"), XDG_DATA_HOME=str(home / "data"),
                  XDG_RUNTIME_DIR=str(home), QT_QPA_PLATFORM="offscreen", DBUS_SESSION_BUS_ADDRESS=f"unix:path={home}/none")
ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
sys.path[:0] = [ROOT + "/apps", ROOT + "/shell"]
from PySide6.QtCore import QCoreApplication, QPoint, Qt, QTimer, QUrl, qInstallMessageHandler  # noqa: E402
from PySide6.QtQml import QQmlExpression, qmlContext  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
import huginn_app as ha  # noqa: E402
import huginn_app_core  # noqa: E402

failures, complaints, finished = [], [], []
qInstallMessageHandler(lambda _kind, _where, said: complaints.append(said) if ".qml" in said else None)
LEFT, PLAIN = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"   {extra}"), flush=True)
    if not cond:
        failures.append(name)


def until(test, seconds=8.0):
    end = time.monotonic() + seconds
    while not test() and time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.005)
    return bool(test())


def checks(engine):
    root = engine.rootObjects()[0]
    offered = []

    def run(code):
        expression = QQmlExpression(qmlContext(root), root, code)
        answer = expression.evaluate()[0]
        if expression.hasError():
            complaints.append(expression.error().toString())
        return answer

    def began():
        if run("dragger.dragging"):
            offered.append((run('dragger.Drag.mimeData["text/uri-list"]').split(),
                            run("dragger.Drag.supportedActions === (Qt.CopyAction | Qt.MoveAction)")))

    run("dragger").draggingChanged.connect(began)

    def spot(name):
        """The middle of a file's tile, in the window."""
        tiles = [root.contentItem()]
        while tiles:
            item = tiles.pop()
            entry = item.property("entry")
            if entry is not None and item.isVisible() and (entry.toVariant() if hasattr(entry, "toVariant") else entry).get("name") == name:
                return item.mapToScene(item.boundingRect().center()).toPoint()
            tiles += item.childItems()
        return None

    def pull(at):
        offered.clear()
        QTest.mousePress(root, LEFT, PLAIN, at)
        for k in range(1, 6):
            QTest.mouseMove(root, at + QPoint(5 * k, 4 * k), 5)
        until(lambda: offered, 3)
        QTest.mouseRelease(root, LEFT, PLAIN, at + QPoint(25, 20))
        until(lambda: False, 0.1)

    def address(name):
        return QUrl.fromLocalFile(str(folder / name)).toString(QUrl.ComponentFormattingOption.FullyEncoded)

    check("the files are shown", until(lambda: spot("a.txt") and spot("b & c.txt")))
    pull(spot("a.txt"))
    check("a file pulled on is offered, to copy or to move", offered == [([address("a.txt")], True)], offered)
    QTest.mouseClick(root, LEFT, PLAIN, spot("b & c.txt"))
    check("the list answers a click after a drag", until(lambda: run("sel.length") == 1) and run("sel[0]") == str(folder / "b & c.txt"), run("sel"))
    QTest.mouseClick(root, LEFT, Qt.KeyboardModifier.ControlModifier, spot("a.txt"))
    pull(spot("b & c.txt"))
    check("a selection goes out together", offered and sorted(offered[0][0]) == sorted([address("a.txt"), address("b & c.txt")]), offered)
    check("nothing was moved by that", sorted(p.name for p in folder.iterdir()) == ["a.txt", "b & c.txt"])
    live_system(run)
    check("no QML complaints", not complaints, complaints[:5])
    finished.append(True)


def live_system(run):
    """There a file's st_dev isn't that of the folders around it: every drag in Files copied, and a short one made "a copy.txt"."""
    really = {"lstat": os.lstat, "stat": os.stat}

    def seen(kind):
        def look(path, *args, **named):
            info = really[kind](path, *args, **named)
            if stat.S_ISDIR(info.st_mode):
                return info
            return SimpleNamespace(**{part: getattr(info, part) for part in dir(info) if part.startswith("st_")} | {"st_dev": info.st_dev + 1})
        return look

    other = folder / "Other"
    other.mkdir()
    things = f"['{folder / 'a.txt'}', '{other}']"
    with mock.patch.object(os, "lstat", seen("lstat")), mock.patch.object(os, "stat", seen("stat")):
        check("on the live system too, a drag on one drive moves", run(f"Backend.dropMoves({things}, '{home}')") is True)
        with mock.patch.object(huginn_app_core, "mount_of", side_effect=OSError("another drive")) as looked_for_another:
            huginn_app_core.move_to_trash(folder / "a.txt")
        check("…and the Trash is the one at home", not looked_for_another.called and (home / "data/Trash/files/a.txt").is_file())
    if Path("/dev/shm").is_dir() and os.stat("/dev/shm").st_dev != os.stat(home).st_dev:
        check("to another drive it copies", run(f"Backend.dropMoves({things}, '/dev/shm')") is False)


def go(engine):
    try:
        checks(engine)
    except Exception:
        traceback.print_exc()
    print(f"\n{'all fine' if finished and not failures else f'failed: {failures}'}", flush=True)
    os._exit(0 if finished and not failures else 1)


class Engine(ha.QQmlApplicationEngine):
    def load(self, *page):
        super().load(*page)
        QTimer.singleShot(1000, lambda: go(self))


folder = home / "Things"
folder.mkdir()
for file_name in ("a.txt", "b & c.txt"):
    (folder / file_name).write_text("words")
ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", "files", str(folder)]
ha.main()
