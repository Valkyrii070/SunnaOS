"""Forge: rename, references and workspace edits."""
import itertools
import os
import re
from pathlib import Path
from PySide6.QtCore import QTimer, QUrl, Slot
from PySide6.QtGui import QTextCursor
import huginn_code_more as more

from .code_document import Doc
from .code_expressions import lsp_edit_ok
from forge_core.search_files import search_files


class EditsMixin:
    # ---------------------------------------------------------------- rename and references
    def _word_at(self, d: Doc, line: int, col: int) -> str:
        lines = d.text.split("\n")
        if line >= len(lines):
            return ""
        if line < 0 or col < 0:
            return ""
        near = lines[line][max(0, col - 200):col + 200]      # a name is short: only the text around the cursor is looked at
        at = min(col, 200)
        m = next((m for m in re.finditer(r"[A-Za-z_][A-Za-z0-9_]*", near) if m.start() <= at <= m.end()), None)
        return m.group() if m and len(m.group()) < 200 and m.start() > 0 - (col <= 200) and m.end() < len(near) + (col + 200 >= len(lines[line])) else ""

    @Slot(int, int, int, result=str)
    def wordAt(self, i: int, line: int, col: int) -> str:
        return self._word_at(self._docs[i], line, col) if 0 <= i < len(self._docs) else ""

    @Slot(int, int, int)
    def references(self, i: int, line: int, col: int) -> None:
        """Shift+F12: every place the name under the cursor is used, in the Search panel."""
        if not 0 <= i < len(self._docs):
            return
        d = self._docs[i]
        name = self._word_at(d, line, col)
        if not name:
            return
        c = self._client_for(d, start=False)
        in_scenes = self._scenes.refs(d.path, name) if d.lang == "GDScript" else []   # connections, signals, exported values in scenes

        def with_scenes(hits):
            seen = {(h["path"], h["line"]) for h in hits}
            return hits + [h for h in in_scenes if (h["path"], h["line"]) not in seen]

        def by_words():
            # open files as they are in their tabs (maybe unsaved), the rest of the project as it is on disk
            opened = {x.path for x in self._docs}
            rest = [h for h in (search_files(self._root, name, True, False, True) if self._root else []) if str(self._root / h["path"]) not in opened]
            hits, word = [], re.compile(rf"\b{re.escape(name)}\b")
            for x in sorted(self._docs, key=lambda x: x.path != d.path):
                if x.binary or (self._root and not x.path.startswith(str(self._root)) and x is not d) or name not in x.text:
                    continue
                for n, l in enumerate(x.text.split("\n")):
                    if name in l:
                        hits += [{"path": x.path, "line": n, "col": m.start(), "length": len(name), "text": l[:400]} for m in itertools.islice(word.finditer(l), 50)]
                    if len(hits) >= 2000:                     # (plenty to read: a one-letter name in a huge file would be millions)
                        break
                if len(hits) >= 2000:
                    break
            self._show_refs(name, with_scenes(hits + rest), exact=False)
        if c and not c.up:                                         # still starting: ask once it's ready
            self._once_ready(c, lambda: self.references(i, line, col), by_words)
            return
        if not c or not c.caps.get("referencesProvider"):
            by_words()
            return
        self._push_changes()

        def got(result, error):
            if error or not result:
                by_words()
                return
            hits, texts = [], {}
            for loc in result:
                path = QUrl(loc.get("uri", "")).toLocalFile()
                start = (loc.get("range") or {}).get("start", {})
                ln, col0 = start.get("line", 0), start.get("character", 0)
                if path not in texts:
                    doc = next((x for x in self._docs if x.path == path), None)
                    try:
                        texts[path] = (doc.text if doc else Path(path).read_text(encoding="utf-8", errors="replace")).split("\n")
                    except OSError:
                        texts[path] = []
                lines = texts[path]
                hits.append({"path": path, "line": ln, "col": col0, "length": len(name), "text": lines[ln][:400] if ln < len(lines) else ""})
            self._show_refs(name, with_scenes(sorted(hits, key=lambda h: (h["path"] != d.path, h["path"], h["line"]))), exact=True)
        c.request("textDocument/references", {"textDocument": {"uri": d.uri}, "position": {"line": line, "character": col}, "context": {"includeDeclaration": True}}, got)

    def _show_refs(self, name: str, hits: list, exact: bool) -> None:
        if self._root:                                       # shown like search results: paths inside the project are short
            for h in hits:
                try:
                    h["path"] = str(Path(h["path"]).relative_to(self._root)) if Path(h["path"]).is_absolute() else h["path"]
                except ValueError:
                    pass
        self._results, self._searching, self._searched, self._asked = hits, False, {}, ()
        n = len(hits)
        self._results_title = f"{n} reference{'' if n == 1 else 's'} to “{name}”" + ("" if exact else " (by name)")
        self.searchDone.emit()

    @Slot(int, int, int, str)
    def renameSymbol(self, i: int, line: int, col: int, new: str) -> None:
        """F2: rename the thing under the cursor everywhere it's used (the language server knows where; without one,
        whole words in this file)."""
        new = new.strip()
        if not 0 <= i < len(self._docs) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", new):
            self.said.emit("A name is letters, numbers and _, not starting with a number.", True)
            return
        d = self._docs[i]
        old = self._word_at(d, line, col)
        if not old or old == new:
            return
        c = self._client_for(d, start=False)

        def scenes_too() -> str:
            n = self._scenes.rename_in_scenes(d.path, old, new) if d.lang == "GDScript" else 0
            return f" Also in {n} scene{'s' if n != 1 else ''} (their connections and values)." if n else ""

        def in_this_file():
            text, n = re.subn(rf"\b{re.escape(old)}\b", new, d.text)
            d.text = text
            d.version += 1
            self.textLoaded.emit(i)
            self._changed()
            self.said.emit(f"Renamed {n} use{'s' if n != 1 else ''} in this file (no language helper to look further)." + scenes_too(), False)
        if c and not c.up:
            self._once_ready(c, lambda: self.renameSymbol(i, line, col, new), in_this_file)
            return
        if not c or not c.caps.get("renameProvider"):
            in_this_file()
            return
        self._push_changes()

        def got(result, error):
            if error or not result:
                if error:
                    self.said.emit(f"Couldn't rename: {str(error)[:160]}", True)
                    return
                in_this_file()
                return
            edits = {}
            for change in result.get("documentChanges") or []:
                if "textDocument" in change:
                    edits.setdefault(QUrl(change["textDocument"]["uri"]).toLocalFile(), []).extend(change.get("edits", []))
            for uri, es in (result.get("changes") or {}).items():
                edits.setdefault(QUrl(uri).toLocalFile(), []).extend(es)
            done = self.apply_edits(edits)
            if not self._edits_all:                           # (apply_edits said what wasn't changed, and why)
                return
            self.said.emit(f"Renamed “{old}” to “{new}” in {done} file{'s' if done != 1 else ''}. Open files are changed but not saved." + scenes_too(), False)
        c.request("textDocument/rename", {"textDocument": {"uri": d.uri}, "position": {"line": line, "character": col}, "newName": new}, got)

    def _once_ready(self, client, then, otherwise, wait: int = 8000) -> None:
        """Run `then` when a starting language server is ready, or `otherwise` if it takes too long."""
        done = []

        def go(fn):
            if done:
                return
            done.append(1)
            try:
                client.ready.disconnect(on_ready)
            except (RuntimeError, TypeError):
                pass
            fn()

        def on_ready():
            go(then)
        client.ready.connect(on_ready)
        QTimer.singleShot(wait, lambda: go(otherwise))

    def _edit_target(self, path) -> str:
        """The real path a language edit may change, "" when it may not: inside the open project's folders (every
        workspace folder), links and ".." followed first so neither leads out; with no project open, only a file
        already open in a tab."""
        if not isinstance(path, str) or not path or "\0" in path:
            return ""
        try:
            real = os.path.realpath(path)
        except (OSError, ValueError):
            return ""
        roots = [os.path.realpath(str(r)) for r in (self._roots or ([self._root] if self._root else []))]
        if not roots:
            return real if any(os.path.realpath(x.path) == real for x in self._docs) else ""
        for r in roots:
            try:
                if os.path.commonpath([real, r]) == r:
                    return real
            except ValueError:
                continue
        return ""

    @staticmethod
    def _disk_moved(d: Doc) -> bool:
        """The open file changed on disk since its tab read it (the same check a save makes before replacing it)."""
        try:
            return bool(d.mtime) and abs(os.stat(os.path.realpath(d.path)).st_mtime - d.mtime) > 0.001
        except OSError:
            return False                                      # (gone from disk: the tab is all there is)

    def apply_edits(self, edits: dict, server: bool = False) -> int:
        """LSP text edits per file: open files change in their tabs (unsaved, one undo step); other files are written
        whole (or not at all), or with `server` (a helper asking on its own) opened as unsaved tabs instead, so nothing
        it sends reaches the disk until you save. Every file must be inside the open project (links and ".." can't
        lead out), have the shape LSP gives, and not have changed on disk since its tab read it; if any isn't, nothing
        changes. A file written is first kept in its earlier versions (not written when it can't be: over 2 MB), and
        not written if it changed on disk while it was read. Positions are the server's (lines, and UTF-16 units within
        a line). Returns files changed; `self._edits_all` says whether that was every one asked for."""
        done, plan, refused, why = 0, [], [], set()
        self._edits_all = False
        for path, es in (edits.items() if isinstance(edits, dict) else ()):
            real = self._edit_target(path)
            doc = next((x for x in self._docs if x.path in (path, real)), None) if real else None
            name = Path(str(path)).name or str(path)
            if not real:
                refused.append(name)
                why.add("it's outside the open project")
            elif not isinstance(es, list) or not all(lsp_edit_ok(e) for e in es) or (doc is not None and doc.binary):
                refused.append(name)
                why.add("the change didn't make sense")
            elif doc is not None and self._disk_moved(doc):
                refused.append(name)
                why.add("it changed on disk since it was read")
            else:
                plan.append((real, es, doc))
        if not refused:
            for real, es, doc in plan:
                name = Path(real).name
                if doc is None and server:                    # a helper's own change to a closed file: an unsaved tab, never the disk
                    self.openFile(real, False)
                    doc = next((x for x in self._docs if x.path == real), None)
                    if doc is None or doc.binary:
                        refused.append(name)
                        why.add("it couldn't be opened")
                        continue
                before = None
                try:
                    if doc is not None:
                        text = doc.text
                    else:
                        before = os.stat(real)
                        text = Path(real).read_text(encoding="utf-8", errors="surrogateescape")
                except OSError:
                    refused.append(name)
                    why.add("it couldn't be read")
                    continue
                lines = text.split("\n")
                offsets = [0]
                for ln in lines:
                    offsets.append(offsets[-1] + len(ln) + 1)

                def at(p, lines=lines, offsets=offsets, text=text):
                    row = min(max(0, int(p["line"])), len(lines))
                    if row >= len(lines):
                        return len(text)
                    return offsets[row] + more.from16(lines[row], int(p["character"]))     # (UTF-16 units → Python characters)
                spans = sorted(((at(e["range"]["start"]), at(e["range"]["end"]), e["newText"]) for e in es), key=lambda x: (x[0], x[1]), reverse=True)
                new = text
                for a, b, t in spans:
                    new = new[:a] + t + new[max(a, b):]
                if doc is not None:
                    if not self._doc_edit(doc, [[a, max(a, b), t] for a, b, t in spans]):
                        doc.text = new
                        doc.version += 1
                        self._pending = getattr(self, "_pending", set()) | {self._docs.index(doc)}
                        self._lint.start()
                        self.textLoaded.emit(self._docs.index(doc))
                else:
                    if not more.history_kept(real, text):     # (what it held must be kept first: over 2 MB it can't be)
                        refused.append(name)
                        why.add("its earlier version couldn't be kept")
                        continue
                    try:
                        now = os.stat(real)
                        if (now.st_mtime_ns, now.st_size, now.st_ino) != (before.st_mtime_ns, before.st_size, before.st_ino):
                            refused.append(name)
                            why.add("it changed on disk while it was read")
                            continue
                        import huginn_store
                        if any("\udc80" <= ch <= "\udcff" for ch in new):      # (bytes that weren't UTF-8 go back as they were)
                            huginn_store.write_bytes(real, new.encode("utf-8", "surrogateescape"), mode=None, preserve_mode=True)
                        else:
                            huginn_store.write_text(Path(real), new, mode=None, preserve_mode=True)
                    except OSError:
                        refused.append(name)
                        why.add("it couldn't be written")
                        continue
                done += 1
        if refused:
            self.said.emit(f"A language helper's change {'was' if not done else 'was only partly'} made: "
                           f"{', '.join(refused[:5])}{'…' if len(refused) > 5 else ''} not changed, because {'; or '.join(sorted(why))}.", True)
        self._edits_all = not refused
        self._changed()
        return done

    # ================================================================ round four
    def _doc_edit(self, d: Doc, edits: list, qt_offsets: bool = False, join: bool = False) -> bool:
        """Edits [[start, end, text]] made in an open tab's own document, all as one step of its undo. The editor
        shows them at once and tells the rest of Code through its usual way (the text changed)."""
        styler = getattr(d, "styler", None)
        doc = styler.document() if styler is not None else None
        if doc is None or getattr(d, "cut", False):           # (shown cut: its editor holds something else; the text is changed)
            return False
        base = d.text
        cur = QTextCursor(doc)
        if join:                                              # letters typed one after another: one undo step for the word
            cur.joinPreviousEditBlock()
        else:
            cur.beginEditBlock()
        for a, b, t in sorted(edits, key=lambda e: (e[0], e[1]), reverse=True):
            a, b = (int(a), int(b)) if qt_offsets else (more.u16(base, int(a)), more.u16(base, int(b)))
            cur.setPosition(max(0, a))
            cur.setPosition(max(0, b), QTextCursor.KeepAnchor)
            cur.insertText(t)
        cur.endEditBlock()
        if d in self._docs and d.qdoc is not doc:             # (the editor's document is followed: it has said so already)
            self.edit(self._docs.index(d), self._doc_text(doc))
        return True

    def _edit_text(self, i: int, edits: list) -> None:
        """Change tab i by offsets into its text: undoably in its editor, or (no editor yet) in the text itself."""
        d = self._docs[i]
        if self._doc_edit(d, edits):
            return
        text = d.text
        for a, b, t in sorted(edits, key=lambda e: (e[0], e[1]), reverse=True):
            text = text[:a] + t + text[b:]
        d.text = text
        d.version += 1
        self._pending = getattr(self, "_pending", set()) | {i}
        self._lint.start()
        self.textLoaded.emit(i)
        self._changed()

    @Slot(int, "QVariantList", bool)
    def multiEdit(self, i: int, edits, join: bool = False) -> None:
        """Several cursors typing at once: one undo step for all of them (offsets as the editor counts them); a word
        typed at all of them is one step too."""
        if 0 <= i < len(self._docs):
            raw = edits.toVariant() if hasattr(edits, "toVariant") else edits
            if not isinstance(raw, (list, tuple)) or not all(isinstance(e, (list, tuple)) and len(e) == 3 for e in raw):
                return                                     # (each edit is [start, end, text])
            edits = [list(e) for e in raw]
            if not all(isinstance(a, (int, float)) and isinstance(b, (int, float)) and isinstance(t, str) for a, b, t in edits):
                return
            if getattr(self._docs[i], "cut", False):           # (offsets into the cut text the editor shows: not the file's)
                return
            if not self._doc_edit(self._docs[i], edits, qt_offsets=True, join=join):
                self._edit_text(i, edits)
