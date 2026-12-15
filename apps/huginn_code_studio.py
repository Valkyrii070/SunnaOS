"""Forge's studio setup (Backend.studio): what a game studio needs on day one, as one checklist on Forge's start page,
shown the first time Forge opens without a project and kept until it's done or skipped (then in Ctrl+Shift+P, and
Build › Studio Setup for a game project).

    1 Engine        Godot (Godot Manager's, one on the PATH, Flathub's) and/or Unreal Engine, found or added
    2 Git           your name and e-mail for commits, and Git LFS for the art and sound
    3 The project   cloned from the studio's Git server, a new Godot project (made Steam Deck-sized), or a folder
    4 Steam Deck    paired (huginn_remote_deck.py), optional
    5 Frame budget  the main scene at 60 fps in budgets.toml (huginn_budgets.py), optional, once there's a project

Each step can be skipped on its own (Skip on its row; Set Up brings it back), or the whole setup at once (Skip
Setup). When every step is done or skipped it says so, with Run the Game, Run on the Steam Deck and Run the Tests
once there's a project.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from forge_core import clone as git_clone
from forge_core import build as hb

URL = re.compile(r"^(?:https?://[^\s/]+/\S+|ssh://\S+|git://\S+|file:///\S+|[\w.-]+@[\w.-]+:\S+)$")
AUTH = git_clone.AUTH
LFS_TYPES = ("png", "jpg", "jpeg", "psd", "kra", "exr", "hdr", "tga", "webp", "wav", "ogg", "mp3", "flac", "glb", "gltf.bin", "fbx", "blend", "obj",
             "ttf", "otf", "mp4", "webm", "ogv")
STEPS = ("engine", "git", "project", "deck", "budget")


def git_config(key: str) -> str:
    try:
        r = subprocess.run(["git", "config", "--global", "--get", key], capture_output=True, text=True, timeout=10)
        return r.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def godot_found(root: Path = None) -> dict:
    """The Godot Forge would use: {cmd, version ("4.7.2"), where ("Godot Manager" | "this computer" | "Flathub")}."""
    cmd = hb.godot_command(root)
    if not cmd:
        return {}
    where = "Flathub" if cmd.startswith("flatpak ") else "this computer"
    version = ""
    try:
        from forge_core import godot as huginn_godot
        have = huginn_godot.installed()
        mine = next((v for v in have if v["bin"] in cmd), None)
        if mine:
            where, version = "Godot Manager", mine["name"].split()[0] if mine["name"][:1].isdigit() else mine["tag"].split("-")[0]
    except Exception:                                     # noqa: BLE001  (Godot Manager's files unreadable: ask Godot itself)
        pass
    if not version:
        try:
            import shlex
            r = subprocess.run(shlex.split(cmd)[:3] + ["--version"], capture_output=True, text=True, timeout=20)
            m = re.match(r"(\d+\.\d+(?:\.\d+)?)", r.stdout.strip())
            version = m.group(1) if m else ""
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    return {"cmd": cmd, "version": version, "where": where}


def unreal_found() -> dict:
    root = hb.unreal_root(None)
    if not root:
        return {}
    version = ""
    try:
        import json
        b = json.loads((Path(root) / "Engine/Build/Build.version").read_text(encoding="utf-8"))
        version = f"{b.get('MajorVersion')}.{b.get('MinorVersion')}"
    except (OSError, ValueError):
        pass
    return {"root": root, "version": version}


def short(path) -> str:
    p = str(path)
    home = str(Path.home())
    return "~" + p[len(home):] if p == home or p.startswith(home + "/") else p


_SCENES = {}


def main_scene(root: Path) -> str:
    """The project's main scene as res:// ("" if none): run/main_scene, its uid:// found among the scenes too
    (remembered while project.godot doesn't change)."""
    try:
        pg = Path(root) / "project.godot"
        key = (str(pg), pg.stat().st_mtime_ns)
    except OSError:
        return ""
    if key not in _SCENES:
        _SCENES.clear()
        _SCENES[key] = _main_scene(Path(root))
    return _SCENES[key]


def _main_scene(root: Path) -> str:
    try:
        text = (Path(root) / "project.godot").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    m = re.search(r'^run/main_scene\s*=\s*"([^"]+)"', text, re.M)
    if not m:
        return ""
    scene = m.group(1)
    if scene.startswith("res://"):
        return scene if (Path(root) / scene[6:]).is_file() else ""
    if scene.startswith("uid://"):
        for f in list(Path(root).rglob("*.tscn"))[:3000]:
            if ".godot" in f.parts:
                continue
            try:
                with open(f, encoding="utf-8", errors="replace") as fh:
                    head = fh.readline()
            except OSError:
                continue
            if f'uid="{scene}"' in head:
                return "res://" + f.relative_to(root).as_posix()
    return ""


def project_name(root: Path) -> str:
    """The game's own name (Godot's config/name, Unreal's .uproject), else its folder's."""
    try:
        m = re.search(r'^config/name\s*=\s*"([^"]*)"', (Path(root) / "project.godot").read_text(encoding="utf-8", errors="replace"), re.M)
        if m and m.group(1).strip():
            return m.group(1)
    except OSError:
        pass
    u = next(iter(Path(root).glob("*.uproject")), None)
    return u.stem if u else Path(root).name


def repo_name(url: str) -> str:
    name = re.split(r"[/:]", url.rstrip("/"))[-1]
    return re.sub(r"\.git$", "", name) or "project"


def new_godot_project(folder: Path, name: str, version: str, lfs: bool) -> None:
    """A new Godot 4 project: Steam Deck-sized window, a main scene with its script, Git's ignore and attributes, and a
    repository."""
    folder.mkdir(parents=True)
    feature = ".".join(version.split(".")[:2]) if version else ""
    safe = name.replace("\\", "\\\\").replace('"', '\\"')
    (folder / "project.godot").write_text(
        "; Engine configuration file.\n; Made by Forge's studio setup; Godot keeps it from here.\n\nconfig_version=5\n\n[application]\n\n"
        f'config/name="{safe}"\nrun/main_scene="res://main.tscn"\n' + (f'config/features=PackedStringArray("{feature}", "Forward Plus")\n' if feature else "")
        + "\n[display]\n\nwindow/size/viewport_width=1280\nwindow/size/viewport_height=800\n", encoding="utf-8")
    (folder / "main.gd").write_text("extends Node2D\n\n\nfunc _ready() -> void:\n\tpass\n", encoding="utf-8")
    (folder / "main.tscn").write_text('[gd_scene format=3]\n\n[ext_resource type="Script" path="res://main.gd" id="1_main"]\n\n'
                                      '[node name="Main" type="Node2D"]\nscript = ExtResource("1_main")\n', encoding="utf-8")
    (folder / ".gitignore").write_text("# Godot's own files\n.godot/\n/android/\n# exports\n/builds/\n", encoding="utf-8")
    attrs = "# line endings as Godot writes them\n* text=auto eol=lf\n"
    if lfs:
        attrs += "\n# art, sound and models in Git LFS\n" + "".join(f"*.{t} filter=lfs diff=lfs merge=lfs -text\n" for t in LFS_TYPES)
    (folder / ".gitattributes").write_text(attrs, encoding="utf-8")
    subprocess.run(["git", "init", "-q", "-b", "main", str(folder)], capture_output=True, timeout=30)
