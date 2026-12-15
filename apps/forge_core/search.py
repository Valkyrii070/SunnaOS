"""Forge: project search and replacement."""
import os
import re
import threading
import time
from pathlib import Path
import huginn_vscode as vsc

from .background import background
from .editor_api import CHANGED, submit
from .languages import fuzzy
from .folders import files_in
from .search_files import LeftAlone, file_stamp, in_scope, replace_in_file, same_case, scope_globs, search_files, search_text


class SearchMixin:
    search_files = staticmethod(search_files)

    def quickOpen(self, query: str) -> list:
        files = self._all_files()
        return rank_files(files, self._recent_files(), query)

    def _recent_files(self):
        return [self._name_of(d.path) for d in self._docs if self._root and d.path.startswith(tuple(str(r) for r in (self._roots or [self._root])))]

    def quickOpen_async(self, query, callback):
        # Resolve recent tabs now. Only file enumeration and ranking run on the worker.
        roots = list(self._root_names().items())
        hidden = list(self._hide)
        recent = self._recent_files()

        def work():
            files = []
            for name, root in roots:
                for path in files_in(root, hidden):
                    files.append(f"{name}/{path}" if len(roots) > 1 else path)
            return rank_files(files, recent, query)

        background(self.loop, work, callback)

    def openRel(self, rel: str, line: int = -1, col: int = 0) -> None:
        if Path(rel).is_absolute():
            self.openFile(rel, True, line, col)
        elif self._root:
            self.openFile(str(self._abs(rel)), True, line, col)

    def setSearchScope(self, include: str, exclude: str, open_only: bool, preserve: bool) -> None:
        """What the project search looks in (files to include and to exclude, as VS Code writes them; only the open
        files), and whether Replace All keeps each match's case (Preserve Case)."""
        self._scope = {"include": scope_globs(include), "exclude": scope_globs(exclude), "open": bool(open_only), "preserve": bool(preserve)}

    def _open_hits(self, pattern, word: bool, only=None) -> dict:
        """The open files' own text searched (unsaved changes included): {path: hits}. `only`: those paths alone."""
        out = {}
        for d in self._docs:
            if d.binary or not d.path or (only is not None and d.path not in only):
                continue
            rel = self._name_of(d.path)
            sc = getattr(self, "_scope", {})
            if not in_scope(rel, sc.get("include") or [], sc.get("exclude") or []):
                continue
            out[d.path] = search_text(d.text, rel, pattern, word)
        return out

    def search(self, query: str, case: bool, regex: bool, word: bool) -> None:
        self._query = query
        self._asked = asking = (query, case, regex, word)
        self._results_title, self._searched = "", {}
        if not self._root or not query.strip():
            self._results, self._searching = [], False
            self.searchDone.emit()
            return
        if regex:
            try:
                re.compile(query)
            except re.error:
                self._results, self._searching = [{"path": "", "line": -1, "col": 0, "length": 0, "text": "That pattern isn't valid."}], False
                self.searchDone.emit()
                return
        self._searching = True
        self.searchDone.emit()
        root, asked = self._root, query
        tops = list(self._root_names().items()) if len(self._roots) > 1 else []
        sc = getattr(self, "_scope", None) or {}
        inc, exc = sc.get("include") or [], sc.get("exclude") or []
        try:
            pattern = re.compile(query if regex else re.escape(query), 0 if case else re.I)
        except re.error:
            pattern = None
        # the open files are searched as they are in their tabs, unsaved changes and all: their text taken now
        dirty = {d.path for d in self._docs if d.dirty and not d.binary and d.path}
        if sc.get("open") and pattern is not None:
            found = self._open_hits(pattern, word)
            self._results = [h for p in sorted(found) for h in found[p]][:2000]
            self._searching = False
            self._results_title = f"{len(self._results)} match{'' if len(self._results) == 1 else 'es'} in the open files"
            self.searchDone.emit()
            return
        mine = self._open_hits(pattern, word, dirty) if pattern is not None else {}
        names = {self._name_of(p): p for p in mine}

        def go():
            began = time.time_ns()
            if tops:                                               # a workspace: every folder, each file named under its folder
                hits = []
                for name, top in tops:
                    found = self.search_files(top, asked, case, regex, word, include=inc, exclude=exc)
                    hits += [dict(h, path=f"{name}/{h['path']}") for h in found if not (self._hide and vsc.is_excluded(h["path"], self._hide))]
            else:
                hits = self.search_files(root, asked, case, regex, word, include=inc, exclude=exc)
                if self._hide:
                    hits = [h for h in hits if not vsc.is_excluded(h["path"], self._hide)]
            if mine:                                               # a file changed in its tab: its own text's matches, not the disk's
                hits = [h for h in hits if h["path"] not in names]
                for rel in sorted(names):
                    hits += mine[names[rel]]
                order = {}
                for h in hits:
                    order.setdefault(h["path"], len(order))
                hits.sort(key=lambda h: (order[h["path"]], h["line"], h["col"]))
            stamps, at = {}, dict(tops)
            for rel in {h["path"] for h in hits} - set(names):     # each file as it was when it was searched, for Replace All
                head, _, rest = rel.partition("/")
                try:
                    st = os.stat(at[head] / rest if tops else root / rel)
                    stamps[rel] = None if began <= st.st_ctime_ns <= time.time_ns() else file_stamp(st)      # (changed during the search)
                except (OSError, KeyError):
                    stamps[rel] = None

            def done():
                if asking is not self._asked:                 # (asked again since: the same words in another folder, say)
                    return
                self._results, self._searching, self._searched = hits, False, stamps
                self.searchDone.emit()
            self.loop.post(done)
        threading.Thread(target=go, daemon=True).start()

    def _replace_at(self, phase: str, done: int = 0, total: int = 0, name: str = "") -> None:
        self._rep = {"phase": phase, "done": done, "total": total, "name": name}
        self.replaceChanged.emit()

    def _replace_start(self, phase: str, total: int, work) -> None:
        self._rep_stop, self._rep_said = threading.Event(), 0.0
        self._replace_at(phase, 0, total)
        self._rep_thread = threading.Thread(target=work, args=(self._rep_stop,), daemon=True)
        self._rep_thread.start()

    def _replace_step(self, stop, phase: str, done: int, total: int, name: str) -> None:
        """From the worker: how far it is, a few times a second."""
        now = time.monotonic()
        if done and now - self._rep_said < 0.1:
            return
        self._rep_said = now
        self.loop.post(lambda: self._replace_at(phase, done, total, name) if self._rep["phase"] == phase and stop is self._rep_stop else None)

    def replacePreview(self, query: str, replacement: str, case: bool, regex: bool, word: bool) -> str:
        """Work out what replacing in every file the last search found would do, changing nothing; replaceReady has the
        answer, for the window to ask first. Returns why it can't start, or ""."""
        if self._rep["phase"]:
            return "A replace is already running."
        if self._searching:
            return "The search is still going. Try again when it's done."
        self._rep_plan = None
        if not self._root or not query:
            return "There's nothing to replace."
        try:
            pat = re.compile((r"\b" if word else "") + (query if regex else re.escape(query)) + (r"\b" if word else ""), 0 if case else re.I)
        except re.error:
            return "That pattern isn't one Forge can read."
        keep_case = (getattr(self, "_scope", None) or {}).get("preserve")
        files = [(rel, self._abs(rel)) for rel in sorted({h["path"] for h in self._results if h.get("path")})]
        tabs = {d.path: (d, d.text) for d in self._docs}
        roots, searched, capped, asked = list(self._roots or [self._root]), self._searched, len(self._results) >= 2000, (query, case, regex, word)

        def edits_of(text: str) -> list:
            edits = []
            for m in pat.finditer(text):
                new = m.expand(replacement) if regex else replacement
                new = same_case(m.group(0), new) if keep_case else new
                if m.end() > m.start() and new != m.group(0):
                    edits.append([m.start(), m.end(), new])
            return edits

        def look(stop):
            plan, skipped, seen, why = [], [], set(), ""
            try:
                tops = [r.resolve() for r in roots]
                for n, (rel, path) in enumerate(files):
                    if stop.is_set():
                        break
                    self._replace_step(stop, "looking", n, len(files), rel)
                    try:
                        real = path.resolve()
                        if str(real) in seen:                 # (the same file reached twice, through a link)
                            continue
                        seen.add(str(real))
                        item = {"name": rel, "path": str(real), "doc": None}
                        if str(real) in tabs:
                            d, text = tabs[str(real)]
                            if d.binary or d.read_only:
                                raise LeftAlone(d.why or "It can't be changed here.")
                            item.update(doc=d, text=text, edits=edits_of(text))
                            if not item["edits"]:
                                raise LeftAlone("There's nothing to replace in it.")
                            item["places"] = len(item["edits"])
                        else:
                            if not any(real.is_relative_to(t) for t in tops):
                                raise LeftAlone("It's outside the open folder" + (", through a link." if path.is_relative_to(roots[0]) else "."))
                            item["stamp"] = searched[rel] if rel in searched else file_stamp(os.lstat(real))
                            item["places"] = replace_in_file(str(real), item["stamp"], edits_of, False)
                        plan.append(item)
                    except (re.error, IndexError):
                        why = "That replacement names a group the pattern doesn't have."
                        break
                    except LeftAlone as err:
                        skipped.append((rel, str(err)))
                    except Exception as err:                  # noqa: BLE001  (one file's trouble is told, and the rest go on)
                        skipped.append((rel, f"It couldn't be read: {getattr(err, 'strerror', None) or err}."))
            except Exception as err:                          # noqa: BLE001  (the window is always told it ended)
                why = f"Couldn't look through the files: {err}"

            def done():
                self._replace_at("")
                if why or stop.is_set():
                    self.said.emit(why or "Stopped. Nothing was changed.", bool(why))
                elif not plan:
                    if skipped:
                        self.replaceDone.emit(self._replace_report([], [], skipped, [], False))
                    else:
                        self.said.emit("Nothing to replace.", False)
                else:
                    self._rep_plan = (plan, skipped, edits_of, asked, self._root)
                    self.replaceReady.emit({"places": sum(x["places"] for x in plan), "files": len(plan), "closed": sum(1 for x in plan if x["doc"] is None),
                                            "skipped": len(skipped), "capped": capped, "names": [Path(x["path"]).name for x in plan[:6]]})
            self.loop.post(done)
        self._replace_start("looking", len(files), look)
        return ""

    def replaceAll(self) -> str:
        """Do what replaceReady told of. Open files change in their tab, as one step Ctrl+Z undoes, and their language server
        hears it; the others are saved, with what they held kept in their earlier versions. A file that isn't as it was
        when it was searched is left alone. replaceDone says what became of each. Returns why it can't start, or ""."""
        if self._rep["phase"]:
            return "A replace is already running."
        if self._rep_plan is None:
            return "There's nothing to replace."
        (plan, skipped, edits_of, asked, root), self._rep_plan = self._rep_plan, None

        def in_tab(item: dict, stop) -> bool:
            """Change an open file in its tab, on the window's own thread. False: stopped before it was done."""
            why, ready = ["It couldn't be changed in its tab."], threading.Event()

            def edit(retry=False):
                waiting = False
                if stop.is_set():                             # (only the window's thread sets it: never half way through this)
                    return
                try:
                    i = next((n for n, d in enumerate(self._docs) if d is item["doc"]), -1)
                    if i < 0 or (not retry and self._docs[i].text != item["text"]):
                        why[0] = "Its tab was closed." if i < 0 else "It changed in its tab meanwhile."
                    else:
                        doc = self._docs[i]
                        edits = edits_of(doc.text) if retry else item["edits"]
                        if not edits or getattr(doc, "cut", False):
                            why[0] = CHANGED
                            return
                        # The preview still guards visible changes. Only a refusal
                        # from the surface allows one fresh scan after pending typing.
                        again = None if retry else lambda version: edit(True)
                        applied = submit(doc, edits, retry=again)
                        if applied is False:
                            waiting = not retry
                            if retry:
                                why[0] = CHANGED
                            return
                        if applied is None:
                            self._edit_text(i, edits)
                        item["places"] = len(edits)
                        why.clear()
                finally:
                    if not waiting:
                        ready.set()
            self.loop.post(edit)
            while not ready.wait(0.05):
                if stop.is_set() and not ready.is_set():
                    return False
                if item["doc"] not in self._docs:
                    raise LeftAlone("Its tab was closed.")
            if why:
                raise LeftAlone(why[0])
            return True

        def work(stop):
            changed, failed, left, rest = [], [], list(skipped), []
            for n, item in enumerate(plan):
                if not stop.is_set():
                    self._replace_step(stop, "working", n, len(plan), item["name"])
                    try:
                        if item["doc"] is not None:
                            if in_tab(item, stop):
                                changed.append((item["name"], item["places"], True))
                                continue
                        elif any(d.path == item["path"] for d in list(self._docs)):
                            raise LeftAlone("It was opened in a tab meanwhile.")
                        else:
                            changed.append((item["name"], replace_in_file(item["path"], item["stamp"], edits_of, True), False))
                            continue
                    except LeftAlone as err:
                        left.append((item["name"], str(err)))
                        continue
                    except PermissionError:
                        failed.append((item["name"], "It couldn't be saved: you don't have permission to make files in its folder."))
                        continue
                    except Exception as err:                  # noqa: BLE001  (one file's trouble is told, and the rest go on)
                        failed.append((item["name"], f"It couldn't be saved: {getattr(err, 'strerror', None) or err}."))
                        continue
                rest.append((item["name"], ""))
            report = self._replace_report(changed, failed, left, rest, stop.is_set())
            self._rep_told = report                           # (until the window has it: leaving() keeps it for next time)

            def done():
                self._rep_told = None
                self._replace_at("")
                self._changed()
                self.refreshRequested.emit()                            # (a file opened just as it was saved is read again)
                if self._asked == asked and self._root == root and not self._searching:
                    self.search(*asked)
                self.replaceDone.emit(report)
            self.loop.post(done)
        self._replace_start("working", len(plan), work)
        return ""

    def replaceStop(self) -> None:
        """Stop after the file it's on."""
        self._rep_stop.set()

    @staticmethod
    def _replace_report(changed: list, failed: list, skipped: list, rest: list, stopped: bool) -> dict:
        def some(n, what):
            return f"{n:,} {what}{'' if n == 1 else 's'}"
        rows = []
        for group, files in (("Not changed: something went wrong", failed), ("Left as they were", skipped), ("Not reached", rest),
                             ("Changed in their tab, not saved yet", [(n, some(k, "place")) for n, k, tab in changed if tab]),
                             ("Changed and saved", [(n, some(k, "place")) for n, k, tab in changed if not tab])):
            rows += [{"group": f"{group} ({len(files)})", "name": name, "note": note} for name, note in files]
        title = f"Replaced {some(sum(k for _n, k, _t in changed), 'place')} in {some(len(changed), 'file')}" if changed else "Nothing was replaced"
        text = ("It was stopped part-way. " if stopped and rest else "") + (
            "Every file is exactly as it was." if not changed else "Every file was changed." if not (failed or skipped or rest) else
            "The files under the other headings are exactly as they were.")
        if any(not tab for _n, _k, tab in changed):
            text += " What the saved files held before is in their earlier versions."
        return {"title": title, "text": text, "rows": rows}


def rank_files(files, recent, query):
    q = query.strip().replace(" ", "")
    if not q:
        rest = [f for f in files if f not in recent]
        return [{"rel": f, "name": Path(f).name, "where": str(Path(f).parent) if str(Path(f).parent) != "." else ""} for f in (recent + rest)[:60]]
    scored = []
    for f in files:
        s = fuzzy(q, f)
        if s >= 0:
            scored.append((s, f))
    scored.sort(key=lambda x: (-x[0], len(x[1])))
    return [{"rel": f, "name": Path(f).name, "where": str(Path(f).parent) if str(Path(f).parent) != "." else ""} for _, f in scored[:60]]
