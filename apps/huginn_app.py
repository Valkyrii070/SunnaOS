#!/usr/bin/env python3
"""Huginn OS apps: one host, twenty apps that share the shell's theme, settings and component kit.

  huginn_app.py <app> [file or folder to open]
  apps: files calendar mail settings monitor store video music notes photos documents calculator clock terminal
        screenshot archives welcome writer sheets slides
  options:  --dark | --light   --realm NAME   --demo (sample content)   --shot out.png (render and exit)

Each app is a QML file in qml/ plus a small backend class here.
"""
import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import time
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
for shell_dir in (HERE.parent / "shell", Path("/usr/share/huginn-shell")):
    if (shell_dir / "huginn_shell.py").is_file():
        sys.path.insert(0, str(shell_dir))
        break

from PySide6.QtCore import Property, QObject, QStandardPaths, QTimer, QUrl, Signal, Slot  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402
from PySide6.QtQuick import QQuickWindow  # noqa: E402,F401

from huginn_shell import make_theme  # noqa: E402
# (moved to a file of its own; every name is still huginn_app.X too, for the tests and whoever asks here)
from huginn_app_core import (AUDIO, DATA_HOME, DOCS, DOUBLE_ENDINGS, IMAGES, VIDEO, _rm, _uid, file_kind,  # noqa: E402,F401 — some only pass through
                             free_name, human_size, mount_of, move_to_trash, natural, said_place, send_by_mail,
                             split_name, trash_bins, trash_home, trash_items, without_place)
from huginn_app_calendar import Calendar  # noqa: E402 — and still huginn_app.Calendar for the tests
from huginn_app_thumbs import EditView, FileThumb, OFFICE_THUMBS, RoundThumb  # noqa: E402,F401 — all still huginn_app.X for whoever asks here
from huginn_app_documents import CodeStyler, Documents, LANGUAGES, TEXT_LIMIT, TEXT_SUFFIXES  # noqa: E402,F401 — all still huginn_app.X for whoever asks here
from huginn_app_files import (Files, FIND_LIMIT, KIND_NAMES, LIVE_MOUNTS, MAX_TABS, NET_SCHEMES, READ_INSIDE,  # noqa: E402,F401 — all still huginn_app.X for whoever asks here
                              THUMBED, TRASH)
from huginn_app_notes import NOTE_MARK, Notes, NoteStyler  # noqa: E402,F401 — all still huginn_app.X for whoever asks here
from huginn_app_photos import Photos  # noqa: E402
from huginn_app_terminal import CTRL_PUNCT, hup_session, plain_title, Shell, ShellRows, Terminal  # noqa: E402,F401 — all still huginn_app.X for whoever asks here
from huginn_app_screenshot import Capture  # noqa: E402
from huginn_app_archives import ARCHIVE_SUFFIXES, Archives, bsdtar_list, UNPACK_MOST_FILES  # noqa: E402,F401 — all still huginn_app.X for whoever asks here
from huginn_app_media import clock_words, Library, media_tags, read_subtitles  # noqa: E402,F401 — all still huginn_app.X for whoever asks here
from huginn_app_calculator import Calculator  # noqa: E402
from huginn_app_clock import Clock  # noqa: E402


# --------------------------------------------------------------------------------------------- Monitor
# System Monitor: huginn_monitor.py (apps grouped as you think of them, each resource in full, sampled off the window's thread)


# ----------------------------------------------------------------------------------------------- Store
CATEGORY_MAP = {"Network": "Internet", "Office": "Work", "Graphics": "Create", "Game": "Games", "AudioVideo": "Media",
                "Audio": "Media", "Video": "Media", "Development": "Develop", "Education": "Learn", "Science": "Learn",
                "Utility": "Utilities", "System": "Utilities"}
CATEGORIES = [("Today", "sparkle"), ("Create", "palette"), ("Games", "gamepad"), ("Work", "doc"), ("Develop", "code"), ("Media", "music"),
              ("Internet", "globe"), ("Learn", "book"), ("Utilities", "gear")]
SAMPLE_APPS = [
    ("org.libreoffice.LibreOffice", "LibreOffice", "Documents, spreadsheets and slides", "Work", "The Document Foundation", True, True, "1.3 GB"),
    ("org.gimp.GIMP", "GIMP", "Edit photos and paint", "Create", "The GIMP team", True, False, "410 MB"),
    ("org.inkscape.Inkscape", "Inkscape", "Draw logos, icons and diagrams", "Create", "Inkscape Project", True, True, "350 MB"),
    ("org.kde.krita", "Krita", "Digital painting, from sketch to finish", "Create", "KDE", True, True, "520 MB"),
    ("org.blender.Blender", "Blender", "3D modelling, animation and video editing", "Create", "Blender Foundation", True, False, "1.1 GB"),
    ("org.videolan.VLC", "VLC", "Plays almost any video or audio file", "Media", "VideoLAN", True, False, "190 MB"),
    ("org.audacityteam.Audacity", "Audacity", "Record and edit sound", "Media", "Audacity Team", True, False, "120 MB"),
    ("org.signal.Signal", "Signal", "Private messages and calls", "Internet", "Signal Foundation", False, True, "480 MB"),
    ("org.mozilla.Thunderbird", "Thunderbird", "Email, calendar and contacts", "Internet", "Mozilla", True, False, "260 MB"),
    ("org.kde.kdenlive", "Kdenlive", "Edit video on a timeline", "Media", "KDE", True, False, "600 MB"),
    ("com.vscodium.codium", "VSCodium", "A code editor without the tracking", "Develop", "VSCodium", False, False, "390 MB"),
    ("net.ankiweb.Anki", "Anki", "Remember anything with flashcards", "Learn", "Ankitects", True, False, "310 MB"),
    ("org.godotengine.Godot", "Godot Engine", "Make 2D and 3D games", "Develop", "Godot Engine", True, False, "160 MB"),
    ("org.mapeditor.Tiled", "Tiled", "Draw 2D maps and levels from tiles", "Develop", "Tiled developers", False, False, "60 MB"),
    ("org.musescore.MuseScore", "MuseScore", "Write and play sheet music", "Media", "MuseScore", True, False, "250 MB"),
    ("com.obsproject.Studio", "OBS Studio", "Record your screen and stream live", "Media", "OBS Project", True, False, "330 MB"),
    ("net.scribus.Scribus", "Scribus", "Lay out pages for print", "Work", "Scribus team", False, False, "140 MB"),
    ("io.lmms.LMMS", "LMMS", "Make beats and melodies", "Media", "LMMS developers", False, False, "180 MB"),
    ("net.supertuxkart.SuperTuxKart", "SuperTuxKart", "Kart racing with friends", "Games", "SuperTuxKart team", True, False, "720 MB"),
    ("org.darktable.Darktable", "Darktable", "Develop raw photos", "Create", "darktable team", True, False, "200 MB"),
]
SAMPLE_SHELVES = {"trending": ["com.obsproject.Studio", "org.godotengine.Godot", "org.kde.krita", "net.supertuxkart.SuperTuxKart", "org.blender.Blender", "org.darktable.Darktable"],
                  "new": ["io.lmms.LMMS", "net.scribus.Scribus", "org.musescore.MuseScore", "net.ankiweb.Anki", "org.signal.Signal", "com.vscodium.codium"]}


SAMPLE_DEBS = {"org.kde.krita": "krita", "org.videolan.VLC": "vlc", "org.inkscape.Inkscape": "inkscape", "org.kde.kdenlive": "kdenlive",
               "org.gimp.GIMP": "gimp", "org.audacityteam.Audacity": "audacity"}
SAMPLE_QT = {"org.kde.krita", "org.kde.kdenlive", "org.videolan.VLC"}


