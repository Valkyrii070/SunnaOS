"""Calendar and contact edits made while Huginn sync, an online account or another window changes the same file (audit
F17): none is lost, and one changed in two places is kept twice. Real processes on one calendar.json and contacts.vcf;
whole sync rounds between two "computers" through a folder; accounts with a made-up server (none is contacted).

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/calendar_contacts_lock_test.py .
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")
tmp = Path(tempfile.mkdtemp(prefix="calendar-lock-"))
os.environ.update(HOME=str(tmp / "me"), XDG_DATA_HOME=str(tmp / "me/d"), XDG_CONFIG_HOME=str(tmp / "me/c"), XDG_RUNTIME_DIR=str(tmp), QT_QPA_PLATFORM="offscreen")
(tmp / "me/d/huginn").mkdir(parents=True)
sys.path[:0] = [str(ROOT / "apps"), str(ROOT / "shell")]
PRELUDE = f"""
import json, os, sys, time, copy
from pathlib import Path
sys.path[:0] = [{str(ROOT / 'apps')!r}, {str(ROOT / 'shell')!r}]
from PySide6.QtCore import QCoreApplication
app = QCoreApplication([])
import huginn_store
DATA = Path(os.environ["XDG_DATA_HOME"]) / "huginn"
def ready():
    print("ready", flush=True); sys.stdin.readline()
def spin(sec):
    end = time.monotonic() + sec
    while time.monotonic() < end: QCoreApplication.processEvents(); time.sleep(.005)
