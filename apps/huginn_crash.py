#!/usr/bin/env python3
"""Crash reports that lead to the code: a game's crash read from what it printed (or its log, or its core dump), each
place in its stack matched to a file of the project, and the report kept beside the bug reports
(Documents › Bug Reports) so Forge can open it at the line that crashed.

What's read (read(text)):
    Godot 4      its crash handler: the signal, the engine's version, the C++ backtrace, and the GDScript
                 backtrace (the script functions that were running, with res:// file and line); the error that
                 came just before (OS.crash's message, a failed check)
    .NET         an unhandled exception and its "at Class.Method() in /path/File.cs:line N" lines (a C# game, or
                 Godot's C#)
    Unreal       "Unhandled Exception: SIGSEGV…" / "Assertion failed: …" and its [Callstack] lines
    gdb          a backtrace (#0 func (args) at file.cpp:12): what core_stack() gets from a core dump
    Sanitizers   AddressSanitizer / UndefinedBehaviorSanitizer reports
    Rust         a panic, and its backtrace when RUST_BACKTRACE is set
    Python       a traceback
    Wine/Proton  an unhandled exception and winedbg's backtrace (file @ line when the .pdb is there)

A native game (C, C++, Rust…) built with debug information gets its own file and line from the core dump: core_stack()
asks gdb for the backtrace (from systemd-coredump through coredumpctl, or a core file). The other frames (the engine,
the system's libraries) are kept but shown dimmed.

    huginn_crash.py read FILE [--root ROOT]                     the crash in a log, as JSON
    huginn_crash.py capture --app NAME [--log FILE] [--pid N] [--exe PATH] [--core FILE] [--root ROOT] [--signal N]
                                                                a crash report folder; prints {"folder", "headline", "at"}
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

SIGNAL_NAMES = {"SIGILL": 4, "SIGTRAP": 5, "SIGABRT": 6, "SIGBUS": 7, "SIGFPE": 8, "SIGKILL": 9, "SIGSEGV": 11, "SIGPIPE": 13, "SIGTERM": 15, "SIGSYS": 31}
SIGNAL_WORDS = {4: "an illegal instruction", 5: "a breakpoint trap", 6: "an abort", 7: "a bus error", 8: "a floating-point error", 9: "being killed",
                11: "a segmentation fault", 13: "a broken pipe", 15: "being told to stop", 31: "a bad system call"}
SKIP = {".git", ".godot", ".import", "node_modules", "Intermediate", "Binaries", "DerivedDataCache", "Saved", "build", "builds", "target", ".venv", "obj", "bin"}
SOURCE = (".gd", ".cs", ".cpp", ".cc", ".cxx", ".c", ".h", ".hpp", ".hh", ".rs", ".py", ".go", ".zig", ".tscn", ".gdshader", ".lua", ".swift")

_GODOT_SIG = re.compile(r"handle_crash: Program crashed with signal (\d+)")
_GODOT_ENGINE = re.compile(r"^Engine version: (.+)$", re.M)
_GODOT_NATIVE = re.compile(r"^\[(\d+)\]\s+(?P<rest>.+)$")
_GODOT_SCRIPT = re.compile(r"^\s*\[(\d+)\]\s+(?P<func>\S+)\s+\((?P<file>res://[^:()]+|[^:()]+\.(?:gd|cs)):(?P<line>\d+)\)\s*$")
_GODOT_ERR = re.compile(r"^(?:SCRIPT ERROR|ERROR|USER ERROR|USER SCRIPT ERROR):\s*(?P<msg>.+)$")
_CS_AT = re.compile(r"^\s+at (?P<func>.+?)(?: in (?P<file>.+?):line (?P<line>\d+))?\s*$")
_CS_HEAD = re.compile(r"^(?:Unhandled [Ee]xception\.?\s*|ERROR:\s*|E \d+:\S+\s+)?(?P<type>(?:[A-Z]\w*\.)+\w*Exception):\s*(?P<msg>.*)$")
_UE_STACK = re.compile(r"\[Callstack\]\s+0x[0-9a-fA-F]+\s+(?P<module>[^!\s]+)!(?P<func>.+?)(?:\s+\[(?P<file>[^\]]+?):(?P<line>\d+)\])?\s*$")
_UE_WHY = re.compile(r"(?:Unhandled Exception: (?P<exc>.+)|Assertion failed: (?P<assert>.+)|Fatal error: (?P<fatal>.+))$")
_GDB = re.compile(r"^#(\d+)\s+(?:0x[0-9a-fA-F]+ in )?(?P<func>[^\s(][^(]*?)\s*\((?P<args>.*?)\)(?:\s+at\s+(?P<file>\S+):(?P<line>\d+)|\s+from\s+(?P<module>\S+))?\s*$")
_GDB_SIG = re.compile(r"(?:Program terminated|received) (?:with )?signal (?P<name>SIG[A-Z]+), (?P<words>[^.\n]+)")
_SAN_HEAD = re.compile(r"==\d+==ERROR: (?P<tool>AddressSanitizer|LeakSanitizer|ThreadSanitizer|MemorySanitizer): (?P<msg>.+)$|"
                       r"(?P<file>\S+?):(?P<line>\d+):\d+: runtime error: (?P<ub>.+)$")
_SAN_FRAME = re.compile(r"^\s*#(\d+) 0x[0-9a-fA-F]+ in (?P<func>.+?) (?P<file>/[^:\s]+|[A-Za-z]:[^:\s]+):(?P<line>\d+)(?::\d+)?\s*$")
_RUST_PANIC = re.compile(r"thread '(?P<thread>[^']*)' panicked at (?:'(?P<old>.*)', )?(?P<file>[^\s:]+):(?P<line>\d+):\d+:?\s*$")
_RUST_FN = re.compile(r"^\s+\d+:\s+(?:0x[0-9a-f]+ - )?(?P<func>\S+)\s*$")
_RUST_AT = re.compile(r"^\s+at (?P<file>\S+?):(?P<line>\d+)(?::\d+)?\s*$")
_PY_FILE = re.compile(r'^\s*File "(?P<file>[^"]+)", line (?P<line>\d+), in (?P<func>.+)$')
_WINE_HEAD = re.compile(r"Unhandled exception: (?P<msg>.+?)(?: in (?:32|64)-bit code.*)?\.?$")
_WINE_FRAME = re.compile(r"^\s*=?>?\s*\d+\s+0x[0-9a-fA-F]+\s+(?:in\s+)?(?P<module>\S+)\s+\((?:\+0x[0-9a-fA-F]+)?\)(?:\s+(?P<func>[^\[(]+?))?\s*"
                         r"(?:\[(?P<file>.+?) @ (?P<line>\d+)\])?\s*(?:\(0x[0-9a-fA-F]+\))?\s*$")


def _frame(func: str = "", file: str = "", line: int = 0, module: str = "", native: bool = False) -> dict:
    return {"func": (func or "").strip(), "file": (file or "").strip(), "line": int(line or 0), "module": module or "", "native": bool(native)}


def _crash(kind: str, frames: list, message: str = "", sig: int = 0, engine: str = "", **more) -> dict:
    return {"kind": kind, "message": message.strip()[:600], "signal": sig, "signalWords": SIGNAL_WORDS.get(sig, f"signal {sig}" if sig else ""),
            "engine": engine, "frames": frames[:80], **more}


# ------------------------------------------------------------------------------------------- reading a crash
def read_godot(lines: list) -> dict | None:
    at = next((i for i in range(len(lines) - 1, -1, -1) if _GODOT_SIG.search(lines[i])), None)     # the last crash in the log
    if at is None:
        return None
    script_at = next((i for i in range(at + 1, len(lines)) if lines[i].strip().startswith("GDScript backtrace")), None)
    sig = int(_GODOT_SIG.search(lines[at]).group(1))
    engine = next((m.group(1) for ln in lines[at:at + 4] if (m := _GODOT_ENGINE.match(ln))), "")
    message = ""
    for ln in reversed(lines[max(0, at - 40):at]):          # the error just before (OS.crash's words, a failed check)
        m = _GODOT_ERR.match(ln.strip())
        if m:
            message = m.group("msg")
            break
    native = []
    end = next((i for i in range(at, len(lines)) if "END OF C++ BACKTRACE" in lines[i] or "END OF BACKTRACE" in lines[i]
                or lines[i].strip().startswith("GDScript backtrace")), len(lines))       # (a missing end marker: the script part ends it)
    for ln in lines[at + 1:end]:
        m = _GODOT_NATIVE.match(ln.strip())
        if not m:
            continue
        rest = m.group("rest")
        fl = re.search(r"^(?P<func>.+?) \((?:at )?(?P<file>[^()]+?):(?P<line>\d+)\)$", rest)
        if fl and not fl.group("file").startswith("??"):
            native.append(_frame(fl.group("func"), fl.group("file"), int(fl.group("line")), native=True))
        else:
            mod = re.search(r"\((?P<mod>[^+()]+)\+[0-9a-fA-Fx]+\)", rest)
            native.append(_frame(rest.split(" - ")[-1].split("(")[0].rsplit("/", 1)[-1] or rest, module=mod.group("mod") if mod else "", native=True))
    script = []
    lines_after = lines[script_at + 1:] if script_at is not None else []
    if not lines_after:                                      # (the backtrace printed with the error instead)
        start = next((i for i in range(at - 1, max(-1, at - 40), -1) if "GDScript backtrace" in lines[i]), None)
        lines_after = lines[start + 1:at] if start is not None else []
    for ln in lines_after:
        m = _GODOT_SCRIPT.match(ln)
        if m:
            script.append(_frame(m.group("func"), m.group("file"), int(m.group("line"))))
        elif "END OF GDSCRIPT BACKTRACE" in ln or (script and not ln.strip()):
            break
    cs = read_dotnet(lines[max(0, at - 60):at]) or {}
    return _crash("godot", script + cs.get("frames", []) + native, message or cs.get("message", ""), sig, engine)


def read_dotnet(lines: list) -> dict | None:
    head = None
    for i, ln in enumerate(lines):
        m = _CS_HEAD.match(ln.strip())
        if m and i + 1 < len(lines) and _CS_AT.match(lines[i + 1]):
            head = (i, m)
    if head is None:
        return None
    i, m = head
    frames = []
    for ln in lines[i + 1:]:
        a = _CS_AT.match(ln)
        if not a:
            if ln.strip().startswith("--- End of"):
                continue
            break
        frames.append(_frame(a.group("func"), a.group("file") or "", int(a.group("line") or 0), native=not a.group("file")))
    return _crash("dotnet", frames, f"{m.group('type')}: {m.group('msg')}")


def read_unreal(lines: list) -> dict | None:
    frames, why = [], ""
    for ln in lines:
        m = _UE_STACK.search(ln)
        if m:
            frames.append(_frame(m.group("func"), m.group("file") or "", int(m.group("line") or 0), m.group("module"), native=not m.group("file")))
            continue
        w = _UE_WHY.search(ln)
        if w and not why:
            why = (w.group("exc") or w.group("assert") or w.group("fatal") or "").strip()
    if not frames:
        return None
    sig = next((n for name, n in SIGNAL_NAMES.items() if name in why), 0)
    return _crash("unreal", frames, why, sig)


def read_gdb(lines: list) -> dict | None:
    frames, sig, words, seen = [], 0, "", set()
    for ln in lines:
        s = _GDB_SIG.search(ln)
        if s and not sig:
            sig, words = SIGNAL_NAMES.get(s.group("name"), 0), s.group("words")
        m = _GDB.match(ln.strip())
        if m:
            n = int(ln.strip()[1:].split()[0])
            if n in seen and frames:                        # (the next thread's backtrace: the crashing thread is first)
                break
            seen.add(n)
            frames.append(_frame(m.group("func"), m.group("file") or "", int(m.group("line") or 0), m.group("module") or "", native=not m.group("file")))
    if not frames:
        return None
    return _crash("native", frames, "" if sig in SIGNAL_WORDS else words, sig)


def read_sanitizer(lines: list) -> dict | None:
    head = next(((i, m) for i, ln in enumerate(lines) if (m := _SAN_HEAD.search(ln))), None)
    if head is None:
        return None
    i, m = head
    if m.group("ub"):
        return _crash("sanitizer", [_frame("", m.group("file"), int(m.group("line")))], "runtime error: " + m.group("ub"))
    frames = []
    for ln in lines[i + 1:i + 120]:
        f = _SAN_FRAME.match(ln)
        if f:
            frames.append(_frame(f.group("func"), f.group("file"), int(f.group("line"))))
        elif frames and not ln.strip():
            break
    return _crash("sanitizer", frames, f"{m.group('tool')}: {m.group('msg')}", 0)


def read_rust(lines: list) -> dict | None:
    head = next(((i, m) for i, ln in enumerate(lines) if (m := _RUST_PANIC.search(ln))), None)
    if head is None:
        return None
    i, m = head
    msg = m.group("old") or (lines[i + 1].strip() if i + 1 < len(lines) else "")
    frames = [_frame("", m.group("file"), int(m.group("line")))]
    fn = None
    for ln in lines[i + 1:i + 200]:
        f = _RUST_FN.match(ln)
        if f:
            fn = f.group("func")
            continue
        a = _RUST_AT.match(ln)
        if a and fn and not fn.startswith(("std::", "core::", "rust_begin_unwind", "__rust")):
            here = _frame(fn, a.group("file"), int(a.group("line")))
            if not frames[0]["func"] and here["line"] == frames[0]["line"] and here["file"].lstrip("./") == frames[0]["file"].lstrip("./"):
                frames[0]["func"] = fn                     # (the panic's own place, named)
            else:
                frames.append(here)
    return _crash("rust", frames, f"panicked: {msg}")


def read_python(lines: list) -> dict | None:
    start = max((i for i, ln in enumerate(lines) if ln.startswith("Traceback (most recent call last)")), default=None)
    if start is None:
        return None
    frames, last = [], ""
    for ln in lines[start + 1:]:
        m = _PY_FILE.match(ln)
        if m:
            frames.insert(0, _frame(m.group("func"), m.group("file"), int(m.group("line"))))
        elif ln and not ln.startswith(" "):
            last = ln.strip()
            break
    return _crash("python", frames, last) if frames else None


def read_wine(lines: list) -> dict | None:
    head = next(((i, m) for i, ln in enumerate(lines) if (m := _WINE_HEAD.search(ln))), None)
    if head is None:
        return None
    i, m = head
    frames = []
    for ln in lines[i + 1:i + 200]:
        f = _WINE_FRAME.match(ln)
        if f and ("0x" in ln):
            frames.append(_frame(re.sub(r"\+0x[0-9a-fA-F]+$", "", (f.group("func") or "").strip()) or f.group("module"), (f.group("file") or "").replace("\\", "/"), int(f.group("line") or 0),
                                 f.group("module"), native=not f.group("file")))
    msg = m.group("msg")
    return _crash("wine", frames, msg, 11 if "page fault" in msg else 0)


def read(text: str) -> dict | None:
    """The crash in what a program printed (or its log), or None: {kind, message, signal, signalWords, engine, frames:
    [{func, file, line, module, native}]} with the innermost frame first."""
    if not text:
        return None
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")[-6000:]
    for reader in (read_godot, read_unreal, read_sanitizer, read_rust, read_gdb, read_dotnet, read_wine, read_python):
        try:
            c = reader(lines)
        except (ValueError, IndexError, AttributeError):
            c = None
        if c is not None:
            return c
    return None


# ------------------------------------------------------------------------------------------- the project's own places
def project_files(root: Path, limit: int = 20000) -> list:
    out = []
    for here, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP and not d.startswith(".")]
        rel_here = os.path.relpath(here, root)
        for f in files:
            if f.endswith(SOURCE):
                out.append(f if rel_here == "." else f"{rel_here}/{f}".replace(os.sep, "/"))
                if len(out) >= limit:
                    return out
    return out


def place_of(file: str, root: Path, files: list = None) -> str:
    """A frame's file as a file of the project (relative), or "": res:// paths, paths inside it, and another computer's
    path (a build machine's, Windows') that ends the same way as one of the project's."""
    if not file or not root:
        return ""
    root = Path(root)
    if file.startswith("res://"):
        rel = file[6:]
        return rel if (root / rel).is_file() else ""
    norm = file.replace("\\", "/")
    if norm.startswith("/"):
        try:
            rel = Path(norm).resolve().relative_to(root.resolve()).as_posix()
            return rel if (root / rel).is_file() else ""
        except (ValueError, OSError):
            pass
        try:                                                  # a file that is there, outside the project (a library's own source): not yours
            if Path(norm).is_file():
                return ""
        except OSError:
            pass
    parts = [p for p in norm.split("/") if p and p not in (".", "..") and not p.endswith(":")]
    for k in range(len(parts)):
        cand = "/".join(parts[k:])
        if (root / cand).is_file():
            return cand
    if files is not None and parts:
        tail = "/".join(parts[-2:]) if len(parts) > 1 else parts[-1]
        hits = [f for f in files if f == tail or f.endswith("/" + tail)]
        if len(hits) == 1:
            return hits[0]
        if not hits and len(parts) > 1:
            hits = [f for f in files if f.rsplit("/", 1)[-1] == parts[-1]]
            if len(hits) == 1:
                return hits[0]
    return ""


