"""Forge: snippets, signatures, fixes and conflicts."""
import os
from pathlib import Path
from PySide6.QtCore import Slot
import huginn_code_more as more

from .code_document import Doc


class ActionsMixin:
    # ---------------------------------------------------------------- snippets
    @Slot(int, str, str, result="QVariantMap")
    def expandSnippet(self, i: int, body: str, indent: str) -> dict:
        return self._workspace.expandSnippet(i, body, indent)

    def _with_snippets(self, d: Doc, line: int, col: int, items: list) -> list:
        return self._workspace._with_snippets(d, line, col, items)

    # ---------------------------------------------------------------- what a call wants
    @Slot(int, int, int)
    def signatureAt(self, i: int, line: int, col: int) -> None:
        return self._workspace.signatureAt(i, line, col)

    # ---------------------------------------------------------------- quick fixes
    def _project_modules(self) -> set:
        return self._workspace._project_modules()

    @Slot(int, int, int)
    def quickFixes(self, i: int, line: int, col: int) -> None:
        return self._workspace.quickFixes(i, line, col)

    def _workspace_edit(self, edit: dict) -> bool:
        return self._workspace._workspace_edit(edit)

    @Slot(int)
    def applyFix(self, k: int) -> None:
        return self._workspace.applyFix(k)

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
