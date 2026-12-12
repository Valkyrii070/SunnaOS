"""App Store (apps/qml/Store.qml): finding, installing, opening and removing apps, from Flathub and from Ubuntu. What its
front page shows is in huginn_storefront, and Ubuntu's own apps in huginn_debapps.

It never imports huginn_app.
"""
import datetime as dt
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot

HERE = Path(__file__).resolve().parent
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

    def __init__(self, demo: bool, apps: dict = None):
        super().__init__()
        self._own_apps = apps or {}                              # huginn_app's APPS: {key: (name, page)}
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
        own = [{"key": o, "name": short.get(o) or self._own_apps.get(o, (o.title(),))[0], "icon": self._front.own_icon(o),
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
        if self._demo or not re.fullmatch(r"[a-z]+", key or "") or key not in self._own_apps:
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