def match(crash: dict, root) -> dict:
    """The crash with each frame's place in the project (rel, line0, mine) and `at`: the first frame in the project's
    own code (where to open the editor)."""
    if not crash:
        return {}
    files = project_files(Path(root)) if root else None
    frames = []
    for f in crash.get("frames", []):
        rel = place_of(f.get("file", ""), Path(root), files) if root else ""
        frames.append(dict(f, rel=rel, line0=max(0, int(f.get("line") or 0) - 1), mine=bool(rel),
                           where=f"{rel.rsplit('/', 1)[-1]}:{f.get('line')}" if rel else (f"{f['file'].rsplit('/', 1)[-1]}:{f['line']}" if f.get("file") and f.get("line") else f.get("module", ""))))
    at = next((f for f in frames if f["mine"]), None)
    out = dict(crash, frames=frames, at={"rel": at["rel"], "line0": at["line0"], "func": at["func"], "where": at["where"]} if at else {})
    out["headline"] = headline(out)
    return out


def headline(crash: dict) -> str:
    """In a line: what happened and where. "Crashed (an abort: “…”) in hit, enemy.gd line 6"."""
    if not crash:
        return ""
    why = crash.get("signalWords") or ""
    msg = crash.get("message", "")
    first = msg.split("\n")[0][:140]
    if crash.get("kind") in ("dotnet", "python", "rust", "sanitizer") or (msg and not why):
        what = first
    elif msg and crash.get("kind") in ("godot", "unreal", "wine"):
        what = f"“{first}”, {why}"
    else:
        what = why
    at = crash.get("at") or next(({"func": f["func"], "where": f"{f['file'].rsplit('/', 1)[-1]}:{f['line']}"} for f in crash.get("frames", [])
                                  if f.get("file") and f.get("line") and not f.get("native")), None)
    where = ""
    if at:
        file, _, line = at["where"].rpartition(":")
        func = (at.get("func") or "").split("(")[0].split("::")[-1].split(".")[-1]
        where = f" in {func}, {file} line {line}" if func else f" at {file} line {line}"
    return f"Crashed ({what}){where}" if what else f"Crashed{where}"


