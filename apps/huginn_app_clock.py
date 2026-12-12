"""Clock (apps/qml/Clock.qml): world clocks, alarms (kept by huginn_alarms), the timer and the stopwatch.

It never imports huginn_app.
"""
import datetime as dt
import re

from PySide6.QtCore import Property, QObject, Signal, Slot


class Clock(QObject):
    """World clock (the cities are yours to choose), alarms (rung by the desktop whether or not Clock is open:
    huginn_alarms.py) and the timer's ring; the stopwatch and timer themselves live in the QML."""
    changed = Signal()

    def __init__(self, demo: bool = False):
        super().__init__()
        import huginn_alarms
        self._al, self._demo = huginn_alarms, demo
        self._data = {"alarms": [{"id": "a1", "time": "07:00", "days": [0, 1, 2, 3, 4], "label": "Wake up", "on": True},
                                 {"id": "a2", "time": "09:30", "days": [5, 6], "label": "", "on": False}],
                      "cities": [list(c) for c in huginn_alarms.DEFAULT_CITIES], "rang": {}} if demo else huginn_alarms.read()
        self._zones = None

    def _change(self, edit) -> None:
        if self._demo:
            edit(self._data)
        else:
            self._data = self._al.change(edit)
        self.changed.emit()

    @Slot(result="QVariantList")
    def world(self) -> list:
        try:
            from zoneinfo import ZoneInfo
        except ImportError:
            return []
        here, out = dt.datetime.now().astimezone(), []
        for city, zone in self._data["cities"]:
            try:
                there = here.astimezone(ZoneInfo(zone))
            except Exception:       # zone data missing on this system
                continue
            hours = (there.utcoffset() - here.utcoffset()).total_seconds() / 3600
            day = "Today" if there.date() == here.date() else ("Tomorrow" if there.date() > here.date() else "Yesterday")
            gap = "Same time" if hours == 0 else f"{abs(hours):g} h {'ahead' if hours > 0 else 'behind'}"
            out.append({"city": city, "zone": zone, "time": there.strftime("%H:%M"), "note": f"{day} · {gap}", "night": there.hour < 6 or there.hour >= 20})
        return out

    @Slot(str, result="QVariantList")
    def findCities(self, text: str) -> list:
        """Places to add to the world clock: time zones whose city (or region) has these letters, up to 30."""
        if self._zones is None:
            self._zones = self._al.zones()
        q = (text or "").strip().lower()
        have = {z for _c, z in self._data["cities"]}
        rows = [(c, z) for c, z in self._zones if z not in have and (not q or q in c.lower() or q in z.lower().replace("_", " "))]
        rows.sort(key=lambda r: (not r[0].lower().startswith(q), r[0]))
        return [{"city": c, "zone": z, "region": z.split("/")[0].replace("_", " ")} for c, z in rows[:30]]

    @Slot(str, str)
    def addCity(self, city: str, zone: str) -> None:
        self._change(lambda d: d["cities"].append([city, zone]) if [city, zone] not in d["cities"] and len(d["cities"]) < 24 else None)

    @Slot(str)
    def removeCity(self, zone: str) -> None:
        self._change(lambda d: d.update(cities=[c for c in d["cities"] if c[1] != zone]))

    # ---- alarms
    @Property("QVariantList", notify=changed)
    def alarms(self):
        now, out = dt.datetime.now(), []
        for a in sorted(self._data["alarms"], key=lambda a: a["time"]):
            nxt = self._al.next_ring(a, now)
            out.append({"id": a["id"], "time": a["time"], "label": a.get("label", ""), "on": bool(a.get("on")), "days": list(a.get("days") or []),
                        "daysWords": self._al.days_words(a.get("days") or []), "next": self._al.until_words(nxt, now) if nxt else "",
                        "snoozed": bool(a.get("snooze")) and bool(a.get("on"))})
        return out

    @Slot(str, str, "QVariantList", str, result=str)
    def saveAlarm(self, ident: str, when: str, days, label: str) -> str:
        """A new alarm (ident "") or a changed one. Returns "" or what's wrong."""
        at = self._al.parse_time(when)
        if not at:
            return "Type a time, like 7:30 or 19:30."
        try:
            days = sorted({int(d) for d in days if 0 <= int(d) <= 6})
        except (TypeError, ValueError):
            days = []

        def edit(d):
            for a in d["alarms"]:
                if a["id"] == ident:
                    a.update(time=at, days=days, label=label.strip()[:60], on=True)
                    a.pop("snooze", None)
                    d["rang"].pop(ident, None)
                    return
            if len(d["alarms"]) < 40:
                d["alarms"].append({"id": self._al.new_id(), "time": at, "days": days, "label": label.strip()[:60], "on": True})
        self._change(edit)
        return ""

    @Slot(str, bool)
    def setAlarmOn(self, ident: str, on: bool) -> None:
        def edit(d):
            for a in d["alarms"]:
                if a["id"] == ident:
                    a["on"] = bool(on)
                    a.pop("snooze", None)
                    d["rang"].pop(ident, None)
        self._change(edit)

    @Slot(str)
    def removeAlarm(self, ident: str) -> None:
        self._change(lambda d: d.update(alarms=[a for a in d["alarms"] if a["id"] != ident]))

    @Slot()
    def reread(self) -> None:
        """An alarm rang (it may have turned itself off or been snoozed): show the alarms as they are now."""
        if not self._demo:
            self._data = self._al.read()
        self.changed.emit()

    @Slot(str, result=int)
    def timerSeconds(self, text: str) -> int:
        """A timer's length as typed, in seconds (0: not one): 5 (minutes), 1:30 (minutes:seconds), 1:05:00, 45s, 2h, 2h15m."""
        t = (text or "").strip().lower().replace(" ", "")
        if not t:
            return 0
        if ":" in t:
            try:
                parts = [int(x) for x in t.split(":")]
            except ValueError:
                return 0
            if len(parts) > 3 or any(x < 0 for x in parts):
                return 0
            total = 0
            for x in parts:
                total = total * 60 + x
            return total if 0 < total <= 100 * 3600 else 0
        m = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m(?:in)?)?(?:(\d+)s)?", t)
        if m and any(m.groups()):
            total = int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3) or 0)
        elif t.isdigit():
            total = int(t) * 60                                # a bare number is minutes
        else:
            return 0
        return total if 0 < total <= 100 * 3600 else 0
