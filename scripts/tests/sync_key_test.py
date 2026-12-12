#!/usr/bin/env python3
"""The sync key and the keyring (apps/huginn_sync.py): the key is never lost, never replaced by a new one while it may
exist, and never shown.

The keyring here is a stand-in: `busctl` and `secret-tool` are small scripts first on the PATH, answering from a file
each check sets up (open, locked, silent, slow, and some that don't tell the truth). Every key is made up, every folder
is thrown away after, and no real keyring is asked anything.
Usage: sync_key_test.py <kit root>   (not as root)"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("not as root")
SRC = Path(sys.argv[1] if len(sys.argv) > 1 else "/src").resolve()
sys.path.insert(0, str(SRC / "apps"))
TOP = Path(tempfile.mkdtemp(prefix="sync-key-"))
BIN = TOP / "bin"
BIN.mkdir()

# what both stand-ins do, from $FAKE_RING/ring.json:
#   mode     open, locked, silent (an error at once), slow (no answer in time), nonsense, nodefault (no keyring made yet)
#   opens    a locked one opens when it asks for its password     stops   answers this many more times, then goes silent
#   lies     "store" says it saved, and didn't                     refuses "store" fails
#   dies     the computer loses power during "store": before or after it's saved
FAKE = r'''
import json, os, sys, time
home = os.environ["FAKE_RING"]
path, tool, argv = os.path.join(home, "ring.json"), os.path.basename(sys.argv[1]), sys.argv[2:]
given = sys.stdin.read() if tool == "secret-tool" and argv[0] == "store" else ""
with open(os.path.join(home, "argv.log"), "a") as f:
    f.write(json.dumps([tool, *argv]) + "\n")
ring = json.load(open(path))
def keep():
    with open(path + ".new", "w") as f:
        json.dump(ring, f)
    os.replace(path + ".new", path)
def opened():
    if ring["mode"] == "nodefault" and ring.get("opens"):
        ring["mode"] = "open"
    if ring["mode"] == "locked" and ring.get("opens"):
        ring["mode"] = "open"
    keep()
    return ring["mode"] == "open"
if "stops" in ring:
    if ring["stops"] <= 0:
        ring["mode"] = "silent"
    ring["stops"] -= 1
    keep()
mode = ring["mode"]
if mode == "slow":
    time.sleep(30)
if mode == "silent":
    sys.exit("Call failed: The name org.freedesktop.secrets was not provided by any .service files")
if mode == "nonsense":
    print('{"type":"aoao","data":"?"}' if tool == "busctl" else "")
    sys.exit(0)
if tool == "busctl":
    what = " ".join(argv)
    if "SearchItems" in what:
        here = ["/item/1"] if " ".join(argv[-4:]) in ring["items"] else []
        print(json.dumps({"type": "aoao", "data": [[], here] if mode == "locked" else [here, []]}))
    elif "ReadAlias" in what:
        print(json.dumps({"type": "o", "data": ["/" if mode == "nodefault" else "/collection/login"]}))
    elif "Locked" in what:
        print(json.dumps({"type": "b", "data": mode == "locked"}))
    else:
        sys.exit("Call failed: unknown")
    sys.exit(0)
name = " ".join(argv[-4:])
if argv[0] == "lookup":
    if name not in ring["items"] or not opened():
        sys.exit(1)
    sys.stdout.write(ring["items"][name])
elif argv[0] == "store":
    if not opened() or ring.get("refuses"):
        sys.exit("secret-tool: no")
    if ring.get("dies") == "before":
        open(os.path.join(home, "died"), "w").close()
        sys.exit(1)
    if not ring.get("lies"):
        ring["items"][name] = given
        keep()
    if ring.get("dies") == "after":
        open(os.path.join(home, "died"), "w").close()
elif argv[0] == "clear":
    if mode == "open" and not ring.get("sticks"):
        ring["items"].pop(name, None)
        keep()
'''
(BIN / "fake.py").write_text(FAKE)
for tool in ("busctl", "secret-tool"):
    (BIN / tool).write_text(f'#!/bin/sh\nexec "{sys.executable}" -I -S "{BIN}/fake.py" "$0" "$@"\n')
    (BIN / tool).chmod(0o755)
(BIN / "notify-send").write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$FAKE_RING/told.log"\n')
(BIN / "notify-send").chmod(0o755)
os.environ["PATH"] = f"{BIN}:{os.environ['PATH']}"
os.environ.pop("DBUS_SESSION_BUS_ADDRESS", None)                  # (nothing here may reach a real one)

import huginn_sync as hs  # noqa: E402 — after the stand-ins

hs.KeyKeeper.QUICK, hs.KeyKeeper.SLOW, hs.KeyKeeper.PERSON = 2, 3, 4
ATTRS = " ".join(hs.KeyKeeper.ATTRS)
A, B, C = (bytes([n]) * 31 + b"\x07" for n in (0xA1, 0xB2, 0xC3))   # made-up keys
made = {A, B, C}                                                  # every key seen, to look for in what was said
passed = failed = 0
heard = io.StringIO()                                             # everything printed


class Both:
    def __init__(self, real):
        self.real = real

    def write(self, text):
        heard.write(text)
        return self.real.write(text)

    def flush(self):
        self.real.flush()


sys.stdout, sys.stderr = Both(sys.stdout), Both(sys.stderr)


def ok(what, cond, extra=""):
    global passed, failed
    passed, failed = (passed + 1, failed) if cond else (passed, failed + 1)
    print("ok  " if cond else "FAIL", what, "" if cond else str(extra)[:800], flush=True)


class Computer:
    """A throwaway home with its own stand-in keyring."""
    count = 0

    def __init__(self, key=None, file=None, mode="open", synced=(), **ring):
        Computer.count += 1
        self.home = TOP / f"home{Computer.count}"
        self.data, self.run = self.home / "d", self.home / "run"
        self.browser, self.own = self.data / "SafariQt/SafariQt/bifrost", self.data / "huginn/sync"
        for folder in (self.browser, self.own, self.run, self.home / "c", self.home / "Documents/Notes"):
            folder.mkdir(parents=True)
        self.file, self.meet = self.browser / "key", self.home / "meet"
        self.ring(mode=mode, items={ATTRS: key.hex()} if key else {}, **ring)
        self.use()
        if file is not None:
            self.file.write_text(file.hex() if isinstance(file, bytes) else file)
            self.file.chmod(0o600)
        for key_, folder in synced:                               # this key's own records, as a round leaves them
            (folder_ := getattr(self, folder)).mkdir(exist_ok=True)
            (folder_ / "state.sealed").write_bytes(hs.bifrost_seal(key_, "d1", {"device": "d1", "records": [], "known": {}}))
            self.meet.mkdir(exist_ok=True)
            (self.browser / "config.json").write_text(json.dumps({"device": "b1", "folder": str(self.meet)}))

    def use(self):
        os.environ.update(HOME=str(self.home), XDG_DATA_HOME=str(self.data), XDG_CONFIG_HOME=str(self.home / "c"),
                          XDG_RUNTIME_DIR=str(self.run), FAKE_RING=str(self.home))

    def ring(self, **changes):
        path = self.home / "ring.json"
        now = json.loads(path.read_text()) if path.exists() else {}
        now.update(changes)
        path.write_text(json.dumps({k: v for k, v in now.items() if v is not None}))

    def kept(self):
        """The key in the keyring, whatever state it's in."""
        text = json.loads((self.home / "ring.json").read_text())["items"].get(ATTRS)
        key = bytes.fromhex(text) if text else None
        made.update([key] if key else [])
        return key

    def filed(self):
        try:
            return bytes.fromhex(self.file.read_text())
        except (OSError, ValueError):
            return None

    def everything(self):
        """Every file that's the person's, byte for byte (not the stand-in's own)."""
        return {str(p.relative_to(self.home)): p.read_bytes() if p.is_file() else None for p in sorted(self.home.rglob("*"))
                if p.name not in ("argv.log", "told.log", "ring.json", "died", "huginn-sync-key.lock")}

    def asked(self, word):
        log = self.home / "argv.log"
        return sum(word in json.loads(line) for line in log.read_text().splitlines()) if log.exists() else 0