# ------------------------------------------------------------------------------------------- native: the core dump
def core_stack(exe: str, core: str = "", pid: int = 0, timeout: int = 90) -> str:
    """gdb's backtrace of a crash: of a core file, or (pid) of the one systemd-coredump kept (coredumpctl). ""
    when neither gdb nor the core is there."""
    gdb = shutil.which("gdb")
    if not gdb:
        return ""
    tmp = None
    try:
        if not core and pid and shutil.which("coredumpctl"):
            # a folder only you can read, named by chance (the core holds the program's memory: passwords included)
            tmp = Path(tempfile.mkdtemp(prefix="huginn-core-", dir=os.environ.get("XDG_RUNTIME_DIR") or None))
            dump = tmp / "core"
            r = subprocess.run(["coredumpctl", "dump", str(pid), "--no-pager", "-o", str(dump)], capture_output=True, timeout=timeout)
            core = str(dump) if r.returncode == 0 and dump.is_file() else ""
        if not core or not Path(core).is_file():
            return ""
        # the functions and lines, not the values passed to them (a password in an argument stays out of the report)
        args = [gdb, "-batch", "-nx", "-q", "-ex", "set debuginfod enabled off", "-ex", "set pagination off",
                "-ex", "set print frame-arguments none", "-ex", "bt 60"] + ([exe] if exe else []) + [core]
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return r.stdout + "\n" + r.stderr
    except (OSError, subprocess.SubprocessError):
        return ""
    finally:
        if tmp is not None:
            shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------------------------------- the report
