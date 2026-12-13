#!/usr/bin/env python3
"""Contacts, the calendar, reminders and the lists of accounts are readable only by you (safety audit F46), whichever
program wrote them last: the app's own window, Sunna sync, an online account, Mail. Each writer starts from a file left
readable by everyone, as an earlier version wrote it. And the files nothing has written since are tightened at sign-in.
Usage: private_files_test.py <kit root>  (not as root; no account or server is reached)"""
import json
import os
import shutil
import stat
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root")
home = Path(tempfile.mkdtemp(prefix="private-files-"))
os.environ.update(HOME=str(home), XDG_DATA_HOME=str(home / "d"), XDG_CONFIG_HOME=str(home / "c"), XDG_STATE_HOME=str(home / "s"), XDG_CACHE_HOME=str(home / "k"),
                  XDG_RUNTIME_DIR=str(home / "r"), QT_QPA_PLATFORM="offscreen", DBUS_SESSION_BUS_ADDRESS=f"unix:path={home}/none")
(home / "r").mkdir(mode=0o700)
os.umask(0o022)                                                    # (what Ubuntu gives everyone)
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
from PySide6.QtCore import QCoreApplication  # noqa: E402

app = QCoreApplication([])
import huginn_accounts as ha  # noqa: E402
import huginn_app_calendar  # noqa: E402
import huginn_mail  # noqa: E402
import huginn_more  # noqa: E402
import huginn_reminders  # noqa: E402
import huginn_sync  # noqa: E402

passed = failed = 0
DATA = home / "d" / "huginn"
EVENT = {"id": "e1", "date": "2030-01-02", "title": "Dentist", "time": "10:00"}
CARD = "BEGIN:VCARD\r\nVERSION:3.0\r\nUID:c1\r\nFN:Astrid Berg\r\nEND:VCARD\r\n"


def ok(what, cond, extra=""):
    global passed, failed
    passed, failed = (passed + 1, failed) if cond else (passed, failed + 1)
    print("ok  " if cond else "FAIL", what, "" if cond else str(extra)[:600], flush=True)


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


def loose(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o644)
    return path


def written(what, path, start, write, has):
    loose(path, start)
    write()
    ok(what, mode(path) == 0o600 and has in path.read_text(), (oct(mode(path)), path.read_text()[:200]))
    path.unlink()
    write()
    ok("…and when it makes the file", mode(path) == 0o600, oct(mode(path)))


calendar, contacts, reminders = DATA / "calendar.json", DATA / "contacts.vcf", DATA / "reminders.json"


def calendar_window():
    w = huginn_app_calendar.Calendar(False)
    w.select("2030-01-03")
    w.add("Lunch", "12:00")
    assert w._later.settle()


def contacts_window():
    w = huginn_more.Contacts(file=contacts)
    w.save("", {"name": "Ingrid Moe"})
    assert w._later.settle()


local = huginn_sync.Local(notes=home / "Notes", reminders=reminders, settings=home / "c/settings.json", name="Other")
new_event, new_card = dict(EVENT, id="e2", title="Synced"), dict(huginn_more.read_vcards(CARD)[0], id="c2", name="Synced Person")
BID = huginn_sync.bifrost_item_id
written("Calendar's own window", calendar, json.dumps([EVENT]), calendar_window, "Lunch")
written("Sunna sync's calendar", calendar, json.dumps([EVENT]), lambda: local.apply_calendar({BID("event", "e2"): {"event": new_event}}), "Synced")
written("an online account's calendar", calendar, json.dumps([EVENT]), lambda: ha.merge_calendar("a1", [dict(new_event, account="a1")]), "Synced")
written("Contacts' own window", contacts, CARD, contacts_window, "Ingrid")
written("Sunna sync's contacts", contacts, CARD, lambda: local.apply_contacts({BID("card", "c2"): {"card": new_card}}), "Synced Person")
written("an online account's contacts", contacts, CARD, lambda: ha.merge_contacts("a1", [CARD.replace("Astrid", "Online").replace("c1", "c3")]), "Online Berg")
written("the Reminders app", reminders, json.dumps({"lists": ["Reminders"], "items": []}), lambda: huginn_reminders.add_reminder("Milk"), "Milk")
written("Sunna sync's reminders", reminders, json.dumps({"lists": ["Reminders"], "items": []}),
        lambda: local.apply_reminders({BID("reminder", "r9"): {"item": {"id": "r9", "title": "Bread", "list": "Reminders"}}}), "Bread")

ACCT = {"id": "a1", "provider": "google", "email": "astrid@example.org", "name": "Astrid", "services": {"mail": True}}
written("the list of online accounts", ha.LIST_FILE, json.dumps([]), lambda: ha.write_list([ACCT]), "astrid@example.org")
written("how their last round went", ha.STATE_DIR / "status.json", "{}", lambda: ha.write_status({"a1": {"error": ""}}), "a1")
vault = SimpleNamespace(set_secret=lambda *_a: None)
written("Mail's list, from Online Accounts", ha.MAIL_HOME / "accounts.json", "[]", lambda: ha.set_mail(ACCT, {"refresh": "x"}, vault, True), "astrid@example.org")
fake = SimpleNamespace(_accounts=[{"id": "m1", "email": "me@example.org"}], _list_stamp=lambda: None)
written("Mail's list, from Mail", ha.MAIL_HOME / "accounts.json", "[]", lambda: huginn_mail.Mail._save_accounts(fake), "me@example.org")
ok("an older version's reader takes the account list as it's written", ha.read_list()[0]["id"] == "a1")

# ---- what an earlier version left
files = [loose(p, "[]") for p in (calendar, contacts, reminders, ha.LIST_FILE, ha.STATE_DIR / "status.json", ha.STATE_DIR / "a1.cal.json", ha.MAIL_HOME / "accounts.json",
                                  DATA / "calendar.json.damaged-20260101-000000", DATA / "contacts.vcf.damaged-20260101-000000")]
other = loose(DATA / "weather.json", "{}")
import huginn_sessiond  # noqa: E402

before = {p: (p.read_text(), p.stat().st_mtime_ns) for p in files}
huginn_sessiond.Session.keep_private()
ok("at sign-in, each file from before becomes yours alone", all(mode(p) == 0o600 for p in files), {p.name: oct(mode(p)) for p in files})
ok("…unchanged, so no window thinks it was edited", {p: (p.read_text(), p.stat().st_mtime_ns) for p in files} == before)
ok("…and nothing else is touched", mode(other) == 0o644)
calendar.unlink()
elsewhere = loose(home / "shared" / "team.json", "[]")
calendar.symlink_to(elsewhere)
contacts.unlink()
reminders.unlink()
os.mkfifo(reminders)
huginn_sessiond.Session.keep_private()
ok("a link to a file elsewhere is left as it is, a missing file and an odd one don't matter", mode(elsewhere) == 0o644 and not contacts.exists())

real = os.fchmod


def refused(*_a):
    raise PermissionError(1, "Operation not permitted")


loose(contacts, "")
os.fchmod = refused
huginn_sessiond.Session.keep_private()
os.fchmod = real
ok("a place without permissions is no error", mode(contacts) == 0o644)

shutil.rmtree(home, ignore_errors=True)
print(f"private_files: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
