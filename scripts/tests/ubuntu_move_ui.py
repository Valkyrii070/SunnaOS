"""Settings › Software Update's restart banner (only for the start-up it was asked for in), its Huginn OS card (one set
for the restart, and one a start-up couldn't put in), and its Ubuntu card (the demo): this computer's release, how far it follows (each release,
long-term ones, or staying), a move that's ready with what it changes and its size, one set for the restart with a
way out of it, the result of a move afterwards (and of one that went back by itself), and no QML complaints. Shots
go to $UBUNTU_UI_SHOTS. Usage: ubuntu_move_ui.py <kit root>"""
import json, os, sys, tempfile
from pathlib import Path
from unittest.mock import patch
home = tempfile.mkdtemp(prefix="ubuntuui-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache", XDG_DATA_HOME=home + "/data",
                  QT_QPA_PLATFORM="offscreen", HUGINN_SHOT_DELAY="600000")
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
SHOTS = os.environ.get("UBUNTU_UI_SHOTS", "")
sys.path.insert(0, SRC + "/apps"); sys.path.insert(0, SRC + "/shell")
from PySide6.QtCore import QTimer, QEventLoop, qInstallMessageHandler
from PySide6.QtGui import QAccessible, QGuiApplication
import huginn_app as ha
import huginn_osupdate as osu
import huginn_updates as hu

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


def settle(ms=200):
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
    t = item.property("text")
    if isinstance(t, str) and t and item.isVisible():
        out.append(t)
    for k in item.childItems():
        if k.isVisible():
            texts(k, out)
    return out


def shown(item):
    return item is not None and item.isVisible() and item.width() > 0


def flick_to(item):
    """Scroll the page so the item is at the top."""
    p = item.parentItem()
    while p is not None and p.property("contentY") is None:
        p = p.parentItem()
    if p is not None:
        y = item.mapToItem(p.property("contentItem"), 0, 0).y()
        p.setProperty("contentY", max(0, y - 20))


def shot(root, name):
    if SHOTS:
        root.grabWindow().save(os.path.join(SHOTS, name))


DEMO = hu.ubuntu_view(True)
_stat = os.path.join(home, "stat")
open(_stat, "w").write("cpu  1 2 3\nbtime 1764000000\nprocesses 9\n")
check("this start-up's time is read from the kernel's numbers", hu.boot_time(__import__("pathlib").Path(_stat)) == 1764000000.0)
check("the restart banner stands in the start-up it was asked for in", hu.restart_wanted({"restart": True, "restartBoot": 1000.0}, 1000.0))
check("…and is gone after a restart, so it never asks again and again", not hu.restart_wanted({"restart": True, "restartBoot": 1000.0}, 5000.0))
_old = os.path.join(home, "updates.json")
open(_old, "w").write("{}"); os.utime(_old, (900, 900))
check("…one saved by the older Software Update (no start-up noted) goes once the computer has restarted since it",
      not hu.restart_wanted({"restart": True}, 1000.0, __import__("pathlib").Path(_old)) and hu.restart_wanted({"restart": True}, 800.0, __import__("pathlib").Path(_old)))
check("…and none asked for, none shown", not hu.restart_wanted({"restart": False, "restartBoot": 1000.0}, 1000.0))


def view(**over):
    v = dict(DEMO)
    v.update(over)
    return v