def godot_log(name: str, home: Path = None) -> Path | None:
    """Where a Godot game called `name` writes its log (user://logs/godot.log)."""
    home = home or Path.home()
    base = Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share")
    for p in (base / "godot" / "app_userdata" / name / "logs" / "godot.log", base / name / "logs" / "godot.log"):
        if p.is_file():
            return p
    return None


def project_info(root) -> dict:
    if not root:
        return {}
    root = Path(root)
    if (root / "project.godot").is_file():
        m = re.search(r'^config/name\s*=\s*"([^"]*)"', (root / "project.godot").read_text(encoding="utf-8", errors="replace"), re.M)
        return {"engine": "godot", "name": m.group(1) if m else root.name}
    u = next(iter(root.glob("*.uproject")), None)
    return {"engine": "unreal" if u else "", "name": u.stem if u else root.name}


def _scrubbed(crash, scrub):
    """Every piece of text in the crash read, scrubbed one by one (so nothing escapes a JSON round trip, and a
    failure leaves nothing unscrubbed)."""
    if isinstance(crash, str):
        return scrub(crash)
    if isinstance(crash, dict):
        return {k: _scrubbed(v, scrub) for k, v in crash.items()}
    if isinstance(crash, (list, tuple)):
        return [_scrubbed(v, scrub) for v in crash]
    return crash



