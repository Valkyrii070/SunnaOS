"""Forge: file history and blame."""
import re
import huginn_code_more as more

from .editor_api import CHANGED, after_reports, submit
from .expressions import debug_expression, lsp_edit_ok


class LanguageHistoryMixin:
    def _guess_definition(self, d, line: int, col: int, show=None) -> None:
        lines = d.text.split("\n")
        if not 0 <= line < len(lines):
            return
        text = lines[line]
        m = next((m for m in re.finditer(r"[A-Za-z_][A-Za-z0-9_]*", text) if m.start() <= col <= m.end()), None)
        if not m:
            return
        name = m.group()
        pat = re.compile(rf"^\s*(?:async\s+)?(?:def|class|function|func|fn|struct|enum|interface|type|const|let|var)\s+{re.escape(name)}\b")
        for n, l in enumerate(lines):
            if pat.match(l):
                if show:
                    show(d.path, n)
                else:
                    self.jump.emit(self._docs.index(d), n, l.find(name))
                return
        self.said.emit(f"Couldn't find where “{name}” is made.", True)

    def hover(self, i: int, line: int, col: int, before: str = "") -> None:
        """What the thing at a place is (the language's helper), shown as a tip; `before`: said first (a problem
        there)."""
        if not 0 <= i < len(self._docs):
            return
        d = self._docs[i]
        c = self._client_for(d, start=False)
        if not c or not c.caps.get("hoverProvider", True):
            if before:
                self.hoverText.emit(i, before)
            return

        def got(result, error):
            text = ""
            if result:
                contents = result.get("contents")
                if isinstance(contents, dict):
                    text = contents.get("value", "")
                elif isinstance(contents, list):
                    text = "\n\n".join(x.get("value", "") if isinstance(x, dict) else str(x) for x in contents)
                else:
                    text = str(contents or "")
            text = "\n\n---\n\n".join(t for t in (before, text.strip()[:3000]) if t)
            if text:
                self.hoverText.emit(i, text)
        c.request("textDocument/hover", {"textDocument": {"uri": d.uri}, "position": {"line": line, "character": col}}, got)

    def restAt(self, i: int, line: int, col: int) -> None:
        """The pointer rests on the code: while paused, what the expression there holds; otherwise the problem
        there, if any, and what the helper says it is."""
        if not 0 <= i < len(self._docs):
            return
        d = self._docs[i]
        text = self.line_text(i, line)
        if self._dbg is not None and self._dbg.state == "stopped" and d.path:                    # (any file: worked out in the frame that's paused)
            expr = debug_expression(text, col)
            if expr:
                self._rest = (i, expr)
                self._dbg.hover(expr)
            return
        here = [p for p in d.problems if (p["line"], p["col"]) <= (line, col) <= (p["endLine"], max(p["endCol"], p["col"] + 1))]
        before = "\n\n".join(f"**{('Error', 'Warning', 'Note', 'Hint')[max(1, min(4, int(p.get('severity', 1)))) - 1]}:** {p['message']}"
                               + (f" ({p['source']})" if p.get("source") else "") for p in here[:3])
        if not debug_expression(text, col) and not before:
            return
        self.hover(i, line, col, before)

    def _hovered(self, expr: str, value: str) -> None:
        rest = getattr(self, "_rest", None)
        if rest and rest[1] == expr and value:
            self.hoverText.emit(rest[0], f"**{expr}**\n\n```\n{value}\n```")

    def format(self, i: int, then=None, *, retry=True) -> None:
        if not 0 <= i < len(self._docs):
            return
        d = self._docs[i]
        c = self._client_for(d, start=False)
        if not c or not c.caps.get("documentFormattingProvider"):
            if then:
                then()
                return
            self.said.emit("No formatter for this kind of file.", True)
            return
        self._push_changes()

        version = d.version

        def got(result, error):
            after_reports([d], lambda: checked(result))

        def stale(_version=None):
            if retry and d in self._docs:
                self.format(self._docs.index(d), then, retry=False)
                return
            self.said.emit(CHANGED, True)
            if then:
                then()

        def checked(result):
            if d not in self._docs or d.version != version:
                stale()
                return
            if not result:
                if then:
                    then()
                    return
                self.said.emit("Already tidy.", False)
                return
            if not isinstance(result, list) or not all(lsp_edit_ok(e) for e in result):
                if then:
                    then()
                return
            lines = d.text.split("\n")
            offsets = [0]
            for ln in lines:
                offsets.append(offsets[-1] + len(ln) + 1)

            def at(p):
                row = min(p["line"], len(lines))
                return len(d.text) if row >= len(lines) else offsets[row] + more.from16(lines[row], p["character"])
            edits = [[at(e["range"]["start"]), max(at(e["range"]["start"]), at(e["range"]["end"])), e["newText"]] for e in result]
            if getattr(d, "cut", False):
                self.said.emit(CHANGED, True)
                if then:
                    then()
                return
            applied = submit(d, edits, retry=stale)
            if applied is False:
                return
            if applied is None:
                self._edit_text(self._docs.index(d), edits)
            if then:
                then()
        c.request("textDocument/formatting", {"textDocument": {"uri": d.uri}, "options": {"tabSize": len(self._unit(d).replace("\t", " " * self._tab_width(d))), "insertSpaces": self._unit(d) != "\t"}}, got)
