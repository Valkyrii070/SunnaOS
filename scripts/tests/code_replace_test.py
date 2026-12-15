#!/usr/bin/env python3
"""Forge's Replace All across a project (audit F41): done in the background, with progress and Cancel, one at a time;
each file whole or not at all, with its permissions, encoding and line endings; a file that changed since it was
searched, has changes not saved in a tab, is a link or is read-only is never written over silently; and afterwards it
says what became of each file, also when the window closes part-way.
Usage: code_replace_test.py <kit root>   (QT_QPA_PLATFORM=offscreen; not as root)"""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("not as root: this test needs files it may not change")
KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
UI = len(sys.argv) > 2 and sys.argv[2] == "ui"
home = sys.argv[3] if UI else tempfile.mkdtemp(prefix="codereplace-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/data", XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache", XDG_RUNTIME_DIR=home + "/run",
                  QT_QPA_PLATFORM="offscreen", HUGINN_SHOT_DELAY="60000")
Path(home, "run").mkdir(mode=0o700, exist_ok=True)
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
from PySide6.QtCore import QEventLoop, QMetaObject, QTimer, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
import huginn_code as hc  # noqa: E402
from forge_qml import code_search
import huginn_code_more as more  # noqa: E402
import huginn_store  # noqa: E402

passed = failed = 0
T = Path(home)


def ok(what, cond, extra=""):
    global passed, failed
    passed, failed = (passed + 1, failed) if cond else (passed, failed + 1)
    print("ok  " if cond else "FAIL", what, "" if cond else str(extra)[:900], flush=True)


def spin(ms=30):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def wait(cond, secs=15.0):
    end = time.monotonic() + secs
    while time.monotonic() < end and not cond():
        spin()
    return bool(cond())


def project(name, files):
    root = T / name
    for rel, data in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data if isinstance(data, bytes) else data.encode())
    return root


real_write = huginn_store.write_bytes


class Slow:
    """Every save in the project waits to be let through, one at a time."""
    def __init__(self, root):
        self.root, self.begun, self.go, self.threads = str(root), threading.Semaphore(0), threading.Semaphore(0), set()

    def __call__(self, path, *a, **k):
        if str(path).startswith(self.root):
            self.threads.add(threading.current_thread())
            self.begun.release()
            self.go.acquire(timeout=20)
        return real_write(path, *a, **k)

    def __enter__(self):
        huginn_store.write_bytes = self
        return self

    def __exit__(self, *_):
        huginn_store.write_bytes = real_write
        for _ in range(50):
            self.go.release()