SECRET_WORDS = __import__("re").compile(r"(?i)\b(password|passwd|secret|token|api[_-]?key|authorization|bearer)\b(\s*[:=]\s*|\s+)\S+")


def plain_scrub(text: str) -> str:
    """When the full scrubber can't run: your home folder, user name and computer's name replaced at least, and
    anything written as password=…, token: …, Bearer … (it also runs after the full one)."""
    import getpass
    import socket
    out = text.replace(str(Path.home()), "~")
    for word in {getpass.getuser(), socket.gethostname()}:
        if word and len(word) >= 3:                       # (a two-letter name would turn up inside every other word)
            out = __import__("re").sub(rf"\b{__import__('re').escape(word)}\b", "[name]", out)
    return SECRET_WORDS.sub(lambda m: m.group(1) + m.group(2) + "[hidden]", out)

def capture(app: str, text: str = "", log: str = "", exe: str = "", core: str = "", pid: int = 0, root: str = "", sig: int = 0, base: Path = None,
            when: float = None) -> dict:
    """A crash report folder in Documents › Bug Reports: report.json (kind "crash", the crash read), crash.txt (what was
    read), logs/. {"folder", "headline", "at", "zip"} — or {} when nothing crashed that can be read."""
    import huginn_bugcapture as bc
    when = when or time.time()
    texts = [text] if text else []
    if log:
        try:
            texts.append(Path(log).read_text(encoding="utf-8", errors="replace")[-400000:])
        except OSError:
            pass
    crash = read("\n".join(texts)) if texts else None
    native = core_stack(exe, core, pid) if (exe or core or pid) else ""
    if native:
        got = read_gdb(native.split("\n"))
        if got is not None and (crash is None or (crash["kind"] in ("godot", "native") and not any(f.get("file") and not f["native"] for f in crash["frames"]))):
            if crash is not None and crash["kind"] == "godot":       # (Godot's own words, with gdb's frames for the native part)
                got = dict(got, kind="godot", message=crash["message"] or got["message"], signal=crash["signal"] or got["signal"],
                           signalWords=crash["signalWords"] or got["signalWords"], engine=crash["engine"])
            crash = got
        texts.append(native)
    if crash is None and sig:
        crash = _crash("native", [], "", sig)
    if crash is None:
        return {}
    if sig and not crash.get("signal"):
        crash.update(signal=sig, signalWords=SIGNAL_WORDS.get(sig, f"signal {sig}"))
    matched = match(crash, root) if root else dict(crash, headline=headline(crash), at={})
    folder = bc.folder_for(f"{app or 'Game'} crash", when, base)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "logs").mkdir(exist_ok=True)
    try:                                                  # (as a bug report: your name and addresses replaced, so it can be sent)
        import huginn_report as hr
        full = hr.Scrubber(hr.private_names())
        scrub = lambda s: plain_scrub(full(s))           # noqa: E731  (passwords and tokens in a game's log too)
    except Exception:                                     # noqa: BLE001
        scrub = plain_scrub                               # (it went out as it was: home, name, machine and all)
    (folder / "crash.txt").write_text(scrub("\n\n".join(t for t in texts if t)[-2000000:]), encoding="utf-8")
    if log and Path(log).is_file():
        (folder / "logs" / Path(log).name).write_text(scrub(texts[1] if text else texts[0]), encoding="utf-8")
    report = {"kind": "crash", "app": app or "Game", "when": int(when), "project": project_info(root), "crash": _scrubbed(crash, scrub),
              "headline": scrub(matched["headline"]), "note": "", "logs": sorted(p.name for p in (folder / "logs").iterdir())}
    (folder / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    z = bc.zip_folder(folder)
    return {"folder": str(folder), "headline": matched["headline"], "at": matched.get("at", {}), "zip": str(z)}


# ------------------------------------------------------------------------------------------- a crash seen by the system
COREDUMP_MESSAGE = "fc2e22bc6ee647b6b90729ab34a250b1"     # systemd-coredump's "Process … dumped core" in the journal


def recent_projects() -> list:
    state = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "huginn" / "code.json"
    try:
        recent = json.loads(state.read_text(encoding="utf-8")).get("recent", [])
    except (OSError, ValueError):
        return []
    return [r for r in recent if isinstance(r, str) and Path(r).is_dir()] if isinstance(recent, list) else []


def project_for(exe: str = "", cwd: str = "", cmdline: str = "", recent: list = None) -> str:
    """Which project a crashed program belongs to: Godot run with --path, a program inside one of Forge's recent
    projects (built there), or an exported Godot game whose .pck has a recent project's name. "" if none."""
    import shlex
    try:
        words = shlex.split(cmdline) if cmdline else []
    except ValueError:
        words = cmdline.split()
    if "--path" in words and words.index("--path") + 1 < len(words):
        there = Path(cwd or ".") / words[words.index("--path") + 1]
        if (there / "project.godot").is_file():
            return str(there.resolve())
    recent = recent_projects() if recent is None else recent
    for r in recent:
        for place in (exe, cwd):
            if place and (place == r or place.startswith(r.rstrip("/") + "/")):
                return r
    if exe:
        pck = Path(exe).with_suffix(".pck")
        if pck.is_file():
            import huginn_bugcapture as bc
            for r in recent:
                if bc.project_of(r, up=1)[2] in (Path(exe).stem, pck.stem):
                    return r
    return ""


def from_journal(entry: dict, me: int = None) -> dict | None:
    """A journal entry (journalctl -o json) of a crash of one of my programs: {pid, exe, cwd, cmdline, signal, comm,
    when}, or None (someone else's, or not a crash)."""
    if not isinstance(entry, dict) or entry.get("MESSAGE_ID") != COREDUMP_MESSAGE:
        return None
    me = os.getuid() if me is None else me
    try:
        if int(entry.get("COREDUMP_UID", -1)) != me:
            return None
        return {"pid": int(entry.get("COREDUMP_PID", 0)), "exe": str(entry.get("COREDUMP_EXE", "")), "cwd": str(entry.get("COREDUMP_CWD", "")),
                "cmdline": str(entry.get("COREDUMP_CMDLINE", "")), "signal": int(entry.get("COREDUMP_SIGNAL", 0)), "comm": str(entry.get("COREDUMP_COMM", "")),
                "when": int(entry.get("COREDUMP_TIMESTAMP", 0)) / 1e6 or time.time()}
    except (TypeError, ValueError):
        return None


def capture_journal(entry: dict, base: Path = None, recent: list = None) -> dict:
    """A crash report for a crash the system caught, when it's one of a project's (else {}): its own log (Godot's),
    gdb's backtrace of the core systemd-coredump kept, matched to the project."""
    c = from_journal(entry)
    if c is None:
        return {}
    root = project_for(c["exe"], c["cwd"], c["cmdline"], recent)
    if not root:
        return {}
    info = project_info(root)
    log = godot_log(info["name"]) if info.get("engine") == "godot" else None
    fresh = log if log and time.time() - log.stat().st_mtime < 300 else None
    got = capture(info.get("name") or c["comm"], "", str(fresh) if fresh else "", c["exe"], "", c["pid"], root, c["signal"], base, c["when"])
    return dict(got, root=root) if got else {}


def main(argv: list = None) -> int:
    p = argparse.ArgumentParser(prog="huginn_crash.py")
    sub = p.add_subparsers(dest="what", required=True)
    r = sub.add_parser("read")
    r.add_argument("file")
    r.add_argument("--root", default="")
    c = sub.add_parser("capture")
    c.add_argument("--app", default="")
    c.add_argument("--log", default="")
    c.add_argument("--text", default="")
    c.add_argument("--exe", default="")
    c.add_argument("--core", default="")
    c.add_argument("--pid", type=int, default=0)
    c.add_argument("--signal", type=int, default=0)
    c.add_argument("--root", default="")
    c.add_argument("--journal", default="", help="a journal entry (JSON), or - to read it")
    a = p.parse_args(argv)
    if a.what == "read":
        try:
            text = Path(a.file).read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            print(f"ERROR: {e.strerror or e}")
            return 2
        crash = read(text)
        print(json.dumps(match(crash, a.root) if crash and a.root else crash, indent=1))
        return 0 if crash else 1
    if a.journal:
        try:
            entry = json.loads(sys.stdin.read() if a.journal == "-" else a.journal)
        except ValueError:
            entry = {}
        got = capture_journal(entry)
        print(json.dumps(got) if got else "ERROR: not a crash of a project's")
        return 0 if got else 1
    text = Path(a.text).read_text(encoding="utf-8", errors="replace") if a.text and Path(a.text).is_file() else ""
    got = capture(a.app, text, a.log, a.exe, a.core, a.pid, a.root, a.signal)
    print(json.dumps(got) if got else "ERROR: nothing that crashed could be read")
    return 0 if got else 1


if __name__ == "__main__":
    sys.exit(main())
