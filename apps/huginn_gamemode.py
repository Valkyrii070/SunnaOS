"""Game Mode: Steam's big-screen interface (the one on the Steam Deck) in Valve's gamescope, in the desktop's place;
the app is the way in. It says whether Steam is ready (it's in Huginn OS; it fetches its own client and asks you to
sign in the first time it runs), switches over, and adds Decky Loader: plugins in Steam's quick menu.

Decky Loader is SteamDeckHomebrew's (github.com/SteamDeckHomebrew/decky-loader). Its PluginLoader is downloaded from
its latest release when you ask, checked against the SHA-256 GitHub gives for it, and kept where Decky keeps it
(~/homebrew/services/PluginLoader). huginn-game-session starts it with Game Mode, as you rather than as root (so the
few plugins that need root don't work), and Steam opens its browser's debugging port (localhost:8080) for it only
during Game Mode (.cef-enable-remote-debugging in Steam's folder, made by huginn-game-session and taken away when Game
Mode ends). Turned off, both go."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot

DECKY_LATEST = "https://api.github.com/repos/SteamDeckHomebrew/decky-loader/releases/latest"
FLAT = ".var/app/com.valvesoftware.Steam"


def homebrew(home: Path = None) -> Path:
    return (home or Path.home()) / "homebrew"


def steam_kind() -> str:
    """"deb" (Ubuntu's, in Huginn OS), "flatpak" (Flathub's) or "" (none)."""
    if shutil.which("flatpak") and subprocess.run(["flatpak", "info", "com.valvesoftware.Steam"], stdout=subprocess.DEVNULL,
                                                  stderr=subprocess.DEVNULL).returncode == 0:
        return "flatpak"
    return "deb" if shutil.which("steam", path=os.environ.get("PATH", "") + ":/usr/games") else ""


def steam_dirs(home: Path = None) -> list:
    """Steam's own folders, where it looks for .cef-enable-remote-debugging (the ones there are)."""
    home = home or Path.home()
    out, seen = [], set()
    for d in (home / ".steam/steam", home / ".local/share/Steam", home / FLAT / ".local/share/Steam", home / FLAT / "data/Steam"):
        try:
            real = d.resolve()
        except OSError:
            continue
        if real.is_dir() and real not in seen:
            seen.add(real)
            out.append(real)
    return out


def steam_set_up(home: Path = None) -> bool:
    """Whether Steam has run here once (fetched its client): before that, Game Mode would start with its download."""
    return any((d / "ubuntu12_32").is_dir() or (d / "steamapps").is_dir() for d in steam_dirs(home))


def decky_state(home: Path = None) -> dict:
    hb = homebrew(home)
    loader = hb / "services" / "PluginLoader"
    try:
        version = (hb / "services" / ".loader.version").read_text(encoding="utf-8").strip()
    except OSError:
        version = ""
    return {"installed": loader.is_file() and os.access(loader, os.X_OK), "on": (hb / "huginn-decky-on").is_file(), "version": version,
            "plugins": sorted(p.name for p in (hb / "plugins").iterdir() if p.is_dir()) if (hb / "plugins").is_dir() else []}


def set_debugging(on: bool, home: Path = None) -> None:
    """Steam's debugging switch is only ever taken away here: huginn-game-session puts it there for a Game Mode with
    Decky on and takes it away when Game Mode ends. (Made here, it stayed, and Steam on the desktop opened its
    debugging port to every program on the computer too.)"""
    for d in steam_dirs(home):
        (d / ".cef-enable-remote-debugging").unlink(missing_ok=True)


def latest_decky(get) -> dict:
    """{"tag", "url", "sha256", "size"} of Decky Loader's newest release's PluginLoader."""
    with get(DECKY_LATEST, 20) as r:
        data = json.loads(r.read().decode("utf-8"))
    tag = str(data.get("tag_name") or "")
    if not re.fullmatch(r"v?\d+\.\d+\.\d+[\w.\-]*", tag):
        raise ValueError("GitHub didn't give a Decky Loader release.")
    asset = next((a for a in data.get("assets") or [] if isinstance(a, dict) and a.get("name") == "PluginLoader"), None)
    if not asset:
        raise ValueError(f"Decky Loader {tag} has no PluginLoader for Linux.")
    digest = str(asset.get("digest") or "")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ValueError("GitHub gave no checksum for Decky Loader, so it wasn't downloaded.")
    url = str(asset.get("browser_download_url") or "")
    if not url.startswith("https://github.com/SteamDeckHomebrew/decky-loader/releases/download/"):
        raise ValueError("Decky Loader's download isn't where it should be.")
    return {"tag": tag, "url": url, "sha256": digest[7:], "size": int(asset.get("size") or 0)}


def install_decky(rel: dict, get, home: Path = None, progress=None) -> None:
    """Download PluginLoader, check it, and put it in place (nothing is left if it doesn't match)."""
    services = homebrew(home) / "services"
    services.mkdir(parents=True, exist_ok=True)
    for sub in ("plugins", "settings", "data", "logs"):
        (homebrew(home) / sub).mkdir(exist_ok=True)
    part = services / ".PluginLoader.part"
    h, got = hashlib.sha256(), 0
    try:
        with get(rel["url"], 60) as resp, open(part, "wb") as out:
            total = int(resp.headers.get("Content-Length") or rel.get("size") or 0)
            while True:
                chunk = resp.read(1 << 20)
                if not chunk:
                    break
                out.write(chunk)
                h.update(chunk)
                got += len(chunk)
                if progress:
                    progress(got, total)
        if h.hexdigest() != rel["sha256"]:
            raise ValueError("The download didn't match its checksum, so it wasn't kept. Try again.")
        part.chmod(0o755)
        part.replace(services / "PluginLoader")
        (services / ".loader.version").write_text(rel["tag"] + "\n", encoding="utf-8")
    finally:
        part.unlink(missing_ok=True)


