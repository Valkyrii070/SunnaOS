"""Forge: code lenses, navigation, hints and folding."""
import os
import re
import shlex
from pathlib import Path
import huginn_code_more as more

from .languages import LANGS, language_of
from .lsp_text import decode_semantic
from .lsp_text import local_path

SEMANTIC_RETRY_MS = 400


class LanguageNavigationMixin:
    NAV = {"definition": ("textDocument/definition", "definitionProvider", "definitions"),
           "implementation": ("textDocument/implementation", "implementationProvider", "implementations"),
           "typeDefinition": ("textDocument/typeDefinition", "typeDefinitionProvider", "type definitions"),
           "declaration": ("textDocument/declaration", "declarationProvider", "declarations")}

    def codeLenses(self, i: int) -> None:
        """The lenses for tab i, at the end of their lines: ▶ Run Test on each test the Tests panel knows in the
        file (with how it went), and the helper's own where Forge can do what they say (references; a server's own
        command; rust-analyzer's Run)."""
        if not 0 <= i < len(self._docs) or not self.setting("editor.codeLens"):
            return
        d = self._docs[i]
        rel = self._name_of(d.path) if d.path else ""
        lenses, self._lens_do = [], getattr(self, "_lens_do", {})
        mark = {"passed": "✓ ", "failed": "✗ "}
        for t in self.tests_for_lenses():
            if t.get("file") and t.get("line", -1) >= 0 and (t["file"] == rel or str(self._root / t["file"]) == d.path if self._root else t["file"] == d.path):
                key = f"t{i}:{t['id']}"
                self._lens_do[key] = ("test", t["id"])
                lenses.append({"line": int(t["line"]), "title": mark.get(t.get("status"), "") + "Run Test", "key": key})
        c = self._client_for(d, start=False)
        if not c or not c.up or not c.caps.get("codeLensProvider"):
            self.lensed.emit(i, lenses)
            return
        self._push_changes()
        can_run = set((c.caps.get("executeCommandProvider") or {}).get("commands") or [])
        resolve = bool((c.caps.get("codeLensProvider") or {}).get("resolveProvider")) if isinstance(c.caps.get("codeLensProvider"), dict) else False

        def usable(cmd) -> str:
            name = str(cmd.get("command", "")) if isinstance(cmd, dict) else ""
            if not name:
                return ""
            if name.endswith("showReferences") and isinstance(cmd.get("arguments"), list) and len(cmd["arguments"]) >= 3:
                return "refs"
            if name in can_run:
                return "server"
            if name in ("rust-analyzer.runSingle", "rust-analyzer.debugSingle") and cmd.get("arguments"):
                return "cargo"
            return ""

        def add(lens):
            cmd = lens.get("command") if isinstance(lens, dict) else None
            how = usable(cmd)
            if not how:
                return
            n = len(self._lens_do)
            key = f"l{i}:{n}"
            self._lens_do[key] = (how, cmd)
            line = int(((lens.get("range") or {}).get("start") or {}).get("line", 0))
            lenses.append({"line": line, "title": str(cmd.get("title", ""))[:60], "key": key})

        def got(result, error):
            todo = [x for x in result if isinstance(x, dict)][:400] if isinstance(result, list) else []
            waiting = [0]

            def done():
                if d in self._docs:
                    self.lensed.emit(self._docs.index(d), sorted(lenses, key=lambda x: (x["line"], x["title"])))
            for lens in todo:
                if lens.get("command") or not resolve:
                    add(lens)
                else:
                    waiting[0] += 1

                    def back(r, e, lens=lens):
                        add(r if isinstance(r, dict) else lens)
                        waiting[0] -= 1
                        if not waiting[0]:
                            done()
                    c.request("codeLens/resolve", lens, back)
            if not waiting[0]:
                done()
        c.request("textDocument/codeLens", {"textDocument": {"uri": d.uri}}, got)

    def useLens(self, key: str) -> str:
        """A lens clicked: run its test, list its references, ask the helper to do it, or run cargo's command.
        Returns the panel that shows what came of it ("tests", "search", "terminal" or "")."""
        how, what = getattr(self, "_lens_do", {}).get(key, ("", None))
        if how == "test":
            self.runTestRequested.emit([what])
            return "tests"
        elif how == "refs":
            args = what.get("arguments") or []
            hits = []
            for loc in args[2] if isinstance(args[2], list) else []:
                path = local_path(loc.get("uri", ""))
                start = ((loc.get("range") or {}).get("start") or {})
                text = ""
                try:
                    text = Path(path).read_text(encoding="utf-8", errors="replace").split("\n")[int(start.get("line", 0))][:400]
                except (OSError, IndexError, ValueError):
                    pass
                hits.append({"path": path, "line": int(start.get("line", 0)), "col": int(start.get("character", 0)), "length": 0, "text": text})
            self._show_refs(str(what.get("title", "")), hits, exact=True)
            return "search"
        if how == "server":
            c = next((x for x in self._servers.values() if x and x.up), None)
            if c:
                c.request("workspace/executeCommand", {"command": what["command"], "arguments": what.get("arguments") or []},
                          lambda r, e: self.said.emit(str(e.get("message", e)) if isinstance(e, dict) else str(e), True) if e else None)
            return ""
        if how == "cargo":
            spec = (what.get("arguments") or [{}])[0] or {}
            args = (spec.get("args") or {}) if isinstance(spec, dict) else {}
            parts = ["cargo"] + [str(a) for a in args.get("cargoArgs") or []]
            if args.get("executableArgs"):
                parts += ["--"] + [str(a) for a in args["executableArgs"]]
            self.run(shlex.join(parts))
            return "terminal"
        return ""

    def highlights(self, i: int, line: int, col: int, ticket: int) -> None:
        """Each use of the name at the cursor as the helper knows it (the same variable, not every word spelled the
        same): highlighted(tab, ticket, [[offset, length]…]), to the editor that asked."""
        if not 0 <= i < len(self._docs):
            return
        d = self._docs[i]
        c = self._client_for(d, start=False)
        if not c or not c.up or not c.caps.get("documentHighlightProvider"):
            return
        self._push_changes()

        def got(result, error):
            if not isinstance(result, list) or d not in self._docs:
                return
            lines = d.text.split("\n")
            starts = [0]
            for ln in lines:
                starts.append(starts[-1] + len(ln) + 1)

            def at(p):
                row = p.get("line", 0)
                return len(d.text) if row >= len(lines) else starts[row] + more.from16(lines[row], p.get("character", 0))
            out = []
            for h in result[:300]:
                r = h.get("range") if isinstance(h, dict) else None
                if isinstance(r, dict) and isinstance(r.get("start"), dict) and isinstance(r.get("end"), dict):
                    a, b = at(r["start"]), at(r["end"])
                    if b > a:
                        out.append([a, b - a])
            self.highlighted.emit(self._docs.index(d), ticket, out)
        c.request("textDocument/documentHighlight", {"textDocument": {"uri": d.uri}, "position": {"line": line, "character": col}}, got)

    def _word_completions(self, d, line: int, col: int) -> list:
        """Without a language server: the words already in the file that start like this one."""
        lines = d.text.split("\n")
        here = lines[line][:max(0, col)] if 0 <= line < len(lines) else ""
        m = re.search(r"[A-Za-z_][A-Za-z0-9_]*$", here)
        prefix = m.group() if m else ""
        if len(prefix) < 2:
            return []
        low = prefix.lower()
        lo = max(0, line - self.NEAR) if len(lines) > 2 * self.NEAR else 0      # (a long file: the words near here, not all of it each time)
        near = d.text if lo == 0 and len(lines) <= 2 * self.NEAR else "\n".join(lines[lo:line + self.NEAR])
        words = {w for w in re.findall(r"[A-Za-z_][A-Za-z0-9_]{2,}", near) if w.lower().startswith(low[:1]) and w != prefix} | \
                {w for w in LANGS.get(d.lang, LANGS["Text"])[3].split() if w.lower().startswith(low[:1]) and w != prefix}
        items = [{"label": w, "insert": w, "detail": "", "kind": 14 if w in LANGS.get(d.lang, LANGS["Text"])[3].split() else 1, "sort": w, "rank": 0} for w in sorted(words)]
        return self._ranked(d, line, items, lines)[:400]

    def definition(self, i: int, line: int, col: int) -> None:
        self.goTo(i, line, col, "definition")

    @staticmethod
    def _locations(result) -> list:
        """An answer of Locations or LocationLinks (or one of either) as [(path, line, col)]."""
        rows = result if isinstance(result, list) else [result] if isinstance(result, dict) else []
        out = []
        for loc in rows:
            if not isinstance(loc, dict):
                continue
            uri = loc.get("uri") or loc.get("targetUri")
            rng = loc.get("range") or loc.get("targetSelectionRange") or loc.get("targetRange") or {}
            start = rng.get("start", {})
            path = local_path(uri) if uri else ""
            if path and (path, start.get("line", 0), start.get("character", 0)) not in out:
                out.append((path, int(start.get("line", 0)), int(start.get("character", 0))))
        return out

    def goTo(self, i: int, line: int, col: int, kind: str) -> None:
        """F12 (definition), Ctrl+F12 (implementations), Go to Type Definition, Go to Declaration: one place is
        jumped to; several are listed in the Search panel."""
        if not 0 <= i < len(self._docs) or kind not in self.NAV:
            return
        d = self._docs[i]
        method, cap, what = self.NAV[kind]
        c = self._client_for(d, start=False)
        if c and not c.up:
            self._once_ready(c, lambda: self.goTo(i, line, col, kind), lambda: self._guess_definition(d, line, col) if kind == "definition" else None)
            return
        if not c or (kind != "definition" and not c.caps.get(cap)):
            if kind == "definition":
                self._guess_definition(d, line, col)
            else:
                self.said.emit(f"Going to {what} needs a language helper that knows them ({d.lang}'s here doesn't).", True)
            return
        self._push_changes()
        name = self._word_at(d, line, col)

        def got(result, error):
            places = self._locations(result)
            if not places:
                if kind == "definition":
                    self._guess_definition(d, line, col)
                else:
                    self.said.emit(f"No {what} of “{name}” found.", False)
                return
            if len(places) == 1:
                self.openFile(places[0][0], True, places[0][1], places[0][2])
                return
            hits, texts = [], {}
            for path, ln, ch in places[:500]:
                if path not in texts:
                    open_doc = next((x for x in self._docs if x.path == path), None)
                    try:
                        texts[path] = (open_doc.text if open_doc else Path(path).read_text(encoding="utf-8", errors="replace")).split("\n")
                    except OSError:
                        texts[path] = []
                hits.append({"path": path, "line": ln, "col": ch, "length": len(name), "text": texts[path][ln][:400] if ln < len(texts[path]) else ""})
            self._show_refs(name, hits, exact=True)
            self._results_title = f"{len(hits)} {what} of “{name}”"
            self.searchDone.emit()
            self.resultsShown.emit()
        c.request(method, {"textDocument": {"uri": d.uri}, "position": {"line": line, "character": col}}, got)

    def peek(self, i: int, line: int, col: int) -> None:
        """Show the definition of what's under the cursor without leaving the file (the helper's answer, else the
        project searched for a definition of that name)."""
        if not 0 <= i < len(self._docs):
            return
        d = self._docs[i]

        def show(path: str, at: int) -> None:
            try:
                other = next((x for x in self._docs if x.path == path), None)
                text = other.text if other else Path(path).read_text(encoding="utf-8", errors="replace")
            except OSError:
                return
            lines = text.split("\n")
            first = max(0, at - 3)
            try:
                name = os.path.relpath(path, self._root) if self._root and Path(path).is_relative_to(self._root) else path
            except ValueError:
                name = path
            self.peeked.emit(i, {"path": path, "name": name, "line": at, "first": first, "text": "\n".join(line[:400] for line in lines[first:first + 14]),
                                 "lang": language_of(path, text[:200])})

        c = self._client_for(d, start=False)
        if not c:
            self._guess_definition(d, line, col, show)
            return
        self._push_changes()

        def got(result, error):
            loc = result[0] if isinstance(result, list) and result else result
            if not loc:
                self._guess_definition(d, line, col, show)
                return
            path = local_path(loc.get("uri") or loc.get("targetUri") or "")
            if path:
                show(path, int(((loc.get("range") or loc.get("targetSelectionRange") or {}).get("start") or {}).get("line", 0)))
        c.request("textDocument/definition", {"textDocument": {"uri": d.uri}, "position": {"line": line, "character": col}}, got)

    def inlayHints(self, i: int, first: int, last: int) -> None:
        """Ask the helper for the hints on these lines (parameter names, inferred types). They come back gathered at
        the end of each line, since Code's editor can't put words between yours."""
        if not 0 <= i < len(self._docs) or not self.setting("editor.inlayHints.enabled"):
            return
        d = self._docs[i]
        c = self._client_for(d, start=False)
        if not c or not c.up or not c.caps.get("inlayHintProvider"):
            return
        self._push_changes()
        first, last = max(0, first), max(first, min(last, first + 400))

        def got(result, error):
            rows = {}
            for h in result if isinstance(result, list) else []:
                if not isinstance(h, dict):
                    continue
                label = h.get("label")
                label = "".join(str(p.get("value", "")) for p in label if isinstance(p, dict)) if isinstance(label, list) else str(label or "")
                pos = h.get("position") or {}
                if label.strip():
                    rows.setdefault(int(pos.get("line", 0)), []).append((int(pos.get("character", 0)), label.strip().strip(":").strip() if h.get("kind") == 2 else label.strip()))
            lines = d.text.split("\n")
            out = []
            for ln, hints in sorted(rows.items()):
                if 0 <= ln < len(lines):
                    hints.sort()
                    out.append({"line": ln, "text": "  ".join(text for _, text in hints)[:160]})
            if d in self._docs:
                self.hinted.emit(self._docs.index(d), out)
        c.request("textDocument/inlayHint", {"textDocument": {"uri": d.uri}, "range": {"start": {"line": first, "character": 0}, "end": {"line": last + 1, "character": 0}}}, got)

    def semantic(self, i: int) -> None:
        """Ask the helper what each name in tab i is (semantic tokens), when the text changed since it last said: the
        styler lays its colours over its own."""
        if not 0 <= i < len(self._docs) or not self.setting("editor.semanticHighlighting.enabled"):
            return
        d = self._docs[i]
        c = self._client_for(d, start=False)
        prov = c.caps.get("semanticTokensProvider") if c and c.up else None
        if not isinstance(prov, dict) or not prov.get("full") or not self.has_styler(d) or len(d.text) > 3_000_000:
            return
        if getattr(d, "sem_asked", None) == (d.version, id(c)):
            return
        self._push_changes()
        d.sem_asked, version = (d.version, id(c)), d.version
        types = [str(t) for t in ((prov.get("legend") or {}).get("tokenTypes") or [])]

        def got(result, error):
            if error or not isinstance(result, dict) or d not in self._docs or d.version != version:
                if d.version != version and d in self._docs:   # (changed meanwhile: what it said is for older text; asked again)
                    d.sem_asked = None
                    self.loop.later(SEMANTIC_RETRY_MS, lambda: self.semantic(self._docs.index(d)) if d in self._docs else None)
                return
            lines = d.text.split("\n")
            self.semanticTokens.emit(d, decode_semantic(result.get("data") or [], types, lines), lines)
        c.request("textDocument/semanticTokens/full", {"textDocument": {"uri": d.uri}}, got)
