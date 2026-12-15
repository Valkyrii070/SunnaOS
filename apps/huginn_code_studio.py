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

import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

from PySide6.QtCore import Property, QObject, QProcess, QProcessEnvironment, Signal, Slot

import huginn_budgets as hbud
from forge_core import build as hb
import huginn_remote_deck as rd

URL = re.compile(r"^(?:https?://[^\s/]+/\S+|ssh://\S+|git://\S+|file:///\S+|[\w.-]+@[\w.-]+:\S+)$")
AUTH = re.compile(r"Authentication failed|could not read Username|terminal prompts disabled|Permission denied \(publickey|Host key verification failed|"
                  r"HTTP Basic: Access denied|returned error: 40[13]", re.I)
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


class StudioSetup(QObject):
    changed = Signal()
    said = Signal(str, bool)
    wantsTerminal = Signal(str)
    _done = Signal(object)

    def __init__(self, code, parent=None):
        super().__init__(parent)
        self._code = code
        self._found = {}                                    # what's here (looked for on a worker): godot, unreal, git name/email, lfs
        self._looking = False
        self._current = ""
        self._clone = {}                                    # {url, dest, progress, text, failed, auth}
        self._proc = None
        self._done.connect(lambda fn: fn())

    # ---- what's here
    def _flags(self) -> dict:
        s = self._code._state.get("studio")
        return s if isinstance(s, dict) else {}

    def _set_flags(self, **kw) -> None:
        self._code._state["studio"] = dict(self._flags(), **kw)
        self._code._keep()

    @Slot()
    def refresh(self) -> None:
        if self._looking:
            return
        self._looking = True
        root = self._code._root

        def work():
            found = {"godot": godot_found(root), "unreal": unreal_found(), "git": bool(shutil.which("git")), "name": git_config("user.name"),
                     "email": git_config("user.email"), "lfs": bool(shutil.which("git-lfs"))}
            self._done.emit(lambda: self._looked(root, found))
        threading.Thread(target=work, daemon=True).start()

    def _looked(self, root, found: dict) -> None:
        if root != self._code._root:
            self._looking = False
            self.refresh()
            return
        self._found, self._looking = found, False
        self.changed.emit()

    def _game_root(self):
        root = self._code._root
        if root and ((root / "project.godot").is_file() or any(root.glob("*.uproject"))):
            return root
        return None

    def _steps(self) -> list:
        f, root = self._found, self._game_root()
        godot, unreal = f.get("godot") or {}, f.get("unreal") or {}
        engines = [f"Godot {godot.get('version') or ''} from {godot['where']}".replace("  ", " ") if godot else "",
                   f"Unreal Engine {unreal.get('version') or ''} in {short(unreal['root'])}".replace("  ", " ") if unreal else ""]
        engine_text = " · ".join(e for e in engines if e) or "Godot or Unreal Engine: Forge runs, debugs and tests the game with it"
        git_ok = bool(f.get("git") and f.get("name") and f.get("email"))
        git_text = (f"{f['name']} · {f['email']}" + (" · Git LFS ready for art and sound" if f.get("lfs") else " · Git LFS not here yet")) if git_ok \
            else "Your name and e-mail on your commits, and Git LFS for the art and sound"
        clone = self._clone
        project_text = (f"{project_name(root)} in {short(root.parent)}" if root else
                        (clone.get("text") if clone else "Get the studio's game: from its Git server, a new one, or a folder you have"))
        deck = rd.find()
        deck_text = (f"{deck['name']} · {deck.get('what') or deck.get('model') or deck['host']}" if deck
                     else "Run the game on a Deck on your network, its stutters and crashes back here")
        budgets = hbud.read(root) if root and (root / hbud.FILE).is_file() else []
        scene = main_scene(root) if root and (root / "project.godot").is_file() else ""
        if budgets:
            b = budgets[0]
            budget_text = f"{b['scene'].rsplit('/', 1)[-1] if b['scene'] else 'The main scene'} at {b['fps']:g} fps" + (" on the Deck" if deck else "") + ", checked with the tests"
        elif root and (root / "project.godot").is_file():
            budget_text = f"{scene.rsplit('/', 1)[-1]} at 60 fps, checked with the tests" if scene else "Give the project a main scene in Godot first"
        elif root:
            budget_text = "For a Godot project"
        else:
            budget_text = "Once the project's here: its main scene at 60 fps, checked with the tests"
        return [
            {"id": "engine", "title": "Engine", "done": bool(godot or unreal), "text": engine_text, "enabled": True,
             "godot": godot.get("version") or ("yes" if godot else ""), "unreal": unreal.get("version") or ("yes" if unreal else "")},
            {"id": "git", "title": "Git", "done": git_ok, "text": git_text, "enabled": bool(f.get("git")), "name": f.get("name", ""), "email": f.get("email", ""),
             "lfs": bool(f.get("lfs"))},
            {"id": "project", "title": "The project", "done": bool(root), "text": project_text, "enabled": True},
            {"id": "deck", "title": "Steam Deck", "done": bool(deck), "text": deck_text, "enabled": True},
            {"id": "budget", "title": "A frame budget", "done": bool(budgets), "text": budget_text,
             "enabled": bool(root and (root / "project.godot").is_file() and scene)},
        ]

    def _skipped(self) -> list:
        got = self._flags().get("skippedSteps")
        return [s for s in got if s in STEPS] if isinstance(got, list) else []

    def _state_view(self) -> dict:
        flags = self._flags()
        skipped = self._skipped()
        steps = [dict(s, skipped=s["id"] in skipped and not s["done"]) for s in self._steps()]
        done = sum(1 for s in steps if s["done"])
        passed = sum(1 for s in steps if s["skipped"])
        root = self._code._root
        showing = not flags.get("skipped") and not flags.get("closed") and (root is None or self._game_root() is not None)
        current = self._current if self._current in STEPS else next((s["id"] for s in steps if not s["done"] and not s["skipped"] and s["enabled"]), "")
        deck = rd.find()
        # allDone: every step done or skipped (the checklist is finished); everyDone: all five really done
        return {"showing": showing, "looked": bool(self._found), "steps": steps, "doneCount": done, "skippedCount": passed,
                "allDone": done + passed == len(steps), "everyDone": done == len(steps), "current": current,
                "clone": dict(self._clone), "home": str(Path.home()), "games": str(Path.home() / "Games"), "deck": deck["name"] if deck else "",
                "project": project_name(self._game_root()) if self._game_root() else "", "scene": main_scene(root) if root else ""}

    state = Property("QVariantMap", _state_view, notify=changed)

    # ---- showing it
    @Slot(str)
    def pick(self, step: str) -> None:
        self._current = "" if step == self._current else step
        self.changed.emit()

    @Slot()
    def skip(self) -> None:
        """Skip Setup: the whole checklist, now (Ctrl+Shift+P › Studio Setup brings it back)."""
        self._set_flags(skipped=True)
        self.changed.emit()

    @Slot(str)
    def skipStep(self, step: str) -> None:
        """Skip one step and go on to the next; the others stay."""
        if step not in STEPS:
            return
        self._set_flags(skippedSteps=[s for s in STEPS if s in self._skipped() or s == step])
        if self._current == step:
            self._current = ""
        self.changed.emit()

    @Slot(str)
    def unskipStep(self, step: str) -> None:
        """A skipped step's Set Up: it's back in the checklist, open."""
        if step not in STEPS:
            return
        self._set_flags(skippedSteps=[s for s in self._skipped() if s != step])
        self._current = step
        self.changed.emit()

    @Slot()
    def reopen(self) -> None:
        self._set_flags(skipped=False, closed=False)
        self._current = ""
        self.refresh()
        self.changed.emit()

    @Slot()
    def close(self) -> None:
        self._set_flags(closed=True)
        self.changed.emit()

    # ---- 2: Git
    @Slot(str, str, result=str)
    def saveGit(self, name: str, email: str) -> str:
        name, email = name.strip(), email.strip()
        if not name or not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
            return "A name, and an e-mail address like astrid@example.com (it's written on each commit)."
        try:
            subprocess.run(["git", "config", "--global", "user.name", name], check=True, capture_output=True, timeout=10)
            subprocess.run(["git", "config", "--global", "user.email", email], check=True, capture_output=True, timeout=10)
            if shutil.which("git-lfs"):
                subprocess.run(["git", "lfs", "install", "--skip-repo"], capture_output=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            return "Git couldn't save that."
        self._current = ""
        self.refresh()
        return ""

    # ---- 3: the project
    @Slot(str, str, result=str)
    def clone(self, url: str, into: str) -> str:
        url = url.strip()
        if self._proc is not None:
            return "A clone is going already."
        if not URL.match(url):
            return "That doesn't look like a repository's address (https://…, ssh://… or git@host:path)."
        base = Path(os.path.expanduser(into or "~/Games"))
        dest = base / repo_name(url)
        if dest.exists() and any(dest.iterdir()):
            self._clone = {"url": url, "dest": str(dest), "progress": 100, "text": f"{short(dest)} is there already.", "failed": False, "auth": False, "there": True}
            self.changed.emit()
            return ""
        try:
            base.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            return f"Couldn't make {short(base)}: {e.strerror or e}"
        proc = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("GIT_TERMINAL_PROMPT", "0")              # (a sign-in can't be typed here: the terminal does that)
        env.insert("GIT_SSH_COMMAND", "ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new")
        proc.setProcessEnvironment(env)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self._proc, self._clone = proc, {"url": url, "dest": str(dest), "progress": 0, "text": f"Cloning into {short(dest)}…", "failed": False, "auth": False, "out": ""}
        proc.readyRead.connect(lambda: self._clone_read(proc))
        proc.finished.connect(lambda code, _s: self._cloned(proc, code))
        proc.errorOccurred.connect(lambda err: self._cloned(proc, 127) if err == QProcess.ProcessError.FailedToStart else None)
        proc.start("git", ["clone", "--progress", url, str(dest)])
        self.changed.emit()
        return ""

    def _clone_read(self, proc) -> None:
        if proc is not self._proc:
            return
        chunk = bytes(proc.readAll()).decode(errors="replace")
        self._clone["out"] = (self._clone.get("out", "") + chunk)[-6000:]
        got = re.findall(r"(Receiving objects|Resolving deltas|Filtering content|Updating files):\s+(\d+)%", chunk)
        if got:
            stage, pct = got[-1]
            weight = {"Receiving objects": (0, 0.7), "Resolving deltas": (0.7, 0.1), "Filtering content": (0.8, 0.15), "Updating files": (0.95, 0.05)}[stage]
            self._clone["progress"] = int(100 * (weight[0] + weight[1] * int(pct) / 100))
            self._clone["text"] = {"Receiving objects": "Downloading", "Resolving deltas": "Unpacking", "Filtering content": "Fetching the large files (Git LFS)",
                                   "Updating files": "Writing the files"}[stage] + f"… {self._clone['progress']}%"
            self.changed.emit()

    def _cloned(self, proc, code: int) -> None:
        if proc is not self._proc:
            return
        self._proc = None
        proc.deleteLater()
        out = self._clone.get("out", "")
        dest = Path(self._clone["dest"])
        if code != 0:
            auth = bool(AUTH.search(out))
            why = ("The server wants you to sign in. Clone in the Terminal runs the same clone there, where you can (a token, or your password)." if auth
                   else "Couldn't clone it: " + (next((ln.split(":", 1)[-1].strip() for ln in reversed(out.splitlines()) if ln.startswith(("fatal:", "error:"))), "")
                                                 or f"git stopped (code {code})."))
            self._clone.update(failed=True, auth=auth, text=why, progress=0)
            if dest.is_dir() and not any(dest.iterdir()):
                dest.rmdir()
            self.changed.emit()
            return
        self._clone.update(progress=100, text=f"Cloned into {short(dest)}.")
        self._open_project(dest)

    @Slot()
    def cancelClone(self) -> None:
        if self._proc is not None:
            self._proc.kill()

    @Slot()
    def cloneInTerminal(self) -> None:
        c = self._clone
        if c.get("url") and c.get("dest"):
            import shlex
            self._clone.update(text="Cloning in the terminal below. When it's done: Open It.", failed=False, auth=False, there=True)
            self.wantsTerminal.emit(shlex.join(["git", "clone", c["url"], c["dest"]]))
            self.changed.emit()

    @Slot()
    def openCloned(self) -> None:
        dest = Path(self._clone.get("dest", ""))
        if (dest / ".git").exists():
            self._open_project(dest)
        else:
            self.said.emit(f"{short(dest)} isn't a repository yet: is the clone finished?", True)

    def _open_project(self, dest: Path, made: bool = False) -> None:
        """Open it in Forge; a Godot project that hasn't been opened in Godot yet gets its assets imported (as Godot's
        editor does the first time), so it can run. Importing runs the project's own code (its editor plugins and
        @tool scripts): for a project cloned from somewhere, Forge asks first, once (the build's trust question)."""
        self._current = ""
        self._code.openFolder(str(dest))
        if made:                                            # (one Forge made just now: yours, nothing to ask)
            self._code._allow(hb.godot_trust_text(dest))
        if (dest / "project.godot").is_file() and not (dest / ".godot").is_dir():
            build = self._code._build
            build.refresh()
            if any(t["id"] == "godot:import" for t in build._tasks):
                build.run("godot:import")
        self.refresh()

    @Slot(str, str, result=str)
    def newProject(self, name: str, into: str) -> str:
        name = name.strip()
        if not name or "/" in name or name.startswith("."):
            return "A name for the game (it's the folder's name too)."
        godot = (self._found.get("godot") or {})
        dest = Path(os.path.expanduser(into or "~/Games")) / name
        if dest.exists():
            return f"{short(dest)} is there already."
        try:
            new_godot_project(dest, name, godot.get("version", ""), bool(shutil.which("git-lfs")))
        except OSError as e:
            return f"Couldn't make it: {e.strerror or e}"
        self._open_project(dest, made=True)
        self.said.emit(f"{name}: a new Godot project, its window the Steam Deck's 1280×800.", False)
        return ""

    # ---- 1: the engine
    @Slot()
    def getGodot(self) -> None:
        """Godot Manager, where the versions come from (official builds, checked against their checksums)."""
        import sys
        subprocess.Popen([sys.executable, str(Path(__file__).resolve().parent / "huginn_app.py"), "godot"], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
        self._watch_for("godot")

    def _watch_for(self, what: str) -> None:
        """Look again every few seconds for a while (Godot Manager or the Unreal folder sheet is doing its part)."""
        from PySide6.QtCore import QTimer
        n = [0]

        def again():
            n[0] += 1
            self.refresh()
            if n[0] < 40 and not (self._found.get(what)):
                QTimer.singleShot(4000, again)
        QTimer.singleShot(3000, again)

    # ---- 5: a frame budget
    @Slot(result=str)
    def addBudget(self) -> str:
        root = self._game_root()
        if root is None or not (root / "project.godot").is_file():
            return "Frame budgets are for a Godot project."
        scene = main_scene(root)
        if not scene:
            return "Give the project a main scene in Godot first (Project › Project Settings › Run)."
        try:
            line = hbud.add(root, scene, 60)
        except OSError as e:
            return f"Couldn't write {hbud.FILE}: {e.strerror or e}"
        self._current = ""
        self._code.discoverTests()
        self.changed.emit()
        self.said.emit(f"{scene.rsplit('/', 1)[-1]} at 60 fps: in {hbud.FILE} (line {line + 1}), run with the tests.", False)
        return ""
