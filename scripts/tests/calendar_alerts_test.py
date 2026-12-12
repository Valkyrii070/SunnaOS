"""Calendar alerts with a fake clock and notifier. Run offscreen as an ordinary user."""
import datetime as dt
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from PySide6.QtCore import QCoreApplication


def run(root, tmp):
    os.environ["XDG_STATE_HOME"] = str(tmp / "state")
    os.environ["XDG_DATA_HOME"] = str(tmp / "data")
    os.environ["XDG_CONFIG_HOME"] = str(tmp / "config")
    os.environ["XDG_RUNTIME_DIR"] = str(tmp / "runtime")
    sys.path.insert(0, str(root / "apps"))
    from huginn_app import Calendar, DATA_HOME
    from huginn_sessiond import CalendarAlerts, Session

    app = QCoreApplication([])
    calendar = Calendar(False)
    calendar.select("2030-01-02")
    calendar.addRepeating("Later alert", "14:00", "", 5)
    calendar.addRepeating("Silent", "14:00", "", 0)
    assert calendar._later.settle()                                # (saved on a thread of its own)
    path = DATA_HOME / "calendar.json"
    rows = json.loads(path.read_text())
    assert [e["alert"] for e in rows] == [5, 0]

    def event(key, time="14:00", **extra):
        return {"id": key, "title": key, "date": "2030-01-02", "time": time, **extra}

    imported = Calendar.read_ics(
        "BEGIN:VEVENT\nUID:imported\nDTSTART:20300102T140000\nSUMMARY:Imported\nLOCATION:Room 2\nEND:VEVENT\n"
        "BEGIN:VEVENT\nUID:cancelled\nDTSTART:20300102T140000\nSUMMARY:Cancelled\nSTATUS:CANCELLED\nEND:VEVENT\n"
        "BEGIN:VEVENT\nUID:declined\nDTSTART:20300102T140000\nSUMMARY:Declined\n"
        "ATTENDEE;PARTSTAT=DECLINED:mailto:ME@example.org\nEND:VEVENT\n"
    )
    accounts = tmp / "config" / "huginn" / "accounts.json"
    accounts.parent.mkdir(parents=True)
    accounts.write_text(json.dumps([{"id": "remote", "email": "me@example.org", "provider": "google"}]))
    rows += imported + [event("default"), event("all-day", ""), event("past", "13:30"),
                        event("cached", account="remote"), event("repeated", repeat={"freq": "daily"}),
                        event("midnight", "00:02") | {"date": "2030-01-03"}]
    path.write_text(json.dumps(rows))
    state = tmp / "state" / "huginn" / "alerts.sqlite3"
    calls = []
    clock = dt.datetime(2030, 1, 2, 13, 49)

    def scan():
        return CalendarAlerts(path, state, lambda e, day: calls.append((e["title"], day)), lambda: clock.timestamp())

    alerts = scan()
    alerts.tick()
    assert not calls
    clock = clock.replace(minute=50)
    rows.append(event("already-started", "13:50"))
    path.write_text(json.dumps(rows))
    alerts.tick()
    assert {title for title, _ in calls} == {"default", "cached", "repeated", "Imported"}
    assert len(calls) == 4
    alerts.tick()
    scan().tick()  # restart while all four events are still inside the alert window
    assert len(calls) == 4
    clock = clock.replace(minute=55)
    scan().tick()  # sign in inside the five-minute window
    assert calls[4:] == [("Later alert", "2030-01-02")]
    clock = clock.replace(hour=23, minute=55)
    alerts.tick()
    assert calls[5:] == [("midnight", "2030-01-03")]
    clock = dt.datetime(2030, 1, 3, 13, 50)
    next_day = clock.date().isoformat()
    rows += [event("moved", series="repeated", instead_of="2030-01-02") | {"date": next_day}]
    path.write_text(json.dumps(rows))
    alerts.tick()
    assert calls[6:] == [("repeated", next_day)]

    notes = []
    session = SimpleNamespace(notes=SimpleNamespace(notify=lambda *args, **kw: notes.append((args, kw))))
    Session.calendar_note(session, imported[0], "2030-01-02")
    args, kw = notes[0]
    assert args[3:7] == ("Imported", "14:00 · Room 2", ["default", "Open Calendar"], {"desktop-entry": "huginn-calendar"})
    assert callable(kw["on_default"])
    opened = Calendar(False, page="event:2030-01-02:cached")
    assert opened.selected == "2030-01-02" and opened.agenda[0]["id"] == "cached" and opened.agenda[0]["alertTarget"]
    app.processEvents()
    print("Calendar alerts: timing, sign-in, midnight, filtering, repeats, restart, choices and notification target passed")


if __name__ == "__main__":
    if os.geteuid() == 0:
        raise SystemExit("Run this test as an ordinary user.")
    with TemporaryDirectory() as home:
        run(Path(sys.argv[1]).resolve(), Path(home))
