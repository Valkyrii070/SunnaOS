"""Run with QT_QPA_PLATFORM=offscreen python3 scripts/tests/mail_search_test.py ."""
import imaplib
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

if hasattr(os, "geteuid") and os.geteuid() == 0:
    sys.exit("Run the Mail tests as an ordinary user.")
root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
sys.path[:0] = [str(root / "apps"), str(root / "shell")]

from PySide6.QtCore import QCoreApplication
import huginn_mail as mail


class IMAP:
    def __init__(self):
        self.folder = ""
        self.validity = None
        self.offline = False
        self.proceed = threading.Event()
        self.fetched = []
        self.searches = []

    def select(self, folder):
        self.folder = folder.strip('"')
        self.validity = b"5"
        return "OK", [b"420"]

    def response(self, _name):
        validity, self.validity = self.validity, None
        return "UIDVALIDITY", [validity]

    def uid(self, command, *args):
        if self.offline:
            raise imaplib.IMAP4.abort("offline")
        if command == "SEARCH":
            if not self.proceed.wait(5):
                raise AssertionError("search was not released")
            if args == (None, "ALL"):
                return "OK", [b" ".join(str(uid).encode() for uid in range(1, 421))]
            self.searches.append((self.folder, args, self.literal))
            if args[0] == "CHARSET":
                raise imaplib.IMAP4.error("BADCHARSET")
            matches = {"receipt": {"Archive": [7], "Sent": [7]}, "broad": {"INBOX": list(range(1, 421))}}
            return "OK", [b" ".join(str(uid).encode() for uid in matches.get(self.literal.decode(), {}).get(self.folder, []))]
        if command == "FETCH":
            ids, fields = args
            self.fetched.append((self.folder, ids, fields))
            if fields == mail.Engine.HEADERS:
                return "OK", [(f"1 (UID {uid} FLAGS (\\Seen) RFC822.SIZE 100".encode(),
                               b"From: Shop <shop@example.com>\r\nSubject: Order confirmation\r\nDate: Mon, 1 Dec 2025 12:00:00 +0000\r\n\r\n")
                              for uid in map(int, ids.split(","))]
            if fields == "(RFC822.SIZE)":
                return "OK", [b"1 (RFC822.SIZE 100)"]
            if fields == "(BODY.PEEK[])":
                return "OK", [(b"1", b"Subject: Order confirmation\r\n\r\nYour receipt is here.")]
            return "OK", []
        raise AssertionError((command, args))

    def shutdown(self):
        pass

    logout = shutdown


def wait_for(condition):
    until = time.monotonic() + 8
    while time.monotonic() < until:
        app.processEvents()
        if condition():
            return
        time.sleep(0.01)
    raise AssertionError("timed out waiting for Mail")


app = QCoreApplication([])
server = IMAP()
with tempfile.TemporaryDirectory() as tmp, patch.object(mail, "MAIL_HOME", Path(tmp)), patch.object(mail.Engine, "_open", return_value=server):
    backend = mail.Mail(demo=True)
    backend._demo = False
    backend._grouped = False
    backend._acct = "test"
    backend._vault = SimpleNamespace(locked=lambda: False)
    cfg = {"id": "test"}
    line = backend._lines["test"] = mail._Line(cfg, None, backend._call.emit, lambda: {})
    errors = []
    backend.failed.connect(errors.append)
    statuses = []
    backend.changed.connect(lambda: statuses.append(backend.searchStatus))
    try:
        line.store.many("INSERT INTO folders (name, role, validity) VALUES (?, ?, 5)", [("INBOX", "inbox"), ("Sent", "sent"), ("Archive", "archive")])
        line.store.many("INSERT INTO messages (folder, uid, subject, stamp, seen, body) VALUES (?, ?, ?, ?, 1, ?)",
                        [(folder, uid, "Recent", uid, None) for folder in ("INBOX", "Archive") for uid in range(21, 421)]
                        + [("Sent", 7, "Payment", 500, "receipt café 100%")])
        backend.search("receipt")
        wait_for(lambda: backend.searchStatus == "Searching the server…")
        assert [(r["id"], r["folder"]) for r in backend.messages] == [("7:Sent", "Sent")]
        server.proceed.set()
        wait_for(lambda: not backend.searchStatus)
        assert {r["id"] for r in backend.messages} == {"7:Archive", "7:Sent"}
        assert server.fetched == [("Archive", "7", mail.Engine.HEADERS)]
        assert ("Archive", ("TEXT",), b"receipt") in server.searches
        backend.read("7:Archive")
        wait_for(lambda: backend.current.get("body") == "Your receipt is here.")
        line.post(lambda engine: engine.sync_folder("Archive"))
        line.jobs.join()
        assert line.store.run("SELECT validity FROM folders WHERE name = 'Archive'")[0]["validity"] == 5
        assert backend.current.get("body") == "Your receipt is here."
        print("Old server mail opens, and cached results appear first with their folder.")

        server.offline = True
        statuses.clear()
        backend.search("CAFÉ 100%")
        wait_for(lambda: "Searching the server…" in statuses and not backend.searchStatus)
        assert [r["id"] for r in backend.messages] == ["7:Sent"]
        assert not errors and not backend.offline
        print("Offline search finds a saved body in Sent and reports no connection error.")

        server.offline = False
        backend.search("broad")
        wait_for(lambda: backend.searchStatus.startswith("More matches"))
        assert len(backend.messages) == mail.SEARCH_LIMIT
        assert {r["id"] for r in backend.messages} == {f"{uid}:INBOX" for uid in range(221, 421)}
        backend.search("")
        assert len(backend.messages) == mail.WINDOW
        print("Broad server searches show the newest 200 matches and tell the reader when there are more.")
    finally:
        server.proceed.set()
        line.stop()
        line.thread.join(6)
        line.store.close()
