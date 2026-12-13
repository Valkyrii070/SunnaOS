"""Forge's Ship sheet (ShipSheet.qml): where a project's builds go on itch.io and Steam, the tools and who's signed
in, the version and patch notes of the next release, what would go up, and the releases so far. The uploading
itself is huginn_ship.py, run as one of the Build panel's tasks so its words show there and Stop stops it.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot

import huginn_ship as ship


def when_words(t: float) -> str:
    lt, ln = time.localtime(t), time.localtime()
    if (lt.tm_year, lt.tm_yday) == (ln.tm_year, ln.tm_yday):
        return "Today " + time.strftime("%H:%M", lt)
    return time.strftime("%-d %b %Y, %H:%M", lt)


class Shipping(QObject):
    changed = Signal()
    said = Signal(str, bool)
    wantsTask = Signal(str)                    # a Build panel task to run: "ship:itch", "ship:steam", "ship:all", "ship:check"
    wantsTerminal = Signal(str)                # a command for you to finish in the terminal (signing in)
    _back = Signal(object)

    def __init__(self, root_of, demo: bool = False, parent=None):
        super().__init__(parent)
        self._root_of, self._demo = root_of, demo
        self._cfg, self._user, self._tools, self._suggest, self._hist, self._checks = {}, {}, {}, [], [], []
        self._version, self._notes, self._tag, self._busy = "", "", False, ""
        self._back.connect(lambda fn: fn())

    def _root(self) -> Path | None:
        r = self._root_of()
        return Path(r) if r else None

    # ------------------------------------------------------------------ what's known
    @Slot()
    def refresh(self) -> None:
        if self._demo:
            self._demo_fill()
            self.changed.emit()
            return
        root = self._root()
        if not root:
            return
        self._cfg = ship.load_project(root)
        self._user = ship.load_user()
        nxt = ship.next_release(root)
        self._version = nxt.get("version") or self._cfg.get("version") or ship.detect_version(root)
        self._notes = nxt.get("notes") if nxt.get("notes") is not None else ship.default_notes(root)
        self._tag = bool(nxt.get("tag"))
        self._suggest = ship.suggestions(root)
        self._hist = [dict(h, whenWords=when_words(h.get("when") or 0)) for h in reversed(ship.history(root)) if not h.get("check")][:8]
        self._read_tools()
        self._checks = []
        self.changed.emit()
        threading.Thread(target=self._versions, daemon=True).start()

    def _read_tools(self) -> None:
        butler, steamcmd = ship.find_butler(self._user), ship.find_steamcmd(self._user)
        app = str((self._cfg.get("steam") or {}).get("app") or "")
        login = (self._user.get("steamLogins") or {}).get(app, "") or self._user.get("steamLogin", "")
        self._tools = dict(self._tools, butler=butler, itchSignedIn=bool(butler) and ship.itch_signed_in(), steamcmd=steamcmd, login=login,
                           steamSignedIn=bool(steamcmd) and ship.steam_signed_in(steamcmd, login), sdk=self._user.get("steamworksSdk", ""))

    def _versions(self) -> None:
        import subprocess
        b = self._tools.get("butler")
        v = ""
        if b:
            try:
                r = subprocess.run([b, "version"], capture_output=True, text=True, timeout=20)
                v = ((r.stdout or r.stderr).strip().splitlines() or [""])[0][:60]
            except (OSError, subprocess.TimeoutExpired):
                v = ""

        def done():
            self._tools = dict(self._tools, butlerVersion=v)
            self.changed.emit()
        self._back.emit(done)

    config = Property("QVariantMap", lambda self: self._cfg, notify=changed)
    tools = Property("QVariantMap", lambda self: self._tools, notify=changed)
    suggest = Property("QVariantList", lambda self: self._suggest, notify=changed)
    releases = Property("QVariantList", lambda self: self._hist, notify=changed)
    checks = Property("QVariantList", lambda self: self._checks, notify=changed)
    version = Property(str, lambda self: self._version, notify=changed)
    notes = Property(str, lambda self: self._notes, notify=changed)
    tag = Property(bool, lambda self: self._tag, notify=changed)
    busy = Property(str, lambda self: self._busy, notify=changed)
    ready = Property("QVariantMap", lambda self: {"itch": bool((self._cfg.get("itch") or {}).get("project") and (self._cfg["itch"].get("channels") or [])),
                                                  "steam": bool((self._cfg.get("steam") or {}).get("app") and (self._cfg["steam"].get("depots") or []))}, notify=changed)

    # ------------------------------------------------------------------ setting it up
    @Slot("QVariantMap")
    def setConfig(self, cfg: dict) -> None:
        """The project's shipping set-up, as the sheet has it now: kept in .huginn-ship.json for the team."""
        root = self._root()
        if not root or self._demo:
            self._cfg = dict(cfg)
            self.changed.emit()
            return
        clean = {k: v for k, v in dict(cfg).items() if k in ("version", "exclude", "itch", "steam")}
        try:
            ship.save_project(root, clean)
        except OSError as err:
            self.said.emit(f"{ship.CONFIG_NAME} couldn't be saved: {err.strerror or err}", True)
            return
        self._cfg = clean
        self._read_tools()
        self._checks = []
        self.changed.emit()

    @Slot(str)
    def setLogin(self, name: str) -> None:
        """The Steam account that uploads, for this app: yours, kept with your own settings, not the project's."""
        app = str((self._cfg.get("steam") or {}).get("app") or "")
        user = ship.load_user()
        if app:
            user.setdefault("steamLogins", {})[app] = name.strip()
        else:
            user["steamLogin"] = name.strip()
        if not self._demo:
            try:
                ship.save_user(user)
            except OSError:
                pass
        self._user = user
        self._read_tools()
        self.changed.emit()

    @Slot(str, str, bool)
    def setNext(self, version: str, notes: str, tag: bool) -> None:
        root = self._root()
        self._version, self._notes, self._tag = version.strip(), notes, tag
        if root and not self._demo:
            try:
                ship.save_next(root, self._version, notes, tag)
            except OSError:
                pass
        self.changed.emit()

    @Slot(str)
    def setSdk(self, folder: str) -> None:
        user = ship.load_user()
        user["steamworksSdk"] = folder
        if not self._demo:
            ship.save_user(user)
        self._user = user
        self._read_tools()
        self.changed.emit()
        if not self._tools.get("steamcmd"):
            self.said.emit("There's no tools/ContentBuilder/builder_linux/steamcmd.sh in that folder: is it the Steamworks SDK?", True)

    @Slot()
    def lookOver(self) -> None:
        """Each folder about to go up, looked over: [{"folder", "to", "files", "size", "level", "text"}]."""
        root = self._root()
        if self._demo:
            self._checks = [{"folder": "build/windows", "to": "itch.io", "target": "fjordworks/atelier:windows", "files": 214, "size": "1.4 GB", "level": "ok", "text": "Ready to go up."},
                            {"folder": "build/linux", "to": "itch.io", "target": "fjordworks/atelier:linux", "files": 198, "size": "1.3 GB", "level": "note", "text": "3 debug files (.pdb, .debug) left out."},
                            {"folder": "build/windows", "to": "Steam", "target": "depot 2481731", "files": 215, "size": "1.4 GB", "level": "warning",
                             "text": "steam_appid.txt is in the build. It's for running outside Steam while developing; leave it out of what ships."}]
            self.changed.emit()
            return
        if not root:
            return
        rows = []
        excl = list(self._cfg.get("exclude") or ship.EXCLUDE)
        for g in ship.plan(root, self._cfg, "all"):
            seen = ship.look_over(root / g["folder"], g["platform"], g["to"] == "steam", excl)
            base = {"folder": g["folder"], "to": "itch.io" if g["to"] == "itch" else "Steam", "target": g["target"], "files": seen["files"], "size": ship.size_words(seen["bytes"])}
            rows += [dict(base, level=level, text=text) for level, text in seen["problems"]] or [dict(base, level="ok", text="Ready to go up.")]
        self._checks = rows
        self.changed.emit()

    # ------------------------------------------------------------------ the tools, and signing in
    @Slot()
    def getButler(self) -> None:
        self._get("butler", ship.get_butler, "butler is here")

    @Slot()
    def getSteamcmd(self) -> None:
        self._get("steamcmd", ship.get_steamcmd, "steamcmd is here. Sign in once, and it fetches the rest of itself")

    def _get(self, what: str, fn, ok_words: str) -> None:
        if self._busy or self._demo:
            return
        self._busy = what
        self.changed.emit()

        def work():
            try:
                got, why = fn(), ""
            except Exception as err:                    # noqa: BLE001  (network, a broken download: said, not raised)
                got, why = "", str(getattr(err, "reason", "") or err)

            def done():
                self._busy = ""
                self._read_tools()
                self.changed.emit()
                if why:
                    self.said.emit(f"{what} wasn't fetched: {why}", True)
                else:
                    self.said.emit(f"{ok_words} ({got}).", False)
                    threading.Thread(target=self._versions, daemon=True).start()
            self._back.emit(done)
        threading.Thread(target=work, daemon=True).start()

    @Slot()
    def signInItch(self) -> None:
        b = self._tools.get("butler")
        if b:
            self.wantsTerminal.emit(f"{_q(b)} login")
            self.said.emit("butler opens your browser: sign in to itch.io there, then come back.", False)

    @Slot()
    def signInSteam(self) -> None:
        s, login = self._tools.get("steamcmd"), self._tools.get("login")
        if not s or not login:
            self.said.emit("Put the Steam account that uploads first.", True)
            return
        self.wantsTerminal.emit(f"{_q(s)} +login {_q(login)} +quit")
        self.said.emit("Type the password and the Steam Guard code in the terminal: steamcmd remembers you after that.", False)

    @Slot()
    def signedIn(self) -> None:
        """Look again at who's signed in (after the terminal's done)."""
        self._read_tools()
        self.changed.emit()

    # ------------------------------------------------------------------ shipping
    @Slot(str)
    def ship(self, to: str) -> None:
        if to not in ("itch", "steam", "all", "check"):
            return
        self.setNext(self._version, self._notes, self._tag)
        self.wantsTask.emit(f"ship:{to}")

    def _demo_fill(self) -> None:
        now = time.time()
        self._cfg = {"exclude": list(ship.EXCLUDE),
                     "itch": {"project": "fjordworks/atelier", "channels": [{"folder": "build/windows", "channel": "windows"}, {"folder": "build/linux", "channel": "linux"}]},
                     "steam": {"app": "2481730", "branch": "beta", "depots": [{"folder": "build/windows", "depot": "2481731"}, {"folder": "build/linux", "depot": "2481732"}]}}
        self._tools = {"butler": "/home/astrid/.local/share/huginn/tools/butler/butler", "butlerVersion": "v15.24.0, built on Jun 12 2026", "itchSignedIn": True,
                       "steamcmd": "/home/astrid/.local/share/huginn/tools/steamcmd/steamcmd.sh", "login": "fjordworks_builds", "steamSignedIn": True, "sdk": ""}
        self._version = "0.9.2"
        self._notes = "- Fix the bridge on the north shore dropping out after the second checkpoint\n- Controller prompts follow the controller in use\n- Text in menus is larger on small screens"
        self._suggest = [{"folder": "build/windows", "platform": "windows", "from": "Godot: Windows Desktop", "there": True},
                         {"folder": "build/linux", "platform": "linux", "from": "Godot: Linux", "there": True}]
        self._hist = [{"when": int(now - 86400 * 3), "whenWords": when_words(now - 86400 * 3), "version": "0.9.1", "commit": "4be71c2",
                       "results": [{"to": "itch", "ok": True, "words": "itch.io fjordworks/atelier:windows: up, build 1083321, processing on itch.io"},
                                   {"to": "itch", "ok": True, "words": "itch.io fjordworks/atelier:linux: up, build 1083322, processing on itch.io"},
                                   {"to": "steam", "ok": True, "words": "Steam app 2481730: up as build 16204411, live on beta"}]}]


def _q(text: str) -> str:
    import shlex
    return shlex.quote(text)