def refused(fn):
    """What it said when it wouldn't, or "" if it went ahead."""
    try:
        fn()
    except (hs.KeyTrouble, ValueError, OSError) as err:
        print("      said:", err)
        return str(err)
    return ""


def background(pc, until, seconds=15):
    """The session's helper, in a thread, until something is so (it never ends by itself, so it's stopped at its next sleep)."""
    stop, real = threading.Event(), time.sleep

    def sleep(s):
        if stop.is_set():
            raise SystemExit
        real(min(s, 0.05))
    hs.time = type("Time", (), {"time": time.time, "monotonic": time.monotonic, "sleep": staticmethod(sleep)})
    thread = threading.Thread(target=lambda: contextlib.suppress(SystemExit).__enter__() or hs.watch(look=0.05, first_wait=0), daemon=True)
    thread.start()
    end = time.time() + seconds
    while time.time() < end and not until():
        real(0.05)
    stop.set()
    thread.join(20)
    hs.time = time
    return until()


# ------------------------------------------------------------------- telling the keyring's answers apart
def answers():
    for what, pc, want in (
            ("an open keyring with the key", Computer(A), ("key", A)),
            ("an open keyring without it", Computer(), ("none", None)),
            ("a locked keyring with the key", Computer(A, mode="locked"), ("locked", None)),
            ("a locked keyring without it", Computer(mode="locked"), ("shut", None)),
            ("no keyring made yet", Computer(mode="nodefault"), ("empty", None)),
            ("no keyring running", Computer(A, mode="silent"), ("silent", None)),
            ("a slow one", Computer(A, mode="slow"), ("silent", None)),
            ("an answer that makes no sense", Computer(A, mode="nonsense"), ("silent", None)),
            ("one that stops between two questions", Computer(A, stops=1), ("silent", None))):
        pc.use()
        got = hs.KeyKeeper().ask()
        ok(f"{what}: {want[0]}", got == want, got[0])
        ok("  and it wasn't asked to unlock or save anything", pc.asked("store") == 0 and (want[0] == "key" or pc.kept() is None or pc.asked("lookup") <= 1))
    pc = Computer()
    pc.ring(items={ATTRS: "not a key"})
    ok("something saved that isn't a key: bad", hs.KeyKeeper().ask() == ("bad", None))
    real, os.environ["PATH"] = os.environ["PATH"], str(TOP / "nothing")
    ok("neither tool installed: silent", hs.KeyKeeper().ask() == ("silent", None))
    os.environ["PATH"] = real


