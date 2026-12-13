"""Offscreen check for Bifrost's discovery guidance and Look again action."""
import os
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QTimer, Slot
from PySide6.QtGui import QAccessible, QGuiApplication

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
sys.path[:0] = [str(root / "apps"), str(root / "shell")]
import huginn_app as ha
import huginn_extra as extra


class EmptyPhone(extra.Phone):
    def __init__(self, demo, target):
        super().__init__(demo, target)
        self._devices = []
        self._picked = ""
        self.looked = False

    @Slot()
    def refresh(self):
        self.looked = True


def visible_items(item):
    if item.isVisible():
        yield item
        for child in item.childItems():
            yield from visible_items(child)


def check(engine):
    global passed
    try:
        window = engine.rootObjects()[0]
        items = list(visible_items(window.contentItem()))
        words = {item.property("text") for item in items if isinstance(item.property("text"), str)}
        assert {"Looking for your phone…", "1. Install KDE Connect on your phone and open it.",
                "2. Join the same Wi-Fi as this computer.",
                "3. Allow it to find devices on your network if your phone asks.", "Bifrost Help"} <= words, words
        button = next(item for item in items if item.objectName() == "lookAgain")
        iface = QAccessible.queryAccessibleInterface(button)
        assert iface.text(QAccessible.Text.Name) == "Look again"
        iface.actionInterface().doAction("Press")
        assert engine.rootContext().contextProperty("Backend").looked
    except Exception as err:
        print(f"FAIL Bifrost setup guidance or Look again: {err!r}", flush=True)
    else:
        print("ok   Bifrost setup guidance and accessible Look again action", flush=True)
        passed = True
    QGuiApplication.instance().quit()


class Engine(ha.QQmlApplicationEngine):
    def load(self, *args):
        super().load(*args)
        QTimer.singleShot(250, lambda: check(self))


passed = False
extra.Phone = EmptyPhone
ha.QQmlApplicationEngine = Engine
with tempfile.TemporaryDirectory(prefix="phone-ui-") as tmp:
    os.environ.update(HOME=tmp, XDG_CONFIG_HOME=tmp + "/config", XDG_CACHE_HOME=tmp + "/cache",
                      XDG_DATA_HOME=tmp + "/data", QT_QPA_PLATFORM="offscreen", HUGINN_SHOT_DELAY="5000")
    shot = Path(tmp) / "phone.png"
    sys.argv = ["huginn_app.py", "phone", "--demo", "--shot", str(shot)]
    try:
        ha.main()
    except SystemExit as err:
        if err.code:
            raise
    sys.exit(0 if passed else 1)
