"""Valhalla › Testing: what the game testing tools made, to look over.

    Test Runs        the frame-time runs in Documents › Game Tests (Super+Alt+R records one; MangoHud's logs open
                     too): the figures, the frame times over the run, the readings, and one run against another
    Bug Reports      the folders in Documents › Bug Reports (Super+Alt+B): the picture, the clip, the logs, and a
                     note to add, which goes in the .zip as note.txt
    Windows Builds   .exe builds tested through Proton (huginn_protontest.py, from here or Forge's Build menu): run
                     one in a Proton, from a fresh prefix or not, closed after a minute or not, or in every Proton;
                     each run's outcome and what its logs say went wrong
    Steam Deck       a build run as a Deck shows it (huginn_deck.py: 1280×800, its frame rates, FSR, the Deck's real
                     size), a picture of it with 9- and 12-pixel guides, and Valve's Verified checklist: your answers
                     and the worked-out ones, what they'd come to, and a copy to share

Runs are summed up on a thread and the figures kept (~/.cache/huginn/game-tests.json, by path, size and time), so
long runs are read once.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QProcess, QTimer, QUrl, Signal, Slot

import huginn_deck as deck
import huginn_frametimes as ft
import huginn_protontest as pt

CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "huginn" / "game-tests.json"
HERE = Path(__file__).resolve().parent


def when_words(t: float, now: float = None) -> str:
    now = now or time.time()
    lt, ln = time.localtime(t), time.localtime(now)
    clock = time.strftime("%H:%M", lt)
    if lt.tm_yday == ln.tm_yday and lt.tm_year == ln.tm_year:
        return f"Today {clock}"
    if now - t < 2 * 86400 and (ln.tm_yday - lt.tm_yday) % 366 == 1:
        return f"Yesterday {clock}"
    if now - t < 6 * 86400:
        return time.strftime("%A ", lt) + clock
    return time.strftime("%-d %b %Y", lt) if lt.tm_year != ln.tm_year else time.strftime("%-d %b", lt) + " " + clock


def run_title(path: Path) -> str:
    """The game's name from a run's file name ("Hollow Fjord 2026-12-04 14.05.31.csv" → "Hollow Fjord")."""
    import re
    m = re.match(r"^(.*?)\s+\d{4}-\d{2}-\d{2} \d{2}\.\d{2}(?:\.\d{2})?(?: \(\d+\))?$", path.stem)
    return m.group(1) if m else path.stem


def summarise(path: Path, cache: dict) -> dict | None:
    try:
        st = path.stat()
    except OSError:
        return None
    key = f"{path}|{st.st_size}|{int(st.st_mtime)}"
    if key in cache:
        return dict(cache[key])
    try:
        run = ft.read_run(path)
    except (OSError, ValueError):
        return None
    s = ft.summary(run["ms"])
    row = dict(s, path=str(path), name=run_title(path), when=int(st.st_mtime), gpuLoad=run["gpuLoad"], gpuTemp=run["gpuTemp"],
               cpuLoad=run["cpuLoad"], vram=run["vram"], gpu=run["system"].get("gpu", ""), cpu=run["system"].get("cpu", ""),
               os=run["system"].get("os", ""), kernel=run["system"].get("kernel", ""))
    cache[key] = row
    return dict(row)


def bug_rows(base: Path) -> list:
    rows = []
    try:
        folders = [d for d in base.iterdir() if d.is_dir() and (d / "report.json").is_file()]
    except OSError:
        return rows
    for d in folders:
        try:
            rep = json.loads((d / "report.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        note = ""
        try:
            note = (d / "note.txt").read_text(encoding="utf-8").rstrip()
        except OSError:
            note = rep.get("note", "")
        logs = ([str(d / "crash.txt")] if (d / "crash.txt").is_file() else []) + (sorted(str(p) for p in (d / "logs").glob("*")) if (d / "logs").is_dir() else [])
        zp = d.parent / (d.name + ".zip")
        rows.append({"path": str(d), "app": rep.get("app") or d.name, "when": int(rep.get("when") or d.stat().st_mtime),
                     "clip": str(d / rep["clip"]) if rep.get("clip") and (d / rep["clip"]).is_file() else "",
                     "seconds": rep.get("seconds") or 0,
                     "picture": QUrl.fromLocalFile(str(d / rep["picture"])).toString() if rep.get("picture") and (d / rep["picture"]).is_file() else "",
                     "logs": [{"path": p, "name": Path(p).name} for p in logs], "frames": rep.get("frames") or {}, "proton": rep.get("proton") or "",
                     "project": (rep.get("project") or {}).get("name", "") if isinstance(rep.get("project"), dict) else "",
                     "note": note, "zip": str(zp) if zp.is_file() else "", "system": str(d / "system.txt") if (d / "system.txt").is_file() else "",
                     "kind": rep.get("kind", "bug"), "headline": rep.get("headline", "")})
    rows.sort(key=lambda r: -r["when"])
    return rows


class Testing(QObject):
    changed = Signal()
    runChanged = Signal()
    said = Signal(str, bool)
    _ran = Signal(object)

    def __init__(self, demo: bool = False, parent=None, runs: Path = None, bugs: Path = None, home: Path = None, deck_home: Path = None):
        super().__init__(parent)
        self._demo = demo
        self._deck_home = Path(deck_home) if deck_home else deck.DECK_HOME
        self._deck = []
        self._runs_dir = Path(runs) if runs else ft.runs_dir()
        self._bugs_dir = Path(bugs) if bugs else ft.documents() / "Bug Reports"
        self._home = Path(home) if home else pt.HOME
        self._runs, self._bugs, self._builds, self._protons = [], [], [], []
        self._run, self._other, self._comparison = {}, {}, []
        self._busy = False
        self._test = None                    # the test run going now: {proc, exe, proton, started, lines}
        self._ran.connect(self._got_runs)
        self._tick = QTimer(self)
        self._tick.setInterval(1000)
        self._tick.timeout.connect(lambda: self.changed.emit() if self._test else None)
        if demo:
            self._demo_fill()
        else:
            QTimer.singleShot(0, self.refresh)

    # ------------------------------------------------------------------ what there is
    @Slot()
    def refresh(self) -> None:
        if self._demo:
            return
        self._bugs = bug_rows(self._bugs_dir)
        self._builds = self._build_rows()
        self._deck = self._deck_rows()
        try:
            self._protons = [{"id": p["id"], "name": p["name"]} for p in pt.protons()]
        except Exception:                                # noqa: BLE001  (no Steam: no Protons)
            self._protons = []
        self.changed.emit()
        if self._busy:
            return
        self._busy = True
        folder = self._runs_dir

        def work():
            try:
                cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.is_file() else {}
            except (OSError, ValueError):
                cache = {}
            rows = []
            try:
                files = sorted((f for f in folder.glob("*.csv") if f.is_file()), key=lambda f: -f.stat().st_mtime)[:200]
            except OSError:
                files = []
            for f in files:
                row = summarise(f, cache)
                if row:
                    rows.append(row)
            live = {k: v for k, v in cache.items() if any(k.startswith(r["path"] + "|") for r in rows)}
            try:
                CACHE.parent.mkdir(parents=True, exist_ok=True)
                CACHE.write_text(json.dumps(live), encoding="utf-8")
            except OSError:
                pass
            self._ran.emit(rows)
        threading.Thread(target=work, daemon=True).start()

    def _got_runs(self, rows) -> None:
        self._busy = False
        for r in rows:
            r["whenWords"] = when_words(r["when"])
        self._runs = rows
        if self._run and not any(r["path"] == self._run.get("path") for r in rows):
            self._run, self._other, self._comparison = {}, {}, []
            self.runChanged.emit()
        self.changed.emit()

    runs = Property("QVariantList", lambda self: self._runs, notify=changed)
    bugs = Property("QVariantList", lambda self: [dict(b, whenWords=when_words(b["when"])) for b in self._bugs], notify=changed)
    builds = Property("QVariantList", lambda self: self._builds, notify=changed)
    protons = Property("QVariantList", lambda self: self._protons, notify=changed)
    runsFolder = Property(str, lambda self: str(self._runs_dir), constant=True)
    bugsFolder = Property(str, lambda self: str(self._bugs_dir), constant=True)

    # ------------------------------------------------------------------ one run, and another against it
    def _detail(self, path: str) -> dict:
        if self._demo:
            return next((dict(r, graph=self._demo_graph(r), hitchLine=ft.hitch_line(r["median"])) for r in self._runs if r["path"] == path), {})
        try:
            run = ft.read_run(path)
        except (OSError, ValueError) as err:
            self.said.emit(f"That run couldn't be read: {err}", True)
            return {}
        row = next((r for r in self._runs if r["path"] == path), None) or summarise(Path(path), {})
        return dict(row or {}, graph=ft.graph(run["ms"], 480), hitchLine=ft.hitch_line(ft.summary(run["ms"])["median"]))

    @Slot(str)
    def pick(self, path: str) -> None:
        self._run = self._detail(path) if path else {}
        if self._other and self._other.get("path") == path:
            self._other = {}
        self._comparison = ft.compare(self._other, self._run) if self._run and self._other else []
        self.runChanged.emit()

    @Slot(str)
    def compareWith(self, path: str) -> None:
        self._other = self._detail(path) if path and self._run and path != self._run.get("path") else {}
        self._comparison = ft.compare(self._other, self._run) if self._other else []
        self.runChanged.emit()

    run = Property("QVariantMap", lambda self: self._run, notify=runChanged)
    other = Property("QVariantMap", lambda self: self._other, notify=runChanged)
    comparison = Property("QVariantList", lambda self: self._comparison, notify=runChanged)

    @Slot(str)
    def addRun(self, url: str) -> None:
        """A run from elsewhere (a MangoHud log, a run a tester sent): copied into Documents › Game Tests."""
        src = Path(QUrl(url).toLocalFile() if url.startswith("file:") else url)
        try:
            ft.read_run(src)
        except (OSError, ValueError) as err:
            self.said.emit(f"{src.name} isn't a record of frame times: {err}", True)
            return
        try:
            self._runs_dir.mkdir(parents=True, exist_ok=True)
            dest = self._runs_dir / src.name
            if dest.resolve() != src.resolve():
                n = 2
                while dest.exists():
                    dest = self._runs_dir / f"{src.stem} ({n}){src.suffix}"
                    n += 1
                shutil.copyfile(src, dest)
        except OSError as err:
            self.said.emit(f"Couldn't copy it into Game Tests: {err.strerror or err}", True)
            return
        self.refresh()
        QTimer.singleShot(400, lambda: self.pick(str(dest)))

    @Slot(str)
    def trashRun(self, path: str) -> None:
        if self._trash([path]):
            if self._run.get("path") == path:
                self._run, self._other, self._comparison = {}, {}, []
                self.runChanged.emit()
            self.refresh()

    # ------------------------------------------------------------------ bug reports
    @Slot(str, str)
    def setNote(self, folder: str, text: str) -> None:
        d = Path(folder)
        if self._demo or not (d / "report.json").is_file():
            return
        try:
            if text.strip():
                (d / "note.txt").write_text(text.rstrip() + "\n", encoding="utf-8")
            else:
                (d / "note.txt").unlink(missing_ok=True)
            rep = json.loads((d / "report.json").read_text(encoding="utf-8"))
            rep["note"] = text.strip()
            (d / "report.json").write_text(json.dumps(rep, indent=1), encoding="utf-8")
            import huginn_bugcapture
            huginn_bugcapture.zip_folder(d)
        except (OSError, ValueError) as err:
            self.said.emit(f"The note wasn't saved: {getattr(err, 'strerror', None) or err}", True)
            return
        self.said.emit("Note saved, and the .zip made again with it.", False)
        self._bugs = bug_rows(self._bugs_dir)
        self.changed.emit()

    @Slot(str)
    def openInForge(self, folder: str) -> None:
        """The report in Forge, beside the game's code (its project, when Forge has had it open; an open Forge takes it)."""
        if self._demo:
            self.said.emit(f"Would open {Path(folder).name} in Forge", False)
            return
        from forge_core import game as hcg
        project = hcg.project_for_report(folder)
        subprocess.Popen([sys.executable, str(Path(__file__).resolve().with_name("huginn_app.py")), "code"] + ([project] if project else []) + ["--page", f"bug:{folder}"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    @Slot(str)
    def trashBug(self, folder: str) -> None:
        d = Path(folder)
        if self._trash([str(d)] + ([str(d.parent / (d.name + ".zip"))] if (d.parent / (d.name + ".zip")).is_file() else [])):
            self._bugs = bug_rows(self._bugs_dir)
            self.changed.emit()

    def _trash(self, paths: list) -> bool:
        if self._demo:
            return False
        from gi.repository import Gio, GLib
        try:
            for p in paths:
                Gio.File.new_for_path(p).trash(None)
        except GLib.Error as err:
            self.said.emit(f"Couldn't move it to the Trash: {err.message}", True)
            return False
        self.said.emit("Moved to the Trash.", False)
        return True

    @Slot(str)
    def open(self, path: str) -> None:
        """A clip, a log, a folder: in the app that opens it."""
        if self._demo or not path:
            return
        opener = shutil.which("xdg-open")
        if opener:
            subprocess.Popen([opener, path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    # ------------------------------------------------------------------ Windows builds through Proton
    def _build_rows(self) -> list:
        rows, by = [], {}
        added = self._added()
        for exe in added:
            by.setdefault(pt.build_id(exe), {"exe": exe, "runs": []})
        for h in pt.history(self._home):
            by.setdefault(h.get("build") or pt.build_id(h.get("exe", "")), {"exe": h.get("exe", ""), "runs": []})["runs"].append(h)
        for bid, b in by.items():
            runs = sorted(b["runs"], key=lambda r: -int(r.get("started") or 0))[:12]
            for r in runs:
                r["words"] = pt.outcome_words(r)
                r["whenWords"] = when_words(r.get("started") or 0)
                r["findings"] = r.get("findings") or []
            last = runs[0] if runs else {}
            rows.append({"id": bid, "exe": b["exe"], "name": Path(b["exe"]).stem, "folder": str(Path(b["exe"]).parent), "there": os.path.isfile(b["exe"]),
                         "runs": runs, "last": last.get("outcome", ""), "lastWords": last.get("words", "Not tested yet"),
                         "lastWhen": last.get("whenWords", ""), "sortKey": int(last.get("started") or 0)})
        rows.sort(key=lambda r: -r["sortKey"])
        return rows

    def _added(self) -> list:
        try:
            got = json.loads((self._home / "builds.json").read_text(encoding="utf-8"))
            return [str(x) for x in got if isinstance(x, str)] if isinstance(got, list) else []
        except (OSError, ValueError):
            return []

    @Slot(str)
    def addBuild(self, url: str) -> None:
        exe = QUrl(url).toLocalFile() if url.startswith("file:") else url
        if not exe.lower().endswith(".exe") or not os.path.isfile(exe):
            self.said.emit("Choose the game's .exe: its Windows build.", True)
            return
        added = [e for e in self._added() if e != exe] + [exe]
        try:
            self._home.mkdir(parents=True, exist_ok=True)
            (self._home / "builds.json").write_text(json.dumps(added[-50:], indent=1), encoding="utf-8")
        except OSError as err:
            self.said.emit(f"Couldn't keep it: {err.strerror or err}", True)
            return
        self._builds = self._build_rows()
        self._deck = self._deck_rows()
        self.changed.emit()

    @Slot(str, str, bool, int)
    def test(self, exe: str, proton: str, fresh: bool, seconds: int) -> None:
        argv = ["run", exe] + (["--proton", proton] if proton else []) + (["--fresh"] if fresh else []) + (["--seconds", str(seconds)] if seconds else [])
        self._start(exe, argv, next((p["name"] for p in self._protons if p["id"] == proton), "") or (self._protons[0]["name"] if self._protons else "Proton"))

    @Slot(str, int)
    def testEvery(self, exe: str, seconds: int) -> None:
        self._start(exe, ["every", exe, "--seconds", str(max(10, seconds or 60))], "every Proton")

    def _start(self, exe: str, argv: list, proton: str, script: str = "huginn_protontest.py", what: str = "proton", key: str = "", cwd: str = "") -> None:
        if self._demo and what == "deck":
            self._test = {"proc": None, "exe": exe, "proton": proton, "what": what, "key": key, "started": time.time() - 9,
                          "lines": ["Hollow Fjord as a Steam Deck LCD: 1280×800, 40 frames a second, drawn at 960×600 and scaled up with FSR.",
                                    "[gamescope] [Info]  vulkan: selecting physical device 'AMD Radeon RX 7800 XT (RADV NAVI32)'",
                                    "[gamescope] [Info]  wlserver: Running compositor on wayland display 'gamescope-0'"]}
            self._tick.start()
            self.changed.emit()
            return
        if self._demo:
            self._test = {"proc": None, "exe": exe, "proton": proton, "what": what, "key": key, "started": time.time() - 23,
                          "lines": ["Testing Atelier.exe in Proton 9.0-4, in its own prefix (kept between runs).", "It will be closed after 60 s; it passes if it's still running then.",
                                    "fsync: up and running.", "info: Game: Atelier.exe", "info: DXVK: v2.5", "info: Found device: AMD Radeon RX 7800 XT (RADV NAVI32)"]}
            self._tick.start()
            self.changed.emit()
            return
        if self._test:
            self.said.emit("A test is running already. Stop it first.", True)
            return
        if not self._protons and (what == "proton" or exe.lower().endswith(".exe")):
            self.said.emit("Proton isn't installed. It comes with Steam, or get GE-Proton (the Proton-GE button above).", True)
            return
        p = QProcess(self)
        p.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        if cwd:
            p.setWorkingDirectory(cwd)
        self._test = {"proc": p, "exe": exe, "proton": proton, "what": what, "key": key, "started": time.time(), "lines": []}
        p.readyRead.connect(lambda: self._read(p))
        p.finished.connect(lambda *_: self._finished(p))
        p.start(sys.executable, [str(HERE / script)] + argv)
        self._tick.start()
        self.changed.emit()

    def _read(self, p: QProcess) -> None:
        if not self._test or self._test["proc"] is not p:
            return
        for line in bytes(p.readAll()).decode("utf-8", "replace").splitlines():
            self._test["lines"].append(line[:300])
        del self._test["lines"][:-200]
        self.changed.emit()

    def _finished(self, p: QProcess) -> None:
        if not self._test or self._test["proc"] is not p:
            return
        self._read(p)
        last = next((line for line in reversed(self._test["lines"]) if line.strip() and not line.startswith(("  ", "Found"))), "")
        self._test = None
        self._tick.stop()
        p.deleteLater()
        self._builds = self._build_rows()
        self._deck = self._deck_rows()
        self.changed.emit()
        if last:
            self.said.emit(last, False)

    @Slot()
    def stopTest(self) -> None:
        if self._test and self._test.get("proc") is not None:
            self._test["proc"].terminate()           # the tester closes the game and records "stopped"
        elif self._test:
            self._test = None
            self._tick.stop()
            self.changed.emit()

    testing = Property("QVariantMap", lambda self: {} if not self._test else
                       {"exe": self._test["exe"], "proton": self._test["proton"], "what": self._test.get("what", "proton"), "key": self._test.get("key", ""),
                        "seconds": int(time.time() - self._test["started"]), "lines": self._test["lines"][-14:]}, notify=changed)

    # ------------------------------------------------------------------ Steam Deck
    def _deck_rows(self) -> list:
        """Every build to check for the Deck: the Windows builds, and whatever has been run as a Deck (a Linux build,
        a game run from its engine), each with its runs, its checklist and what it comes to."""
        states = {}
        try:
            for f in self._deck_home.glob("*.json"):
                st = deck.load(f.stem, self._deck_home)
                if st:
                    states[f.stem] = st
        except OSError:
            pass
        rows, seen = [], set()
        history = pt.history(self._home)
        for b in self._builds:
            seen.add(b["id"])
            st = states.get(b["id"]) or {"name": b["name"], "target": b["exe"], "kind": "windows"}
            rows.append(self._deck_row(b["id"], st, [h for h in history if (h.get("build") or pt.build_id(h.get("exe", ""))) == b["id"]], b["there"]))
        for bid, st in states.items():
            if bid not in seen:
                there = os.path.isfile(st.get("target", "")) if st.get("target") else bool(st.get("command"))
                rows.append(self._deck_row(bid, st, [h for h in history if h.get("build") == bid], there))
        rows.sort(key=lambda r: -r["sortKey"])
        return rows

    def _deck_row(self, bid: str, st: dict, proton_runs: list, there: bool) -> dict:
        checks = deck.checklist(st, proton_runs)
        runs = []
        for r in reversed(st.get("runs") or []):
            d = deck.DECKS.get(r.get("model"), deck.DECKS["lcd"])
            runs.append(dict(r, whenWords=when_words(r.get("when") or 0), deckName=d["name"],
                             pictureUrl=QUrl.fromLocalFile(r["picture"]).toString() if r.get("picture") and (self._demo or os.path.isfile(r["picture"])) else ""))
        groups = [{"name": g, "checks": [c for c in checks if c["group"] == g]} for g in deck.GROUP_ORDER]
        last_pic = next((r for r in runs if r["pictureUrl"]), None)
        return {"id": bid, "name": st.get("name") or "Game", "target": st.get("target") or " ".join(st.get("command") or []), "kind": st.get("kind", "windows"),
                "there": there, "runs": runs, "picture": last_pic or {}, "groups": groups, "verdict": deck.verdict(checks),
                "sortKey": max([int(r.get("when") or 0) for r in runs] + [int(p.get("started") or 0) for p in proton_runs] + [0])}

    deckBuilds = Property("QVariantList", lambda self: self._deck, notify=changed)
    deckModels = Property("QVariantList", lambda self: [{"id": k, "name": v["name"], "hz": v["hz"], "fps": v["fps"]} for k, v in deck.DECKS.items()], constant=True)

    @Slot(str, str, int, bool, bool)
    def deckRun(self, bid: str, model: str, fps: int, fsr: bool, real: bool) -> None:
        row = next((r for r in self._deck if r["id"] == bid), None)
        if not row:
            return
        st = deck.load(bid, self._deck_home) if not self._demo else {}
        opts = ["--model", model] + (["--fps", str(fps)] if fps else []) + (["--fsr"] if fsr else []) + (["--true-size"] if real else [])
        if st.get("command") and not st.get("target"):
            self._start("", ["run", "--name", row["name"]] + opts + ["--"] + list(st["command"]), "", "huginn_deck.py", "deck", bid, st.get("cwd", ""))
        else:
            self._start(row["target"], ["run", row["target"]] + opts, "", "huginn_deck.py", "deck", bid)

    @Slot(str, str, str)
    def setAnswer(self, bid: str, check: str, value: str) -> None:
        """Your answer to one check: "yes", "no", or "" to leave it to what's worked out."""
        if value not in ("yes", "no", "") or check not in {c[0] for c in deck.CHECKS}:
            return
        if self._demo:
            for row in self._deck:
                if row["id"] == bid:
                    for g in row["groups"]:
                        for c in g["checks"]:
                            if c["id"] == check:
                                c["value"], c["mine"] = value or c["value"], bool(value)
                    row["verdict"] = deck.verdict([c for g in row["groups"] for c in g["checks"]])
            self.changed.emit()
            return
        row = next((r for r in self._deck if r["id"] == bid), None)
        st = deck.load(bid, self._deck_home) or ({"name": row["name"], "target": row["target"], "kind": row["kind"]} if row else {})
        answers = st.setdefault("answers", {})
        if value:
            answers[check] = dict(answers.get(check) or {}, v=value)
        else:
            answers.pop(check, None)
        try:
            deck.save(bid, st, self._deck_home)
        except OSError as err:
            self.said.emit(f"Couldn't keep that: {err.strerror or err}", True)
            return
        self._deck = self._deck_rows()
        self.changed.emit()

    @Slot(str, result=str)
    def checklistText(self, bid: str) -> str:
        row = next((r for r in self._deck if r["id"] == bid), None)
        return deck.markdown(row["name"], [c for g in row["groups"] for c in g["checks"]]) if row else ""

    @Slot(str)
    def copyChecklist(self, bid: str) -> None:
        text = self.checklistText(bid)
        if not text:
            return
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.clipboard().setText(text)
        self.said.emit("The checklist is copied, as Markdown: paste it in your tracker or chat.", False)

    @Slot(str)
    def addDeckBuild(self, url: str) -> None:
        """A build to check for the Deck: a Windows .exe (it joins Windows Builds too) or a Linux program."""
        path = QUrl(url).toLocalFile() if url.startswith("file:") else url
        if not os.path.isfile(path):
            return
        if path.lower().endswith(".exe"):
            self.addBuild(path)
        else:
            bid = pt.build_id(path)
            if not deck.load(bid, self._deck_home):
                try:
                    deck.save(bid, {"name": Path(path).stem, "target": path, "kind": "linux"}, self._deck_home)
                except OSError as err:
                    self.said.emit(f"Couldn't keep it: {err.strerror or err}", True)
                    return
        self._deck = self._deck_rows()
        self.changed.emit()

    # ------------------------------------------------------------------ pictures and previews
    def _demo_graph(self, r: dict) -> list:
        import math
        base = 1000.0 / max(1.0, r.get("fps") or 60)
        out = []
        for i in range(480):
            v = base + 0.6 * math.sin(i / 7.0) + (0.4 if i % 5 == 0 else 0)
            if i in (62, 63, 201, 340):
                v = base * (2.6 if r.get("hitches", 0) > 4 else 1.9)
            if 280 <= i < 300:
                v += base * 0.35
            out.append(round(v, 2))
        return out

    def _demo_fill(self) -> None:
        now = time.time()
        self._runs = [
            dict(path="/demo/Hollow Fjord 2026-12-04 14.05.31.csv", name="Hollow Fjord", when=int(now - 3600), frames=8040, seconds=134.0, fps=60.0, low1=48.2, low01=31.5,
                 median=16.6, worst=44.1, hitches=4, hitchesPerMin=1.8, steady=97, gpuLoad=86, gpuTemp=74, cpuLoad=31, vram=6.4,
                 gpu="AMD Radeon RX 7800 XT", cpu="AMD Ryzen 7 7700", os="Sunna OS 1.0", kernel="6.17.0-8-generic"),
            dict(path="/demo/Hollow Fjord 2026-12-03 18.22.10.csv", name="Hollow Fjord", when=int(now - 26 * 3600), frames=7400, seconds=131.0, fps=56.5, low1=39.8, low01=22.0,
                 median=17.4, worst=71.3, hitches=11, hitchesPerMin=5.0, steady=91, gpuLoad=91, gpuTemp=77, cpuLoad=38, vram=7.1,
                 gpu="AMD Radeon RX 7800 XT", cpu="AMD Ryzen 7 7700", os="Sunna OS 1.0", kernel="6.17.0-8-generic"),
            dict(path="/demo/Ironwake 2026-12-02 11.40.02.csv", name="Ironwake", when=int(now - 50 * 3600), frames=21400, seconds=180.0, fps=118.9, low1=84.0, low01=61.3,
                 median=8.3, worst=25.0, hitches=2, hitchesPerMin=0.7, steady=98, gpuLoad=99, gpuTemp=80, cpuLoad=44, vram=9.8,
                 gpu="AMD Radeon RX 7800 XT", cpu="AMD Ryzen 7 7700", os="Sunna OS 1.0", kernel="6.17.0-8-generic")]
        for r in self._runs:
            r["whenWords"] = when_words(r["when"], now)
        still = next((f for f in (Path("/usr/share/huginn-os/live/stills/niflheim-day.jpg"), HERE.parent / "config/overlay/usr/share/huginn-os/live/stills/niflheim-day.jpg") if f.is_file()), None)
        self._bugs = [
            {"path": "/demo/bugs/Hollow Fjord 2026-12-04 14.31.07", "app": "Hollow Fjord", "when": int(now - 1500), "clip": "/demo/clip.mp4", "seconds": 30,
             "picture": QUrl.fromLocalFile(str(still)).toString() if still else "",
             "logs": [{"path": "/demo/godot.log", "name": "godot.log"}, {"path": "/demo/steam-default.log", "name": "steam-default.log"}],
             "frames": {"fps": 58.7, "low1": 21.4, "hitches": 3}, "proton": "", "note": "The bridge on the north shore drops out from under the player after the second checkpoint.",
             "zip": "/demo/bugs/Hollow Fjord 2026-12-04 14.31.07.zip", "system": ""},
            {"path": "/demo/bugs/Skyward Atelier 2026-12-03 20.12.44", "app": "Skyward Atelier", "when": int(now - 20 * 3600), "clip": "", "seconds": 0, "picture": "",
             "logs": [{"path": "/demo/Atelier.log", "name": "Atelier.log"}], "frames": {"fps": 143.2, "low1": 97.0, "hitches": 0}, "proton": "Proton 9.0-4", "note": "",
             "zip": "/demo/bugs/Skyward Atelier 2026-12-03 20.12.44.zip", "system": ""}]
        start = int(now - 2 * 3600)
        runs = [{"id": "a", "outcome": "passed", "seconds": 60, "proton": "Proton 9.0-4", "fresh": True, "started": start, "findings": [], "dir": "/demo/runs/1"},
                {"id": "b", "outcome": "crashed", "seconds": 12, "proton": "Proton - Experimental", "fresh": False, "started": start - 600, "dir": "/demo/runs/2",
                 "findings": [{"kind": "dll", "text": "A DLL it needs isn't there: d3dcompiler_43.dll (needed by Atelier.exe)", "hint": pt._dll_hint("d3dcompiler_43.dll")}]},
                {"id": "c", "outcome": "closed", "seconds": 1260, "proton": "Proton 9.0-4", "fresh": False, "started": start - 86400, "findings": [], "dir": "/demo/runs/3"}]
        for r in runs:
            r["words"], r["whenWords"] = pt.outcome_words(r), when_words(r["started"], now)
        self._builds = [{"id": "atelier", "exe": "/home/astrid/Projects/Atelier/build/windows/Atelier.exe", "name": "Atelier", "folder": "/home/astrid/Projects/Atelier/build/windows",
                         "there": True, "runs": runs, "last": "passed", "lastWords": runs[0]["words"], "lastWhen": runs[0]["whenWords"], "sortKey": start},
                        {"id": "fjord", "exe": "/home/astrid/Projects/HollowFjord/Saved/StagedBuilds/Windows/HollowFjord.exe", "name": "HollowFjord",
                         "folder": "/home/astrid/Projects/HollowFjord/Saved/StagedBuilds/Windows", "there": True, "runs": [], "last": "", "lastWords": "Not tested yet", "lastWhen": "", "sortKey": 0}]
        self._protons = [{"id": "proton:/p/9", "name": "Proton 9.0-4"}, {"id": "proton:/p/exp", "name": "Proton - Experimental"}, {"id": "proton:/p/ge", "name": "GE-Proton10-25"}]
        fit = {"fits": "letterbox", "words": "16:9 (1280×720) with bars above and below. That's allowed; 16:10 fills the Deck's screen.", "contentW": 1280, "contentH": 720}
        atelier = {"name": "Atelier", "target": self._builds[0]["exe"], "kind": "windows",
                   "answers": {"input.controller": {"v": "yes"}, "input.glyphs": {"v": "no"}, "input.text": {"v": "yes"}, "seamless.warnings": {"v": "yes"}, "seamless.launcher": {"v": "yes"}},
                   "runs": [{"when": start + 900, "model": "lcd", "fps": 40, "fsr": True, "realSize": True, "outcome": "closed", "seconds": 312,
                             "picture": str(still) if still else "", "fit": fit}]}
        fjord = {"name": "HollowFjord", "target": "", "kind": "linux", "command": ["godot", "--path", "."], "answers": {}, "runs": []}
        self._deck = [self._deck_row("atelier", atelier, runs, True), self._deck_row("fjord-godot", fjord, [], True)]
