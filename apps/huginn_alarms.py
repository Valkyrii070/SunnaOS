"""Clock's alarms and world-clock cities: kept in ~/.config/huginn/clock.json, read by Clock (which edits them) and by
the shell's live island (which rings an alarm whether or not Clock is open: huginn_island.py).

An alarm: {"id", "time": "07:30", "days": [0..6 for Monday..Sunday; none: once], "label", "on"}. One that rings once
turns itself off when it has rung. Snoozing keeps "snooze": the moment (ISO) it rings again.
"""
import copy
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path

DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
SNOOZE_MINUTES = 9
RING_FOR = 10 * 60               # an alarm nobody stops gives up after this long (seconds)
LATE = 10 * 60                   # one missed by more than this (the computer was asleep or off) isn't rung
DEFAULT_CITIES = [["Reykjavík", "Atlantic/Reykjavik"], ["London", "Europe/London"], ["New York", "America/New_York"],
                  ["Los Angeles", "America/Los_Angeles"], ["Tokyo", "Asia/Tokyo"], ["Sydney", "Australia/Sydney"]]
LOCK_WAIT = 5.0
problem = ""


def path() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "huginn" / "clock.json"


def _damaged_msg(err) -> str:
    kept = getattr(err, "kept", "")
    return "The alarms file couldn't be read" + (f"; it was kept as {Path(kept).name}." if kept else ".")


def _normalise(data: dict) -> dict:
    raw_alarms = data.get("alarms") if isinstance(data.get("alarms"), list) else []
    raw_cities = data.get("cities") if isinstance(data.get("cities"), list) else DEFAULT_CITIES
    alarms = [a for a in raw_alarms if isinstance(a, dict) and valid_time(a.get("time", "")) and a.get("id")]
    cities = [list(c) for c in raw_cities if isinstance(c, list) and len(c) == 2 and all(isinstance(x, str) for x in c)]
    out = {k: v for k, v in data.items() if k not in ("alarms", "cities", "rang")}
    out.update({"alarms": alarms, "cities": cities, "rang": dict(data["rang"]) if isinstance(data.get("rang"), dict) else {}})
    return out


def read() -> dict:
    global problem
    import huginn_store
    p = path()
    try:
        data = huginn_store.read_json(p, None, kind=dict)
    except huginn_store.Damaged as err:
        problem = _damaged_msg(err)
        print(f"alarms: {problem}", file=sys.stderr)
        return _normalise({})
    except OSError as err:
        problem = f"The alarms file couldn't be read: {err.strerror or err}."
        print(f"alarms: {problem}", file=sys.stderr)
        return _normalise({})
    problem = ""
    return _normalise(data or {})


def write(data: dict) -> None:
    global problem
    import huginn_store
    try:
        huginn_store.write_json(path(), data, mode=None, indent=1)
    except OSError as err:
        problem = f"Couldn't save alarms: {err.strerror or err}."
        print(f"alarms: {problem}", file=sys.stderr)
        raise
    problem = ""


def change(edit) -> dict:
    """Read, change and write under a lock: Clock and the top bar's alarm island both change the file (one side's
    change could be lost: an alarm just turned off coming back, a snooze forgotten)."""
    global problem
    import huginn_store
    p = path()
    try:
        with huginn_store.locked(p, wait=LOCK_WAIT):
            try:
                raw = huginn_store.read_json(p, None, kind=dict)
            except huginn_store.Damaged as err:
                problem = _damaged_msg(err)
                print(f"alarms: {problem}", file=sys.stderr)
                raise
            except OSError as err:
                problem = f"The alarms file couldn't be read: {err.strerror or err}."
                print(f"alarms: {problem}", file=sys.stderr)
                raise
            data = _normalise(raw or {})
            before = copy.deepcopy(data)
            edit(data)
            if json.dumps(data, sort_keys=True) != json.dumps(before, sort_keys=True):
                write(data)
            else:
                problem = ""
            return data
    except huginn_store.Busy as err:
        problem = f"Couldn't save alarms: {err.strerror or err}."
        print(f"alarms: {problem}", file=sys.stderr)
        raise


def valid_time(text: str) -> bool:
    try:
        h, m = text.split(":")
        return len(h) == 2 and len(m) == 2 and 0 <= int(h) <= 23 and 0 <= int(m) <= 59
    except (ValueError, AttributeError):
        return False


def parse_time(text: str) -> str:
    """What someone typed as a time, as "HH:MM" ("" when it isn't one): 7, 730, 7:30, 7.30, 7:30 pm, 19:30."""
    t = (text or "").strip().lower().replace(".", ":").replace(" ", "")
    half = "pm" if t.endswith(("pm", "p")) else "am" if t.endswith(("am", "a")) else ""
    t = t.rstrip("apm")
    if ":" not in t:
        if not t.isdigit() or len(t) > 4:
            return ""
        t = (t + ":00") if len(t) <= 2 else (t[:-2] + ":" + t[-2:])
    try:
        h, m = (int(x) for x in t.split(":"))
    except ValueError:
        return ""
    if half:
        if not 1 <= h <= 12:
            return ""
        h = h % 12 + (12 if half == "pm" else 0)
    return f"{h:02d}:{m:02d}" if 0 <= h <= 23 and 0 <= m <= 59 else ""


