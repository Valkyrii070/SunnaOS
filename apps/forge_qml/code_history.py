"""Forge: file history and blame."""
import os
import re
import subprocess
import time
from pathlib import Path
from PySide6.QtCore import Slot
import huginn_code_more as more

from .code_files import as_int
from .code_document import Doc
from .code_git_data import ago, diff_rows, git, lane_graph, parse_blame, parse_log, show_rows
from .code_expressions import debug_expression, lsp_edit_ok


class HistoryMixin:
    # ---------------------------------------------------------------- a file's history
    @Slot(int, result="QVariantList")
    def historyOf(self, i: int) -> list:
        return more.history_list(self._docs[i].path) if 0 <= i < len(self._docs) else []

    @Slot(int, str, result="QVariantList")
    def historyDiff(self, i: int, ident: str) -> list:
        """The changes from a kept version to the text now, as rows for the diff sheet."""
        old = more.history_read(self._docs[i].path, ident) if 0 <= i < len(self._docs) else None
        return diff_rows(more.history_diff(old, self._docs[i].text)) if old is not None else []

    @Slot(int, str, result=bool)
    def historyRestore(self, i: int, ident: str) -> bool:
        """Put a kept version's text back in the editor (not saved until you save; undo brings back what was there)."""
        old = more.history_read(self._docs[i].path, ident) if 0 <= i < len(self._docs) else None
        if old is None or self._docs[i].read_only:
            return False
        if old != self._docs[i].text:
            self._edit_text(i, [[0, len(self._docs[i].text), old.replace("\r\n", "\n")]])
        return True

    def _guess_definition(self, d: Doc, line: int, col: int, show=None) -> None:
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

    @Slot(int, int, int)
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

    @Slot(int, int, int)
    def restAt(self, i: int, line: int, col: int) -> None:
        """The pointer rests on the code: while paused, what the expression there holds; otherwise the problem
        there, if any, and what the helper says it is."""
        if not 0 <= i < len(self._docs):
            return
        d = self._docs[i]
        q, _ = self._qdoc(i)
        if q is not None:
            text = q.findBlockByNumber(line).text() if 0 <= line < q.blockCount() else ""
        else:
            lines = d.text.split("\n")
            text = lines[line] if 0 <= line < len(lines) else ""
        if self._dbg.state == "stopped" and d.path:                    # (any file: worked out in the frame that's paused)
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

    @Slot(int)
    def format(self, i: int, then=None) -> None:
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

        def got(result, error):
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
            if d in self._docs:
                self._edit_text(self._docs.index(d), [[at(e["range"]["start"]), max(at(e["range"]["start"]), at(e["range"]["end"])), e["newText"]] for e in result])
            if then:
                then()
        c.request("textDocument/formatting", {"textDocument": {"uri": d.uri}, "options": {"tabSize": len(self._unit(d).replace("\t", " " * self._tab_width(d))), "insertSpaces": self._unit(d) != "\t"}}, got)



    # ---------------------------------------------------------------- blame and history
    @Slot(int, result="QVariantList")
    def blame(self, i: int) -> list:
        """Who last changed each line of a file, and when: [{sha, short, author, when, summary, first}] a line; lines
        not committed yet say so. `first` marks where a run of lines from one commit starts."""
        if not (0 <= i < len(self._docs)) or not self._root or not self._git:
            return []
        d = self._docs[i]
        try:
            r = subprocess.run(["git", "-C", str(self._root), "blame", "--porcelain", "--contents", "-", "--", str(Path(d.path).relative_to(self._root))],
                               input=d.text, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20)
        except (OSError, subprocess.SubprocessError, ValueError):
            return []
        if r.returncode != 0:
            return []
        out, prev = [], None
        now = time.time()
        for b in parse_blame(r.stdout):
            mine = b["sha"].startswith("0000000")
            out.append({"sha": "" if mine else b["sha"], "short": "" if mine else b["sha"][:7], "author": "You" if mine else b["author"],
                        "when": "not committed" if mine else ago(b["time"], now), "summary": "" if mine else b["summary"], "first": b["sha"] != prev})
            prev = b["sha"]
        return out

    @Slot(int, result=str)
    def relOf(self, i: int) -> str:
        """An open file's path inside the project ("" when it isn't in it): for This File's History."""
        if not self._root or not (0 <= i < len(self._docs)):
            return ""
        path = self._docs[i].path or ""
        return os.path.relpath(path, self._root) if path.startswith(str(self._root) + os.sep) else ""

    @Slot(str, result="QVariantList")
    def history(self, rel: str) -> list:
        """The project's commits (or one file's, following renames), newest first, with a lane graph to draw."""
        if not self._root or not self._git:
            return []
        args = ["log", "--format=%H%x1f%h%x1f%an%x1f%at%x1f%s%x1f%P%x1f%D", "-n", "300"]
        args += (["--follow", "--", rel] if rel else ["--all", "--date-order"])
        try:
            out = git(self._root, *args, timeout=20).stdout
        except (OSError, subprocess.SubprocessError):
            return []
        now = time.time()
        rows = lane_graph(parse_log(out)) if not rel else [dict(c, lane=0, width=1, down=[[0, 0]]) for c in parse_log(out)]
        for c in rows:
            c["when"] = ago(c["time"], now)
        return rows

    @Slot(str, str, result="QVariantList")
    def commitRows(self, sha: str, rel: str) -> list:
        if not self._root or not re.fullmatch(r"[0-9a-f]{4,40}", sha or ""):
            return []
        try:
            out = git(self._root, "show", "--format=", "--no-color", "--no-ext-diff", "-U3", sha, *(["--", rel] if rel else []), timeout=20).stdout
        except (OSError, subprocess.SubprocessError):
            return []
        return show_rows(out)

    @Slot(str, result="QVariantMap")
    def commitInfo(self, sha: str) -> dict:
        if not self._root or not re.fullmatch(r"[0-9a-f]{4,40}", sha or ""):
            return {}
        try:
            out = git(self._root, "show", "-s", "--format=%H%x1f%an%x1f%ae%x1f%at%x1f%B", sha, timeout=10).stdout
            stat = git(self._root, "show", "--format=", "--numstat", sha, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            return {}
        f = out.split("\x1f")
        if len(f) < 5:
            return {}
        files = []
        for line in stat.splitlines():
            parts = line.split("\t")
            if len(parts) == 3:
                files.append({"path": parts[2], "added": parts[0], "removed": parts[1]})
        return {"sha": f[0], "author": f[1], "email": f[2], "when": time.strftime("%-d %b %Y, %H:%M", time.localtime(min(as_int(f[3]), 2 ** 31))), "message": f[4].strip(), "files": files}
