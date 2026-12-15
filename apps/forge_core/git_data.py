"""Forge: Git history and change parsing."""
import os
import re
import subprocess
import time
from pathlib import Path

from forge_core.files import as_int


def git(root: Path, *args, timeout: int = 20, env=None) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                          env=dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", **(env or {})))


def parse_status(out: str) -> tuple:
    """`git status --porcelain=v1 -b -z` -> (branch line, [{path, x, y, kind}])."""
    parts, branch, changes, i = out.split("\0"), "", [], 0
    while i < len(parts):
        entry = parts[i]
        i += 1
        if not entry:
            continue
        if entry.startswith("## "):
            branch = entry[3:]
            continue
        x, y, path = entry[0], entry[1], entry[3:]
        if x in "RC":
            i += 1                                            # the old name follows
        kind = "new" if (x, y) == ("?", "?") else "added" if x == "A" else "deleted" if "D" in (x, y) else "renamed" if x == "R" else "conflict" if "U" in (x, y) or (x, y) in (("A", "A"), ("D", "D")) else "changed"
        changes.append({"path": path, "x": x, "y": y, "kind": kind, "staged": x not in " ?", "unstaged": y != " "})
    return branch, changes


def parse_hunks(diff: str) -> dict:
    """`git diff -U0` -> {line (0-based): "add" | "mod" | "del"} for the gutter."""
    marks = {}
    for m in re.finditer(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", diff, re.M):
        old_n = int(m.group(2)) if m.group(2) is not None else 1
        start, new_n = int(m.group(3)), int(m.group(4)) if m.group(4) is not None else 1
        if new_n == 0:
            marks[max(0, start - 1)] = "del"
        else:
            for k in range(new_n):
                marks[start - 1 + k] = "add" if old_n == 0 else "mod"
    return marks


def diff_rows(diff: str) -> list:
    """A unified diff as rows for the window: {text, kind: add/del/hunk/head/same, old, new}."""
    rows, old, new = [], 0, 0
    for line in diff.split("\n"):
        if line.startswith(("diff --git", "index ", "--- ", "+++ ", "new file", "deleted file", "similarity", "rename ")):
            continue
        m = re.match(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)", line)
        if m:
            old, new = int(m.group(1)), int(m.group(2))
            rows.append({"text": m.group(3).strip() or "…", "kind": "hunk", "old": "", "new": ""})
        elif line.startswith("+"):
            rows.append({"text": line[1:], "kind": "add", "old": "", "new": str(new)})
            new += 1
        elif line.startswith("-"):
            rows.append({"text": line[1:], "kind": "del", "old": str(old), "new": ""})
            old += 1
        elif line.startswith(" "):
            rows.append({"text": line[1:], "kind": "same", "old": str(old), "new": str(new)})
            old += 1
            new += 1
    return rows


# ------------------------------------------------------------------------------------------- who wrote what, and when
def ago(ts: float, now: float = None) -> str:
    d = max(0, (now or time.time()) - ts)
    for size, unit in ((31536000, "year"), (2592000, "month"), (604800, "week"), (86400, "day"), (3600, "hour"), (60, "minute")):
        if d >= size:
            n = int(d // size)
            return f"{n} {unit}{'s' if n != 1 else ''} ago"
    return "just now"


def parse_blame(porcelain: str) -> list:
    """`git blame --porcelain` -> one entry a line: {sha, author, time, summary}."""
    commits, lines, cur = {}, [], None
    for raw in porcelain.split("\n"):
        if not raw:
            continue
        if raw.startswith("\t"):
            if cur:
                lines.append(cur)
            continue
        parts = raw.split(" ")
        if len(parts[0]) == 40 and all(c in "0123456789abcdef" for c in parts[0]) and len(parts) >= 3:
            sha = parts[0]
            info = commits.setdefault(sha, {"sha": sha, "author": "", "time": 0, "summary": ""})
            cur = info
        elif cur is not None:
            key, _, val = raw.partition(" ")
            if key == "author":
                cur["author"] = val
            elif key == "author-time":
                cur["time"] = as_int(val)
            elif key == "summary":
                cur["summary"] = val
    return lines


def lane_graph(commits: list) -> list:
    """Lanes for a commit graph (newest first): each commit gets its lane and the lines to draw to the next row."""
    lanes = []
    out = []
    for c in commits:
        sha, parents = c["sha"], c.get("parents") or []
        if sha in lanes:
            lane = lanes.index(sha)
        else:
            lanes.append(sha)
            lane = len(lanes) - 1
        before = list(lanes)
        lanes[lane] = parents[0] if parents else None
        for p in parents[1:]:
            if p not in lanes:
                lanes.append(p)
        # two lanes waiting for the same commit join
        seen = {}
        for k, x in enumerate(lanes):
            if x is None:
                continue
            if x in seen:
                lanes[k] = None
            else:
                seen[x] = k
        while lanes and lanes[-1] is None:
            lanes.pop()
        down = []                                              # from this row's lanes to the next row's
        for k, x in enumerate(before):
            if x is None:
                continue
            if k == lane:
                for p in parents:
                    if p in lanes:
                        down.append([k, lanes.index(p)])
            elif x in lanes:
                down.append([k, lanes.index(x)])
        out.append(dict(c, lane=lane, width=max(len(before), len(lanes), 1), down=down))
    return out


def parse_log(out: str) -> list:
    commits = []
    for line in out.split("\n"):
        f = line.split("\x1f")
        if len(f) >= 7:
            commits.append({"sha": f[0], "short": f[1], "author": f[2], "time": as_int(f[3]), "subject": f[4], "parents": f[5].split(), "refs": f[6].strip()})
    return commits


def show_rows(text: str) -> list:
    """`git show` of a commit: a heading row for each file, then its changes."""
    rows = []
    for chunk in re.split(r"^(?=diff --git )", text, flags=re.M):
        m = re.match(r"diff --git a/(.+?) b/(.+)", chunk)
        if not m:
            continue
        rows.append({"text": m.group(2), "kind": "file", "old": "", "new": ""})
        rows += diff_rows(chunk)
    return rows


VCS_EMPTY = {"lfs": {}, "locks": {}, "lockWhy": "", "p4": None, "p4files": [], "p4changes": [], "p4why": "", "busy": ""}
