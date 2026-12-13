"""Clipboard history: what you copied lately (text and pictures), brought back with Super+V.

It is off until you turn it on (Super+V says how, and Settings › Privacy & Security has the switch). While it's on,
`wl-paste --watch` runs `huginn_clipboard.py store` each time the clipboard changes; that keeps the newest 50 things
(and any you pinned) in ~/.local/share/huginn/clipboard, readable only by you. What a password manager copies with
its mark (x-kde-passwordManagerHint, which Passwords and Authenticator set, as KeePassXC and Bitwarden do) is never
kept, and nor is text that looks like a key or token (a private key, a GitHub, Slack, AWS or OpenAI key, one long run
of mixed letters and digits). A password copied from somewhere that doesn't mark it can still be kept: unpin and
delete it in the history, or turn history off. Copied files are skipped (Files keeps those itself).

    python3 huginn_clipboard.py watch     the watcher (the session starts it)
    python3 huginn_clipboard.py store     one change, the clipboard's content on stdin (wl-paste runs it)
    python3 huginn_clipboard.py clear     forget everything but the pinned
"""
import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HOME = Path(os.environ.get("HOME") or Path.home())
DIR = Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local" / "share") / "huginn" / "clipboard"
FLAG = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config") / "huginn" / "clipboard-history-on"
KEEP = 50
TEXT_MAX = 1 << 20          # 1 MB of text
IMAGE_MAX = 16 << 20        # 16 MB of picture
SKIP_TYPES = ("x-kde-passwordManagerHint", "text/uri-list", "x-special/gnome-copied-files", "application/x-kde-cutselection")


def enabled() -> bool:
    return FLAG.exists()


def set_enabled(on: bool) -> None:
    FLAG.parent.mkdir(parents=True, exist_ok=True)
    if on:
        FLAG.touch()
    else:
        FLAG.unlink(missing_ok=True)
        clear(keep_pinned=False)


PAYLOAD = re.compile(r"(\d{10,})-([0-9a-f]{16})\.(png|txt)")      # what add() calls what it keeps: when, its hash, which kind
MOST_DAYS = 30                       # an unpinned thing copied longer ago than this goes (it stayed for ever)
LOCK_WAIT = 5.0                      # seconds for another program's change to finish (each takes a few milliseconds)


def _good(rows) -> list:
    """The entries whose file is there. A file of the store's own, by its bare name: "../../Documents/x" in a changed
    index can't be removed through it."""
    return [r for r in rows if isinstance(r, dict) and isinstance(r.get("file"), str) and Path(r["file"]).name == r["file"]
            and not r["file"].startswith(".") and not r["file"].startswith(("index.json", "pinned.json")) and (DIR / r["file"]).exists()]


def _at(row: dict) -> float:
    try:
        return float(row.get("when") or row.get("at") or time.time())
    except (TypeError, ValueError):
        return 0.0


def _row(name: str, data: bytes, at: float, size: tuple = (0, 0)) -> dict:
    """The entry for one file of the store."""
    row = {"id": name.split(".")[0], "kind": "image" if name.endswith(".png") else "text", "file": name, "hash": name.split(".")[0].split("-")[1],
           "at": at, "pinned": False}
    if row["kind"] == "text":
        text = data.decode("utf-8", errors="replace")
        row.update(preview=text[:400], lines=text.count("\n") + 1, chars=len(text))
    else:
        row["w"], row["h"] = size
    return row


def _pins():
    """The pinned entries as last written beside the index (None when that was never done, or can't be read)."""
    try:
        rows = json.loads((DIR / "pinned.json").read_text(encoding="utf-8"))
        return _good(rows) if isinstance(rows, list) else None
    except (OSError, ValueError):
        return None


