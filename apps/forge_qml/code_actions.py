"""Forge: snippets, signatures, fixes and conflicts."""
import os
import re
from pathlib import Path
from PySide6.QtCore import QUrl, Slot
import huginn_code_more as more

from .code_document import Doc


class ActionsMixin:
    # ---------------------------------------------------------------- snippets
    @Slot(int, str, str, result="QVariantMap")
    def expandSnippet(self, i: int, body: str, indent: str) -> dict:
        unit = self._unit(self._docs[i]) if 0 <= i < len(self._docs) else "    "
        return more.snippet_parse(body, unit, indent)

    def _with_snippets(self, d: Doc, line: int, col: int, items: list) -> list:
        lines = d.text.split("\n")
        here = lines[line][:max(0, col)] if 0 <= line < len(lines) else ""
        m = re.search(r"[A-Za-z_][A-Za-z0-9_]*$", here)
        prefix = m.group() if m else ""
        if not prefix or re.search(r"[.\w]$", here[:len(here) - len(prefix)]):   # not after a dot
            return items
        return more.snippet_items(d.lang, prefix) + items

    # ---------------------------------------------------------------- what a call wants
    @Slot(int, int, int)
    def signatureAt(self, i: int, line: int, col: int) -> None:
        """The function being called at the cursor, with the argument being typed: from the language server, or
        (Python, without one) from its def in an open file."""
        if not 0 <= i < len(self._docs):
            return
        d = self._docs[i]
        c = self._client_for(d, start=False)

        def by_hand():
            lines = d.text.split("\n")
            before = "\n".join(lines[max(0, line - 20):line] + [lines[line][:max(0, col)] if 0 <= line < len(lines) else ""])[-4000:]
            depth, k, arg = 0, len(before) - 1, 0
            while k >= 0:
                ch = before[k]
                if ch in ")]}":
                    depth += 1
                elif ch in "([{":
                    if depth == 0:
                        break
                    depth -= 1
                elif ch == "," and depth == 0:
                    arg += 1
                k -= 1
            m = re.search(r"([A-Za-z_]\w*)\s*$", before[:max(0, k)])
            if k < 0 or before[k] != "(" or not m or d.lang != "Python":
                self.signature.emit(i, "", -1, -1, "")
                return
            name = m.group(1)
            for doc in [d] + [x for x in self._docs if x is not d and x.lang == "Python"]:
                dm = re.search(rf"^\s*(?:async\s+)?def\s+{name}\s*\(([^)]*)\)", doc.text, re.M)
                if dm:
                    params = [p.strip() for p in dm.group(1).split(",") if p.strip() and p.strip() not in ("self", "cls")]
                    label = f"{name}({', '.join(params)})"
                    if arg < len(params):
                        s = label.index(params[arg], len(name) + 1)
                        self.signature.emit(i, label, s, s + len(params[arg]), "")
                    else:
                        self.signature.emit(i, label, -1, -1, "")
                    return
            self.signature.emit(i, "", -1, -1, "")
        if not c or not c.up or not c.caps.get("signatureHelpProvider"):
            by_hand()
            return
        self._push_changes()

        def got(result, error):
            sigs = (result or {}).get("signatures") or []
            if error or not sigs:
                by_hand()
                return
            k = min(len(sigs) - 1, int(result.get("activeSignature") or 0))
            sig = sigs[k]
            label = sig.get("label", "")
            params = sig.get("parameters") or []
            p = int(sig.get("activeParameter", result.get("activeParameter") or 0) or 0)
            a = b = -1
            if 0 <= p < len(params):
                pl = params[p].get("label")
                if isinstance(pl, list) and len(pl) == 2:
                    a, b = int(pl[0]), int(pl[1])
                elif isinstance(pl, str) and pl in label:
                    a = label.index(pl, label.find("(") + 1 if "(" in label else 0)
                    b = a + len(pl)
            docs = sig.get("documentation") or ""
            if isinstance(docs, dict):
                docs = docs.get("value", "")
            self.signature.emit(i, label, a, b, str(docs)[:400])
        c.request("textDocument/signatureHelp", {"textDocument": {"uri": d.uri}, "position": {"line": line, "character": col}}, got)

    # ---------------------------------------------------------------- quick fixes
    def _project_modules(self) -> set:
        if not self._root:
            return set()
        out = set()
        for rel in self._active_files()[:20000]:
            p = Path(rel)
            if p.suffix == ".py" and p.stem != "__init__" and len(p.parts) <= 2:
                out.add(p.stem)
            elif p.name == "__init__.py" and len(p.parts) == 2:
                out.add(p.parts[0])
        return out

    @Slot(int, int, int)
    def quickFixes(self, i: int, line: int, col: int) -> None:
        """Ctrl+.: what can be done about the problems on this line (the language server's fixes and our own)."""
        if not 0 <= i < len(self._docs):
            return
        d = self._docs[i]
        own = more.python_fixes(d.text, d.problems, line, self._project_modules()) if d.lang == "Python" else []
        self._fixes = {"tab": i, "list": [dict(f, kind="own") for f in own]}
        c = self._client_for(d, start=False)
        here = [p for p in d.problems if p["line"] <= line <= p.get("endLine", p["line"])]
        if not c or not c.up or not c.caps.get("codeActionProvider"):
            self.fixesFound.emit(i, [{"title": f["title"]} for f in self._fixes["list"]])
            return
        self._push_changes()
        diags = [{"range": {"start": {"line": p["line"], "character": p["col"]}, "end": {"line": p["endLine"], "character": p["endCol"]}},
                  "severity": p["severity"], "message": p["message"], "source": p.get("source", "")} for p in here]
        end = len(d.text.split("\n")[line]) if line < len(d.text.split("\n")) else 0

        def got(result, error):
            for a in (result or []) if not error else []:
                if a.get("disabled"):
                    continue
                self._fixes["list"].append({"title": a.get("title", "Fix"), "kind": "lsp", "action": a})
            self.fixesFound.emit(i, [{"title": f["title"]} for f in self._fixes["list"]])
        c.request("textDocument/codeAction", {"textDocument": {"uri": d.uri}, "range": {"start": {"line": line, "character": 0}, "end": {"line": line, "character": end}},
                                              "context": {"diagnostics": diags, "triggerKind": 1}}, got)

    def _workspace_edit(self, edit: dict) -> bool:
        """A WorkspaceEdit a language helper wants made (a fix's own, or one it sends unasked): made only as unsaved
        changes in tabs inside the project (see apply_edits). Whether all of it was made: creating, renaming or
        deleting files isn't, so such an edit isn't made at all."""
        if not isinstance(edit, dict):
            return False
        edits = {}
        for change in edit.get("documentChanges") or []:
            if not isinstance(change, dict) or not isinstance(change.get("textDocument"), dict) or not isinstance(change.get("edits", []), list):
                self.said.emit("A language helper's change wasn't made: it would create, rename or delete files.", True)
                return False
            edits.setdefault(QUrl(str(change["textDocument"].get("uri", ""))).toLocalFile(), []).extend(change.get("edits", []))
        changes = edit.get("changes") or {}
        if not isinstance(changes, dict):
            return False
        for uri, es in changes.items():
            if not isinstance(es, list):
                return False
            edits.setdefault(QUrl(str(uri)).toLocalFile(), []).extend(es)
        if not edits:
            return True
        self.apply_edits(edits, server=True)
        return self._edits_all

    @Slot(int)
    def applyFix(self, k: int) -> None:
        fx = getattr(self, "_fixes", None)
        if not fx or not 0 <= k < len(fx["list"]) or not 0 <= fx["tab"] < len(self._docs):
            return
        f, i = fx["list"][k], fx["tab"]
        d = self._docs[i]
        if f["kind"] == "own":
            self._edit_text(i, more.edits_to_offsets(d.text, f["edits"]))
            return
        a = f["action"]
        if a.get("edit"):
            self._workspace_edit(a["edit"])
        cmd = a.get("command") if isinstance(a.get("command"), dict) else (a if "command" in a and isinstance(a.get("command"), str) else None)
        c = self._client_for(d, start=False)
        if cmd and c:
            c.request("workspace/executeCommand", {"command": cmd["command"], "arguments": cmd.get("arguments") or []}, lambda r, e: None)

    # ---------------------------------------------------------------- merge conflicts
    @Slot(int, result="QVariantList")
    def conflictsOf(self, i: int) -> list:
        return more.conflicts(self._docs[i].text) if 0 <= i < len(self._docs) and "<<<<<<<" in self._docs[i].text else []

    @Slot(int, int, str)
    def resolveConflict(self, i: int, k: int, which: str) -> None:
        """Settle conflict k (or all of them, k < 0): keep ours, theirs or both. One undo step."""
        if not 0 <= i < len(self._docs) or which not in ("ours", "theirs", "both"):
            return
        d = self._docs[i]
        found = more.conflicts(d.text)
        lines = d.text.split("\n")
        starts = [0]
        for l in lines:
            starts.append(starts[-1] + len(l) + 1)
        edits = []
        for n, c in enumerate(found):
            if k >= 0 and n != k:
                continue
            sides = [c["ours"]] if which == "ours" else [c["theirs"]] if which == "theirs" else [c["ours"], c["theirs"]]
            keep = "\n".join(x for x in sides if x != "")
            a, b = starts[c["start"]], min(len(d.text), starts[c["end"] + 1])
            body = keep + ("\n" if keep and b > starts[c["end"]] + len(lines[c["end"]]) else "")
            edits.append([a, b, body])
        if edits:
            self._edit_text(i, edits)
            left = len(more.conflicts(d.text))
            if not left:
                self.said.emit("No conflicts left: save it, then mark it resolved.", False)

    @Slot(str, result=str)
    def markResolved(self, rel: str) -> str:
        """Tell Git a conflicted file is settled (it's added to the commit)."""
        d = next((x for x in self._docs if os.path.relpath(x.path, self._root) == rel), None) if self._root else None
        if d and "<<<<<<<" in d.text and more.conflicts(d.text):
            return "It still has conflicts in it."
        if d and d.dirty:
            i = self._docs.index(d)
            got = self.save(i, False)
            if got:
                return "Save it first."
        return self._git_do("add", "--", rel, then_say=f"{Path(rel).name} marked resolved.")

    # ---------------------------------------------------------------- the outline and sticky scroll
    @Slot(int, result="QVariantList")
    def outline(self, i: int) -> list:
        if not 0 <= i < len(self._docs):
            return []
        return self._scoped_for(i)

    @Slot(int, int, result="QVariantList")
    def crumbsAt(self, i: int, line: int) -> list:
        """Where the cursor is, as the scopes around it (outermost first): Shop › add."""
        if not 0 <= i < len(self._docs) or self._docs[i].binary:
            return []
        inside = [sc for sc in self._scoped_for(i) if sc["line"] <= line <= sc["end"]]
        inside.sort(key=lambda sc: (sc["indent"], sc["line"]))
        return [{"name": sc["name"], "kind": sc.get("kind", ""), "line": sc["line"]} for sc in inside][-4:]

    @Slot(int, int, result="QVariantList")
    def stickyAt(self, i: int, line: int) -> list:
        """The lines that open the scopes the top line of the view is in (pinned at the editor's top), leaving out
        a scope that ends before the line that would show beneath them."""
        if not 0 <= i < len(self._docs):
            return []
        d = self._docs[i]
        keep = []
        for sc in more.enclosing(self._scoped_for(i), line):  # a scope that ends before the line that would show under it goes
            if sc["end"] >= line + len(keep) + 1:
                keep.append(sc)
        q, _ = self._qdoc(i)
        lines = None if q is not None else d.text.split("\n")

        def text_of(n):                                       # (one line, from the document: not the whole text split)
            if lines is not None:
                return lines[n] if n < len(lines) else ""
            return q.findBlockByNumber(n).text()
        return [{"line": sc["line"], "text": text_of(sc["line"]).rstrip()} for sc in keep][-4:]