if UI:
    bad = []
    qInstallMessageHandler(lambda kind, ctx, msg: bad.append(msg) if ".qml" in msg else None)
    root = project("uiproj", {f"f{n}.txt": "apple\n" for n in range(4)})
    import huginn_app as ha  # noqa: E402

    def items(item):
        for k in item.childItems():
            yield k
            yield from items(k)

    def find(win, name):
        return next((k for k in items(win.contentItem()) if k.objectName() == name and k.isVisible()), None)

    def sheet(win):
        s = win.property("sheet")
        return (s.toVariant() if hasattr(s, "toVariant") else s) or {}

    def press(win, text):
        QMetaObject.invokeMethod([k for k in items(win.contentItem()) if k.isVisible() and k.property("text") == text and k.metaObject().indexOfSignal("clicked()") >= 0][-1], "clicked")      # (the sheet's, over the panel's)

    def steps(engine):
        try:
            win = engine.rootObjects()[0]
            be = engine.rootContext().contextProperty("Backend")
            win.setProperty("panel", "search")
            find(win, "searchBox").setProperty("text", "apple")
            be.search("apple", False, False, False)
            wait(lambda: be.results)
            next(k for k in items(win.contentItem()) if k.property("placeholder") == "Replace with (optional)").setProperty("text", "pear")
            spin(100)
            QMetaObject.invokeMethod(find(win, "replaceAllBtn"), "clicked")
            ok("the window asks first, with the count", wait(lambda: sheet(win).get("title") == "Replace 4 places in 4 files?"), sheet(win))
            with Slow(root) as slow:
                press(win, "Replace All")
                ok("…then shows how far it is, with Cancel, and no second Replace All", wait(lambda: find(win, "replaceStopBtn") is not None) and find(win, "replaceAllBtn") is None)
                wait(lambda: slow.begun.acquire(blocking=False))
                win.close()
                spin(100)
                ok("closing part-way: the window stays, and asks", win.isVisible() and sheet(win).get("title") == "Forge is still replacing", sheet(win))
                ok("…with words that fit", find(win, "sureLine") is not None and find(win, "sureLine").height() > 20)
                press(win, "Stop")
                spin(50)
                slow.go.release()
                ok("…Stop: it says what was changed and what wasn't", wait(lambda: sheet(win).get("kind") == "replaced"), sheet(win))
            rows = sheet(win).get("report", {}).get("rows", [])
            done = [r["name"] for r in rows if r["group"].startswith("Changed and saved")]
            ok("…just as the files are", len(rows) == 4 and len(done) == 1 and all(((root / r["name"]).read_text() == "pear\n") == (r["name"] in done) for r in rows), rows)
            lst = find(win, "replacedList")
            ok("…each in the list", lst is not None and lst.property("count") == 4 and lst.height() > 100)
            spin(200)
            win.grabWindow().save(os.environ.get("CODEREPLACE_SHOT") or str(T / "replaced.png"))
            press(win, "Done")
            win.close()
            spin(50)
            ok("with nothing running the window just closes", not win.isVisible())
            ok("no QML errors", not bad, bad[:3])
        except Exception:                                    # noqa: BLE001
            traceback.print_exc()
            ok("the window", False)
        QGuiApplication.instance().quit()

    class E(ha.QQmlApplicationEngine):
        def load(self, *a):
            super().load(*a)
            QTimer.singleShot(1500, lambda: steps(self))
    ha.QQmlApplicationEngine = E
    sys.argv = ["huginn_app.py", "code", str(root), "--shot", str(T / "unused.png")]
    try:
        ha.main()
    except SystemExit:
        pass
    sys.exit(1 if failed or not passed else 0)

app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
c = hc.Code()
said, ready, told = [], [], []
c.said.connect(lambda t, w: said.append(t))
c.replaceReady.connect(ready.append)
c.replaceDone.connect(told.append)


def begin(root, q, *opts):
    """The project opened (again) and searched."""
    if c.root != str(root):
        c.openFolder(str(root))
    c.search(q, *(opts or (True, False, False)))
    wait(lambda: not c.searching)


def look(q, r, *opts):
    ready.clear(), told.clear(), said.clear()
    why = c.replacePreview(q, r, *(opts or (True, False, False)))
    wait(lambda: not c.replacing["phase"])
    return why


def do():
    told.clear()
    why = c.replaceAll()
    wait(lambda: told)
    return why


def group(start):
    return {r["name"]: r["note"] for r in (told[-1]["rows"] if told else []) if r["group"].startswith(start)}


SAVED, TAB, LEFT, WRONG, REST = "Changed and saved", "Changed in their tab", "Left as they were", "Not changed", "Not reached"

# ==================================================================== each file kept as it is, outside the words replaced
kinds = {"plain.txt": b"say apple\n", "crlf.txt": b"apple\r\nb\r\napple", "mixed.txt": b"a\r\nb\napple\rc\r\nd apple\n\r\n", "bom.txt": b"\xef\xbb\xbfapple\r\n",
         "latin.txt": b"caf\xe9 apple\n", "utf16.txt": b"\xff\xfe" + "apple é\r\nx".encode("utf-16-le"), "astral.txt": "😀 apple 😀\n".encode(), "run.sh": b"#!/bin/sh\necho apple\n"}
p = project("kinds", kinds)
os.chmod(p / "run.sh", 0o750)
os.chmod(p / "plain.txt", 0o640)
begin(p, "apple")
found = {h["path"] for h in c.results}
look("apple", "kiwi")
ok("looking changes nothing, and counts", all((p / n).read_bytes() == b for n, b in kinds.items()) and ready and ready[-1]["files"] == len(found), (found, ready))
do()
want = {n: (b.replace(b"apple", b"kiwi") if n != "utf16.txt" else b"\xff\xfe" + "kiwi é\r\nx".encode("utf-16-le")) for n, b in kinds.items() if n in found}
for n, b in want.items():
    ok(f"{n}: the words replaced, every other byte as it was", (p / n).read_bytes() == b, (p / n).read_bytes())