def _rebuilt(raw: bytes) -> list:
    """The history again from a damaged index: the entries still whole in it, the pinned ones from their own list, and
    what's left from the files themselves. When nothing says what was pinned, what's only known from its file counts as
    pinned: better one to unpin than one lost."""
    text, rows, pos = raw.decode("utf-8", errors="replace"), {}, 0
    reader = json.JSONDecoder()
    while (pos := text.find("{", pos)) >= 0:
        try:
            row, pos = reader.raw_decode(text, pos)
        except (ValueError, RecursionError):
            pos += 1
            continue
        for good in _good([row]):
            if PAYLOAD.fullmatch(good["file"]) and good.get("id") == good["file"].split(".")[0] and good.get("kind") in ("text", "image"):
                rows.setdefault(good["file"], good)
    pins = _pins()
    for row in pins or []:
        rows.setdefault(row["file"], row)["pinned"] = True
    for path in DIR.iterdir() if DIR.is_dir() else ():
        m = PAYLOAD.fullmatch(path.name)
        if m and path.name not in rows:
            try:
                data = path.read_bytes()
            except OSError:
                continue
            rows[path.name] = dict(_row(path.name, data, int(m[1]) / 1000, _png_size(data)), pinned=pins is None)
    return sorted(rows.values(), key=_at, reverse=True)


def _index() -> list:
    """The history to look at. Nothing is written or moved: only a change (_change) does that, under the lock."""
    try:
        raw = (DIR / "index.json").read_bytes()
    except OSError:
        return []
    try:
        rows = json.loads(raw.decode("utf-8"))
        return _good(rows) if isinstance(rows, list) else _rebuilt(raw)
    except ValueError:
        return _rebuilt(raw)


def _change(edit, forget: bool = False) -> list:
    """One change to the history at a time, across every program that makes them (a process for each copy, the panel,
    Settings): read what's there now, `edit(rows)` gives what should be, write it, and only then take away the files
    nothing points to any more. A damaged index is kept aside, said, and the history goes on from what can be read of it.
    With `forget`, what's left over from before (files nobody points to, damaged indexes) goes as well.
    Raises OSError when it couldn't be done; the history is then as it was."""
    import huginn_store
    DIR.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(DIR, 0o700)
    index = DIR / "index.json"
    with huginn_store.locked(index, LOCK_WAIT):
        try:
            raw = index.read_bytes()
        except FileNotFoundError:
            raw = b"[]"
        kept = None
        try:
            there = huginn_store.read_json(index, [], kind=list)
            before = _good(there)
        except huginn_store.Damaged as err:
            there, before, kept = None, _rebuilt(raw), err.kept
            if kept:
                with contextlib.suppress(OSError):
                    os.chmod(kept, 0o600)
        files = {r["file"] for r in before}
        try:
            rows = edit([dict(r) for r in before])
            if rows != there:
                huginn_store.write_json(index, rows)
        except BaseException:
            if kept and not index.exists():
                with contextlib.suppress(OSError):             # (couldn't go on from it: back where it was, for the next try)
                    os.replace(kept, index)
            raise
        pinned = [r for r in rows if r.get("pinned")]
        if pinned != _pins():
            with contextlib.suppress(OSError):                     # (a second copy, only for a damaged index: the next change tries again)
                huginn_store.write_json(DIR / "pinned.json", pinned)
        mine = {r["file"] for r in rows}
        gone = files - mine
        for p in DIR.iterdir():
            if p.name.startswith("index.json.damaged-"):            # (what was copied is in it too: it goes when that would)
                with contextlib.suppress(OSError):
                    if forget or p.stat().st_ctime < time.time() - MOST_DAYS * 86400:
                        gone.add(p.name)
            elif forget and PAYLOAD.fullmatch(p.name) and p.name not in mine:
                gone.add(p.name)
        for name in gone:
            with contextlib.suppress(OSError):
                (DIR / name).unlink()
    if kept is not None:
        _tell("Clipboard history was damaged", "What could still be read, with what you pinned, was put back."
              + ("" if forget or not kept else " The damaged list was kept in its folder until you clear the history."))
    return rows


def _tell(title: str, text: str) -> None:
    """Say it on the screen; never what was copied."""
    print(f"{title}. {text}", file=sys.stderr)
    with contextlib.suppress(OSError):
        subprocess.Popen(["notify-send", "-a", "Sunna OS", "-i", "edit-paste", title, text], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)


def _trim(rows: list) -> list:
    """The newest KEEP, and none older than MOST_DAYS (pinned ones always stay). _change takes away the others' files."""
    kept, n = [], 0
    cutoff = time.time() - MOST_DAYS * 86400
    for r in rows:
        if r.get("pinned") or (n < KEEP and _at(r) >= cutoff):
            kept.append(r)
            n += 0 if r.get("pinned") else 1
    return kept


