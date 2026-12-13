#!/usr/bin/env python3
"""Mail's cache and the calendar alerts' record (safety audit F42): each connection waits its turn, so reading while mail
is being written works, a search that can't be made says so instead of "No matching messages", no calendar reminder is
lost or said twice when the record is busy, full or damaged, and all the files are readable only by you. Other programs
here are real processes. The way an earlier version opened these files still works on them, and theirs on ours.
Usage: database_wait_test.py <kit root>  (not as root; no server is reached)"""
import datetime as dt
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root")
home = Path(tempfile.mkdtemp(prefix="database-wait-"))
os.environ.update(HOME=str(home), XDG_DATA_HOME=str(home / "d"), XDG_CONFIG_HOME=str(home / "c"), XDG_STATE_HOME=str(home / "s"), XDG_CACHE_HOME=str(home / "k"),
                  XDG_RUNTIME_DIR=str(home / "r"), QT_QPA_PLATFORM="offscreen", DBUS_SESSION_BUS_ADDRESS=f"unix:path={home}/none")
(home / "r").mkdir(mode=0o700)
os.umask(0o022)
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
from PySide6.QtCore import QCoreApplication  # noqa: E402

app = QCoreApplication([])
import huginn_mail as mail  # noqa: E402
import huginn_sessiond as sd  # noqa: E402
import huginn_store  # noqa: E402

passed = failed = 0


def ok(what, cond, extra=""):
    global passed, failed
    passed, failed = (passed + 1, failed) if cond else (passed, failed + 1)
    print("ok  " if cond else "FAIL", what, "" if cond else str(extra)[:600], flush=True)


def until(cond, secs=10.0):
    end = time.monotonic() + secs
    while time.monotonic() < end and not cond():
        app.processEvents()
        time.sleep(0.01)
    return cond()


def modes(path):
    return {p.name[len(path.name):]: oct(stat.S_IMODE(p.stat().st_mode)) for p in path.parent.glob(path.name + "*")}


def pragmas(db):
    return [db.execute(f"PRAGMA {p}").fetchone()[0] for p in ("journal_mode", "busy_timeout", "synchronous")]


HOLD = """
import sqlite3, sys, time
db = sqlite3.connect(sys.argv[1], isolation_level=None)
db.execute("BEGIN EXCLUSIVE" if sys.argv[3] == "all" else "BEGIN IMMEDIATE")
print("held", flush=True)
time.sleep(float(sys.argv[2]))
db.execute("COMMIT")
"""


