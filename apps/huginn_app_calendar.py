"""Calendar (apps/qml/Calendar.qml): the events you keep, the calendars and invitations it reads, and what's coming up.

The sign-in screen, the desktop's own widgets, calendar alerts and your online accounts read events through this too,
without the rest of huginn_app.py: it needs only QtCore. It never imports huginn_app.
"""
import calendar as cal
import copy
import datetime as dt
import hashlib
import json
import re
import uuid
from pathlib import Path
from urllib.parse import unquote

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from huginn_app_core import DATA_HOME, send_by_mail


class Calendar(QObject):
    changed = Signal()
    _failed = Signal(str)                                          # (from the thread that saves)
    problem = Property(str, lambda self: getattr(self, "_problem", ""), notify=changed)   # a save that failed, a file kept aside

    def __init__(self, demo: bool, target: Path = None, page: str = ""):
        super().__init__()
        self._file = DATA_HOME / "calendar.json"
        self._demo = demo
        today = dt.date.today()
        self._year, self._month, self._selected = today.year, today.month, today
        self._seen, self._base, self._later = self._stamp(), [], None
        self._events = self._sample(today) if demo else self._load()
        self._base = copy.deepcopy(self._events)                   # as the file has them, with the changes already on their way
        self._alert_target, self._notice = ("", ""), ""
        self._failed.connect(self._say_failed)
        if not demo:
            self._watch = QTimer(self)                             # another window, Mail handing over an invitation, Huginn sync
            self._watch.setInterval(4000)
            self._watch.timeout.connect(self._follow)
            self._watch.start()
            if target is not None and target.suffix.lower() in (".ics", ".ical", ".ifb", ".vcs"):
                self.importFile(str(target))
        parts = page.split(":", 2)
        if len(parts) == 3 and parts[0] == "event":
            self._alert_target = (parts[1], parts[2])
            self.select(parts[1])

    def _stamp(self):
        try:
            st = self._file.stat()
            return st.st_mtime_ns, st.st_size
        except OSError:
            return None

    def _reminders(self) -> list:
        """What the Reminders app holds (read again only when its file changes)."""
        if self._demo:
            return []
        file = DATA_HOME / "reminders.json"
        try:
            stamp = file.stat().st_mtime_ns
        except OSError:
            return []
        if getattr(self, "_rem", (None, []))[0] != stamp:
            try:
                items = json.loads(file.read_text(encoding="utf-8")).get("items", [])
                self._rem = (stamp, [r for r in items if isinstance(r, dict) and r.get("id") and isinstance(r.get("title"), str)])
            except (OSError, ValueError, AttributeError):
                self._rem = (stamp, [])
            QTimer.singleShot(0, self.changed.emit)
        return self._rem[1]

    def _follow(self) -> None:
        """Every few seconds: what changed on disk since (another window, Mail, another computer through Huginn sync)
        is taken in whole: added, changed and removed events, under this window's own changes that aren't there yet."""
        if self._demo:
            return
        self._reminders()
        if getattr(self, "_problem", "").startswith("Couldn't save"):
            if self._later.settle(0):
                self._problem = ""
                self.changed.emit()
            self._later.again()
        if self._stamp() == self._seen:
            return
        self._seen = self._stamp()
        if self._file.exists():
            self._take()

    _absorb = _follow                                              # (Today, in the shell, calls it by this name)

    def _take(self) -> None:
        """The events as the file has them, or will in a moment."""
        try:
            disk = self._sound(self._later.read())
        except (OSError, ValueError):                              # (what's here stays; the next change puts it back)
            return
        self._base = copy.deepcopy(disk)
        if disk != self._events:
            self._events = disk
            self.changed.emit()

    @staticmethod
    def event_key(e: dict) -> tuple:
        """Which event this is: its id, and the account it came from (two accounts may hold the same one)."""
        return e.get("id"), e.get("account") or ""

    @staticmethod
    def apart(e: dict, name: str) -> dict:
        """An event kept beside another version of itself: an ordinary one of this calendar's own, under another name."""
        out = {k: v for k, v in e.items() if k not in ("account", "cal", "colour", "series", "instead_of")}
        out["id"] = "kept-" + hashlib.sha256(json.dumps(e, sort_keys=True).encode("utf-8")).hexdigest()[:24]
        if name:
            out["title"] = f"{e['title']} ({name})"
        return out

    @staticmethod
    def put_back(e: dict, gone: bool = False) -> dict:
        """For huginn_store.lay_over: this window's version of an event, when the calendar's own has gone another way."""
        if gone:                                                       # (removed there, changed here: an account's becomes your own)
            return Calendar.apart(e, "") if e.get("account") else e
        return Calendar.apart(e, "your change")

    @staticmethod
    def join_fields(field: str, old, mine, theirs):
        """Days skipped in two places are all skipped."""
        if field != "repeat" or not (isinstance(mine, dict) and isinstance(theirs, dict)):
            return None
        was, here, there = ({k: v for k, v in (r or {}).items() if k != "skip"} for r in (old, mine, theirs))
        if here != there and was not in (here, there):
            return None
        return {**(there if here == was else here), "skip": sorted(set(mine.get("skip") or []) | set(theirs.get("skip") or []))}

    notice = Property(str, lambda self: self._notice, notify=changed)

    @staticmethod
    def read_ics(text: str) -> list:
        """The events in a calendar file, as this app keeps them. Times are shown in this computer's time zone.
        Repeats come across: daily, weekly, monthly, yearly, with end date, count, weekdays, skipped days, "the last
        Friday of the month", "the 15th and the last day", "the fourth Thursday of November". The few patterns beyond
        those (picking the n-th of a set, by week number) come in once, on their first day. A file that cancels
        starts with a {"cancel": True} marker; a changed single day of a series carries "series" and "instead_of"."""
        lines = []
        for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
            if raw[:1] in (" ", "\t") and lines:
                lines[-1] += raw[1:]                               # a long line folded over
            else:
                lines.append(raw)
        def local_day(stamp: str, params: list) -> str:
            """The day, in this computer's time zone, that a date or a moment in a calendar file falls on."""
            m = re.match(r"(\d{4})(\d\d)(\d\d)(?:T(\d\d)(\d\d)\d*(Z)?)?", stamp.strip())
            if not m:
                return ""
            try:
                if m.group(4) is None:
                    return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
                when = dt.datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5)))
                zone = next((p.split("=", 1)[1].strip('"') for p in params if p.upper().startswith("TZID=")), "")
                if m.group(6):
                    when = when.replace(tzinfo=dt.timezone.utc).astimezone()
                elif zone:
                    try:
                        from zoneinfo import ZoneInfo
                        when = when.replace(tzinfo=ZoneInfo(zone)).astimezone()
                    except Exception:
                        pass
                return when.date().isoformat()
            except ValueError:
                return ""

        out, cur = [], None
        for line in lines:
            head, _, value = line.partition(":")
            name, *params = head.split(";")
            name = name.upper()
            if name == "BEGIN" and value.upper() == "VEVENT":
                cur = {}
            elif name == "METHOD" and cur is None and value.strip().upper() == "CANCEL":
                out.append({"cancel": True})
            elif name == "END" and value.upper() == "VEVENT" and cur is not None:
                if cur.get("uid") and cur.get("instead_of") and cur.get("status") in ("cancelled", "canceled"):
                    cur.setdefault("date", cur["instead_of"])
                    cur.setdefault("time", "")
                    cur.setdefault("title", "(cancelled)")
                if cur.get("date") and cur.get("title"):
                    skipped = cur.pop("skipped", [])
                    if cur.get("repeat") and skipped:
                        cur["repeat"]["skip"] = sorted(set(skipped))
                    key = cur.pop("uid", "") or cur["title"] + cur["date"] + cur["time"]
                    cur["id"] = "ics-" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:20]
                    if cur.get("instead_of"):                      # one day of a series, moved or renamed
                        cur["series"], cur["id"] = cur["id"], cur["id"] + "-" + cur["instead_of"]
                        cur.pop("repeat", None)
                    out.append(cur)
                cur = None
            elif cur is None:
                continue
            elif name in ("SUMMARY", "LOCATION"):
                field = "title" if name == "SUMMARY" else "location"
                cur[field] = re.sub(r"\\([\\;,])", r"\1", value.replace("\\n", " ").replace("\\N", " ")).strip()[:200]
            elif name == "STATUS":
                cur["status"] = value.strip().lower()
            elif name == "ATTENDEE" and any(p.upper() == "PARTSTAT=DECLINED" for p in params):
                if value.lower().startswith("mailto:"):
                    cur.setdefault("declined_by", []).append(unquote(value[7:]).strip().casefold())
            elif name == "UID":
                cur["uid"] = value.strip()
            elif name == "RRULE":
                parts = dict(p.split("=", 1) for p in value.upper().split(";") if "=" in p)
                freq = parts.get("FREQ", "").lower()
                names = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]
                by = [re.fullmatch(r"([+-]?\d)?(MO|TU|WE|TH|FR|SA|SU)", d) for d in parts.get("BYDAY", "").split(",") if d]
                known = set(parts) <= {"FREQ", "INTERVAL", "COUNT", "UNTIL", "BYDAY", "BYMONTHDAY", "BYMONTH", "WKST"}
                if freq in Calendar.REPEATS and known and all(by):
                    rule = {"freq": freq, "interval": int(parts["INTERVAL"]) if parts.get("INTERVAL", "").isdigit() else 1}
                    if parts.get("COUNT", "").isdigit():
                        rule["count"] = int(parts["COUNT"])
                    if local_day(parts.get("UNTIL", ""), []):
                        rule["until"] = local_day(parts["UNTIL"], [])
                    ordinal = [m for m in by if m.group(1)]
                    if freq in ("weekly", "daily") and by and not ordinal:
                        rule["days"] = sorted(names.index(m.group(2)) for m in by)
                    elif freq in ("monthly", "yearly") and by:
                        rule["nth"] = [[int(m.group(1)), names.index(m.group(2))] for m in ordinal] or [[n, names.index(m.group(2))] for m in by for n in (1, 2, 3, 4, 5)]
                    if freq == "monthly" and not by and re.fullmatch(r"-?\d+(,-?\d+)*", parts.get("BYMONTHDAY", "")):
                        rule["monthdays"] = [int(d) for d in parts["BYMONTHDAY"].split(",") if -31 <= int(d) <= 31 and int(d)]
                    if freq == "yearly" and re.fullmatch(r"\d+(,\d+)*", parts.get("BYMONTH", "")):
                        rule["months"] = [int(x) for x in parts["BYMONTH"].split(",") if 1 <= int(x) <= 12]
                    odd = (freq in ("weekly", "daily") and ordinal) or (freq == "yearly" and parts.get("BYMONTHDAY")) or (freq != "yearly" and parts.get("BYMONTH")) or (freq != "monthly" and parts.get("BYMONTHDAY"))
                    if not odd:
                        cur["repeat"] = rule
            elif name == "RECURRENCE-ID" and local_day(value, params):
                cur["instead_of"] = local_day(value, params)
            elif name == "EXDATE":
                cur.setdefault("skipped", []).extend(local_day(d, params) for d in value.split(",") if local_day(d, params))
            elif name == "DTSTART":
                zone = next((p.split("=", 1)[1] for p in params if p.upper().startswith("TZID=")), "")
                m = re.fullmatch(r"(\d{4})(\d\d)(\d\d)(?:T(\d\d)(\d\d)(\d\d)?(Z)?)?", value.strip())
                if not m:
                    continue
                try:
                    if m.group(4) is None:
                        cur["date"], cur["time"] = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat(), ""
                        continue
                    when = dt.datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5)))
                    if m.group(7):
                        when = when.replace(tzinfo=dt.timezone.utc).astimezone()
                    elif zone:
                        try:
                            from zoneinfo import ZoneInfo
                            when = when.replace(tzinfo=ZoneInfo(zone.strip('"'))).astimezone()
                        except Exception:                          # a zone name this computer doesn't know: keep the clock time as written
                            pass
                    cur["date"], cur["time"] = when.date().isoformat(), when.strftime("%H:%M")
                except ValueError:
                    continue
        return out

    @Slot(str)
    def importFile(self, path: str) -> None:
        try:
            # a big calendar whole, or not at all: it was cut at 5 MB and the part said as if it were everything
            if Path(path).stat().st_size > 50_000_000:
                self._notice = "That calendar file is over 50 MB: nothing was added."
                self.changed.emit()
                return
            raw = Path(path).read_bytes()
            found = self.read_ics(raw.decode("utf-8", "replace"))
        except OSError as err:
            self._notice = f"Couldn't read that calendar file: {err.strerror or err}"
            self.changed.emit()
            return
        cancel = bool(found) and found[0].get("cancel") is True
        found = [e for e in found if "id" in e]
        by_id = {e["id"]: e for e in self._events}
        fresh, changed, removed = [], [], []
        for e in found:
            series, day = e.get("series"), e.get("instead_of")
            if cancel:
                if day and series in by_id and by_id[series].get("repeat"):          # one day of a series called off
                    rule = by_id[series]["repeat"]
                    rule["skip"] = sorted(set(rule.get("skip") or []) | {day})
                    removed.append(e)
                if e["id"] in by_id:
                    self._events = [x for x in self._events if x["id"] != e["id"]]
                    removed.append(e)
                continue
            if day and series in by_id and by_id[series].get("repeat"):               # that day moves: the series skips it
                rule = by_id[series]["repeat"]
                rule["skip"] = sorted(set(rule.get("skip") or []) | {day})
            old = by_id.get(e["id"])
            if old is None:
                self._events.append(e)
                by_id[e["id"]] = e
                fresh.append(e)
            else:
                kept = (old.get("repeat") or {}).get("skip")
                new = dict(e)
                if kept and new.get("repeat"):
                    new["repeat"]["skip"] = sorted(set(kept) | set(new["repeat"].get("skip") or []))
                fields = ("title", "date", "time", "repeat", "location", "status", "declined_by", "series", "instead_of")
                if any(old.get(k) != new.get(k) for k in fields):
                    for field in fields:
                        old.pop(field, None)
                    old.update(new)
                    changed.append(old)
        kept = self._save() if fresh or changed or removed else ""
        shown = (fresh or changed or [e for e in found if e["id"] in by_id] or found)
        if shown and not cancel:
            first = dt.date.fromisoformat(shown[0]["date"])
            self._selected, self._year, self._month = first, first.year, first.month
        name = lambda rows: f"“{rows[0]['title']}”" if len(rows) == 1 else f"{len(rows)} events"      # noqa: E731
        if cancel:
            self._notice = f"Removed {name(removed)}: the organiser cancelled." if removed else "That cancellation is for something that isn't in your calendar."
        elif not found:
            self._notice = "That file has no events in it."
        elif fresh or changed:
            self._notice = " ".join(x for x in (f"Added {name(fresh)}." if fresh else "", f"Updated {name(changed)} to match." if changed else "") if x)
        else:
            self._notice = f"{name(found)} {'is' if len(found) == 1 else 'are'} already in your calendar."
        self._notice = kept or self._notice
        self.changed.emit()

    @Slot()
    def clearNotice(self) -> None:
        self._notice = ""
        self.changed.emit()

    @staticmethod
    def _sample(today: dt.date) -> list:
        first = today.replace(day=1)
        rows = [(2, "09:30", "Design review"), (2, "14:00", "Dentist"), (6, "", "Release notes due"),
                (today.day - 1, "10:00", "Build ISO 0.1"), (today.day - 1, "16:30", "Call with Sam"),
                (15, "19:00", "Dinner"), (21, "", "Day off"), (24, "11:00", "Hardware test")]
        return [{"id": str(i), "date": (first + dt.timedelta(days=max(0, d))).isoformat(), "time": t, "title": n}
                for i, (d, t, n) in enumerate(rows)]

    def _load(self) -> list:
        import huginn_store
        self._later = huginn_store.Later(self._file, kind=list, default=lambda: self._base, damaged=lambda err: self._base, indent=1,
                                         failed=lambda err: self._failed.emit(str(getattr(err, "strerror", "") or err)))
        try:
            return self._sound(self._later.read())
        except OSError:
            return []
        except ValueError:
            pass
        # (a damaged calendar was read as an empty one, and the next save made that so)
        try:
            with huginn_store.locked(self._file, 0):               # (not while someone is putting it right)
                return self._sound(huginn_store.read_json(self._file, [], kind=list))
        except huginn_store.Damaged as err:
            self._problem = "The calendar file couldn't be read" + (f"; it was kept as {Path(err.kept).name}." if err.kept else ".")
        except OSError:
            self._problem = "The calendar file couldn't be read."
        return []

    @staticmethod
    def _sound(data: list) -> list:
        return [e for e in data if isinstance(e, dict) and {"id", "date", "title"} <= e.keys()]

    def _save(self) -> str:
        """Put what this window did since the last save into the file as it is by then: other programs' events (sync,
        online accounts, another window) stay, and an event changed here and there gets both changes. On a thread of its
        own, so the window never waits. Says what had to be kept, when that isn't simply what was asked for."""
        if self._demo:
            return ""
        import huginn_store
        changes = copy.deepcopy(huginn_store.row_changes(self._base, self._events, self.event_key))
        if not changes:
            return ""
        self._later.change(lambda rows: huginn_store.lay_over(rows, changes, key=self.event_key, copy_of=self.put_back, join=self.join_fields))
        self._take()
        here = {self.event_key(e) for e in self._events}
        for old, new in changes:
            if new is None and self.event_key(old) in here:
                return f"“{old['title']}” was just changed somewhere else, so it's still here. Remove it again if you don't need it."
            if old is not None and new is not None and self.event_key(self.put_back(new)) in here:
                return f"“{new['title']}” was also changed somewhere else. Both are in your calendar."
        return ""

    def _say_failed(self, why: str) -> None:
        # said in the window, not only on stderr (every change went on as if saved)
        self._problem = f"Couldn't save the calendar: {why}. Your changes are here until it can be."
        self.changed.emit()

    REPEATS = {"daily": "every day", "weekly": "every week", "monthly": "every month", "yearly": "every year"}
    ALERT_MINUTES = (0, 5, 10, 15, 30, 60)

    _counted = {}                                                  # for "N times" rules: the days they land on, worked out once

    @staticmethod
    def _hits(start: dt.date, rule: dict, day: dt.date) -> bool:
        """Would the pattern land on this day, leaving aside its end, its count and skipped days?"""
        every, freq = max(1, int(rule.get("interval") or 1)), rule["freq"]
        days = sorted(set(d for d in (rule.get("days") or []) if 0 <= d <= 6))
        last = cal.monthrange(day.year, day.month)[1]
        nth_ok = any(day.weekday() == wd and ((day.day - 1) // 7 + 1 == n if n > 0 else (last - day.day) // 7 + 1 == -n) for n, wd in (rule.get("nth") or []))
        if freq == "daily":
            return (day - start).days % every == 0 and (not days or day.weekday() in days)
        if freq == "weekly":
            weeks = ((day - dt.timedelta(days=day.weekday())) - (start - dt.timedelta(days=start.weekday()))).days // 7
            return weeks % every == 0 and day.weekday() in (days or [start.weekday()])
        if freq == "monthly":
            if ((day.year - start.year) * 12 + day.month - start.month) % every:
                return False
            if rule.get("nth"):
                return nth_ok
            if rule.get("monthdays"):
                return any(day.day == (d if d > 0 else last + 1 + d) for d in rule["monthdays"])
            return day.day == start.day                            # a 31st skips the short months
        if (day.year - start.year) % every or day.month not in (rule.get("months") or [start.month]):
            return False
        return nth_ok if rule.get("nth") else day.day == start.day

    @staticmethod
    def _falls_on(e: dict, day: dt.date) -> bool:
        """Does this event happen on this day? Covers events that repeat."""
        rule = e.get("repeat")
        iso = day.isoformat()
        if not rule or rule.get("freq") not in Calendar.REPEATS:
            return e["date"] == iso
        if iso < e["date"] or iso in (rule.get("skip") or ()) or (rule.get("until") and iso > rule["until"]):
            return False
        start = dt.date.fromisoformat(e["date"])
        if not Calendar._hits(start, rule, day):
            return False
        if rule.get("count"):
            key = json.dumps([e["date"], {k: v for k, v in rule.items() if k != "skip"}], sort_keys=True)
            landed = Calendar._counted.get(key)
            if landed is None:
                landed, at, want = set(), start, min(int(rule["count"]), 3000)
                for _ in range(366 * 60):                          # look at most sixty years ahead
                    if len(landed) >= want:
                        break
                    if Calendar._hits(start, rule, at):
                        landed.add(at.isoformat())
                    at += dt.timedelta(days=1)
                if len(Calendar._counted) > 400:
                    Calendar._counted.clear()
                Calendar._counted[key] = landed
            return iso in landed
        return True

    @staticmethod
    def repeat_words(rule: dict) -> str:
        if not rule or rule.get("freq") not in Calendar.REPEATS:
            return ""
        every, freq = max(1, int(rule.get("interval") or 1)), rule["freq"]
        if freq == "daily" and sorted(rule.get("days") or []) == [0, 1, 2, 3, 4] and every == 1:
            return "every weekday"
        unit = {"daily": "day", "weekly": "week", "monthly": "month", "yearly": "year"}[freq]
        words = f"every {unit}" if every == 1 else f"every other {unit}" if every == 2 else f"every {every} {unit}s"
        if rule.get("nth"):
            place = {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth", -1: "last", -2: "second-to-last"}
            words += ", on the " + " and ".join(f"{place.get(n, str(n))} {cal.day_name[wd]}" for n, wd in rule["nth"][:3])
        elif rule.get("monthdays") == [-1]:
            words += ", on its last day"
        elif freq in ("weekly", "daily") and len(rule.get("days") or []) > 1:
            words += ", " + " ".join(cal.day_abbr[d] for d in sorted(rule["days"]))
        return words

    def _on(self, day: dt.date) -> list:
        iso = day.isoformat()
        rows = [dict(e, date=iso, repeats=self.repeat_words(e.get("repeat"))) for e in self._events if self._falls_on(e, day)]
        rows += [{"id": "rem-" + r["id"], "date": iso, "time": r.get("time", ""), "title": r["title"], "repeats": "a reminder", "reminder": True}
                 for r in self._reminders() if r.get("due") == iso and not r.get("done")]
        return sorted(rows, key=lambda e: e.get("time") or "")

    title = Property(str, lambda self: f"{cal.month_name[self._month]} {self._year}", notify=changed)
    selected = Property(str, lambda self: self._selected.isoformat(), notify=changed)
    selectedLabel = Property(str, lambda self: self._selected.strftime("%A, %B ") + str(self._selected.day), notify=changed)
    weekdays = Property("QVariantList", lambda self: [cal.day_abbr[i] for i in range(7)], constant=True)

    @Property("QVariantList", notify=changed)
    def days(self):
        today, out = dt.date.today(), []
        for day in cal.Calendar(firstweekday=0).itermonthdates(self._year, self._month):
            out.append({"date": day.isoformat(), "day": day.day, "inMonth": day.month == self._month,
                        "today": day == today, "selected": day == self._selected, "events": self._on(day)})
        return out

    @Property("QVariantList", notify=changed)
    def agenda(self):
        rows = self._on(self._selected)
        day, event_id = self._alert_target
        if day == self.selected:
            rows.sort(key=lambda e: e["id"] != event_id)
            for row in rows:
                row["alertTarget"] = row["id"] == event_id
        return rows

    @Property("QVariantList", notify=changed)
    def upcoming(self):
        rows, day = [], dt.date.today()
        last = max([day.isoformat()] + [e["date"] for e in self._events])
        for _ in range(400):                                       # the next six things, looking up to about a year ahead
            if len(rows) >= 6 or (day.isoformat() > last and not any(e.get("repeat") for e in self._events)):
                break
            rows.extend(self._on(day))
            day += dt.timedelta(days=1)
        rows = rows[:6]
        return [dict(e, when=dt.date.fromisoformat(e["date"]).strftime("%a %b ") + str(dt.date.fromisoformat(e["date"]).day)) for e in rows]

    # ---- the week that holds the selected day
    def _week_start(self) -> dt.date:
        return self._selected - dt.timedelta(days=self._selected.weekday())

    @Property(str, notify=changed)
    def weekTitle(self):
        a = self._week_start()
        b = a + dt.timedelta(days=6)
        left = f"{cal.month_abbr[a.month]} {a.day}" + (f", {a.year}" if a.year != b.year else "")
        right = (f"{cal.month_abbr[b.month]} " if b.month != a.month else "") + f"{b.day}, {b.year}"
        return f"{left} – {right}"

    def _span(self) -> tuple[int, int]:
        """First and last hour the week view shows: 7 to 21, wider when an event falls outside."""
        first, last = 7, 21
        start = self._week_start()
        for i in range(7):
            for e in self._on(start + dt.timedelta(days=i)):
                if e.get("time"):
                    hour = int(e["time"][:2])
                    first, last = min(first, hour), max(last, min(24, hour + 1))
        return first, last

    @Property("QVariantList", notify=changed)
    def weekHours(self):
        first, last = self._span()
        return [f"{h:02d}:00" for h in range(first, last)]

    @Property("QVariantList", notify=changed)
    def week(self):
        """Seven days. A timed event has `at` and `length` as fractions of the lane (events have no end, so one hour)."""
        today, start = dt.date.today(), self._week_start()
        first, last = self._span()
        total = (last - first) * 60
        out = []
        for i in range(7):
            day = start + dt.timedelta(days=i)
            timed, all_day = [], []
            for e in self._on(day):
                if e.get("time"):
                    minutes = int(e["time"][:2]) * 60 + int(e["time"][3:5]) - first * 60
                    timed.append(dict(e, at=minutes / total, length=min(60, total - minutes) / total))
                else:
                    all_day.append(e)
            for k, e in enumerate(timed):                      # events that overlap share the lane side by side
                clash = [x for x in timed if x["at"] < e["at"] + e["length"] and e["at"] < x["at"] + x["length"]]
                e["cols"], e["col"] = len(clash), clash.index(e)
            out.append({"date": day.isoformat(), "label": cal.day_abbr[day.weekday()], "day": day.day, "today": day == today,
                        "selected": day == self._selected, "timed": timed, "allDay": all_day})
        return out

    @Slot(int)
    def stepWeek(self, weeks: int) -> None:
        try:
            self._selected += dt.timedelta(days=7 * max(-520, min(520, weeks)))
        except OverflowError:                                  # the calendar ends at the years 1 and 9999
            return
        self._year, self._month = self._selected.year, self._selected.month
        self.changed.emit()

    @Slot(int)
    def step(self, months: int) -> None:
        m = self._month - 1 + max(-1200, min(1200, months))
        year = self._year + m // 12
        if not 1 <= year <= 9998:                              # (past either end the month's days can't be worked out,
            return                                             #  and the calendar stayed broken until it was closed)
        self._year, self._month = year, m % 12 + 1
        self.changed.emit()

    @Slot()
    def today(self) -> None:
        t = dt.date.today()
        self._year, self._month, self._selected = t.year, t.month, t
        self.changed.emit()

    @Slot(str)
    def select(self, iso: str) -> None:
        try:
            picked = dt.date.fromisoformat(iso)
        except (TypeError, ValueError):
            return
        if not 1 <= picked.year <= 9998:
            return
        self._selected = picked
        self._year, self._month = self._selected.year, self._selected.month
        self.changed.emit()

    @Slot(str, str)
    def add(self, title: str, time_text: str) -> None:
        self.addRepeating(title, time_text, "")

    @Slot(str)
    def invite(self, event_id: str) -> None:
        """Start a message in Mail that carries this event as an invitation; you add the people there."""
        e = next((x for x in self._events if x["id"] == event_id), None)
        if e is None:
            return
        if not e["id"].startswith("ics-"):
            when = dt.date.fromisoformat(e["date"]).strftime("%A %-d %B %Y") + (f" at {e['time']}" if e.get("time") else "")
            send_by_mail([], "Invitation: " + e["title"], f"You're invited to “{e['title']}” on {when}." + (f" It repeats {self.repeat_words(e.get('repeat'))}." if e.get("repeat") else ""),
                         {"uid": e["id"] + "@huginn", "title": e["title"], "date": e["date"], "time": e.get("time", ""), "repeat": e.get("repeat") or {}})
        else:
            self._notice = "That event came from someone else's invitation, so it's theirs to send out."
            self.changed.emit()

    @Slot(str, str)
    def skip(self, event_id: str, iso: str) -> None:
        """Take one day out of an event that repeats."""
        for e in self._events:
            if e["id"] == event_id and e.get("repeat"):
                e["repeat"]["skip"] = sorted(set(e["repeat"].get("skip") or []) | {iso})
        self._notice = self._save() or self._notice
        self.changed.emit()

    @Slot(str, str, str)
    @Slot(str, str, str, int)
    def addRepeating(self, title: str, time_text: str, freq: str, alert: int = 10) -> None:
        title, time_text = title.strip(), time_text.strip()
        if not title:
            return
        try:
            time_text = dt.datetime.strptime(time_text, "%H:%M").strftime("%H:%M") if time_text else ""
        except ValueError:
            time_text = ""
        event = {"id": uuid.uuid4().hex, "date": self._selected.isoformat(), "time": time_text, "title": title}
        if time_text and alert in self.ALERT_MINUTES:
            event["alert"] = alert
        if freq == "weekdays":
            event["repeat"] = {"freq": "daily", "interval": 1, "days": [0, 1, 2, 3, 4]}
        elif freq in self.REPEATS:
            event["repeat"] = {"freq": freq, "interval": 1}
        self._events.append(event)
        self._save()
        self.changed.emit()

    @Slot(str)
    def remove(self, event_id: str) -> None:
        self._events = [e for e in self._events if e["id"] != event_id]
        self._notice = self._save() or self._notice
        self.changed.emit()
