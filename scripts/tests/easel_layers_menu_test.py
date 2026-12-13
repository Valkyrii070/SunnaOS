#!/usr/bin/env python3
"""Easel: layers by right-click and by key (from testing on the PC, 2026-11-29). A layer clicked in the panel is the
last thing picked, so Delete takes it away (and the next one down after it); once the picture is worked on again,
Delete is for what's selected. New folders, and layers put in them. Tools say their keys; Alt-click picks a colour
with the brush; a right click on the picture asks for the menu instead of painting. And the window itself: the
menus there, with each one's keys beside it.  Usage: easel_layers_menu_test.py <kit root>  (not as root)"""
import os
import sys
import tempfile
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else ".").resolve()
WINDOW = "--window" in sys.argv
if os.geteuid() == 0:
    sys.exit("not as root")
home = tempfile.mkdtemp(prefix="easel-menu-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/d", XDG_CONFIG_HOME=home + "/c", QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"))
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QMouseEvent  # noqa: E402

if not WINDOW:
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
import huginn_easel_ui as eu  # noqa: E402

passed = failed = 0


def ok(what, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok  ", what)
    else:
        failed += 1
        print("FAIL", what, extra)


def names(e):
    return [x["name"] for x in e.doc.layers]



def model_checks():
    global e
    e = eu.Easel(False, "")
    e.newDoc(200, 150, "#FFFFFF")
    msgs = []
    e.said.connect(lambda m, bad: msgs.append(m))
    e.addLayer("pixel")
    e.addLayer("pixel")
    ok("a new layer is the last thing picked", e.layerPicked and names(e)[-1].startswith("Layer") and len(names(e)) == 3, names(e))
    e.selectAll()
    e.press(10, 10, 1, 0)
    e.release(12, 12, 0)
    ok("…working on the picture isn't", not e.layerPicked)
    before = names(e)
    e.deleteKey()
    ok("Delete then is for what's selected: the layers stay", names(e) == before, names(e))
    top = e.doc.layers[-1]["id"]
    e.pickLayer(top)
    ok("a layer clicked in the panel is picked", e.layerPicked and e.doc.active == top)
    e.deleteKey()
    ok("…and Delete takes it away", top not in [x["id"] for x in e.doc.layers] and len(e.doc.layers) == len(before) - 1, names(e))
    ok("…the next one down is picked: Delete again takes that too", e.layerPicked)
    e.deleteKey()
    e.deleteKey()
    ok("never the last layer: said instead", len(e.doc.layers) == 1 and any("at least one layer" in m for m in msgs), (names(e), msgs))
    e.undo()
    e.undo()
    ok("undone, they come back", len(e.doc.layers) == 3, names(e))

    e.addLayer("pixel")
    layer = e.doc.active
    e.newFolder()
    folder = e.doc.layer()
    ok("New Folder: an empty folder above the layer, picked", folder["kind"] == "group" and folder["name"].startswith("Folder") and e.layerPicked
       and e.doc.index(folder["id"]) == e.doc.index(layer) + 1, names(e))
    e.pickLayer(layer)
    e.groupLayer()
    ok("Put in a Folder (Ctrl+G): a folder round it, called a folder", e.doc.layer()["kind"] == "group" and e.doc.layer()["name"].startswith("Folder")
       and e.doc.layer(layer)["group"] == e.doc.layer()["id"])

    tools = {t["id"]: t["key"] for t in e.tools}
    ok("each tool says its key", tools["brush"] == "B" and tools["move"] == "V" and tools["select"] == "M" and tools["lasso"] == "L", tools)

    p2 = eu.Easel(False, "")
    p2.newDoc(120, 90, "#123456")
    p2.setTool("brush")
    p2.setColour("fg", "#000000")
    steps = len(p2.steps)
    p2.press(50, 50, 1, eu.ALT)
    p2.release(50, 50, 0)
    ok("Alt-click with the brush picks the colour there, and paints nothing", p2.fg.upper() == "#123456" and len(p2.steps) == steps, (p2.fg, p2.steps[-2:]))

    view = eu.EaselView()
    view.setWidth(400)
    view.setHeight(300)
    view.backend = p2
    asked = []
    view.menuWanted.connect(lambda x, y, colour: asked.append((x, y, colour)))
    p2.setColour("fg", "#000000")
    view.mousePressEvent(QMouseEvent(QEvent.MouseButtonPress, QPointF(200, 150), QPointF(200, 150), Qt.RightButton, Qt.RightButton, Qt.NoModifier))
    view.mouseReleaseEvent(QMouseEvent(QEvent.MouseButtonRelease, QPointF(200, 150), QPointF(200, 150), Qt.RightButton, Qt.NoButton, Qt.NoModifier))
    ok("a right click on the picture asks for the menu (with Pick This Colour, for the brush), and paints nothing",
       asked == [(200.0, 150.0, True)] and len(p2.steps) == steps and p2.fg.upper() == "#000000", (asked, p2.steps[-2:], p2.fg))
    view.pickColourAtMenu()
    ok("…Pick This Colour takes the colour where it was clicked", p2.fg.upper() == "#123456", p2.fg)

# ---------------------------------------------------------------- the window: the menus are there, with keys
import huginn_app as ha  # noqa: E402
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtQml import QQmlExpression, qmlContext  # noqa: E402


def settle(ms=200):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def checks(engine):
    root = engine.rootObjects()[0]
    ctx = qmlContext(root)

    def ev(code):
        x = QQmlExpression(ctx, root, code)
        v = x.evaluate()
        if x.hasError():
            raise RuntimeError(f"{code}: {x.error().toString()}")
        return v[0] if isinstance(v, tuple) else v
    settle(600)
    if not ev("Backend.hasDoc"):
        ev("Backend.newDoc(300, 200, '#FFFFFF')")
        settle(300)
    ev("Backend.addLayer('pixel')")
    ev("menuAt(300, 200, 'layer', false)")
    settle(150)
    import json
    items = json.loads(ev("JSON.stringify(ctxItems.map(function (i) { return i[0] + '|' + (keysFor[i[1]] || '') }))"))
    ok("a layer's menu: rename, settings, duplicate (Ctrl+J), delete (Del), folders, new layers",
       {"Rename…|Double-click", "Layer Settings…|", "Duplicate|Ctrl+J", "Delete|Del", "Put in a Folder|Ctrl+G", "New Pixel Layer|Ctrl+Shift+N", "New Folder|"} <= set(items), items)
    n = ev("Backend.layers.length")
    ev("ctxDo('duplicate')")
    ok("…Duplicate there makes a copy", ev("Backend.layers.length") == n + 1 and ev("ctxKind") == "")
    ev("menuAt(300, 200, 'canvas', true)")
    canvas = json.loads(ev("JSON.stringify(ctxItems.map(function (i) { return i[0] }))"))
    ok("the picture's menu: Pick This Colour, new layers and folders, paste, select", canvas[0] == "Pick This Colour" and "New Pixel Layer" in canvas
       and "New Folder" in canvas and "Paste" in canvas and "Select All" in canvas, canvas)
    ev("ctxDo('newfolder')")
    ok("…New Folder from it", ev("Backend.activeLayer.kind") == "group")
    ok("the top menu's items show their keys", ev("keysFor['all']") == "Ctrl+A" and ev("keysFor['group']") == "Ctrl+G" and ev("keysFor['quickmask']") == "Q")
    QGuiApplication.instance().quit()


def run(engine):
    try:
        checks(engine)
    except Exception as err:                                       # noqa: BLE001
        import traceback
        traceback.print_exc()
        ok("the window checks ran through", False, repr(err))
        QGuiApplication.instance().quit()


class Engine(ha.QQmlApplicationEngine):
    def load(self, *a):
        super().load(*a)
        QTimer.singleShot(900, lambda: run(self))


if not WINDOW:
    model_checks()
    import subprocess
    out = subprocess.run([sys.executable, __file__, str(KIT), "--window"], capture_output=True, text=True, timeout=240).stdout
    print(out.rsplit("\n", 2)[0] if out.strip() else "FAIL the window checks didn't run")
    last = out.strip().splitlines()[-1] if out.strip() else "0 passed, 1 failed"
    w_ok, w_bad = int(last.split()[0]), int(last.split()[2])
    passed, failed = passed + w_ok, failed + w_bad
    print(f"{passed} passed, {failed} failed")
    sys.exit(1 if failed or passed < 19 else 0)
ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", "easel", "--demo", "--shot", os.path.join(home, "shot.png")]
os.environ["HUGINN_SHOT_DELAY"] = "600000"
try:
    ha.main()
except SystemExit:
    pass
print(f"{passed} passed, {failed} failed")