def states():
    mine = [(A, "own")]
    for what, pc, want in (
            ("the key in the keyring", Computer(A, synced=mine), "ready"),
            ("the old file, no keyring", Computer(file=A, mode="silent", synced=mine), "file"),
            ("the old file, a locked keyring", Computer(file=A, mode="locked", synced=mine), "file"),
            ("synced before, locked", Computer(A, mode="locked", synced=mine), "locked"),
            ("synced before, locked and nothing found", Computer(mode="locked", synced=mine), "locked"),
            ("synced before, no answer", Computer(A, mode="silent", synced=mine), "unreachable"),
            ("synced before, the key gone", Computer(synced=mine), "missing"),
            ("the browser synced before, the key gone", Computer(synced=[(A, "browser")]), "missing"),
            ("two keys", Computer(B, file=A), "two"),
            ("a file that isn't a key", Computer(file="zzzz", synced=mine), "damaged"),
            ("an empty file", Computer(file="", synced=mine), "damaged"),
            ("never set up", Computer(), "off"),
            ("never set up, locked", Computer(mode="locked"), "off"),
            ("never set up, no answer", Computer(mode="silent"), "nokeyring")):
        pc.use()
        before = pc.everything()
        s = hs.Sync()
        st = s.status()
        ok(f"{what}: {want}", st["key"] == want, st["key"])
        ok("  with words for it when it's paused", bool(st["keyTitle"]) == (want in hs.KEY_WORDS) and st["on"] == (want in ("ready", "file")))
        ok("  and looking changed nothing", pc.everything() == before)


