"""Game testing, from the shell: the frames of the game in front kept as they come, test runs recorded, the screen's
last half minute kept on request, and one key for a bug report.

    Super+Alt+R    record a test run: every frame's time (Huginn's compositor counts the game window's frames) and
                   the graphics card's and processor's readings once a second, into Documents › Game Tests as a .csv
                   (MangoHud's columns, huginn_frametimes.py); again stops it, and a banner sums it up
    Super+Alt+B    capture a bug, into Documents › Bug Reports: the screen's last 30 seconds (while "Keep the Last 30
                   Seconds" is on), a picture of the screen now, the game's frame times and logs, this computer, and
                   a .zip of it all (apps/huginn_bugcapture.py, apart from the shell so the game never waits)

Both are in the game bar (Super+G) too. The game's frames are asked for once a second while anything here needs
them (a game playing, a run, the overlay or the game bar showing) and kept for the last minute; the compositor's
report carries the last three seconds of them and a running count, so none are missed between two asks.

They're studio tools, so they show (the game bar's row, Valhalla's Testing page) when Settings › Desktop › Game testing
tools says so: automatically for someone who makes games here (huginn_frametimes.testing_on), never for a player who
doesn't. The keys work whatever it says, unless it's Off.

Keeping the last 30 seconds records the screen (huginn_screencast.py --ring: the desktop's screen sharing, so with
more than one screen it asks which) into a few short pieces in memory, the oldest thrown away as new ones come. It
costs the game a little, so it's off until turned on and stays on only until you sign out; the overlay says so
while it's on.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
from collections import deque
from pathlib import Path

from gi.repository import Gio, GLib
from PySide6.QtCore import Property, QObject, QProcess, QTimer, Signal, Slot

HERE = Path(__file__).resolve().parent
for _d in (HERE.parent / "apps", Path("/usr/share/huginn-apps")):
    if (_d / "huginn_frametimes.py").exists() and str(_d) not in sys.path:
        sys.path.append(str(_d))
import huginn_frametimes as ft  # noqa: E402

RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "huginn"
REPLAY_SECONDS = 30


CRASH_MESSAGE = "fc2e22bc6ee647b6b90729ab34a250b1"         # systemd-coredump's "Process … dumped core"


def crash_of(entry: dict, me: int = None) -> dict | None:
    """A journal entry of a crash of one of my own programs (not a system service's, not someone else's): its PID and
    program, else None."""
    if not isinstance(entry, dict) or entry.get("MESSAGE_ID") != CRASH_MESSAGE:
        return None
    try:
        if int(entry.get("COREDUMP_UID", -1)) != (os.getuid() if me is None else me):
            return None
        return {"pid": int(entry.get("COREDUMP_PID", 0)), "exe": str(entry.get("COREDUMP_EXE", ""))}
    except (TypeError, ValueError):
        return None


def apps_dir() -> Path:
    for d in (HERE.parent / "apps", Path("/usr/share/huginn-apps")):
        if (d / "huginn_bugcapture.py").exists():
            return d
    return Path("/usr/share/huginn-apps")


class FrameKeeper:
    """Each screen's game frames from the compositor's reports, kept for the last minute. A row is whoever's window
    that screen watches: when its process changes, it starts again."""
    KEEP_MS = 60000.0

    def __init__(self):
        self._screens = {}

    @staticmethod
    def who(row: dict):
        return int(row.get("pid") or 0) or str(row.get("app") or "")

    def feed(self, row: dict) -> list:
        """Take a report row; returns the frame times new since the last one."""
        screen = str(row.get("screen") or "")
        gaps = [float(g) for g in (row.get("gaps") or []) if isinstance(g, (int, float))]
        seq = int(row.get("seq") or 0)
        s = self._screens.get(screen)
        who = self.who(row)
        if s is None or s["who"] != who or seq < s["seq"]:
            s = self._screens[screen] = {"who": who, "seq": 0, "ms": deque(), "total": 0.0}
            new = len(gaps)
        else:
            new = min(len(gaps), seq - s["seq"])
        s["seq"] = seq
        fresh = [g for g in gaps[len(gaps) - new:] if 0 < g < ft.BREAK_MS] if new > 0 else []
        for g in fresh:
            s["ms"].append(g)
            s["total"] += g
        while s["ms"] and s["total"] - s["ms"][0] >= self.KEEP_MS:
            s["total"] -= s["ms"].popleft()
        return fresh

    def recent(self, screen: str, seconds: float) -> list:
        s = self._screens.get(screen)
        if not s:
            return []
        out, total = [], 0.0
        for g in reversed(s["ms"]):
            if total >= seconds * 1000.0:
                break
            out.append(g)
            total += g
        out.reverse()
        return out

    def forget(self, screens: set) -> None:
        for name in [n for n in self._screens if n not in screens]:
            del self._screens[name]


def pick_row(rows: list, screen: str = ""):
    """The game's row: the screen asked for, else one a window fills, else the one with a window in front."""
    if screen:
        hit = next((r for r in rows if r.get("screen") == screen), None)
        if hit:
            return hit
    return next((r for r in rows if r.get("full")), None) or next((r for r in rows if r.get("app")), None)


