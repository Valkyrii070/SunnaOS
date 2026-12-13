#!/usr/bin/env python3
"""Messages' key for this device's encryption store (safety audit F43): it is in the vault, and read back from the disk,
before the old store is moved aside and before syncing starts. When it can't be saved the old store stays, nothing
syncs, and the window says so. An account that has its key keeps it and its store. Stopped half way (killed at each
step), the next start gets there. Sign-in and sign-out say it when the vault couldn't be written.
Usage: messages_store_key_test.py <kit root>  (not as root; the Matrix library is a stand-in, no server is reached)"""
import os
import shutil
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root")
home = tempfile.mkdtemp(prefix="messages-key-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/d", XDG_CONFIG_HOME=home + "/c", XDG_RUNTIME_DIR=home + "/r", QT_QPA_PLATFORM="offscreen")
os.environ["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=" + home + "/none"
Path(home, "r").mkdir(mode=0o700)
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

app = QGuiApplication(sys.argv[:1])
import huginn_messages as hm  # noqa: E402
import huginn_store  # noqa: E402
import huginn_vault as hv  # noqa: E402

hv.set_sharing(False)                                              # (no session agent in a test)
passed = failed = 0


def ok(what, cond, extra=""):
    global passed, failed
    passed, failed = (passed + 1, failed) if cond else (passed, failed + 1)
    print("ok  " if cond else "FAIL", what, "" if cond else str(extra)[:600], flush=True)


def until(cond, secs=8.0):
    end = time.monotonic() + secs
    while time.monotonic() < end and not cond():
        loop = QEventLoop()
        QTimer.singleShot(20, loop.quit)
        loop.exec()
    return cond()


# ---- a stand-in for matrix-nio: a store locked with a key, that refuses another one
class Any:
    pass


class LoginResponse:
    user_id, device_id, access_token = "@astrid:example.org", "DEV2", "token-2"


class SyncError:
    status_code = ""


class Config:
    def __init__(self, **kw):
        self.__dict__.update(kw)


opened, syncs = [], []
NOTED = {}                                                         # what was true at the moment syncing started


class Client:
    def __init__(self, server, user, device_id="", store_path="", config=None):
        self.store, self.config, self.rooms = store_path, config, {}
        self.should_upload_keys = self.should_query_keys = self.should_claim_keys = False

    async def login(self, _password, device_name=""):
        return LoginResponse()

    async def close(self):
        pass

    async def logout(self):
        pass

    def restore_login(self, _user, device, _token):
        db = Path(self.store) / f"{device}.db"
        if db.exists() and db.read_text() != self.config.pickle_key:
            raise ValueError("BAD_ACCOUNT_KEY")
        db.write_text(self.config.pickle_key)
        opened.append(self.config.pickle_key)

    def add_event_callback(self, *_a):
        pass

    async def sync(self, **_kw):
        import asyncio
        if not syncs or syncs[-1] is not self:
            syncs.append(self)
            NOTED["vault"] = (disk_account() or {}).get("pickle")
        await asyncio.sleep(0.05)
        return Any()

    async def send_to_device_messages(self):
        pass


hm.nio = types.SimpleNamespace(AsyncClient=Client, AsyncClientConfig=Config, LoginResponse=LoginResponse, SyncError=SyncError, RoomMessage=Any,
                               MegolmEvent=Any, InviteMemberEvent=Any, UnknownEvent=Any)
hm.HAVE_NIO, hm.ENCRYPTION_ENABLED = True, False


async def on_sync(self, _resp):
    self._back.emit(lambda: self._set("ready"))
hm.Messages._on_sync = on_sync
hm.find_homeserver = lambda _s: "https://example.org"

VAULT = Path(home) / "vault.json"
MASTER = "a long master password"
ACCT = {"user_id": "@astrid:example.org", "device_id": "DEV", "access_token": "token-1", "homeserver": "https://example.org"}
KEY = None


def disk_account():
    v = hv.VaultFile(VAULT)
    v.adopt(KEY)
    return v.secret(hm.DRAWER, "account")


def fresh(pickle=None, store_key="huginn"):
    """A new home for Messages: a vault with the account, and a store locked with `store_key`."""
    global KEY
    shutil.rmtree(hm.HOME, ignore_errors=True)
    for f in Path(home).glob("vault.json*"):
        f.unlink()
    v = hv.VaultFile(VAULT)
    v.create(MASTER)
    KEY = v.key()
    v.set_secret(hm.DRAWER, "account", dict(ACCT, pickle=pickle) if pickle else dict(ACCT))
    v.set_secret("mail", "someone", {"password": "stays"})
    if store_key:
        (hm.HOME / "store").mkdir(parents=True)
        (hm.HOME / "store" / "DEV.db").write_text(store_key)
    opened.clear(), syncs.clear(), NOTED.clear()


def start():
    m = hm.Messages(vault_file=VAULT)
    m.heard = []
    m.said.connect(lambda msg, wrong: m.heard.append((msg, wrong)))
    until(lambda: m._state == "locked" or m._state == "signin")
    m.unlock(MASTER)
    return m


def stop(m):
    if m._loop:
        m._loop.call_soon_threadsafe(m._loop.stop)
        m._thread.join(3)


def store_db():
    f = hm.HOME / "store" / "DEV.db"
    return f.read_text() if f.exists() else None


def aside():
    return [(d / "DEV.db").read_text() for d in hm.HOME.glob("store-unsafe-*")]


# 1. an account with its key keeps it, and its store
fresh(pickle="its-own-key", store_key="its-own-key")
m = start()
ok("an account that has its key opens its store with it", until(lambda: m._state == "ready") and opened == ["its-own-key"], (m._state, m._why, opened))
ok("…and nothing was moved or rewritten", aside() == [] and disk_account()["pickle"] == "its-own-key" and not m.heard)
stop(m)

# 2. one without: key saved first
fresh()
m = start()
ok("an account without a key gets one and connects", until(lambda: m._state == "ready"), (m._state, m._why))
new = disk_account().get("pickle")
ok("…the key in the vault is the one the store is locked with", new and opened == [new] and store_db() == new, (new, opened))
ok("…it was in the vault before syncing began", NOTED.get("vault") == new)
ok("…the old store was moved aside, whole", aside() == ["huginn"])
v = hv.VaultFile(VAULT)
v.adopt(KEY)
ok("…and what Mail keeps in the vault is still there", v.secret("mail", "someone") == {"password": "stays"})
stop(m)
m = start()
ok("the next start opens the same store", until(lambda: m._state == "ready") and opened == [new, new] and len(aside()) == 1, opened)
stop(m)

# 3. the key can't be saved
real_write, real_read = huginn_store.write_json, hv.VaultFile.secret


def full_disk(*_a, **_k):
    raise OSError(28, "No space left on device")


fresh()
hm.KEY_RETRY = 400
huginn_store.write_json = full_disk
m = start()
ok("a vault that can't be written: Messages stops and says so", until(lambda: m._state == "broken") and "couldn't be saved in your vault" in m._why
   and "No space left" in m._why, (m._state, m._why))
ok("…the old store is where it was", store_db() == "huginn" and aside() == [])
ok("…nothing was opened and no syncing started", not opened and not syncs)
ok("…it's said out loud once, not at every try", len(m.heard) == 1 and m.heard[0][1] is True, m.heard)
tries = []
huginn_store.write_json = lambda *a, **k: (tries.append(1), full_disk())
ok("…and it keeps trying", until(lambda: len(tries) >= 2) and len(m.heard) == 1 and not syncs, (len(tries), m.heard))
huginn_store.write_json = real_write
ok("with room again it gets there by itself", until(lambda: m._state == "ready") and store_db() == disk_account()["pickle"] and aside() == ["huginn"], (m._state, m._why))
stop(m)

# 4. a save that says it worked and didn't
fresh()
huginn_store.write_json = lambda *_a, **_k: None
m = start()
ok("a save that only said it worked is noticed", until(lambda: m._state == "broken") and store_db() == "huginn" and not syncs, (m._state, m._why))
stop(m)
m._loop = None
m._state = "over"
huginn_store.write_json = real_write

# 5. killed at each step
for name, where in (("before the key is saved", "save"), ("between saving the key and moving the store", "move"), ("between moving the store and making the new one", "mkdir")):
    fresh()
    pid = os.fork()
    if pid == 0:
        m = hm.Messages.__new__(hm.Messages)
        m._hv, m._vault = hv, hv.VaultFile(VAULT)
        store = hm.HOME / "store"
        if where == "save":
            huginn_store.write_json = lambda *_a, **_k: os._exit(0)
        acct = m._new_key(dict(ACCT), store, KEY)
        if where == "mkdir":
            Path.mkdir = lambda *_a, **_k: os._exit(0)
            m._set_old_store_aside(store)
        os._exit(0)
    os.waitpid(pid, 0)
    m = start()
    ok(f"stopped {name}: the next start opens with the key in the vault", until(lambda m=m: m._state == "ready") and store_db() == disk_account()["pickle"]
       and aside() == ["huginn"], (m._state, m._why, store_db(), aside()))
    stop(m)

# 6. signing in and out
fresh(store_key=None)
v = hv.VaultFile(VAULT)
v.adopt(KEY)
v.set_secret(hm.DRAWER, "account", None)
m = start()
window, saved_on = threading.get_ident(), []
real_save = hm.Messages._save_account
hm.Messages._save_account = lambda self, *a: (saved_on.append(threading.get_ident()), real_save(self, *a))[1]
huginn_store.write_json = full_disk
m.signIn("@astrid:example.org", "pw", "", "")
ok("a sign-in that can't be kept says so and doesn't connect", until(lambda: "couldn't be kept in the vault" in m._why) and m._state == "signin" and not syncs, (m._state, m._why))
huginn_store.write_json = real_write
m.signIn("@astrid:example.org", "pw", "", "")
ok("a sign-in that is kept connects", until(lambda: m._state == "ready") and disk_account()["access_token"] == "token-2", (m._state, m._why))
ok("…saved off the window's thread", saved_on and window not in saved_on)
huginn_store.write_json = full_disk
m._signed_out_elsewhere()
ok("a sign-in that couldn't be taken out of the vault is said", m._state == "signin" and "couldn't be taken out of the vault" in m._why, m._why)
huginn_store.write_json = real_write
m._vault.refresh()
ok("…and signing out normally says nothing", m._forget_account() == "" and disk_account() is None)

# 7. anything else that stops the connection is shown, not "Catching up…" for ever
fresh(pickle="the-key", store_key="another-key")
m = start()
ok("a store that doesn't open is said, and left alone", until(lambda: m._state == "broken") and "BAD_ACCOUNT_KEY" in m._why and store_db() == "another-key", (m._state, m._why))

shutil.rmtree(home, ignore_errors=True)
print(f"messages_store_key: {passed} passed, {failed} failed")
sys.stdout.flush()
os._exit(1 if failed else 0)