ok("permissions stay", stat.S_IMODE((p / "run.sh").stat().st_mode) == 0o750 and stat.S_IMODE((p / "plain.txt").stat().st_mode) == 0o640)
ok("each is named, with how many", set(group(SAVED)) == set(want) and group(SAVED).get("crlf.txt") == "2 places" and told[-1]["text"].startswith("Every file was changed."), told)
ok("what each held is in its earlier versions", all(more.history_list(str(p / n)) for n in want))
ok("the search is done again", wait(lambda: not c.searching and not c.results))
ok("no leftovers", not list(p.glob(".*saving")))

p = project("enc", {"utf16be.txt": b"\xfe\xff" + "x apple\r\ny".encode("utf-16-be"), "latin.txt": b"caf\xe9 apple\n", "lines.txt": b"one\r\ntwo\r\n"})
hc_stamp = hc.file_stamp(os.stat(p / "utf16be.txt"))
hc.replace_in_file(str(p / "utf16be.txt"), hc_stamp, lambda t: [[t.index("y"), t.index("y") + 1, "z"]], True)
ok("UTF-16 the other way round, a place after a line end", (p / "utf16be.txt").read_bytes() == b"\xfe\xff" + "x apple\r\nz".encode("utf-16-be"), (p / "utf16be.txt").read_bytes())
begin(p, "apple")
look("apple", "林檎")
if ready:
    do()
ok("a letter the file's encoding can't hold: left alone, with why, never turned into another encoding", (p / "latin.txt").read_bytes() == b"caf\xe9 apple\n"
   and "latin-1" in group(LEFT).get("latin.txt", "") and not (ready and ready[-1]["files"] > 1), (ready, told))
begin(p, "one")
look(r"one\ntwo", r"1\n2\n3", True, True, False)
do()
ok("a line break put in is the file's own kind", (p / "lines.txt").read_bytes() == b"1\r\n2\r\n3\r\n", (p / "lines.txt").read_bytes())

# ==================================================================== files to be careful with
p = project("care", {n + ".txt": "apple\n" for n in ("fine", "since", "ro", "hard", "opened", "typed", "gone", "between")})
out = project("elsewhere", {"other.txt": "apple\n"})
os.link(p / "hard.txt", out / "hard.txt")
(p / "linkout.txt").symlink_to(out / "other.txt")
(p / "linkin.txt").symlink_to(p / "fine.txt")
os.chmod(p / "ro.txt", 0o444)
c.openFolder(str(p))
c.openFile(str(p / "opened.txt"))
c.openFile(str(p / "typed.txt"))
tab = {Path(d.path).name: n for n, d in enumerate(c._docs)}
c._docs[tab["typed.txt"]].text = "apple and typed apple\n"
begin(p, "apple")
c._results = c._results + [{"path": n, "line": 0, "col": 0, "length": 5, "text": ""} for n in ("linkout.txt", "linkin.txt")]      # (as a search that follows links finds them)
(p / "since.txt").write_text("apple, written by something else\n")
look("apple", "kiwi")
ok("the question counts only what will be changed", ready and ready[-1]["files"] == 5 and ready[-1]["skipped"] == 4, ready)
(p / "between.txt").write_text("apple, changed while it was asked\n")
(p / "gone.txt").unlink()
do()
left = group(LEFT)
ok("changed on disk after the search: not written over, and said", (p / "since.txt").read_text().startswith("apple, written") and "changed on disk" in left.get("since.txt", ""), told)
ok("…or while the question was up", (p / "between.txt").read_text().startswith("apple, changed") and "changed on disk" in left.get("between.txt", ""), left)
ok("gone meanwhile: not made again", not (p / "gone.txt").exists() and "gone.txt" in left, left)
ok("read-only: left alone, with why", (p / "ro.txt").read_text() == "apple\n" and "permission" in left.get("ro.txt", ""), left)
ok("a hard link: left alone, with why, and still one file", (p / "hard.txt").read_text() == "apple\n" and os.path.samefile(p / "hard.txt", out / "hard.txt") and "hard link" in left.get("hard.txt", ""), left)
ok("a link out of the project: its file is left alone, with why", (out / "other.txt").read_text() == "apple\n" and "outside" in left.get("linkout.txt", ""), left)
ok("a link inside it: the file changed once, the link still a link", (p / "fine.txt").read_text() == "kiwi\n" and (p / "linkin.txt").is_symlink() and list(group(SAVED)) == ["fine.txt"], told)
ok("an open file shows the new text in its tab; the disk waits for Save", c._docs[tab["opened.txt"]].text == "kiwi\n" and (p / "opened.txt").read_text() == "apple\n" and "opened.txt" in group(TAB))
ok("…one with unsaved typing keeps the typing, and its disk copy isn't touched", c._docs[tab["typed.txt"]].text == "kiwi and typed kiwi\n" and (p / "typed.txt").read_text() == "apple\n" and "typed.txt" in group(TAB))
c.saveAll()

