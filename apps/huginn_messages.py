"""Messages: one inbox for your chats. Your phone's texts come in through Phone's link (KDE Connect, with the phone
paired in Phone): its conversations, read and answered here, sent from the phone, no account needed. A Matrix account
(Matrix is the open network anyone can run a server for; matrix.org is the biggest one) brings Matrix chats, and
Signal, Telegram, WhatsApp and others join it through bridges on that server (the mautrix bridges: each chat there is
a Matrix room the bridge keeps in step). Each chat says which service it's on, and the strip can show one service at a
time. Connecting a service is a chat with its bridge's bot ("login"), which asks for what that service needs (a code,
a QR code to scan in the phone app). Discord isn't offered: its rules don't allow programs to use a person's account.

Conversations are end-to-end encrypted when python3-olm is installed (it is, in Huginn OS): new chats are made
encrypted: only the devices of the people in the chat get the keys. Those devices aren't verified yet (no emoji
check), so a device added to someone's account gets them too: the chat says so. The sign-in token and the
key that locks this device's encryption store are kept in the shared vault, next to Passwords and Mail; the password
itself isn't kept. The Matrix work is done by matrix-nio (python3-matrix-nio) on a thread of its own.

Not yet: verifying devices with emoji, reading old encrypted messages from before this device signed in (they need
the other device's key backup), calls."""
import asyncio
import contextlib
import datetime as dt
import json
import mimetypes
import os
import re
import secrets
import shutil
import stat
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

from PySide6.QtCore import Property, QObject, QStandardPaths, QTimer, QUrl, Signal, Slot

HOME = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "huginn" / "messages"
DRAWER = "matrix"
OLD_KEY = "locked-with-the-old-key"        # in an encryption store that is to be moved aside once its new key is in the vault
KEY_RETRY = 60_000                         # ms until a key that couldn't be saved is tried again
FILE_LIMIT = 100 * 1024 * 1024
RECEIVE_LIMIT = 512 * 1024 * 1024        # a file received is downloaded only up to this (it's held in memory to decrypt)

# The services a chat can be on: Matrix itself, or one bridged in. Each bridge's bot and its people's addresses are the
# mautrix bridges' (@telegrambot, @telegram_123…); a bridged room also says which bridge it is in its state (m.bridge,
# or uk.half-shot.bridge as the bridges wrote it first).
NETWORKS = {
    "texts": {"name": "Texts", "colour": "#34C759", "bot": "", "people": (), "mark": "✉"},                   # the phone's, through Phone's link
    "matrix": {"name": "Matrix", "colour": "#0DBD8B", "bot": "", "people": ()},
    "signal": {"name": "Signal", "colour": "#3A76F0", "bot": "signalbot", "people": ("signal_",)},
    "telegram": {"name": "Telegram", "colour": "#2AABEE", "bot": "telegrambot", "people": ("telegram_",)},
    "whatsapp": {"name": "WhatsApp", "colour": "#25D366", "bot": "whatsappbot", "people": ("whatsapp_",)},
    "gmessages": {"name": "Google Messages", "colour": "#1A73E8", "bot": "gmessagesbot", "people": ("gmessages_",)},
    "instagram": {"name": "Instagram", "colour": "#E1306C", "bot": "instagrambot", "people": ("instagram_",)},
    "messenger": {"name": "Messenger", "colour": "#0084FF", "bot": "facebookbot", "people": ("facebook_", "messenger_")},
    "slack": {"name": "Slack", "colour": "#611F69", "bot": "slackbot", "people": ("slack_",)},
}
BRIDGE_ALIASES = {"facebook": "messenger", "meta": "messenger", "googlechat": "gmessages", "gmessages": "gmessages"}
# What each service's bridge asks for when you connect, said before the chat with its bot opens
CONNECT_NOTE = {
    "texts": "Your phone's texts come in once the phone is paired in Bifrost, the phone link (with the free KDE Connect app on it), and KDE Connect "
             "may read and send its texts. They're sent from the phone, as it would.",
    "telegram": "Telegram sends a code to your Telegram app; type it into the chat with the bridge.",
    "signal": "Scan the QR code the bridge sends with Signal on your phone (Settings › Linked devices).",
    "whatsapp": "Scan the QR code the bridge sends with WhatsApp on your phone (Linked devices).",
    "instagram": "The bridge asks for your Instagram sign-in.",
    "messenger": "The bridge asks for your Facebook sign-in.",
    "slack": "The bridge asks you to sign in to your Slack workspace.",
    "gmessages": "For RCS chats too: scan the QR code with Google Messages on your phone (Device pairing).",
}


# ---------------------------------------------------------------------------------------------- the phone's texts
PHONE_DEST, PHONE_PATH, PHONE_IFACE = "org.huginn.Phone", "/org/huginn/Phone", "org.huginn.Phone"
PHONE_LIKE = re.compile(r"^\+?[0-9][0-9 ()\-.]{2,24}$")


def digits(number: str) -> str:
    return re.sub(r"\D", "", number or "")


def same_number(a: str, b: str) -> bool:
    """Two ways of writing one phone number (with or without the country code, spaces, dashes)."""
    da, db = digits(a), digits(b)
    if not da or not db:
        return False
    n = min(len(da), len(db), 9)
    return n >= 6 and da[-n:] == db[-n:]


class ContactNames:
    """Names for phone numbers, from Contacts (its .vcf), read again when it changes."""

    def __init__(self, file: Path = None):
        self._file = file or Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "huginn" / "contacts.vcf"
        self._stamp, self._pairs = None, []

    def name(self, number: str) -> str:
        try:
            st = self._file.stat()
            stamp = (st.st_mtime_ns, st.st_size)
        except OSError:
            stamp = None
        if stamp != self._stamp:
            self._stamp, self._pairs = stamp, []
            if stamp:
                try:
                    from huginn_more import read_vcards
                    for card in read_vcards(self._file.read_text(encoding="utf-8", errors="replace")):
                        who = card.get("name") or " ".join(x for x in (card.get("given"), card.get("family")) if x)
                        self._pairs += [(ph.get("value", ""), who) for ph in card.get("phones", []) if who]
                except Exception:                                   # noqa: BLE001  (an odd file: numbers stay numbers)
                    self._pairs = []
        return next((who for num, who in self._pairs if same_number(num, number)), "")


class PhoneTexts:
    """The texts Phone's link (huginn-phoned) has from the paired phones, asked for over D-Bus, and its word when they
    change. `on_change` is called (on Qt's thread) when there's something new."""

    def __init__(self, on_change, demo: bool = False):
        self._on_change, self._demo = on_change, demo
        self.data = {}
        self._bus = None
        if demo:
            self.data = demo_texts()
            return
        try:
            from gi.repository import Gio
            self._Gio = Gio
            self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            for sig in ("TextsChanged", "Changed"):
                self._bus.signal_subscribe(PHONE_DEST, PHONE_IFACE, sig, PHONE_PATH, None, Gio.DBusSignalFlags.NONE,
                                           lambda *_a: QTimer.singleShot(0, self.read))
        except Exception:                                          # noqa: BLE001  (no session bus, no GObject: no texts)
            self._bus = None
        self.read()

    def _call(self, method: str, args=None, sig: str = None, timeout: int = 3000):
        from gi.repository import GLib
        reply = self._bus.call_sync(PHONE_DEST, PHONE_PATH, PHONE_IFACE, method, GLib.Variant(sig, args) if sig else None, None,
                                    self._Gio.DBusCallFlags.NO_AUTO_START, timeout, None)
        return reply.unpack()

    def read(self) -> None:
        if self._bus is None:
            return
        try:
            data = json.loads(self._call("Texts")[0] or "{}")
        except Exception:                                          # noqa: BLE001  (Phone's link not running)
            data = {}
        if data != self.data:
            self.data = data if isinstance(data, dict) else {}
            self._on_change()

    def ask(self, device: str, thread: int) -> None:
        if self._bus is None:
            return
        try:
            self._call("AskTexts", (device, int(thread)), "(sx)")
        except Exception:                                          # noqa: BLE001
            pass

    def send(self, device: str, number: str, text: str) -> tuple:
        if self._demo:
            return True, "Sent."
        if self._bus is None:
            return False, "Bifrost's link isn't running."
        try:
            ok, msg = self._call("SendSms", (device, number, text), "(sss)", 15000)
            return bool(ok), str(msg)
        except Exception as err:                                   # noqa: BLE001
            return False, f"Bifrost's link didn't answer ({type(err).__name__})."


