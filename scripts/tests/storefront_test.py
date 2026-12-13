#!/usr/bin/env python3
"""The App Store's front (apps/huginn_storefront.py) and its data: kits that start from Huginn's own apps, the App of
the Week's list, Flathub's shelves kept for a day, sizes. Flathub stands in as a table of answers; nothing here
touches the network. Usage: storefront_test.py <kit root>"""
import datetime as dt, json, os, re, sys, tempfile
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
home = Path(tempfile.mkdtemp(prefix="storefront-"))
os.environ.update(HOME=str(home), XDG_CACHE_HOME=str(home / "cache"))
sys.path[:0] = [str(KIT / "apps")]
import huginn_storefront as sf

passed = failed = 0
def ok(what, cond, extra=""):
    global passed, failed
    if cond: passed += 1
    else:
        failed += 1
        print("FAIL", what, extra)

# ------------------------------------------------------------------------------- the data as shipped
kits = sf.kits()
own_keys = set(re.findall(r'"([a-z]+)": \("', (KIT / "apps/huginn_app.py").read_text(encoding="utf-8").split("APPS = {", 1)[1].split("}\n", 1)[0]))
ok("four kits ship, each with a name and a line", [k["id"] for k in kits] == ["game", "music", "video", "design"] and all(k["name"] and k["line"] for k in kits), [k["id"] for k in kits])
ok("…every kit starts from Huginn's own apps, all real ones", all(k["own"] and set(k["own"]) <= own_keys for k in kits), [k["own"] for k in kits])
ok("…and each of those has its icon", all(sf.own_icon(o) for k in kits for o in k["own"]), [o for k in kits for o in k["own"] if not sf.own_icon(o)])
ok("…what a kit adds is named by its Flathub id", all(re.fullmatch(r"[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+){2,}", a) for k in kits for a in k["add"] + [o["id"] for o in k["optional"]]))
music = next(k for k in kits if k["id"] == "music")
ok("…the music kit: Tempo, Audacity, MuseScore if you write scores (Voice Recorder is for memos, not production)", music["own"] == ["tempo"] and music["add"] == ["org.audacityteam.Audacity"]
   and music["optional"] == [{"id": "org.musescore.MuseScore", "why": "If you write sheet music"}], music)
ok("…nothing a kit adds is something Sunna already has an app for in that kit", all(not (set(k["own"]) & {"recorder", "music", "photos", "camera", "screenshot"}) for k in kits))
picks = sf.picks()
ok("the App of the Week's list: half a year of picks, each with its line, none twice", len(picks) >= 26 and all(p.get("line") for p in picks) and len({p["id"] for p in picks}) == len(picks), len(picks))

# ------------------------------------------------------------------------------- reading kits and picks
bad = home / "kits.json"
bad.write_text(json.dumps({"kits": [{"id": "x", "name": "X", "own": ["code", "Bad Key"], "add": ["not-an-id", "org.a.B"], "optional": [{"id": "nope"}, {"id": "org.c.D", "why": "w"}]},
                                    {"id": "", "name": "no id"}, {"id": "y", "name": "Nothing in it", "own": [], "add": []}, "junk"]}))
got = sf.kits(bad)
ok("a kit file with oddities: only the kits that make sense, only the sound entries", got == [{"id": "x", "tag": "", "name": "X", "line": "", "ink": "", "tint": "", "own": ["code"], "add": ["org.a.B"],
                                                                                              "optional": [{"id": "org.c.D", "why": "w"}]}], got)
ok("an unreadable file is no kits, not a crash", sf.kits(home / "missing.json") == [] and (bad.write_text("{"), sf.kits(bad))[1] == [])

# ------------------------------------------------------------------------------- one a week
monday = dt.date(2026, 11, 30)
ok("the week turns on Mondays", sf.week(monday) == sf.week(monday + dt.timedelta(days=6)) == sf.week(monday - dt.timedelta(days=1)) + 1)
items = ["a", "b", "c"]
ok("one item a week, in order, round again", [sf.of_the_week(items, lambda i: True, monday + dt.timedelta(days=7 * w)) for w in range(4)]
   == [items[(sf.week(monday) + w) % 3] for w in range(4)])