p = project("race", {"a.txt": "apple\n", "b.txt": "apple\n", "t.txt": "apple\n", "u.txt": "apple\n"})
c.openFolder(str(p))
c.openFile(str(p / "t.txt"))
c.openFile(str(p / "u.txt"))
begin(p, "apple")
look("apple", "kiwi")
i = next(n for n, d in enumerate(c._docs) if d.path.endswith("/t.txt"))
c._docs[i].text = "typed while it was asked: apple\n"
c.close(next(n for n, d in enumerate(c._docs) if d.path.endswith("/u.txt")), True)
real_kept = more.history_kept
more.history_kept = lambda path, text: (Path(path).write_text("newer apple\n") if path.endswith("/a.txt") else None, real_kept(path, text))[1]
do()
more.history_kept = real_kept
ok("changed at the very last moment: still not written over", (p / "a.txt").read_text() == "newer apple\n" and "a.txt" in group(LEFT), told)
ok("typed in a tab meanwhile, or a tab closed: left, with why", "tab" in group(LEFT).get("t.txt", "") and "closed" in group(LEFT).get("u.txt", "") and (p / "u.txt").read_text() == "apple\n", told)
for d in c._docs:
    d.text = d.saved

# the search of one folder still going when another opens: its answer isn't taken for the new folder's
p, q = project("first", {f"one{n}.txt": "apple\n" for n in range(60)}), project("second", {"two.txt": "apple\n"})
c.openFolder(str(p))
real_search, hold = code_search.search_files, threading.Event()
code_search.search_files = lambda root, *a, **k: (hold.wait(5) if str(root) == str(p) else None, real_search(root, *a, **k))[1]
c.search("apple", True, False, False)
c.openFolder(str(q))
c.search("apple", True, False, False)
wait(lambda: not c.searching)
hold.set()
spin(600)
code_search.search_files = real_search
ok("a search of the folder open before, done late, isn't taken for this one's", [h["path"] for h in c.results] == ["two.txt"], c.results[:3])

# a workspace of several folders: the same name in two of them is two files
p, q = project("ws1/game", {"same.txt": "apple\n"}), project("ws2/tools", {"same.txt": "apple apple\n", "open.txt": "apple\n"})
c.openFolder(str(p))
why = c.addFolder(str(q))
c.openFile(str(q / "open.txt"))
begin(Path(c.root), "apple")
look("apple", "kiwi")
do()
ok("a workspace: each folder's file changed, and named under its folder", why == "" and (p / "same.txt").read_text() == "kiwi\n" and (q / "same.txt").read_text() == "kiwi kiwi\n"
   and group(SAVED) == {"game/same.txt": "1 place", "tools/same.txt": "2 places"} and list(group(TAB)) == ["tools/open.txt"], (why, told))
for d in c._docs:
    d.text = d.saved

# ==================================================================== saves that fail
p = project("fails", {"a.txt": "apple\n", "shut/b.txt": "apple\n", "c.txt": "apple\n", "big.txt": "apple\n" + "x\n" * 1_100_000})
begin(p, "apple")
look("apple", "kiwi")
os.chmod(p / "shut", 0o555)


def full(path, *a, **k):
    if str(path).endswith("fails/c.txt"):
        raise OSError(28, "No space left on device")
    return real_write(path, *a, **k)


