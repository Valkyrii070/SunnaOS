"""Words that come from somewhere else (a mail's subject, a file's name, a notification, a calendar entry) are shown as
they are. Qt reads text that looks like HTML as HTML unless it's told not to, and then a subject with <img src=…> in it
fetches that picture from the web: whoever sent it learns that it was seen, and from where.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/plain_text_test.py .
"""
import http.server
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("run this as an ordinary user")
ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
home = tempfile.mkdtemp(prefix="plain-text-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home, QT_QPA_PLATFORM="offscreen")
sys.path[:0] = [str(ROOT / "shell"), str(ROOT / "apps")]
from PySide6.QtCore import QUrl  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQuick import QQuickView  # noqa: E402
from huginn_shell import make_theme  # noqa: E402

# Plain Text items (not Label) that show words from outside: each says what it is, right where it begins
SHOWS_OUTSIDE_WORDS = ("apps/qml/SessionUi.qml", "shell/qml/GreeterTile.qml")
WAIT_SECONDS = 1.5                          # long enough for a picture to be asked for from this same computer

fetched = []


class Web(http.server.BaseHTTPRequestHandler):
    """Stands in for a stranger's web server, and notes what is fetched from it."""

    def do_GET(self):
        fetched.append(self.path)
        self.send_error(404)

    def log_message(self, *_args):
        pass


web = http.server.HTTPServer(("127.0.0.1", 0), Web)
threading.Thread(target=web.serve_forever, daemon=True).start()
app = QGuiApplication([])
_tokens, _settings, theme = make_theme(False, False, "", False)


def show(page: str, extra: dict) -> None:
    """Show one of the shared parts with a picture's address in its words, for a moment."""
    view = QQuickView()
    view.rootContext().setContextProperty("Theme", theme)
    view.setSource(QUrl.fromLocalFile(str(ROOT / page)))
    item = view.rootObject()
    assert item is not None, view.errors()
    for name, value in extra.items():
        item.setProperty(name, value)
    item.setProperty("text", f'Hello <img src="http://127.0.0.1:{web.server_port}/{page}.png">')
    view.show()
    end = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    view.close()


show("apps/qml/Label.qml", {"textFormat": 4})                        # (4 is Text.StyledText: with it, the picture is fetched)
assert fetched, "this test would not notice a picture being fetched"
fetched.clear()
for part in ("apps/qml/Label.qml", "shell/qml/Label.qml", "apps/qml/Toast.qml"):
    show(part, {})
    assert not fetched, f"{part} read a name as HTML and fetched {fetched}"
    print("ok  ", part, "shows words as they are")

for page in SHOWS_OUTSIDE_WORDS:
    for number, line in enumerate((ROOT / page).read_text(encoding="utf-8").splitlines(), 1):
        for found in re.finditer(r"(?<![A-Za-z.])Text \{", line):
            assert line[found.end():].startswith(" textFormat: Text.PlainText;"), f"{page}:{number}: this Text doesn't say it is plain"
    print("ok  ", page, "says so for every Text")
print("all fine")