this = sf.of_the_week(items, lambda i: True, monday)
ok("…passing over one that won't do (an app the catalogue hasn't)", sf.of_the_week(items, lambda i: i != this, monday) == items[(items.index(this) + 1) % 3])
ok("…none at all when none will do, or there are none", sf.of_the_week(items, lambda i: False, monday) is None and sf.of_the_week([], lambda i: True, monday) is None)

# ------------------------------------------------------------------------------- sizes
ok("sizes as flatpak says them, in bytes", sf.size_bytes("520 MB") == 520_000_000 and sf.size_bytes("1.1 GB") == 1_100_000_000 and sf.size_bytes("120.5 MiB") == int(120.5 * 1024 ** 2)
   and sf.size_bytes("41 kB") == 41_000 and sf.size_bytes("") == 0 and sf.size_bytes("lots") == 0)
ok("…and back, for the question before a kit", sf.human(1_300_000_000) == "1.3 GB" and sf.human(120_000_000) == "120 MB" and sf.human(0) == "" and sf.human(400_000) == "1 MB")

# ------------------------------------------------------------------------------- Flathub's shelves
answers = {"trending": {"hits": [{"app_id": "org.a.One"}, {"app_id": "org.b.Two"}, {"app_id": "org.a.One"}, {"app_id": "--bad id"}, "junk", {"name": "no id"}]},
           "recently-added": {"hits": [{"app_id": "org.c.Three"}]}}
asked = []
def get(url, timeout=20, cap=0):
    asked.append(url)
    m = re.search(r"/collection/([a-z-]+)\?", url)
    if not m or m.group(1) not in answers:
        raise OSError("not here")
    return json.dumps(answers[m.group(1)]).encode()
ok("an answer's app ids, in order, once each, only the sound ones", sf.shelf_ids(json.dumps(answers["trending"]).encode()) == ["org.a.One", "org.b.Two"] and sf.shelf_ids(b"<html>") == [])
cache = home / "cache/huginn/store-shelves.json"
got = sf.shelves(cache, get, now=1000.0)
ok("the shelves are fetched from Flathub's trending and recently added lists", got["trending"] == ["org.a.One", "org.b.Two"] and got["new"] == ["org.c.Three"]
   and len(asked) == 2 and all(u.startswith("https://flathub.org/api/v2/collection/") for u in asked), (got, asked))
ok("…and kept", json.loads(cache.read_text())["trending"] == ["org.a.One", "org.b.Two"] and sf.cached(cache)["when"] == 1000.0)
asked.clear()
ok("under a day old: kept ones, nothing asked", sf.shelves(cache, get, now=1000.0 + 3600)["new"] == ["org.c.Three"] and asked == [])
answers["trending"] = {"hits": [{"app_id": "org.d.Four"}]}
got = sf.shelves(cache, get, now=1000.0 + 21 * 3600)
ok("a day on: fetched again", got["trending"] == ["org.d.Four"] and len(asked) == 2 and got["when"] == 1000.0 + 21 * 3600)
def offline(url, timeout=20, cap=0):
    raise OSError("no network")
got = sf.shelves(cache, offline, now=1000.0 + 60 * 3600)
ok("offline: the last lists stay, and the old date with them (so it tries again next time)", got["trending"] == ["org.d.Four"] and got["new"] == ["org.c.Three"]
   and sf.cached(cache)["when"] == 1000.0 + 21 * 3600)
ok("nothing fetched, nothing kept: empty shelves, not a crash", sf.shelves(home / "none.json", offline, now=5.0) == {"when": 0, "trending": [], "new": []})
try:
    sf.fetch("https://example.com/api")
    refused = False
except ValueError:
    refused = True
ok("the store asks Flathub alone", refused)

print(f"{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