def checks(engine):
    root = engine.rootObjects()[0]
    top = root.contentItem()
    settle(600)
    card = find(top, "ubuntuCard")
    check("Software Update has an Ubuntu card", shown(card))
    flick_to(card)
    settle(300)
    words = " · ".join(texts(card))
    check("…naming this computer's release", "Ubuntu 26.04 LTS" in words and "A long-term release" in words, words[:300])
    track = find(card, "ubuntuTrack")
    check("…how far it follows: each release, the default, said plainly", shown(track) and "Every six months: the newest drivers, graphics and kernel" in words
          and "Each release" in words and "Long-term" in words and "Stay" in words)
    ready = find(card, "ubuntuReady")
    check("…a move that's ready: to what, what it changes, its size, when it goes in", shown(ready) and "Ready: Ubuntu 26.10" in words and "972 packages updated, 59 new" in words
          and "2.1 GB" in words and "restore point first" in words, words[:400])
    check("…with the one button that sets it for the restart", "Move When I Restart" in words and not shown(find(card, "ubuntuSet")) and not shown(find(card, "ubuntuOffer")))
    shot(root, "ubuntu-ready.png")
    hu.ubuntu_view = lambda demo=False: view(set=True)
    UPD.changed.emit()
    settle(300)
    words = " · ".join(texts(card))
    check("set for the restart: said, with Restart and a way out (Not Now)", shown(find(card, "ubuntuSet")) and not shown(find(card, "ubuntuReady"))
          and "Ubuntu 26.10 goes in at the next restart" in words and "Not Now" in words and "Restart" in words, words[:300])
    shot(root, "ubuntu-set.png")
    hu.ubuntu_view = lambda demo=False: view(staged=None, track="lts", next={"name": "yonder", "version": "28.04", "lts": True})
    UPD.changed.emit()
    settle(300)
    words = " · ".join(texts(card))
    check("long-term only, nothing fetched yet: the next long-term release offered, to get ready now", shown(find(card, "ubuntuOffer")) and "Ubuntu 28.04 LTS is available" in words
          and "Get It Ready" in words and "Every two years" in words, words[:300])
    shot(root, "ubuntu-offer.png")
    hu.ubuntu_view = lambda demo=False: view(staged=None, next=None, now={"name": "stonking", "version": "26.10", "lts": False},
                                             last={"moved": True, "version": "26.10", "from": "26.04", "others": ["etc/apt/sources.list.d/steam.list"]})
    UPD.changed.emit()
    settle(300)
    words = " · ".join(texts(card))
    check("after a move: where from, the restore point that takes it back, the sources turned off for it", "Moved to Ubuntu 26.10" in words and "From Ubuntu 26.04" in words
          and "“Before Ubuntu 26.10”" in words and "steam.list" in words and "nine months" in words, words[:400])
    shot(root, "ubuntu-moved.png")
    hu.ubuntu_view = lambda demo=False: view(staged=None, last={"moved": False, "back": True, "version": "26.10", "why": "dpkg: error processing package foo"})
    UPD.changed.emit()
    settle(300)
    words = " · ".join(texts(card))
    check("a move that went back by itself: said, with why", "The move to Ubuntu 26.10 didn't work" in words and "went back to how it was before by itself" in words and "dpkg: error" in words, words[:300])
    shot(root, "ubuntu-back.png")
    oscard = find(top, "osCard")
    flick_to(oscard)
    settle(300)
    words = " · ".join(texts(oscard))
    check("Sunna OS ready, with Restart Later and Restart Now", "Ready: 2026-11-28 · 4b1e9c2" in words and "Restart Later" in words
          and "Restart Now" in words and shown(find(oscard, "osRestart")), words[:300])
    restart, later = find(oscard, "osRestart"), find(oscard, "osFinish")
    check("Restart Now is primary and Restart Later is secondary", shown(restart) and shown(later)
          and restart.property("primary") and not later.property("primary"))
    check("the restart buttons have accessible names in Tab order",
          QAccessible.queryAccessibleInterface(restart).text(QAccessible.Text.Name) == "Restart Now"
          and QAccessible.queryAccessibleInterface(later).text(QAccessible.Text.Name) == "Restart Later"
          and restart.nextItemInFocusChain() == later)
    real_os = hu.os_view
    hu.os_view = lambda demo=False: dict(real_os(True), ready=False, problem="Something went wrong putting it in place (OSError: boom).")
    UPD.changed.emit()
    settle(300)
    words = " · ".join(texts(oscard))
    check("one a start-up couldn't put in: said, with why, and Try Again here instead of a Restart that wouldn't change it",
          "Not put in yet: 2026-11-28 · 4b1e9c2" in words and "OSError: boom" in words and "Try Again" in words and not shown(find(oscard, "osRestart"))
          and "The last try didn't work" not in words, words[:300])
    shot(root, "os-stuck.png")
    hu.os_view = real_os
    check_os_deferral()
    check("no QML complaints", not said, said[:5])
    QGuiApplication.instance().quit()


