"""Godot Manager window and download workers."""
import json
import re
import shutil
import tempfile
import threading
import time
import zipfile
from pathlib import Path

from PySide6.QtCore import Property, QObject, QProcess, QTimer, Signal, Slot

from forge_core.godot import (
    DEMO_INSTALLED, DEMO_PROJECTS, RELEASES, _get, arch, demo_releases, download, ident, install_release,
    installed, known_projects, load_config, net_words, parse_releases, parse_tag, pick_for, places,
    read_project, safe_extract, save_config, sum_for, write_entries,
)


class GodotManager(QObject):
    changed = Signal()
    said = Signal(str, bool)
    _progress = Signal(str, float)
    _finished = Signal(str, str, str)                     # job, problem, what it was
    _listed = Signal(str, str)                            # releases as JSON, problem

    def __init__(self, demo: bool = False, get=None):
        super().__init__()
        self._demo = demo
        self._get = get or _get
        self._p = places()
        self._cfg = load_config(self._p["config"])
        self._releases, self._list_problem, self._listing, self._fetched = [], "", False, 0.0
        self._jobs = {}                                   # job id → {"fraction", "stop", "what"}
        self._progress.connect(self._on_progress)
        self._finished.connect(self._on_finished)
        self._listed.connect(self._on_listed)
        self._offline = False
        self._retry = QTimer(self)                         # offline: look again every minute, and when the network says so
        self._retry.setInterval(60_000)
        self._retry.timeout.connect(self.refresh)
        if demo:
            self._releases = parse_releases(demo_releases())
        else:
            self._read_cache()
            self._watch_network()
            if self._installed() and not any(self._p["apps"].glob("huginn-godot-*.desktop")):
                self._write_entries()                      # (a version the installer fetched: its launcher, the first time)
            self.refresh()

    def _watch_network(self) -> None:
        try:
            from PySide6.QtNetwork import QNetworkInformation
            if QNetworkInformation.instance() is None and not QNetworkInformation.loadDefaultBackend():
                return
            QNetworkInformation.instance().reachabilityChanged.connect(self._reach)
        except Exception:                                  # noqa: BLE001  (no backend: the minute's timer still looks)
            pass

    def _reach(self, reach) -> None:
        from PySide6.QtNetwork import QNetworkInformation
        if reach == QNetworkInformation.Reachability.Online and self._offline and not self._listing:
            self.refresh()

    # ------------------------------------------------------------------ what the window shows
    def _installed(self) -> list:
        if self._demo:
            return [dict(v, folder="") for v in DEMO_INSTALLED if v["id"] in self._cfg.get("demoHave", [v["id"] for v in DEMO_INSTALLED])]
        return installed(self._p["home"])

    def _installed_view(self) -> list:
        d = self._cfg.get("default", "")
        out = []
        for v in self._installed():
            tdir = self._templates_dir(v)
            out.append({k: val for k, val in v.items() if k != "order"} | {"isDefault": v["id"] == d, "templates": bool(tdir and tdir.is_dir()),
                        "busy": self._jobs.get("templates:" + v["id"], {}).get("fraction", -1)})
        if out and not any(v["isDefault"] for v in out):
            out[0]["isDefault"] = True                   # (none chosen: the newest is what `godot` runs)
        return out
    installedList = Property("QVariantList", _installed_view, notify=changed)

    def _release_view(self) -> list:
        have = {v["id"] for v in self._installed()}
        show = self._cfg.get("previews", False)
        out = []
        for r in self._releases:
            if not (r["stable"] or show):
                continue
            row = {"tag": r["tag"], "name": r["name"], "date": r["date"], "stable": r["stable"], "major": r["major"], "editions": []}
            for key in ("standard", "dotnet"):
                if key in r["editions"]:
                    i = ident(r["tag"], key)
                    row["editions"].append({"edition": key, "id": i, "have": i in have, "size": r["editions"][key]["size"],
                                            "busy": self._jobs.get(i, {}).get("fraction", -1)})
            out.append(row)
        return out
    releases = Property("QVariantList", _release_view, notify=changed)

    def _projects_view(self) -> list:
        known = [d["path"] for d in DEMO_PROJECTS] if self._demo else known_projects(self._p["projects"])
        paths = list(dict.fromkeys(known + list(self._cfg.get("projects", []))))
        hidden = set(self._cfg.get("hidden", []))
        have = self._installed()
        out = []
        for p in paths:
            if p in hidden:
                continue
            info = read_project(Path(p)) if not self._demo else next((d for d in DEMO_PROJECTS if d["path"] == p), {})
            if not info:
                continue
            v = pick_for(info["major"], info["dotnet"], info["minor"], have, self._cfg.get("default", ""))
            out.append(dict(info, opensWith=v.get("id", ""), opensWithName=(("Godot " + v["name"] + (" .NET" if v["edition"] == "dotnet" else "")) if v else "")))
        return out
    projects = Property("QVariantList", _projects_view, notify=changed)

    showPreviews = Property(bool, lambda self: bool(self._cfg.get("previews", False)), notify=changed)
    listing = Property(bool, lambda self: self._listing, notify=changed)
    listProblem = Property(str, lambda self: self._list_problem, notify=changed)
    offline = Property(bool, lambda self: self._offline, notify=changed)
    cpu = Property(str, lambda self: arch(), constant=True)

    # ------------------------------------------------------------------ the releases
    def _read_cache(self) -> None:
        try:
            data = json.loads(self._p["cache"].read_text(encoding="utf-8"))
            self._releases, self._fetched = data.get("releases", []), float(data.get("at", 0))
        except (OSError, ValueError, AttributeError):
            pass

    @Slot()
    def refresh(self) -> None:
        if self._demo or self._listing:
            return
        self._listing, self._list_problem = True, ""
        self.changed.emit()

        def work():
            try:
                pages = []
                for page in range(1, 4):                  # Godot has a few hundred builds; the newest 300 are plenty
                    with self._get(RELEASES + f"&page={page}", 20) as r:
                        got = json.loads(r.read().decode("utf-8"))
                    pages += got if isinstance(got, list) else []
                    if not isinstance(got, list) or len(got) < 100:
                        break
                self._listed.emit(json.dumps(parse_releases(pages)), "")
            except Exception as err:                       # noqa: BLE001  (offline, GitHub busy, an odd answer)
                offline, words = net_words(err)
                self._listed.emit("", "offline" if offline else words)
        threading.Thread(target=work, daemon=True).start()

    def _words(self, err: Exception) -> str:
        offline, words = net_words(err)
        return "This computer isn't online, so it couldn't be downloaded. Try again once it's connected." if offline else words

    def _on_listed(self, data: str, problem: str) -> None:
        self._listing = False
        self._offline = problem == "offline"
        if problem == "offline":                           # asked again by itself once it's online (and every minute meanwhile)
            problem = "This computer isn't online, so Godot's versions can't be listed. They appear by themselves once it's connected."
            self._retry.start()
        else:
            self._retry.stop()
        if data:
            self._releases, self._fetched = json.loads(data), time.time()
            try:
                self._p["cache"].parent.mkdir(parents=True, exist_ok=True)
                self._p["cache"].write_text(json.dumps({"at": self._fetched, "releases": self._releases}), encoding="utf-8")
            except OSError:
                pass
        if problem and self._releases:                     # (the list from before still shows)
            problem = ("Not online: this is the list from before, and it updates by itself once this computer is connected." if self._offline
                       else problem + " This is the list from before.")
        self._list_problem = problem
        self.changed.emit()

    @Slot(bool)
    def setShowPreviews(self, on: bool) -> None:
        self._cfg["previews"] = bool(on)
        self._save()

    # ------------------------------------------------------------------ installing and removing
    def _release(self, tag: str) -> dict:
        return next((r for r in self._releases if r["tag"] == tag), {})

    @Slot(str, str)
    def install(self, tag: str, edition: str) -> None:
        rel = self._release(tag)
        job = ident(tag, edition)
        if not rel or edition not in rel.get("editions", {}) or job in self._jobs:
            return
        if self._demo:
            have = self._cfg.setdefault("demoHave", [v["id"] for v in DEMO_INSTALLED])
            DEMO_INSTALLED.append({"id": job, "tag": tag, "name": rel["name"], "edition": edition, "bin": f"/demo/{job}/godot", "major": rel["major"],
                                   "minor": rel["minor"], "stable": rel["stable"], "order": parse_tag(tag)["order"]})
            have.append(job)
            self.said.emit(f"Godot {rel['name']} is installed.", False)
            self.changed.emit()
            return
        stop = threading.Event()
        self._jobs[job] = {"fraction": 0.0, "stop": stop, "what": f"Godot {rel['name']}" + (" .NET" if edition == "dotnet" else "")}
        self.changed.emit()
        threading.Thread(target=self._install_work, args=(rel, edition, job, stop), daemon=True).start()

    def _install_work(self, rel: dict, edition: str, job: str, stop) -> None:
        try:
            install_release(rel, edition, self._p["home"], self._get, lambda f: self._progress.emit(job, f), stop)
            self._finished.emit(job, "", "install")
        except InterruptedError:
            self._finished.emit(job, "stopped", "install")
        except Exception as err:                           # noqa: BLE001
            self._finished.emit(job, self._words(err), "install")

    def _on_progress(self, job: str, fraction: float) -> None:
        if job in self._jobs and fraction - self._jobs[job]["fraction"] >= 0.01:
            self._jobs[job]["fraction"] = fraction
            self.changed.emit()

    def _on_finished(self, job: str, problem: str, what: str) -> None:
        info = self._jobs.pop(job, {})
        name = info.get("what", "Godot")
        if problem == "stopped":
            self.said.emit(f"{name}: stopped.", False)
        elif problem:
            self.said.emit(f"{name}: {problem}", True)
        elif what == "templates":
            self.said.emit(f"Export templates for {name} are in place.", False)
        else:
            self._write_entries()
            self.said.emit(f"{name} is installed.", False)
        self.changed.emit()

    @Slot(str)
    def cancel(self, job: str) -> None:
        if job in self._jobs:
            self._jobs[job]["stop"].set()

    @Slot(str)
    def remove(self, vid: str) -> None:
        if self._demo:
            self._cfg["demoHave"] = [i for i in self._cfg.get("demoHave", [v["id"] for v in DEMO_INSTALLED]) if i != vid]
            self.changed.emit()
            return
        v = next((x for x in self._installed() if x["id"] == vid), None)
        if v is None:
            return
        folder = Path(v["folder"])
        if folder.parent.resolve() != self._p["home"].resolve():
            return
        shutil.rmtree(folder, ignore_errors=True)
        if self._cfg.get("default") == vid:
            self._cfg.pop("default")
        (self._p["apps"] / f"huginn-godot-{vid}.desktop").unlink(missing_ok=True)
        self._save()
        self._write_entries()
        self.said.emit(f"Godot {v['name']} is removed (its projects and settings are kept).", False)

    @Slot(str)
    def makeDefault(self, vid: str) -> None:
        if any(v["id"] == vid for v in self._installed()):
            self._cfg["default"] = vid
            self._save()
            if not self._demo:
                self._write_entries()

    def _write_entries(self) -> None:
        """Each version in the app list, and the default ones as commands."""
        try:
            write_entries(self._p, self._cfg.get("default", ""))
        except OSError as err:
            self.said.emit(f"Couldn't add Godot to the app list: {err.strerror or err}", True)

    # ------------------------------------------------------------------ export templates
    def _templates_dir(self, v: dict):
        t = parse_tag(v["tag"])
        if not t:
            return None
        base = v["tag"].split("-")[0]                     # (Godot's own name for them: 4.3.stable, 4.4.rc2, 4.3.stable.mono)
        from huginn_store import replace_directory

        path = self._p["templates"] / (base + "." + t["status"] + (".mono" if v["edition"] == "dotnet" else ""))
        try:
            replace_directory(path)
        except OSError:
            pass
        return path

    @Slot(str)
    def installTemplates(self, vid: str) -> None:
        v = next((x for x in self._installed() if x["id"] == vid), None)
        rel = self._release(v["tag"]) if v else {}
        job = "templates:" + vid
        if not v or job in self._jobs:
            return
        if not rel.get("templates", {}).get(v["edition"]):
            self.said.emit("Godot's export templates for this version aren't in the list. Try Refresh.", True)
            return
        if self._demo:
            self.said.emit(f"(Demo: the export templates for Godot {v['name']} would download, about "
                           f"{rel['templates'][v['edition']]['size'] // (1 << 20)} MB.)", False)
            return
        stop = threading.Event()
        self._jobs[job] = {"fraction": 0.0, "stop": stop, "what": f"Godot {v['name']}" + (" .NET" if v["edition"] == "dotnet" else "")}
        self.changed.emit()
        threading.Thread(target=self._templates_work, args=(rel, v, job, stop), daemon=True).start()

    def _templates_work(self, rel: dict, v: dict, job: str, stop) -> None:
        from huginn_store import replace_directory

        root = self._p["templates"]
        work = None
        try:
            asset = rel["templates"][v["edition"]]
            with self._get(rel["sums"], 20) as r:
                expect = sum_for(r.read().decode("utf-8", "replace"), asset["file"])
            if not expect:
                raise ValueError("Godot's checksums don't list the export templates, so they weren't installed.")
            root.mkdir(parents=True, exist_ok=True)
            work = Path(tempfile.mkdtemp(prefix=f".{v['id']}.unpacking-", dir=root))
            part = work / "templates.tpz"
            download(asset["url"], part, expect, lambda got, total: self._progress.emit(job, got / total * 0.95 if total else 0.0), stop, self._get)
            staging = work / "export"
            staging.mkdir()
            with zipfile.ZipFile(part) as z:
                safe_extract(z, staging)
            got = staging / "templates"
            version = (got / "version.txt").read_text(encoding="utf-8").strip() if (got / "version.txt").is_file() else ""
            if not re.fullmatch(r"\d+\.\d+(\.\d+)*\.[a-z0-9]+(\.mono)?", version):
                raise ValueError("The templates don't say which Godot they're for.")
            replace_directory(root / version, got, wait=5)
            self._finished.emit(job, "", "templates")
        except InterruptedError:
            self._finished.emit(job, "stopped", "templates")
        except Exception as err:                           # noqa: BLE001
            self._finished.emit(job, self._words(err), "templates")
        finally:
            if work is not None:
                shutil.rmtree(work, ignore_errors=True)

    # ------------------------------------------------------------------ opening
    def _start(self, argv: list) -> bool:
        if self._demo:
            self.said.emit("(Demo: " + " ".join(Path(argv[0]).name if i == 0 else a for i, a in enumerate(argv)) + ")", False)
            return True
        ok = QProcess.startDetached(argv[0], argv[1:])[0]
        if not ok:
            self.said.emit("Godot didn't start.", True)
        return ok

    @Slot(str)
    def launch(self, vid: str) -> None:
        v = next((x for x in self._installed() if x["id"] == vid), None)
        if v:
            self._start([v["bin"], "--project-manager"])

    @Slot(str)
    def openProject(self, path: str) -> None:
        self.openWith(path, "")

    @Slot(str, str)
    def openWith(self, path: str, vid: str) -> None:
        info = read_project(Path(path)) if not self._demo else next((d for d in DEMO_PROJECTS if d["path"] == path), {})
        if not info:
            self.said.emit("That folder has no Godot project in it (no project.godot).", True)
            return
        have = self._installed()
        v = next((x for x in have if x["id"] == vid), None) if vid else pick_for(info["major"], info["dotnet"], info["minor"], have,
                                                                                    self._cfg.get("default", ""))
        if not v:
            self.said.emit(f"Install Godot {info['godotVersion']}" + (" .NET" if info["dotnet"] else "") + " first: it's under Download.", True)
            return
        self._start([v["bin"], "--editor", "--path", info["path"]])

    @Slot(str)
    def addProject(self, path: str) -> None:
        path = path[7:] if path.startswith("file://") else path
        folder = Path(path)
        if folder.name == "project.godot":
            folder = folder.parent
        if not read_project(folder) and not self._demo:
            self.said.emit("That folder has no Godot project in it (no project.godot).", True)
            return
        self._cfg["projects"] = list(dict.fromkeys(self._cfg.get("projects", []) + [str(folder)]))
        self._cfg["hidden"] = [p for p in self._cfg.get("hidden", []) if p != str(folder)]
        self._save()

    @Slot(str)
    def forgetProject(self, path: str) -> None:
        """Off this list (the folder itself is left as it is)."""
        self._cfg["projects"] = [p for p in self._cfg.get("projects", []) if p != path]
        if path in known_projects(self._p["projects"]):
            self._cfg["hidden"] = list(dict.fromkeys(self._cfg.get("hidden", []) + [path]))
        self._save()

    def _save(self) -> None:
        if self._demo:                                    # (the demo keeps its choices to itself)
            self.changed.emit()
            return
        try:
            save_config(self._cfg, self._p["config"])
        except OSError as err:
            self.said.emit(f"Couldn't save the settings: {err.strerror or err}", True)
        self.changed.emit()