def no_new_key():
    """Start Syncing makes a key, so never while one may exist."""
    mine = [(A, "own")]
    for what, pc in (
            ("the key behind a lock", Computer(A, mode="locked", synced=mine)),
            ("the key behind a lock, no other trace of it", Computer(A, mode="locked")),
            ("a locked keyring that nobody opens", Computer(mode="locked")),
            ("a slow keyring", Computer(A, mode="slow", synced=mine)),
            ("no answer", Computer(A, mode="silent", synced=mine)),
            ("an answer that makes no sense", Computer(A, mode="nonsense", synced=mine)),
            ("the key gone", Computer(synced=mine)),
            ("a file that isn't a key", Computer(file="zzzz")),
            ("already syncing, from the keyring", Computer(A, synced=mine)),
            ("already syncing, from the file", Computer(file=A, mode="silent", synced=mine)),
            ("two keys", Computer(B, file=A)),
            ("the key behind a lock, opened when asked", Computer(A, mode="locked", opens=True, synced=mine))):
        pc.use()
        before, key = pc.everything(), pc.kept()
        said = refused(lambda pc=pc: hs.Sync().setup(str(pc.home / "new place")))
        ok(f"no new key with {what}", said and pc.kept() == key, said)
        ok("  and nothing changed", pc.everything() == before)
    pc = Computer(file="")
    pc.file.unlink()
    pc.file.mkdir()                                               # (a file that can't be read, whoever runs this)
    ok("no new key with a file that can't be read", refused(lambda: hs.Sync().setup(str(pc.meet))) and pc.kept() is None)
    pc = Computer()
    hs.Sync().setup(str(pc.meet))
    ok("with a working keyring and no key, it starts", pc.kept() and hs.Sync().key_state == "ready")
    ok("  and says so in the browser's settings", json.loads((pc.browser / "config.json").read_text())["folder"] == str(pc.meet))
    pc = Computer(mode="locked", opens=True)
    hs.Sync().setup(str(pc.meet))
    ok("a locked keyring that's opened when asked: it starts", pc.kept() and hs.Sync().key_state == "ready")


def never_a_file():
    """Setting up or joining keeps the key in the keyring, or changes nothing and says why."""
    ways = (("set up", lambda s, pc: s.setup(str(pc.home / "a/new/place"))), ("join", lambda s, pc: s.join(hs.bifrost_key_text(C, B), str(pc.home / "a/new/place"))))
    for way, do in ways:
        for what, ring in (("no keyring", {"mode": "silent"}), ("a slow one", {"mode": "slow"}), ("one that stays locked", {"mode": "locked"}),
                           ("one that isn't made, and isn't wanted", {"mode": "nodefault"}), ("one that makes no sense", {"mode": "nonsense"}),
                           ("one that refuses", {"refuses": True}), ("one that says it saved, and didn't", {"lies": True}),
                           ("a power cut before it's saved", {"dies": "before"})):
            pc = Computer(**ring)
            (pc.browser / "config.json").write_text('{"device": "b1", "folder": "/somewhere", "odd":   1}')
            before = pc.everything()
            said = refused(lambda do=do, pc=pc: do(hs.Sync(), pc))
            ok(f"{way} with {what}: says why", len(said) > 20)
            ok("  and every file is as it was, byte for byte", pc.everything() == before and pc.kept() is None)
        pc = Computer()
        do(hs.Sync(), pc)
        ok(f"{way} with a working keyring", pc.kept() == hs.Sync().secret and pc.kept() and not pc.file.exists())
        names = [name for name, data in pc.everything().items() if data and (pc.kept().hex().encode() in data or pc.kept() in data)]
        ok("  and the key is in no file", not names, names)
        pc = Computer(mode="nodefault", opens=True)
        do(hs.Sync(), pc)
        ok(f"{way} where a keyring is made when asked", pc.kept() and not pc.file.exists())
    pc = Computer(stops=7)                                        # saved, and the power went before the settings were written
    said = refused(lambda: hs.Sync().setup(str(pc.meet)))
    pc.ring(stops=None, mode="open")
    s = hs.Sync()
    ok("a power cut just after it's saved: the key is found again, and sync asks for the folder",
       said and s.key_state == "ready" and s.secret == pc.kept() and "folder" in s.run()["error"], said)


