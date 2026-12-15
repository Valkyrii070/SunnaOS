"""Forge: run command selection."""
import json
import os
import re
import shlex
from pathlib import Path
from forge_core import build as hb

# {f} is the file and {out} a program built from it, both quoted for the shell when filled in (a file may be called
# anything, $(…) and quotes included); what's built goes in a folder only you can read, never a shared /tmp name.
RUNNERS = {"Python": "python3 {f}", "Shell": "bash {f}", "JavaScript": "node {f}", "TypeScript": "{tsx} {f}", "Go": "go run {f}",
           "C": "cc {f} -o {out} && {out}", "C++": "c++ {f} -o {out} && {out}", "Lua": "lua {f}", "GLSL": "glslangValidator {f}", "Rust": "rustc {f} -o {out} && {out}"}
BUILT = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "huginn" / "forge-run"


def built_program(doc_path: str) -> str:
    """Where Run puts what it builds from a file: a folder of your own (0700), one program per file name."""
    try:
        BUILT.mkdir(parents=True, exist_ok=True)
        os.chmod(BUILT, 0o700)
    except OSError:
        pass
    stem = re.sub(r"[^A-Za-z0-9_.-]", "_", Path(doc_path).stem)[:60] or "program"
    return str(BUILT / stem)


def run_command(root: Path, doc_path: str, lang: str, *, tsx: str = "tsx") -> str:
    """What Run does: the project's own way if it has one, otherwise run the file in front."""
    if root:
        try:
            own = (root / ".huginn-run").read_text(encoding="utf-8", errors="replace").strip() if (root / ".huginn-run").is_file() else ""
        except OSError:
            own = ""
        if own:
            return own
        if (root / "project.godot").is_file() and hb.godot_command(root):
            return f"{hb.godot_command(root)} --path ."
        if hb.uproject_of(root) and hb.unreal_root(hb.uproject_of(root)):
            return f"{shlex.quote(hb.unreal_root(hb.uproject_of(root)) + '/Engine/Binaries/Linux/UnrealEditor')} {shlex.quote(str(hb.uproject_of(root)))}"
        if (root / "Cargo.toml").is_file():
            return "cargo run"
        if (root / "go.mod").is_file():
            return "go run ."
        pkg = root / "package.json"
        if pkg.is_file():
            try:
                scripts = json.loads(pkg.read_text(encoding="utf-8")).get("scripts", {})
            except (OSError, ValueError):
                scripts = {}
            for name in ("dev", "start"):
                if name in scripts:
                    return f"npm run {name}"
        if (root / "CMakeLists.txt").is_file():
            return "cmake -S . -B build && cmake --build build"
        if (root / "Makefile").is_file() or (root / "makefile").is_file():
            return "make"
        if (root / "manage.py").is_file():
            return "python3 manage.py runserver"
    if doc_path and lang in RUNNERS:
        out = built_program(doc_path) if "{out}" in RUNNERS[lang] else ""
        return RUNNERS[lang].format(f=shlex.quote(doc_path), out=shlex.quote(out), tsx=shlex.quote(tsx))
    return ""