def check_os_deferral():
    with tempfile.TemporaryDirectory(prefix="os-later-") as temp:
        root = Path(temp)
        kit = osu.state_dir(root) / "staged/test"
        kit.mkdir(parents=True)
        ready = osu.state_dir(root) / "ready"
        old, new, date = "1" * 40, "2" * 40, "2026-11-28"
        osu.write_source(root, "example/HuginnOS", "huginn-os", old, "2026-11-27")
        osu.save_state(root, staged={"sha": new, "kit": str(kit), "date": date})
        osu.mark_ready(root)
        updates = _real_updates()
        messages = []
        updates.said.connect(lambda text, error: messages.append((text, error)))
        stage = osu.stage

        def get(url, *_args):
            assert "/commits/" in url or "/compare/" in url, url
            if "/compare/" in url:
                return b'{"commits":[]}'
            return json.dumps({"sha": new, "commit": {"committer": {"date": date}, "message": "Test update"}}).encode()

        def helper(word, _good, _bad):
            assert word == "stage", word
            assert osu.main([word]) == 0

        with patch.object(hu, "OS_ROOT", root), patch.dict(os.environ, {"HUGINN_OSUPDATE_ROOT": temp}), \
                patch.object(osu, "stage", side_effect=lambda root, **kw: stage(root, get, **kw)), patch.object(updates, "_os_do", side_effect=helper) as command:
            updates.osRestartLater()
            check("Restart Later leaves a queued update ready without invoking a helper",
                  ready.is_file() and osu.source(root)["commit"] == old and not command.called and messages == [("The Sunna OS update will install the next time you restart, before you sign in.", False)])
            ready.unlink()
            updates.osRestartLater()
            check("Restart Later re-arms a missing marker through staging, without applying",
                  ready.is_file() and osu.source(root)["commit"] == old and [call.args[0] for call in command.call_args_list] == ["stage"])
            osu.write_source(root, "example/HuginnOS", "huginn-os", new, date)
            ready.unlink()
            updates.osRestartLater()
            check("Restart Later leaves an already installed commit alone",
                  not ready.exists() and command.call_count == 1 and not hu.os_view()["staged"])
            osu.write_source(root, "example/HuginnOS", "huginn-os", old, "2026-11-27")
            osu.save_state(root, problem="previous apply failed")
            updates.osRestartLater()
            check("Restart Later never re-arms a failed update", not ready.exists() and command.call_count == 1)
        with patch.object(hu, "OS_ROOT", root), patch.object(updates, "_os_do") as command:
            updates.osTryAgain()
            check("Try Again still applies a failed update on the running system", command.call_count == 1 and command.call_args.args[0] == "apply")


UPD = None
_real_updates = hu.Updates


class Updates(_real_updates):
    def __init__(self, *a, **k):
        global UPD
        super().__init__(*a, **k)
        UPD = self


hu.Updates = Updates


def run(engine):
    try:
        checks(engine)
    except Exception as err:                                       # noqa: BLE001 (said as a failure, and the app still ends)
        check("the checks ran through", False, repr(err))
        QGuiApplication.instance().quit()


class Engine(ha.QQmlApplicationEngine):
    def load(self, *a):
        super().load(*a)
        QTimer.singleShot(900, lambda: run(self))


ha.QQmlApplicationEngine = Engine
sys.argv = ["huginn_app.py", "settings", "--page", "updates", "--demo", "--dark", "--shot", os.path.join(home, "shot.png")]
try:
    ha.main()
except SystemExit:
    pass
print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad or ok < 9 else 0)
