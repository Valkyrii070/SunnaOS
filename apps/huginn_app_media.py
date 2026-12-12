"""Music and Media Player (apps/qml/Music.qml and Video.qml): the library both show, what a file says of itself, and
subtitles.

It never imports huginn_app.
"""
import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from huginn_app_core import said_place, VIDEO


def media_tags(path: str) -> dict:
    """A song's or video's own title, artist, album, track number and length, read with ffprobe ({} when it can't)."""
    try:
        out = subprocess.run(["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", path],
                             capture_output=True, text=True, timeout=8).stdout
        probe = json.loads(out or "{}")
        fmt = probe.get("format") or {}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}
    tags = {}
    for holder in (probe.get("streams") or []) + [fmt]:          # (Ogg keeps its tags on the stream; the file's own win)
        tags.update({str(k).lower(): str(v).strip() for k, v in (holder.get("tags") or {}).items()})
    try:
        seconds = float(fmt.get("duration") or 0)
    except ValueError:
        seconds = 0.0
    track = tags.get("track", "").split("/")[0]
    album_artist = tags.get("album_artist") or tags.get("albumartist") or tags.get("album artist", "")
    return {"title": tags.get("title", ""), "artist": tags.get("artist") or tags.get("album_artist", ""), "album": tags.get("album", ""),
            "albumArtist": album_artist or ("Various Artists" if tags.get("compilation", "").casefold() in ("1", "true", "yes") else ""),
            "track": int(track) if track.isdigit() else 0, "seconds": round(seconds, 1)}


def clock_words(seconds: float) -> str:
    s = int(round(seconds))
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def read_subtitles(text: str) -> list:
    """Subtitles from a .srt or .vtt file's text: [{"a": start ms, "b": end ms, "text"}], in order."""
    cues = []
    stamp = r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})"
    for block in re.split(r"\n\s*\n", text.replace("\r", "")):
        lines = [ln for ln in block.strip().split("\n") if ln.strip()]
        at = next((i for i, ln in enumerate(lines) if "-->" in ln), -1)
        if at < 0:
            continue
        m = re.match(r"\s*%s\s*-->\s*%s" % (stamp, stamp), lines[at])
        if not m:
            continue
        g = m.groups()

        def ms(h, mi, sec, frac):
            return ((int(h or 0) * 60 + int(mi)) * 60 + int(sec)) * 1000 + int(frac.ljust(3, "0"))
        words = "\n".join(lines[at + 1:])
        words = re.sub(r"</?[a-zA-Z][^>]*>|\{\\[^}]*\}", "", words).strip()       # (styling marks: <i>, {\an8})
        if words:
            cues.append({"a": ms(*g[:4]), "b": ms(*g[4:]), "text": words})
    return sorted(cues, key=lambda c: c["a"])


