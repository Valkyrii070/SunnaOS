"""Forge: run command selection."""
import json
import shlex
from pathlib import Path
from forge_core import build as hb

from .code_languages import RUNNERS, built_program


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
