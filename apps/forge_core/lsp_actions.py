"""Forge: snippets, signatures, fixes and conflicts."""
import re
from pathlib import Path
import huginn_code_more as more
from .lsp_text import local_path
from .background import background
from .folders import files_in


class LanguageActionsMixin:
    def expandSnippet(self, i: int, body: str, indent: str) -> dict:
        unit = self._unit(self._docs[i]) if 0 <= i < len(self._docs) else "    "
        return more.snippet_parse(body, unit, indent)

    def _with_snippets(self, d, line: int, col: int, items: list) -> list:
        lines = d.text.split("\n")
        here = lines[line][:max(0, col)] if 0 <= line < len(lines) else ""
        m = re.search(r"[A-Za-z_][A-Za-z0-9_]*$", here)
        prefix = m.group() if m else ""
        if not prefix or re.search(r"[.\w]$", here[:len(here) - len(prefix)]):   # not after a dot
            return items
        return more.snippet_items(d.lang, prefix) + items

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

    def quickFixes_async(self, i, line, col):
        if not 0 <= i < len(self._docs):
            return
        doc, root = self._docs[i], self._root
        if not root or doc.lang != "Python" or self._files_cache is not None:
            self.quickFixes(i, line, col)
            return
        hidden = list(self._hide)

        def ready(files):
            if isinstance(files, Exception):
                self.said.emit(str(files), True)
            elif root == self._root and hidden == self._hide and i < len(self._docs) and self._docs[i] is doc:
                self._files_cache = files
                self.quickFixes(i, line, col)

        background(self.loop, lambda: files_in(root, hidden), ready)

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
            edits.setdefault(local_path(str(change["textDocument"].get("uri", ""))), []).extend(change.get("edits", []))
        changes = edit.get("changes") or {}
        if not isinstance(changes, dict):
            return False
        for uri, es in changes.items():
            if not isinstance(es, list):
                return False
            edits.setdefault(local_path(str(uri)), []).extend(es)
        if not edits:
            return True
        self.apply_edits(edits, server=True)
        return self._edits_all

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
