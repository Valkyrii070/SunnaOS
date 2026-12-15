"""Studio checklist, project creation and cloning for a workspace."""
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

import huginn_budgets as hbud
import huginn_remote_deck as rd
from huginn_code_studio import (
    AUTH, STEPS, URL, git_config, godot_found, main_scene, new_godot_project,
    project_name, repo_name, short, unreal_found,
)
from . import APPS_DIR, build as hb, clone as git_clone
from .background import background
from .loop import Event

INITIAL_CHECK_MS = 3000
RECHECK_MS = 4000
MAX_CHECKS = 40


def write_identity(name, email):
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
    return ""


def create_project(name, into, version):
    name = name.strip()
    if not name or "/" in name or name.startswith("."):
        return "A name for the game (it's the folder's name too)."
    dest = Path(os.path.expanduser(into or "~/Games")) / name
    if dest.exists():
        return f"{short(dest)} is there already."
    try:
        new_godot_project(dest, name, version, bool(shutil.which("git-lfs")))
    except OSError as e:
        return f"Couldn't make it: {e.strerror or e}"
    return dest


class Studio:

    def __init__(self, code):
        self._loop = code.loop
        self.changed = Event()
        self.said = Event()
        self.wantsTerminal = Event()
        self.delivered = Event()
        self._closed = False
        self._code = code
        self._found = {}                                    # what's here (looked for on a worker): godot, unreal, git name/email, lfs
        self._looking = False
        self._current = ""
        self._clone = {}                                    # {url, dest, progress, text, failed, auth}
        self._proc = None

    def _flags(self) -> dict:
        s = self._code._state.get("studio")
        return s if isinstance(s, dict) else {}

    def _set_flags(self, **kw) -> None:
        self._code._state["studio"] = dict(self._flags(), **kw)
        self._code._keep()

    def refresh(self) -> None:
        if self._looking:
            return
        self._looking = True
        root = self._code._root

        def work():
            found = {"godot": godot_found(root), "unreal": unreal_found(), "git": bool(shutil.which("git")), "name": git_config("user.name"),
                     "email": git_config("user.email"), "lfs": bool(shutil.which("git-lfs"))}
            if not self._closed:
                self._loop.post(lambda: self._deliver(root, found))
        threading.Thread(target=work, daemon=True).start()

    def _deliver(self, root, found):
        if not self._closed:
            self.delivered.emit(lambda: self._looked(root, found))
            self._looked(root, found)

    def dispose(self):
        self._closed = True
        if self._proc is not None:
            self._proc.dispose()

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

    @property
    def state(self):
        return self._state_view()

    def pick(self, step: str) -> None:
        self._current = "" if step == self._current else step
        self.changed.emit()

    def skip(self) -> None:
        """Skip Setup: the whole checklist, now (Ctrl+Shift+P › Studio Setup brings it back)."""
        self._set_flags(skipped=True)
        self.changed.emit()

    def skipStep(self, step: str) -> None:
        """Skip one step and go on to the next; the others stay."""
        if step not in STEPS:
            return
        self._set_flags(skippedSteps=[s for s in STEPS if s in self._skipped() or s == step])
        if self._current == step:
            self._current = ""
        self.changed.emit()

    def unskipStep(self, step: str) -> None:
        """A skipped step's Set Up: it's back in the checklist, open."""
        if step not in STEPS:
            return
        self._set_flags(skippedSteps=[s for s in self._skipped() if s != step])
        self._current = step
        self.changed.emit()

    def reopen(self) -> None:
        self._set_flags(skipped=False, closed=False)
        self._current = ""
        self.refresh()
        self.changed.emit()

    def close(self) -> None:
        self._set_flags(closed=True)
        self.changed.emit()

    def saveGit(self, name: str, email: str) -> str:
        return self._git_saved(write_identity(name, email))

    def saveGit_async(self, name, email, callback):
        background(self._loop, lambda: write_identity(name, email), lambda why: callback(self._git_saved(why)))

    def _git_saved(self, why):
        if why:
            return why
        self._current = ""
        self.refresh()
        return ""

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
        proc = git_clone.CloneProcess(self._loop)
        self._proc, self._clone = proc, {"url": url, "dest": str(dest), "progress": 0, "text": f"Cloning into {short(dest)}…", "failed": False, "auth": False, "out": ""}
        proc.progress.connect(self._progress)
        proc.finished.connect(lambda code: self._cloned(proc, code))
        try:
            proc.clone(url, dest)
        except OSError:
            self._cloned(proc, 127)
            return ""
        self.changed.emit()
        return ""

    def _progress(self, label, percent):
        self._clone.update(progress=percent, text=f"{label}… {percent}%")
        self.changed.emit()

    def _cloned(self, proc, code: int) -> None:
        if proc is not self._proc:
            return
        self._proc = None
        out = self._clone["out"] = proc.output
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

    def cancelClone(self) -> None:
        if self._proc is not None:
            self._proc.cancel()

    def cloneInTerminal(self) -> None:
        c = self._clone
        if c.get("url") and c.get("dest"):
            import shlex
            self._clone.update(text="Cloning in the terminal below. When it's done: Open It.", failed=False, auth=False, there=True)
            self.wantsTerminal.emit(shlex.join(["git", "clone", c["url"], c["dest"]]))
            self.changed.emit()

    def openCloned(self) -> None:
        dest = Path(self._clone.get("dest", ""))
        if (dest / ".git").exists():
            self._open_project(dest)
        else:
            self.said.emit(f"{short(dest)} isn't a repository yet: is the clone finished?", True)

    def _open_project(self, dest: Path, made: bool = False, refresh=True) -> None:
        """Open it in Forge; a Godot project that hasn't been opened in Godot yet gets its assets imported (as Godot's
    editor does the first time), so it can run. Importing runs the project's own code (its editor plugins and
    @tool scripts): for a project cloned from somewhere, Forge asks first, once (the build's trust question)."""
        self._current = ""
        if refresh:
            self._code.openFolder(str(dest))
        else:
            self._code.openFolder_async(str(dest), lambda error: None)
        if made:                                            # (one Forge made just now: yours, nothing to ask)
            self._code._allow(hb.godot_trust_text(dest))
        if (dest / "project.godot").is_file() and not (dest / ".godot").is_dir():
            build = self._code._build
            build.refresh()
            if any(t["id"] == "godot:import" for t in build._tasks):
                build.run("godot:import")
        self.refresh()

    def newProject(self, name: str, into: str) -> str:
        version = (self._found.get("godot") or {}).get("version", "")
        return self._created(create_project(name, into, version))

    def newProject_async(self, name, into, callback):
        version = (self._found.get("godot") or {}).get("version", "")
        background(self._loop, lambda: create_project(name, into, version), lambda result: callback(self._created(result, refresh=False)))

    def _created(self, dest, refresh=True):
        if not isinstance(dest, Path):
            return dest
        name = dest.name
        self._open_project(dest, made=True, refresh=refresh)
        self.said.emit(f"{name}: a new Godot project, its window the Steam Deck's 1280×800.", False)
        return ""

    def getGodot(self) -> None:
        """Godot Manager, where the versions come from (official builds, checked against their checksums)."""
        import sys
        subprocess.Popen([sys.executable, str(APPS_DIR / "huginn_app.py"), "godot"], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
        self._watch_for("godot")

    def _watch_for(self, what: str) -> None:
        """Look again every few seconds for a while (Godot Manager or the Unreal folder sheet is doing its part)."""
        n = [0]

        def again():
            n[0] += 1
            self.refresh()
            if n[0] < MAX_CHECKS and not (self._found.get(what)):
                self._loop.later(RECHECK_MS, again)
        self._loop.later(INITIAL_CHECK_MS, again)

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
        self._code.testsRequested.emit()
        self.changed.emit()
        self.said.emit(f"{scene.rsplit('/', 1)[-1]} at 60 fps: in {hbud.FILE} (line {line + 1}), run with the tests.", False)
        return ""