def _get(url: str, timeout: float = 30):
    import urllib.request
    if not url.startswith("https://"):
        raise ValueError("Only https addresses are used.")
    req = urllib.request.Request(url, headers={"User-Agent": "Huginn-Game-Mode", "Accept": "application/vnd.github+json, */*"})
    return urllib.request.urlopen(req, timeout=timeout)                 # noqa: S310  (https, GitHub's)


class GameMode(QObject):
    changed = Signal()
    said = Signal(str, bool)
    _done = Signal(str)                                   # a problem, or "" when Decky is in place
    _moved = Signal(float)

    def __init__(self, demo: bool = False, get=None, home: Path = None):
        super().__init__()
        self._demo, self._get, self._home = demo, get or _get, home
        self._busy = -1.0
        self._demo_decky = {"installed": False, "on": False, "version": "", "plugins": []}
        self._done.connect(self._finished)
        self._moved.connect(self._step)

    # ------------------------------------------------------------------ what the window shows
    def _state(self) -> dict:
        if self._demo:
            return {"steam": "deb", "setUp": True, "gamescope": True, "decky": dict(self._demo_decky)}
        return {"steam": steam_kind(), "setUp": steam_set_up(self._home),
                "gamescope": bool(shutil.which("gamescope", path=os.environ.get("PATH", "") + ":/usr/games")), "decky": decky_state(self._home)}
    state = Property("QVariantMap", _state, notify=changed)
    busy = Property(float, lambda self: self._busy, notify=changed)

    @Slot()
    def look(self) -> None:
        self.changed.emit()

    # ------------------------------------------------------------------ going over
    @Slot()
    def switchNow(self) -> None:
        """The session daemon ends the desktop and huginn-session starts Game Mode in its place."""
        if self._demo:
            self.said.emit("(Demo: the desktop would close and Game Mode start.)", False)
            return
        try:
            subprocess.Popen(["gdbus", "call", "--session", "-d", "org.huginn.Session", "-o", "/org/huginn/Session",
                              "-m", "org.huginn.Session.Do", "gamemode"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            self.said.emit("Game Mode couldn't be started from here.", True)

    @Slot()
    def openSteam(self) -> None:
        """Steam on the desktop: the first time, it fetches its client and asks you to sign in."""
        if self._demo:
            self.said.emit("(Demo: Steam would open.)", False)
            return
        argv = ["flatpak", "run", "com.valvesoftware.Steam"] if steam_kind() == "flatpak" else ["steam"]
        try:
            env = dict(os.environ, PATH=os.environ.get("PATH", "") + ":/usr/games")
            subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as err:
            self.said.emit(f"Steam didn't start: {err.strerror or err}", True)

    # ------------------------------------------------------------------ Decky Loader
    @Slot()
    def addDecky(self) -> None:
        if self._busy >= 0:
            return
        if self._demo:
            self._demo_decky.update(installed=True, on=True, version="v3.1.11")
            self.said.emit("Decky Loader is in. It starts with Game Mode: press ••• in Steam for its menu.", False)
            self.changed.emit()
            return
        self._busy = 0.0
        self.changed.emit()

        def work():
            try:
                rel = latest_decky(self._get)
                install_decky(rel, self._get, self._home, lambda got, total: self._moved.emit(got / total if total else 0.0))
                self._done.emit("")
            except Exception as err:                       # noqa: BLE001  (offline, GitHub busy, a wrong download)
                self._done.emit(str(getattr(err, "reason", None) or err))
        threading.Thread(target=work, daemon=True).start()

    def _step(self, f: float) -> None:
        if f - self._busy >= 0.02:
            self._busy = f
            self.changed.emit()

    def _finished(self, problem: str) -> None:
        self._busy = -1.0
        if problem:
            self.said.emit(f"Decky Loader: {problem}", True)
        else:
            self._turn(True)
            self.said.emit("Decky Loader is in. It starts with Game Mode: press ••• in Steam for its menu.", False)
        self.changed.emit()

    def _turn(self, on: bool) -> None:
        flag = homebrew(self._home) / "huginn-decky-on"
        if on:
            flag.parent.mkdir(parents=True, exist_ok=True)
            flag.touch()
        else:
            flag.unlink(missing_ok=True)
        set_debugging(on, self._home)

    @Slot(bool)
    def setDecky(self, on: bool) -> None:
        if self._demo:
            self._demo_decky["on"] = bool(on) and self._demo_decky["installed"]
        elif decky_state(self._home)["installed"]:
            self._turn(bool(on))
        self.changed.emit()

    @Slot()
    def removeDecky(self) -> None:
        """PluginLoader goes; the plugins and their settings stay in ~/homebrew, for if it comes back."""
        if self._demo:
            self._demo_decky.update(installed=False, on=False, version="")
        else:
            self._turn(False)
            (homebrew(self._home) / "services" / "PluginLoader").unlink(missing_ok=True)
            (homebrew(self._home) / "services" / ".loader.version").unlink(missing_ok=True)
        self.said.emit("Decky Loader is removed. Its plugins are kept in the homebrew folder.", False)
        self.changed.emit()