def joining_again():
    for what, pc in (("the key gone", Computer(synced=[(A, "own")])), ("a file that isn't a key", Computer(file="zzzz", synced=[(A, "own")]))):
        pc.use()
        hs.Sync().join(hs.bifrost_key_text(C), str(pc.meet))
        s = hs.Sync()
        ok(f"joining puts right {what}", s.secret == C and s.key_state == "ready" and not s.run()["error"])
    for what, pc in (("the keyring", Computer(A, synced=[(A, "own")])), ("the old file", Computer(file=A, synced=[(A, "own")]))):
        pc.use()
        before, key = pc.everything(), pc.kept()
        ok(f"joining another group doesn't replace a key in use from {what}", refused(lambda: hs.Sync().join(hs.bifrost_key_text(C), str(pc.meet)))
           and pc.kept() == key and pc.everything() == before)
    pc = Computer()
    key, real = io.StringIO(hs.bifrost_key_text(C)), sys.stdin
    sys.stdin = key
    code = hs.main(["join", "-", str(pc.meet)])
    sys.stdin = real
    ok("the command takes a pairing key through its input, off the command line", code == 0 and pc.kept() == C)
    ok("  and says what went wrong without a traceback", Computer(mode="silent") and hs.main(["setup", str(pc.meet)]) == 1)


def start_up(name):
    """The computer starts again."""
    hs.boot_id = lambda: name


def moving():
    mine = [(A, "own"), (A, "browser")]
    # an ordinary move
    start_up("one")
    pc = Computer(file=A, synced=mine)
    hs.Sync().move_key()
    s = hs.Sync()
    ok("the old file's key is saved in the keyring, and the file stays", pc.kept() == A and pc.filed() == A and s.key_state == "moving" and s.secret == A)
    hs.Sync().move_key()
    ok("  looking again in the same start-up leaves it there", pc.filed() == A)
    start_up("two")
    pc.ring(mode="silent")
    hs.Sync().move_key()
    ok("  a later start-up where the keyring doesn't answer leaves it there, and syncs from it",
       pc.filed() == A and hs.Sync().secret == A and not hs.Sync().run()["error"])
    pc.ring(mode="locked")
    hs.Sync().move_key()
    ok("  and so does one where it's locked", pc.filed() == A and hs.Sync().secret == A)
    pc.ring(mode="open")
    hs.Sync().move_key()
    ok("  a later start-up that reads it back: the file goes", pc.kept() == A and not pc.file.exists() and hs.Sync().key_state == "ready")
    ok("  and no key is in the note of the move", A.hex() not in (pc.own / "key-move.json").read_text())
    pc.ring(mode="silent")
    ok("  after that, no answer means waiting", hs.Sync().key_state == "unreachable" and refused(lambda: hs.Sync().setup(str(pc.meet))))

    # keyrings that let it down
    start_up("one")
    for what, ring in (("no keyring", {"mode": "silent"}), ("a slow one", {"mode": "slow"}), ("a locked one", {"mode": "locked"}),
                       ("one that isn't made yet", {"mode": "nodefault", "opens": True}), ("one that makes no sense", {"mode": "nonsense"}),
                       ("one that refuses", {"refuses": True}), ("one that says it saved, and didn't", {"lies": True})):
        pc = Computer(file=A, synced=mine, **ring)
        before = pc.everything()
        for boot in ("one", "two", "three"):
            start_up(boot)
            hs.Sync().move_key()
        s = hs.Sync()
        ok(f"three start-ups with {what}: nothing is deleted or changed", pc.everything() == before and pc.kept() is None)
        ok("  it still syncs, from the file", s.key_state == "file" and s.secret == A and not s.run()["error"])
        ok("  and nobody was asked for a password in the background", ring.get("mode") not in ("locked", "nodefault") or not pc.asked("store") + pc.asked("lookup"))
    start_up("one")
    pc = Computer(file=A, synced=mine)
    hs.Sync().move_key()
    pc.ring(items={})                                             # (it was never written to the disk)
    start_up("two")
    hs.Sync().move_key()
    ok("a keyring that lost it over a restart: the file stays, and it's saved again", pc.filed() == A and pc.kept() == A)
    pc.ring(items={})
    start_up("three")
    hs.Sync().move_key()
    ok("  however many times", pc.filed() == A)
    start_up("four")
    hs.Sync().move_key()
    ok("  until one start-up reads what an earlier one saved", not pc.file.exists() and pc.kept() == A)
    for left in range(1, 9):                                      # it works at first, then stops answering, after each question
        start_up("one")
        pc = Computer(file=A, synced=mine, stops=left)
        hs.Sync().move_key()
        start_up("two")
        hs.Sync().move_key()
        ok(f"a keyring that stops after {left} answers: the file stays and is used", pc.filed() == A and hs.Sync().secret == A)
    start_up("")
    pc = Computer(file=A, synced=mine)
    hs.Sync().move_key()
    hs.Sync().move_key()
    ok("when start-ups can't be told apart, the file stays", pc.filed() == A)

    # in the background
    start_up("one")
    pc = Computer(file=A, synced=mine)
    ok("the background moves it", background(pc, lambda: (pc.own / "key-move.json").exists()) and pc.kept() == A and pc.filed() == A)
    start_up("two")
    ok("  and takes the file away after a restart", background(pc, lambda: not pc.file.exists()) and pc.kept() == A)