class Store(QObject):
    """App Store: finds, installs, opens and removes apps. Apps come from Flathub through the `flatpak` tool;
    the catalogue is read from Flatpak's own app list on this computer, so browsing needs no network.

    Where Ubuntu has the same app (its AppStream catalogue: huginn_debapps.py), it can come from there instead: then
    it runs on the system's own libraries, so a Qt app wears Huginn's look and puts its menus in the top bar (a
    Flathub app has its own Qt, in its sandbox). Each app says which it would take ("prefer": Ubuntu's for apps on
    KDE's runtime, Qt apps, else Flathub's) and the app's page lets the person choose."""
    changed = Signal()
    failed = Signal(str)
    _loaded = Signal(dict)
    _debInfo = Signal(str, dict)
    _shelvesIn = Signal(dict)

    def __init__(self, demo: bool):
        super().__init__()
        self._demo, self._flatpak = demo, shutil.which("flatpak")
        self._apps, self._category, self._query, self._current = {}, "Today", "", ""
        self._queue = []
        self._busy, self._progress, self._ready = "", "", False
        self._process, self._live, self._verb = None, None, ""
        self._loaded.connect(self._adopt)
        self._debInfo.connect(self._deb_info)
        self._shelvesIn.connect(self._take_shelves)
        import huginn_storefront as front
        self._front = front
        self._kits, self._picks = front.kits(), front.picks()
        self._shelves = dict(SAMPLE_SHELVES) if demo else front.cached()
        self._web = self._sample_web() if demo else self._scan_web()
        if demo:
            self._adopt({i: {"id": i, "name": n, "summary": s, "category": c, "developer": d, "verified": v, "installed": inst,
                             "size": size, "version": "", "license": "", "icon": "", "web": False, "open": True, "released": "",
                             "shots": [{"url": "", "caption": c} for c in ("Main window", "Working on a project", "Preferences")],
                             "description": s + ". This is sample text shown while previewing the store without a catalogue.",
                             **self._sources(i, SAMPLE_DEBS.get(i, ""), f"{i}.desktop", i in SAMPLE_QT, inst, False),
                             "debVersion": "sample" if i in SAMPLE_DEBS else ""}
                         for i, n, s, c, d, v, inst, size in SAMPLE_APPS})
        elif self._flatpak:
            import threading
            threading.Thread(target=self._read_catalogue, daemon=True).start()
            threading.Thread(target=lambda: self._shelvesIn.emit(self._front.shelves()), daemon=True).start()
        else:
            self._ready = True

    def _take_shelves(self, got: dict) -> None:
        self._shelves = got or self._shelves
        self.changed.emit()

    # -- web apps installed from Huginn ----------------------------------------------------------------
    WEB_KEY = "X-Huginn-WebApp"      # Huginn's "Install as app" writes a .desktop file carrying this key

    @staticmethod
    def _web_dir() -> Path:
        return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "applications"

    @staticmethod
    def _web_entry(app_id: str, name: str, url: str, command: str) -> dict:
        return {"id": app_id, "name": name, "summary": url or "Web app", "category": "Web apps", "developer": "Installed from Huginn",
                "verified": False, "installed": True, "web": True, "size": "", "version": "", "license": "", "icon": "", "open": False, "released": "", "shots": [],
                "exec": command, "description": "A website you installed as an app from Huginn. Removing it takes it out of the launcher and dock; "
                                                "the website itself and your account there are not affected."}

    def _sample_web(self) -> dict:
        rows = [("Calendar", "calendar.example"), ("News", "news.example")]
        return {f"web:{n}": self._web_entry(f"web:{n}", n, u, "") for n, u in rows}

    def _scan_web(self) -> dict:
        import configparser
        found = {}
        folder = self._web_dir()
        for path in sorted(folder.glob("*.desktop")) if folder.is_dir() else []:
            parser = configparser.ConfigParser(interpolation=None, strict=False)
            try:
                parser.read(path, encoding="utf-8")
                entry = parser["Desktop Entry"]
            except (configparser.Error, KeyError, UnicodeDecodeError):
                continue
            if entry.get(self.WEB_KEY, "false").lower() == "true":
                app_id = f"web:{path}"
                found[app_id] = self._web_entry(app_id, entry.get("Name", path.stem), entry.get("X-Huginn-Url", ""), entry.get("Exec", ""))
        return found

    def _everything(self) -> dict:
        return {**self._apps, **self._web}

    # -- where an app comes from: Flathub, or Ubuntu's own package -----------------------------------
    @staticmethod
    def _sources(app_id: str, deb: str, desktop: str, qt: bool, flat_installed: bool, deb_installed: bool) -> dict:
        """The fields that say where an app can come from and where it came from."""
        return {"deb": deb, "debDesktop": desktop if deb else "", "qt": qt, "prefer": "deb" if deb and qt else "flathub",
                "flatInstalled": flat_installed, "debInstalled": bool(deb) and deb_installed,
                "installed": flat_installed or (bool(deb) and deb_installed),
                "from": "deb" if deb and deb_installed else ("flathub" if flat_installed else "")}

    def _with_debs(self, apps: dict, flat_installed: set, other_ids: dict) -> dict:
        """Each app, told whether Ubuntu has it too (and whether that's installed)."""
        import huginn_debapps
        cat, have = huginn_debapps.catalogue(), huginn_debapps.installed()
        for app_id, a in apps.items():
            found = huginn_debapps.match(cat, [app_id] + other_ids.get(app_id, []))
            a.update(self._sources(app_id, found["package"] if found else "", found["desktop"] if found else "", a.get("qt", False),
                                   app_id in flat_installed, bool(found) and found["package"] in have))
        return apps

    # -- catalogue ---------------------------------------------------------------------------------
    def _installed_ids(self) -> set:
        try:
            out = subprocess.run([self._flatpak, "list", "--app", "--columns=application"], capture_output=True, text=True, timeout=30).stdout
            return {line.strip() for line in out.splitlines() if "." in line}
        except (OSError, subprocess.SubprocessError):
            return set()

    def ensure_flathub(self) -> None:
        """Flathub is added while the image is built; if that build had no network, the store adds it for this person
        (no administrator needed) and fetches its catalogue, the first time it's opened online."""
        try:
            remotes = subprocess.run([self._flatpak, "remotes", "--columns=name"], capture_output=True, text=True, timeout=20).stdout.split()
            if "flathub" in remotes:
                # Flathub is known but its list of apps was never fetched (the image was built without the network):
                # fetch it now. Without this the store said "No catalogue yet" for good.
                if not self._catalogue_files():
                    for scope in ((), ("--user",)):
                        subprocess.run([self._flatpak, "update", *scope, "--appstream", "-y", "flathub"], capture_output=True, timeout=600)
                        if self._catalogue_files():
                            break
                return
            if subprocess.run([self._flatpak, "remote-add", "--user", "--if-not-exists", "flathub", "https://dl.flathub.org/repo/flathub.flatpakrepo"],
                              capture_output=True, timeout=60).returncode == 0:
                subprocess.run([self._flatpak, "update", "--user", "--appstream", "-y", "flathub"], capture_output=True, timeout=600)
        except (OSError, subprocess.SubprocessError):
            pass

    @staticmethod
    def _catalogue_files() -> list:
        roots = [Path("/var/lib/flatpak"), Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "flatpak"]
        return [f for f in (r / "appstream" / "flathub" / os.uname().machine / "active" / "appstream.xml.gz" for r in roots) if f.is_file()]

    @Slot()
    def tryAgain(self) -> None:
        """No catalogue (the computer was offline the first time): look for it again."""
        if self._demo or not self._flatpak or not self._ready:
            return
        import threading
        self._ready = False
        self.changed.emit()
        threading.Thread(target=self._read_catalogue, daemon=True).start()

    def _read_catalogue(self) -> None:
        """Parse Flathub's AppStream file that flatpak keeps on disk. Runs off the main thread."""
        import gzip
        import xml.etree.ElementTree as ET
        self.ensure_flathub()
        apps, installed = {}, self._installed_ids()
        roots = [Path("/var/lib/flatpak"), Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "flatpak"]
        for root in roots:
            base = root / "appstream" / "flathub" / os.uname().machine / "active"
            source = base / "appstream.xml.gz"
            if not source.is_file():
                continue
            try:
                with gzip.open(source, "rb") as handle:
                    for _, node in ET.iterparse(handle):
                        if node.tag != "component":
                            continue
                        if node.get("type") in ("desktop-application", "desktop"):
                            bundle = node.findtext("bundle") or ""
                            app_id = bundle.split("/")[1] if bundle.count("/") >= 3 else (node.findtext("id") or "")
                            name = next((n.text for n in node.findall("name") if len(n.attrib) == 0), None)
                            if app_id and name and app_id not in apps:
                                cats = [c.text for c in node.findall("categories/category")]
                                desc = node.find("description")
                                icon = next((i.text for i in node.findall("icon") if i.get("type") == "cached" and i.get("width") == "128"), "")
                                icon_file = base / "icons" / "128x128" / icon if icon else None
                                verified = any(v.get("key") == "flathub::verification::verified" and v.text == "true" for v in node.findall("custom/value"))
                                release = node.find("releases/release")
                                shots = []
                                for shot in node.findall("screenshots/screenshot"):
                                    images = shot.findall("image")
                                    source = next((i.text for i in images if i.get("type") == "source"), None) or (images[0].text if images else None)
                                    if source and source.startswith("https://"):
                                        caption = next((c.text or "" for c in shot.findall("caption") if len(c.attrib) == 0), "")
                                        shots.append({"url": source, "caption": caption})
                                released, released_at = "", 0
                                if release is not None and (release.get("timestamp") or "").isdigit():
                                    released_at = int(release.get("timestamp"))
                                    released = dt.datetime.fromtimestamp(released_at).strftime("%b %Y")
                                licence = node.findtext("project_license") or ""
                                runtime = next((b.get("runtime") or "" for b in node.findall("bundle")), "")
                                also = [i.text for i in node.findall("provides/id") if i.text] + \
                                       [lch.text for lch in node.findall("launchable") if lch.get("type") == "desktop-id" and lch.text]
                                apps[app_id] = {
                                    "qt": runtime.startswith("org.kde.Platform"), "_ids": also,
                                    "id": app_id, "name": name,
                                    "summary": next((n.text or "" for n in node.findall("summary") if len(n.attrib) == 0), ""),
                                    "description": " ".join("".join(p.itertext()).strip() for p in desc.iter("p"))[:1200] if desc is not None else "",
                                    "category": next((CATEGORY_MAP[c] for c in cats if c in CATEGORY_MAP), "Utilities"),
                                    "developer": node.findtext("developer/name") or node.findtext("developer_name") or "",
                                    "verified": verified, "installed": app_id in installed, "size": "", "web": False,
                                    "version": release.get("version", "") if release is not None else "",
                                    "license": licence, "open": bool(licence) and "proprietary" not in licence.lower(),
                                    "shots": shots[:8], "released": released, "releasedAt": released_at,
                                    "icon": QUrl.fromLocalFile(str(icon_file)).toString() if icon_file and icon_file.is_file() else ""}
                        node.clear()
            except (OSError, ET.ParseError, EOFError) as err:
                print(f"Could not read the app catalogue: {err}", file=sys.stderr)
        # Download sizes come from flatpak's own summary of the remote (already on disk; no network).
        try:
            out = subprocess.run([self._flatpak, "remote-ls", "--app", "--cached", "--columns=application,download-size", "flathub"],
                                 capture_output=True, text=True, timeout=60).stdout
            for line in out.splitlines():
                app_id, _, size = line.partition("\t")
                if app_id in apps and size.strip():
                    apps[app_id]["size"] = size.strip().replace("\u00a0", " ")
        except (OSError, subprocess.SubprocessError):
            pass
        other_ids = {k: a.pop("_ids", []) for k, a in apps.items()}
        try:
            apps = self._with_debs(apps, installed, other_ids)
        except Exception as err:                                 # noqa: BLE001  (Ubuntu's side is a bonus; Flathub's list stands)
            print(f"Could not read Ubuntu's app catalogue: {err}", file=sys.stderr)
        self._loaded.emit(apps)
        # Ubuntu's catalogue comes with its package lists: fetch them when they're missing or old (PackageKit lets the
        # person at the computer do that without a password), then say again which apps Ubuntu has
        import huginn_debapps
        if huginn_debapps.lists_age() > 2 * 86400 and huginn_debapps.refresh():
            try:
                self._loaded.emit(self._with_debs({k: dict(v) for k, v in apps.items()}, installed, other_ids))
            except Exception as err:                             # noqa: BLE001
                print(f"Could not read Ubuntu's app catalogue: {err}", file=sys.stderr)

    def _adopt(self, apps: dict) -> None:
        self._apps, self._ready = apps, True
        self.changed.emit()

    def set_live(self, live) -> None:
        """The dock's live island shows what's installing (and how many wait); its button brings the store forward."""
        self._live = live

    def _live_say(self) -> None:
        if self._live is None:
            return
        if not self._busy:
            self._live.end("install")
            return
        name = (self._apps.get(self._busy) or {}).get("name", self._busy)
        found = re.findall(r"(\d{1,3}(?:\.\d+)?)\s*%", self._progress or "")
        waiting = len(self._queue)
        self._live.report("install", {"kind": "progress", "title": f"{'Installing' if self._verb == 'install' else 'Removing'} {name}",
                                      "sub": "App Store" + (f" · {waiting} more waiting" if waiting else ""), "glyph": "download",
                                      "progress": min(100.0, float(found[-1])) / 100 if found else -1,
                                      "actions": [{"id": "open", "label": "App Store", "glyph": "bag"}]})

    # -- what the pages show -----------------------------------------------------------------------
    available = Property(bool, lambda self: bool(self._flatpak) or self._demo or bool(self._web), notify=changed)
    catalogue = Property(bool, lambda self: bool(self._flatpak) or self._demo, constant=True)
    ready = Property(bool, lambda self: self._ready, notify=changed)
    category = Property(str, lambda self: self._category, notify=changed)
    busy = Property(str, lambda self: self._busy, notify=changed)
    queued = Property("QVariantList", lambda self: [q[0] for q in self._queue], notify=changed)   # waiting their turn

    @Slot(str)
    def unqueue(self, app_id: str) -> None:
        self._queue = [q for q in self._queue if q[0] != app_id]
        self.changed.emit()
        self._live_say()
    progress = Property(str, lambda self: self._progress, notify=changed)
    count = Property(int, lambda self: len(self._apps), notify=changed)
    categories = Property("QVariantList", lambda self: [{"name": n, "icon": i} for n, i in CATEGORIES], constant=True)
    current = Property("QVariantMap", lambda self: self._everything().get(self._current, {}), notify=changed)

    @Property("QVariantList", notify=changed)
    def apps(self):
        q = self._query.lower()
        if q:
            rows = [a for a in self._everything().values() if q in a["name"].lower() or q in a["summary"].lower()]
        elif self._category == "Installed":
            rows = [a for a in self._everything().values() if a["installed"]]
        else:
            rows = [a for a in self._apps.values() if self._category in ("Today", "Discover") or a["category"] == self._category]
        # Verified apps first, then by name; cap the page so a 3,000-app catalogue stays quick.
        return sorted(rows, key=lambda a: (not a["verified"], a.get("web", False), a["name"].lower()))[:120]

    @Property("QVariantMap", notify=changed)
    def featured(self):
        """One app for the top of Discover: a verified app with pictures, changing each day."""
        pool = sorted((a for a in self._apps.values() if a["verified"] and a.get("shots")), key=lambda a: a["id"])
        return pool[dt.date.today().toordinal() % len(pool)] if pool else {}

    @Property("QVariantList", notify=changed)
    def fresh(self):
        """Recently updated verified apps, for a second shelf on Discover: newest release first (it was reverse
        alphabetical)."""
        rows = [a for a in self._apps.values() if a["verified"]]
        return sorted(rows, key=lambda a: (-(a.get("releasedAt") or 0), a["name"].lower()))[:6]

    # -- Today and Kits (huginn_storefront.py): nothing here needs anyone to write it each week ---------------
    def _listed(self, ids, cap: int = 12) -> list:
        return [self._apps[i] for i in ids if i in self._apps][:cap]

    @Property("QVariantList", notify=changed)
    def trending(self):
        """Flathub's trending apps (fetched once a day), those this catalogue has."""
        return self._listed(self._shelves.get("trending", []))

    @Property("QVariantList", notify=changed)
    def newest(self):
        """New on Flathub."""
        return self._listed(self._shelves.get("new", []))

    @Property("QVariantList", notify=changed)
    def recent(self):
        """Verified apps with the newest releases, from the catalogue's own dates (no network)."""
        rows = [a for a in self._apps.values() if a.get("verified") and a.get("releasedAt")]
        return sorted(rows, key=lambda a: -a["releasedAt"])[:12] if rows else [a for a in self._apps.values() if a.get("verified")][:12]

    @Property("QVariantMap", notify=changed)
    def pick(self):
        """App of the Week: the week's from data/store/picks.json, passing over any the catalogue hasn't."""
        p = self._front.of_the_week(self._picks, lambda p: p["id"] in self._apps)
        return dict(self._apps[p["id"]], line=str(p.get("line", ""))) if p else {}

    def _kit(self, k: dict) -> dict:
        short = {"godot": "Godot", "gamemode": "Game Mode", "privacy": "Privacy"}     # (under a small icon: the name people say)
        out = set(self._left_keys())
        own = [{"key": o, "name": short.get(o) or APPS.get(o, (o.title(),))[0], "icon": self._front.own_icon(o),
                "out": o in out or (o == "gamemode" and "games" in out)} for o in k["own"]]
        apps = [dict(self._apps[i], optional=False, why="", available=True) for i in k["add"] if i in self._apps]
        apps += [dict(self._apps[o["id"]], optional=True, why=o["why"], available=True) for o in k["optional"] if o["id"] in self._apps]
        counted = [a for a in apps if not a["optional"] or a["installed"]]          # (an extra left out doesn't make the kit unfinished)
        here = sum(1 for o in own if not o["out"]) + sum(1 for a in counted if a["installed"])
        missing = [a["id"] for a in apps if not a["installed"] and not a["optional"]]
        whole = len(own) + len(counted)
        return {**{key: k[key] for key in ("id", "tag", "name", "line", "ink", "tint")}, "own": own, "apps": apps, "missing": missing,
                "status": "All here" if here == whole else f"{own[0]['name']} is already here" if here == 1 and own and not own[0]["out"] else f"{here} of {whole} already here"}

    # -- Huginn's own apps left out when it was installed (huginn_included): Your apps adds them back -----------
    def _left_keys(self) -> list:
        if self._demo:
            return list(getattr(self, "_demo_left", []))
        import huginn_included
        return huginn_included.left_out()

    @Property("QVariantList", notify=changed)
    def leftOut(self):
        """[{key, name, busy}]: the included apps left out on this computer."""
        import huginn_included
        busy = getattr(self, "_own_busy", "")
        return [{"key": k, "name": huginn_included.APPS[k][0], "busy": k == busy} for k in self._left_keys()]

    @Slot(str)
    def addBack(self, key: str) -> None:
        """Bring one back: its packages and launcher, as root (huginn-system-settings include, which asks for the
        administrator's password). One at a time."""
        import huginn_included
        if key not in self._left_keys() or key not in huginn_included.APPS or getattr(self, "_own_busy", ""):
            return
        name = huginn_included.APPS[key][0]
        if self._demo:
            self._demo_left = [k for k in self._demo_left if k != key]
            self.changed.emit()
            return
        from PySide6.QtCore import QProcess
        self._own_busy = key
        self.changed.emit()
        proc = QProcess(self)
        proc.setProcessChannelMode(QProcess.MergedChannels)

        def done(code, _status):
            said = bytes(proc.readAll()).decode(errors="replace").strip().splitlines()
            self._own_busy = ""
            if code in (126, 127):
                self.failed.emit(f"The password prompt was closed, so {name} wasn't added back.")
            elif code != 0:
                self.failed.emit(f"{name} couldn't be added back. " + (said[-1][:200] if said else ""))
            self.changed.emit()
            proc.deleteLater()
        proc.finished.connect(done)
        proc.start("pkexec", ["/usr/libexec/huginn-system-settings", "include", key])

    @Property("QVariantList", notify=changed)
    def kits(self):
        """The kits: Huginn's own apps for a kind of work, and what they add (those in the catalogue)."""
        return [self._kit(k) for k in self._kits]

    @Property("QVariantMap", notify=changed)
    def kitOfWeek(self):
        k = self._front.of_the_week(self._kits, lambda k: True)
        return self._kit(k) if k else {}

    @Slot("QVariantList", result=str)
    def kitSize(self, ids) -> str:
        """What getting these apps downloads, as flatpak says it ("" when it doesn't know)."""
        return self._front.human(sum(self._front.size_bytes((self._apps.get(str(i)) or {}).get("size", "")) for i in ids or []))

    @Slot("QVariantList")
    def installKit(self, ids) -> None:
        """Get each of a kit's apps that isn't here, one after the other (from where each would come by itself)."""
        for i in [str(i) for i in ids or []]:
            if i in self._apps and not self._apps[i]["installed"]:
                self.install(i)

    @Slot(str)
    def openOwn(self, key: str) -> None:
        """Start one of Huginn OS's own apps (a kit's)."""
        if self._demo or not re.fullmatch(r"[a-z]+", key or "") or key not in APPS:
            return
        path = Path(f"/usr/share/applications/huginn-{key}.desktop")
        if path.is_file() and shutil.which("gio"):
            subprocess.Popen(["gio", "launch", str(path)], start_new_session=True)
        else:
            subprocess.Popen([sys.executable, str(HERE / "huginn_app.py"), key], start_new_session=True)

    @Property(int, notify=changed)
    def installedCount(self):
        return sum(1 for a in self._everything().values() if a["installed"])

    @Slot(str)
    def setCategory(self, name: str) -> None:
        self._category, self._current = name, ""
        self.changed.emit()

    @Slot(str)
    def setQuery(self, text: str) -> None:
        self._query, self._current = text.strip(), ""
        self.changed.emit()

    @Slot(str, result="QVariantMap")
    def info(self, app_id: str):
        """One app's entry from the catalogue (its name and icon), or {} if the catalogue doesn't know it."""
        return self._everything().get(app_id, {})

    @Slot(str)
    def show(self, app_id: str) -> None:
        self._current = app_id
        self.changed.emit()
        a = self._apps.get(app_id) or {}
        if a.get("deb") and "debVersion" not in a and not self._demo:
            import threading

            def work(pkg=a["deb"]):                             # (apt-cache takes a moment: off the window's thread)
                import huginn_debapps
                self._debInfo.emit(app_id, huginn_debapps.details(pkg))
            threading.Thread(target=work, daemon=True).start()

    def _deb_info(self, app_id: str, info: dict) -> None:
        if app_id in self._apps:
            self._apps[app_id]["debVersion"] = info.get("version", "")
            self._apps[app_id]["debSize"] = info.get("size", "")
            self.changed.emit()

    # -- actions -----------------------------------------------------------------------------------
    def _run(self, app_id: str, verb: str, argv: list, source: str = "flathub") -> None:
        """Install or remove one app, from Flathub (flatpak) or as Ubuntu's package (PackageKit or apt): one at a
        time, the rest waiting their turn. `argv` is the whole command."""
        if app_id not in self._apps or not argv:            # not in the catalogue (an old page after the list was read again):
            return                                          # nothing is handed to flatpak or apt that the store didn't list itself
        if self._busy:                                      # one at a time: the rest wait their turn, in order
            if app_id != self._busy and all(q[0] != app_id for q in self._queue):
                self._queue.append((app_id, verb, argv, source))
                self.changed.emit()
                self._live_say()
            return
        if self._demo or (source == "flathub" and not self._flatpak):
            self._settle(app_id, verb, source)
            self.changed.emit()
            return
        from PySide6.QtCore import QProcess
        self._busy, self._progress, self._verb = app_id, "Starting…", verb
        self.changed.emit()
        self._live_say()
        proc = QProcess(self)
        proc.setProcessChannelMode(QProcess.MergedChannels)

        def output():
            text = bytes(proc.readAll()).decode(errors="replace").strip().splitlines()
            if text:
                self._progress = text[-1][:90]
                self.changed.emit()
                self._live_say()

        def done(code, _status):
            ok = code == 0
            if ok:
                self._settle(app_id, verb, source)
                if verb == "install" and source == "flathub":
                    self._dress(app_id)
                    self._warm(app_id)
            elif source == "deb" and code in (126, 127) and not shutil.which("pkgcli"):
                self.failed.emit(f"The password prompt was closed, so {self._apps[app_id]['name']} wasn't {'installed' if verb == 'install' else 'removed'}.")
            else:
                self.failed.emit(f"Couldn't {'install' if verb == 'install' else 'remove'} {self._apps[app_id]['name']}. {self._progress}")
            self._busy, self._progress, self._process = "", "", None
            self.changed.emit()
            self._live_say()
            if self._queue:                                     # the next one waiting
                nxt = self._queue.pop(0)
                QTimer.singleShot(0, lambda: self._run(*nxt))

        proc.readyRead.connect(output)
        proc.finished.connect(done)
        self._process = proc
        if source == "deb":                                     # (plain English from apt and PackageKit, whatever the language)
            from PySide6.QtCore import QProcessEnvironment
            env = QProcessEnvironment.systemEnvironment()
            env.insert("LC_ALL", "C.UTF-8")
            proc.setProcessEnvironment(env)
        proc.start(argv[0], argv[1:])

    def _settle(self, app_id: str, verb: str, source: str) -> None:
        """After an install or removal: where the app now is."""
        a = self._apps[app_id]
        key = "debInstalled" if source == "deb" else "flatInstalled"
        a[key] = verb == "install"
        a["installed"] = bool(a.get("debInstalled")) or bool(a.get("flatInstalled"))
        a["from"] = "deb" if a.get("debInstalled") else ("flathub" if a.get("flatInstalled") else "")

    def _warm(self, app_id: str) -> None:
        """An app's first start does work once: Flatpak sets up its sandbox's library list, and fontconfig reads every
        font to make its cache in the app's folder (seconds with many fonts). Done now, quietly at low priority, so
        opening it from the start menu right after is as quick as any other time."""
        from PySide6.QtCore import QProcess
        QProcess.startDetached("nice", ["-n", "15", self._flatpak, "run", "--command=sh", app_id, "-c",
                                        "fc-cache >/dev/null 2>&1; exit 0"])

    def _dress(self, app_id: str) -> None:
        """So an app from the App Store wears Huginn's look too, as far as its sandbox lets it: GTK 3 apps find Huginn's
        own theme in ~/.local/share/themes and Qt/KDE apps take the realm's colours from kdeglobals (both readable
        through the system-wide override; Huginn's own Qt style is built for the system's Qt, not theirs). Here:
        what else an app needs from Flathub, quietly after it."""
        try:
            runtime = subprocess.run([self._flatpak, "info", "--show-runtime", app_id], capture_output=True, text=True, timeout=20).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            return
        name, _, rest = runtime.partition("/")
        branch = rest.rpartition("/")[2]
        wanted = []
        # Steam: the performance overlay (MangoHud) as the Vulkan layer its sandbox can see; Games' profiles turn it
        # on for a game with MANGOHUD=1 in its launch options (the system's mangohud isn't inside Steam's sandbox)
        # And gamescope's, whose WSI layer gives games HDR (and better frame pacing) in Game Mode (huginn-game-session)
        if app_id == "com.valvesoftware.Steam" and name.startswith("org.freedesktop.Platform") and branch:
            wanted.append(f"org.freedesktop.Platform.VulkanLayer.MangoHud//{branch}")
            wanted.append(f"org.freedesktop.Platform.VulkanLayer.gamescope//{branch}")
        if wanted:
            from PySide6.QtCore import QProcess
            QProcess.startDetached(self._flatpak, ["install", "-y", "--noninteractive", "flathub"] + wanted)

    @Slot(str)
    def install(self, app_id: str) -> None:
        """From where the app would come by itself (its "prefer")."""
        self.installFrom(app_id, (self._apps.get(app_id) or {}).get("prefer", "flathub"))

    @Slot(str, str)
    def installFrom(self, app_id: str, source: str) -> None:
        """From Flathub ("flathub") or as Ubuntu's package ("deb", where Ubuntu has it)."""
        a = self._apps.get(app_id)
        if not a:
            return
        if source == "deb" and a.get("deb"):
            import huginn_debapps
            self._run(app_id, "install", huginn_debapps.command("install", a["deb"], refresh=huginn_debapps.lists_age() > 2 * 86400), "deb")
        else:
            self._run(app_id, "install", [self._flatpak or "flatpak", "install", "-y", "--noninteractive", "flathub", app_id])

    @Slot(str)
    def remove(self, app_id: str) -> None:
        if app_id in self._web:
            if not self._demo:
                try:
                    Path(app_id[len("web:"):]).unlink()
                except FileNotFoundError:
                    pass
                except OSError as err:
                    self.failed.emit(f"Couldn't remove {self._web[app_id]['name']}: {err.strerror or err}")
                    return
            del self._web[app_id]
            self._current = ""
            self.changed.emit()
            return
        a = self._apps.get(app_id) or {}
        self.removeFrom(app_id, "deb" if a.get("debInstalled") else "flathub")

    @Slot(str, str)
    def removeFrom(self, app_id: str, source: str) -> None:
        a = self._apps.get(app_id)
        if not a:
            return
        if source == "deb" and a.get("deb"):
            import huginn_debapps
            self._run(app_id, "remove", huginn_debapps.command("remove", a["deb"]), "deb")
        else:
            self._run(app_id, "remove", [self._flatpak or "flatpak", "uninstall", "-y", "--noninteractive", app_id])

    @Slot(str)
    def launch(self, app_id: str) -> None:
        if self._demo:
            return
        if app_id in self._web:
            import shlex
            parts = [p for p in shlex.split(self._web[app_id]["exec"]) if not p.startswith("%")]
            if parts:
                subprocess.Popen(parts, start_new_session=True)
        elif (self._apps.get(app_id) or {}).get("debInstalled"):           # Ubuntu's: its launcher, as the start menu would
            import huginn_debapps
            path = huginn_debapps.launcher(self._apps[app_id].get("debDesktop", ""))
            if path and shutil.which("gio"):
                subprocess.Popen(["gio", "launch", path], start_new_session=True)
            elif not path:
                self.failed.emit(f"{self._apps[app_id]['name']} is installed, but its launcher isn't where Ubuntu's catalogue says. Look for it in the start menu.")
        elif self._flatpak and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]*(\.[A-Za-z0-9_-]+)+", app_id or ""):   # an app's id, never an option
            subprocess.Popen([self._flatpak, "run", app_id], start_new_session=True)