def entries() -> list:
    return _index()


def add(data: bytes, kind: str, size: tuple = (0, 0), wanted=None) -> dict:
    """One copied thing into the history (the same thing again just moves to the top). `wanted()` is asked once it's
    this change's turn: history may have been turned off, and emptied, meanwhile ({} then)."""
    import huginn_store
    digest = hashlib.sha1(data).hexdigest()[:16]
    done = {}

    def edit(rows):
        if wanted is not None and not wanted():
            return rows
        row = next((r for r in rows if r.get("hash") == digest), None)
        if row is not None:
            rows.remove(row)
            row["at"] = time.time()
        else:
            name = f"{int(time.time() * 1000)}-{digest}.{'png' if kind == 'image' else 'txt'}"
            huginn_store.write_bytes(DIR / name, data)
            row = _row(name, data, time.time(), size)
            done["file"] = DIR / name
        done["row"] = row
        return _trim([row, *rows])
    try:
        _change(edit)
    except BaseException:
        if "file" in done:
            done["file"].unlink(missing_ok=True)
        raise
    return done.get("row", {})


def find(ident: str) -> dict:
    return next((r for r in _index() if r.get("id") == ident), None)


def pin(ident: str, on: bool) -> None:
    _change(lambda rows: _trim([dict(r, pinned=bool(on)) if r.get("id") == ident else r for r in rows]))


def remove(ident: str) -> None:
    _change(lambda rows: [r for r in rows if r.get("id") != ident])


def clear(keep_pinned: bool = True) -> None:
    if DIR.exists():
        _change(lambda rows: [r for r in rows if keep_pinned and r.get("pinned")], forget=True)


def copy_back(ident: str, wait: bool = False) -> bool:
    """Put an entry on the clipboard again (wl-copy keeps offering it until something else is copied). With wait,
    return once the clipboard really holds it (up to a second), so a paste straight after gets it and not the last."""
    row = find(ident)
    if row is None or not shutil.which("wl-copy"):
        return False
    path = DIR / row["file"]
    kind = "image/png" if row["kind"] == "image" else "text/plain;charset=utf-8"
    try:
        with open(path, "rb") as f:
            proc = subprocess.Popen(["wl-copy", "--type", kind], stdin=f, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    start_new_session=True)
        if wait:
            try:
                proc.wait(timeout=2)                          # it goes on in the background once it holds the clipboard
            except subprocess.TimeoutExpired:
                pass
            want = path.read_bytes() if row["kind"] != "image" else None
            end = time.time() + 1.0
            while time.time() < end and shutil.which("wl-paste"):
                try:
                    if want is None:
                        now = subprocess.run(["wl-paste", "--list-types"], capture_output=True, timeout=1).stdout
                        if b"image/png" in now:
                            break
                    else:
                        now = subprocess.run(["wl-paste", "--no-newline", "--type", "text/plain;charset=utf-8"], capture_output=True, timeout=1).stdout
                        if now.rstrip(b"\n") == want.rstrip(b"\n"):
                            break
                except (OSError, subprocess.SubprocessError):
                    break
                time.sleep(0.04)
    except OSError:
        return False
    return True


