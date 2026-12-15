"""Forge: open tabs, document changes and saving."""
import json
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from PySide6.QtCore import QStandardPaths, Slot
from PySide6.QtGui import QTextCursor
from forge_core import build as hb
from forge_core import godot_scene as gs
import huginn_code_more as more
import huginn_vscode as vsc

from .code_languages import LANGS, LANG_PACKS, NEW_NAMES, TEMPLATES, TOOLS_HOME, _install_csharp_ls, _install_npm_tools
from .code_files import make_new
from .code_document import Doc, cut_long


class DocumentsMixin:
    # ---------------------------------------------------------------- open files
    @Slot(str)
    def openFile(self, path: str, focus: bool = True, line: int = -1, col: int = 0) -> None:
        try:
            path = str(Path(path.replace("file://", "")).expanduser().resolve())
        except (OSError, RuntimeError):                       # (a link that loops back on itself)
            self.said.emit("That path loops back on itself, so it can't be opened.", True)
            return
        for i, d in enumerate(self._docs):
            if d.path == path:
                if focus:
                    self.select(i)
                if line >= 0:
                    self.jump.emit(i, line, col)
                return
        d = Doc(path)
        try:
            d.load()
        except OSError as e:
            self.said.emit(f"Couldn't open {Path(path).name}: {e.strerror or e}", True)
            return
        if not d.text and not d.binary:                        # an empty file has no line endings of its own yet: the project's
            eol = self._config(d).get("end_of_line")
            if eol in ("crlf", "lf"):
                d.crlf = eol == "crlf"
        self._guard(d)                                         # checked in to Perforce, or a lockable LFS file
        self._stash_apply(d)
        self._docs.append(d)
        idx = len(self._docs) - 1
        if d.path not in self._watch.files():
            self._watch.addPath(d.path)
        self._marks(d)
        self._lsp_open(d)
        self._lint_python(d)
        if focus:
            self._at = idx
            self._follow(d.path)
        elif self._at < 0:
            self._at = 0
        self._changed()
        self.textLoaded.emit(idx)
        if line >= 0:
            self.jump.emit(idx, line, col)
        self._keep()

    @Slot(int)
    def select(self, i: int) -> None:
        if 0 <= i < len(self._docs):
            self._at = i
            self._follow(self._docs[i].path)
            self._changed()
            self._keep()

    @Slot(int, bool, result=str)
    def close(self, i: int, force: bool = False) -> str:
        """"" when closed, "dirty" when it has unsaved changes (ask, then call again with force)."""
        if not 0 <= i < len(self._docs):
            return ""
        d = self._docs[i]
        self._nb_flush(d)
        if d.dirty and not force:
            return "dirty"
        self._nb_end(d.path)
        self._lsp_close(d)
        self._stash_drop(d)                                   # closed without saving: you said to let it go
        if not d.path.startswith("untitled:"):
            self._closed = [p for p in self._closed if p != d.path][-19:] + [d.path]
        del self._docs[i]
        if not self._docs:
            self._at = -1
        elif self._at > i:
            self._at -= 1
        elif self._at == i:
            self._at = min(i, len(self._docs) - 1)
        self._changed()
        self._keep()
        return ""


    @Slot(str, result=bool)
    def fileThere(self, path: str) -> bool:
        try:
            return any(d.path == path for d in self._docs) or Path(path).is_file()
        except (OSError, ValueError):
            return False

    @Slot()
    def reopenClosed(self) -> None:
        """Open the tab closed last again (and the one before it, asked again), where the cursor was."""
        while self._closed:
            p = self._closed.pop()
            if Path(p).is_file() and not any(d.path == p for d in self._docs):
                self.openFile(p)
                return
        self.said.emit("No closed file to open again.", False)
        self._changed()

    @Slot(int, result=int)
    def placeOf(self, i: int) -> int:
        """Where the cursor was in this file the last time it was open (0: never, or not known)."""
        if not 0 <= i < len(self._docs):
            return 0
        at = self._places.get(self._docs[i].path, 0)
        return at if isinstance(at, int) and 0 <= at <= len(self._docs[i].text) else 0

    @Slot(int, int)
    def setPlace(self, i: int, at: int) -> None:
        if 0 <= i < len(self._docs) and isinstance(at, int) and 0 <= at <= 50_000_000 and not self._docs[i].path.startswith("untitled:"):
            self._places.pop(self._docs[i].path, None)         # (the latest goes to the end: the oldest are the ones dropped)
            self._places[self._docs[i].path] = at
            while len(self._places) > 400:
                self._places.pop(next(iter(self._places)))

    @Slot(int, int)
    def move(self, i: int, to: int) -> None:
        if 0 <= i < len(self._docs) and 0 <= to < len(self._docs) and i != to:
            d = self._docs.pop(i)
            self._docs.insert(to, d)
            self._at = to
            self._changed()

    # ---------------------------------------------------------------- the editor's document, followed as it changes
    ASTRAL = re.compile("[\U00010000-\U0010FFFF]")

    def _track(self, d: Doc, qdoc) -> None:
        """From now on `d.text` follows the editor's own document by what changed in it: a letter typed costs a letter,
        not a copy of the whole file passed from the window (and compared, and counted) for every key."""
        if d.qdoc is qdoc:
            return
        if d.qdoc is not None:
            try:
                d.qdoc.contentsChange.disconnect(d.on_change)
            except (RuntimeError, TypeError):
                pass
        d.qdoc = qdoc
        d.on_change = lambda at, gone, came, d=d: self._doc_changed(d, at, gone, came)
        qdoc.contentsChange.connect(d.on_change)
        d.astral = bool(self.ASTRAL.search(d.text))
        d.unsynced = True                                     # (the editor takes its text after this: until it has, nothing it says is typing)

    @staticmethod
    def _doc_text(qdoc) -> str:
        return qdoc.toRawText().replace("\u2029", "\n")       # (the document's own characters: a no-break space stays one)

    @staticmethod
    def _span(old: str, new: str) -> tuple:
        """Where two texts differ: (start, what was there, what is there now), the same start and end left out."""
        n = min(len(old), len(new))
        lo, hi = 0, n
        while lo < hi:                                        # (halving: a few big comparisons, not one per character)
            mid = (lo + hi + 1) // 2
            if old[:mid] == new[:mid]:
                lo = mid
            else:
                hi = mid - 1
        at = lo
        lo, hi = 0, n - at
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if old[len(old) - mid:] == new[len(new) - mid:]:
                lo = mid
            else:
                hi = mid - 1
        return at, old[at:len(old) - lo], new[at:len(new) - lo]

    def _doc_changed(self, d: Doc, at: int, gone: int, came: int) -> None:
        """The editor's document changed (typing, pasting, Undo, an edit Code made in it). Colouring doesn't come here:
        only the text does."""
        q = d.qdoc
        if q is None or d not in self._docs or getattr(d, "cut", False):   # (shown cut, read-only: what it shows isn't the text)
            return
        old = d.text
        try:
            if getattr(d, "unsynced", False):                 # the editor hasn't taken the text yet (or again): wait till it has
                if self._doc_text(q) == old:
                    d.unsynced = False
                return
            whole = d.astral or gone < 0 or gone + came > 20000 or (at == 0 and gone >= len(old))
            if not whole:
                cur = QTextCursor(q)
                cur.setPosition(at)
                cur.setPosition(min(at + came, q.characterCount() - 1), QTextCursor.MoveMode.KeepAnchor)
                seg = cur.selectedText().replace("\u2029", "\n")
                was = old[at:at + gone]
                if seg == was:
                    return
                new = old[:at] + seg + old[at + gone:]
                if len(new) != q.characterCount() - 1 or self.ASTRAL.search(seg):
                    whole = True
            if whole:
                new = self._doc_text(q)
                if new == old:
                    return
                d.astral = bool(self.ASTRAL.search(new))
                at, was, seg = self._span(old, new)
        except RuntimeError:                                  # (the editor has gone)
            d.qdoc = None
            return
        self._took(d, new, at, was, seg)

    def _took(self, d: Doc, new: str, at: int, was: str, seg: str) -> None:
        """d's text is now `new`: `was` at `at` became `seg`."""
        i = self._docs.index(d)
        if self.setting("files.autoSave") == "afterDelay":
            self._auto_save.start()
        delta = seg.count("\n") - was.count("\n")
        styler = getattr(d, "styler", None)
        if delta and (self._dbg.lines_for(d.path) or (styler is not None and styler.sem)):
            # breakpoints and the helper's colours below an added or removed line move with their code. Lines after
            # the change's first line move; that line itself too when whole lines went in or out before it (Enter at
            # its start, or lines cut from there): it used to stay put when Enter was pressed at the end of the line
            # above it, and move when pressed in the middle of it
            first = new.count("\n", 0, at)
            col = at - (new.rfind("\n", 0, at) + 1)
            at_line = first - 1 if col == 0 and (seg.endswith("\n") or was.endswith("\n")) else first
            self._dbg.shift(d.path, at_line, delta)
            if styler is not None:
                styler.shift(at_line, delta)
        was_dirty = d.dirty
        d.text = new
        d.version += 1
        d.changed_at = time.monotonic()
        self._pending = getattr(self, "_pending", set()) | {i}
        self._lint.start()
        self._live.start()
        self._stash.start()
        if d.dirty != was_dirty:
            self._changed()
        if d.guard and not d.claiming:                        # a checked-in or lockable file: yours first
            self._claim_soon(d)
        self.typed.emit(i)

    @Slot(int, str)
    def edit(self, i: int, text: str) -> None:
        """Tab i's whole text, from somewhere that has only that (the editor itself says what changed instead)."""
        if not 0 <= i < len(self._docs):
            return
        d = self._docs[i]
        if "\r" in text:                                      # (the editor never holds one; text from elsewhere might)
            text = text.replace("\r\n", "\n").replace("\r", "\n")
        if text == d.text:
            return
        at, was, seg = self._span(d.text, text)
        if d.qdoc is not None:
            d.unsynced = True                                  # (the editor's document hasn't this yet: it takes the whole again, soon)
        self._took(d, text, at, was, seg)

    # where things are, asked of the editor's document (no line list rebuilt from the whole text)
    def _qdoc(self, i: int):
        d = self._docs[i] if 0 <= i < len(self._docs) else None
        if d is None or d.qdoc is None:
            return None, d
        try:
            d.qdoc.characterCount()
        except RuntimeError:
            d.qdoc = None
        return d.qdoc, d

    @Slot(int, int, result="QVariantList")
    def lineColOf(self, i: int, at: int) -> list:
        """[line, column] of a place in tab i (as the editor counts)."""
        q, d = self._qdoc(i)
        if q is not None:
            b = q.findBlock(max(0, min(at, q.characterCount() - 1)))
            return [b.blockNumber(), at - b.position()]
        t = d.text if d else ""
        at = max(0, min(at, len(t)))
        return [t.count("\n", 0, at), at - t.rfind("\n", 0, at) - 1]

    @Slot(int, int, int, result=int)
    def posOf(self, i: int, line: int, col: int) -> int:
        """The place of a line and column in tab i (a column past the line's end runs on, as before)."""
        q, d = self._qdoc(i)
        if q is not None:
            b = q.findBlockByNumber(max(0, min(line, q.blockCount() - 1)))
            return max(0, min(q.characterCount() - 1, b.position() + col))
        t = d.text if d else ""
        starts = [0] + [m.end() for m in re.finditer("\n", t)]
        return max(0, min(len(t), starts[max(0, min(line, len(starts) - 1))] + col))

    @Slot(int, int, result="QVariantList")
    def lineSpan(self, i: int, at: int) -> list:
        """[start, end] of the line a place is on (the end before its line break)."""
        q, d = self._qdoc(i)
        if q is not None:
            b = q.findBlock(max(0, min(at, q.characterCount() - 1)))
            return [b.position(), b.position() + b.length() - 1]
        t = d.text if d else ""
        at = max(0, min(at, len(t)))
        end = t.find("\n", at)
        return [t.rfind("\n", 0, at) + 1, end if end >= 0 else len(t)]

    @Slot(int, result=bool)
    def inStep(self, i: int) -> bool:
        """Whether tab i's editor already holds its text (so taking it again would only lay it out again)."""
        q, d = self._qdoc(i)                                  # (compared, not assumed: the text may have just been replaced here)
        return q is not None and not getattr(d, "unsynced", True) and self._doc_text(q) == d.text

    def _out_of_step(self, i: int) -> None:
        """Tab i's text was replaced here (read again from disk, a replacement made in it, …): until its editor has
        taken it, nothing the editor says is typing."""
        q, d = self._qdoc(i)
        if q is not None and self._doc_text(q) != d.text:
            d.unsynced = True

    @Slot(int, result=str)
    def textOf(self, i: int) -> str:
        if not 0 <= i < len(self._docs):
            return ""
        d = self._docs[i]
        return cut_long(d.text) if getattr(d, "cut", False) else d.text

    @Slot(int)
    def showWhole(self, i: int) -> None:
        """A file shown with its long lines cut: show and edit all of it (slowly: each key typed in such a line takes
        the editor a second or more)."""
        if 0 <= i < len(self._docs) and getattr(self._docs[i], "cut", False):
            d = self._docs[i]
            d.cut, d.unsynced = False, True
            self.textLoaded.emit(i)
            self._changed()

    @Slot(int, result=str)
    def formatLong(self, i: int) -> str:
        """A one-line JSON file laid out a value to a line, as a change not yet saved: "" when done, or why not."""
        if not 0 <= i < len(self._docs):
            return ""
        d = self._docs[i]
        try:
            data = json.loads(d.text)
        except (ValueError, RecursionError) as err:
            return f"It isn't JSON Forge can read ({err}), so it can't be laid out. Open It Whole shows it as it is."
        cfg = self._config(d)
        size = str(cfg.get("indent_size", ""))
        indent = "\t" if cfg.get("indent_style") == "tab" else int(size) if size.isdigit() and 0 < int(size) <= 8 else 2
        d.cut = False
        self.edit(i, json.dumps(data, indent=indent, ensure_ascii=False) + "\n")
        self.textLoaded.emit(i)
        self._changed()
        return ""

    @Slot(int, bool, result=str)
    def save(self, i: int, force: bool = False) -> str:
        """"" saved, "changed" (the file changed on disk since: ask, then force), "failed"."""
        if not 0 <= i < len(self._docs):
            return "failed"
        d = self._docs[i]
        self._stamps.clear()                                  # (saving follows the .editorconfig as it is this moment)
        self._nb_flush(d)
        if d.guard and not d.read_only:                       # checked in, or lockable: checked out or locked before it's written
            why = self._claim_now(d)
            if why:
                self.said.emit(f"{Path(d.path).name} wasn't saved: {why}", True)
                return "failed"
        if d.read_only:
            self.said.emit(d.why or "This file is read only.", True)
            return "failed"
        if self._config(d).get("format_on_save") == "true" and not getattr(self, "_formatting", False):
            c = self._client_for(d, start=False)
            if c and c.up and c.caps.get("documentFormattingProvider"):   # formatted first, then saved (when the formatter answers)
                self._formatting = True

                def after():
                    try:
                        if d in self._docs and self.save(self._docs.index(d), force) == "changed":
                            self.said.emit(f"{Path(d.path).name} changed on disk: save again to replace it.", True)
                    finally:
                        self._formatting = False
                self.format(i, then=after)
                return ""
        self._tidy_before_save(i)
        keep = self.setting("huginn.localHistory") and not self._demo and not d.path.startswith("untitled:")
        if keep and d.saved and d.saved != d.text and not more.history_list(d.path):
            more.history_keep(d.path, d.saved, time.time() - 1)     # (what the file held before Code first changed it)
        try:
            got = d.save(force)
        except OSError as e:
            self.said.emit(f"Couldn't save: {e.strerror or e}", True)
            return "failed"
        if got:
            return got
        client = self._client_for(d, start=False)
        if client:
            client.notify("textDocument/didSave", {"textDocument": {"uri": d.uri}, "text": d.text})
        self._marks(d)
        self._saved_file(d)
        self.refreshGit()
        self._changed()
        return ""

    def _saved_file(self, d: Doc) -> None:
        """A file has just been saved: a copy for its history, and the project's own rules read again if it is one."""
        p = Path(d.path)
        self._game.saved(d.path)                              # (the running game picks it up)
        if p.suffix in gs.TEXT_SUFFIXES or p.name == "project.godot":
            self._look_tick.start()                           # (a res:// path may have been fixed, or broken)
        if self.setting("huginn.localHistory") and not self._demo:
            more.history_keep(d.path, d.text)
        if self._root and (p.parent.name == ".vscode" or p.name in (".editorconfig", ".huginn-tasks.json") or p.suffix == ".code-workspace"):
            self._read_project()
            self._build.refresh()
        if p == vsc.SETTINGS_FILE:
            self._user = vsc.load_user()
            self._apply_settings()
            self.keysChanged.emit()

    @Slot(str)
    def autoSave(self, why: str) -> None:
        """Save what's changed, when the setting says to: "delay" (a second after typing stops) or "focus" (on going
        to another tab or app). A file with no name yet, or one that changed on disk meanwhile, is left for you."""
        mode = self.setting("files.autoSave")
        if self._demo or not ((why == "delay" and mode == "afterDelay") or (why == "focus" and mode in ("onFocusChange", "afterDelay"))):
            return
        for i, d in enumerate(self._docs):
            if d.dirty and not d.read_only and not d.path.startswith("untitled:"):
                try:
                    if Path(d.path).is_file() and abs(Path(d.path).stat().st_mtime - (d.mtime or 0)) > 0.001:
                        continue                                    # changed on disk: that question is asked when you save
                except OSError:
                    continue
                self.save(i, False)

    @Slot(result=int)
    def _save_first(self) -> bool:
        """Before Run, Debug, a build or tests: everything saved, or say what wasn't (so what runs is what's on screen)."""
        self.saveAll()
        left = [Path(d.path).name for d in self._docs if d.dirty and not d.path.startswith("untitled:")]
        if left:
            self.said.emit(f"Not started: {', '.join(left[:3])}{'…' if len(left) > 3 else ''} couldn't be saved "
                           "(changed on disk, or can't be written). Save it first, so what runs is what you see.", True)
            return False
        return True

    def saveAll(self) -> int:
        n = 0
        for i, d in enumerate(self._docs):
            if d.dirty and self.save(i, False) == "":
                n += 1
        return n

    @Slot(int)
    def reload(self, i: int) -> None:
        """Read tab i again from disk. Unsaved work in it is kept in the file's earlier versions first (so it can be
        had back), and the language server hears the new text."""
        if 0 <= i < len(self._docs):
            d = self._docs[i]
            if d.dirty and not d.path.startswith("untitled:"):
                more.history_keep(d.path, d.text)
            d.nb_stale = False                                     # (a notebook's cells are read again from what is on disk)
            try:
                d.load()
            except (OSError, RuntimeError):
                return
            d.version += 1
            self._pending = getattr(self, "_pending", set()) | {i}
            self._lint.start()
            self._marks(d)
            self.textLoaded.emit(i)
            self._changed()

    def _unsaved_in(self, paths) -> str:
        """The name of an open tab among these files with changes not saved, or ""."""
        want = {str(Path(p).resolve()) for p in paths}
        d = next((d for d in self._docs if d.dirty and d.path in want), None)
        return Path(d.path).name if d else ""

    @Slot(str)
    def newFileIn(self, lang: str) -> None:
        """A new file in a language: named for it, started with a few lines of it (TEMPLATES), in the open folder
        (or Documents), and opened."""
        info = LANGS.get(lang)
        if not info:
            self.newUntitled()
            return
        folder = self._root or Path(QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or Path.home())
        first = NEW_NAMES.get(lang) or ("untitled" + next((e for e in info[0] if e.startswith(".")), ".txt"))
        try:
            path = make_new(Path(folder), first, TEMPLATES.get(lang, ""))
        except OSError as e:
            self.said.emit(f"Couldn't make a file: {e.strerror or e}", True)
            return
        self._files_cache = None
        self._build_tree()
        self.openFile(str(path))


    @Slot(str)
    def addLanguage(self, lang: str) -> None:
        """Put in what a language needs (LANG_PACKS): Ubuntu's packages through the system's password prompt, then
        npm's helpers into Code's own tools folder. Its helper starts on the next file opened in it."""
        pack = LANG_PACKS.get(lang)
        if not pack or self._demo or lang in getattr(self, "_adding", set()):
            return
        self._adding = getattr(self, "_adding", set()) | {lang}
        self._changed()
        self.said.emit(f"Adding {lang}…" + (" The system may ask for your password." if pack.get("apt") else " This comes from Flathub and can take a few minutes."), False)

        def work():
            import sys as _sys
            _sys.path.insert(0, str(more.APPS_DIR))
            why = hb.install_pack(pack, self._installed)
            if not why and pack.get("npm"):
                npm = shutil.which("npm")
                if not npm:
                    why = "npm isn't there, so the helper couldn't be fetched."
                else:
                    try:
                        for group in pack["npm"]:
                            _install_npm_tools(npm, TOOLS_HOME, group)
                    except (OSError, subprocess.TimeoutExpired) as e:
                        why = f"The helper wasn't fetched ({e})."
            if not why and pack.get("dotnet"):              # .NET tools (csharp-ls) into Code's own tools folder, no password
                dotnet = shutil.which("dotnet")
                if not dotnet:
                    why = ".NET isn't there, so the helper couldn't be fetched."
                else:
                    try:
                        _install_csharp_ls(dotnet, TOOLS_HOME)
                    except (OSError, subprocess.TimeoutExpired) as e:
                        why = f"The helper wasn't fetched ({e})."
            self._lang_done.emit(lang, why)
        threading.Thread(target=work, daemon=True).start()


    def _language_added(self, lang: str, why: str) -> None:
        self._adding = getattr(self, "_adding", set()) - {lang}
        aliases = ("JavaScript", "TypeScript") if lang in ("JavaScript", "TypeScript") else ("HTML", "CSS", "JSON") if lang in ("HTML", "CSS", "JSON") else ()
        self._servers = {k: v for k, v in self._servers.items() if v is not None or k[1] not in (lang, *aliases)}
        self._changed()
        self.said.emit(why or f"{lang} is ready: suggestions, problems and go-to-definition work in its files now.", bool(why))
        if not why:
            for d in self._docs:
                if d.lang == lang:
                    self._lsp_open(d)

    @staticmethod
    def _installed(package: str) -> bool:
        try:
            done = subprocess.run(["dpkg-query", "-W", "-f=${Status}", package], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20)
            return "install ok installed" in done.stdout
        except (OSError, subprocess.TimeoutExpired):
            return False

    @Slot()
    def newUntitled(self) -> None:
        folder = self._root or Path(QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or Path.home())
        try:
            path = make_new(Path(folder), "untitled.txt")
        except OSError as e:
            self.said.emit(f"Couldn't make a file: {e.strerror or e}", True)
            return
        self._files_cache = None
        self._build_tree()
        self.openFile(str(path))
