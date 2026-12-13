#!/usr/bin/env python3
"""Clipboard history changed by several programs at once (safety audit F44): each copy is a process of its own, and the
panel and Settings change the same list. Real processes copy, pin, remove and clear together: nothing copied is lost,
nothing removed comes back, what's pinned stays. A damaged list is kept aside and said, never taken for an empty one.
Usage: clipboard_lock_test.py <kit root>  (not as root)"""
import contextlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root")
home = tempfile.mkdtemp(prefix="clipboard-lock-")
BIN = Path(home) / "bin"
BIN.mkdir()
(BIN / "notify-send").write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{home}/told.log"\n')
(BIN / "wl-paste").write_text('#!/bin/sh\n[ "$1" = --list-types ] && echo text/plain && exit 0\nprintf "%s" "$FAKE_CLIP"\n')
for f in BIN.iterdir():
    f.chmod(0o755)
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/d", XDG_CONFIG_HOME=home + "/c", XDG_RUNTIME_DIR=home + "/r", QT_QPA_PLATFORM="offscreen",
                  PATH=f"{BIN}:{os.environ['PATH']}")
Path(home, "r").mkdir(mode=0o700)
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
import huginn_clipboard as hc  # noqa: E402
import huginn_store  # noqa: E402

passed = failed = 0


def ok(what, cond, extra=""):
    global passed, failed
    passed, failed = (passed + 1, failed) if cond else (passed, failed + 1)
    print("ok  " if cond else "FAIL", what, "" if cond else str(extra)[:600], flush=True)


def told():
    time.sleep(0.3)
    f = Path(home) / "told.log"
    text = f.read_text() if f.exists() else ""
    f.unlink(missing_ok=True)
    return text


def programs(*codes):
    """Each piece of code in a program of its own, all let go at the same moment."""
    gate = Path(home) / "go"
    gate.unlink(missing_ok=True)
    head = (f"import sys, os, time; sys.path.insert(0, {str(KIT / 'apps')!r}); import huginn_clipboard as hc, huginn_store\n"
            f"while not os.path.exists({str(gate)!r}): time.sleep(0.001)\n")
    running = [subprocess.Popen([sys.executable, "-c", head + c], stderr=subprocess.PIPE, text=True) for c in codes]
    time.sleep(0.8)
    gate.touch()
    said = [p.communicate(timeout=90)[1] for p in running]
    return [x for p, x in zip(running, said) if p.returncode or x]


def texts():
    return {(hc.DIR / r["file"]).read_text() for r in hc.entries()}


def payloads():
    return {p.name for p in hc.DIR.iterdir() if hc.PAYLOAD.fullmatch(p.name)}


def again():
    shutil.rmtree(hc.DIR, ignore_errors=True)


INDEX = hc.DIR / "index.json"

# 1. twelve programs each copying three things
hc.FLAG.parent.mkdir(parents=True)
hc.FLAG.touch()
bad = programs(*(f"for n in range(3): hc.add(f'copy {i} {{n}}'.encode(), 'text')" for i in range(12)))
want = {f"copy {i} {n}" for i in range(12) for n in range(3)}
ok("twelve programs copying at once: all 36 things are kept", not bad and texts() == want, (bad[:1], len(texts())))
ok("…each file there once", len(payloads()) == 36)
modes = {p.name: oct(stat.S_IMODE(p.stat().st_mode)) for p in hc.DIR.iterdir()}
ok("…all readable only by you, the folder too", set(modes.values()) == {"0o600"} and stat.S_IMODE(hc.DIR.stat().st_mode) == 0o700, modes)

# 2. copying, pinning and removing at once
again()
rows = [hc.add(f"old {n}".encode(), "text") for n in range(20)]
pins, goes = [r["id"] for r in rows[:8]], [r["id"] for r in rows[8:16]]
bad = programs(*(f"for x in {pins[i::2]!r}: hc.pin(x, True)" for i in range(2)), *(f"for x in {goes[i::2]!r}: hc.remove(x)" for i in range(2)),
               *(f"for n in range(5): hc.add(f'new {i} {{n}}'.encode(), 'text')" for i in range(4)))
now = {r["id"]: r for r in hc.entries()}
ok("pinning, removing and copying at once: every pin took", not bad and all(now.get(i, {}).get("pinned") for i in pins), bad[:1])
ok("…nothing removed came back", not set(goes) & set(now) and not any(p.startswith(tuple(goes)) for p in payloads()))
ok("…nothing copied meanwhile was lost", {f"new {i} {n}" for i in range(4) for n in range(5)} <= texts())
ok("…and every entry has its file, every file its entry", payloads() == {r["file"] for r in now.values()})

# 3. clearing while copying; past the 50 kept
bad = programs("hc.clear()", "hc.clear()", *(f"for n in range(20): hc.add(f'late {i} {{n}}'.encode(), 'text')" for i in range(4)))
now = hc.entries()
ok("clearing while things are copied: the pinned stay", not bad and {r["id"] for r in now if r.get("pinned")} == set(pins), bad[:1])
ok("…at most 50 others, with no file left over or missing", len([r for r in now if not r.get("pinned")]) <= 50 and payloads() == {r["file"] for r in now})
ok("…the older things are gone", not any(t.startswith("new") or t in {f"old {n}" for n in range(16, 20)} for t in texts()))