def two_keys():
    start_up("one")
    for what, pc, want in (("the file's opens what was synced", Computer(B, file=A, synced=[(A, "own"), (A, "browser")]), A),
                           ("the keyring's does", Computer(A, file=B, synced=[(A, "own"), (A, "browser")]), A),
                           ("only the browser has synced", Computer(B, file=A, synced=[(A, "browser")]), A)):
        pc.use()
        start_up("one")
        ok(f"two keys, and {what}: that one is used", hs.Sync().secret == want)
        hs.Sync().move_key()
        ok("  it's in the keyring, and the file stays", pc.kept() == want and pc.file.exists())
        start_up("two")
        hs.Sync().move_key()
        ok("  until after a restart", pc.kept() == want and not pc.file.exists() and hs.Sync().secret == want)
    for what, synced in (("each opens some of it", [(A, "own"), (B, "browser")]), ("neither opens it", [(C, "own")]), ("nothing was synced", [])):
        pc = Computer(B, file=A, synced=synced)
        before = pc.everything()
        for boot in ("one", "two", "three"):
            start_up(boot)
            hs.Sync().move_key()
        ok(f"two keys, and {what}: both are kept, and sync is paused", hs.Sync().key_state == "two" and pc.kept() == B and pc.filed() == A and pc.everything() == before)
        ok("  and no new key is made", refused(lambda pc=pc: hs.Sync().setup(str(pc.meet))) and pc.kept() == B and pc.filed() == A)
        hs.Sync().join(hs.bifrost_key_text(C), str(pc.meet))
        ok("  joining again settles it", hs.Sync().secret == C and pc.filed() == A and not hs.Sync().run()["error"])
        hs.Sync().move_key()
        pc.ring(mode="silent")
        ok("  the file's key isn't used again, even with no answer", hs.Sync().secret is None and hs.Sync().key_state == "unreachable")
        pc.ring(mode="open")
        start_up("four")
        hs.Sync().move_key()
        ok("  and the file goes after the next restart", not pc.file.exists() and pc.kept() == C)
    pc = Computer(B, file=A, mode="locked", synced=[(B, "own")])
    ok("an old file from another group isn't used while the keyring is locked", hs.Sync().key_state == "locked" and hs.Sync().secret is None)