def pid_alive(pid: int) -> bool:
    return pid <= 0 or Path(f"/proc/{pid}").exists()


class GameTest(QObject):
    changed = Signal()
    statsChanged = Signal()

    def __init__(self, status, demo: bool = False, parent=None, settings=None):
        super().__init__(parent)
        self._status, self._demo, self._settings = status, demo, settings
        self._tools_on = True if demo else ft.testing_on(self._setting())
        if settings is not None and hasattr(settings, "changed"):
            settings.changed.connect(self.lookAgain)
        self._keep = FrameKeeper()
        self._stats = {"windows": [], "gpu": {}, "cpu": {}}
        self._last = 0.0
        self._rec = None
        self._ring = None
        self._ring_state = ""              # "", "starting", "on"
        self._capture = None
        self._notes = {}
        self._listen = 0
        self._demo_rec = 0
        self._tick = QTimer(self)
        self._tick.setInterval(1000)
        self._tick.timeout.connect(self._on_tick)
        if not demo and hasattr(status, "gamePlayingChanged"):
            status.gamePlayingChanged.connect(self._want)
        self._want()
        self._crash_feed, self._crash_tail, self._crash_jobs = None, b"", []
        if not demo:
            QTimer.singleShot(4000, self._watch_crashes)

    # ------------------------------------------------------------------ crashes of a project's game
    def _watch_crashes(self) -> None:
        """The system's crash records (systemd-coredump, in the journal) as they come: a crash of a game made here
        (run from its project, or built in it) becomes a crash report, and a banner opens Forge at the line."""
        if self._crash_feed is not None or not self._tools_on or not shutil.which("journalctl") or not shutil.which("coredumpctl"):
            return
        p = QProcess(self)
        p.readyReadStandardOutput.connect(lambda: self._crash_lines(p))
        p.finished.connect(lambda *_a: setattr(self, "_crash_feed", None))
        self._crash_feed = p
        p.start("journalctl", ["-f", "-o", "json", "--no-pager", "-n", "0", f"MESSAGE_ID={CRASH_MESSAGE}"])

    def _crash_lines(self, p: QProcess) -> None:
        data = self._crash_tail + bytes(p.readAllStandardOutput())
        *lines, self._crash_tail = data.split(b"\n")
        for raw in lines:
            line = raw.decode("utf-8", "replace").strip()
            if not line or len(self._crash_jobs) > 3:
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if crash_of(entry) is None:
                continue
            job = QProcess(self)
            job.finished.connect(lambda *_a, j=job: self._crash_captured(j))
            self._crash_jobs.append(job)
            job.start("nice", ["-n", "10", sys.executable, str(apps_dir() / "huginn_crash.py"), "capture", "--journal", json.dumps(entry)])

    def _crash_captured(self, job: QProcess) -> None:
        out = bytes(job.readAllStandardOutput()).decode("utf-8", "replace").strip().splitlines()
        if job in self._crash_jobs:
            self._crash_jobs.remove(job)
        job.deleteLater()
        try:
            got = json.loads(out[-1]) if out else {}
        except ValueError:
            got = {}
        if not got.get("folder"):
            return                                            # (not a project's game, or nothing that could be read)
        folder, root = Path(got["folder"]), str(got.get("root") or "")
        acts = [("forge", "Open in Forge", lambda: self._open_forge(root, folder))] if root else []
        acts.append(("folder", "Show in Files", lambda: self._open_files(folder)))
        name = json.loads((folder / "report.json").read_text(encoding="utf-8")).get("app", "The game") if (folder / "report.json").is_file() else "The game"
        self._notify(f"{name} crashed", (got.get("headline") or "Crashed").replace("Crashed ", "", 1) + ". A crash report is in Documents › Bug Reports.", acts)

    # ------------------------------------------------------------------ shown or not
    def _setting(self) -> str:
        return str(getattr(self._settings, "gameTesting", "auto") or "auto") if self._settings is not None else "auto"

    @Slot()
    def lookAgain(self) -> None:
        """Whether the tools show, worked out again (the setting changed, or the game bar is opening)."""
        if self._demo:
            return
        on = ft.testing_on(self._setting())
        if on != self._tools_on:
            self._tools_on = on
            self.changed.emit()
            if on and getattr(self, "_crash_feed", 1) is None:
                self._watch_crashes()

    toolsOn = Property(bool, lambda self: self._tools_on, notify=changed)

    def _refused(self) -> bool:
        if self._setting() == "off":
            self._notify("Game testing tools are off", "Turn them on in Settings › Desktop › Game testing tools.", [])
            return True
        return False

    # ------------------------------------------------------------------ the frames
    def _want(self) -> None:
        need = bool(self._rec or self._ring_state or getattr(self._status, "gamePlaying", False))
        if need and not self._tick.isActive():
            self._tick.start()
        elif not need and self._tick.isActive():
            self._tick.stop()

    def _on_tick(self) -> None:
        if time.monotonic() - self._last >= 0.9:
            self.sample()
        if self._rec:
            self.changed.emit()                      # the run's clock

    @Slot(result=str)
    def sample(self) -> str:
        """The game stats (System.gameStats) with each window's frame-time graph (the last two seconds), its 1% low
        over the last ten, and what's being recorded or kept; the frames are kept as they pass. As JSON."""
        self._last = time.monotonic()
        if self._demo:
            data = self._demo_stats()
        else:
            try:
                data = json.loads(self._status.gameStats())
            except (ValueError, TypeError, AttributeError):
                data = {}
        rows = [r for r in (data.get("windows") or []) if isinstance(r, dict)]
        fresh = {}
        for row in rows:
            fresh[row.get("screen")] = self._keep.feed(row)
        self._keep.forget({r.get("screen") for r in rows})
        for row in rows:
            ten = self._keep.recent(row.get("screen"), 10)
            row["graph"] = ft.graph(self._keep.recent(row.get("screen"), 2.5), 150)
            row["low1"] = ft.summary(ten)["low1"] if len(ten) >= 30 else 0
            row.pop("gaps", None)
        if self._rec:
            self._record(rows, fresh, data)
        data["windows"] = rows
        self._stats = data
        self.statsChanged.emit()
        return json.dumps(data)

    stats = Property("QVariantMap", lambda self: self._stats, notify=statsChanged)

    @staticmethod
    def _demo_stats() -> dict:
        t = time.time()
        gaps = [16.6 + (0.6 if i % 7 else -0.4) for i in range(180)]
        gaps[96] = 41.0
        gaps[150] = 24.0
        return {"windows": [{"screen": "DP-1", "app": "Hollow Fjord", "full": True, "pid": 0, "fps": 60, "frameMs": 16.7, "worstMs": 41.0,
                             "seq": int(t * 60), "gaps": gaps}],
                "gpu": {"kind": "amd", "load": 87, "temp": 71, "hot": 84, "memUsed": 6.2, "memTotal": 16.0, "ghz": 2.41, "watts": 212},
                "cpu": {"load": 34, "temp": 62, "memUsed": 11.4, "memTotal": 32.0}}

    # ------------------------------------------------------------------ test runs
    recording = Property(bool, lambda self: bool(self._rec) or bool(self._demo_rec), notify=changed)
    recordSeconds = Property(int, lambda self: (int(time.time() - self._rec["started"]) if self._rec else self._demo_rec), notify=changed)
    recordApp = Property(str, lambda self: self._rec["app"] if self._rec else ("Hollow Fjord" if self._demo_rec else ""), notify=changed)
    recordScreen = Property(str, lambda self: self._rec["screen"] if self._rec else "", notify=changed)

    @Slot()
    def toggleRecording(self) -> None:
        if self._rec or self._demo_rec:
            self.stopRecording()
        else:
            self.startRecording()

    @Slot()
    def startRecording(self) -> None:
        if self._demo:
            self._demo_rec = 42
            self.changed.emit()
            return
        if self._rec or self._refused():
            return
        data = json.loads(self.sample())
        row = pick_row(data.get("windows") or [])
        if not row:
            self._notify("No game to record", "Start the game, then press Super+Alt+R, or Record a Test Run in the game bar (Super+G). "
                         "Frame times come from Sunna's own desktop.", [])
            return
        app = str(row.get("app") or "Game")
        gpu = (data.get("gpu") or {}).get("kind", "")
        try:
            writer = ft.RunWriter(ft.run_path(app), ft.system_line({"amd": "AMD", "nvidia": "NVIDIA", "intel": "Intel"}.get(gpu, gpu)))
        except OSError as err:
            self._notify("The test run couldn't start", f"Documents › Game Tests can't be written to ({err.strerror or err}).", [])
            return
        self._rec = {"writer": writer, "screen": row.get("screen"), "who": FrameKeeper.who(row), "pid": int(row.get("pid") or 0),
                     "app": app, "started": time.time()}
        self._want()
        self.changed.emit()

    def _record(self, rows: list, fresh: dict, data: dict) -> None:
        rec = self._rec
        row = next((r for r in rows if r.get("screen") == rec["screen"]), None)
        if row is not None and FrameKeeper.who(row) == rec["who"]:
            try:
                rec["writer"].add(fresh.get(rec["screen"]) or [], data)
            except OSError:
                self.stopRecording("The disk filled up, so the test run stopped early.")
                return
        if not pid_alive(rec["pid"]):
            self.stopRecording("The game closed, so the test run ended there.")
        elif time.time() - rec["started"] > 4 * 3600:
            self.stopRecording("Test runs stop by themselves after four hours.")

    @Slot()
    def stopRecording(self, why: str = "") -> None:
        if self._demo:
            self._demo_rec = 0
            self.changed.emit()
            return
        rec, self._rec = self._rec, None
        self._want()
        self.changed.emit()
        if not rec:
            return
        try:
            path = rec["writer"].finish()
        except OSError as err:
            self._notify("The test run wasn't saved", f"{err.strerror or err}.", [])
            return
        if not path or not path.name:
            self._notify("Nothing was recorded", "The game didn't draw a frame while it was recording." + (f" {why}" if why else ""), [])
            return
        s = ft.summary(rec["writer"].ms)
        self.lookAgain()
        self._notify(f"Test run of {rec['app']} saved", ft.describe(s) + ". In Documents › Game Tests." + (f" {why}" if why else ""),
                     [("show", "Open in Valhalla", lambda: self._open_valhalla(f"testing:runs:{path}")),
                      ("folder", "Show in Files", lambda: self._open_files(path.parent))])

    # ------------------------------------------------------------------ the last 30 seconds
    replay = Property(bool, lambda self: self._ring_state == "on", notify=changed)
    replayStarting = Property(bool, lambda self: self._ring_state == "starting", notify=changed)

    @staticmethod
    def ring_dir() -> Path:
        return RUNTIME / "replay"

    @Slot(bool)
    def setReplay(self, on: bool) -> None:
        if self._demo:
            self._ring_state = "on" if on else ""
            self.changed.emit()
            return
        if on and not self._ring and self._refused():
            return
        if on and not self._ring:
            d = self.ring_dir()
            self._clear_ring()
            d.mkdir(parents=True, exist_ok=True)
            p = QProcess(self)
            p.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
            p.readyRead.connect(lambda: self._ring_said(p))
            p.finished.connect(lambda *_: self._ring_done(p))
            self._ring, self._ring_state, self._ring_err = p, "starting", ""
            p.start(sys.executable, [str(apps_dir() / "huginn_screencast.py"), "--ring", str(d), "--seconds", str(REPLAY_SECONDS)])
        elif not on and self._ring:
            self._ring_state = ""
            self._ring.terminate()                       # GStreamer finishes the piece it's writing
            QTimer.singleShot(4000, lambda p=self._ring: p.kill() if p.state() != QProcess.ProcessState.NotRunning else None)
        self._want()
        self.changed.emit()

    def _ring_said(self, p: QProcess) -> None:
        for line in bytes(p.readAll()).decode("utf-8", "replace").splitlines():
            if line.startswith("STARTED"):
                self._ring_state = "on"
                self.changed.emit()
            elif line.startswith("ERROR:"):
                self._ring_err = line[6:].strip()

    def _ring_done(self, p: QProcess) -> None:
        if p is not self._ring:
            return
        lost = self._ring_state != ""                 # it stopped without being asked
        self._ring, self._ring_state = None, ""
        p.deleteLater()
        self._clear_ring()
        self._want()
        self.changed.emit()
        if lost:
            why = getattr(self, "_ring_err", "") or "The screen recording stopped."
            self._notify("The last 30 seconds aren't being kept", why[:1].upper() + why[1:], [])

    def _clear_ring(self) -> None:
        d = self.ring_dir()
        if d.is_dir():
            for f in d.glob("part*"):                       # only the pieces it writes
                if f.suffix in (".webm", ".mkv"):
                    f.unlink(missing_ok=True)

    # ------------------------------------------------------------------ a bug report
    capturing = Property(bool, lambda self: self._capture is not None, notify=changed)

    @Slot()
    def captureBug(self) -> None:
        if self._capture is not None or self._demo or self._refused():
            return
        data = json.loads(self.sample())
        row = pick_row(data.get("windows") or [], self._rec["screen"] if self._rec else "") or {}
        app = str(row.get("app") or "") or str((getattr(self._status, "active", None) or {}).get("name", "")) or "Desktop"
        screen = str(row.get("screen") or "")
        RUNTIME.mkdir(parents=True, exist_ok=True)
        frames = RUNTIME / f"bug-frames-{os.getpid()}-{int(time.time() * 1000)}.json"
        try:
            frames.write_text(json.dumps({"ms": self._keep.recent(screen, REPLAY_SECONDS) if screen else [],
                                          "gpu": data.get("gpu") or {}, "cpu": data.get("cpu") or {}}), encoding="utf-8")
        except OSError:
            frames = Path()
        argv = [str(apps_dir() / "huginn_bugcapture.py"), "--app", app, "--pid", str(int(row.get("pid") or 0)), "--screen", screen]
        if frames.name:
            argv += ["--frames", str(frames)]
        if self._ring_state == "on":
            argv += ["--ring", str(self.ring_dir()), "--seconds", str(REPLAY_SECONDS)]
        p = QProcess(self)
        p.finished.connect(lambda *_: self._captured(p, frames))
        self._capture = p
        p.start(sys.executable, argv)
        try:
            self._status.playEffect("capture")
        except Exception:                               # noqa: BLE001  (a capture without its click is still a capture)
            pass
        self.changed.emit()

    def _captured(self, p: QProcess, frames: Path) -> None:
        out = bytes(p.readAllStandardOutput()).decode("utf-8", "replace").strip().splitlines()
        err = bytes(p.readAllStandardError()).decode("utf-8", "replace").strip().splitlines()
        self._capture = None
        p.deleteLater()
        if frames.name:
            frames.unlink(missing_ok=True)
        self.changed.emit()
        try:
            got = json.loads(out[-1]) if out else {}
        except ValueError:
            got = {}
        if not got.get("folder"):
            why = next((line[6:].strip() for line in out + err if line.startswith("ERROR:")), "") or "Something went wrong while it was being put together."
            self._notify("The bug report wasn't saved", why, [])
            return
        folder = Path(got["folder"])
        self.lookAgain()
        bits = []
        if got.get("clip"):
            bits.append(f"the last {got.get('seconds', REPLAY_SECONDS)} seconds")
        if got.get("picture"):
            bits.append("a picture of the screen")
        if got.get("logs"):
            bits.append(f"{got['logs']} log" + ("" if got["logs"] == 1 else "s"))
        bits.append("this computer's details")
        body = f"{got.get('app') or 'The game'}: " + ", ".join(bits[:-1]) + (" and " if len(bits) > 1 else "") + bits[-1] + ". In Documents › Bug Reports."
        project = str(got.get("project") or "")
        acts = [("show", "Add a Note", lambda: self._open_valhalla(f"testing:bugs:{folder}")),
                ("folder", "Show in Files", lambda: self._open_files(folder))]
        if project:                                           # a game run from its project: the report opens beside its code
            acts.insert(0, ("forge", "Open in Forge", lambda: self._open_forge(project, folder)))
        self._notify("Bug captured", body, acts)

    # ------------------------------------------------------------------ banners and opening things
    def _notify(self, summary: str, body: str, actions: list) -> None:
        if self._demo or not getattr(self._status, "sb", None):
            return
        bus = self._status.sb
        if not self._listen:
            self._listen = bus.signal_subscribe("org.freedesktop.Notifications", "org.freedesktop.Notifications", "ActionInvoked",
                                                "/org/freedesktop/Notifications", None, Gio.DBusSignalFlags.NONE, self._action)
        keys = []
        for key, label, _fn in actions:
            keys += [key, label]
        if actions:
            keys += ["default", actions[0][1]]
        handlers = {key: fn for key, _label, fn in actions}
        if actions:
            handlers["default"] = actions[0][2]

        def sent(conn, res):
            try:
                nid = conn.call_finish(res).unpack()[0]
            except GLib.Error:
                return
            if handlers:
                self._notes[nid] = handlers
                while len(self._notes) > 20:
                    self._notes.pop(next(iter(self._notes)))
        bus.call("org.freedesktop.Notifications", "/org/freedesktop/Notifications", "org.freedesktop.Notifications", "Notify",
                 GLib.Variant("(susssasa{sv}i)", ("Valhalla", 0, "huginn-games", summary, body, keys, {"desktop-entry": GLib.Variant("s", "huginn-games")}, 0)),
                 None, Gio.DBusCallFlags.NONE, 3000, None, sent)

    def _action(self, conn, sender, path, iface, signal, params) -> None:
        nid, key = params.unpack()
        fn = (self._notes.get(nid) or {}).get(key)
        if fn:
            fn()

    @staticmethod
    def _open_valhalla(page: str) -> None:
        import subprocess
        subprocess.Popen([sys.executable, str(apps_dir() / "huginn_app.py"), "games", "--page", page],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    @staticmethod
    def _open_forge(project: str, folder: Path) -> None:
        """Forge, with the game's project and the bug report open beside its code (an open Forge takes it)."""
        import subprocess
        subprocess.Popen([sys.executable, str(apps_dir() / "huginn_app.py"), "code", project, "--page", f"bug:{folder}"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    @staticmethod
    def _open_files(folder: Path) -> None:
        import subprocess
        opener = shutil.which("xdg-open")
        if opener:
            subprocess.Popen([opener, str(folder)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