# ------------------------------------------------------------------------------------------- Settings
class System(QObject):
    """Read-only facts for Settings > About."""

    @Property("QVariantList", constant=True)
    def about(self):
        info = {}
        try:
            for line in Path("/etc/os-release").read_text().splitlines():
                key, _, value = line.partition("=")
                info[key] = value.strip('"')
        except OSError:
            pass
        mem = ""
        try:
            mem = human_size(int(Path("/proc/meminfo").read_text().split()[1]) * 1024)
        except (OSError, ValueError, IndexError):
            pass
        uname = os.uname() if hasattr(os, "uname") else None
        disk = shutil.disk_usage(Path.home())
        rows = [("System", info.get("PRETTY_NAME", sys.platform)), ("Kernel", uname.release if uname else ""),
                ("Computer name", uname.nodename if uname else ""), ("Processor cores", str(os.cpu_count() or "")),
                ("Memory", mem), ("Storage", f"{human_size(disk.free)} free of {human_size(disk.total)}")]
        return [{"name": k, "value": v} for k, v in rows if v]


# Huginn's apps with names of their own, and what each is: said beside the name wherever someone new might meet it.
NAMED_APPS = [("code", "Code editor"), ("easel", "Pictures & drawing"), ("clips", "Video editor"), ("tempo", "Music studio"), ("animate", "Animation"),
              ("games", "Your games"), ("phone", "Phone link"), ("backup", "Backup"), ("monitor", "System monitor"), ("machines", "Virtual machines")]