def power_cuts():
    """The computer stops dead before and after every step of the move that touches the disk or the keyring."""
    import subprocess

    def until_cut(at, work):
        """Runs `work` in a process of its own that dies at its at-th step. True when it got to the end instead."""
        pid = os.fork()
        if pid == 0:
            left = [at]

            def step():
                if left[0] == 0:
                    os._exit(9)
                left[0] -= 1

            def watched(real):
                def call(*args, **kw):
                    step()
                    out = real(*args, **kw)
                    step()
                    return out
                return call
            subprocess.run, os.replace, os.unlink = watched(subprocess.run), watched(os.replace), watched(os.unlink)
            Path.unlink = watched(Path.unlink)
            try:
                work()
            except BaseException:                                 # noqa: BLE001 — told to the parent
                os._exit(3)
            os._exit(0)
        code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
        assert code in (0, 9), code
        return code == 0

    for what, before, make in (
            ("saving it again, after the keyring lost it", ("one",), lambda: Computer(file=A, synced=[(A, "own"), (A, "browser")])),
            ("saving it", (), lambda: Computer(file=A, synced=[(A, "own"), (A, "browser")])),
            ("taking the file away", ("one",), lambda: Computer(file=A, synced=[(A, "own"), (A, "browser")])),
            ("putting right an old key in the keyring", (), lambda: Computer(B, file=A, synced=[(A, "own")]))):
        at, done, fine = 0, False, True
        while not done:
            pc = make()
            for boot in before:
                start_up(boot)
                hs.Sync().move_key()
            if "again" in what:
                pc.ring(items={})
            start_up("cut")
            done = until_cut(at, lambda: hs.Sync().move_key())
            found = A in (pc.kept(), pc.filed()) and hs.Sync().secret == A
            if "away" not in what:
                hs.Sync().move_key()                              # (only the program stopped, not the computer)
                found = found and pc.file.exists()
            for boot in ("later", "later still"):
                start_up(boot)
                hs.Sync().move_key()
            found = found and pc.kept() == A and not pc.file.exists() and hs.Sync().secret == A
            if not found:
                fine = False
                print("      lost after step", at)
            at += 1
        ok(f"stopped at each of {at - 1} points while {what}: the key is there, and the move finishes later", fine and at > 10)


def unlocking():
    pc = Computer(A, mode="locked", opens=True, synced=[(A, "own")])
    s = hs.Sync()
    ok("a round while it's locked says why, and sends nothing", "locked" in s.run()["error"] and not list(pc.meet.iterdir()))
    s.unlock()
    ok("Unlock brings sync back", s.key_state == "ready" and s.secret == A and not s.run()["error"])
    pc = Computer(A, mode="locked", synced=[(A, "own")])
    ok("Unlock, and nobody types the password", refused(hs.Sync().unlock) == hs.STILL_LOCKED and pc.kept() == A)


def leaving():
    mine = [(A, "own"), (A, "browser")]
    for what, pc in (("a locked keyring", Computer(A, mode="locked", synced=mine)), ("no answer", Computer(A, mode="silent", synced=mine)),
                     ("a keyring that keeps it", Computer(A, sticks=True, synced=mine)),
                     ("the old file and a locked keyring", Computer(A, file=A, mode="locked", synced=mine))):
        pc.use()
        before = pc.everything()
        ok(f"Stop Syncing with {what} says no", refused(hs.Sync().leave) and pc.kept() == A and pc.everything() == before)
    for what, pc in (("the key in the keyring", Computer(A, synced=mine)), ("the old file, no keyring", Computer(file=A, mode="silent", synced=mine)),
                     ("the key gone", Computer(synced=mine))):
        pc.use()
        hs.Sync().leave()
        ok(f"Stop Syncing with {what}", pc.kept() is None and not pc.file.exists() and hs.Sync().key_state in ("off", "nokeyring"))


