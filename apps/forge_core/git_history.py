"""Forge: file history and blame."""
import os
import re
import subprocess
import time
from pathlib import Path

from forge_core.files import as_int
from forge_core.git_data import ago, git, lane_graph, parse_blame, parse_log, show_rows


class HistoryMixin:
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

    def relOf(self, i: int) -> str:
        """An open file's path inside the project ("" when it isn't in it): for This File's History."""
        if not self._root or not (0 <= i < len(self._docs)):
            return ""
        path = self._docs[i].path or ""
        return os.path.relpath(path, self._root) if path.startswith(str(self._root) + os.sep) else ""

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

    def commitRows(self, sha: str, rel: str) -> list:
        if not self._root or not re.fullmatch(r"[0-9a-f]{4,40}", sha or ""):
            return []
        try:
            out = git(self._root, "show", "--format=", "--no-color", "--no-ext-diff", "-U3", sha, *(["--", rel] if rel else []), timeout=20).stdout
        except (OSError, subprocess.SubprocessError):
            return []
        return show_rows(out)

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
