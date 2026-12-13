"""The App Store's pages (the demo): the sidebar of places (and only icons in a narrow window); Today with the kit of
the week, the App of the Week, Flathub's trending and new lists and what was updated lately; Kits that start from
Huginn's own apps, with ticks and a question before anything is fetched (what, and how much); a category; Your Apps
with its updates and filters; an app's page with its band, the one button and Flathub or Ubuntu; and no QML
complaints. Shots go to $STORE_UI_SHOTS. Usage: store_ui.py <kit root>"""
import os, sys, tempfile
home = tempfile.mkdtemp(prefix="storeui-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache", XDG_DATA_HOME=home + "/data",
                  QT_QPA_PLATFORM="offscreen", HUGINN_SHOT_DELAY="600000")
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
SHOTS = os.environ.get("STORE_UI_SHOTS", "")
sys.path.insert(0, SRC + "/apps"); sys.path.insert(0, SRC + "/shell")
from PySide6.QtCore import QTimer, QEventLoop, qInstallMessageHandler
from PySide6.QtGui import QGuiApplication
import huginn_app as ha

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
    if "qml" in msg.lower() and ("Error" in msg or "TypeError" in msg or "ReferenceError" in msg or "Unable to assign" in msg or "binding loop" in msg.lower()):
        said.append(msg)
qInstallMessageHandler(heard)


def settle(ms=250):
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


def texts(item, out=None):
    out = [] if out is None else out
    if not item.isVisible():
        return out
    t = item.property("text")
    if isinstance(t, str) and t:
        out.append(t)
    for k in item.childItems():
        texts(k, out)
    return out


def shown(item):
    return item is not None and item.isVisible() and item.width() > 0


def click(item):
    item.clicked.emit()
    settle()


def shot(root, name):
    if SHOTS:
        root.grabWindow().save(os.path.join(SHOTS, name))


def checks(engine):
    root = engine.rootObjects()[0]
    top = root.contentItem()
    store = root.property("app")      # (the current app's map; the backend itself is the context property)
    del store
    settle(700)
    side = {n: find(top, "side-" + n) for n in ("today", "kits", "Create", "Games", "installed", "updates")}
    check("the sidebar: Today, Kits, the categories and your apps", all(shown(x) for x in side.values()), [n for n, x in side.items() if not shown(x)])
    check("…Today chosen to begin with", side["today"].property("selected") is True and not side["kits"].property("selected"))
    words = " · ".join(texts(find(top, "todayPage")))
    check("Today: the kit of the week, starting from Huginn's own apps", shown(find(top, "kitStory")) and "KIT OF THE WEEK" in words and "Built in" in words, words[:300])
    check("…the App of the Week, with its line", shown(find(top, "pickCard")) and "APP OF THE WEEK" in words)
    check("…Flathub's trending list, new apps and what was updated lately", shown(find(top, "trendingCard")) and "TRENDING ON FLATHUB" in words
          and shown(find(top, "shelfNew")) and "New on Flathub" in words and shown(find(top, "shelfRecent")) and "Recently updated" in words)
    shot(root, "store-today.png")

    click(side["kits"])
    page = find(top, "kitsPage")
    words = " · ".join(texts(page))
    check("Kits: each kit, with Sunna's own apps first and what it adds", shown(page) and not shown(find(top, "todayPage")) and all(shown(find(page, "kit-" + k)) for k in ("game", "music", "video", "design"))
          and "Make a game" in words and "Record and produce" in words and "Built in" in words, words[:300])
    game, music = find(page, "kit-game"), find(page, "kit-music")
    gw, mw = " · ".join(texts(game)), " · ".join(texts(music))
    check("…the game kit: Godot built in, Blender added and how much that is, Tiled there but unticked", "Godot · Built in" in gw and "Blender" in gw and "Tiled" in gw
          and "For 2D maps and levels" in gw and "Get Blender" in gw and "to download" in gw and "Godot Engine" not in gw, gw)
    check("…the music kit: Tempo, Audacity ticked, MuseScore there but unticked", "Tempo" in mw and "Audacity" in mw and "MuseScore" in mw and "If you write sheet music" in mw and "Get Audacity" in mw, mw)
    shot(root, "store-kits.png")
    click(find(page, "kitGet-game"))
    ask = find(top, "kitAsk")
    aw = " · ".join(texts(ask))
    check("getting a kit asks first: what, and how much it downloads", shown(ask) and "Get Blender for “Make a game”?" in aw and "GB to download" in aw, aw)
    shot(root, "store-kit-ask.png")
    click(find(ask, "kitAskGet"))
    gw = " · ".join(texts(find(page, "kit-game")))
    check("…and then they're in, and the kit says it's all here", not shown(ask) and "All here" in gw and "All Here" in gw, gw)

    click(side["Games"])
    page = find(top, "browsePage")
    words = " · ".join(texts(page))
    check("a category: its apps as cards", shown(page) and "Games" in words and "SuperTuxKart" in words, words[:200])

    click(side["updates"])
    page = find(top, "libraryPage")
    words = " · ".join(texts(page))
    check("Updates: your apps, the updates ready and Update All", shown(page) and shown(find(page, "updatesBanner")) and "Update All" in words and "updates are ready" in words, words[:300])
    check("…with the apps that have one, each with Update", "Krita" in words and "LibreOffice" in words and words.count("Update") >= 3 and "up to date" not in words, words[:400])
    check("…filtered to the apps with one", side["updates"].property("selected") is True and root.property("libFilter") == "updates")
    shot(root, "store-updates.png")
    click(side["installed"])
    words = " · ".join(texts(find(top, "libraryPage")))
    check("Installed: every app here, filters by where each came from", "Your apps" in words and "From Flathub" in words and "Web apps" in words and "Open" in words, words[:300])
    shot(root, "store-library.png")

    root.setProperty("source", "flathub")
    ha_backend = engine.rootContext().contextProperty("Backend")
    ha_backend.show("org.videolan.VLC")
    settle(400)
    page = find(top, "appPage")
    words = " · ".join(texts(page))
    check("an app's page: its band, name, the one button", shown(page) and shown(find(page, "appBand")) and "VLC" in words and "Get" in words, words[:300])
    check("…Flathub or Ubuntu, said plainly", shown(find(page, "fromSwitch")) and "Flathub" in words and "Ubuntu" in words and "fits in fully" in words, words[:400])
    shot(root, "store-app.png")
    ha_backend.show("org.blender.Blender")
    settle(300)
    words = " · ".join(texts(find(top, "appPage")))
    check("…and the kit an app is in", "In the kit: Make a game" in words, words[:300])
    ha_backend.show("")
    settle(200)

    root.setProperty("width", 820)
    settle(400)
    check("a narrow window: the sidebar is only icons", root.property("narrow") is True and root.property("sidebarWidth") == 60 and side["today"].property("text") == "")
    root.setProperty("view", "today")
    settle(300)
    shot(root, "store-narrow.png")
    check("no QML complaints", not said, said[:5])
    QGuiApplication.instance().quit()


def run(engine):
    try:
        checks(engine)
    except Exception as err:                                       # noqa: BLE001 (a failure, said, and the app still ends)
        import traceback
        traceback.print_exc()
        check("the checks ran through", False, repr(err))
        QGuiApplication.instance().quit()


class Engine(ha.QQmlApplicationEngine):
    def load(self, *a):
        super().load(*a)
        QTimer.singleShot(900, lambda: run(self))


ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", "store", "--demo", "--dark", "--shot", os.path.join(home, "shot.png")]
try:
    ha.main()
except SystemExit:
    pass
print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad or ok < 18 else 0)
