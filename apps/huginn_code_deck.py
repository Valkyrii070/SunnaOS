"""Forge's Steam Decks (Backend.decks): pairing one, seeing which are there and what they're showing, and the run on
one going now. The work itself is huginn_remote_deck.py's; this is the window's side of it.

Pairing a Deck: its address and user (deck), then either Forge's own key, put on the Deck with ssh-copy-id in
Forge's terminal (you type the Deck's password there, once), or "I already reach it over SSH" (your own settings).
Forge then tries the Deck every couple of seconds until it lets Forge in, says what it is, and keeps it.
"""
from __future__ import annotations

import re
import threading
import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import huginn_remote_deck as rd

HOST = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-_%:\[\]]{0,252}$")
USER = re.compile(r"^[a-z_][a-z0-9_.\-]{0,31}$")
PAIR_FOR = 240                                          # seconds Forge waits for the password to be typed


class DeckSide(QObject):
    changed = Signal()
    said = Signal(str, bool)
    wantsTerminal = Signal(str)                           # ssh-copy-id, for you to type the Deck's password into
    _done = Signal(object)

    def __init__(self, code, parent=None):
        super().__init__(parent)
        self._code = code
        self._status = {}                                   # name → {state: checking|ok|off, text, mode}
        self._pairing = None                                # {host, user, port, own, since, trying}
        self._done.connect(lambda fn: fn())
        self._poll = QTimer(self, interval=2500)
        self._poll.timeout.connect(self._try_pairing)

    # ---- what the sheet shows
    def _decks(self) -> list:
        out = []
        for d in rd.load():
            st = self._status.get(d["name"], {})
            out.append({"name": d["name"], "host": d["host"], "user": d.get("user", "deck"), "port": d.get("port", 22), "own": bool(d.get("own")),
                        "default": bool(d.get("default")), "what": d.get("what") or d.get("model") or "", "state": st.get("state", ""),
                        "text": st.get("text", ""), "mode": st.get("mode", "")})
        return out

    decks = Property("QVariantList", _decks, notify=changed)

    def _pairing_view(self) -> dict:
        p = self._pairing
        if not p:
            return {}
        return {"host": p["host"], "user": p["user"], "own": p["own"], "text": p.get("text", ""), "seconds": int(time.time() - p["since"])}

    pairing = Property("QVariantMap", _pairing_view, notify=changed)

    def _running(self) -> dict:
        run = rd.active_run(self._code._root) if self._code._root else None
        return {"deck": run.get("deck", ""), "host": run.get("host", ""), "build": bool(run.get("build"))} if run else {}

    running = Property("QVariantMap", _running, notify=changed)

    # ---- pairing
    @Slot(str, str, int, bool)
    def pair(self, host: str, user: str, port: int, own: bool) -> None:
        host, user = host.strip(), (user or "deck").strip()
        if not HOST.match(host or ""):
            self.said.emit("That address doesn't look right: steamdeck.local, or the Deck's IP address (Settings › Internet on the Deck).", True)
            return
        if not USER.match(user):
            self.said.emit("That user name doesn't look right (on a Steam Deck it's deck).", True)
            return
        port = int(port or 22)
        self._pairing = {"host": host, "user": user, "port": port, "own": bool(own), "since": time.time(), "trying": False,
                         "text": f"Looking for {host}…"}
        self.changed.emit()

        def work():
            if not rd.reachable(host, port, 4):
                why = (f"{host} doesn't answer on port {port}. On the Deck, in Desktop Mode, open Konsole and type: sudo systemctl enable --now sshd "
                       "(after passwd, if the deck user has no password yet). Both need to be on the same network.")
                self._done.emit(lambda: self._pair_failed(why))
                return
            if own:
                self._done.emit(self._try_pairing)
                return
            try:
                rd.keypair()
            except rd.DeckError as e:
                why = str(e)
                self._done.emit(lambda: self._pair_failed(why))
                return
            self._done.emit(lambda: self._copy_key(host, user, port))
        threading.Thread(target=work, daemon=True).start()

    def _copy_key(self, host: str, user: str, port: int) -> None:
        if not self._pairing:
            return
        self._pairing["text"] = f"Type the password of {user} on the Deck in the terminal below. Forge waits for it."
        self.wantsTerminal.emit(rd.copy_id_command(host, user, port))
        self._poll.start()
        self.changed.emit()

    def _try_pairing(self) -> None:
        p = self._pairing
        if not p:
            return
        if time.time() - p["since"] > PAIR_FOR:              # (looked at first: a probe that never came back doesn't keep it waiting)
            self._pair_failed(f"{p['host']} didn't let Forge in. Was the password typed in the terminal? Pair it again to try once more.")
            return
        if p["trying"]:
            return
        p["trying"] = True
        deck = rd.entry(p["host"], p["user"], p["port"], p["own"])

        def work():
            try:
                info = rd.probe(deck, timeout=12)
            except (rd.DeckError, OSError, ValueError, KeyError) as e:   # (a Deck that lets the connection in and never answers)
                info = {"ok": False, "why": str(e)}
            self._done.emit(lambda: self._tried(deck, info))
        threading.Thread(target=work, daemon=True).start()

    def _tried(self, deck: dict, info: dict) -> None:
        p = self._pairing
        if not p:
            return
        p["trying"] = False
        if not info.get("ok"):
            if p["own"]:
                self._pair_failed(info.get("why") or "It didn't answer.")
            elif not self._poll.isActive():
                self._poll.start()
            return
        self._poll.stop()
        self._pairing = None
        name = (info.get("host") or deck["name"]).strip() or deck["name"]
        if any(d["name"] == name and d["host"] != deck["host"] for d in rd.load()):
            name = f"{name} ({deck['host']})"
        deck = dict(deck, name=name, what=info.get("what", ""), model=info.get("model", ""), os=info.get("os", ""))
        rd.remember(deck)
        self._status[name] = self._status_of(info)
        self.said.emit(f"Paired with {name}: {info.get('what')}." + ("" if info.get("steamos") else " (It isn't a Steam Deck, but Forge runs games on it the same way.)"),
                       False)
        build = getattr(self._code, "_build", None)
        if build is not None:
            build.refresh()                                 # (its Run on the Steam Deck tasks)
        self.changed.emit()

    def _pair_failed(self, why: str) -> None:
        self._poll.stop()
        self._pairing = None
        self.said.emit(why, True)
        self.changed.emit()

    @Slot()
    def cancelPairing(self) -> None:
        self._poll.stop()
        self._pairing = None
        self.changed.emit()

    # ---- the Decks known
    @staticmethod
    def _status_of(info: dict) -> dict:
        if not info.get("ok"):
            return {"state": "off", "text": info.get("why", ""), "mode": ""}
        mode = info.get("mode", "")
        text = {"desktop": "Ready: in Desktop Mode", "game": "In Game Mode: switch it to Desktop Mode to run a game from Forge",
                "none": "On, but nobody's signed in on its screen"}.get(mode, "Ready")
        return {"state": "ok", "text": text, "mode": mode}

    @Slot()
    def checkAll(self) -> None:
        for d in rd.load():
            self.check(d["name"])

    @Slot(str)
    def check(self, name: str) -> None:
        deck = rd.find(name)
        if deck is None:
            return
        self._status[name] = {"state": "checking", "text": "Checking…", "mode": ""}
        self.changed.emit()

        def work():
            try:
                info = rd.probe(deck, timeout=15) if rd.reachable(deck["host"], deck.get("port", 22), 3) else {"ok": False, "why": rd.plain_why("timed out", deck)}
            except (rd.DeckError, OSError, ValueError, KeyError) as e:
                info = {"ok": False, "why": str(e)}
            self._done.emit(lambda: self._checked(name, info))
        threading.Thread(target=work, daemon=True).start()

    def _checked(self, name: str, info: dict) -> None:
        self._status[name] = self._status_of(info)
        self.changed.emit()

    @Slot(str)
    def makeDefault(self, name: str) -> None:
        rd.make_default(name)
        build = getattr(self._code, "_build", None)
        if build is not None:
            build.refresh()
        self.changed.emit()

    @Slot(str)
    def forget(self, name: str) -> None:
        rd.forget(name)
        self._status.pop(name, None)
        build = getattr(self._code, "_build", None)
        if build is not None:
            build.refresh()
        self.said.emit(f"Forgot {name}. Forge's key is still on it until you remove it there (~/.ssh/authorized_keys, the line ending “{rd.KEY_COMMENT}”).", False)
        self.changed.emit()

    @Slot()
    def stop(self) -> None:
        """The run on the Deck stops when the task does (Build's Stop)."""
        build = getattr(self._code, "_build", None)
        if build is not None:
            build.stop()
