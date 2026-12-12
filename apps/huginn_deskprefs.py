"""Settings › Desktop & Dock: the parts of it the shell keeps in files of its own — the dock's stacks
(~/.config/huginn-shell/stacks.json) and Today (today.json). The shell watches both and follows changes."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot

CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "huginn-shell"
STACKS, TODAY = CONFIG / "stacks.json", CONFIG / "today.json"
CITIES = ["Reykjavík", "London", "Paris", "Berlin", "New York", "Chicago", "Los Angeles", "Tokyo", "Sydney", "Singapore", "Dubai", "São Paulo"]


def _later(path: Path, known):
    """Changes to one of those files: each into the file as it is by then (the dock changes it too), never waiting for it
    in the window. `known`: what Settings last read, to go on from if the file is damaged."""
    import huginn_store
    return huginn_store.Later(path, mode=None, indent=1, damaged=lambda err: known(),
                              failed=lambda err: print(f"Could not save {path.name}: {err}", file=sys.stderr))


def _read(later, default: dict) -> dict:
    try:
        return {**default, **later.read()}
    except (OSError, ValueError, AttributeError, TypeError):
        return dict(default)


class DeskPrefs(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self._stacks_file, self._today_file = _later(STACKS, lambda: self._stacks), _later(TODAY, lambda: self._today)
        self._stacks = _read(self._stacks_file, {"folders": [str(Path.home() / "Downloads")], "sort": "date", "view": "list", "clear30": False})
        self._today = _read(self._today_file, {"islands": {"month": True, "weather": True, "agenda": True, "clocks": True}, "clocks": ["Reykjavík", "New York", "Tokyo"]})

    def _fresh(self) -> None:   # the dock may have changed them meanwhile (a folder added); start from what's saved
        self._stacks = _read(self._stacks_file, self._stacks)
        self._today = _read(self._today_file, self._today)

    @Slot(str, str)
    def setStack(self, key: str, value: str) -> None:
        if key in ("sort", "view", "clear30"):
            new = value == "true" if key == "clear30" else value
            self._stacks_file.change(lambda data: data.update({key: new}))
        self._fresh()
        self.changed.emit()

    @Slot(str, bool)
    def setIsland(self, name: str, on: bool) -> None:
        shown = dict(self._today.get("islands", {}))               # (for a file that doesn't say yet)
        self._today_file.change(lambda data: data.setdefault("islands", dict(shown)).update({name: on}))
        self._fresh()
        self.changed.emit()

    @Slot(str, bool)
    def setClock(self, city: str, on: bool) -> None:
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