"""
ok = fail = 0


def check(what, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
        print("ok  ", what)
    else:
        fail += 1
        print("FAIL", what, extra)


def home(name, events=None, cards=""):
    d = tmp / name / "d/huginn"
    d.mkdir(parents=True)
    if events is not None:
        (d / "calendar.json").write_text(json.dumps(events))
    if cards:
        (d / "contacts.vcf").write_text(cards)
    return d


def together(d, bodies):
    """Each body in a process of its own; all have started, and read the files, before any carries on from ready()."""
    h = d.parent.parent
    env = {**os.environ, "HOME": str(h), "XDG_CONFIG_HOME": str(h / "c"), "XDG_DATA_HOME": str(h / "d"), "XDG_RUNTIME_DIR": str(h)}
    ps = [subprocess.Popen([sys.executable, "-c", PRELUDE + b], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for b in bodies]
    for p in ps:
        line = p.stdout.readline()
        if line != "ready\n":
            sys.exit("a process didn't start: " + line + p.stderr.read())
    for p in ps:
        p.stdin.write("go\n")
        p.stdin.flush()
    out = [p.communicate(timeout=120) for p in ps]
    for p, (_, err) in zip(ps, out):
        if p.returncode or "Traceback" in err:
            print(err[-1500:])
    return [p.returncode for p in ps], out


def events_of(d):
    return json.loads((d / "calendar.json").read_text())


def ev(i, title=None, **more):
    return {"id": i, "date": "2030-01-02", "time": "10:00", "title": title or i, **more}


# ---- everyone at once
SERIES = ev("series", repeat={"freq": "daily", "interval": 1})
d = home("many", [SERIES, ev("old"), ev("away"), ev("acct", account="A")])
CAL = "from huginn_app_calendar import Calendar\nc = Calendar(False); c.select('2030-01-05'); ready()\n"
SYNC = "import huginn_sync as sy\nl = sy.Local(DATA / 'notes', DATA / 'reminders.json', DATA / 's.json', 'x'); ready()\n"
codes, out = together(d, [
    CAL + "for n in range(25): c.add(f'mine {n}', '09:00'); time.sleep(.005)\n",
    CAL + "for n in range(10, 28): c.skip('series', f'2030-01-{n}'); time.sleep(.005)\nc.remove('away')\n",
    SYNC + "for n in range(40): l.apply_calendar({sy.bifrost_item_id('event', f's{n}'): {'event': {'id': f's{n}', 'date': '2030-02-01', 'title': 'x'}}})\n",
    "import huginn_accounts as ha\nready()\nfor n in range(30): ha.merge_calendar('B', [{'id': f'b{i}', 'date': '2030-01-01', 'time': '', 'title': str(n), 'account': 'B'} for i in range(5)]); time.sleep(.005)\n",
])
now = {e["id"]: e for e in events_of(d)}
titles = [e["title"] for e in events_of(d)]
check("Calendar twice, sync and an account at once: every event added is there", codes == [0] * 4 and all(f"mine {n}" in titles for n in range(25))
      and all(f"s{n}" in now for n in range(40)) and sum(e.get("account") == "B" for e in now.values()) == 5 and "acct" in now and "old" in now, (codes, len(now)))
check("…every day taken out of an event that was there before stays out", (now["series"]["repeat"].get("skip") or []) == [f"2030-01-{n}" for n in range(10, 28)], now["series"])
check("…the one removed stays removed, and nothing was doubled", "away" not in now and len(events_of(d)) == len(now), len(events_of(d)))

# ---- an edit while a newer version of the same event arrives
d = home("edit", [SERIES, ev("gone", repeat={"freq": "daily", "interval": 1}), ev("rm")])
codes, out = together(d, ["from huginn_app_calendar import Calendar\nc, c2, c3 = (Calendar(False) for n in range(3)); ready()" + """
rows = json.loads((DATA / 'calendar.json').read_text())
rows[0]['title'] = 'Renamed elsewhere'; rows[0]['repeat']['skip'] = ['2030-01-09']; rows[2]['title'] = 'Moved elsewhere'
del rows[1]
huginn_store.write_json(DATA / 'calendar.json', rows)      # sync lands; this window hasn't looked yet
c.skip('series', '2030-01-10'); c2.skip('gone', '2030-01-10'); c3.remove('rm'); print(json.dumps(c3.notice))
assert all(x._later.settle() for x in (c, c2, c3))
"""])
now = {e["id"]: e for e in events_of(d)}
check("an event edited here while it was renamed elsewhere gets both", now["series"]["title"] == "Renamed elsewhere" and now["series"]["repeat"]["skip"] == ["2030-01-09", "2030-01-10"], now)
check("…one edited here but removed elsewhere comes back", now.get("gone", {}).get("repeat", {}).get("skip") == ["2030-01-10"], now)
check("…one removed here but changed elsewhere stays, and that's said", now.get("rm", {}).get("title") == "Moved elsewhere" and "still here" in out[0][0], out)

import huginn_app_calendar as hc  # noqa: E402
import huginn_store as store  # noqa: E402

a, mine, theirs = ev("a"), ev("a", "Mine"), ev("a", "Theirs", time="12:00")
once = store.lay_over([theirs], [(a, mine)], key=hc.Calendar.event_key, copy_of=hc.Calendar.put_back, join=hc.Calendar.join_fields)
check("the same field changed in both places: both are kept", [e["title"] for e in once] == ["Theirs", "Mine (your change)"] and once[1]["id"] != "a", once)
check("…and doing it again doesn't add another", store.lay_over(once, [(a, mine)], key=hc.Calendar.event_key, copy_of=hc.Calendar.put_back) == once)

# ---- an invitation's update, read from a file, while the window is behind
ICS = "BEGIN:VEVENT\nUID:u1\nDTSTART:{when}\nSUMMARY:{title}\nEND:VEVENT\n"
d = home("ics", [])
(d / "1.ics").write_text(ICS.format(when="20300102T140000", title="Talk"))
(d / "2.ics").write_text(ICS.format(when="20300102T150000", title="Talk"))
codes, out = together(d, [CAL + """
c.importFile(str(DATA / '1.ics')); assert c._later.settle()
rows = json.loads((DATA / 'calendar.json').read_text()); rows[0]['title'] = 'Talk with Sam'
huginn_store.write_json(DATA / 'calendar.json', rows)
c.importFile(str(DATA / '2.ics')); assert c._later.settle()
"""])
check("an invitation moved to another hour, renamed elsewhere meanwhile: both", [(e["title"], e["time"]) for e in events_of(d)] == [("Talk with Sam", "15:00")], events_of(d))

# ---- the lock held: the window doesn't wait
d = home("held", [ev("old")])
codes, out = together(d, [
    "ready()\nwith huginn_store.locked(DATA / 'calendar.json'):\n    rows = json.loads((DATA / 'calendar.json').read_text()); time.sleep(2)\n"
    "    huginn_store.write_json(DATA / 'calendar.json', rows + [{'id': 'theirs', 'date': '2030-01-02', 'title': 't'}])\n",
    CAL + "time.sleep(.5); t = time.monotonic(); c.add('mine', '09:00'); took = time.monotonic() - t\nprint(json.dumps([took, len(c.agenda)]))\nc._later.settle(); spin(.1); c._follow()\nprint(len(c._events))\n"])
took, shown = json.loads(out[1][0].splitlines()[0])
check("an event added while the calendar is locked for 2 s: shown at once, the window waits for nothing", took < 0.15 and shown == 1, (took, shown))
check("…and both are there after", len(events_of(d)) == 3 and out[1][0].splitlines()[1] == "3", (events_of(d), out))

# ---- damaged, full
d = home("damaged", [ev("one"), ev("two")])
codes, out = together(d, [CAL + "(DATA / 'calendar.json').write_text('[{ half')\nc.add('three', '')\nassert c._later.settle()\n"])
check("a calendar damaged while its window is open: what the window knew is put back, the damaged one kept",
      [e["title"] for e in events_of(d)] == ["one", "two", "three"] and len(list(d.glob("calendar.json.damaged-*"))) == 1, events_of(d))
d = home("full", [ev("one")])
codes, out = together(d, [CAL + """
os.chmod(DATA, 0o500); c.add('two', ''); c._later.settle(); spin(.1); print(json.dumps([c.problem, len(c._events)]))
os.chmod(DATA, 0o700); c._follow(); c._later.settle(); c._follow(); spin(.1); print(json.dumps([c.problem, len(c._events)]))
"""])
first, then = (json.loads(x) for x in out[0][0].splitlines())
check("a calendar that can't be saved says so, keeps the change, and saves it when it can", "Couldn't save" in first[0] and first[1] == 2 and then == ["", 2]
      and len(events_of(d)) == 2, out)

# ---- contacts
import huginn_more as hm  # noqa: E402

PEOPLE = hm.write_vcards([dict(c, id=f"p{n}") for n, c in enumerate(hm.read_vcards(hm.DEMO_CARDS))])
check("a card is the same after it's been written and read", all(hm.as_written(c) == c for c in hm.read_vcards(PEOPLE)))
bare = "BEGIN:VCARD\nFN:No Id\nEND:VCARD\nBEGIN:VCARD\nFN:No Id\nEND:VCARD\n"
check("cards without an id are told apart, and the same each time they're read", [c["id"] for c in hm.read_vcards(bare)] == [c["id"] for c in hm.read_vcards(bare)]
      and len({c["id"] for c in hm.read_vcards(bare)}) == 2)
d = home("people", cards=PEOPLE)
CON = "import huginn_more as hm\nc = hm.Contacts(False); ready()\n"
FORM = "def form(p, **k): return {**{x: p[x] for x in ('name', 'org', 'title', 'phones', 'emails', 'address', 'birthday', 'site', 'notes')}, **k}\n"
codes, out = together(d, [
    CON + "for n in range(20): c.save('', {'name': f'New {n}'}); time.sleep(.01)\n",
    CON + FORM + "for n in range(5): c.save(f'p{n}', form(c.person(f'p{n}'), notes='called')); time.sleep(.02)\nc.remove('p6')\n",
    SYNC + "for n in range(30): l.apply_contacts({sy.bifrost_item_id('card', f's{n}'): {'card': {'id': f's{n}', 'name': f'Synced {n}'}}})\n",
    "import huginn_accounts as ha\nready()\nfor n in range(20): ha.merge_contacts('B', [f'BEGIN:VCARD\\nUID:b{i}\\nFN:B {n}\\nEND:VCARD\\n' for i in range(4)]); time.sleep(.01)\n",
])
cards = hm.read_vcards((d / "contacts.vcf").read_text())
now = {c["id"]: c for c in cards}
check("Contacts twice, sync and an account at once: nobody lost, nobody doubled", codes == [0] * 4 and len(now) == len(cards) == 8 + 20 - 1 + 30 + 4
      and {f"New {n}" for n in range(20)} <= {c["name"] for c in cards}, (codes, len(now), len(cards)))
check("…and the changes to people already there are all there", all(now[f"p{n}"]["notes"] == "called" for n in range(5)) and "p6" not in now)
d = home("form", cards=PEOPLE)
codes, out = together(d, [CON + FORM + """
said = []; c.said.connect(said.append)
def elsewhere(**k):
    hm.update_contacts(DATA / 'contacts.vcf', lambda cards: [dict(x, **k) if x['id'] == 'p1' else x for x in cards])