# 4. turned off while a copy is under way: it doesn't slip in after
again()
hc.add(b"before", "text")
hc.FLAG.unlink()
ok("a copy that was waiting its turn when history was turned off isn't kept", hc.add(b"after", "text", wanted=hc.enabled) == {} and "after" not in texts())
hc.FLAG.touch()
env = dict(os.environ, FAKE_CLIP="from the watcher", CLIPBOARD_STATE="data")
r = subprocess.run([sys.executable, str(KIT / "apps/huginn_clipboard.py"), "store"], input=b"from the watcher", env=env, capture_output=True)
ok("the watcher's own command keeps a copy", r.returncode == 0 and "from the watcher" in texts(), r)
hc.set_enabled(False)
ok("turning history off empties it", not payloads() and hc.entries() == [] and not hc.enabled())
hc.FLAG.touch()


# 5. a damaged index
def filled():
    again()
    told()
    rows = [hc.add(f"thing {n}".encode(), "text") for n in range(6)]
    hc.pin(rows[1]["id"], True)
    hc.pin(rows[4]["id"], True)
    return {rows[1]["id"], rows[4]["id"]}


for name, spoil in (("cut short", lambda b: b[:len(b) // 2]), ("with one byte wrong", lambda b: b[:40] + b"\x00\xff\"" + b[43:]), ("emptied", lambda b: b""),
                    ("not a list", lambda b: b'{"a": 1}')):
    pinned = filled()
    INDEX.write_bytes(spoil(INDEX.read_bytes()))
    spoilt = INDEX.read_bytes()
    ok(f"an index {name}: the panel still shows all six, and moves nothing", len(hc.entries()) == 6 and INDEX.read_bytes() == spoilt)
    hc.add(b"one more", "text")
    kept = list(hc.DIR.glob("index.json.damaged-*"))
    ok("…the next copy is added to them", texts() == {f"thing {n}" for n in range(6)} | {"one more"}, texts())
    ok("…what was pinned still is, and only that", {r["id"] for r in hc.entries() if r.get("pinned")} == pinned)
    ok("…the damaged list is kept aside, private", len(kept) == 1 and kept[0].read_bytes() == spoilt and stat.S_IMODE(kept[0].stat().st_mode) == 0o600, kept)
    said = told()
    ok("…and it's said, without what was copied", "damaged" in said and "thing" not in said and "one more" not in said, said)

pinned = filled()
(hc.DIR / "pinned.json").unlink()
INDEX.write_bytes(b"")
hc.add(b"one more", "text")
ok("with nothing left to say what was pinned, all that's found is kept as pinned", sum(bool(r.get("pinned")) for r in hc.entries()) == 6 and len(hc.entries()) == 7)

pinned = filled()
INDEX.write_bytes(INDEX.read_bytes()[:30])
hc.clear()
ok("clearing a damaged history: the pinned stay, the rest goes, the damaged list too",
   {r["id"] for r in hc.entries()} == pinned and len(payloads()) == 2 and not list(hc.DIR.glob("*.damaged-*")))

pinned = filled()
spoilt = INDEX.read_bytes()[:-9]
INDEX.write_bytes(spoilt)
real = huginn_store.write_json


def full(*_a, **_k):
    raise OSError(28, "No space left on device")


huginn_store.write_json = full
try:
    hc.add(b"no room", "text")
    ok("a full disk is an error", False)
except OSError:
    ok("a full disk while putting it right: the index is back where it was, nothing half kept", INDEX.read_bytes() == spoilt and len(payloads()) == 6
       and not list(hc.DIR.glob("*.damaged-*")))
huginn_store.write_json = real

# 6. old and new versions
again()
hc.DIR.mkdir(parents=True)
name = "1765000000000-0123456789abcdef.txt"
(hc.DIR / name).write_text("from before")
INDEX.write_text(json.dumps([{"id": name[:-4], "kind": "text", "file": name, "hash": "0123456789abcdef", "at": time.time(), "pinned": True, "preview": "from before",
                              "lines": 1, "chars": 11}]))
INDEX.chmod(0o644)
hc.add(b"new", "text")
back = json.loads(INDEX.read_text())
ok("a history from before loads, and is written as before (so an older version reads it)", isinstance(back, list) and texts() == {"from before", "new"}
   and set(back[0]) == set(back[1]), back)
ok("…its index is private from then on", stat.S_IMODE(INDEX.stat().st_mode) == 0o600)

# 7. the panel doesn't wait for someone else's lock
from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer  # noqa: E402

app = QCoreApplication(sys.argv[:1])
panel = hc.qt_history()
ident = panel.items[0]["id"]
with huginn_store.locked(INDEX):
    t = time.monotonic()
    panel.pin(ident, True)
    ok("the panel answers at once while another program is changing the list", time.monotonic() - t < 0.2)
end = time.monotonic() + 5
while time.monotonic() < end and not all(r["pinned"] for r in panel.items):
    loop = QEventLoop()
    QTimer.singleShot(30, loop.quit)
    loop.exec()
ok("…and shows the change once it's made", all(r["pinned"] for r in panel.items), panel.items)
hc.LOCK_WAIT = 0.2
with huginn_store.locked(INDEX):
    t = time.monotonic()
    with contextlib.suppress(huginn_store.Busy):
        hc.remove(ident)
    ok("a lock nobody lets go of isn't waited for for ever", 0.15 < time.monotonic() - t < 2 and hc.find(ident))

shutil.rmtree(home, ignore_errors=True)
print(f"clipboard_lock: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