def demo_texts() -> dict:
    now = int(time.time() * 1000)
    m = lambda i, body, mins, mine=False, read=True, frm="+46701234567": {"id": i, "body": body, "date": now - mins * 60000, "mine": mine, "read": read,  # noqa: E731
                                                                       "from": "" if mine else frm}
    return {"pixel": {"name": "Astrid's Pixel", "here": True, "threads": [
        {"id": 41, "addresses": ["+46701234567"], "messages": [m(1, "Your table for two is booked for Friday at 7", 400, frm="+46701234567"),
                                                               m(2, "Thanks! See you then", 395, mine=True)]},
        {"id": 42, "addresses": ["+17185550142"], "messages": [m(3, "Landed! Grabbing my bag", 12, frm="+17185550142"),
                                                               m(4, "I'm parked by door 3", 10, mine=True),
                                                               m(5, "On my way out now", 2, read=False, frm="+17185550142")]}]}}



def network_of(users, bridge: str = "", me: str = "") -> str:
    """Which service a chat is on: what its bridge state says, else what its people's addresses say."""
    b = BRIDGE_ALIASES.get(bridge, bridge)
    if b in NETWORKS:
        return b
    for u in users:
        if u == me or not u.startswith("@"):
            continue
        local = u[1:].split(":", 1)[0].lower()
        for key, n in NETWORKS.items():
            if n["bot"] and (local == n["bot"] or local.startswith(n["people"])):
                return key
    return "matrix"

import importlib.util

HAVE_NIO = importlib.util.find_spec("nio") is not None
ENCRYPTION_ENABLED = HAVE_NIO and importlib.util.find_spec("olm") is not None     # how nio.crypto itself decides


class _LateNio:
    """matrix-nio, imported the first time Messages talks to a server: it takes over half a second, which Messages
    opened with no account (or before the first sync) shouldn't wait for."""
    def __getattr__(self, name):
        global nio
        import nio as real
        nio = real
        return getattr(real, name)


nio = _LateNio() if HAVE_NIO else None


def server_of(user: str) -> str:
    m = re.fullmatch(r"@?[^:@\s]+:([A-Za-z0-9.\-]+(?::\d+)?)", user.strip())
    return m.group(1) if m else ""


def secure_url(url: str) -> bool:
    """https://, or http:// to this computer only (a server being tried out): the password and the token never travel
    in the clear (an http:// homeserver, typed or from a server's .well-known, was taken as it came)."""
    u = urllib.parse.urlsplit(url.strip())
    return u.scheme == "https" or (u.scheme == "http" and (u.hostname or "") in ("localhost", "127.0.0.1", "::1"))


def find_homeserver(server: str) -> str:
    """Where a Matrix server's client API lives: its .well-known says, or it is the server itself."""
    if re.match(r"https?://", server):
        return server.rstrip("/") if secure_url(server) else ""
    try:
        req = urllib.request.Request(f"https://{server}/.well-known/matrix/client", headers={"Accept": "application/json", "User-Agent": "Sunna Messages"})
        with urllib.request.urlopen(req, timeout=10) as r:
            base = json.loads(r.read(100_000)).get("m.homeserver", {}).get("base_url", "")
            if secure_url(base):                                # (an http:// one sent the password in the clear)
                return base.rstrip("/")
    except (OSError, ValueError, AttributeError):
        pass
    return f"https://{server}"


def initials(name: str) -> str:
    words = [w for w in re.split(r"[\s@:._-]+", name) if w]
    return ((words[0][0] + (words[1][0] if len(words) > 1 else "")) if words else "?").upper()


def stamp_words(ms: int, now: float = None) -> str:
    when = dt.datetime.fromtimestamp(ms / 1000)
    today = dt.date.fromtimestamp(now or time.time())
    if when.date() == today:
        return when.strftime("%H:%M")
    if (today - when.date()).days < 7:
        return when.strftime("%a %H:%M")
    return when.strftime("%-d %b")


class KeyNotKept(Exception):
    """The encryption store's key couldn't be saved, so nothing was replaced and no syncing was started."""


