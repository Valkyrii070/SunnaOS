"""The desktop's files (shell/qml/DesktopIcons.qml), as drawn: a selection box chooses the icons it touches, Ctrl-click
adds or takes one away, a drag of one of several chosen carries them all (as a list of files for the app it's
dropped on), and an app that opens files takes them dropped on its window (GlassWindow's DropArea, in the apps that
say dropOpens). Usage: desk_icons_ui.py <kit root>"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
KIT = sys.argv[1] if len(sys.argv) > 1 else "/home/claude/huginn-os"
sys.path[:0] = [KIT + "/shell", KIT + "/apps"]
tmp = tempfile.mkdtemp()
os.environ.update(XDG_CONFIG_HOME=tmp + "/c", HOME=tmp)
from PySide6.QtCore import QEventLoop, QPointF, Qt, QTimer, QUrl, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlComponent, QQmlEngine  # noqa: E402
from PySide6.QtQuick import QQuickWindow  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

app = QGuiApplication([])
import huginn_shell as sh  # noqa: E402
import huginn_stacks as st  # noqa: E402

ok = fail = 0
said = []


def check(name, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
        print("ok  ", name)
    else:
        fail += 1
        print("FAIL", name, extra)


qInstallMessageHandler(lambda kind, ctx, msg: said.append(msg) if "qml" in msg.lower() and ("Error" in msg or "TypeError" in msg or "ReferenceError" in msg) else None)


def settle(ms=150):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


desk = Path(tmp) / "Desktop"
desk.mkdir()
for n in ("a.txt", "b.txt", "c.txt", "d.txt"):
    (desk / n).write_text(n)
st.desktop_folder = lambda: desk
stacks = st.Stacks(False)
tokens, settings, theme = sh.make_theme(True, False, "", persist=False)
eng = QQmlEngine()
eng.rootContext().setContextProperty("Stacks", stacks)
eng.rootContext().setContextProperty("Theme", theme)
eng.rootContext().setContextProperty("Settings", settings)
eng.addImportPath(KIT + "/shell/qml")
win = QQuickWindow()
win.resize(1200, 800)
comp = QQmlComponent(eng, QUrl.fromLocalFile(KIT + "/shell/qml/DesktopIcons.qml"))
icons = comp.create()
check("it loads", icons is not None, [e.toString() for e in comp.errors()])
icons.setParentItem(win.contentItem())
icons.setWidth(1200)
icons.setHeight(800)
win.show()
settle(500)
laid = icons.property("laid")
laid = [(x["file"]["name"], x["c"], x["r"]) for x in laid.toVariant()] if hasattr(laid, "toVariant") else [(x["file"]["name"], x["c"], x["r"]) for x in laid]
check("four files, laid down the right-hand column", [x[1] for x in laid] == [0, 0, 0, 0] and [x[2] for x in laid] == [0, 1, 2, 3], laid)


def cell_centre(c, r):
    cx = icons.property("width") - 20 - (c + 1) * 104 + 52
    return QPointF(cx, 44 + r * 104 + 52)


def chosen():
    v = icons.property("chosen")
    v = v.toVariant() if hasattr(v, "toVariant") else v
    return sorted(k for k, on in (v or {}).items() if on)


# a selection box from beside the first icon down past the second
start, end = QPointF(icons.property("width") - 140, 30), QPointF(icons.property("width") - 40, 44 + 104 + 60)
QTest.mousePress(win, Qt.LeftButton, Qt.NoModifier, start.toPoint())
for k in range(1, 9):
    QTest.mouseMove(win, (start + (end - start) * (k / 8)).toPoint())
settle(60)
check("a selection box chooses the icons it touches", chosen() == ["a.txt", "b.txt"], chosen())
QTest.mouseRelease(win, Qt.LeftButton, Qt.NoModifier, end.toPoint())
settle(60)
QTest.mouseClick(win, Qt.LeftButton, Qt.ControlModifier, cell_centre(0, 3).toPoint())
settle(60)
check("Ctrl-click adds one", chosen() == ["a.txt", "b.txt", "d.txt"], chosen())
QTest.mouseClick(win, Qt.LeftButton, Qt.ControlModifier, cell_centre(0, 0).toPoint())
settle(60)
check("…and takes one away", chosen() == ["b.txt", "d.txt"], chosen())
from PySide6.QtQml import QQmlExpression, qmlContext  # noqa: E402
urls = QQmlExpression(qmlContext(icons), icons, "urlsFor('d.txt')").evaluate()
urls = urls[0] if isinstance(urls, tuple) else urls
urls = urls.toVariant() if hasattr(urls, "toVariant") else urls
check("a drag of one chosen carries every one chosen", sorted(Path(QUrl(u).toLocalFile()).name for u in urls) == ["b.txt", "d.txt"], urls)
QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, cell_centre(0, 2).toPoint())
settle(60)
check("a plain click chooses just that one", chosen() == ["c.txt"], chosen())
QTest.mousePress(win, Qt.LeftButton, Qt.NoModifier, QPointF(200, 400).toPoint())
QTest.mouseRelease(win, Qt.LeftButton, Qt.NoModifier, QPointF(200, 400).toPoint())
settle(60)
check("a click on the empty desktop chooses nothing", chosen() == [], chosen())
check("no QML complaints", not said, said[:3])

gw = (Path(KIT) / "apps/qml/GlassWindow.qml").read_text()
check("an app window takes files dropped on it, when the app opens files", "DropArea { id: fileDrop" in gw and "Drop to open in" in gw)
check("…Writer, Sheets, Slides, Easel, PDF Reader and Code say they do",
      all("dropOpens: true" in (Path(KIT) / f"apps/qml/{a}.qml").read_text() for a in ("Writer", "Sheets", "Slides", "Easel", "Documents", "Code")))
print(f"{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