f = form(c.person('p1'))
elsewhere(title='Doctor'); c._follow()                     # it comes while the form is open
c.save('p1', dict(f, notes='from the form')); print(json.dumps({k: c.person('p1')[k] for k in ('title', 'notes')}))
f = form(c.person('p1')); elsewhere(org='Theirs')
c.save('p1', dict(f, org='Mine')); assert c._later.settle(); print(json.dumps(sorted(x['org'] for x in c._cards if x['name'].startswith('Ben')))); print(json.dumps(said))
"""])
got = [json.loads(x) for x in out[0][0].splitlines()]
check("someone changed elsewhere while their form is open: the form doesn't undo it", got[0] == {"title": "Doctor", "notes": "from the form"}, got)
check("…the same line changed in both: both cards are kept, and that's said", got[1] == ["Mine", "Theirs"] and "Both are in your contacts" in got[2][0], got)

# ---- whole rounds of sync between two computers
import huginn_sync as sy  # noqa: E402


class Keeper:
    secret = b"\x07" * 32

    def __init__(self, folder):
        self.folder = folder

    def ask(self):
        return "key", self.secret

    def read_file(self):
        return None, False


def computer(name, meet):
    h = tmp / meet / name
    (h / "browser").mkdir(parents=True)
    (h / "browser/config.json").write_text(json.dumps({"folder": str(tmp / meet / "folder")}))
    s = sy.Sync(h / "own", h / "browser", sy.Local(h / "notes", h / "data/reminders.json", h / "settings.json", name), Keeper(h / "browser"))
    s._save_config()
    return s


def both(meet, events, cards=""):
    a, b = computer("desk", meet), computer("lap", meet)
    store.write_json(a.local.calendar, events)
    if cards:
        store.write_text(a.local.contacts, cards)
    rounds(a, b)
    return a, b


def rounds(*which):
    for s in which:
        out = s.run()
        assert not out["error"], out


def change(s, ident, **fields):
    store.update_json(s.local.calendar, lambda rows: [({**e, **fields} if e["id"] == ident else e) for e in rows], kind=list)


def names(s):
    return sorted(e["title"] for e in json.loads(s.local.calendar.read_text()))


a, b = both("plain", [ev("x"), ev("y")], PEOPLE)
check("events and people go over", names(b) == ["x", "y"] and b.local.contacts.read_text() == a.local.contacts.read_text())
change(a, "x", title="One")
rounds(a)
change(a, "x", title="Two")
rounds(a, b)
change(b, "x", title="Three")
rounds(b, a)
check("changes in turn, even two before the other looks, aren't a clash", names(a) == names(b) == ["Three", "y"], (names(a), names(b)))
change(a, "x", title="Desk's")
change(b, "x", title="Lap's")
rounds(a, b, a, b, a)
check("the same event changed on both between rounds: both versions, on both, once", names(a) == names(b) and len(names(a)) == 3
      and any(t in names(a) for t in ("Desk's", "Lap's")) and any("(" in t for t in names(a)), (names(a), names(b)))
change(a, "y", title="Changed")
store.update_json(b.local.calendar, lambda rows: [e for e in rows if e["id"] != "y"], kind=list)
rounds(a, b, a, b)
check("changed on one, removed on the other: the change isn't lost", names(a) == names(b) and any(t.startswith("Changed") for t in names(a)), (names(a), names(b)))
store.update_json(b.local.calendar, lambda rows: [], kind=list)
rounds(b, a)
check("removing is still removing", names(a) == [], names(a))
for s, org in ((a, "Desk"), (b, "Lap")):
    hm.update_contacts(s.local.contacts, lambda cards, org=org: [dict(c, org=org) if c["id"] == "p1" else c for c in cards])
rounds(a, b, a, b)
orgs = [sorted(c["org"] for c in hm.address_book(s.local.contacts) if c["name"].startswith("Ben")) for s in (a, b)]
check("the same person changed on both: both cards, on both", orgs == [["Desk", "Lap"]] * 2, orgs)
check("…and it's said, for Settings › Sync", any(x.startswith("Ben") and "(" in x for x in a.state["kept"] + b.state["kept"]), (a.state["kept"], b.state["kept"]))
was = [s.local.calendar.stat().st_mtime_ns for s in (a, b)] + [s.local.contacts.stat().st_mtime_ns for s in (a, b)]
rounds(a, b)
check("nothing new: nothing is written", was == [s.local.calendar.stat().st_mtime_ns for s in (a, b)] + [s.local.contacts.stat().st_mtime_ns for s in (a, b)])

a, b = both("acct", [ev("x", account="A")])
change(a, "x", title="One")
change(b, "x", title="Two")
rounds(a, b, a, b)
check("an account's event is the account's to settle: no copies", len(names(a)) == len(names(b)) == 1, (names(a), names(b)))

a, b = both("older", [ev("x")])                                   # a computer still on the version before this one
known = b.state["known"]["calendar"]
change(b, "x", title="Newer")
b._scan(["calendar"], time.time())
records = [{k: v for k, v in r.items() if k != "p"} for r in sy.bifrost_records(b.state["known"], ["calendar"])]
store.write_bytes(b.group_folder() / f"{b.device}{sy.OWN_SUFFIX}", sy.bifrost_seal(b.secret, b.device, {"device": b.device, "name": "lap", "at": time.time(), "records": records}))
change(a, "x", date="2030-03-03")
a._scan(["calendar"], time.time() - 50)
a._save_state()
rounds(a)
check("a computer on an older version, which can't tell a clash: the newest wins, as before, with no copies", len(names(a)) == 1, names(a))

# an edit that lands between sync's look and its write
a, b = both("race", [ev("x"), ev("y")], PEOPLE)
change(b, "x", title="From lap")
change(b, "y", title="Y from lap")
rounds(b)
real = a.local.apply_calendar
once = []


def late(*args, **kw):
    if not once:
        once.append(1)
        change(a, "x", title="Just now")
    return real(*args, **kw)


a.local.apply_calendar = late
rounds(a)
now = {e["id"]: e["title"] for e in json.loads(a.local.calendar.read_text())}
check("an event edited while a round is under way: the edit and what came are both there", now.pop("x") in ("From lap", "Just now") and now.pop("y") == "Y from lap"
      and all(t.startswith("From lap (") or t.startswith("Just now (") for t in now.values()), now)
rounds(b, a, b)
check("…and the other computer agrees", names(a) == names(b) and len(names(a)) == 3 and {t[:8] for t in names(a)} == {"From lap", "Just now", "Y from l"}, (names(a), names(b)))

# two processes: rounds of sync, and Calendar, on the same files
a, b = both("busy", [SERIES])
change(b, "series", title="Series!")
rounds(b)
d = home("busyhome", json.loads(a.local.calendar.read_text()))
a.local.calendar = d / "calendar.json"
stop = []


def keep_going():
    n = 0
    while not stop:
        store.update_json(b.local.calendar, lambda rows: [*rows, ev(f"lap{n}")], kind=list)
        n += 1
        rounds(b, a)
    stop.append(n)


t = threading.Thread(target=keep_going)
t.start()
codes, out = together(d, [CAL + "for n in range(10, 28): c.skip('series', f'2030-01-{n}'); c.add(f'mine {n}', ''); time.sleep(.05)\n"])
stop.append(None)
t.join()
rounds(b, a, b, a)
check("rounds of sync while Calendar is being used: every edit and every event, on both", names(a) == names(b) and sum(x.startswith("mine") for x in names(a)) == 18
      and sum(x.startswith("lap") for x in names(a)) == stop[-1]
      and [e["repeat"]["skip"] for e in json.loads(b.local.calendar.read_text()) if e["id"] == "series"] == [[f"2030-01-{n}" for n in range(10, 28)]], (len(names(a)), len(names(b)), stop[-1]))

for how in ("damaged", "lost"):
    a, b = both("restore-" + how, [ev("x"), ev("y")], PEOPLE)
    if how == "damaged":
        a.local.calendar.write_text("[{ half")
        a.local.contacts.write_bytes(b"\0" * 500)
    else:
        a.local.calendar.unlink()
        a.local.contacts.unlink()
    rounds(a, b, a)
    check(f"a {how} calendar and address book aren't everything removed: the other computer keeps all, and it comes back here",
          names(a) == names(b) == ["x", "y"] and len(hm.address_book(a.local.contacts)) == len(hm.address_book(b.local.contacts)) == 8, (names(a), names(b)))
a, b = both("restore-edited", [ev("x"), ev("y")])
a.local.calendar.write_text("[{ half")
try:
    store.read_json(a.local.calendar, kind=list)                  # Calendar opened, kept it aside, and an event was added
except store.Damaged:
    pass
store.write_json(a.local.calendar, [ev("z")])
rounds(a, b)
check("…nor when Calendar has kept it aside and started again", names(a) == names(b) == ["x", "y", "z"], (names(a), names(b)))

# ---- online accounts, with a made-up server
import huginn_accounts as ha  # noqa: E402


class Server:
    """One calendar of one account; `during` runs while the answer is on its way."""

    def __init__(self):
        self.events, self.during, self.calls, self.put = {}, lambda: None, [], 200

    def call(self, method, url, body=None, headers=None, **_):
        self.calls.append((method, url))
        if method == "DELETE":
            self.events.pop(url, None)
        elif self.put < 300:
            self.events[url] = body.decode()
        return self.put if method == "PUT" else 204, {}, b""

    def list(self, *_):
        got = [{"href": h, "etag": str(hash(i)), "ics": i} for h, i in self.events.items()]
        self.during()
        return got


server = Server()
ha.Link = lambda acct, secret, rotated=None: type("L", (), {"acct": acct, "secret": secret, "web": server, "dav_start": lambda self, kind: ""})()
ha.find_home = lambda *a: ""
ha.list_collections = lambda *a: [{"url": "cal", "name": "Home", "colour": ""}]
ha.caldav_events = server.list
ACCT = {"id": "A", "provider": "icloud", "email": "x@example.org", "services": {"calendar": True}}


def ics(uid, title, when="20300102T140000"):
    return f"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:{uid}\r\nDTSTART:{when}\r\nSUMMARY:{title}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"


def refresh():
    r = ha.sync_one(ACCT, {}, log=lambda m: None)
    server.during = lambda: None
    return r["error"]


def edit(uid, **fields):
    store.update_json(ha.CAL_FILE, lambda rows: [({**e, **fields} if e["title"].startswith(uid) else e) for e in rows], kind=list)


def mine():
    return sorted((e["title"], e.get("account", "")) for e in json.loads(ha.CAL_FILE.read_text()))


server.events = {f"/{u}.ics": ics(u, u) for u in "abc"}
store.write_json(ha.CAL_FILE, [ev("own")])
check("an account's events come in", refresh() == "" and mine() == [("a", "A"), ("b", "A"), ("c", "A"), ("own", "")], mine())


def meanwhile():
    edit("a", title="a edited")
    store.update_json(ha.CAL_FILE, lambda rows: [e for e in rows if e["title"] != "b"] + [ev("new")], kind=list)


server.during = meanwhile
refresh()
check("edited, removed and added while the account answers: all of it stays", mine() == [("a edited", "A"), ("c", "A"), ("new", ""), ("own", "")], mine())
refresh()
check("…and the next round sends it", "SUMMARY:a edited" in server.events["/a.ics"] and "/b.ics" not in server.events and len(mine()) == 4, server.events)
server.events["/c.ics"] = ics("c", "c on the server")
server.during = lambda: edit("c", title="c here")
refresh()
check("the same event changed there and, while it answers, here: both", ("c on the server", "A") in mine() and ("c here (your change)", "") in mine(), mine())
edit("a edited", title="a again")
server.put = 412
server.events["/a.ics"] = ics("a", "a on the server")
refresh()
check("a change the server turns down, as it has a newer one: both", ("a on the server", "A") in mine() and ("a again (your change)", "") in mine(), mine())
n = len(mine())
refresh()
check("…once", len(mine()) == n, mine())
server.put, server.calls = 200, []
ha.CAL_FILE.write_text("[{ half")
said = refresh()
check("a damaged calendar: said, and nothing is removed from the account", "couldn't be read" in said and not server.calls, (said, server.calls))
refresh()
check("…and the account's events come back", {t for t, a in mine() if a} == {"a on the server", "c on the server"} and not server.calls, (mine(), server.calls))
ha.CAL_FILE.unlink()
store.write_json(ha.CAL_FILE, [ev("own")])
store.write_json(tmp / "x", 1)
(ha.CAL_FILE.with_name("calendar.json.damaged-1")).write_text("x")
refresh()
check("…also when Calendar has started a new file", not server.calls and len([1 for _, a in mine() if a]) == 2, (server.calls, mine()))
lockfree = []
server.during = lambda: lockfree.append(store.update_json(ha.CAL_FILE, lambda rows: None, kind=list, wait=0) is not None)
refresh()
check("no lock is held while the account answers", lockfree == [True])

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
