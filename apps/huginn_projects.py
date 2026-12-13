"""Read the Pro apps' existing project lists without starting them or recording history."""
import json
import os
import stat
from itertools import islice
from pathlib import Path

from PySide6.QtCore import QSettings, QStandardPaths

import huginn_recent

APPS = {"clips": "Clips", "tempo": "Tempo", "easel": "Easel", "animate": "Flipbook", "code": "Forge"}
SUFFIXES = {"clips": ".clips", "tempo": ".tempo", "easel": ".easel", "animate": ".hanim"}
MAX_STATE_BYTES = 2 * 1024 * 1024
MAX_MANIFEST_BYTES = 16 * 1024 * 1024
MAX_FOLDER_ENTRIES = 4096


def _location(kind, fallback: str) -> Path:
    path = QStandardPaths.writableLocation(kind)
    return Path(path) if path else Path.home() / fallback


def _folders() -> dict:
    locations = QStandardPaths.StandardLocation
    return {
        "clips": _location(locations.MoviesLocation, "Videos") / "Clips" / "Projects",
        "tempo": _location(locations.MusicLocation, "Music") / "Tempo",
        "easel": _location(locations.PicturesLocation, "Pictures"),
        "animate": _location(locations.DocumentsLocation, "Documents"),
    }


def _json(path: Path, limit: int) -> dict:
    try:
        # A replaced file can grow or become a FIFO between discovery and open.
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
                return {}
            raw = stream.read(limit + 1)
        data = json.loads(raw) if len(raw) <= limit else None
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def _animation_recent():
    settings = QSettings("Huginn", "Animate")
    settings.setFallbacksEnabled(False)
    try:
        info = Path(settings.fileName()).lstat()
        if stat.S_ISREG(info.st_mode) and info.st_size <= MAX_STATE_BYTES:
            recent = settings.value("recent", [])
            if settings.status() == QSettings.Status.NoError:
                return [recent] if isinstance(recent, str) else recent
    except OSError:
        pass
    return []


def _project(app: str, value: str, clips_root: Path) -> tuple | None:
    if not isinstance(value, str) or not value or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in value):
        return None
    path = Path(value)
    if not path.is_absolute() or ".." in path.parts or (app in SUFFIXES and path.suffix != SUFFIXES[app]):
        return None
    try:
        if app == "clips" and path.parent != clips_root:
            return None
        # Resolve before handing the path to an app. Reject linked leaves and linked intermediate folders.
        if path.resolve(strict=True) != path:
            return None
        info = path.lstat()
        if app in ("clips", "tempo", "code"):
            if not stat.S_ISDIR(info.st_mode):
                return None
            if app != "code" and not _json(path / "project.json", MAX_MANIFEST_BYTES):
                return None
        elif not stat.S_ISREG(info.st_mode):
            return None
    except (OSError, RuntimeError, ValueError):
        return None
    return path, info.st_mtime


def _in_folder(folder: Path, suffix: str):
    try:
        if folder.resolve(strict=True) == folder:
            for path in islice(folder.iterdir(), MAX_FOLDER_ENTRIES):
                if not path.name.startswith(".") and path.suffix == suffix:
                    yield str(path)
    except (OSError, RuntimeError):
        pass


def find(query: str, limit: int = 6) -> list:
    """Matching projects, newest first among equally relevant names."""
    words = query.casefold().split()
    if not words or not huginn_recent.remembering():
        return []
    folders = _folders()
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "huginn"
    recent = {
        "tempo": [_json(data / "tempo" / "state.json", MAX_STATE_BYTES).get("last")],
        "easel": _json(data / "easel.json", MAX_STATE_BYTES).get("recent"),
        "animate": _animation_recent(),
        "code": _json(data / "code.json", MAX_STATE_BYTES).get("recent"),
    }
    hits = {}
    for app, label in APPS.items():
        values = recent.get(app)
        candidates = values[:12] if isinstance(values, list) else []
        if app in folders:
            candidates.extend(_in_folder(folders[app], SUFFIXES[app]))
        for value in candidates:
            if not isinstance(value, str):
                continue
            path = Path(value)
            name = path.name if app == "code" else path.stem
            if not all(word in f"{name} {label}".casefold() for word in words):
                continue
            project = _project(app, value, folders["clips"])
            if project:
                path, stamp = project
                hits[app, str(path)] = (not name.casefold().startswith(words[0]), -stamp, name.casefold(),
                                        {"name": name, "path": str(path), "app": app, "sub": label})
    return [row for _, _, _, row in sorted(hits.values(), key=lambda hit: hit[:3])[:limit]]


def launch_args(app: str, path: str) -> list:
    """Recheck a selected result and return the installed app's positional arguments."""
    if app not in APPS or not huginn_recent.remembering() or not _project(app, path, _folders()["clips"]):
        return []
    return ["/usr/share/huginn-apps/huginn_app.py", app, path]