def held(path, secs, how="write"):
    """Another program in the middle of a change to it."""
    p = subprocess.Popen([sys.executable, "-c", HOLD, str(path), str(secs), how], stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline() == "held\n"
    return p


# ============================================================================================ Mail's cache
OLD_SCHEMA = """CREATE TABLE folders (name TEXT PRIMARY KEY, role TEXT, validity INTEGER DEFAULT 0, synced REAL DEFAULT 0);
CREATE TABLE messages (folder TEXT, uid INTEGER, msgid TEXT, refs TEXT, from_name TEXT, from_addr TEXT, rcpt TEXT, cc TEXT, subject TEXT,
  stamp REAL, seen INTEGER, starred INTEGER, answered INTEGER, attach INTEGER, size INTEGER, snippet TEXT, body TEXT, was_html INTEGER, files TEXT, PRIMARY KEY (folder, uid));
INSERT INTO messages (folder, uid, subject, stamp, body) VALUES ('INBOX', 1, 'From before', 1, 'kept')"""
mail.MAIL_HOME = home / "d/huginn/mail"
mail.MAIL_HOME.mkdir(parents=True)
file = mail.MAIL_HOME / "a b#1.db"                                 # (a name a web address would spoil)
with closing(sqlite3.connect(file)) as db:
    db.executescript(OLD_SCHEMA)
file.chmod(0o644)
store = mail.Store(file)
ok("a cache from before opens, with its mail", [r["subject"] for r in store.run("SELECT subject FROM messages")] == ["From before"])
ok("…with a write-ahead log, a 5 second wait, and normal syncing", pragmas(store._db) == ["wal", 5000, 1], pragmas(store._db))
store.run("UPDATE messages SET seen = 1")
ok("…and it, its -wal and its -shm are yours alone", modes(file) == {"": "0o600", "-wal": "0o600", "-shm": "0o600"}, modes(file))

rows = [("INBOX", n, f"Letter {n}", n, "words " * 50 + ("needle" if n % 10 == 0 else "")) for n in range(2, 3002)]
errors, finds, writing = [], [], threading.Event()


def writer():
    for i in range(0, len(rows), 50):
        store.many("INSERT INTO messages (folder, uid, subject, stamp, body) VALUES (?, ?, ?, ?, ?)", rows[i:i + 50])
    writing.set()


t = threading.Thread(target=writer)
t.start()
while not writing.is_set():
    try:
        finds.append(len(store.find("needle", lambda: True)))
    except sqlite3.Error as err:
        errors.append(err)
t.join()
ok(f"searching while mail arrives never fails ({len(finds)} searches)", not errors and len(finds) > 3 and len(store.find("needle", lambda: True)) == min(300, mail.WINDOW),
   (errors[:1], finds[-3:]))
p = held(file, 1.5)
began = time.monotonic()
found = len(store.find("from before", lambda: True))
quick = time.monotonic() - began
store.run("UPDATE messages SET starred = 1 WHERE uid = 1")
ok("while another program writes: a search doesn't wait, a change waits its turn", found == 1 and quick < 1 and time.monotonic() - began > 1, (found, quick))
p.wait()
try:
    with closing(huginn_store.open_db(file, create=False)) as db:
        db.execute("PRAGMA query_only = ON")
        db.execute("DELETE FROM messages")
    ok("the search's own connection can't change anything", False)
except sqlite3.Error:
    ok("the search's own connection can't change anything", True)

# ---- what the window shows
m = mail.Mail(demo=True)
m._demo = False
m._grouped = False
m._acct = "test"
m._vault = SimpleNamespace(locked=lambda: True)                    # (only this computer is searched)
m._lines["test"] = SimpleNamespace(store=store)
m.search("from before")
until(lambda: m._search_keys)
ok("a search that works shows what it found, and nothing else", [r["subject"] for r in m.messages] == ["From before"] and m.searchStatus == "", m.searchStatus)
real = mail.Store.find


def fails(text):
    def find(*_a):
        raise sqlite3.OperationalError(text)
    return find


mail.Store.find = fails("database is locked")
m.search("from")
ok("one that can't be made says so, in words", until(lambda: "couldn't search" in m.searchStatus) and "Search again in a moment" in m.searchStatus, m.searchStatus)
mail.Store.find = fails("database disk image is malformed")
m.search("before")
ok("…and why, when it isn't just busy", until(lambda: "malformed" in m.searchStatus), m.searchStatus)
m._search_status = "Searching the server…"
ok("…still there while the server is searched", "malformed" in m.searchStatus and "Searching the server" in m.searchStatus)
mail.Store.find = real
m.search("kept")
ok("the next search that works takes it away", until(lambda: m._search_keys) and m.searchStatus == "", m.searchStatus)
m.search("needle")
m.search("from before")                                            # (the first is given up half way)
until(lambda: len(m._search_keys) == 1)
time.sleep(0.3)
app.processEvents()
ok("a search given up for a newer one is no trouble", m.searchStatus == "" and len(m._search_keys) == 1, m.searchStatus)

# ---- an earlier version on the same file: as its Store and its search opened it
with closing(sqlite3.connect(str(file))) as old, closing(sqlite3.connect(file.resolve().as_uri() + "?mode=ro", uri=True)) as reader:
    with old:
        old.execute("UPDATE messages SET subject = 'Changed by the old one' WHERE uid = 1")
    ok("an earlier version can open the cache, change it and search it", reader.execute("SELECT subject FROM messages WHERE uid = 1").fetchone()[0] == "Changed by the old one")
store.close()
with closing(sqlite3.connect(str(file))) as old:
    ok("…on its own too, after this one has closed it", old.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 3001)
    old.execute("PRAGMA journal_mode = DELETE").fetchall()
store = mail.Store(file)
ok("…and back again", pragmas(store._db)[0] == "wal" and len(store.run("SELECT 1 FROM messages")) == 3001)
store.close()
ok("closed properly, only the file itself is left", modes(file) == {"": "0o600"}, modes(file))

# ---- killed in the middle
subprocess.run([sys.executable, "-c", f"""
import os, sys; sys.path[:0] = {sys.path[:2]!r}
import huginn_store
db = huginn_store.open_db({str(file)!r})
db.execute("UPDATE messages SET subject = 'Committed' WHERE uid = 1"); db.commit()
db.execute("UPDATE messages SET subject = 'Half way' WHERE uid = 1")
os._exit(9)"""])
ok("killed half way: what's left over is private too", set(modes(file).values()) == {"0o600"} and "-wal" in modes(file), modes(file))
for log in ("-wal", "-shm"):
    os.chmod(str(file) + log, 0o644)
store = mail.Store(file)
ok("…what was committed is there, the half isn't", store.run("SELECT subject FROM messages WHERE uid = 1")[0]["subject"] == "Committed")
ok("…and a log left readable by others is tightened", set(modes(file).values()) == {"0o600"}, modes(file))
store.close()

# ============================================================================================ calendar alerts
cal, state = home / "d/huginn/calendar.json", home / "s/huginn/calendar-alerts.sqlite3"
state.parent.mkdir(parents=True)
clock = dt.datetime(2030, 1, 2, 13, 55)


def event(key, time_="14:00"):
    return {"id": key, "title": key, "date": "2030-01-02", "time": time_}


said = []


def alerts(notify=None):
    return sd.CalendarAlerts(cal, state, notify or (lambda e, day: said.append(e["title"])), lambda: clock.timestamp())


cal.write_text(json.dumps([event("one"), event("two")]))
with closing(sqlite3.connect(state)) as db:                        # as an earlier version left it
    db.execute("CREATE TABLE alerted (event TEXT, day TEXT, PRIMARY KEY (event, day))")
    db.execute("INSERT INTO alerted VALUES ('one', '')")
    db.commit()
state.chmod(0o644)
open_while = []


def notify(e, _day):
    said.append(e["title"])
    try:
        with closing(sqlite3.connect(state, timeout=0)) as db:
            db.execute("BEGIN EXCLUSIVE")
        open_while.append(False)
    except sqlite3.Error:
        open_while.append(True)


a = alerts(notify)
a.tick()
ok("what an earlier version had said isn't said again; what it hadn't is", said == ["two"], said)
ok("…with the record closed by then", open_while == [False])
ok("…and the record is yours alone", set(modes(state).values()) == {"0o600"}, modes(state))

# busy for a moment, busy for longer
said.clear()
cal.write_text(json.dumps([event("three"), event("four")]))
p = held(state, 1.0, "all")
a = alerts()
a.tick()
ok("a record busy for a moment is waited for", sorted(said) == ["four", "three"], said)
p.wait()
huginn_store.DB_WAIT = 0.1
said.clear()
cal.write_text(json.dumps([event("five"), event("six")]))
a = alerts()
p = held(state, 60, "all")
a.tick()
ok("busy for longer: nothing said yet", said == [])
p.kill()
p.wait()
a.tick()
ok("…and both, once, on the next round", sorted(said) == ["five", "six"], said)
a.tick()
alerts().tick()
ok("…not again after that", len(said) == 2, said)

# busy until the event begins
said.clear()
cal.write_text(json.dumps([event("seven"), event("eight"), event("gone")]))
a = alerts()
p = held(state, 60, "all")
a.tick()
cal.write_text(json.dumps([event("seven"), event("eight")]))
clock = dt.datetime(2030, 1, 2, 14, 0, 10)
a.tick()
ok("the record busy right up to the event: they're said all the same, but not one deleted meanwhile", sorted(said) == ["eight", "seven"], said)
p.kill()
p.wait()
a.tick()
ok("…once", len(said) == 2, said)

# several sessions at once, as real programs
clock = dt.datetime(2030, 1, 2, 13, 55)
huginn_store.DB_WAIT = 5.0
cal.write_text(json.dumps([event(f"many {n}") for n in range(30)]))
TICK = f"""
import sys, time; sys.path[:0] = {sys.path[:2]!r}
from pathlib import Path
import huginn_sessiond as sd
a = sd.CalendarAlerts(Path({str(cal)!r}), Path({str(state)!r}), lambda e, d: print(e["title"]), lambda: {clock.timestamp()!r})
while time.time() < float(sys.argv[1]): pass
for _ in range(3): a.tick()
"""
at = str(time.time() + 4)
ps = [subprocess.Popen([sys.executable, "-c", TICK, at], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(5)]
out = [p.communicate(timeout=60) for p in ps]
lines = sorted(x for o, _ in out for x in o.splitlines())
ok("five sessions looking at once: each reminder exactly once between them", lines == sorted(f"many {n}" for n in range(30)), (len(lines), out[0][1][-300:]))

# damaged
said.clear()
cal.write_text(json.dumps([event("nine")]))
for f in state.parent.glob(state.name + "*"):
    f.unlink()
state.write_bytes(b"not a database, " * 100)
a = alerts()
a.tick()
a.tick()
ok("a damaged record is kept aside, and the reminder is said once", said == ["nine"] and len(list(state.parent.glob(state.name + ".damaged-*"))) == 1, said)
a.tick()
ok("…and noted in the new one", said == ["nine"], said)

# off the session's own thread
said.clear()


class Fake(sd.QObject):
    due = sd.Signal(object, object)
    _calendar_round = None


s = Fake()
threads = []
s.due.connect(lambda e, _d: (said.append(e["title"]), threads.append(threading.current_thread() is threading.main_thread())))
cal.write_text(json.dumps([event("ten")]))
p = held(state, 1.0, "all")
a = alerts(s.due.emit)
began = time.monotonic()
sd.Session.calendar_tick(s, a)
sd.Session.calendar_tick(s, a)
ok("the session doesn't stand still while the record is busy", time.monotonic() - began < 0.3)
ok("…and the reminder comes to it, once", until(lambda: said) and not until(lambda: len(said) > 1, 0.5) and threads == [True], (said, threads))
p.wait()

shutil.rmtree(home, ignore_errors=True)
print(f"database_wait: {passed} passed, {failed} failed")
sys.stdout.flush()
os._exit(1 if failed else 0)
