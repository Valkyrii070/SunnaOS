"""Forge and the game it runs: the Running Game panel (stutters traced to the code that caused them, the slowest
functions, the game's errors), saved changes sent to the running game, numbers tweaked live, and bug reports
from the game bar opened beside the code.

GameSide (Backend.game) holds the line to a Godot 4 game (huginn_godot_link): Forge's runs of the game are given
--remote-debug to reach it. BugReports (Backend.bugs) reads Documents › Bug Reports (huginn_bugcapture)."""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from forge_core import build as hb
from forge_qml import godot_link_qt as gl
from forge_core import godot_scene as gs
import huginn_remote_deck as rd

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


class GameSide(QObject):
    changed = Signal()                                       # the line, the game, the settings
    framesChanged = Signal()                                 # the graph, hitches and slowest (a few times a second)
    errorsChanged = Signal()
    said = Signal(str, bool)

    def __init__(self, code, parent=None):
        super().__init__(parent)
        self._code = code
        self._link, self._root, self._send_saves, self._told = None, None, True, set()
        self._budget_key = "60"

    # ---- the project
    def set_root(self, root) -> None:
        root = Path(root) if root else None
        if root == self._root and (self._link is not None) == self._wanted(root):
            return
        if self._link is not None:
            self._link.close()
            self._link.deleteLater()
            self._link = None
        self._root = root
        if self._wanted(root):
            self._link = gl.GameLink(self, BUDGETS[self._budget_key])
            if self._link.listen():
                self._link.changed.connect(self.changed.emit)
                self._link.changed.connect(self._link_changed)
                self._link.framesChanged.connect(self.framesChanged.emit)
                self._link.framesChanged.connect(self.changed.emit)          # (the frame rate it shows)
                self._link.errorRaised.connect(self._error)
                self._link.hitchFound.connect(lambda _h: None)
            else:
                self._link = None
        self.changed.emit()
        self.framesChanged.emit()
        self.errorsChanged.emit()

    def _link_changed(self) -> None:
        """The game went (the link dropped): if it crashed, its log says so (a run from the terminal has no other
        output Forge sees). A run on a Steam Deck is read from what it printed instead."""
        lk, was = self._link, getattr(self, "_was_on", False)
        self._was_on = bool(lk and lk.connected)
        if not was or self._was_on or not self._root or rd.active_run(self._root):
            return
        root = self._root
        from PySide6.QtCore import QTimer

        def look():
            import huginn_crash as hc
            log = hc.godot_log(hc.project_info(root).get("name", ""))
            try:
                fresh = log is not None and time.time() - log.stat().st_mtime < 15 and "handle_crash:" in log.read_text(encoding="utf-8", errors="replace")[-200000:]
            except OSError:
                fresh = False
            if fresh and root == self._root:
                self._code.crashCheck("", str(log))
        QTimer.singleShot(1200, look)                        # (Godot writes its last lines as it goes)

    @staticmethod
    def _wanted(root) -> bool:
        return bool(root) and (Path(root) / "project.godot").is_file() and hb.godot_major(Path(root)) >= 4

    def decorate(self, command: str) -> str:
        """A run of the game from Forge (Run, Run the Game, Run as a Steam Deck) reaches Forge."""
        if self._link is None or not self._link.port or not self._root:
            return command
        door, remote, _mount = self._code._place()
        if remote:                                            # (the game runs on another computer or in a container)
            return command
        if not godot_run(command, hb.godot_command(self._root)):
            return command
        return f"{command} {self._link.argument()}"

    # ---- what the panel shows
    def _state(self) -> dict:
        lk = self._link
        frames = list(lk.hitches.graph)[-240:] if lk else []
        recent = sorted(ms for _n, ms, _h in frames[-60:])
        typical = recent[len(recent) // 2] if recent else 0
        run = rd.active_run(self._root) if lk is not None and lk.connected else None
        return {"on": lk is not None, "running": bool(lk and lk.connected), "name": lk.name if lk else "", "watching": bool(lk and lk.watching),
                "where": run.get("deck", "") if run else "",
                "budget": self._budget_key, "budgetMs": round(BUDGETS[self._budget_key], 2), "sendSaves": self._send_saves,
                "fps": lk.fps() if lk and lk.watching else 0, "typicalMs": round(typical, 2), "frames": len(frames)}

    state = Property("QVariantMap", _state, notify=changed)

    def _graph(self) -> list:
        lk = self._link
        if lk is None:
            return []
        return [{"ms": ms, "hitch": h} for _n, ms, h in list(lk.hitches.graph)[-240:]]

    graph = Property("QVariantList", _graph, notify=framesChanged)

    def _place_of(self, fn: dict) -> dict:
        rel = res_to_rel(fn.get("file", ""), self._root)
        line = fn.get("line", 0)
        if rel and fn.get("name"):
            text = self._text_of(rel)
            line = func_line(text, line, fn["name"]) if text else max(0, line - 1)
        return {**fn, "rel": rel, "line0": line, "short": fn.get("name", "").split(".")[-1], "where": f"{rel.rsplit('/', 1)[-1]}:{line + 1}" if rel else ""}

    def _hitches(self) -> list:
        lk = self._link
        if lk is None:
            return []
        out = []
        for h in reversed(list(lk.hitches.found)):
            out.append({**h, "functions": [self._place_of(f) for f in h["functions"]]})
        return out

    hitches = Property("QVariantList", _hitches, notify=framesChanged)

    def _slowest(self) -> list:
        lk = self._link
        return [self._place_of(r) for r in lk.hitches.slowest(30)] if lk else []

    slowest = Property("QVariantList", _slowest, notify=framesChanged)

    def _error(self, e: dict) -> None:
        self.errorsChanged.emit()

    def _errors(self) -> list:
        lk = self._link
        if lk is None:
            return []
        out = []
        for e in reversed(list(lk.errors)):
            rel, line, func = res_to_rel(e["file"], self._root), e["line"], e["func"]
            stack = [{**s, "rel": res_to_rel(s["file"], self._root), "line0": max(0, s["line"] - 1)} for s in e["stack"]]
            if not rel:                                       # raised inside Godot (push_error, a failed check): where the game's code called it
                mine = next((s for s in stack if s["rel"]), None)
                if mine:
                    rel, line, func = mine["rel"], mine["line"], mine["func"]
            out.append({**e, "rel": rel, "line": line, "func": func, "line0": max(0, line - 1), "stack": stack,
                        "where": f"{rel.rsplit('/', 1)[-1]}:{line}" if rel else e["file"]})
        return out

    errors = Property("QVariantList", _errors, notify=errorsChanged)

    def _text_of(self, rel: str) -> str:
        path = str(self._root / rel) if self._root else rel
        d = next((d for d in self._code._docs if d.path == path), None)
        if d is not None:
            return d.text
        try:
            return Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    # ---- what the panel does
    @Slot(bool)
    def watch(self, on: bool) -> None:
        if self._link is not None:
            self._link.watch(on)

    @Slot(str)
    def setBudget(self, key: str) -> None:
        if key in BUDGETS:
            self._budget_key = key
            if self._link is not None:
                self._link.hitches.budget = BUDGETS[key]
            self.changed.emit()

    @Slot(bool)
    def setSendSaves(self, on: bool) -> None:
        self._send_saves = bool(on)
        self.changed.emit()

    @Slot()
    def clear(self) -> None:
        if self._link is not None:
            self._link.hitches.clear()
            self._link.errors.clear()
        self.framesChanged.emit()
        self.errorsChanged.emit()

    @Slot(str, int)
    def open(self, rel: str, line0: int) -> None:
        if rel:
            self._code.openRel(rel, max(0, int(line0)), 0)

    # ---- saved changes, and numbers tweaked, reach the running game
    def saved(self, path: str) -> None:
        lk = self._link
        if lk is None or not lk.connected or not self._send_saves or not self._root:
            return
        rel = res_to_rel(path, self._root)
        if not rel:
            return
        run = rd.active_run(self._root)
        deck = rd.find(run["deck"]) if run and not run.get("build") else None
        if deck is not None:                                  # the game runs on a Steam Deck: the file goes there first
            root, folder = self._root, run["folder"]

            def work():
                sent = rd.push(deck, root, [rel], folder)
                self._code._back.emit(lambda: self._send_saved(path, rel) if sent else self.said.emit(
                    f"{Path(path).name} couldn't be sent to {deck['name']}, so the game there still has the old one.", True))
            threading.Thread(target=work, daemon=True).start()
            return
        self._send_saved(path, rel)

    def _send_saved(self, path: str, rel: str) -> None:
        lk = self._link
        if lk is None or not lk.connected:
            return
        res, suffix = "res://" + rel, Path(path).suffix.lower()
        if suffix == ".gd":
            lk.reload_scripts([res])
            self._tell_once("gd", f"{Path(path).name} is running in the game now (what it holds is kept).")
        elif suffix in RESOURCES:
            lk.reload_files([res])
            self._tell_once("res", f"{Path(path).name} was loaded again in the running game.")
        elif suffix == ".cs":
            self._tell_once("cs", "C# changes reach the game when it's run again: Godot can't swap C# in a running game.")

    def _tell_once(self, key: str, text: str) -> None:
        if key not in self._told:
            self._told.add(key)
            self.said.emit(text, False)

    @Slot(int, int, result=str)
    def tweak(self, i: int, line0: int) -> str:
        """A number on line `line0` of tab i was dragged: save the file (the game picks the script up), and if the line
        gives a member variable its first value, set it on every live object of that script too (a running game keeps
        what its variables hold through a reload). What happened, in a few words."""
        code = self._code
        if not 0 <= i < len(code._docs) or self._link is None or not self._link.connected:
            return ""
        d = code._docs[i]
        if d.dirty and code.save(i, False) != "":
            return ""
        lines = d.text.split("\n")
        if not 0 <= line0 < len(lines) or Path(d.path).suffix.lower() != ".gd":
            return ""
        got = member_of(lines[line0])
        if not got or lines[line0][:1] in (" ", "\t"):          # (an indented `var` is a local one)
            return ""
        name, value = got
        rel = res_to_rel(d.path, self._root)
        m = re.search(r"^class_name\s+(\w+)", d.text, re.M)
        kinds = {"res://" + rel} | ({m.group(1)} if m else set())

        def set_on(tree):
            ids = [n["id"] for n in tree if n["type"] in kinds]
            for oid in ids:
                self._link.set_property(oid, name, value)
            self.said.emit(f"{name} = {value} on {len(ids)} {'object' if len(ids) == 1 else 'objects'} in the running game" if ids
                           else f"Nothing in the running game uses {Path(d.path).name} right now.", False)
        self._link.tree(set_on)
        return name

    @Slot(str, int, bool, result=str)
    def nudged(self, number: str, steps: int, fine: bool) -> str:
        return step_number(number, steps, fine)

    def close(self) -> None:
        if self._link is not None:
            self._link.close()


# ------------------------------------------------------------------------------------------- bug reports
LOG_PLACES = [
    re.compile(r" in (?P<file>.+?\.(?:cs|fs|vb)):line (?P<line>\d+)"),              # .NET: at A.B() in /home/…/Source/Rope.cs:line 42
    re.compile(r"\((?P<file>res://[^:()]+):(?P<line>\d+)\)"),                      # at: _process (res://main.gd:15), [0] _process (res://main.gd:15)
    re.compile(r"(?P<file>res://[^\s:()]+):(?P<line>\d+)"),                          # res://main.gd:15 - …
    re.compile(r"(?P<file>(?:/|\b)[\w./-]+\.(?:cpp|h|hpp|cs|c|gd|py|rs|go)):(?P<line>\d+)"),   # Source/Game/Player.cpp:120, PlayerTests.cs:15
    re.compile(r"(?P<file>[\w./-]+\.(?:cpp|h|hpp|cs|c))\((?P<line>\d+)\)"),          # MSVC / Unreal: Player.cpp(120)
]
BAD = re.compile(r"\b(SCRIPT ERROR|ERROR|USER ERROR|Error|error|Assertion|assert|FATAL|Fatal|crash|Crash|exception|Exception|CRITICAL|Unhandled)\b")
WARN = re.compile(r"\b(WARNING|USER WARNING|Warning|warning|LogScript: Warning)\b")


class BugReports(QObject):
    """Documents › Bug Reports, as Forge shows them: the newest first, this game's marked."""
    changed = Signal()

    def __init__(self, code, parent=None, base: Path = None):
        super().__init__(parent)
        self._code, self._base = code, base

    def base(self) -> Path:
        if self._base is not None:
            return self._base
        import huginn_bugcapture as bc
        return bc.reports_dir()

    def project_name(self) -> str:
        root = self._code._root
        if not root:
            return ""
        if (root / "project.godot").is_file():
            m = re.search(r'^config/name\s*=\s*"([^"]*)"', (root / "project.godot").read_text(encoding="utf-8", errors="replace"), re.M)
            return m.group(1) if m else root.name
        u = hb.uproject_of(root)
        return u.stem if u else root.name

    def _list(self) -> list:
        mine, out = self.project_name(), []
        try:
            folders = [f for f in self.base().iterdir() if f.is_dir() and (f / "report.json").is_file()]
        except OSError:
            return []
        for f in folders:
            try:
                r = json.loads((f / "report.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            proj = (r.get("project") or {}).get("name", "")
            out.append({"folder": str(f), "app": r.get("app", f.name), "when": int(r.get("when", 0)), "clip": bool(r.get("clip")), "note": r.get("note", ""),
                        "kind": r.get("kind", "bug"), "headline": r.get("headline", ""), "short": crash_short(r),
                        "project": proj, "mine": bool(mine) and (proj == mine or r.get("app", "") == mine),
                        "date": time.strftime("%a %d %b, %H:%M", time.localtime(int(r.get("when", 0))))})
        out.sort(key=lambda x: -x["when"])
        return out

    reports = Property("QVariantList", _list, notify=changed)

    @Slot()
    def refresh(self) -> None:
        self.changed.emit()

    @Slot(str, result="QVariantMap")
    def read(self, folder: str) -> dict:
        """One report, for its sheet: the clip, the picture, the note, the system, and the logs with each place that's
        in this project made a link (an error's lines first)."""
        f = Path(folder)
        try:
            r = json.loads((f / "report.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        root = self._code._root
        clip = f / r["clip"] if r.get("clip") else None
        logs, places = [], []
        for lf in ([f / "crash.txt"] if (f / "crash.txt").is_file() else []) + (sorted((f / "logs").glob("*")) if (f / "logs").is_dir() else []):
            try:
                text = lf.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            rows, last_bad = [], -99
            lines = text.split("\n")[-4000:]
            for n, line in enumerate(lines):
                kind = "bad" if BAD.search(line) else "warn" if WARN.search(line) else ""
                rel, ln = self._place(line, root)
                rows.append({"text": line[:400], "kind": kind, "rel": rel, "line0": ln})
                if kind:
                    last_bad = n
                if rel and n - last_bad <= 8:                  # an error's own line, its "at:", its backtrace
                    what = rows[last_bad]["text"].strip()
                    key = (rel, ln)
                    if key not in {(p["rel"], p["line0"]) for p in places}:
                        places.append({"rel": rel, "line0": ln, "where": f"{rel.rsplit('/', 1)[-1]}:{ln + 1}", "what": what[:200], "log": lf.name, "row": n})
            logs.append({"name": lf.name, "rows": rows})
        system = ""
        try:
            system = (f / "system.txt").read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
        return {"folder": str(f), "app": r.get("app", ""), "when": int(r.get("when", 0)), "date": time.strftime("%A %d %B %Y, %H:%M", time.localtime(int(r.get("when", 0)))),
                "clip": QUrl.fromLocalFile(str(clip)).toString() if clip and clip.is_file() else "",
                "picture": QUrl.fromLocalFile(str(f / r["picture"])).toString() if r.get("picture") and (f / r["picture"]).is_file() else "",
                "note": r.get("note", ""), "system": system, "frames": r.get("frames") or {}, "proton": r.get("proton") or {},
                "logs": logs, "places": places[:40], "zip": str(f.parent / (f.name + ".zip")) if (f.parent / (f.name + ".zip")).is_file() else "",
                "kind": r.get("kind", "bug"), "crash": self._crash_of(r, f, root)}

    def _crash_of(self, r: dict, f: Path, root) -> dict:
        """A crash report's crash, each place in its stack matched to this project ({} for a bug report)."""
        if r.get("kind") != "crash" or not isinstance(r.get("crash"), dict):
            return {}
        import huginn_crash as hc
        c = hc.match(r["crash"], root) if root else dict(r["crash"], at={}, headline=r.get("headline", ""))
        mine = [x for x in c.get("frames", []) if x.get("mine")]
        return dict(c, mineCount=len(mine), otherCount=len(c.get("frames", [])) - len(mine))

    def _place(self, line: str, root):
        """The first place in a log line that is a file of this project: (its place in the project, 0-based line)."""
        if not root:
            return "", 0
        for rx in LOG_PLACES:
            for m in rx.finditer(line):
                rel = res_to_rel(m.group("file"), root) if m.group("file").startswith(("res://", "/")) else m.group("file").lstrip("./")
                if rel and (root / rel).is_file():
                    return rel, max(0, int(m.group("line")) - 1)
                found = self._find(m.group("file"), root) if not m.group("file").startswith("res://") else ""
                if found:
                    return found, max(0, int(m.group("line")) - 1)
        return "", 0

    def _find(self, name: str, root) -> str:
        """A file a log names by another computer's path, or without its folder (Unreal's, .NET's): the one in the
        project that ends the same way."""
        tail = name.replace("\\", "/").lstrip("./")
        parts = [x for x in tail.split("/") if x]
        for k in range(len(parts)):                          # /home/someone/Godot/Game/Source/Rope.cs → Source/Rope.cs
            if (root / "/".join(parts[k:])).is_file():
                return "/".join(parts[k:])
        base = tail.rsplit("/", 1)[-1]
        files = getattr(self, "_files", None)
        if files is None or getattr(self, "_files_root", None) != root:
            self._files, self._files_root = self._code._all_files(), root
            files = self._files
        hits = [f for f in files if f == tail or f.endswith("/" + tail) or (f.rsplit("/", 1)[-1] == base and "/" not in tail)]
        return hits[0] if len(hits) == 1 else ""

    @Slot(str, str)
    def setNote(self, folder: str, note: str) -> None:
        """What you write about it (the same note as Valhalla's): kept in report.json and note.txt, and the .zip made again."""
        f = Path(folder)
        try:
            r = json.loads((f / "report.json").read_text(encoding="utf-8"))
            r["note"] = note
            (f / "report.json").write_text(json.dumps(r, indent=1), encoding="utf-8")
            (f / "note.txt").write_text(note + ("\n" if note else ""), encoding="utf-8")
            import huginn_bugcapture as bc
            bc.zip_folder(f)
        except (OSError, ValueError):
            return
        self.changed.emit()

    @Slot(str, result=str)
    def issueText(self, folder: str) -> str:
        """The report as text for an issue tracker (Markdown): what happened, where in the code, the computer; the clip
        and logs are in the .zip beside it."""
        r = self.read(folder)
        if not r:
            return ""
        out = [f"## {r['app']}: bug captured {r['date']}", ""]
        if r["note"]:
            out += [r["note"].strip(), ""]
        if r["places"]:
            out += ["**Where in the code** (from the game's logs):", ""]
            out += [f"- `{p['rel']}:{p['line0'] + 1}`: {p['what']}" for p in r["places"][:12]] + [""]
        fr = r["frames"]
        if fr:
            out += [f"**Frames** over the last half minute: {fr.get('fps', '?')} fps on average, the slowest 1% at {fr.get('low1', '?')} fps, "
                    f"worst frame {fr.get('worstMs', fr.get('worst', '?'))} ms.", ""]
        sysl = [ln for ln in r["system"].splitlines() if ln.strip()][:14]
        if sysl:
            out += ["**System**", "", "```", *sysl, "```", ""]
        out.append("The clip, the screenshot, the full logs and the frame times are in the attached .zip.")
        return "\n".join(out)

    @Slot(str)
    def copyIssue(self, folder: str) -> None:
        from PySide6.QtGui import QGuiApplication
        text = self.issueText(folder)
        if text and QGuiApplication.instance() is not None:
            QGuiApplication.clipboard().setText(text)

    @Slot(str)
    def showInFiles(self, folder: str) -> None:
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))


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


# ------------------------------------------------------------------------------------------- Godot's scenes in Forge
class SceneSide(QObject):
    """Backend.scenes: a scene's changes in words, a scene's merge settled object by object, and res:// paths that
    point at nothing (Problems)."""
    changed = Signal()

    def __init__(self, code, parent=None):
        super().__init__(parent)
        self._code, self._broken, self._looking = code, [], False

    def _godot(self) -> bool:
        root = self._code._root
        return bool(root) and (root / "project.godot").is_file()

    def _git(self, *args) -> str:
        import huginn_code
        try:
            r = huginn_code.git(self._code._root, *args, timeout=15)
        except (OSError, Exception):                         # noqa: BLE001
            return None
        return r.stdout if r.returncode == 0 else None

    @Slot(str, result=bool)
    def isScene(self, rel: str) -> bool:
        return rel.lower().endswith(gs.SCENE_SUFFIXES)

    @Slot(str, bool, result="QVariantList")
    def changes(self, rel: str, staged: bool) -> list:
        """A scene's changes in words: staged (the last commit → what's staged) or not (what's staged → the file)."""
        if not self._code._root or not self.isScene(rel):
            return []
        if staged:
            old, new = self._git("show", f"HEAD:{rel}") or "", self._git("show", f":{rel}") or ""
        else:
            old = self._git("show", f":{rel}")
            old = old if old is not None else (self._git("show", f"HEAD:{rel}") or "")
            try:
                new = (self._code._root / rel).read_text(encoding="utf-8", errors="replace")
            except OSError:
                new = ""
        return gs.diff(old, new)

    @Slot(str, result="QVariantList")
    def commitChanges(self, sha: str) -> list:
        """The scenes a commit changed, each with its changes in words."""
        if not self._code._root:
            return []
        files = (self._git("diff-tree", "--no-commit-id", "--name-only", "-r", "--root", sha) or "").split()
        out = []
        for rel in files:
            if self.isScene(rel):
                rows = gs.diff(self._git("show", f"{sha}^:{rel}") or "", self._git("show", f"{sha}:{rel}") or "")
                out.append({"kind": "file", "where": rel, "text": rel})
                out += rows
        return out

    @Slot(str, result="QVariantMap")
    def conflict(self, rel: str) -> dict:
        """A scene in a merge conflict: what came in by itself, and what clashes (each to choose)."""
        if not self._code._root:
            return {}
        base, ours, theirs = gs.merge_sides(self._code._root, rel, lambda root, *a, **k: __import__("huginn_code").git(root, *a, **k))
        if ours is None or theirs is None:
            return {"rel": rel, "why": "Git doesn't have both sides of this file (is it still in conflict?)."}
        got = gs.merge3(base, ours, theirs)
        return {"rel": rel, "conflicts": got["conflicts"], "auto": got["auto"], "why": ""}

    @Slot(str, "QVariantMap", result=str)
    def settle(self, rel: str, choices) -> str:
        """Write the merged scene (with these choices) into the file: open, it changes in its tab."""
        choices = choices.toVariant() if hasattr(choices, "toVariant") else dict(choices or {})
        base, ours, theirs = gs.merge_sides(self._code._root, rel, lambda root, *a, **k: __import__("huginn_code").git(root, *a, **k))
        if ours is None or theirs is None:
            return "Git doesn't have both sides of this file any more."
        got = gs.merge3(base, ours, theirs, choices)
        path = str(self._code._root / rel)
        doc = next((d for d in self._code._docs if d.path == path), None)
        if doc is not None:
            self._code.apply_edits({path: [{"range": {"start": {"line": 0, "character": 0}, "end": {"line": len(doc.text.split("\n")), "character": 0}}, "newText": got["text"]}]})
            if doc not in self._code._docs or doc.text != got["text"]:
                return "The merged scene couldn't be put in its tab, so nothing was settled."
            if self._code.save(self._code._docs.index(doc), True) != "":
                return "The merged scene is in its tab but couldn't be saved: save it, then mark it resolved."
        else:
            try:
                import huginn_store
                huginn_store.write_text(Path(path), got["text"], mode=None, preserve_mode=True)  # (git still has all three sides until it's marked resolved)
            except OSError as e:
                return f"Couldn't write it: {e.strerror or e}"
        self._code.refreshGit()
        n = len(got["conflicts"])
        return f"Settled: {got['auto']} change{'s' if got['auto'] != 1 else ''} came in from both sides" + (f", {n} chosen" if n else "") + ". Mark it resolved (✓) to finish the merge."

    # ---- paths that point at nothing
    broken = Property("QVariantList", lambda self: self._broken, notify=changed)

    @Slot()
    def look(self) -> None:
        if self._looking or not self._godot():
            if not self._godot() and self._broken:
                self._broken = []
                self.changed.emit()
            return
        self._looking = True
        root = self._code._root
        texts = {d.path: d.text for d in self._code._docs}

        def work():
            try:
                found = gs.broken(root, texts)
            except Exception:                                # noqa: BLE001
                found = []
            rows = [dict(f, rel=Path(f["path"]).relative_to(root).as_posix()) for f in found]

            def land():
                self._broken, self._looking = rows, False
                self.changed.emit()
            self._code._back.emit(land)
        import threading
        threading.Thread(target=work, daemon=True).start()

    # ---- for Find All References, Rename and moving files
    def script_res(self, path: str) -> str:
        root = self._code._root
        if not self._godot() or not path.endswith(".gd"):
            return ""
        try:
            return gs.res_of(root, Path(path))
        except ValueError:
            return ""

    def refs(self, path: str, name: str) -> list:
        res = self.script_res(path)
        if not res:
            return []
        return gs.scene_refs(self._code._root, res, name, {d.path: d.text for d in self._code._docs})

    def rename_in_scenes(self, path: str, old: str, new: str) -> int:
        res = self.script_res(path)
        if not res:
            return 0
        edits = gs.rename_edits(self._code._root, res, old, new, {d.path: d.text for d in self._code._docs})
        return self._code.apply_edits(edits) if edits else 0

    def relocated(self, src: Path, dst: Path) -> tuple:
        """A file or folder moved inside a Godot project: what Godot keeps beside it moves too, and every res:// that
        named it names it again. (paths updated, files they were in)."""
        root = self._code._root
        if not self._godot():
            return 0, 0
        try:
            old_res, new_res = gs.res_of(root, src), gs.res_of(root, dst)
        except ValueError:
            return 0, 0
        edits = gs.path_edits(root, old_res, new_res, dst.is_dir(), {d.path: d.text for d in self._code._docs})
        n = sum(len(v) for v in edits.values())
        files = self._code.apply_edits(edits) if edits else 0
        self.look()
        return n, files