class Library(QObject):
    """Media files in a folder (Music or Videos by default), newest-first for video, by name for music. Each file's
    own tags and length are read in the background (ffprobe) and kept, so the list fills in a moment after it opens
    the first time and at once after that."""
    changed = Signal()
    _tagged = Signal()

    def __init__(self, kinds: set, folder: Path, demo: bool, first: str = ""):
        super().__init__()
        self._kinds, self._folder, self._first, self._demo = kinds, folder, first, demo
        state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "huginn"
        cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "huginn"
        self._places_file = state / "video-positions.json"
        self._tags_file = cache / ("video-tags.json" if kinds is VIDEO else "music-tags.json")
        self._tags, self._places = {}, {}
        if not demo:
            for attr, file in (("_tags", self._tags_file), ("_places", self._places_file)):
                try:
                    kept = json.loads(file.read_text(encoding="utf-8"))
                    setattr(self, attr, kept if isinstance(kept, dict) else {})
                except (OSError, ValueError):
                    pass
        self._items = self._sample() if demo else self._scan()
        self._tagged.connect(self._retag)
        if not demo and shutil.which("ffprobe"):
            threading.Thread(target=self._read_tags, daemon=True).start()

    def _sample(self) -> list:
        if self._kinds is VIDEO:
            names = [("Fjord at dawn", "4:12"), ("Shell preview walkthrough", "2:40"), ("Northern lights timelapse", "7:05"), ("Raven study", "1:18")]
            return [{"title": t, "artist": "", "album": "", "length": d, "url": "", "path": ""} for t, d in names]
        rows = [("Glacier Mouth", "Halda", "Low Sun", "3:48"), ("Kelp Forest", "Halda", "Low Sun", "4:21"), ("Low Sun", "Halda", "Low Sun", "5:02"),
                ("Paper Boats", "Nine Lanterns", "Harbour Songs", "3:15"), ("Salt Road", "Nine Lanterns", "Harbour Songs", "4:40"),
                ("Tin Roof Rain", "Mara Quill", "Small Hours", "2:58"), ("Small Hours", "Mara Quill", "Small Hours", "3:36"),
                ("Lighthouse Keeper", "Mara Quill", "Small Hours", "4:09")]
        return [self._with_tags({"title": t, "artist": a, "album": al, "length": d, "url": "", "path": f"/demo/{t}"})
                for t, a, al, d in rows]

    def _row(self, p: Path) -> dict:
        artist, _, title = p.stem.partition(" - ")
        row = {"title": title or p.stem, "artist": artist if title else "", "album": p.parent.name, "length": "", "track": 0,
               "url": QUrl.fromLocalFile(str(p)).toString(), "path": str(p)}
        return self._with_tags(row)

    def _with_tags(self, row: dict) -> dict:
        t = self._tags.get(row["path"])
        if t and self._kinds is not VIDEO:                 # (a video is known by its file's name)
            row.update({k: t[k] for k in ("title", "artist", "album") if t.get(k)}, track=t.get("track", 0))
        if self._kinds is not VIDEO:
            artist = (t or {}).get("albumArtist") or row["artist"]
            row["albumArtist"] = artist
            row["albumKey"] = json.dumps([row["album"], artist.casefold()])
        if t and t.get("seconds"):
            row["length"] = clock_words(t["seconds"])
        return row

    def _scan(self) -> list:
        rows = []
        if self._first and Path(self._first).is_file():
            rows.append(self._row(Path(self._first)))
        if self._folder.is_dir():
            for root, dirs, files in os.walk(self._folder):
                dirs[:] = sorted(d for d in dirs if not d.startswith("."))
                for name in sorted(files):
                    p = Path(root, name)
                    if p.suffix.lower() in self._kinds and str(p) != self._first:
                        rows.append(self._row(p))
                if len(rows) > 5000:
                    break
        return rows

    def _read_tags(self) -> None:
        """In the background: the tags of files not read yet (or changed since), a batch at a time."""
        fresh = 0
        for row in list(self._items):
            path = row["path"]
            try:
                stamp = os.stat(path).st_mtime_ns
            except OSError:
                continue
            cached = self._tags.get(path) or {}
            if cached.get("stamp") == stamp and (self._kinds is VIDEO or "albumArtist" in cached):
                continue
            tags = media_tags(path)
            if self._kinds is not VIDEO:
                tags.setdefault("albumArtist", "")
            self._tags[path] = dict(tags, stamp=stamp)
            fresh += 1
            if fresh % 25 == 0:
                self._tagged.emit()
        if fresh:
            self._tags = {p: t for p, t in self._tags.items() if os.path.exists(p)}
            try:
                import huginn_store
                huginn_store.write_json(self._tags_file, self._tags, mode=None)
            except OSError:
                pass
            self._tagged.emit()

    def _retag(self) -> None:
        self._items = [self._with_tags(dict(r)) for r in self._items]
        self.changed.emit()

    items = Property("QVariantList", lambda self: self._items, notify=changed)
    folder = Property(str, lambda self: str(self._folder), constant=True)
    folderName = Property(str, lambda self: said_place(self._folder), constant=True)
    opened = Property(bool, lambda self: bool(self._first) and Path(self._first).is_file(), constant=True)   # started with a file: it plays

    @Property("QVariantList", notify=changed)
    def albums(self):
        seen = {}
        for it in self._items:
            name = it["album"] or "Unknown album"
            key = it.get("albumKey", name)
            seen.setdefault(key, {"key": key, "name": name, "artist": it.get("albumArtist", it["artist"])})
        return list(seen.values())

    @Slot()
    def rescan(self) -> None:
        """Look in the folder again (a file was added or taken away)."""
        if self._demo:
            return
        self._items = self._scan()
        self.changed.emit()
        if shutil.which("ffprobe"):
            threading.Thread(target=self._read_tags, daemon=True).start()

    @Slot("QVariantList", result=int)
    def addFiles(self, urls) -> int:
        """Files dropped on the window: they join the list (first). Returns how many were media."""
        added = []
        for u in urls or []:
            p = Path(QUrl(str(u)).toLocalFile() or str(u))
            if p.is_file() and p.suffix.lower() in self._kinds and not any(r["path"] == str(p) for r in self._items + added):
                added.append(self._row(p))
        if added:
            self._items = added + self._items
            self.changed.emit()
        return len(added)

    # ---- videos: subtitles beside the file, and where you stopped watching
    @Slot(str, result="QVariantList")
    def subtitles(self, path: str) -> list:
        """Subtitles in a file beside the video with its name (film.srt, film.en.srt, film.vtt), if there is one."""
        p = Path(path)
        try:
            found = sorted(f for f in p.parent.iterdir() if f.suffix.lower() in (".srt", ".vtt") and (f.stem == p.stem or f.stem.startswith(p.stem + ".")))
        except OSError:
            return []
        for f in found:
            try:
                raw = f.read_bytes()[:4_000_000]
            except OSError:
                continue
            for enc in ("utf-8-sig", "utf-16", "cp1252"):
                try:
                    cues = read_subtitles(raw.decode(enc))
                    if cues:
                        return cues
                except UnicodeError:
                    continue
        return []

    @Slot(str, result=float)
    def resumeAt(self, path: str) -> float:
        """Where this video was stopped (ms), if it was partway through."""
        try:
            return float((self._places.get(path) or {}).get("at", 0))
        except (TypeError, ValueError):
            return 0.0

    @Slot(str, float, float)
    def remember(self, path: str, position: float, duration: float) -> None:
        """Keep where a video was stopped: only for ones over five minutes long, and not at the very start or end."""
        if self._demo or not path:
            return
        if duration > 300000 and 30000 < position < duration - 60000:
            self._places[path] = {"at": round(position), "when": int(time.time())}
        elif path in self._places:
            del self._places[path]
        else:
            return
        self._places = dict(sorted(self._places.items(), key=lambda kv: kv[1].get("when", 0))[-200:])
        try:
            import huginn_store
            huginn_store.write_json(self._places_file, self._places, mode=None)
        except OSError:
            pass