APPS = {"files": ("Files", "Files.qml"), "calendar": ("Calendar", "Calendar.qml"), "mail": ("Mail", "Mail.qml"),
        "settings": ("Settings", "SettingsApp.qml"), "monitor": ("Lookout", "Monitor.qml"),
        "store": ("App Store", "Store.qml"), "video": ("Media Player", "Video.qml"), "music": ("Music", "Music.qml"),
        "notes": ("Notes", "Notes.qml"), "photos": ("Photos", "Photos.qml"), "documents": ("PDF Reader", "Documents.qml"),
        "calculator": ("Calculator", "Calculator.qml"), "clock": ("Clock", "Clock.qml"), "terminal": ("Terminal", "Terminal.qml"),
        "screenshot": ("Screenshot", "Screenshot.qml"), "lens": ("Look Up", "Lens.qml"), "archives": ("Archives", "Archives.qml"), "welcome": ("Welcome", "Welcome.qml"),
        "writer": ("Writer", "Writer.qml"), "sheets": ("Sheets", "Sheets.qml"), "slides": ("Slides", "Slides.qml"),
        "passwords": ("Passwords", "Passwords.qml"), "contacts": ("Contacts", "Contacts.qml"), "weather": ("Weather", "Weather.qml"),
        "backup": ("Muninn", "Backup.qml"), "disks": ("Disks", "Disks.qml"), "camera": ("Camera", "Camera.qml"),
        "recorder": ("Voice Recorder", "Recorder.qml"),
        "reminders": ("Reminders", "Reminders.qml"), "phone": ("Bifrost", "Phone.qml"), "print": ("Print & Scan", "PrintScan.qml"), "maps": ("Maps", "Maps.qml"), "podcasts": ("Podcasts", "Podcasts.qml"), "books": ("Books", "Books.qml"), "translate": ("Translate", "Translate.qml"), "games": ("Valhalla", "Games.qml"),
        "authenticator": ("Authenticator", "Authenticator.qml"), "feeds": ("Feeds", "Feeds.qml"), "money": ("Money", "Money.qml"), "shortcuts": ("Shortcuts", "Shortcuts.qml"), "clips": ("Clips", "Clips.qml"), "privacy": ("Privacy Report", "Privacy.qml"), "messages": ("Messages", "Messages.qml"), "characters": ("Characters", "Characters.qml"), "godot": ("Godot Manager", "Godot.qml"), "gamemode": ("Game Mode", "GameMode.qml"), "animate": ("Flipbook", "Animate.qml"), "fonts": ("Fonts", "Fonts.qml"), "sharing": ("Screen Sharing", "Sharing.qml"), "help": ("Help", "Help.qml"), "code": ("Forge", "Code.qml"),
        "easel": ("Easel", "Easel.qml"), "scan": ("Scan", "Scan.qml"), "machines": ("Hangar", "Machines.qml"), "tempo": ("Tempo", "Tempo.qml"), "devices": ("Devices", "Devices.qml"),
        "installer": ("Install Sunna OS", "Installer.qml")}


