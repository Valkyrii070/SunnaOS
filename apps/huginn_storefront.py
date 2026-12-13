"""The App Store's front: what Today and Kits show, none of which needs anyone to write it every week.

    kits        data/store/kits.json: each kit starts from Huginn OS's own apps (already here) and adds only what
                they don't do, from Flathub. Written once; a kit changes only when Huginn's apps grow.
    picks       data/store/picks.json: App of the Week, one a week in order, round and round (26 make half a year).
    shelves     Flathub's own lists of what's trending and what's new (flathub.org/api/v2/collection/…), fetched at
                most once a day and kept in ~/.cache/huginn/store-shelves.json. The one request carries nothing about
                the person; offline, the last lists stay and Today falls back on what the catalogue itself knows
                (apps updated lately, from their release dates).

The Store object in huginn_app.py turns these into what the pages bind to. Everything here takes its files and its
fetcher as arguments, so the tests run it with tables of answers.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "data" / "store"
SHELVES_URL = "https://flathub.org/api/v2/collection/{name}?page=1&per_page={n}"
SHELVES = {"trending": "trending", "new": "recently-added"}        # what Today calls them: Flathub's collection
SHELF_AGE = 20 * 3600                                               # a day, give or take: fetched again after this
OWN_ICONS = ("/usr/share/icons/hicolor/scalable/apps", str(HERE.parent / "config/overlay/usr/share/icons/hicolor/scalable/apps"))


def _read(path: Path, key: str) -> list:
    try:
        got = json.loads(Path(path).read_text(encoding="utf-8")).get(key, [])
        return got if isinstance(got, list) else []
    except (OSError, ValueError, AttributeError):
        return []


def kits(path: Path = None) -> list:
    """The kits, each {id, tag, name, line, ink, tint, own: [keys], add: [ids], optional: [{id, why}]}, those that
    make sense only (a name, and something of Huginn's or something to add)."""
    out = []
    for k in _read(path or DATA / "kits.json", "kits"):
        if not isinstance(k, dict) or not k.get("id") or not k.get("name"):
            continue
        own = [o for o in k.get("own", []) if isinstance(o, str) and re.fullmatch(r"[a-z]+", o)]
        add = [a for a in k.get("add", []) if isinstance(a, str) and "." in a]
        opt = [o for o in k.get("optional", []) if isinstance(o, dict) and "." in str(o.get("id", ""))]
        if own or add:
            out.append({"id": str(k["id"]), "tag": str(k.get("tag", "")), "name": str(k["name"]), "line": str(k.get("line", "")),
                        "ink": str(k.get("ink", "")), "tint": str(k.get("tint", "")), "own": own, "add": add,
                        "optional": [{"id": str(o["id"]), "why": str(o.get("why", ""))} for o in opt]})
    return out


def picks(path: Path = None) -> list:
    return [p for p in _read(path or DATA / "picks.json", "picks") if isinstance(p, dict) and "." in str(p.get("id", ""))]


def week(day: dt.date = None) -> int:
    """A number that goes up by one each Monday (what rotates the kit and the App of the Week)."""
    return ((day or dt.date.today()).toordinal() - 1) // 7         # (day 1 of the calendar was a Monday)


def of_the_week(items: list, have, day: dt.date = None):
    """This week's item from a list, passing over any `have` says no to; None when none will do."""
    if not items:
        return None
    start = week(day) % len(items)
    for i in range(len(items)):
        item = items[(start + i) % len(items)]
        if have(item):
            return item
    return None


def own_icon(key: str) -> str:
    """The file of one of Huginn's own apps' icons, as a URL, or ""."""
    for folder in OWN_ICONS:
        p = Path(folder) / f"huginn-{key}.svg"
        if p.is_file():
            return p.as_uri()
    return ""


# ------------------------------------------------------------------------------------------------ sizes
UNITS = {"B": 1, "KB": 1000, "KIB": 1024, "MB": 1000 ** 2, "MIB": 1024 ** 2, "GB": 1000 ** 3, "GIB": 1024 ** 3, "K": 1000, "M": 1000 ** 2, "G": 1000 ** 3}


def size_bytes(text: str) -> int:
    """'520 MB', '1.1 GB', '120.5 MiB', '41 kB' (as flatpak says them) in bytes; 0 when it can't be read."""
    m = re.fullmatch(r"\s*([\d.,]+)\s*([A-Za-z]+)\s*", (text or "").replace(" ", " "))
    if not m:
        return 0
    try:
        return int(float(m.group(1).replace(",", ".")) * UNITS.get(m.group(2).upper(), 0))
    except ValueError:
        return 0


def human(n: int) -> str:
    if n <= 0:
        return ""
    if n >= 1000 ** 3:
        return f"{n / 1000 ** 3:.1f} GB"
    return f"{max(1, round(n / 1000 ** 2))} MB"


# ------------------------------------------------------------------------------------------------ Flathub's shelves
def fetch(url: str, timeout: float = 20, cap: int = 4 << 20) -> bytes:
    if not url.startswith("https://flathub.org/"):
        raise ValueError("only Flathub's own address")
    req = urllib.request.Request(url, headers={"User-Agent": "Huginn-App-Store", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as reply:   # noqa: S310 (https, Flathub only: checked above)
        data = reply.read(cap + 1)
    if len(data) > cap:
        raise ValueError("too large")
    return data


def shelf_ids(data: bytes) -> list:
    """The app ids in one of Flathub's collection answers ({"hits": [{"app_id": …}, …]}), in its order."""
    try:
        hits = json.loads(data).get("hits", [])
    except (ValueError, AttributeError):
        return []
    out = []
    for h in hits if isinstance(hits, list) else []:
        a = h.get("app_id") if isinstance(h, dict) else None
        if isinstance(a, str) and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{2,200}", a) and a not in out:
            out.append(a)
    return out


def cache_file() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "huginn" / "store-shelves.json"


def cached(path: Path = None) -> dict:
    """{when, trending: [ids], new: [ids]} as last fetched, or {}."""
    try:
        got = json.loads((path or cache_file()).read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def shelves(path: Path = None, get=fetch, now: float = None, n: int = 24) -> dict:
    """Flathub's trending and new lists: the kept ones while they're under a day old, else fetched again (and kept).
    A list that can't be fetched keeps its last one."""
    path, now = path or cache_file(), time.time() if now is None else now
    have = cached(path)
    if have and now - float(have.get("when", 0)) < SHELF_AGE:
        return have
    out, fetched = {"when": have.get("when", 0)}, False
    for key, name in SHELVES.items():
        try:
            ids = shelf_ids(get(SHELVES_URL.format(name=name, n=n)))
        except (OSError, ValueError, urllib.error.URLError):
            ids = []
        if ids:
            out[key], fetched = ids, True
        else:
            out[key] = list(have.get(key, []))
    if fetched:
        out["when"] = now
        try:
            import huginn_store
            huginn_store.write_json(path, out, mode=None)
        except OSError:
            pass
    return out