def asking_once():
    """A locked keyring is asked for once in each sign-in, only where sync is set up."""
    start_up("one")
    told = lambda pc: (pc.home / "told.log").read_text() if (pc.home / "told.log").exists() else ""  # noqa: E731 — two words, used below
    pc = Computer(A, mode="locked", synced=[(A, "own")])
    hs.wake_keyring(hs.Sync())
    ok("locked at sign-in: it's asked for, then a notification says where", pc.asked("lookup") == 1 and told(pc).count("Unlock your keyring in Settings › Sync.") == 1, told(pc))
    hs.wake_keyring(hs.Sync())
    ok("  once", pc.asked("lookup") == 1 and told(pc).count("\n") == 1)
    pc = Computer(A, mode="locked", opens=True, synced=[(A, "own")])
    ok("  opened when asked: it syncs, with nothing more said", hs.wake_keyring(hs.Sync()).secret == A and not told(pc))
    pc = Computer(file=A, mode="locked", opens=True, synced=[(A, "own")])
    ok("the old file and a locked keyring: opened, so the key can move", background(pc, lambda: (pc.own / "key-move.json").exists()) and pc.kept() == A)
    pc = Computer(file=A, mode="locked", synced=[(A, "own")])
    ok("  not opened: it carries on from the file, with nothing said", hs.wake_keyring(hs.Sync()).secret == A and not told(pc))
    for what, pc in (("sync was never set up", Computer(mode="locked")), ("no keyring answers", Computer(A, mode="silent", synced=[(A, "own")]))):
        pc.use()
        hs.wake_keyring(hs.Sync())
        ok(f"nobody is asked when {what}", not pc.asked("store") + pc.asked("lookup") and not told(pc))


def what_settings_hears():
    start_up("one")
    pc = Computer(file=A, mode="locked", synced=[(A, "own")])
    st = hs.Sync().status()
    ok("an unprotected key, with a keyring to unlock", st["on"] and st["key"] == "file" and st["keyUnlock"] and st["keyWhere"] == "in an ordinary file")
    pc.ring(mode="open")
    hs.Sync().move_key()
    ok("moving", hs.Sync().status()["key"] == "moving")
    start_up("two")
    hs.Sync().move_key()
    st = hs.Sync().status()
    ok("moved, and said until it's been read", st["key"] == "ready" and st["keyMoved"])
    hs.Sync().seen_move()
    ok("  and not after", not hs.Sync().status()["keyMoved"])
    ok("no words have a key, or call the system by its old name", all("Huginn" not in " ".join(words) for words in hs.KEY_WORDS.values()))


def in_the_background():
    hs.Sync.look_again, real = lambda self: 0.2 if self.key_state != "off" else 1e9, hs.Sync.look_again
    pc = Computer(A, mode="silent", synced=[(A, "own")])
    threading.Timer(1.5, lambda: pc.ring(mode="open")).start()
    ok("a keyring that's slow at sign-in: sync starts once it answers", background(pc, lambda: pc.meet.is_dir() and any(pc.meet.rglob("*.huginnos"))))
    hs.Sync.look_again = real
    s = hs.Sync()
    for state, want in (("off", float("inf")), ("locked", 60), ("unreachable", 60), ("ready", 600), ("file", 600), ("nokeyring", 600)):
        s.key_state = state
        ok(f"asked again when {state}: {want}", s.look_again() == want)


CHECKS = [answers, states, no_new_key, never_a_file, joining_again, moving, two_keys, power_cuts, unlocking, leaving, asking_once, what_settings_hears, in_the_background]

# --------------------------------------------------------------------------------------------------- all of it
try:
    for check in CHECKS:
        print(f"-- {check.__name__}")
        check()
    print("-- no key in anything said, or on a command line")
    said = heard.getvalue() + "".join(p.read_text() for p in TOP.glob("home*/*.log"))
    for key in made:
        text = hs.bifrost_key_text(key)
        shown = [form for form in (key.hex(), key.hex().upper(), text, text.replace("-", ""), repr(key), hs._b64e(key)) if form in said]
        ok("a key wasn't shown", not shown)
finally:
    shutil.rmtree(TOP, ignore_errors=True)
print(f"{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
