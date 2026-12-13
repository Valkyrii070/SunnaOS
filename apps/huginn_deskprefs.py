"""Settings › Desktop & Dock: the parts of it the shell keeps in files of its own — the dock's stacks
(~/.config/huginn-shell/stacks.json) and Today (today.json). The shell watches both and follows changes."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "huginn-shell"
STACKS, TODAY = CONFIG / "stacks.json", CONFIG / "today.json"
CITIES = ["Reykjavík", "London", "Paris", "Berlin", "New York", "Chicago", "Los Angeles", "Tokyo", "Sydney", "Singapore", "Dubai", "São Paulo"]


def _later(path: Path, known, is_known, report):
    """Changes to one of those files: each into the file as it is by then (the dock changes it too), never waiting for it
    in the window. `known`: what Settings last read, to go on from if the file is damaged."""
    import huginn_store

    def on_damaged(err):
        report(f"Could not read {path.name}: {err}")
        if not getattr(err, "kept", "") or not is_known():
            raise err
        return dict(known())

    return huginn_store.Later(path, mode=None, indent=1, damaged=on_damaged,
                              failed=lambda err: report(f"Could not save {path.name}: {err}"))


def _read_initial(path: Path, default: dict, report) -> tuple:
    """Read through huginn_store.read_json so a damaged file is kept aside and reported, never treated as empty."""
    import huginn_store
    try:
        data = huginn_store.read_json(path, None, kind=dict)
    except huginn_store.Damaged as err:
        report(f"Could not read {path.name}: {err}", defer=True)
        return dict(default), False, not bool(err.kept)
    except OSError as err:
        report(f"Could not read {path.name}: {err.strerror or err}", defer=True)
        return dict(default), False, True
    return ({**default, **data} if data else dict(default)), True, False


def _read(later, current: dict) -> dict:
    try:
        return {**current, **later.read()}
    except (OSError, ValueError, AttributeError, TypeError):
        return dict(current)


class DeskPrefs(QObject):
    changed = Signal()
    failed = Signal(str)
    _deliver_failed = Signal(str)

    def __init__(self):
        super().__init__()
        self._problem = ""
        self._deliver_failed.connect(self._on_deliver_failed)
        default_stacks = {"folders": [str(Path.home() / "Downloads")], "sort": "date", "view": "list", "clear30": False}
        default_today = {"islands": {"month": True, "weather": True, "agenda": True, "clocks": True}, "clocks": ["Reykjavík", "New York", "Tokyo"]}
        self._stacks, self._stacks_known, self._stacks_blocked = _read_initial(STACKS, default_stacks, self._report)
        self._today, self._today_known, self._today_blocked = _read_initial(TODAY, default_today, self._report)
        self._stacks_file = _later(STACKS, lambda: self._stacks, lambda: self._stacks_known, self._report)
        self._today_file = _later(TODAY, lambda: self._today, lambda: self._today_known, self._report)

    def _on_deliver_failed(self, msg: str) -> None:
        self._problem = msg
        self.failed.emit(msg)
        self.changed.emit()

    def _report(self, msg: str, *, defer: bool = False) -> None:
        self._problem = msg
        print(msg, file=sys.stderr)
        if defer:
            QTimer.singleShot(0, lambda m=msg: self.failed.emit(m))
        else:
            self._deliver_failed.emit(msg)

    def _fresh(self) -> None:   # the dock may have changed them meanwhile (a folder added); start from what's saved
        self._stacks = _read(self._stacks_file, self._stacks)
        self._today = _read(self._today_file, self._today)

    @Slot(str, str)
    def setStack(self, key: str, value: str) -> None:
        if self._stacks_blocked:
            self._report(self._problem or f"Could not save {STACKS.name}: the existing file could not be read.")
            return
        if key in ("sort", "view", "clear30"):
            new = value == "true" if key == "clear30" else value
            self._stacks_file.change(lambda data: data.update({key: new}))
        self._fresh()
        self.changed.emit()

    @Slot(str, bool)
    def setIsland(self, name: str, on: bool) -> None:
        if self._today_blocked:
            self._report(self._problem or f"Could not save {TODAY.name}: the existing file could not be read.")
            return
        shown = dict(self._today.get("islands", {}))               # (for a file that doesn't say yet)
        self._today_file.change(lambda data: data.setdefault("islands", dict(shown)).update({name: on}))
        self._fresh()
        self.changed.emit()

    @Slot(str, bool)
    def setClock(self, city: str, on: bool) -> None:
        if self._today_blocked:
            self._report(self._problem or f"Could not save {TODAY.name}: the existing file could not be read.")
            return
        shown = list(self._today.get("clocks", []))                # (for a file that doesn't say yet)

        def change(data: dict) -> None:
            clocks = data.get("clocks", shown)
            if on != (city in clocks):
                data["clocks"] = ([c for c in clocks if c != city] + ([city] if on else []))[:4]
        self._today_file.change(change)
        self._fresh()
        self.changed.emit()

    stacks = Property("QVariantMap", lambda self: self._stacks, notify=changed)
    today = Property("QVariantMap", lambda self: self._today, notify=changed)
    cities = Property("QVariantList", lambda self: CITIES, constant=True)
    problem = Property(str, lambda self: self._problem, notify=changed)