def apply_ui_scale() -> None:
    """Accessibility's "Make everything bigger": Qt scales the whole window (text, controls, pictures) when it starts."""
    if os.environ.get("QT_SCALE_FACTOR"):
        return
    try:
        saved = json.loads((Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "huginn-shell" / "settings.json").read_text(encoding="utf-8"))
        scale = float(saved.get("uiScale", "1"))
    except (OSError, ValueError, TypeError, AttributeError):
        return
    if 1.0 < scale <= 2.0:
        os.environ["QT_SCALE_FACTOR"] = f"{scale:g}"


def name_process(name: str) -> None:
    """The name top, Monitor and earlyoom see for this process (its comm), in place of "python3": earlyoom
    (/etc/default/earlyoom) is told to leave the shell, the session daemon and their helpers be."""
    try:
        import ctypes
        ctypes.CDLL(None).prctl(15, name.encode()[:15], 0, 0, 0)          # PR_SET_NAME
    except (OSError, AttributeError):
        pass


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("app", choices=sorted(APPS))
    ap.add_argument("target", nargs="?", default="", help="a folder (files) or a media file (video, music) to open")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--shot", metavar="PNG")
    ap.add_argument("--page", default="", help="settings, clock, welcome: page to open")
    ap.add_argument("--background", action="store_true", help="mail: start with no window, to watch the inbox")
    ap.add_argument("--first-run", action="store_true", help="welcome: show only if it has never been shown")
    ap.add_argument("--realm", default="")
    ap.add_argument("--run", nargs=argparse.REMAINDER, default=None, help="terminal: run this command instead of the shell (x-terminal-emulator -e)")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dark", action="store_true")
    mode.add_argument("--light", action="store_true")
    args = ap.parse_args()

    name_process(f"huginn-{args.app}")
    title, qml = APPS[args.app]
    if args.app == "welcome" and not (args.demo or args.shot or args.first_run):
        # The tour runs on the desktop itself, in the shell: ask it to (a session without Huginn's shell gets the window)
        try:
            from gi.repository import Gio
            Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync("org.huginn.Shell", "/org/huginn/Shell", "org.huginn.Shell", "Tour", None, None,
                                                                Gio.DBusCallFlags.NO_AUTO_START, 2000, None)
            return 0
        except Exception:  # noqa: BLE001 — no shell: the window below
            pass
    welcomed = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "huginn-shell" / "welcomed"
    if args.app == "welcome" and args.first_run and welcomed.exists():
        return 0                                         # the tour shows itself once (marked once it has shown: below)
    apply_ui_scale()
    app = QGuiApplication(sys.argv[:1])
    if args.app == "installer" and not args.demo and not os.environ.get("QT_SCALE_FACTOR") and app.primaryScreen():
        # The installer is laid out for 1000 × 680 at least. A smaller screen (a virtual machine before its drivers:
        # 800 × 600) gets it drawn smaller, whole, rather than cut off: started again, scaled to fit.
        geo = app.primaryScreen().geometry()
        fit = min(1.0, geo.width() / 1000, geo.height() / 680)
        if 0.4 < fit < 0.98:
            os.environ["QT_SCALE_FACTOR"] = f"{fit:.3f}"
            os.execv(sys.executable, [sys.executable] + sys.argv)
    app.setApplicationName(title)
    app.setDesktopFileName(f"huginn-{args.app}")
    if args.app == "installer":                              # the installer is always glass over the night sky: light
        args.dark, args.light = True, False                  # text on it, whatever --light says (dark text was unreadable)
    tokens, settings, theme = make_theme(args.dark, args.light, args.realm, persist=not args.shot, app=args.app)   # each app: its own colour

    sp = QStandardPaths
    target = Path(args.target).expanduser() if args.target else None
    if target and target.is_file() and not (args.shot or args.demo):     # the shared recent list (start menu, Search)
        import huginn_recent
        huginn_recent.note(str(target), f"huginn-{args.app}", f"python3 /usr/share/huginn-apps/huginn_app.py {args.app} %u")
    if args.app == "files":
        backend = Files(target if target and target.exists() else Path.home(), persist=not (args.shot or args.demo))
    elif args.app == "calendar":
        backend = Calendar(args.demo, target, args.page)
    elif args.app == "mail":
        import huginn_mail
        backend = huginn_mail.Mail(args.demo, None, args.target or "")
        if args.background and not (backend.hasAccount and backend.stayOn):
            backend.stop()
            return 0
        if not (args.demo or args.shot) and not backend.listen(show=not args.background):
            backend.stop()                                         # Mail is already open: it has the link now
            return 0
        app.setQuitOnLastWindowClosed(False)                       # closing the window can leave Mail watching the inbox
        app.aboutToQuit.connect(backend.stop)
    elif args.app == "monitor":
        from huginn_monitor import Monitor
        backend = Monitor(args.demo)
    elif args.app == "store":
        backend = Store(args.demo)
        if args.demo and args.page:                         # previews: an app's page (its id)
            backend.show(args.page)
    elif args.app == "music":
        backend = Library(AUDIO, Path(sp.writableLocation(sp.MusicLocation) or Path.home() / "Music"), args.demo, str(target or ""))
    elif args.app == "video":
        backend = Library(VIDEO, Path(sp.writableLocation(sp.MoviesLocation) or Path.home() / "Videos"), args.demo, str(target or ""))
    elif args.app == "notes":
        backend = Notes(target, args.demo)
    elif args.app == "photos":
        backend = Photos(target, args.demo)
    elif args.app == "documents":
        backend = Documents(target, args.demo)
    elif args.app == "calculator":
        backend = Calculator(args.demo)
    elif args.app == "clock":
        backend = Clock(args.demo)
    elif args.app == "terminal":
        backend = Terminal(settings, target, args.run)
        app.aboutToQuit.connect(backend.stop)
    elif args.app == "lens":
        import huginn_lens
        backend = huginn_lens.Lens(args.demo)
    elif args.app == "screenshot":
        backend = Capture(str(target) if target and target.is_file() else "")
        backend._framing = args.page == "frame" and bool(backend._image)      # for previews: start with the frame up
    elif args.app == "archives":
        backend = Archives(target)
    elif args.app in ("passwords", "contacts", "weather", "backup", "disks", "camera", "recorder"):
        import huginn_more
        # (a picture of the window is never of the real vault: --shot alone rendered live passwords and codes)
        backend = {"passwords": lambda: huginn_more.Vault(None, args.demo or bool(args.shot)),
                   "contacts": lambda: huginn_more.Contacts(args.demo), "weather": lambda: huginn_more.Weather(args.demo),
                   "backup": lambda: huginn_more.Backup(args.demo), "disks": lambda: huginn_more.Disks(args.demo),
                   "camera": lambda: huginn_more.Shelf("camera", args.demo), "recorder": lambda: huginn_more.Shelf("recorder", args.demo)}[args.app]()
        if args.app == "contacts" and target and target.is_file():
            QTimer.singleShot(0, lambda: backend.importFile(str(target)))      # opened on a .vcf: bring its people in
    elif args.app == "reminders":
        import huginn_reminders
        backend = huginn_reminders.Reminders(args.demo)
    elif args.app in ("phone", "print", "maps", "podcasts", "books", "translate"):
        import huginn_extra
        backend = huginn_extra.make(args.app, args.demo, args.target if args.app in ("phone", "maps") else target)
    elif args.app == "games":
        import huginn_games
        backend = huginn_games.Games(args.demo, target)
        app.aboutToQuit.connect(backend.leaving)
    elif args.app == "feeds":
        import huginn_feeds
        backend = huginn_feeds.Feeds(args.demo, args.target)
    elif args.app == "money":
        import huginn_money
        backend = huginn_money.Money(args.demo, target)
    elif args.app == "shortcuts":
        import huginn_shortcuts
        backend = huginn_shortcuts.Shortcuts(args.demo)
    elif args.app == "clips":
        import huginn_clips
        clips_frames = huginn_clips.FrameProvider()
        backend = huginn_clips.Clips(args.demo, target, provider=clips_frames)
        app.aboutToQuit.connect(backend.leaving)
    elif args.app == "privacy":
        import huginn_privacy
        backend = huginn_privacy.Privacy(args.demo)
    elif args.app == "messages":
        import huginn_messages
        if args.background and not args.demo and not ((huginn_messages.HOME / "signed-in").exists() and huginn_messages.Messages.stay_wanted()):
            return 0                                               # nothing to keep an eye on
        backend = huginn_messages.Messages(args.demo)
        if not (args.demo or args.shot) and not backend.listen(show=not args.background):
            return 0                                               # Messages was already running: it came forward
        app.setQuitOnLastWindowClosed(args.demo or bool(args.shot) or not backend.stayOn)
        app.aboutToQuit.connect(backend.stop)
    elif args.app == "characters":
        import huginn_chars
        backend = huginn_chars.Characters(args.demo)
    elif args.app == "godot":
        import huginn_godot
        backend = huginn_godot.GodotManager(args.demo)
    elif args.app == "gamemode":
        import huginn_gamemode
        backend = huginn_gamemode.GameMode(args.demo)
    elif args.app == "animate":
        import huginn_animate
        from PySide6.QtQml import qmlRegisterType
        qmlRegisterType(huginn_animate.AnimStage, "Huginn.Animate", 1, 0, "AnimStage")
        backend = huginn_animate.Animate(args.demo, str(target or ""))
    elif args.app == "fonts":
        import huginn_fonts
        backend = huginn_fonts.Fonts(args.demo, str(target or ""))
    elif args.app == "sharing":
        import huginn_sharing
        backend = huginn_sharing.Sharing(args.demo)
        app.aboutToQuit.connect(backend.leaving)
    elif args.app == "help":
        import huginn_help
        backend = huginn_help.Help(args.demo, args.target or "")
    elif args.app == "code":
        import huginn_code
        bug = args.page[4:] if args.page.startswith("bug:") else ""
        if bug and not target:                                     # (a bug report alone: its game's project, if Forge has had it open)
            import huginn_code_game
            target = huginn_code_game.project_for_report(bug) or target
        backend = huginn_code.Code(args.demo, str(target or ""), shell_class=Shell, settings=settings, trash=move_to_trash)
        if not (args.demo or args.shot) and not backend.listen(str(target or ""), bug):
            return 0                                               # Code was already open: the file went to it
        app.aboutToQuit.connect(backend.leaving)
    elif args.app == "easel":
        import huginn_easel_ui
        from PySide6.QtQml import qmlRegisterType
        qmlRegisterType(huginn_easel_ui.EaselView, "Huginn.Easel", 1, 0, "EaselView")
        backend = huginn_easel_ui.Easel(args.demo, str(target or ""))
    elif args.app == "installer":
        import huginn_installer
        backend = huginn_installer.Installer(args.demo)
        if args.demo and args.page:                         # previews: "disk" or "disk:shrink" opens that step
            step, _, mode = args.page.partition(":")
            if mode:
                backend.setMode(mode)
            backend.showStep(step)
    elif args.app == "tempo":
        import huginn_tempo
        import huginn_tempo_editor
        from PySide6.QtQml import qmlRegisterType
        qmlRegisterType(huginn_tempo_editor.WaveView, "Huginn.Tempo", 1, 0, "WaveView")
        backend = huginn_tempo.Tempo(args.demo)
        app.aboutToQuit.connect(backend.leaving)
        if args.demo and args.page == "editor":                    # previews: the sound editor with a recording in it
            backend.editor.openDemo()
        if target is not None and not args.demo:                   # a song folder, a MIDI file, a film, or a sound to edit
            if target.is_dir() and target.suffix == ".tempo":
                backend.openProject(str(target))
            elif target.is_file() and target.suffix.lower() in huginn_tempo_editor.ed.READS:
                backend.editor.openFile(str(target))               # Open With › Tempo: the sound editor
            elif target.is_file():
                backend.importFiles([str(target)])
    elif args.app == "devices":
        import huginn_devices
        backend = huginn_devices.Devices(args.demo)
        app.aboutToQuit.connect(backend.leaving)
        if args.demo and args.page:                        # previews: a device's family, "lighting" or "headset"
            backend.select(args.page)
    elif args.app == "machines":
        import huginn_machines
        from PySide6.QtQml import qmlRegisterType
        qmlRegisterType(huginn_machines.Screen, "Huginn.Machines", 1, 0, "MachineScreen")
        backend = huginn_machines.Machines(args.demo)
        app.aboutToQuit.connect(backend.leaving)          # running machines are saved, to carry on next time
    elif args.app == "scan":
        import huginn_scan
        backend = huginn_scan.Scan(args.demo)
    elif args.app == "settings":
        import huginn_settings
        backend = huginn_settings.SystemSettings(args.demo, settings)
    elif args.app == "authenticator":
        import huginn_auth
        backend = huginn_auth.Authenticator(None, args.demo or bool(args.shot))
    elif args.app in ("writer", "sheets", "slides"):
        if args.app == "writer":
            import huginn_writer
            backend = huginn_writer.Writer(target, args.demo)
        elif args.app == "sheets":
            import huginn_sheets
            backend = huginn_sheets.Sheets(target, args.demo)
        else:
            import huginn_slides
            backend = huginn_slides.Slides(target, args.demo)
    else:
        backend = System()                               # settings and welcome

    engine = QQmlApplicationEngine()
    ctx = engine.rootContext()
    from huginn_picker import Picker
    picker = Picker(engine, args.app)                    # Open…: the desktop's own Open window, through the portal
    ctx.setContextProperty("Picker", picker)
    ctx.setContextProperty("Theme", theme)
    ctx.setContextProperty("Settings", settings)
    ctx.setContextProperty("Backend", backend)
    # The dock's live island: what this app is doing (a timer, an install, a recording), and for players the standard
    # media controls (MPRIS). Previews and screenshots tell nobody.
    from huginn_live import LiveReport, Mpris
    quiet = bool(args.demo or args.shot)
    live_report = LiveReport(APPS[args.app][0], quiet=quiet)
    ctx.setContextProperty("LiveIsland", live_report)
    if hasattr(backend, "set_live"):
        backend.set_live(live_report)
    ctx.setContextProperty("Mpris", Mpris(args.app, APPS[args.app][0], f"huginn-{args.app}", quiet=quiet) if args.app in ("music", "podcasts", "video") else None)
    if args.app in ("music", "video"):                       # Eclipsa Audio (IAMF): rendered and played past Qt (huginn_iamf)
        import huginn_iamf
        eclipsa = huginn_iamf.Eclipsa("Music" if args.app == "music" else "Video", app)
        app.aboutToQuit.connect(eclipsa.stop)
        ctx.setContextProperty("Eclipsa", eclipsa)
    ctx.setContextProperty("demo", args.demo)
    ctx.setContextProperty("startPage", args.page)
    ctx.setContextProperty("startHidden", bool(args.background))
    # Sunna OS's logo: the large version, in its colours for dark backgrounds (branding/sunna-os). A page wanting another
    # swaps the name's parts: "-large-" for "-medium-" or "-small-", "-on-dark" for "-on-light". The app icon before it.
    brand = "huginn-os/branding/sunna-logo-large-on-dark.svg"
    logo = next((str(f) for f in (Path("/usr/share") / brand, HERE.parent / "config/overlay/usr/share" / brand,
                                  Path("/usr/share/icons/hicolor/256x256/apps/huginn-os.png"),
                                  HERE.parent / "config/overlay/usr/share/icons/hicolor/256x256/apps/huginn-os.png") if f.is_file()), "")
    ctx.setContextProperty("osLogo", QUrl.fromLocalFile(logo).toString() if logo else "")
    if args.app == "welcome":                                     # the apps with names of their own, met once on the tour
        def pic(key):
            f = next((f for f in (Path(f"/usr/share/icons/hicolor/128x128/apps/huginn-{key}.png"), HERE.parent / f"config/overlay/usr/share/icons/hicolor/128x128/apps/huginn-{key}.png") if f.is_file()), None)
            return QUrl.fromLocalFile(str(f)).toString() if f else ""
        ctx.setContextProperty("namedApps", [{"name": APPS[k][0], "job": job, "icon": pic(k)} for k, job in NAMED_APPS])
    if args.app == "photos":
        engine.addImageProvider("roundthumb", RoundThumb())
        engine.addImageProvider("photoedit", EditView(backend))
    if args.app == "files":
        engine.addImageProvider("filethumb", FileThumb())
    if args.app == "clips":
        engine.addImageProvider("clips", clips_frames)
    if args.app == "easel":
        engine.addImageProvider("easel", huginn_easel_ui.EaselThumbs(backend))
    if args.app == "code":
        engine.addImageProvider("minimap", huginn_code.MinimapProvider(backend))
        import huginn_shader_preview
        engine.addImageProvider("shadertex", huginn_shader_preview.ShaderTextures())       # what a shader preview samples
    if args.app == "scan":
        engine.addImageProvider("scan", huginn_scan.ScanImages(backend))
    if args.app == "monitor":                                     # apps' icons in System Monitor
        from huginn_shell import SysIcon
        engine.addImageProvider("sysicon", SysIcon())
    if args.app in ("settings", "store"):
        from huginn_shell import SysIcon
        engine.addImageProvider("sysicon", SysIcon())
        import huginn_updates
        updates = huginn_updates.Updates(args.demo, settings)
        ctx.setContextProperty("Updates", updates)
        if args.app == "settings":
            import huginn_sync
            sync = huginn_sync.SyncSettings(args.demo)
            ctx.setContextProperty("Sync", sync)
            import huginn_dictate
            dictation = huginn_dictate.DictationSettings(args.demo)
            ctx.setContextProperty("Dictation", dictation)
            dictation.said.connect(lambda msg, bad: backend.said.emit(msg, bad) if hasattr(backend, "said") else None)
            import huginn_deskprefs
            deskprefs = huginn_deskprefs.DeskPrefs()
            ctx.setContextProperty("DeskPrefs", deskprefs)
            import huginn_accounts
            accounts = huginn_accounts.Accounts(args.demo)
            ctx.setContextProperty("Accounts", accounts)
        updates.said.connect(lambda msg, bad: backend.said.emit(msg, bad) if hasattr(backend, "said") else None)
    ai = None
    if args.app in ("settings", "writer", "mail", "code", "notes", "documents", "feeds", "translate"):   # Huginn AI (Settings › AI); off until it's turned on
        import huginn_ai
        ai = huginn_ai.make(bool(args.demo), args.app)
    ctx.setContextProperty("AI", ai)
    menu = None
    if not (args.shot or args.demo):                     # the top bar's one menu asks the app for its menus
        from huginn_menu import AppMenu
        menu = AppMenu(args.app, title, engine, backend)
    ctx.setContextProperty("AppMenu", menu)              # also: the fill button's layouts (AppMenu.snap)
    engine.load(QUrl.fromLocalFile(str(HERE / "qml" / qml)))
    if engine.rootObjects() and args.app == "welcome" and args.first_run:
        # marked now the tour is on screen (it was marked before: a tour that failed to open never came back)
        def mark_welcomed():
            try:
                welcomed.parent.mkdir(parents=True, exist_ok=True)
                welcomed.touch()
            except OSError:
                pass
        QTimer.singleShot(2000, mark_welcomed)
    if not engine.rootObjects():
        return 1
    if args.shot:
        window = engine.rootObjects()[0]

        def grab():
            if not window.grabWindow().save(args.shot):          # (a picture that wasn't saved was an exit 0)
                print(f"huginn: the picture couldn't be saved to {args.shot}", file=sys.stderr)
                app.exit(3)
                return
            app.quit()
        try:
            delay = max(0, min(60000, int(os.environ.get("HUGINN_SHOT_DELAY", "900"))))
        except ValueError:
            delay = 900
        QTimer.singleShot(4800 if args.app == "monitor" else delay, grab)
    else:
        # the app's own crashes are kept, as games' are: an error in a slot left only a traceback nobody saw from the
        # dock (it carries on after one: this writes it down, in ~/.local/state/huginn/crashes)
        def keep_crash(kind, value, tb):
            import traceback
            try:
                where = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "huginn" / "crashes"
                where.mkdir(mode=0o700, parents=True, exist_ok=True)
                f = where / f"{args.app}-{time.strftime('%Y%m%d-%H%M%S')}.txt"
                with os.fdopen(os.open(f, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", encoding="utf-8") as out:
                    out.write("".join(traceback.format_exception(kind, value, tb)))
                for old in sorted(where.glob("*.txt"))[:-50]:
                    old.unlink(missing_ok=True)
            except OSError:
                pass
            sys.__excepthook__(kind, value, tb)
        sys.excepthook = keep_crash
    code = app.exec()
    del engine
    return code


if __name__ == "__main__":
    sys.exit(main())
