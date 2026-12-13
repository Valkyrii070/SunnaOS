"""Sheets: typing a formula (the demo). Brackets come in pairs and a ")" is typed over; brackets left open close with
the cell; clicking cells puts them in (Shift-click a range, Ctrl-click another after a comma, a plain click swaps the
one just put in), also inside brackets that were closed for you; the cells a formula refers to are outlined in
colours. Usage: sheets_formula_ui.py <kit root>"""
import os
import sys
import tempfile

home = tempfile.mkdtemp(prefix="shfx-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache", XDG_DATA_HOME=home + "/data",
                  QT_QPA_PLATFORM="offscreen", HUGINN_SHOT_DELAY="600000")
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
sys.path.insert(0, SRC + "/apps")
sys.path.insert(0, SRC + "/shell")
from PySide6.QtCore import QEvent, QEventLoop, Qt, QTimer, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QGuiApplication, QKeyEvent  # noqa: E402
from PySide6.QtQml import QQmlExpression, qmlContext  # noqa: E402

import huginn_app as ha  # noqa: E402

ok = bad = 0
said = []


def check(name, cond, extra=""):
    global ok, bad
    if cond:
        ok += 1
        print("ok  ", name)
    else:
        bad += 1
        print("FAIL", name, extra, flush=True)


def heard(kind, ctx, msg):
    if "qml" in msg.lower() and ("Error" in msg or "TypeError" in msg or "ReferenceError" in msg or "Unable to assign" in msg):
        said.append(msg)


qInstallMessageHandler(heard)


def settle(ms=150):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def find(item, name):
    if item.objectName() == name:
        return item
    for k in item.childItems():
        hit = find(k, name)
        if hit is not None:
            return hit
    return None


def checks(engine):
    root = engine.rootObjects()[0]
    ctx = qmlContext(root)

    def ev(code):
        e = QQmlExpression(ctx, root, code)
        v = e.evaluate()
        v = v[0] if isinstance(v, tuple) else v
        if e.hasError():
            raise RuntimeError(f"{code}: {e.error().toString()}")
        return v

    def typed():
        return ev("(inBar ? barEdit : cellEdit).text")

    def key(text, k):
        ed = ev("cellEdit")
        for t in (QEvent.KeyPress, QEvent.KeyRelease):
            QGuiApplication.sendEvent(ed, QKeyEvent(t, k, Qt.NoModifier, text))
        settle(40)

    settle(600)
    if not ev("Backend.current"):
        ev("Backend.create()")
        settle(300)
    check("brackets left open close with the cell; brackets in quotes don't count",
          ev("closeParens('=SUM(A1')") == "=SUM(A1)" and ev("closeParens('=IF(A1=\"(\",ROUND(B2,1')") == '=IF(A1="(",ROUND(B2,1))'
          and ev("closeParens('plain (text')") == "plain (text")

    ev("ar = 9; ac = 0; cr = 9; cc = 0; startEdit('=SUM')")
    settle(100)
    key("(", Qt.Key_ParenLeft)
    check("typing ( brings its ), the cursor between them", typed() == "=SUM()" and ev("cellEdit.cursorPosition") == 5, (typed(), ev("cellEdit.cursorPosition")))
    check("…and a click on a cell puts it in, inside the brackets", ev("formulaPoint(0, 0, 0)") and typed() == "=SUM(A1)" and ev("cellEdit.cursorPosition") == 7, typed())
    check("…Shift-click: a range to it", ev(f"formulaPoint(2, 1, {int(Qt.ShiftModifier.value)})") and typed() == "=SUM(A1:B3)", typed())
    check("…Ctrl-click: another, after a comma", ev(f"formulaPoint(4, 2, {int(Qt.ControlModifier.value)})") and typed() == "=SUM(A1:B3,C5)", typed())
    check("…a plain click swaps the one just put in", ev("formulaPoint(5, 3, 0)") and typed() == "=SUM(A1:B3,D6)", typed())
    check("…each outlined in its own colour while typing", ev("refs.length") == 2 and ev("refs[0].colour !== refs[1].colour"))
    key(")", Qt.Key_ParenRight)
    check("typing ) where one already is goes past it", typed() == "=SUM(A1:B3,D6)" and ev("cellEdit.cursorPosition") == len("=SUM(A1:B3,D6)"), (typed(), ev("cellEdit.cursorPosition")))
    key("*", Qt.Key_Asterisk)
    check("after an operator a click adds rather than swaps", ev("formulaPoint(1, 0, 0)") and typed() == "=SUM(A1:B3,D6)*A2", typed())
    ev("endEdit(true)")
    settle(100)
    check("the cell keeps the formula; the outlines go", ev("Backend.raw(9, 0)") == "=SUM(A1:B3,D6)*A2" and ev("refs.length") == 0, ev("Backend.raw(9, 0)"))
    ev("ar = 10; ac = 0; cr = 10; cc = 0; startEdit('=ROUND(A1')")
    ev("endEdit(true)")
    check("a formula left open is closed when the cell is", ev("Backend.raw(10, 0)") == "=ROUND(A1)", ev("Backend.raw(10, 0)"))
    ev("ar = 11; ac = 0; cr = 11; cc = 0; startEdit('=SU')")
    ev("suggest = ['SUM']; takeSuggest('SUM')")
    check("a function picked from the list comes with both brackets", typed() == "=SUM()" and ev("cellEdit.cursorPosition") == 5, typed())
    key("", Qt.Key_Backspace)
    check("…and Backspace between them takes both", typed() == "=SUM", typed())
    ev("endEdit(false)")
    ev("ar = 12; ac = 0; cr = 12; cc = 0; startEdit('plain')")
    check("not a formula: a click doesn't put anything in", not ev("formulaPoint(0, 0, 0)") and typed() == "plain")
    ev("endEdit(false)")
    check("no QML complaints", not said, said[:3])
    QGuiApplication.instance().quit()


def run(engine):
    try:
        checks(engine)
    except Exception as err:                                       # noqa: BLE001
        import traceback
        traceback.print_exc()
        check("the checks ran through", False, repr(err))
        QGuiApplication.instance().quit()


class Engine(ha.QQmlApplicationEngine):
    def load(self, *a):
        super().load(*a)
        QTimer.singleShot(900, lambda: run(self))


ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", "sheets", "--demo", "--shot", os.path.join(home, "shot.png")]
try:
    ha.main()
except SystemExit:
    pass
print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad or ok < 14 else 0)