class Messages(QObject):
    changed = Signal()
    said = Signal(str, bool)
    shown = Signal()
    _back = Signal(object)

    def __init__(self, demo: bool = False, vault_file: Path = None):
        super().__init__()
        self._back.connect(lambda fn: fn())
        self._demo = demo
        self._state, self._why = "start", ""                   # start | signin | locked | connecting | ready | broken
        self._me, self._client, self._loop, self._thread = "", None, None, None
        self._rooms, self._invites, self._timeline, self._prev = {}, {}, {}, {}
        self._secret_ids = set()                                # rooms seen encrypted: nothing is ever sent to them in the clear
        self._open, self._query, self._busy = "", "", ""
        self._bridges = {}                                      # room → the bridge its state names (m.bridge)
        self._names = ContactNames()
        self._texts_read = {}                                   # text chat → its newest message seen here (read on the phone too, later)
        self._sending = {}                                      # text chat → texts sent from here, until the phone has them
        self._new_texts = {}                                    # "sms:<device>:new:<number>" → the number, before the phone has a thread
        self._only = ""                                         # the strip showing one service ("" all of them)
        self._prefs = {"stay": True, "preview": False}
        self._badge = -1
        self._focused = True
        self._texts = PhoneTexts(self._texts_moved, demo)
        if demo:
            self._demo_fill()
            return
        import huginn_vault as hv
        self._hv = hv
        self._vault = hv.VaultFile(vault_file)
        self._session = hv.Session(self._vault)
        self._load_prefs()
        if not HAVE_NIO:
            self._state, self._why = "broken", "Messages needs matrix-nio (python3-matrix-nio), which isn't installed."
            return
        QTimer.singleShot(0, self._begin)

    @staticmethod
    def stay_wanted() -> bool:
        try:
            return bool(json.loads((HOME / "prefs.json").read_text(encoding="utf-8")).get("stay", True))
        except (OSError, ValueError):
            return True

    # ---- preferences (not secret)
    def _load_prefs(self) -> None:
        try:
            self._prefs.update(json.loads((HOME / "prefs.json").read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass

    def _save_prefs(self) -> None:
        HOME.mkdir(parents=True, exist_ok=True)
        (HOME / "prefs.json").write_text(json.dumps(self._prefs), encoding="utf-8")

    # ---- the account, from the vault
    def _begin(self) -> None:
        if not self._vault.exists():
            self._state = "signin"
        elif self._vault.locked() and not self._session.try_unlock():
            self._state = "locked" if (HOME / "signed-in").exists() else "signin"
        else:
            self._restore()
        self.changed.emit()

    @Slot(str, result=str)
    def unlock(self, master: str) -> str:
        try:
            self._vault.unlock(master)
        except self._hv.WrongPassword as err:
            return str(err)
        except (self._hv.VaultError, OSError) as err:
            return str(err)
        self._session.unlocked()
        self._restore()
        self.changed.emit()
        return ""

    def _restore(self) -> None:
        acct = self._vault.secret(DRAWER, "account") if not self._vault.locked() else None
        if not acct:
            self._state = "signin"
            return
        self._start_client(acct)

    def _start_client(self, acct: dict) -> None:
        self._me = acct["user_id"]
        self._state = "connecting"
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._thread.start()
        self._run(self._connect(acct, self._vault.key()), self._stopped)

    def _stopped(self, result) -> None:
        """The connection came to an end by itself (signed out elsewhere, which says so itself, or an error)."""
        if not isinstance(result, Exception):
            return
        if self._loop:
            self._loop.call_soon_threadsafe(self._loop.stop)
        self._client, self._loop = None, None
        if isinstance(result, KeyNotKept):
            why = str(result)
            QTimer.singleShot(KEY_RETRY, self._try_key_again)
        else:
            why = f"Your chats couldn't be opened ({result or type(result).__name__}). Nothing was removed. Quit Messages and open it again to try once more."
        told = self._why == why
        self._set("broken", why)
        if not told:
            self.said.emit(why, True)

    def _try_key_again(self) -> None:
        if self._state == "broken" and self._loop is None and not self._vault.locked():
            self._vault.refresh()
            acct = self._vault.secret(DRAWER, "account")
            if acct:
                why = self._why
                self._start_client(acct)
                self._why = why                                     # (still what's on the screen, until it works)

    def _save_account(self, acct: dict, key: bytes) -> None:
        """Put the account in the vault and read it back from the disk: raises VaultError or OSError unless it's really
        there. Through a VaultFile of its own, so it can run off the screen's thread, and an account that couldn't be
        saved isn't left in memory for a later save to write."""
        vault = self._hv.VaultFile(self._vault.path)
        vault.adopt(key)
        vault.set_secret(DRAWER, "account", acct)
        there = self._hv.VaultFile(self._vault.path)
        there.adopt(key)
        if there.secret(DRAWER, "account") != acct:
            raise self._hv.VaultError("The vault doesn't have it after saving.")

    def _new_key(self, acct: dict, store: Path, key: bytes) -> dict:
        """An account saved without a key of its own gets one. Its store is marked first, then the key is saved and
        checked, and only then is the store moved aside (_set_old_store_aside): stopped at any point in between, the
        next start finds either the old store and no key, or the key and a marked store."""
        fixed = dict(acct, pickle=secrets.token_urlsafe(24))
        try:
            if any(store.iterdir()):
                (store / OLD_KEY).touch(mode=0o600)
            self._save_account(fixed, key)
        except (self._hv.VaultError, OSError) as err:
            raise KeyNotKept("The key for your encrypted chats couldn't be saved in your vault, so Messages hasn't connected and your chats on this "
                             f"computer were left as they were ({err}). It tries again every minute.") from err
        return fixed

    @staticmethod
    def _set_old_store_aside(store: Path) -> None:
        if (store / OLD_KEY).exists():
            os.replace(store, HOME / f"store-unsafe-{int(time.time())}-{secrets.token_hex(2)}")
            store.mkdir(mode=0o700)

    def _run(self, coro, then=None):
        """Run a coroutine on the Matrix thread; `then(result)` comes back on the screen's thread."""
        if not self._loop:
            return
        fut = asyncio.run_coroutine_threadsafe(coro, self._loop)

        def done(f):
            try:
                result = f.result()
            except Exception as err:                               # every failure becomes something the screen can say
                result = err
            if then:
                self._back.emit(lambda: then(result))
        fut.add_done_callback(done)

    async def _connect(self, acct: dict, key: bytes) -> None:
        store = HOME / "store"
        store.mkdir(parents=True, exist_ok=True)
        os.chmod(store, 0o700)
        # never a key everyone knows: an account saved without one gets its own (its old store, locked with the well-known
        # "huginn", is moved aside; this device's encryption keys start again)
        if not acct.get("pickle"):
            acct = self._new_key(acct, store, key)
        self._set_old_store_aside(store)
        config = nio.AsyncClientConfig(store_sync_tokens=False, encryption_enabled=ENCRYPTION_ENABLED, pickle_key=acct["pickle"])
        client = nio.AsyncClient(acct["homeserver"], acct["user_id"], device_id=acct["device_id"], store_path=str(store), config=config)
        client.restore_login(acct["user_id"], acct["device_id"], acct["access_token"])
        self._client = client
        client.add_event_callback(self._on_event, (nio.RoomMessage, nio.MegolmEvent))
        client.add_event_callback(self._on_invite, (nio.InviteMemberEvent,))
        client.add_event_callback(self._on_unknown, (nio.UnknownEvent,))
        first = True
        while True:
            try:
                resp = await client.sync(timeout=30000, full_state=first, sync_filter={"room": {"timeline": {"limit": 40}}, "presence": {"not_types": ["*"]}})
            except Exception as err:                                # network gone: wait and try again
                self._back.emit(lambda e=err: self._set("connecting", f"Can't reach the server ({e.__class__.__name__}). Trying again…"))
                await asyncio.sleep(8)
                continue
            if isinstance(resp, nio.SyncError):
                if resp.status_code in ("M_UNKNOWN_TOKEN", "M_MISSING_TOKEN"):
                    self._back.emit(lambda: self._signed_out_elsewhere())
                    return
                await asyncio.sleep(8)
                continue
            first = False
            await self._on_sync(resp)                               # nio only runs response callbacks in sync_forever
            if ENCRYPTION_ENABLED:
                try:
                    if client.should_upload_keys:
                        await client.keys_upload()
                    if client.should_query_keys:
                        await client.keys_query()
                    if client.should_claim_keys:
                        await client.keys_claim(client.get_users_for_key_claiming())
                    await client.send_to_device_messages()
                except Exception:
                    pass

    def _set(self, state: str, why: str = "") -> None:
        self._state, self._why = state, why
        self.changed.emit()

    def _signed_out_elsewhere(self) -> None:
        why = self._forget_account()
        self._set("signin", " ".join(x for x in ("You were signed out (from another device, or the session ended). Sign in again.", why) if x))

    # ---- what arrives
    def _item(self, room, event) -> dict:
        """One message as the screen shows it."""
        e = {"id": event.event_id, "sender": event.sender, "name": room.user_name(event.sender) or event.sender, "mine": event.sender == self._me,
             "ts": event.server_timestamp, "time": stamp_words(event.server_timestamp), "kind": "text", "body": "", "file": None}
        if isinstance(event, nio.MegolmEvent):
            e.update(kind="locked", body="This message can't be read on this device: it was sent before you signed in here, or its key hasn't arrived yet.")
        elif isinstance(event, (nio.RoomMessageText, nio.RoomMessageNotice)):
            e["body"] = event.body
        elif isinstance(event, nio.RoomMessageEmote):
            e.update(kind="emote", body=event.body)
        elif isinstance(event, (nio.RoomMessageMedia, nio.RoomEncryptedMedia)):
            src = event.source.get("content", {})
            e.update(kind="image" if isinstance(event, (nio.RoomMessageImage, nio.RoomEncryptedImage)) else "file", body=event.body,
                     file={"url": getattr(event, "url", ""), "name": event.body, "size": (src.get("info") or {}).get("size", 0), "key": getattr(event, "key", None),
                           "hash": (getattr(event, "hashes", None) or {}).get("sha256"), "iv": getattr(event, "iv", None)})
        else:
            e["body"] = getattr(event, "body", "") or ""
        return e

    async def _on_event(self, room, event) -> None:
        item = self._item(room, event)
        rid = room.room_id
        self._back.emit(lambda: self._arrived(rid, item))

    def _arrived(self, rid: str, item: dict) -> None:
        rows = self._timeline.setdefault(rid, [])
        if any(r["id"] == item["id"] for r in rows):
            return
        rows.append(item)
        rows.sort(key=lambda r: r["ts"])
        del rows[:-600]
        fresh = time.time() * 1000 - item["ts"] < 120_000
        if fresh and not item["mine"] and (rid != self._open or not self._focused) and self._state == "ready":
            room = self._client.rooms.get(rid) if self._client else None
            self._notify(room.display_name if room else "Messages", item)
        if rid == self._open and self._focused and not item["mine"]:
            self._read(rid, item["id"])
        self.changed.emit()

    async def _on_unknown(self, room, event) -> None:
        """A bridge's state in a room (m.bridge): which service it's on."""
        if getattr(event, "type", "") in ("m.bridge", "uk.half-shot.bridge"):
            proto = ((getattr(event, "source", {}) or {}).get("content") or {}).get("protocol") or {}
            if isinstance(proto, dict) and proto.get("id"):
                self._bridges[room.room_id] = str(proto["id"]).lower()

    async def _on_invite(self, room, event) -> None:
        self._back.emit(self.changed.emit)

    async def _on_sync(self, resp) -> None:
        prev = {rid: info.timeline.prev_batch for rid, info in resp.rooms.join.items()}
        self._back.emit(lambda: self._synced(prev))

    def _synced(self, prev: dict) -> None:
        for rid, token in prev.items():
            self._prev.setdefault(rid, token)
        if self._state != "ready":
            self._set("ready", "")
        self._write_badge()
        self.changed.emit()

    def _notify(self, title: str, item: dict) -> None:
        if not shutil.which("notify-send"):
            return
        body = (item["body"][:140] if self._prefs.get("preview") and item["kind"] in ("text", "emote") else "New message")
        subprocess.Popen(["notify-send", "--app-name=Messages", "--icon=huginn-messages", f"{item['name']} · {title}" if item["name"] != title else title, body],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _unread_total(self) -> int:
        if not self._client:
            return 0
        return sum(r.unread_notifications for r in self._client.rooms.values()) + len(self._client.invited_rooms)

    def _write_badge(self) -> None:
        base = os.environ.get("XDG_RUNTIME_DIR")
        n = self._unread_total()
        if self._demo or not base or n == self._badge:
            return
        self._badge = n
        folder = Path(base) / "huginn" / "badges"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if n:
                import huginn_store
                huginn_store.write_text(folder / "messages", str(n), mode=None, encoding="ascii")
            else:
                (folder / "messages").unlink(missing_ok=True)
        except OSError:
            pass

    # ---- what QML sees
    def _demo_fill(self) -> None:
        now = int(time.time() * 1000)
        self._me = "@val:huginn.example"
        people = [("!r1", "Ingrid Solberg", "@ingrid:matrix.example", True, 0), ("!r2", "Book club", "", True, 3), ("!r3", "Magnus", "@telegram_48151623:huginn.example", True, 1),
                  ("!r4", "Desk crew", "", False, 0), ("!r5", "Mum", "@signal_5f1c2a:huginn.example", True, 0)]
        lines = {"!r1": [("@ingrid:matrix.example", "Are you still up for the ferry on Saturday?", 95), ("@val:huginn.example", "Yes! The 9:40 one?", 90), ("@ingrid:matrix.example", "Perfect. I'll bring coffee ☕", 88),
                         ("@val:huginn.example", "I'll bring the cinnamon buns then", 30), ("@ingrid:matrix.example", "Deal. See you at the pier", 4)],
                 "!r2": [("@sigrid:x.example", "Chapter nine was something else", 300), ("@tor:x.example", "No spoilers, I'm on six", 200), ("@sigrid:x.example", "Fine 🙊", 180)],
                 "!r3": [("@magnus:huginn.example", "Sent you the photos from the trip", 60)], "!r4": [("@val:huginn.example", "Moved the meeting to Thursday", 3000)], "!r5": [("@mum:matrix.example", "Call me when you can x", 9000)]}
        for rid, name, peer, enc, unread in people:
            self._rooms[rid] = {"id": rid, "name": name, "peer": peer, "encrypted": enc, "unread": unread, "members": 2 if peer else 6,
                                "network": network_of([peer]) if peer else ("signal" if rid == "!r4" else "matrix")}
            self._timeline[rid] = [{"id": f"{rid}{i}", "sender": s, "name": s.split(":")[0].lstrip("@").title() if s != self._me else "You", "mine": s == self._me,
                                    "ts": now - m * 60000, "time": stamp_words(now - m * 60000), "kind": "text", "body": b, "file": None} for i, (s, b, m) in enumerate(lines[rid])]
        self._timeline["!r3"].append({"id": "!r3img", "sender": "@magnus:huginn.example", "name": "Magnus", "mine": False, "ts": now - 59 * 60000, "time": stamp_words(now - 59 * 60000),
                                      "kind": "file", "body": "Lofoten-photos.zip", "file": {"name": "Lofoten-photos.zip", "size": 48_200_000}})
        self._invites = {"!i1": {"id": "!i1", "name": "Northern lights watchers", "by": "Astrid"}}
        self._open, self._state = "!r1", "ready"

    def _room_face(self, room) -> dict:
        if self._demo:
            r = dict(room)
            last = self._timeline.get(r["id"], [{}])[-1]
            r.update(initials=initials(r["name"]), last=("You: " if last.get("mine") else "") + (last.get("body") or ""), when=last.get("time", ""), ts=last.get("ts", 0))
            return self._with_network(r)
        rows = self._timeline.get(room.room_id, [])
        last = rows[-1] if rows else {}
        peer = next((u for u in room.users if u != self._me), "") if room.member_count <= 2 else ""
        if room.encrypted:
            self._secret_ids.add(room.room_id)
        try:
            users = list(room.users)
        except RuntimeError:
            users = []
        return self._with_network({"id": room.room_id, "name": room.display_name or room.room_id, "initials": initials(room.display_name or "?"),
                                   "encrypted": room.encrypted, "unread": room.unread_notifications, "members": room.member_count, "peer": peer,
                                   "last": ("You: " if last.get("mine") else "") + (last.get("body") or "")[:80], "when": last.get("time", ""),
                                   "ts": last.get("ts", 0), "network": network_of(users, self._bridges.get(room.room_id, ""), self._me)})

    def _with_network(self, face: dict) -> dict:
        n = NETWORKS.get(face.get("network") or "matrix", NETWORKS["matrix"])
        face["networkName"], face["networkColour"], face["networkMark"] = n["name"], n["colour"], n.get("mark") or n["name"][:1]
        face["bridgeBot"] = any(n2["bot"] and face.get("peer", "")[1:].split(":")[0] == n2["bot"] for n2 in NETWORKS.values())
        return face

    def _client_rooms(self) -> list:
        """The rooms nio knows (it changes them on its own thread, so copy with care)."""
        for _ in range(5):
            try:
                return list(self._client.rooms.values()) if self._client else []
            except RuntimeError:
                time.sleep(0.01)
        return []

    def _all_faces(self) -> list:
        rooms = list(self._rooms.values()) if self._demo else self._client_rooms()
        return [self._room_face(r) for r in rooms] + self._text_faces()

    # ---- the phone's texts, as chats
    def _texts_moved(self) -> None:
        for rid, numbers in list(self._new_texts.items()):          # a new conversation, now on the phone: open that
            dev = rid.split(":")[1]
            hit = next((t for t in (self._texts.data.get(dev) or {}).get("threads", []) if len(t["addresses"]) == 1 and same_number(t["addresses"][0], numbers)), None)
            if hit:
                del self._new_texts[rid]
                if self._open == rid:
                    self._open = f"sms:{dev}:{hit['id']}"
        for rid, sent in list(self._sending.items()):               # sent from here: once the phone has it, it's the phone's
            thread = self._text_thread(rid)
            have = {m["body"] for m in (thread or {}).get("messages", []) if m.get("mine")}
            self._sending[rid] = [x for x in sent if x["body"] not in have]
        self.changed.emit()

    def _text_thread(self, rid: str):
        if not rid.startswith("sms:"):
            return None
        _, dev, tid = rid.split(":", 2)
        return next((t for t in (self._texts.data.get(dev) or {}).get("threads", []) if str(t["id"]) == tid), None)

    def _who(self, number: str) -> str:
        return self._names.name(number) or number

    def _text_faces(self) -> list:
        out = []
        for dev, d in self._texts.data.items():
            for t in d.get("threads", []):
                rid = f"sms:{dev}:{t['id']}"
                msgs = t.get("messages") or []
                last = msgs[-1] if msgs else {}
                names = [self._who(a) for a in t.get("addresses", [])] or ["Unknown"]
                seen = self._texts_read.get(rid, 0)
                out.append({"id": rid, "name": ", ".join(names), "initials": initials(names[0]) if names[0][:1].isalpha() else "#",
                            "encrypted": False, "unread": sum(1 for m in msgs if not m["mine"] and not m["read"] and m["date"] > seen),
                            "members": len(t.get("addresses", [])) + 1, "peer": ";".join(t.get("addresses", [])),
                            "last": ("You: " if last.get("mine") else "") + (last.get("body") or "")[:80],
                            "when": stamp_words(last.get("date", 0)) if last else "", "ts": last.get("date", 0), "network": "texts",
                            "device": dev, "deviceName": d.get("name", "your phone"), "phoneHere": bool(d.get("here"))})
        for rid, number in self._new_texts.items():
            dev = rid.split(":")[1]
            out.append({"id": rid, "name": self._who(number), "initials": "#", "encrypted": False, "unread": 0, "members": 2, "peer": number,
                        "last": "", "when": "", "ts": int(time.time() * 1000), "network": "texts", "device": dev,
                        "deviceName": (self._texts.data.get(dev) or {}).get("name", "your phone"), "phoneHere": True})
        return [self._with_network(f) for f in out]

    def _text_rows(self, rid: str) -> list:
        thread = self._text_thread(rid) or {}
        rows = [{"id": f"t{m['id']}", "sender": "me" if m["mine"] else m.get("from", ""), "name": "You" if m["mine"] else self._who(m.get("from", "")),
                 "mine": m["mine"], "ts": m["date"], "time": stamp_words(m["date"]), "kind": "text", "body": m["body"], "file": None}
                for m in thread.get("messages", [])]
        rows += [dict(x, time="Sending…") for x in self._sending.get(rid, [])]
        return rows

    @property
    def _texts_phones(self) -> list:
        return [{"id": k, "name": v.get("name", ""), "here": bool(v.get("here"))} for k, v in self._texts.data.items()]

    def _get_rooms(self) -> list:
        faces = self._all_faces()
        words = self._query.lower().split()
        faces = [f for f in faces if all(w in f["name"].lower() for w in words) and (not self._only or f["network"] == self._only)]
        return sorted(faces, key=lambda f: -f["ts"])

    def _get_networks(self) -> list:
        """The services your chats are on (for the strip's filter): each with how many chats and how many unread."""
        count, unread = {}, {}
        for f in self._all_faces():
            if f.get("bridgeBot"):
                continue                                        # (the chat with a bridge's bot isn't a chat on that service)
            count[f["network"]] = count.get(f["network"], 0) + 1
            unread[f["network"]] = unread.get(f["network"], 0) + (f.get("unread") or 0)
        return [{"id": k, "name": n["name"], "colour": n["colour"], "chats": count[k], "unread": unread[k]} for k, n in NETWORKS.items() if k in count]

    def _get_services(self) -> list:
        """Every service: your phone's texts (Phone's link), Matrix (an account), and those joining through bridges."""
        have = {f["network"] for f in self._all_faces() if not f.get("bridgeBot")}
        bots = {f["network"]: f["id"] for f in self._all_faces() if f.get("bridgeBot")}
        out = []
        for k, n in NETWORKS.items():
            how = "phone" if k == "texts" else "account" if k == "matrix" else "bridge"
            on = bool(self._texts.data) if how == "phone" else self._state == "ready" if how == "account" else k in have
            out.append({"id": k, "name": n["name"], "colour": n["colour"], "mark": n.get("mark") or n["name"][:1], "how": how, "connected": on, "botChat": bots.get(k, ""),
                        "note": CONNECT_NOTE.get(k, ""), "needsMatrix": how == "bridge" and self._state != "ready"})
        return out

    def _open_app(self, *words) -> None:
        import sys
        if self._demo:
            self.said.emit("(Demo: Bifrost would open, to pair your phone.)", False)
            return
        try:
            subprocess.Popen([sys.executable, str(Path(__file__).resolve().parent / "huginn_app.py"), *words], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as err:
            self.said.emit(f"Couldn't open Bifrost: {err.strerror or err}", True)

    @Slot(str)
    def showOnly(self, network: str) -> None:
        self._only = network if network in NETWORKS else ""
        self.changed.emit()

    @Slot(str, str, result=str)
    def connectService(self, network: str, bot: str = "") -> str:
        """A chat with the service's bridge bot on your server (or the one given), which is asked to log in. The bot
        then asks for what the service needs, in that chat."""
        n = NETWORKS.get(network)
        if network == "texts":
            self._open_app("phone")                                 # (pairing is Phone's)
            return ""
        if not n or not n["bot"]:
            return "That isn't a service Messages knows."
        if self._state != "ready":
            return "Bridged services come through a Matrix account: sign in to Matrix first."
        bot = (bot or "").strip() or f"@{n['bot']}:{server_of(self._me) or 'matrix.org'}"
        if not bot.startswith("@") or not server_of(bot):
            return "Type the bridge's address, like @telegrambot:your.server."
        if self._demo:
            self.said.emit(f"(Demo: a chat with {bot} would open, and it would ask to log in to {n['name']}.)", False)
            return ""
        client = self._client
        if client is None:
            return "Messages isn't connected yet."
        existing = next((r for r in self._client_rooms() if r.member_count <= 2 and bot in r.users), None)

        async def go():
            rid = existing.room_id if existing else None
            if rid is None:
                r = await client.room_create(is_direct=True, invite=[bot], preset=nio.RoomPreset.trusted_private_chat)
                if not isinstance(r, nio.RoomCreateResponse):
                    return r
                rid = r.room_id
            await client.room_send(rid, "m.room.message", {"msgtype": "m.text", "body": "login"}, ignore_unverified_devices=True)
            return rid

        def done(r):
            if isinstance(r, str):
                self._open = r
                self.said.emit(f"Asked {n['name']}'s bridge to log in: follow it in the chat with it.", False)
            else:
                self.said.emit(f"Couldn't reach {n['name']}'s bridge at {bot}: " + _why(r) + ". Your Matrix server needs that bridge.", True)
            self.changed.emit()
        self._run(go(), done)
        return ""

    def _get_invites(self) -> list:
        if self._demo:
            return list(self._invites.values())
        if not self._client:
            return []
        return [{"id": rid, "name": r.display_name or "A chat", "by": r.user_name(r.inviter) if getattr(r, "inviter", None) else ""} for rid, r in self._client.invited_rooms.items()]

    def _get_thread(self) -> list:
        rows = self._text_rows(self._open) if self._open.startswith("sms:") else self._timeline.get(self._open, [])
        out, last_sender, last_day = [], None, None
        for r in rows:
            day = dt.date.fromtimestamp(r["ts"] / 1000)
            face = dict(r, first=r["sender"] != last_sender or day != last_day, day=day.strftime("%A %-d %B") if day != last_day else "",
                        size=_size(r["file"]["size"]) if r.get("file") and r["file"].get("size") else "")
            face["file"] = None if not r.get("file") else {"name": r["file"].get("name", ""), "size": face["size"]}
            out.append(face)
            last_sender, last_day = r["sender"], day
        return out

    def _get_current(self) -> dict:
        if not self._open:
            return {}
        if self._open.startswith("sms:"):
            return next((dict(f, more=False) for f in self._text_faces() if f["id"] == self._open), {})
        room = self._rooms.get(self._open) if self._demo else self._client.rooms.get(self._open) if self._client else None
        if room is None:
            return {}
        face = self._room_face(room)
        face["more"] = bool(self._prev.get(self._open)) and not self._demo
        return face

    rooms = Property("QVariantList", _get_rooms, notify=changed)
    # The inbox shows once Matrix is signed in, or before that when a phone's texts are here (Matrix is then optional)
    inbox = Property(bool, lambda self: self._state == "ready" or (self._state in ("signin", "broken") and bool(self._texts.data)), notify=changed)
    phones = Property("QVariantList", lambda self: self._texts_phones, notify=changed)
    networks = Property("QVariantList", _get_networks, notify=changed)
    services = Property("QVariantList", _get_services, notify=changed)
    only = Property(str, lambda self: self._only, notify=changed)
    invites = Property("QVariantList", _get_invites, notify=changed)
    thread = Property("QVariantList", _get_thread, notify=changed)
    current = Property("QVariantMap", _get_current, notify=changed)
    state = Property(str, lambda self: self._state, notify=changed)
    why = Property(str, lambda self: self._why, notify=changed)
    me = Property(str, lambda self: self._me, notify=changed)
    busy = Property(str, lambda self: self._busy, notify=changed)
    encryption = Property(bool, lambda self: self._demo or ENCRYPTION_ENABLED, constant=True)
    hasAccount = Property(bool, lambda self: self._state in ("ready", "connecting") or self._demo, notify=changed)
    stayOn = Property(bool, lambda self: bool(self._prefs.get("stay", True)), notify=changed)
    preview = Property(bool, lambda self: bool(self._prefs.get("preview")), notify=changed)
    device = Property(str, lambda self: (self._client.device_id if self._client else "DEMODEVICE" if self._demo else ""), notify=changed)

    @Slot(str)
    def search(self, text: str) -> None:
        self._query = text
        self.changed.emit()

    @Slot(bool)
    def setFocused(self, on: bool) -> None:
        self._focused = on
        if on and self._open:
            self._read_latest()

    @Slot(str)
    def open(self, rid: str) -> None:
        self._open = rid
        if rid.startswith("sms:") and ":new:" not in rid:
            _, dev, tid = rid.split(":", 2)
            self._texts.ask(dev, int(tid))                          # (the whole conversation, from the phone)
        self._read_latest()
        self.changed.emit()

    def _read_latest(self) -> None:
        if self._open.startswith("sms:"):
            thread = self._text_thread(self._open)
            if thread and thread.get("messages"):
                self._texts_read[self._open] = thread["messages"][-1]["date"]
            return
        rows = self._timeline.get(self._open, [])
        if rows and not self._demo:
            self._read(self._open, rows[-1]["id"])
        elif self._demo and self._open in self._rooms:
            self._rooms[self._open]["unread"] = 0

    def _read(self, rid: str, event_id: str) -> None:
        if self._client:
            self._run(self._client.room_read_markers(rid, event_id, event_id), lambda r: (self._write_badge(), self.changed.emit()))

    # ---- signing in and out
    @Slot(str, str, str, str, result=str)
    def signIn(self, address: str, password: str, master: str, homeserver: str = "") -> str:
        """Matrix address (@name:server) and password. With no vault yet, `master` makes one. `homeserver` is only
        for servers that don't say where they live (https://matrix.example.org). Returns "" or why not; the result
        of the sign-in itself comes later (state ready, or why)."""
        if self._demo:
            return ""
        address = address.strip()
        server = server_of(address)
        if not server:
            return "Type your full Matrix address, like @name:matrix.org."
        if not password:
            return "Type your password."
        if not self._vault.exists():
            if len(master) < 10:
                return "Pick a master password for your vault (at least 10 characters). It protects your sign-in, with your other passwords."
            try:
                self._vault.create(master)
                self._session.unlocked()
            except (self._hv.VaultError, OSError) as err:
                return f"Couldn't make the vault: {err}"
        elif self._vault.locked():
            why = self.unlock(master) if master else "Type your vault's master password too."
            if why:
                return why
        user = address if address.startswith("@") else "@" + address
        key = self._vault.key()
        self._busy = "signing in"
        self.changed.emit()

        def go():
            base = homeserver.strip().rstrip("/") if re.match(r"https?://", homeserver.strip()) else find_homeserver(server)
            if not base or not secure_url(base):
                return "That server doesn't use a secure connection (https), so your password isn't sent to it."
            loop = asyncio.new_event_loop()
            try:
                client = nio.AsyncClient(base, user)
                resp = loop.run_until_complete(client.login(password, device_name="Sunna OS"))
                loop.run_until_complete(client.close())
            finally:
                loop.close()
            if not isinstance(resp, nio.LoginResponse):
                return None, resp
            acct = {"user_id": resp.user_id, "device_id": resp.device_id, "access_token": resp.access_token, "homeserver": base, "pickle": secrets.token_urlsafe(24)}
            try:
                self._save_account(acct, key)
            except (self._hv.VaultError, OSError) as err:
                return f"Signed in, but the sign-in couldn't be kept in the vault, so Messages hasn't connected: {err}"
            return acct, resp

        def done(result):
            self._busy = ""
            if isinstance(result, Exception):
                self._set("signin", f"Couldn't reach {server}: {result}")
                return
            if isinstance(result, str):
                self._set("signin", result)
                return
            acct, resp = result
            if acct is None:
                words = {"M_FORBIDDEN": "That address and password don't match.", "M_USER_DEACTIVATED": "That account was closed.",
                         "M_LIMIT_EXCEEDED": "Too many tries. Wait a minute."}.get(getattr(resp, "status_code", ""), getattr(resp, "message", "") or "Sign-in didn't work.")
                self._set("signin", words)
                return
            try:                                                   # (only a note, for "unlock" instead of "sign in" while the vault is locked)
                HOME.mkdir(parents=True, exist_ok=True)
                (HOME / "signed-in").write_text(resp.user_id, encoding="utf-8")
            except OSError as err:
                self.said.emit(f"You're signed in, but Messages couldn't write in its own folder: {err}", True)
            self._vault.refresh()
            self._start_client(acct)
            self.changed.emit()

        def work():
            result = _safe(go)                                     # (here, not in what's sent back: that runs on the window's thread)
            self._back.emit(lambda: done(result))
        threading.Thread(target=work, daemon=True).start()
        return ""

    @Slot()
    def signOut(self) -> None:
        """Sign this device out on the server, and forget the token and this device's keys here."""
        if self._demo or not self._client:
            return
        client = self._client

        async def out():
            try:
                await client.logout()
            finally:
                await client.close()
        self._run(out(), lambda r: self._set("signin", self._forget_account()))

    def _forget_account(self) -> str:
        """Returns what couldn't be forgotten, in words ("" when all of it was)."""
        if self._loop:
            self._loop.call_soon_threadsafe(self._loop.stop)
        self._client, self._loop = None, None
        self._timeline.clear()
        self._prev.clear()
        self._open = ""
        left = []
        try:
            if not self._vault.locked():
                self._vault.set_secret(DRAWER, "account", None)
        except (self._hv.VaultError, OSError) as err:
            left.append(f"the old sign-in couldn't be taken out of the vault ({err})")
        shutil.rmtree(HOME / "store", ignore_errors=True)
        if (HOME / "store").exists():
            left.append(f"the old encryption keys couldn't be removed from {HOME / 'store'}")
        with contextlib.suppress(OSError):
            (HOME / "signed-in").unlink(missing_ok=True)
        self._badge = -1
        self._write_badge()
        return ("But " + ", and ".join(left) + ".") if left else ""

    @Slot(str, bool)
    def setPref(self, key: str, on: bool) -> None:
        if key in ("stay", "preview"):
            self._prefs[key] = bool(on)
            if not self._demo:
                self._save_prefs()
                if key == "stay":
                    from PySide6.QtGui import QGuiApplication
                    if QGuiApplication.instance():
                        QGuiApplication.instance().setQuitOnLastWindowClosed(not on)
            self.changed.emit()

    # ---- talking
    @Slot(str)
    def send(self, text: str) -> None:
        text = text.strip()
        if not text or not self._open:
            return
        if self._open.startswith("sms:"):
            self._send_text(text)
            return
        if self._demo:
            now = int(time.time() * 1000)
            self._timeline[self._open].append({"id": f"d{now}", "sender": self._me, "name": "You", "mine": True, "ts": now, "time": stamp_words(now), "kind": "text", "body": text, "file": None})
            self.changed.emit()
            return
        rid, client = self._open, self._client
        content = {"msgtype": "m.emote", "body": text[4:]} if text.startswith("/me ") else {"msgtype": "m.text", "body": text}

        secret = rid in self._secret_ids

        async def go():
            room = client.rooms.get(rid)
            if secret and not (client.olm and room and room.encrypted):
                return NOT_READY                                    # never fall back to sending it in the clear
            if room and room.encrypted and not room.members_synced:
                await client.joined_members(rid)
            return await client.room_send(rid, "m.room.message", content, ignore_unverified_devices=True)
        self._run(go(), lambda r: self.said.emit("Not sent: " + _why(r), True) if not isinstance(r, nio.RoomSendResponse) else None)

    def _send_text(self, text: str) -> None:
        """A text, sent by the phone: shown as sending until the phone says it has it."""
        rid = self._open
        face = next((f for f in self._text_faces() if f["id"] == rid), None)
        if face is None:
            return
        ok, why = self._texts.send(face["device"], face["peer"], text)
        if not ok:
            self.said.emit(f"Not sent: {why}", True)
            return
        now = int(time.time() * 1000)
        if self._demo:
            thread = self._text_thread(rid)
            if thread is not None:
                thread["messages"].append({"id": now, "body": text, "date": now, "mine": True, "read": True, "from": ""})
        else:
            self._sending.setdefault(rid, []).append({"id": f"s{now}", "sender": "me", "name": "You", "mine": True, "ts": now, "kind": "text",
                                                      "body": text, "file": None})
        self.changed.emit()

    @Slot(str)
    def sendFile(self, path: str) -> None:
        if self._demo:
            self.said.emit("Sending files isn't available in the preview.", False)
            return
        if self._open.startswith("sms:"):
            self.said.emit("Pictures and files can't be sent as texts from here yet: send them from the phone.", True)
            return
        if not self._open:
            return
        text_path = QUrl(path).toLocalFile() if path.startswith("file:") else path
        if not text_path:
            self.said.emit("That file isn't there any more.", True)
            return
        p = Path(text_path).expanduser()
        try:
            st = p.stat()
        except OSError as err:
            self.said.emit(f"Couldn't read it: {err.strerror or err}", True)
            return
        if not stat.S_ISREG(st.st_mode):
            self.said.emit("That isn't a regular file.", True)
            return
        if st.st_size == 0:
            self.said.emit("That file is empty.", True)
            return
        if st.st_size > FILE_LIMIT:
            self.said.emit("That file is over 100 MB; most servers won't take it.", True)
            return
        rid, client = self._open, self._client
        kind = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        self._busy = f"sending {p.name}"
        self.changed.emit()

        must_hide = rid in self._secret_ids

        async def go():
            room = client.rooms.get(rid)
            if must_hide and not (client.olm and room and room.encrypted):
                return NOT_READY
            secret = bool(room and room.encrypted and ENCRYPTION_ENABLED)
            try:
                if p.stat().st_size > FILE_LIMIT:
                    return OSError("that file is over 100 MB")
                data = p.read_bytes()
            except OSError as err:
                return err
            if len(data) > FILE_LIMIT:
                return OSError("that file is over 100 MB")
            up, keys = await client.upload(lambda *_: data, content_type=kind, filename=p.name, encrypt=secret, filesize=len(data))
            if not isinstance(up, nio.UploadResponse):
                return up
            content = {"msgtype": "m.image" if kind.startswith("image/") else "m.video" if kind.startswith("video/") else "m.audio" if kind.startswith("audio/") else "m.file",
                       "body": p.name, "info": {"mimetype": kind, "size": len(data)}}
            if secret:
                content["file"] = dict(keys, url=up.content_uri, mimetype=kind)
            else:
                content["url"] = up.content_uri
            if room and room.encrypted and not room.members_synced:
                await client.joined_members(rid)
            return await client.room_send(rid, "m.room.message", content, ignore_unverified_devices=True)

        def done(r):
            self._busy = ""
            if not isinstance(r, nio.RoomSendResponse):
                self.said.emit("Not sent: " + _why(r), True)
            self.changed.emit()
        self._run(go(), done)

    @Slot(str)
    def saveFile(self, event_id: str) -> None:
        """Download a file someone sent (decrypting it here if the chat is encrypted) into Downloads."""
        item = next((r for r in self._timeline.get(self._open, []) if r["id"] == event_id), None)
        if self._demo or not item or not item.get("file") or not item["file"].get("url"):
            return
        if int(item["file"].get("size") or 0) > RECEIVE_LIMIT:
            # (it was read whole into memory, whatever its size: a room member could post several gigabytes)
            self.said.emit(f"That file is {_size(item['file']['size'])}, more than Messages downloads. Get it from another Matrix app.", True)
            return
        f, client = item["file"], self._client
        folder = Path(QStandardPaths.writableLocation(QStandardPaths.DownloadLocation) or Path.home() / "Downloads")

        async def go():
            resp = await client.download(f["url"])
            if not isinstance(resp, nio.DownloadResponse):
                return resp
            body = resp.body
            if len(body) > RECEIVE_LIMIT:
                return OSError("the file is larger than it said")
            if f.get("key"):
                from nio.crypto import attachments
                body = attachments.decrypt_attachment(body, f["key"]["k"], f["hash"], f["iv"])
            name = re.sub(r'[\\/:*?"<>|]+', "_", f.get("name") or "file") or "file"
            target, n = folder / name, 2
            while target.exists():
                target, n = folder / f"{Path(name).stem} ({n}){Path(name).suffix}", n + 1
            folder.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
            return target

        self._run(go(), lambda r: self.said.emit(f"Saved {r.name} in Downloads.", False) if isinstance(r, Path) else self.said.emit("Couldn't get it: " + _why(r), True))

    @Slot()
    def earlier(self) -> None:
        """Fetch older messages in the open chat."""
        rid, token, client = self._open, self._prev.get(self._open), self._client
        if self._demo or not rid or not token or not client:
            return

        async def go():
            resp = await client.room_messages(rid, start=token, limit=40)
            if not isinstance(resp, nio.RoomMessagesResponse):
                return resp
            room = client.rooms.get(rid)
            items = []
            for ev in resp.chunk:
                if isinstance(ev, nio.MegolmEvent):
                    try:
                        ev = client.decrypt_event(ev)
                    except Exception:
                        pass
                if isinstance(ev, (nio.RoomMessage, nio.MegolmEvent)):
                    items.append(self._item(room, ev))
            return resp.end, items

        def done(r):
            if isinstance(r, tuple):
                end, items = r
                self._prev[rid] = end if items else None
                for it in items:
                    rows = self._timeline.setdefault(rid, [])
                    if not any(x["id"] == it["id"] for x in rows):
                        rows.append(it)
                self._timeline[rid].sort(key=lambda x: x["ts"])
                self.changed.emit()
        self._run(go(), done)

    @Slot(str, result=str)
    def startChat(self, who: str) -> str:
        """A new chat: a phone number is a text (sent by the paired phone); a Matrix address, an encrypted chat."""
        who = who.strip()
        if PHONE_LIKE.match(who):
            phones = self._texts_phones
            if not phones:
                return "Pair your phone in Bifrost (Phone) first (Services › Texts), and its texts come here."
            dev = next((ph["id"] for ph in phones if ph["here"]), phones[0]["id"])
            hit = next((f for f in self._text_faces() if f["device"] == dev and ";" not in f["peer"] and same_number(f["peer"], who)), None)
            rid = hit["id"] if hit else f"sms:{dev}:new:{digits(who)}"
            if not hit:
                self._new_texts[rid] = who
            self.open(rid)
            return ""
        if self._state != "ready":
            return "Matrix addresses need a Matrix account: Services › Matrix."
        if not who.startswith("@"):
            who = "@" + who
        if not server_of(who):
            return "Type their full Matrix address, like @name:matrix.org."
        if who == self._me:
            return "That's you."
        if self._demo:
            return ""
        client = self._client
        existing = next((r for r in client.rooms.values() if r.member_count <= 2 and who in r.users), None) if client else None
        if existing:
            self.open(existing.room_id)
            return ""

        async def go():
            state = [{"type": "m.room.encryption", "state_key": "", "content": {"algorithm": "m.megolm.v1.aes-sha2"}}] if ENCRYPTION_ENABLED else []
            return await client.room_create(is_direct=True, invite=[who], preset=nio.RoomPreset.trusted_private_chat, initial_state=state)

        def done(r):
            if isinstance(r, nio.RoomCreateResponse):
                self._open = r.room_id
                if ENCRYPTION_ENABLED:
                    self._secret_ids.add(r.room_id)
                self.said.emit(f"Asked {who} to chat. They'll see it next time they open Matrix.", False)
            else:
                self.said.emit("Couldn't start the chat: " + _why(r), True)
            self.changed.emit()
        self._run(go(), done)
        return ""

    @Slot(str, bool)
    def answerInvite(self, rid: str, yes: bool) -> None:
        if self._demo:
            self._invites.pop(rid, None)
            self.changed.emit()
            return
        client = self._client

        async def go():
            if yes:
                return await client.join(rid)
            await client.room_leave(rid)
            return await client.room_forget(rid)

        def done(r):
            if yes and isinstance(r, nio.JoinResponse):
                self._open = rid
            elif isinstance(r, Exception) or isinstance(r, nio.ErrorResponse):
                self.said.emit(_why(r), True)
            self.changed.emit()
        self._run(go(), done)

    # ------------------------------------------------------------------ devices: verified by comparing fingerprints
    @staticmethod
    def _grouped(key: str) -> str:
        return " ".join(key[i:i + 4] for i in range(0, min(len(key), 44), 4))

    @Property(str, notify=changed)
    def myFingerprint(self) -> str:
        """This device's key, grouped, for the other person to compare (as Element shows it under Sessions)."""
        try:
            return self._grouped(self._client.olm.account.identity_keys["ed25519"]) if self._client and self._client.olm else ""
        except Exception:                                      # noqa: BLE001  (no encryption here)
            return ""

    @Property("QVariantList", notify=changed)
    def devices(self):
        """The devices of the people in the open chat: {user, id, name, key, state: verified|blocked|new}. Messages are
        shared with each one; comparing its key with what that person's app shows and pressing Verify says it's theirs.
        (Every device was trusted without a word, so a device added to someone's account read along unnoticed.)"""
        if self._demo:
            return [{"user": "@astrid:example.org", "id": "LAPTOPA1", "name": "Laptop", "key": self._grouped("4f2a91c07b3ed815aa02bc9e1d77f340a6c1e2"), "state": "new"}]
        client, room = self._client, (self._client.rooms.get(self._open) if self._client else None)
        if not client or not room or not getattr(client, "olm", None):
            return []
        out = []
        for user in sorted(room.users):
            for dev in client.device_store.active_user_devices(user):
                if user == client.user_id and dev.id == client.device_id:
                    continue
                state = "verified" if dev.verified else "blocked" if dev.blacklisted else "new"
                out.append({"user": user, "id": dev.id, "name": dev.display_name or dev.id, "key": self._grouped(dev.ed25519), "state": state})
        return out[:200]

    unverified = Property(int, lambda self: sum(1 for d in self.devices if d["state"] == "new"), notify=changed)

    @Slot(str, str, str)
    def markDevice(self, user: str, ident: str, how: str) -> None:
        """how: verify | block | forget (back to unverified)."""
        if self._demo or how not in ("verify", "block", "forget"):
            return
        client = self._client

        async def go():
            dev = client.device_store[user].get(ident) if user in client.device_store.users else None
            if dev is None:
                return False
            if how == "verify":
                client.unblacklist_device(dev)
                client.verify_device(dev)
            elif how == "block":                           # (it gets no keys from here on)
                client.unverify_device(dev)
                client.blacklist_device(dev)
            else:
                client.unverify_device(dev)
                client.unblacklist_device(dev)
            return True
        self._run(go(), lambda r: self.changed.emit())

    # ------------------------------------------------------------------ deleting what you sent
    @Slot(str)
    def deleteMine(self, event_id: str) -> None:
        """Take back a message you sent (a Matrix redaction): it goes from the chat for everyone, as far as their apps
        go. (There was no way to delete; leaving a chat doesn't.)"""
        item = next((r for r in self._timeline.get(self._open, []) if r["id"] == event_id), None)
        if not item or not item.get("mine"):
            return
        if self._demo:
            self._timeline[self._open] = [r for r in self._timeline[self._open] if r["id"] != event_id]
            self.changed.emit()
            return
        client, rid = self._client, self._open

        async def go():
            return await client.room_redact(rid, event_id, reason="Deleted")
        self._run(go(), lambda r: (self.said.emit("Couldn't delete it: " + _why(r), True) if not isinstance(r, nio.RoomRedactResponse) else
                                   (self._timeline.__setitem__(rid, [x for x in self._timeline.get(rid, []) if x["id"] != event_id]), self.changed.emit())))

    @Slot(str)
    def leave(self, rid: str) -> None:
        if self._demo:
            self._rooms.pop(rid, None)
            self._open = ""
            self.changed.emit()
            return
        client = self._client

        async def go():
            await client.room_leave(rid)
            return await client.room_forget(rid)
        self._run(go(), lambda r: (setattr(self, "_open", "" if self._open == rid else self._open), self.changed.emit()))

    # ---- one window
    def listen(self, show: bool = True) -> bool:
        """Be the only Messages running: a second start brings this window up and leaves."""
        from PySide6.QtNetwork import QLocalServer, QLocalSocket
        name = f"huginn-messages-{os.getuid()}"
        probe = QLocalSocket()
        probe.connectToServer(name)
        if probe.waitForConnected(300):
            if show:
                probe.write(b"show")
                probe.waitForBytesWritten(1000)
            probe.disconnectFromServer()
            return False
        QLocalServer.removeServer(name)
        self._door = QLocalServer(self)
        self._door.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._door.listen(name)
        self._door.newConnection.connect(lambda: self._door.nextPendingConnection().readyRead.connect(self.shown.emit))
        return True

    def stop(self) -> None:
        if self._client and self._loop:
            client = self._client
            try:
                asyncio.run_coroutine_threadsafe(client.close(), self._loop).result(timeout=3)
            except Exception:
                pass
            self._loop.call_soon_threadsafe(self._loop.stop)


def _safe(fn):
    try:
        return fn()
    except Exception as err:
        return err


NOT_READY = "keys not ready"


def _why(r) -> str:
    if r == NOT_READY:
        return "this chat is encrypted and its keys aren't ready yet. Try again in a moment."
    if isinstance(r, Exception):
        return str(r) or r.__class__.__name__
    return getattr(r, "message", "") or getattr(r, "status_code", "") or "something went wrong"


def _size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return ""