# ---------------------------------------------------------------------------------------------- Super+V, in the shell
def type_text(text: str) -> bool:
    """Type some text into the window in front, by way of the clipboard (Ctrl+V from the compositor), then put back
    what was on the clipboard before. Neither goes into clipboard history. Blocks for a second or two: run it off
    the caller's thread."""
    if not text or not shutil.which("wl-copy"):
        return False
    saved_type, saved = "", b""
    try:
        types = subprocess.run(["wl-paste", "--list-types"], capture_output=True, text=True, timeout=2).stdout.split()
        saved_type = next((t for t in types if t.startswith(("text/plain;charset=utf-8", "image/png"))), next((t for t in types if not t.isupper()), ""))
        if saved_type:
            saved = subprocess.run(["wl-paste", "--no-newline", "--type", saved_type], capture_output=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        saved_type, saved = "", b""
    try:
        PASSING.touch()
        subprocess.run(["wl-copy", "--type", "text/plain;charset=utf-8", text], timeout=3, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end = time.time() + 1.0
        while time.time() < end:
            got = subprocess.run(["wl-paste", "--no-newline", "--type", "text/plain;charset=utf-8"], capture_output=True, timeout=1).stdout
            if got.decode("utf-8", "replace") == text:
                break
            time.sleep(0.04)
        from gi.repository import Gio
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        bus.call_sync("org.huginn.Compositor", "/org/huginn/Compositor", "org.huginn.Compositor", "Paste", None, None,
                      Gio.DBusCallFlags.NO_AUTO_START, 1000, None)
    except Exception:                                            # noqa: BLE001
        return False
    if saved_type and saved and len(saved) <= IMAGE_MAX:
        time.sleep(0.9)                                         # long enough for the app to have read it
        try:
            PASSING.touch()
            subprocess.run(["wl-copy", "--type", saved_type], input=saved, timeout=3, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            pass
    return True


def when_text(t: float) -> str:
    d = time.time() - t
    if d < 60:
        return "Just now"
    if d < 3600:
        return f"{int(d // 60)} min ago"
    if d < 86400:
        return time.strftime("%H:%M", time.localtime(t))
    return time.strftime("%d %b", time.localtime(t))


def qt_history():
    """The history as the shell's Super+V panel shows it (Qt is only needed here, not by the watcher)."""
    from concurrent.futures import ThreadPoolExecutor

    from PySide6.QtCore import Property, QFileSystemWatcher, QObject, QTimer, QUrl, Signal, Slot

    class ClipHistory(QObject):
        changed = Signal()
        _done = Signal()

        def __init__(self):
            super().__init__()
            self._rows, self._on = [], enabled()
            self._watch = QFileSystemWatcher(self)
            self._watch.directoryChanged.connect(lambda *_: self._soon.start())
            self._watch.fileChanged.connect(lambda *_: self._soon.start())
            self._done.connect(self.refresh)
            self._work = ThreadPoolExecutor(max_workers=1, thread_name_prefix="clipboard-history")
            self._soon = QTimer(self, singleShot=True, interval=120, timeout=self.refresh)
            self.refresh()

        def _do(self, change, *args) -> None:
            """A change to the history, off the shell's thread (it may have to wait its turn), one after the other."""
            def go():
                try:
                    change(*args)
                except OSError as err:
                    _tell("Clipboard history couldn't be changed", f"{err.strerror or type(err).__name__}. It's as it was before.")
                with contextlib.suppress(RuntimeError):          # (the shell is closing)
                    self._done.emit()
            self._work.submit(go)

        def _rewatch(self) -> None:
            for p in (DIR, DIR / "index.json", FLAG.parent):
                if p.exists() and str(p) not in self._watch.files() + self._watch.directories():
                    self._watch.addPath(str(p))

        @Slot()
        def refresh(self) -> None:
            self._on = enabled()
            self._rows = [dict(r, when=when_text(r.get("at", 0)), url=QUrl.fromLocalFile(str(DIR / r["file"])).toString() if r["kind"] == "image" else "")
                          for r in entries()]
            self._rewatch()
            self.changed.emit()

        items = Property("QVariantList", lambda self: self._rows, notify=changed)
        on = Property(bool, lambda self: self._on, notify=changed)

        @Slot(bool)
        def setOn(self, on: bool) -> None:
            self._do(set_enabled, on)

        @Slot(str, result=bool)
        def pick(self, ident: str) -> bool:
            """Back on the clipboard, and pasted into the window in front (once this panel has gone): off the
            shell's thread, as waiting for the clipboard to change takes a moment."""
            if find(ident) is None:
                return False

            def go():
                if not copy_back(ident, wait=True):
                    return
                try:
                    from gi.repository import Gio
                    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
                    bus.call_sync("org.huginn.Compositor", "/org/huginn/Compositor", "org.huginn.Compositor", "Paste", None, None,
                                  Gio.DBusCallFlags.NO_AUTO_START, 1000, None)
                except Exception:                                # noqa: BLE001  (on the clipboard is still useful)
                    pass
            import threading
            threading.Thread(target=go, daemon=True).start()
            return True

        @Slot(str, bool)
        def pin(self, ident: str, on: bool) -> None:
            self._do(pin, ident, on)

        @Slot(str)
        def remove(self, ident: str) -> None:
            self._do(remove, ident)

        @Slot()
        def clearAll(self) -> None:
            self._do(clear)

        @Slot(str, result=str)
        def fullText(self, ident: str) -> str:
            row = find(ident)
            if row is None or row["kind"] != "text":
                return ""
            try:
                return (DIR / row["file"]).read_text(encoding="utf-8", errors="replace")
            except OSError:
                return ""

    return ClipHistory()


# ---------------------------------------------------------------------------------------------- the watcher's side
def _png_size(data: bytes) -> tuple:
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    return (0, 0)


PASSING = Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp") / "huginn-clipboard-passing"


def passing() -> bool:
    """The clipboard is only being borrowed (an emoji typed in, the old clipboard put back): history leaves it."""
    try:
        return time.time() - PASSING.stat().st_mtime < 4
    except OSError:
        return False


def store_from_stdin() -> int:
    if not enabled() or os.environ.get("CLIPBOARD_STATE", "data") in ("sensitive", "nil", "clear") or passing():
        sys.stdin.buffer.read()
        return 0
    data = sys.stdin.buffer.read(IMAGE_MAX + 1)
    if not data or len(data) > IMAGE_MAX:
        return 0
    try:
        types = subprocess.run(["wl-paste", "--list-types"], capture_output=True, text=True, timeout=3).stdout.split()
    except (OSError, subprocess.TimeoutExpired):
        types = []
    if any(t.startswith(SKIP_TYPES) for t in types):
        return 0
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        add(data, "image", _png_size(data), wanted=enabled)
        return 0
    if any(t.startswith("image/") for t in types) and not any(t.startswith("text/") for t in types):
        try:                                                          # a picture offered in another format: ask for PNG
            png = subprocess.run(["wl-paste", "--type", "image/png"], capture_output=True, timeout=5).stdout
        except (OSError, subprocess.TimeoutExpired):
            png = b""
        if png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) <= IMAGE_MAX:
            add(png, "image", _png_size(png), wanted=enabled)
        return 0
    if len(data) > TEXT_MAX:
        return 0
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return 0
    if not text.strip() or looks_secret(text):
        return 0
    try:                                                              # (the types checked must be this text's own)
        now = subprocess.run(["wl-paste", "--no-newline", "--type", "text"], capture_output=True, timeout=3).stdout
    except (OSError, subprocess.TimeoutExpired):
        now = None
    if now is not None and now.rstrip(b"\n") != data.rstrip(b"\n"):
        return 0                                                      # it changed while being looked at: not kept
    add(text.encode("utf-8"), "text", wanted=enabled)
    return 0


SECRET_SHAPES = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|xox[abpors]-[A-Za-z0-9-]{20,}"
                           r"|AKIA[0-9A-Z]{16}|sk-[A-Za-z0-9_-]{20,}|AIza[0-9A-Za-z_-]{30,}|glpat-[A-Za-z0-9_-]{20})\b")


def looks_secret(text: str) -> bool:
    """A key or a token, by its shape: one word of 20 to 200 mixed letters and digits (an API key, a recovery code, a
    generated password), or a known kind of key."""
    t = text.strip()
    if SECRET_SHAPES.search(t):
        return True
    if " " in t or "\n" in t or not 20 <= len(t) <= 200 or t.startswith(("http://", "https://", "/", "~")):
        return False
    kinds = sum(bool(re.search(p, t)) for p in (r"[a-z]", r"[A-Z]", r"\d"))
    return kinds >= 3 and len(set(t)) >= 12


def watch() -> int:
    """The session's watcher: one small shell command per change, so a change costs nothing while history is off."""
    if not shutil.which("wl-paste"):
        print("Clipboard history needs wl-paste (wl-clipboard).", file=sys.stderr)
        return 1
    me = str(Path(__file__).resolve())
    cmd = f'[ -e "{FLAG}" ] && exec python3 "{me}" store || exec cat >/dev/null'
    os.execvp("wl-paste", ["wl-paste", "--watch", "sh", "-c", cmd])


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else ""
    if what == "store":
        try:
            sys.exit(store_from_stdin())
        except OSError as err:
            sys.exit(f"Clipboard history couldn't keep the last thing copied: {err.strerror or type(err).__name__}")
    if what == "watch":
        sys.exit(watch())
    if what == "clear":
        clear()
        sys.exit(0)
    print(__doc__)
    sys.exit(2)