def days_words(days: list) -> str:
    d = sorted(set(int(x) for x in days if 0 <= int(x) <= 6))
    if not d:
        return "Once"
    if d == list(range(7)):
        return "Every day"
    if d == [0, 1, 2, 3, 4]:
        return "Weekdays"
    if d == [5, 6]:
        return "Weekends"
    return ", ".join(DAY_NAMES[i] for i in d)


def next_ring(alarm: dict, now: dt.datetime):
    """When this alarm next rings (None when it's off)."""
    if not alarm.get("on"):
        return None
    snooze = alarm.get("snooze")
    if snooze:
        try:
            when = dt.datetime.fromisoformat(snooze)
            if when > now - dt.timedelta(seconds=LATE):
                return when
        except ValueError:
            pass
    h, m = (int(x) for x in alarm["time"].split(":"))
    days = set(int(x) for x in alarm.get("days") or [])
    for ahead in range(8):
        day = now.date() + dt.timedelta(days=ahead)
        when = dt.datetime.combine(day, dt.time(h, m))
        if when <= now or (days and day.weekday() not in days):
            continue
        return when
    return None


def until_words(when: dt.datetime, now: dt.datetime) -> str:
    mins = max(1, round((when - now).total_seconds() / 60))
    d, rest = divmod(mins, 1440)
    h, m = divmod(rest, 60)
    parts = ([f"{d} d"] if d else []) + ([f"{h} h"] if h else []) + ([f"{m} min"] if m and not d else [])
    return "in " + " ".join(parts)


def due(now: dt.datetime, ringing: dict) -> list:
    """Alarms to ring now: [(key, alarm)], key naming this ringing (the alarm and its moment). `ringing` maps the keys
    already ringing to when they started; one is rung when its moment has come within the last LATE seconds and it
    hasn't been rung for that moment already (kept in the file, so a shell started again doesn't ring it twice)."""
    data, out = read(), []
    for a in data["alarms"]:
        if not a.get("on"):
            continue
        moments = []
        if a.get("snooze"):
            try:
                moments.append(dt.datetime.fromisoformat(a["snooze"]))
            except ValueError:
                pass
        h, m = (int(x) for x in a["time"].split(":"))
        today = dt.datetime.combine(now.date(), dt.time(h, m))
        days = set(int(x) for x in a.get("days") or [])
        if not days or now.weekday() in days:
            moments.append(today)
        for when in moments:
            key = f"{a['id']}@{when.isoformat(timespec='minutes')}"
            if 0 <= (now - when).total_seconds() <= LATE and data["rang"].get(a["id"]) != key and key not in ringing:
                out.append((key, a))
                break
    return out


def missed(now: dt.datetime) -> list:
    """Alarms whose moment passed while the computer was asleep or off (more than LATE ago, within the last 12 hours)
    and that weren't rung: each is marked as rung for that moment and returned once, so it can be said ("you missed
    your 7:00 alarm") instead of nothing at all. [(time "HH:MM", label)]"""
    found = []

    def edit(data):
        for a in data["alarms"]:
            if not a.get("on"):
                continue
            h, m = (int(x) for x in a["time"].split(":"))
            days = set(int(x) for x in a.get("days") or [])
            for back in (0, 1):                                    # today's, or yesterday evening's
                day = now.date() - dt.timedelta(days=back)
                when = dt.datetime.combine(day, dt.time(h, m))
                late = (now - when).total_seconds()
                key = f"{a['id']}@{when.isoformat(timespec='minutes')}"
                if LATE < late <= 12 * 3600 and (not days or day.weekday() in days) and data["rang"].get(a["id"]) != key:
                    data["rang"][a["id"]] = key
                    if not a.get("days"):
                        a["on"] = False                            # a one-off has had its moment
                    found.append((a["time"], str(a.get("label") or "")))
                    break
    if any(a.get("on") for a in read()["alarms"]):
        change(edit)
    return found


def rang(key: str, snooze: bool = False, now: dt.datetime = None) -> None:
    """An alarm was stopped (or gave up), or snoozed: a one-off turns off; a snoozed one rings again in nine minutes."""
    now = now or dt.datetime.now()
    ident = key.split("@")[0]

    def edit(data):
        for a in data["alarms"]:
            if a["id"] != ident:
                continue
            data["rang"][ident] = key
            a.pop("snooze", None)
            if snooze:
                a["snooze"] = (now + dt.timedelta(minutes=SNOOZE_MINUTES)).replace(second=0, microsecond=0).isoformat()
            elif not a.get("days"):
                a["on"] = False
        data["rang"] = {k: v for k, v in data["rang"].items() if any(a["id"] == k for a in data["alarms"])}
    change(edit)


def new_id() -> str:
    return format(int(time.time() * 1000), "x")


def zones() -> list:
    """Every time zone as (city, zone): "America/New_York" -> "New York"."""
    try:
        from zoneinfo import available_timezones
    except ImportError:
        return []
    out = []
    for z in sorted(available_timezones()):
        if "/" not in z or z.startswith(("Etc/", "SystemV/", "posix/", "right/", "US/", "Brazil/", "Canada/", "Chile/", "Mexico/")):
            continue
        out.append((z.split("/")[-1].replace("_", " "), z))
    return out
