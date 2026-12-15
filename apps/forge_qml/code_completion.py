"""Forge: suggestions, selection and hierarchy."""
import hashlib
import json
import re
from pathlib import Path
from PySide6.QtCore import QUrl, Slot
import huginn_code_more as more

from .code_languages import STATE
from .code_document import Doc
from .code_client import doc_text
from .code_expressions import lsp_edit_ok


class CompletionMixin:
    # ---------------------------------------------------------------- which suggestion is likeliest
    # Each suggestion carries what the editor needs to put the likeliest first as you type (Code.qml, filterOffer):
    # how often the word is already in the file (freq), how near its nearest use is to the cursor in lines (near),
    # and how lately you picked it (recent: 1 for the last pick, falling away over the last 200). The editor adds
    # how well it matches what's typed (the same case at the start, any case, then the capitals or parts of the name).
    NEAR = 3000                                               # lines either side of the cursor a long file's words are taken from

    def _ranked(self, d: Doc, line: int, items: list, lines: list = None) -> list:
        uses = {}
        lines = d.text.split("\n") if lines is None else lines
        lo = max(0, line - self.NEAR) if len(lines) > 2 * self.NEAR else 0     # (a long file: counted near here)
        word = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
        for n, text in enumerate(lines[lo:line + self.NEAR] if len(lines) > 2 * self.NEAR else lines, lo):
            for w in word.findall(text):
                count, near = uses.get(w, (0, 10 ** 6))
                uses[w] = (count + 1, min(near, abs(n - line)))
        picked = self._picks()
        for it in items:
            count, near = uses.get(it["label"], (0, 10 ** 6))
            if near == 0 and count == 1:                                  # the word being typed is the only use
                count, near = 0, 10 ** 6
            it["freq"], it["near"] = count, near
            it["recent"] = round(1 - picked.index(it["label"]) / len(picked), 3) if it["label"] in picked else 0
        return items

    def _picks(self) -> list:
        if not hasattr(self, "_picked"):
            try:
                self._picked = [str(w) for w in json.loads(STATE.with_name("code-picks.json").read_text(encoding="utf-8"))][:200]
            except (OSError, ValueError, TypeError):
                self._picked = []
        return self._picked

    @Slot(str)
    def picked(self, label: str) -> None:
        """A suggestion was taken: it comes first sooner next time (kept across runs, the last 200)."""
        if not label:
            return
        self._picked = [label] + [w for w in self._picks() if w != label][:199]
        try:
            STATE.parent.mkdir(parents=True, exist_ok=True)
            STATE.with_name("code-picks.json").write_text(json.dumps(self._picked), encoding="utf-8")
        except OSError:
            pass

    # ---------------------------------------------------------------- beside a suggestion: what it is, and what it brings
    def _comp_item(self, i: int, key: str):
        raw = getattr(self, "_comp_raw", None)
        if not raw or raw["tab"] != i or not 0 <= i < len(self._docs) or self._docs[i].uri != raw["uri"]:
            return None, None
        return raw["items"].get(key), self._client_for(self._docs[i], start=False)

    def _resolved(self, it: dict, c, then) -> None:
        """A suggestion with all the helper knows of it (its documentation, the import it needs): asked for once, when
        the helper says it fills them in later (completionItem/resolve)."""
        if it.get("_resolved") or not c or not (c.caps.get("completionProvider") or {}).get("resolveProvider"):
            then(it)
            return

        def got(result, error):
            if isinstance(result, dict):
                it.update({k: v for k, v in result.items() if v is not None})
            it["_resolved"] = True
            then(it)
        c.request("completionItem/resolve", {k: v for k, v in it.items() if not k.startswith("_")}, got)

    @Slot(int, str)
    def describe(self, i: int, key: str) -> None:
        """What the highlighted suggestion is: its detail and documentation, beside the list (completionInfo)."""
        it, c = self._comp_item(i, key)
        if it is None:
            return
        self._resolved(it, c, lambda x: self.completionInfo.emit(i, key, str(x.get("detail") or "")[:300], doc_text(x.get("documentation"))))

    @Slot(int, str)
    def completionPicked(self, i: int, key: str) -> None:
        """A suggestion was put in: what it brings with it, too (an import at the top of the file, an #include)."""
        it, c = self._comp_item(i, key)
        if it is None:
            return
        line, want = self._comp_raw["line"], self._comp_raw.get("above")

        def apply(x):
            # only edits above the line typed on: those it can't have moved (the import, the #include)
            edits = [e for e in x.get("additionalTextEdits") or [] if lsp_edit_ok(e) and e["range"]["end"]["line"] < line]
            if edits and 0 <= i < len(self._docs):
                text = self._docs[i].text
                above = "\n".join(text.split("\n")[:line])
                if hashlib.sha256(above.encode("utf-8", "surrogatepass")).hexdigest() != want:
                    self.said.emit("The import it needs wasn't added: the lines above changed meanwhile.", False)
                    return
                lines = text.split("\n")

                def col(p):                                       # (the helper counts in UTF-16, as LSP does)
                    return more.from16(lines[p["line"]], p["character"]) if p["line"] < len(lines) else 0
                self._edit_text(i, more.edits_to_offsets(text, [[e["range"]["start"]["line"], col(e["range"]["start"]), e["range"]["end"]["line"],
                                                                  col(e["range"]["end"]), e["newText"]] for e in edits]))
        self._resolved(it, c, apply)

    @Slot(int, str, result=bool)
    def isTrigger(self, i: int, ch: str) -> bool:
        """A character the file's helper wants to suggest after (C++'s :: and ->, GDScript's $ and quotes)."""
        if len(ch) != 1 or not 0 <= i < len(self._docs) or ch.isspace():
            return False
        c = self._client_for(self._docs[i], start=False)
        return bool(c and c.up and ch in ((c.caps.get("completionProvider") or {}).get("triggerCharacters") or []))

    @Slot(int, str, result=bool)
    def helperCan(self, i: int, what: str) -> bool:
        if not 0 <= i < len(self._docs):
            return False
        c = self._client_for(self._docs[i], start=False)
        cap = {"highlight": "documentHighlightProvider", "resolve": "completionProvider", "selection": "selectionRangeProvider",
               "calls": "callHierarchyProvider", "types": "typeHierarchyProvider"}.get(what)
        return bool(c and c.up and cap and c.caps.get(cap))

    # ---------------------------------------------------------------- expand the selection (Shift+Alt+Right)

    @Slot(int, int, int)
    def askSelectionRanges(self, i: int, line: int, col: int) -> None:
        """The helper's own idea of the ranges around a place (the expression, the statement, the block, the
        function…): selectionRanges(tab, ranges), or ranges [] when it has none."""
        if not 0 <= i < len(self._docs):
            return
        d = self._docs[i]
        c = self._client_for(d, start=False)
        if not c or not c.up or not c.caps.get("selectionRangeProvider"):
            self.selectionRanges.emit(i, [])
            return
        self._push_changes()

        def got(result, error):
            out = []
            node = result[0] if isinstance(result, list) and result and isinstance(result[0], dict) else None
            while isinstance(node, dict) and len(out) < 60:
                r = node.get("range") or {}
                a, b = r.get("start") or {}, r.get("end") or {}
                out.append([int(a.get("line", 0)), int(a.get("character", 0)), int(b.get("line", 0)), int(b.get("character", 0))])
                node = node.get("parent")
            if d in self._docs:
                self.selectionRanges.emit(self._docs.index(d), out)
        c.request("textDocument/selectionRange", {"textDocument": {"uri": d.uri}, "positions": [{"line": line, "character": col}]}, got)

    # ---------------------------------------------------------------- call and type hierarchy

    def _hier_row(self, item: dict, depth: int, at: dict = None) -> dict:
        """One row of the tree: where it's defined (or, for a call, where the call is)."""
        path = QUrl(item.get("uri", "")).toLocalFile()
        pos = (at or item.get("selectionRange") or item.get("range") or {}).get("start") or {}
        self._hier_n = getattr(self, "_hier_n", 0) + 1
        key = str(self._hier_n)
        self._hier_items[key] = item
        rel = path
        if self._root:
            try:
                rel = str(Path(path).relative_to(self._root))
            except ValueError:
                pass
        return {"key": key, "depth": depth, "name": str(item.get("name", "?"))[:120], "detail": str(item.get("detail") or "")[:120], "path": path, "rel": rel,
                "line": int(pos.get("line", 0)), "col": int(pos.get("character", 0)), "open": False, "none": False, "kind": int(item.get("kind", 0) or 0)}


    @Slot(int, int, int, str)
    def showHierarchy(self, i: int, line: int, col: int, what: str) -> None:
        """The calls to the function under the cursor (what "calls"), or the types above and below the type there
        ("types"), as a tree in the Search panel, a level at a time."""
        if not 0 <= i < len(self._docs):
            return
        d = self._docs[i]
        c = self._client_for(d, start=False)
        cap = "callHierarchyProvider" if what == "calls" else "typeHierarchyProvider"
        if c and not c.up:
            self._once_ready(c, lambda: self.showHierarchy(i, line, col, what), lambda: None)
            return
        if not c or not c.caps.get(cap):
            self.said.emit(("Who calls what" if what == "calls" else "The types above and below") + f" needs a language helper that knows it ({d.lang}'s here doesn't).", True)
            return
        self._push_changes()

        def got(result, error):
            items = [x for x in result if isinstance(x, dict)] if isinstance(result, list) else []
            if not items:
                self.said.emit("No function there the helper knows." if what == "calls" else "No type there the helper knows.", True)
                return
            self._hier_items, self._hier_client = {}, c
            root = self._hier_row(items[0], 0)
            self._hier = {"way": "in" if what == "calls" else "sub", "title": root["name"], "rows": [root], "root": items[0]}
            self.hierarchyChanged.emit()
            self.expandHierarchy(root["key"])
        c.request("textDocument/prepareCallHierarchy" if what == "calls" else "textDocument/prepareTypeHierarchy",
                  {"textDocument": {"uri": d.uri}, "position": {"line": line, "character": col}}, got)

    @Slot(str)
    def expandHierarchy(self, key: str) -> None:
        """Open (or close) a row: the next level (its callers, what it calls, its subtypes or supertypes)."""
        h = getattr(self, "_hier", None)
        c = getattr(self, "_hier_client", None)
        if not h or c is None:
            return
        rows = h["rows"]
        at = next((k for k, r in enumerate(rows) if r["key"] == key), -1)
        if at < 0:
            return
        row = rows[at]
        if row["open"]:
            end = at + 1
            while end < len(rows) and rows[end]["depth"] > row["depth"]:
                end += 1
            row["open"] = False
            h["rows"] = rows[:at + 1] + rows[end:]
            self.hierarchyChanged.emit()
            return
        if row["depth"] >= 12:
            return
        way, item = h["way"], self._hier_items.get(key)
        method = {"in": "callHierarchy/incomingCalls", "out": "callHierarchy/outgoingCalls", "super": "typeHierarchy/supertypes", "sub": "typeHierarchy/subtypes"}[way]
        h["busy"] = True
        self.hierarchyChanged.emit()

        def got(result, error):
            if getattr(self, "_hier", None) is not h:
                return
            h["busy"] = False
            kids = []
            for x in (result if isinstance(result, list) else [])[:300]:
                if not isinstance(x, dict):
                    continue
                if way == "in" and isinstance(x.get("from"), dict):     # a caller, shown where its call is
                    calls = x.get("fromRanges") or []
                    kids.append(self._hier_row(x["from"], row["depth"] + 1, calls[0] if calls else None))
                elif way == "out" and isinstance(x.get("to"), dict):    # a function it calls, shown where that's defined
                    kids.append(self._hier_row(x["to"], row["depth"] + 1))
                elif way in ("super", "sub"):
                    kids.append(self._hier_row(x, row["depth"] + 1))
            i = next((k for k, r in enumerate(h["rows"]) if r["key"] == key), -1)
            if i >= 0:
                h["rows"][i]["open"] = True
                h["rows"][i]["none"] = not kids
                h["rows"] = h["rows"][:i + 1] + kids + h["rows"][i + 1:]
            self.hierarchyChanged.emit()
        c.request(method, {"item": item}, got)

    @Slot()
    def flipHierarchy(self) -> None:
        """Calls to it ⇄ what it calls; subtypes ⇄ supertypes."""
        h = getattr(self, "_hier", None)
        if not h:
            return
        self._hier_items = {}
        root = self._hier_row(h["root"], 0)
        self._hier = {"way": {"in": "out", "out": "in", "sub": "super", "super": "sub"}[h["way"]], "title": h["title"], "rows": [root], "root": h["root"]}
        self.hierarchyChanged.emit()
        self.expandHierarchy(root["key"])

    @Slot()
    def closeHierarchy(self) -> None:
        self._hier, self._hier_items = None, {}
        self.hierarchyChanged.emit()