huginn_store.write_bytes = full
do()
huginn_store.write_bytes = real_write
os.chmod(p / "shut", 0o755)
ok("a full disk: the file whole as it was, and said; the rest go on", (p / "c.txt").read_text() == "apple\n" and "No space left" in group(WRONG).get("c.txt", "") and (p / "a.txt").read_text() == "kiwi\n", told)
ok("a folder that takes no new files: never written in place, and said", (p / "shut/b.txt").read_text() == "apple\n" and "permission" in group(WRONG).get("shut/b.txt", ""), told)
ok("too large to keep what it held: left alone, with why", (p / "big.txt").read_bytes()[:5] == b"apple" and "earlier versions" in group(LEFT).get("big.txt", ""), told)
ok("the title counts only what changed", told[-1]["title"] == "Replaced 1 place in 1 file", told[-1]["title"])

# ==================================================================== in the background, one at a time, stopped between files
p = project("many", {f"f{n:02}.txt": "apple\n" for n in range(12)})
begin(p, "apple")
look("apple", "kiwi")
with Slow(p) as slow:
    told.clear()
    t0 = time.monotonic()
    ok("starting it doesn't wait for the disk", c.replaceAll() == "" and time.monotonic() - t0 < 1)
    wait(lambda: slow.begun.acquire(blocking=False))
    ticks = []
    beat = QTimer()
    beat.timeout.connect(lambda: ticks.append(1))
    beat.start(10)
    spin(300)
    beat.stop()
    ok("the window's thread is free while a file is being saved", len(ticks) > 10 and threading.main_thread() not in slow.threads, len(ticks))
    ok("a second is declined while one runs", c.replaceAll() != "" and "already running" in c.replacePreview("apple", "fig", True, False, False))
    slow.go.release()
    wait(lambda: slow.begun.acquire(blocking=False))
    spin(250)
    ok("it says how far it is", c.replacing["phase"] == "working" and c.replacing["total"] == 12 and c.replacing["done"] >= 1, c.replacing)
    c.replaceStop()
    slow.go.release()
    wait(lambda: told)
now = {f.name: f.read_text() for f in p.glob("*.txt")}
ok("Cancel: the file it was on is finished, and no other begun", sorted(now.values()).count("kiwi\n") == 2 and set(now.values()) == {"kiwi\n", "apple\n"}, now)
ok("…and it says which were changed and which weren't", set(group(SAVED)) == {n for n, t in now.items() if t == "kiwi\n"} and len(group(REST)) == 10 and "stopped" in told[-1]["text"], told)
ok("another can run afterwards", c.replacing["phase"] == "" and wait(lambda: not c.searching and len(c.results) == 10))
ok("a search still going is waited for", (c.search("apple", True, False, False), c.replacePreview("apple", "x", True, False, False))[1] != "" and wait(lambda: not c.searching))
look("apple", "apple")
ok("the same word again: nothing written, no question", not ready and all(f.read_text() in ("kiwi\n", "apple\n") for f in p.glob("*.txt")))

# ==================================================================== Forge closing part-way (logging out, say)
look("apple", "kiwi")
with Slow(p) as slow:
    told.clear()
    c.replaceAll()
    wait(lambda: slow.begun.acquire(blocking=False))
    threading.Timer(0.4, slow.go.release).start()
    c.leaving()
texts = sorted(f.read_text() for f in p.glob("*.txt"))
ok("leaving waits for the file it's on, and begins no other", texts.count("kiwi\n") == 3 and not list(p.glob(".*saving")), texts)
state = json.loads(hc.STATE.read_text())
ok("what it did is kept", len(state.get("replaced", {}).get("rows", [])) == 10, state.get("replaced"))
d = hc.Code()
later = []
d.replaceDone.connect(later.append)
ok("…and told at the next start", wait(lambda: later, 5) and later[0]["title"].startswith("When Forge closed: replaced 1 place") and len(later[0]["rows"]) == 10, later)
d.leaving()
ok("…once", "replaced" not in json.loads(hc.STATE.read_text()))

r = subprocess.run([sys.executable, __file__, str(KIT), "ui", tempfile.mkdtemp(prefix="ui-", dir=home)], capture_output=True, text=True, timeout=120)
print(r.stdout, end="")
passed += r.stdout.count("ok   ")
failed += r.stdout.count("FAIL") + (1 if r.returncode and "FAIL" not in r.stdout else 0)
if r.returncode:
    print(r.stderr[-1500:])
shutil.rmtree(home, ignore_errors=True)
print(f"{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
