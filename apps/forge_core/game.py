"""Godot project helpers and matching game bug reports to recent projects."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path


RESOURCES = {".gdshader", ".gdshaderinc", ".tres", ".tscn", ".res", ".material", ".theme"}     # reloaded in the game as files
BUDGETS = {"30": 1000 / 30, "60": 1000 / 60, "90": 1000 / 90, "120": 1000 / 120, "144": 1000 / 144}
# a member variable whose first value is a plain number: `var speed := 300.0`, `@export var jump: float = 4`
MEMBER = re.compile(r"^(?:@\w+(?:\([^)]*\))?\s+)*var\s+(\w+)\s*(?::\s*(\w+)\s*)?(?::?=)\s*(-?\d[\d_]*(?:\.\d*)?(?:[eE][+-]?\d+)?)\s*(?:#.*)?$")
NUMBER = re.compile(r"-?\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?")


def godot_run(command: str, godot: str) -> bool:
    """Is this command the game itself being run (not the editor, an export, an import or a script)?"""
    if not godot or godot not in command or "--path" not in command:
        return False
    return not any(w in command for w in (" --editor", " -e ", " --export", " --import", " --quit", " --check-only", " -s ", " --script", " --remote-debug",
                                           " --doctool", " --headless --path . --quit", "--dump-"))


def res_to_rel(path: str, root: Path) -> str:
    """res://scripts/player.gd → scripts/player.gd; a full path inside the project → its place in it; else ""."""
    if path.startswith("res://"):
        return path[6:]
    if root and path.startswith("/"):
        try:
            return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
        except (ValueError, OSError):
            return ""
    return ""


def func_line(text: str, line: int, name: str) -> int:
    """Where a profiled function starts, 0-based: Godot names a function by a line at or just after its `func`."""
    short = name.split(".")[-1].split(":")[-1]
    lines = text.split("\n")
    for k in range(min(len(lines) - 1, line), max(-1, line - 6), -1):
        if re.match(rf"\s*(static\s+)?func\s+{re.escape(short)}\b", lines[k] if 0 <= k < len(lines) else ""):
            return k
    return max(0, min(line - 1, len(lines) - 1))


def member_of(line_text: str):
    """(name, value) when the line gives a member variable a plain number; else None."""
    m = MEMBER.match(line_text.strip())
    if not m:
        return None
    name, kind, num = m.group(1), m.group(2) or "", m.group(3).replace("_", "")
    if kind == "float" or any(c in num for c in ".eE"):
        return name, float(num)
    if kind in ("", "int"):
        return name, int(num)
    return None


def step_number(text: str, steps: int, fine: bool = False) -> str:
    """A number nudged by `steps` of its own last place (300 → 301, 4.25 → 4.26), kept in the same shape."""
    neg = text.startswith("-")
    body = text[1:] if neg else text
    if "e" in body.lower():
        v = float(text) * (1.01 ** steps)
        return f"{v:g}"
    if "." in body:
        places = len(body.split(".", 1)[1]) or 1
        v = round(float(text) + steps * 10 ** -places, places)
        return f"{v:.{places}f}"
    return str(int(text.replace("_", "")) + steps)          # (a whole number stays one: its type in the code is kept)


def crash_short(r: dict) -> str:
    """A crash report in a few words for a list: where it crashed, and why ("hit, enemy.gd line 6 · enemy health…")."""
    c = r.get("crash") if r.get("kind") == "crash" else None
    if not isinstance(c, dict):
        return ""
    at = next((f for f in c.get("frames", []) if f.get("file") and f.get("line") and not f.get("native")), None)
    where = f"{(at.get('func') or '').split('(')[0].split('::')[-1].split('.')[-1]}, {at['file'].replace(chr(92), '/').rsplit('/', 1)[-1]} line {at['line']}" if at else ""
    why = (c.get("message") or c.get("signalWords") or "").split("\n")[0][:80]
    return " · ".join(x for x in (where.lstrip(", "), why) if x)


def project_for_report(folder: str) -> str:
    """Which of Forge's recent projects a bug report came from (by the project's name in its report.json)."""
    import huginn_bugcapture as bc
    try:
        name = (json.loads((Path(folder) / "report.json").read_text(encoding="utf-8")).get("project") or {}).get("name", "")
    except (OSError, ValueError):
        return ""
    if not name:
        return ""
    state = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "huginn" / "code.json"
    try:
        recent = json.loads(state.read_text(encoding="utf-8")).get("recent", [])
    except (OSError, ValueError):
        return ""
    for r in recent if isinstance(recent, list) else []:
        if isinstance(r, str) and bc.project_of(r, up=1)[2] == name:
            return r
    return ""
