"""Forge: the Tests panel and crash reports."""
import re
import shlex
import shutil
import sys
import tempfile
import subprocess
import threading
import time
from pathlib import Path
from .process import Process
from .loop import Event
from forge_core import build as hb
import huginn_budgets as hbud
import huginn_crash as hcrash
import huginn_code_tests as ct

from .test_data import (
    _read, budget_results, junit_for, parse_cargo, parse_go, parse_junit, parse_pytest_collect, test_frameworks,
    test_line, test_wants,
)


class TestRunner:
    def _init_runner(self):
        self._tests_init()
        self.testsChanged = Event()
        self.crashed = Event()
        self.reportsChanged = Event()
        self.crashReported.connect(self.crashCheck)
        self.testsRequested.connect(self.discoverTests)
        self.tests_for_lenses = lambda: self._tests
        self.runTestRequested.connect(lambda ids: self.run_from_lens(ids))

    def run_from_lens(self, ids):
        self.runTests(ids)

    def read_report(self, folder):
        return {"folder": folder}

    def dispose_tests(self):
        if self._test_proc is not None:
            self._test_proc.dispose()
            self._test_proc = None
            shutil.rmtree(self._test_tmp, ignore_errors=True)

    def _tests_init(self) -> None:
        if not hasattr(self, "_tests"):
            self._tests, self._test_status, self._test_kind, self._test_busy, self._test_out, self._test_proc = [], {}, "", "", "", None

    def discoverTests(self) -> None:
        """Find the project's tests, of every kind it has (GUT, gdUnit4, dotnet test, cargo, go, pytest, CTest), in the
        background."""
        self._tests_init()
        root = self._root
        kinds = test_frameworks(root)
        self._test_kind = kinds[0] if kinds else ""
        self._test_kinds, self._test_notes = kinds, test_wants(root)
        if not kinds:
            self._tests = []
            self.testsChanged.emit()
            return
        self._test_busy = "Looking for tests…"
        self.testsChanged.emit()

        def work():
            found, notes = [], []
            for kind in kinds:
                try:
                    found += self._find_tests(kind, root, notes)
                except Exception as err:                       # noqa: BLE001 (one kind's trouble never leaves "Looking for tests…" up)
                    notes.append(f"{ct.NAMES[kind]}: couldn't list the tests ({err.__class__.__name__}).")
            self.loop.post(lambda: self._found_tests(found, notes))
        threading.Thread(target=work, daemon=True).start()

    def _find_tests(self, kind: str, root: Path, notes: list) -> list:
        """One kind's tests (in the background thread)."""
        found = []
        if kind == "gut":
            return ct.find_gut(root)
        if kind == "gdunit":
            return ct.find_gdunit(root)
        if kind == "budgets":
            return [{"id": b["id"], "name": b["name"], "file": hbud.FILE, "line": b["line"], "group": "Frame budgets", "kind": "budgets"} for b in hbud.read(root)]
        if kind == "dotnet":
            for proj in ct.dotnet_projects(root):
                r = ct.run_quietly(["dotnet", "test", ct.rel(root, proj), "--list-tests", "--nologo"], root, 900)
                listed = ct.parse_dotnet_list(r.stdout)
                if not listed and r.returncode:
                    notes.append(f"{proj.name}: dotnet test couldn't list its tests. Does it build? (Build shows why.)")
                found += ct.find_dotnet(root, proj, listed)
            return found
        if kind == "ctest":
            build = ct.ctest_build_dir(root)
            if build is None:
                notes.append("CTest: build the project first (Build), then look again.")
                return []
            r = ct.run_quietly(["ctest", "--test-dir", str(build), "--show-only=json-v1"], root, 120)
            return ct.parse_ctest_json(r.stdout, root)
        if kind == "pytest":
            r = subprocess.run([sys.executable if self._python_has_pytest() else "python3", "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider"],
                               cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
            found = parse_pytest_collect(r.stdout, root)
        elif kind == "cargo":
            r = subprocess.run(["cargo", "test", "--", "--list", "--format", "terse"], cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
            for line in r.stdout.splitlines():
                if line.endswith(": test"):
                    name = line[:-6]
                    found.append({"id": name, "name": name.split("::")[-1], "file": "", "line": 0, "group": "::".join(name.split("::")[:-1]) or "crate"})
        elif kind == "go":
            r = subprocess.run(["go", "test", "-list", ".", "./..."], cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
            for line in r.stdout.splitlines():
                if re.fullmatch(r"(Test|Example|Benchmark)\w*", line.strip()):
                    found.append({"id": line.strip(), "name": line.strip(), "file": "", "line": 0, "group": "package"})
        for t in found:
            t["kind"] = kind
            if kind in ("cargo", "go"):                     # where each one is, for Rust and Go
                for f in list(root.rglob("*.rs" if kind == "cargo" else "*_test.go"))[:400]:
                    ln = test_line(root, str(f.relative_to(root)), t["name"])
                    if ln or re.search(rf"\b(fn|func)\s+{re.escape(t['name'])}\b", _read(f)):
                        t["file"], t["line"] = str(f.relative_to(root)), ln
                        if kind == "go":
                            t["group"] = str(f.relative_to(root))
                        break
        return found

    def _python_has_pytest(self) -> bool:
        import importlib.util
        return importlib.util.find_spec("pytest") is not None

    def _found_tests(self, found: list, notes: list = ()) -> None:
        self._tests, self._test_busy = found, ""
        self._test_notes = list(getattr(self, "_test_notes", [])) + [n for n in notes if n not in getattr(self, "_test_notes", [])]
        ids = {t["id"] for t in found}
        self._test_status = {k: v for k, v in self._test_status.items() if k in ids}
        self.testsChanged.emit()

    def _test_runs(self, chosen: list, tmp: Path) -> list:
        """What running these tests ([] = all) takes: [{kind, argv, targets, read(code, output) -> {id: result}}],
        a run for each kind (and for each .NET test project)."""
        root, runs = self._root, []
        kinds = list(dict.fromkeys(t["kind"] for t in (chosen or self._tests)))
        for kind in kinds:
            mine = [t for t in chosen if t["kind"] == kind]
            every = [t for t in self._tests if t["kind"] == kind]
            targets = mine or every
            report = str(tmp / f"{kind}.xml")
            if kind == "gut":
                godot = ct.godot_argv(hb.godot_command(root))
                for argv in ct.gut_runs(godot, hb.godot_major(root), root, mine, report):
                    runs.append({"kind": kind, "argv": argv, "targets": targets,
                                 "read": lambda code, out, rp=report, tg=targets: {t["id"]: r for t in tg if (r := ct.gut_result(ct.read_junit(_read(Path(rp))), t))}})
            elif kind == "gdunit":
                godot, rd = ct.godot_argv(hb.godot_command(root)), tmp / "gdunit"
                for argv in ct.gdunit_runs(godot, root, mine, every, str(rd)):
                    runs.append({"kind": kind, "argv": argv, "targets": targets,
                                 "read": lambda code, out, rd=rd, tg=targets: {t["id"]: r for t in tg if (r := ct.gdunit_result(ct.read_junit(ct.gdunit_report(rd)), t))}})
            elif kind == "dotnet":
                for argv, proj, rp in ct.dotnet_runs(root, mine, every, lambda p: str(tmp / (p.replace("/", "_") + ".trx"))):
                    tg = [t for t in targets if t["project"] == proj]
                    runs.append({"kind": kind, "argv": argv, "targets": tg,
                                 "read": lambda code, out, rp=rp, tg=tg: {t["id"]: r for t in tg if (r := ct.dotnet_result(ct.read_trx(_read(Path(rp))), t))}})
            elif kind == "ctest":
                build = ct.ctest_build_dir(root)
                if build is not None:
                    runs.append({"kind": kind, "argv": ct.ctest_runs(build, mine, report)[0], "targets": targets,
                                 "read": lambda code, out, rp=report, tg=targets: {t["id"]: r for t in tg if (r := ct.ctest_result(ct.read_junit(_read(Path(rp))), t))}})
            elif kind == "budgets":
                details = str(tmp / "budgets.json")
                argv = [sys.executable, str(Path(hbud.__file__).resolve()), "run", str(root), "--json", details, "--godot", hb.godot_command(root)] \
                    + (["--only"] + [t["id"] for t in mine] if mine else [])
                runs.append({"kind": kind, "argv": argv, "targets": targets, "read": lambda code, out, dp=details: budget_results(_read(Path(dp)))})
            elif kind == "pytest":
                argv = [sys.executable if self._python_has_pytest() else "python3", "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={report}"] + [t["id"] for t in mine]
                runs.append({"kind": kind, "argv": argv, "targets": targets,
                             "read": lambda code, out, rp=report, tg=targets: {t["id"]: r for t in tg if (r := junit_for(parse_junit(_read(Path(rp))), t["id"]))}})
            elif kind == "cargo":
                argv = ["cargo", "test"] + ([mine[0]["id"], "--", "--exact"] if len(mine) == 1 else ["--"]) + ["--test-threads=1"]
                runs.append({"kind": kind, "argv": argv, "targets": targets, "read": lambda code, out: parse_cargo(out)})
            elif kind == "go":
                argv = ["go", "test", "-v", "./..."] + (["-run", "^(" + "|".join(re.escape(t["id"]) for t in mine) + ")$"] if mine else [])
                runs.append({"kind": kind, "argv": argv, "targets": targets, "read": lambda code, out: parse_go(out)})
        return runs

    def runTests(self, ids) -> None:
        """Run some tests (or all, with an empty list): each kind in turn; results come in as each finishes."""
        self._tests_init()
        ids = list(ids)
        if self._test_busy or not self._tests or not self._root:
            return
        if not self._save_first():
            return
        chosen = [t for t in self._tests if t["id"] in ids] if ids else []
        tmp = Path(tempfile.mkdtemp(prefix="huginn-tests-"))
        self._test_queue, self._test_tmp, self._test_stopped = self._test_runs(chosen, tmp), tmp, False
        for run in self._test_queue:
            for t in run["targets"]:
                self._test_status[t["id"]] = {"status": "running", "message": "", "seconds": 0}
        self._test_busy, self._test_out = "Running tests…", ""
        self.testsChanged.emit()
        self._next_test_run()

    def _next_test_run(self) -> None:
        if not getattr(self, "_test_queue", None):
            self._test_busy, self._test_proc = "", None
            if getattr(self, "_test_tmp", None):
                shutil.rmtree(self._test_tmp, ignore_errors=True)
            for k, v in self._test_status.items():          # (a run that was stopped: what it hadn't reached)
                if v.get("status") == "running":
                    self._test_status[k] = {"status": "", "message": "", "seconds": 0}
            failed = sum(1 for v in self._test_status.values() if v.get("status") == "failed")
            passed = sum(1 for v in self._test_status.values() if v.get("status") == "passed")
            self.said.emit(f"{passed} passed" + (f", {failed} failed" if failed else ""), bool(failed))
            self.testsChanged.emit()
            return
        run = self._test_queue.pop(0)
        proc = Process(self.loop, lines=False)
        self._test_proc = proc
        self._test_out = (self._test_out + ("\n" if self._test_out else "") + "$ " + shlex.join(run["argv"]) + "\n")[-60000:]
        buf = []                                            # this run's own output

        def read(data):
            chunk = data.decode(errors="replace")
            buf.append(chunk)
            self._test_out = (self._test_out + chunk)[-60000:]

        def done(code):
            if getattr(self, "_test_proc", None) is not proc:
                return
            if getattr(self, "_test_stopped", False):
                self._test_stopped = False
                for t in run["targets"]:
                    self._test_status[t["id"]] = {"status": "", "message": "", "seconds": 0}
                self._next_test_run()
                return
            out = "".join(buf)[-200000:]
            try:
                got = run["read"](code, out)
            except Exception:                              # noqa: BLE001  (a report that couldn't be read: as if there were none)
                got = {}
            for t in run["targets"]:
                r = got.get(t["id"])
                if r is None:                               # not in the report: a run that broke before it, or a test it didn't reach
                    r = {"status": "failed", "message": "The run stopped before it reported this test:\n" + "\n".join(out.strip().splitlines()[-12:]),
                         "seconds": 0} if code and not got else {"status": "skipped", "message": "", "seconds": 0}
                self._test_status[t["id"]] = r
            self.testsChanged.emit()
            self._next_test_run()

        proc.stdout_bytes.connect(read)
        proc.finished.connect(done)
        try:
            proc.start(run["argv"], cwd=str(self._root), merge_stderr=True)
        except OSError:
            self._test_out += f"{run['argv'][0]} couldn't be started.\n"
            done(127)

    def stopTests(self) -> None:
        self._test_queue = []                               # what's left doesn't start
        if getattr(self, "_test_proc", None) is not None:
            self._test_stopped = True                       # (what it was running goes back to not run, not failed)
            self._test_proc.kill()

    def crashCheck(self, text: str, log: str = "") -> None:
        """Was that a crash (in what a run printed, or a Godot game's log)? Then a crash report, matched to this project."""
        root = self._root
        if not root or not (text or log):
            return
        try:
            crash = hcrash.read(text) if text else None
        except Exception:                                    # noqa: BLE001 (output that trips a reader isn't a crash to report)
            crash = None
        if text and crash is None:
            return

        def work():
            try:
                got = hcrash.capture(hcrash.project_info(root).get("name") or root.name, text, log, root=str(root))
            except OSError:
                got = {}
            if got:
                self.loop.post(lambda: self._crash_made(got))
        threading.Thread(target=work, daemon=True).start()

    def _crash_made(self, got: dict) -> None:
        key = (got.get("headline"), (got.get("at") or {}).get("rel"), (got.get("at") or {}).get("line0"))
        now = time.time()
        if getattr(self, "_last_crash", None) and self._last_crash[0] == key and now - self._last_crash[1] < 30:
            try:                                            # (the same crash seen twice: by the run's output and by the game's log)
                if got.get("folder"):
                    shutil.rmtree(got["folder"])
                if got.get("zip"):
                    Path(got["zip"]).unlink(missing_ok=True)
            except OSError:
                pass
            return
        self._last_crash = (key, now)
        self.reportsChanged.emit()
        if got.get("folder"):
            self.crashed.emit(self.read_report(got["folder"]))

    def addBudget(self, i: int) -> str:
        """A frame budget for the scene in tab i, at the end of budgets.toml (made when there's none), opened there."""
        d = self._docs[i] if 0 <= i < len(self._docs) else None
        if d is None or not self._root or not (self._root / "project.godot").is_file():
            return "Frame budgets are for Godot projects."
        if Path(d.path).suffix.lower() not in (".tscn", ".scn"):
            return "Open the scene to give a budget to (a .tscn file), then try again."
        try:
            rel = Path(d.path).resolve().relative_to(self._root.resolve()).as_posix()
        except ValueError:
            return "That scene isn't in this project."
        try:
            line = hbud.add(self._root, "res://" + rel)
        except OSError as e:
            return f"Couldn't write {hbud.FILE}: {e.strerror or e}"
        self.openFile(str(self._root / hbud.FILE), True, line, 0)
        self.discoverTests()
        self.said.emit(f"A 60 fps budget for {Path(d.path).name}: change it in {hbud.FILE}, then run it in Tests.", False)
        return ""

    def openTest(self, tid: str) -> None:
        t = next((x for x in getattr(self, "_tests", []) if x["id"] == tid), None)
        if t and t.get("file"):
            self.openRel(t["file"], int(t.get("line", 0)), 0)

    def _tests_view(self) -> list:
        self._tests_init()
        return [dict(t, **self._test_status.get(t["id"], {"status": "", "message": "", "seconds": 0})) for t in self._tests]
