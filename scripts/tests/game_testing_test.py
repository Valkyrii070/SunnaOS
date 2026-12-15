#!/usr/bin/env python3
"""Game testing tools: frame times kept and recorded as test runs, bug reports from one key, the screen's last 30
seconds, Windows builds run through Proton, and Valhalla's Testing page.

Proton here is a stand-in (a `proton` script in a made-up Steam folder) that writes a Proton-style log, prints a game's
output and then stays up, exits or crashes as told; the compositor's frame reports are made up the way frames.rs
writes them. The screen's last 30 seconds use the real GStreamer pipeline, fed a test picture.
Usage: game_testing_test.py <kit root>   (not as root)"""
import json, os, signal, subprocess, sys, tempfile, threading, time, zipfile
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("not as root")
UI = len(sys.argv) > 2 and sys.argv[2] == "ui"
home = sys.argv[3] if UI else tempfile.mkdtemp(prefix="gametest-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache", XDG_DATA_HOME=home + "/data",
                  XDG_RUNTIME_DIR=home + "/run", QT_QPA_PLATFORM="offscreen", HUGINN_SHOT_DELAY="900000", USER="astrid", LOGNAME="astrid")
os.makedirs(home + "/run", mode=0o700, exist_ok=True)
os.makedirs(home + "/bin", exist_ok=True)
os.environ["PATH"] = home + "/bin:" + os.environ.get("PATH", "/usr/bin:/bin")       # (the stand-in gamescope)
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
sys.path[:0] = [SRC + "/apps", SRC + "/shell"]
passed = failed = 0


def ok(what, cond, extra=""):
    global passed, failed
    passed, failed = (passed + 1, failed) if cond else (passed, failed + 1)
    print("ok  " if cond else "FAIL", what, "" if cond else str(extra)[:600], flush=True)


# =============================================================================== the window (a run of its own)
if UI:
    from PySide6.QtCore import QTimer, QEventLoop
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlExpression, qmlContext
    import huginn_app as ha

    def settle(ms):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    class Engine(ha.QQmlApplicationEngine):
        def load(self, *a):
            self.warnings.connect(lambda ws: [print("WARN", w.toString(), flush=True) for w in ws])
            super().load(*a)
            QTimer.singleShot(1500, lambda: check(self))

    def check(engine):
        try:
            check_(engine)
        except Exception as err:                         # noqa: BLE001
            ok("the window's checks ran to the end", False, repr(err))
        QGuiApplication.instance().quit()

    def check_(engine):
        roots = engine.rootObjects()
        ok("Valhalla opened on its Testing page", bool(roots))
        if not roots:
            QGuiApplication.instance().quit()
            return
        root = roots[0]
        from PySide6.QtQuick import QQuickItem
        page = root.findChild(QQuickItem, "testingPage")

        def ev(code, on=None):
            obj = on or root
            x = QQmlExpression(qmlContext(obj), obj, code)
            v = x.evaluate()
            v = v[0] if isinstance(v, tuple) else v
            if x.hasError():
                print("ERR", code, x.error().toString(), flush=True)
            return v

        inner = page.findChild(QQuickItem, "runsPage") if page else None

        def evp(code):                                 # inside GameTesting.qml, where its own ids are
            return ev(code, inner)
        settle(1500)                                   # (the runs are summed up on a thread)
        ok("Valhalla's Testing button, for someone who makes games here", ev("Backend.testingOn") is True)
        ok("the Testing page shows, the shelf doesn't", ev("win.testing && testingPage.visible && !stage.visible") is True, (ev("win.testing"), ev("testingPage.visible"), ev("stage.visible")))
        ok("both runs listed, newest first", ev("Backend.testing.runs.length") == 2 and ev("Backend.testing.runs[0].name") == "Hollow Fjord", ev("JSON.stringify(Backend.testing.runs.map(function(r){return r.name}))"))
        ok("the newest picked, with its frame times to draw", ev("Backend.testing.run.path === Backend.testing.runs[0].path && Backend.testing.run.graph.length > 100"), ev("Backend.testing.run.path"))
        ok("its figures: 60 a second, a hitch", ev("Math.round(Backend.testing.run.fps)") == 60 and ev("Backend.testing.run.hitches") == 1, ev("JSON.stringify(Backend.testing.run)")[:300])
        ev("Backend.testing.compareWith(Backend.testing.runs[1].path)")
        settle(300)
        ok("compared with the older run: the frame rate went up", ev("Backend.testing.comparison.filter(function(c){return c.key==='fps'})[0].better") is True,
           ev("JSON.stringify(Backend.testing.comparison)"))
        ok("the tiles say against what", "vs " in str(evp("runsPage.vsWords('fps', '')")), evp("runsPage.vsWords('fps', '')"))
        ev("testingPage.tab = 'bugs'")
        settle(300)
        ok("the bug report listed, its note shown", ev("Backend.testing.bugs.length") == 1 and evp("noteBox.many") == "The bridge falls away.",
           (ev("JSON.stringify(Backend.testing.bugs.map(function(b){return b.path}))"), evp("noteBox.many")))
        ok("its logs and picture there", ev("testingPage.bug.logs.length") == 2 and str(ev("testingPage.bug.picture")).startswith("file:"),
           (ev("testingPage.bug.logs.length"), ev("testingPage.bug.picture")))
        evp("noteBox.many = 'The bridge falls away after the second checkpoint.'")
        evp("tt.setNote(tp.bug.path, noteBox.many)")
        settle(300)
        folder = Path(ev("testingPage.bug.path"))
        z = zipfile.ZipFile(str(folder) + ".zip")
        ok("the note saved, and in the .zip made again", (folder / "note.txt").read_text().strip().endswith("second checkpoint.")
           and any(n.endswith("/note.txt") for n in z.namelist()), z.namelist())
        ev("testingPage.tab = 'builds'")
        settle(300)
        ok("the Windows build listed with its run", ev("Backend.testing.builds.length") == 1 and ev("testingPage.build.runs[0].outcome") == "passed",
           ev("JSON.stringify(Backend.testing.builds)")[:400])
        ok("the stand-in Proton offered", ev("Backend.testing.protons.length") == 1 and "Proton" in str(ev("Backend.testing.protons[0].name")))
        ev("Backend.testing.test(testingPage.build.exe, '', true, 2)")
        settle(400)
        ok("a test runs, and says what it's doing", evp("buildsPage.busy") is True and evp("buildsPage.t.lines !== undefined"))
        for _ in range(40):
            settle(300)
            if not evp("buildsPage.busy"):
                break
        ok("…and ends: passed, in a fresh prefix", ev("testingPage.build.runs[0].outcome") == "passed" and ev("testingPage.build.runs[0].fresh") is True,
           ev("JSON.stringify(testingPage.build.runs[0])"))
        # the Steam Deck page
        ev("testingPage.tab = 'deck'")
        settle(300)
        names = ev("JSON.stringify(Backend.testing.deckBuilds.map(function(b){return b.name}))")
        ok("Steam Deck: the Windows build and the Linux one run as a Deck", "Atelier" in str(names) and "Tidewalk" in str(names), names)
        ev("testingPage.deckPicked = Backend.testing.deckBuilds.filter(function(b){return b.name === 'Tidewalk'})[0].id")
        settle(200)
        ok("…the Linux build needs no Proton, and its fit is worked out", evp("deckPage.b.groups[3].checks[0].value") == "yes"
           and evp("deckPage.b.groups[1].checks[0].value") == "yes", evp("JSON.stringify(deckPage.b.groups)")[:500])
        evp("tt.setAnswer(deckPage.b.id, 'input.glyphs', 'no')")
        settle(200)
        ok("an answer kept, and the verdict follows it", evp("deckPage.b.verdict.kind") == "playable" and evp("deckPage.b.groups[0].checks[1].mine") is True,
           evp("JSON.stringify(deckPage.b.verdict)"))
        evp("tt.copyChecklist(deckPage.b.id)")
        clip = QGuiApplication.clipboard().text()
        ok("Copy the Checklist: Markdown to paste", clip.startswith("# Steam Deck checklist: Tidewalk") and "- [ ] ✗ On-screen buttons are the controller's" in clip, clip[:300])
        evp("tt.deckRun(deckPage.b.id, 'oled', 45, true, false)")
        settle(500)
        ok("Run as a Steam Deck from here: running", evp("deckPage.busy") is True)
        for _ in range(40):
            settle(300)
            if not evp("deckPage.busy"):
                break
        ok("…and its run kept: the OLED at 45, with FSR", evp("deckPage.b.runs[0].model") == "oled" and evp("deckPage.b.runs[0].fps") == 45
           and evp("deckPage.b.runs[0].fsr") is True and evp("deckPage.b.runs[0].outcome") == "closed", evp("JSON.stringify(deckPage.b.runs[0])"))
        QGuiApplication.instance().quit()

    ha.QQmlApplicationEngine = Engine
    sys.argv = ["huginn_app.py", "games", "--page", "testing"]
    try:
        ha.main()
    except SystemExit:
        pass
    print(f"{passed} passed, {failed} failed")
    sys.exit(0)


import huginn_frametimes as ft  # noqa: E402

# =============================================================================== frame times
ms = [16.7] * 590 + [50.0] * 10                      # ten seconds at 60, ten frames three times as long
s = ft.summary(ms)
ok("summary: frames and seconds", s["frames"] == 600 and abs(s["seconds"] - 10.4) < 0.1, s)
ok("summary: the average and the lows", abs(s["fps"] - 58.0) < 0.2 and s["low1"] == 20.0 and s["low01"] == 20.0 and s["median"] == 16.7, s)
ok("summary: ten hitches", s["hitches"] == 10 and s["worst"] == 50.0, s)
ok("exactly 1% slow: the 1% low is still the usual rate", ft.summary([16.7] * 594 + [50.0] * 6)["low1"] == 59.9)
ok("a gap of more than two seconds isn't a frame", ft.summary(ms + [5000.0])["frames"] == 600)
g = ft.graph([10.0] * 1000 + [80.0] + [10.0] * 999, 200)
ok("the graph thins frames without losing a hitch", len(g) == 200 and max(g) == 80.0 and g.count(80.0) == 1, (len(g), max(g)))
c = {r["key"]: r for r in ft.compare({"fps": 50, "low1": 40, "low01": 30, "median": 20, "worst": 60, "hitchesPerMin": 4},
                                     {"fps": 60, "low1": 30, "low01": 30, "median": 16.7, "worst": 70, "hitchesPerMin": 1})}
ok("comparing: what's better and what's worse", c["fps"]["better"] is True and c["fps"]["change"] == 20.0 and c["low1"]["better"] is False
   and c["low01"]["better"] is None and c["median"]["better"] is True and c["worst"]["better"] is False and c["hitchesPerMin"]["better"] is True, c)
runs = Path(home) / "Documents/Game Tests"
w = ft.RunWriter(ft.run_path("Hollow Fjord: Act 1", 1764850000, runs), ft.system_line("AMD"))
ok("a run being recorded is a .part", w.part.exists() and not w.path.exists() and ":" not in w.path.name, w.path.name)
w.add([16.7] * 300 + [40.0] + [16.7] * 299, {"gpu": {"load": 88, "temp": 70, "ghz": 2.4, "memUsed": 6.1, "watts": 200}, "cpu": {"load": 30, "temp": 60, "memUsed": 9.5}})
saved = w.finish()
back = ft.read_run(saved)
ok("a run read back: every frame, the readings, the computer", len(back["ms"]) == 600 and back["gpuLoad"] == 88 and back["gpuTemp"] == 70 and back["vram"] == 6.1
   and back["system"].get("gpu") == "AMD", {k: v for k, v in back.items() if k != "ms"})
lines = saved.read_text().splitlines()
ok("…in MangoHud's columns", lines[0].startswith("os,cpu,gpu") and lines[2].startswith("fps,frametime,cpu_load,gpu_load") and lines[3].split(",")[1] == "16.7"
   and lines[-1].split(",")[-1] == str(int(round(sum([16.7] * 300 + [40.0] + [16.7] * 299) * 1e6))), lines[:4] + lines[-1:])
mango = Path(home) / "mango.csv"
mango.write_text("os,cpu,gpu,ram,kernel,driver,cpuscheduler\nArch,Ryzen,RX 6800,32000000,6.12,Mesa 25,\n"
                 "fps,frametime,cpu_load,gpu_load,cpu_temp,gpu_temp,gpu_core_clock,gpu_mem_clock,gpu_vram_used,gpu_power,ram_used,swap_used,process_rss,elapsed\n"
                 + "".join(f"{1000 / 7:.1f},7.0,20,95,55,71,2400,1000,9.1,240,12.0,0,2.1,{(i + 1) * 7000000}\n" for i in range(1000)))
mb = ft.read_run(mango)
ok("a log MangoHud wrote reads too", len(mb["ms"]) == 1000 and mb["gpuLoad"] == 95 and mb["system"]["gpu"] == "RX 6800")
try:
    bad = Path(home) / "not-a-run.csv"
    bad.write_text("name,price\nbread,2\n")
    ft.read_run(bad)
    ok("a csv that isn't frame times is refused", False)
except ValueError:
    ok("a csv that isn't frame times is refused", True)
player = Path(home) / "player"
player.mkdir()
ok("testing tools: on and off as set; automatic, not for a player", ft.testing_on("on", player) and not ft.testing_on("off", player) and not ft.testing_on("auto", player))
(player / ".local/share/huginn/godot/4.5-stable").mkdir(parents=True)
maker1 = ft.testing_on("auto", player)
for d in ((player / ".local/share/huginn/godot/4.5-stable"), (player / ".local/share/huginn/godot")):
    d.rmdir()
(player / ".config/huginn").mkdir(parents=True)
(player / ".config/huginn/code-build.json").write_text('{"unreal": "/opt/UnrealEngine"}')
maker2 = ft.testing_on("auto", player)
(player / ".config/huginn/code-build.json").write_text("{}")
(player / "Projects/Fjord").mkdir(parents=True)
(player / "Projects/Fjord/project.godot").write_text("")
(player / ".local/share/huginn/code.json").write_text(json.dumps({"recent": [str(player / "Projects/Fjord")]}))
maker3 = ft.testing_on("auto", player)
(player / ".local/share/huginn/code.json").write_text("{}")
(player / "Documents/Bug Reports/x").mkdir(parents=True)
maker4 = ft.testing_on("auto", player)
ok("…automatic: on with Godot from Godot Manager, Unreal in Forge, a Godot project, or a bug report made", maker1 and maker2 and maker3 and maker4, (maker1, maker2, maker3, maker4))
ok("a run in a line", ft.describe(ft.summary([16.7] * 3600)) == "1 min · 59.9 fps on average · 1% low 59.9", ft.describe(ft.summary([16.7] * 3600)))

# =============================================================================== the frames, kept as they come (huginn_gametest)
import huginn_gametest as gt  # noqa: E402
keep = gt.FrameKeeper()
row = {"screen": "DP-1", "app": "Fjord", "pid": 4242, "seq": 100, "gaps": [16.0] * 99}
first = keep.feed(row)
again = keep.feed(dict(row, seq=130, gaps=[16.0] * 69 + [20.0] * 30))
ok("the first report's frames taken, then only the new ones", len(first) == 99 and again == [20.0] * 30, (len(first), len(again)))
ok("the same report twice adds nothing", keep.feed(dict(row, seq=130, gaps=[16.0] * 69 + [20.0] * 30)) == [])
other = keep.feed(dict(row, pid=5555, seq=40, gaps=[10.0] * 39))
ok("another game on that screen starts afresh", len(other) == 39 and keep.recent("DP-1", 60) == [10.0] * 39)
ok("the last half second, from the end", keep.recent("DP-1", 0.1) == [10.0] * 10, keep.recent("DP-1", 0.1))
ok("the game's row: the screen a window fills", gt.pick_row([{"screen": "A", "app": "x"}, {"screen": "B", "app": "y", "full": True}])["screen"] == "B")


class FakeStatus:
    """The shell's System: gameStats() as frames.rs reports them, a frame every 16 ms of the fake clock."""
    gamePlaying = False
    sb = None

    def __init__(self, pid):
        self.pid, self.seq, self.on = pid, 0, True

    def gameStats(self):
        if not self.on:
            return json.dumps({"windows": [], "gpu": {}, "cpu": {}})
        self.seq += 60
        gaps = [16.0] * min(self.seq - 1, 180)
        return json.dumps({"windows": [{"screen": "DP-1", "app": "Hollow Fjord", "full": True, "pid": self.pid, "fps": 60, "frameMs": 16.0, "worstMs": 16.0,
                                        "seq": self.seq, "gaps": gaps}], "gpu": {"kind": "amd", "load": 80, "temp": 65}, "cpu": {"load": 20}})

    def playEffect(self, kind):
        pass


from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer  # noqa: E402,F811  (the window's run has its own)
app = QCoreApplication.instance() or QCoreApplication(sys.argv)


def settle(ms_):  # noqa: F811
    loop = QEventLoop()
    QTimer.singleShot(ms_, loop.quit)
    loop.exec()


game = subprocess.Popen(["sleep", "60"])
status = FakeStatus(game.pid)
t = gt.GameTest(status)
first = json.loads(t.sample())
ok("the stats carry a frame-time graph, and no raw gaps", "graph" in first["windows"][0] and "gaps" not in first["windows"][0] and len(first["windows"][0]["graph"]) > 50)
t.startRecording()
ok("recording: the game in front, on its screen", t.recording and t.recordApp == "Hollow Fjord" and t.recordScreen == "DP-1")
for _ in range(5):
    t.sample()
part = next(runs.glob("Hollow Fjord *.csv.part"), None)
ok("…written as it goes", part is not None and part.stat().st_size > 0)
t.stopRecording()
done = sorted(runs.glob("Hollow Fjord 2*.csv"))
got = ft.read_run(done[-1]) if done else {"ms": []}
ok("stopped: the run saved, every frame once", len(done) == 1 and len(got["ms"]) == 300 and not t.recording, (done, len(got["ms"])))
t.startRecording()
t.sample()
game.kill()
game.wait()
t.sample()
ok("the game closing ends the run", not t.recording and len(sorted(runs.glob("Hollow Fjord 2*.csv"))) >= 1)
status.on = False
t.startRecording()
ok("nothing to record without a game", not t.recording)


class Off:
    gameTesting = "off"


status.on = True
off = gt.GameTest(status, settings=Off())
off.startRecording()
ok("the tools turned off: hidden, and the keys don't record", off.toolsOn is False and not off.recording)

# =============================================================================== the screen's last seconds (the real pipeline)
import huginn_screencast as sc  # noqa: E402
import huginn_bugcapture as bc  # noqa: E402
ring = Path(home) / "run/huginn/replay"
ring.mkdir(parents=True)
argv = sc.ring_pipeline(["videotestsrc", "is-live=true", "pattern=ball", "!", "video/x-raw,width=1280,height=720,framerate=60/1"], str(ring), 5)
gst = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
seen = set()
for _ in range(40):                                    # (a slow computer takes a while to start it)
    time.sleep(1)
    seen |= {p.name for p in ring.glob("part*.webm")}
newest = max(ring.glob("part*.webm"), key=lambda p: p.stat().st_mtime, default=None)
ok("kept in a few short pieces, written over in turn", seen == {"part00000.webm", "part00001.webm", "part00002.webm"} and newest is not None
   and newest.stat().st_mtime > time.time() - 8, (sorted(seen), newest, time.time() - newest.stat().st_mtime if newest else None))
clipdir = Path(home) / "clips"
clipdir.mkdir()


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_name,codec_type,height", "-of", "json", str(path)], capture_output=True, text=True)
    info = json.loads(r.stdout or "{}")
    return float(info.get("format", {}).get("duration", 0)), {st["codec_type"]: st for st in info.get("streams", [])}


name = bc.join_clip(ring, 5, clipdir)
dur, streams = probe(clipdir / name) if name else (0, {})
ok("VP8 pieces joined, the last seconds made an H.264 MP4 at 720p", name == "clip.mp4" and 4.5 <= dur <= 11 and streams.get("video", {}).get("codec_name") == "h264"
   and streams["video"]["height"] == 720, (name, dur, streams))
ok("…and nothing of the work left beside it", sorted(p.name for p in clipdir.iterdir()) == ["clip.mp4"], list(clipdir.iterdir()))
gst.send_signal(signal.SIGINT)
gst.wait(timeout=15)

# H.264 pieces, as the graphics card's encoder or x264 write them (made here with FFmpeg: the image has neither for GStreamer)
ring264 = Path(home) / "ring264"
ring264.mkdir()
for i in range(3):
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc2=size=1280x720:rate=30:duration=5", "-f", "lavfi", "-i", "sine=frequency=440:duration=5",
                    "-c:v", "libx264", "-preset", "ultrafast", "-g", "150", "-c:a", "libopus", "-shortest", str(ring264 / f"part0000{i}.mkv")], check=True)
    os.utime(ring264 / f"part0000{i}.mkv", (time.time() - 30 + i * 5, time.time() - 30 + i * 5))
os.utime(ring264 / "part00000.mkv", None)                 # the one written over most lately is the newest, whatever its name
clip264 = Path(home) / "clips264"
clip264.mkdir()
name = bc.join_clip(ring264, 10, clip264)
dur, streams = probe(clip264 / name) if name else (0, {})
ok("H.264 pieces: copied into the MP4, the sound made AAC", name == "clip.mp4" and 9 <= dur <= 15.5 and streams.get("video", {}).get("codec_name") == "h264"
   and streams.get("audio", {}).get("codec_name") == "aac", (name, dur, streams))

ok("the ring's encoders: the graphics card's, then x264, then VP8", sc.ring_encoders(lambda e: True) == ["vah264enc", "vah264lpenc", "x264enc", "vp8enc"]
   and sc.ring_encoders(lambda e: e in ("x264enc",)) == ["x264enc", "vp8enc"] and sc.ring_encoders(lambda e: e == "vah264enc") == ["vp8enc"])
va = sc.ring_pipeline(["videotestsrc"], "/r", 30, True, "vah264enc")
ok("…the graphics card's: NV12 in, Matroska pieces, eight of them", "vah264enc" in va and "h264parse" in va and "muxer-factory=matroskamux" in va
   and "location=/r/part%05d.mkv" in va and "max-files=8" in va and any("format=NV12" in w for w in va) and "mux.audio_0" in va, va)
(Path(home) / "ring-try").mkdir()
started, enc = sc.ring_start(["videotestsrc", "is-live=true", "!", "video/x-raw,width=640,height=360,framerate=30/1"], str(Path(home) / "ring-try"), 10, False,
                             ["vah264enc", "vp8enc"], settle=2.0, say=lambda x: None)
ok("an encoder that won't start: the next one is used", started is not None and enc == "vp8enc" and started.poll() is None, enc)
if started:
    started.send_signal(signal.SIGINT)
    started.wait(timeout=15)

# =============================================================================== a bug report
pfx = Path(home) / "prefixes/fjord/pfx"
ue_log = pfx / "drive_c/users/steamuser/AppData/Local/HollowFjord/Saved/Logs/HollowFjord.log"
ue_log.parent.mkdir(parents=True)
old_log = pfx / "drive_c/users/steamuser/AppData/Local/HollowFjord/Saved/Logs/HollowFjord-backup-2026.11.01.log"
old_log.write_text("an old run\n")
os.utime(old_log, (time.time() - 86400 * 30, time.time() - 86400 * 30))
proton_log = Path(home) / "steam-1234567.log"
proton_log.write_text("before the game\n")
os.utime(proton_log, (time.time() - 86400, time.time() - 86400))
env = dict(os.environ, WINEPREFIX=str(pfx), SteamAppId="1234567", PROTONPATH="/home/astrid/.steam/steam/compatibilitytools.d/GE-Proton10-25")
gamep = subprocess.Popen(["sleep", "120"], env=env, cwd=home)
time.sleep(1.2)
ue_log.write_text("LogInit: Display: Starting Game.\nLogWorld: Bringing World /Game/Maps/North up for play\n" + "x" * 3_000_000 + "\nLogTemp: astrid's save loaded\n")
proton_log.write_text("12.3:0024:err:module:import_dll Library d3dx9_43.dll not found\n")
info = bc.process_info(gamep.pid)
ok("the game's process: its prefix, Steam app and Proton", info["env"].get("WINEPREFIX") == str(pfx) and info["env"].get("SteamAppId") == "1234567"
   and bc.proton_of(info) == "GE-Proton10-25" and info["started"] > time.time() - 30, info)
logs = bc.find_logs(info)
ok("its logs written since it started, not older ones", ue_log in logs and proton_log in logs and old_log not in logs, logs)
ok("a long log: its last part", bc.tail(ue_log).startswith("[the start is left out") and len(bc.tail(ue_log)) <= bc.LOG_TAIL + 100)
ok("graphics cards picked out of lspci", bc.graphics_devices("00:02.0 VGA compatible controller [0300]: Intel\n\tKernel driver in use: i915\n00:1f.3 Audio device [0403]: x\n") ==
   ["00:02.0 VGA compatible controller [0300]: Intel\n\tKernel driver in use: i915"])


def grab(png, screen):                               # a real (tiny) PNG, as huginn_capture would write
    import struct, zlib
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    raw = b"".join(b"\x00" + bytes([40, 80, 120]) * 16 for _ in range(9))
    Path(png).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 16, 9, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    return ""


import huginn_report as hr  # noqa: E402
frames = {"ms": [16.7] * 1700 + [45.0], "gpu": {"load": 91, "temp": 77, "memUsed": 7.0, "memTotal": 16.0}, "cpu": {"load": 40}}
got = bc.capture("Hollow Fjord", gamep.pid, "DP-1", frames, str(ring), 5, base=Path(home) / "Documents/Bug Reports", grab=grab, scrub=hr.Scrubber(["Fjordheim-Wifi"]))
folder = Path(got["folder"])
names = sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file())
ok("a bug report: picture, clip, frame times, logs, system, report", {"screen.png", "clip.mp4", "frame-times.csv", "system.txt", "report.json"} <= set(names)
   and got["logs"] == 2 and got["clip"] and got["picture"], names)
system = (folder / "system.txt").read_text()
ok("system.txt: the game, how it ran, the frames", "Hollow Fjord" in system and "GE-Proton10-25" in system and "Steam app: 1234567" in system
   and "1% low" in system and "91% busy" in system, system[:800])
ok("your login name kept out of the logs", "astrid" not in (folder / "logs/HollowFjord.log").read_text() and "user's save loaded" in (folder / "logs/HollowFjord.log").read_text())
rep = json.loads((folder / "report.json").read_text())
ok("report.json for Valhalla", rep["app"] == "Hollow Fjord" and rep["clip"] == "clip.mp4" and rep["frames"]["hitches"] == 1 and rep["proton"] == "GE-Proton10-25", rep)
zf = zipfile.ZipFile(got["zip"])
ok("…and a .zip of it all beside the folder", Path(got["zip"]).parent == folder.parent and f"{folder.name}/logs/HollowFjord.log" in zf.namelist()
   and f"{folder.name}/clip.mp4" in zf.namelist(), zf.namelist()[:10])
again = bc.capture("Hollow Fjord", 0, "", {}, "", 30, base=Path(home) / "Documents/Bug Reports", grab=lambda p, s: "no compositor", now=float(rep["when"]),
                   scrub=lambda x: x)
ok("a second one the same second gets its own folder; no clip, no picture said so", again["folder"] != got["folder"] and not again["clip"] and not again["picture"], again)
gamep.kill()
gamep.wait()

# =============================================================================== the shell's key, through its own process
fake2 = subprocess.Popen(["sleep", "60"])
st2 = FakeStatus(fake2.pid)
t2 = gt.GameTest(st2)
t2.sample()
t2._ring_state = "on"                                  # (the pieces made above are still there)
t2.captureBug()
ok("Super+Alt+B: captured apart from the shell", t2.capturing)
for _ in range(120):
    settle(250)
    if not t2.capturing:
        break
made = sorted((Path(home) / "Documents/Bug Reports").glob("Hollow Fjord */report.json"))
ok("…a third report, with the frames the shell kept and the clip", not t2.capturing and len(made) == 3
   and json.loads(made[-1].read_text()).get("clip") == "clip.mp4" and (made[-1].parent / "frame-times.csv").is_file(), [str(m) for m in made])
fake2.kill()
fake2.wait()

# =============================================================================== Windows builds through Proton
import huginn_protontest as pt  # noqa: E402
steam = Path(home) / ".local/share/Steam"
(steam / "steamapps").mkdir(parents=True)
pdir = steam / "compatibilitytools.d/Proton-Stand-In"
pdir.mkdir(parents=True)
(pdir / "proton").write_text("""#!/usr/bin/env python3
import os, sys, time, signal
logdir = os.environ.get("PROTON_LOG_DIR") or os.path.expanduser("~")
mode = open(os.path.join(os.path.dirname(sys.argv[-1]), "mode.txt")).read().strip()
pfx = os.environ["STEAM_COMPAT_DATA_PATH"]
os.makedirs(os.path.join(pfx, "pfx/drive_c"), exist_ok=True)
with open(os.path.join(logdir, "steam-default.log"), "w") as f:
    f.write("Proton: " + sys.argv[-1] + "\\n")
    if mode in ("dll", "crash"):
        f.write('0024:err:module:import_dll Library d3dcompiler_43.dll (which is needed by L"Z:\\\\games\\\\Atelier.exe") not found\\n')
    if mode == "crash":
        f.write("wine: Unhandled page fault on read access to 0000000000000010 at address 00000001400123AB (thread 0124)\\n")
print("info: DXVK: v2.5", flush=True)
if mode == "crash":
    sys.exit(5)
if mode == "quit":
    sys.exit(0)
signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
time.sleep(600)
""")
(pdir / "proton").chmod(0o755)
found = pt.protons()
ok("the Protons in Steam's folders", len(found) == 1 and found[0]["name"] == "Proton-Stand-In", found)
proj = Path(home) / "Projects/Atelier"
(proj / "build/windows").mkdir(parents=True)
(proj / "project.godot").write_text("config_version=5\n[application]\nconfig/name=\"Atelier\"\n")
(proj / "export_presets.cfg").write_text('[preset.0]\nname="Windows Desktop"\nplatform="Windows Desktop"\nexport_path="build/windows/Atelier.exe"\n'
                                         '[preset.1]\nname="Linux"\nplatform="Linux"\nexport_path="build/linux/Atelier.x86_64"\n'
                                         '[preset.2]\nname="Windows Demo"\nplatform="Windows Desktop"\nexport_path="build/demo/AtelierDemo.exe"\n')
exe = proj / "build/windows/Atelier.exe"
exe.write_bytes(b"MZ")
(proj / "build/windows/UnityCrashHandler64.exe").write_bytes(b"MZ")
(proj / "Saved/StagedBuilds/Windows/Engine/Binaries/Win64").mkdir(parents=True)
(proj / "Saved/StagedBuilds/Windows/HollowFjord.exe").write_bytes(b"MZ")
(proj / "Saved/StagedBuilds/Windows/Engine/Binaries/Win64/CrashReportClient.exe").write_bytes(b"MZ")
builds = pt.windows_builds(proj)
by = {Path(b["exe"]).name: b for b in builds}
ok("a project's Windows builds: Godot's presets and Unreal's staged build", set(by) == {"Atelier.exe", "AtelierDemo.exe", "HollowFjord.exe"}, list(by))
ok("…ready or still to be exported; crash reporters left out", by["Atelier.exe"]["ready"] and not by["AtelierDemo.exe"]["ready"] and by["HollowFjord.exe"]["from"] == "Unreal staged build")
plan = pt.test_plan(str(exe), found[0], {}, str(steam), False, now=1764850000)
ok("a run's plan: Proton's log on, in the run's folder; a prefix per Proton", plan["env"]["PROTON_LOG"] == "1" and plan["env"]["PROTON_LOG_DIR"] == plan["logdir"]
   and plan["prefix"].endswith("/prefixes/proton-stand-in") and plan["argv"][-2:] == ["run", str(exe)], plan)
fresh = pt.test_plan(str(exe), found[0], {"umu-run": "/usr/bin/umu-run"}, str(steam), True, now=1764850000)
ok("…fresh: a prefix of its own; through umu-run when it's there", "/fresh-" in fresh["prefix"] and fresh["argv"][0] == "/usr/bin/umu-run" and fresh["env"]["PROTONPATH"] == str(pdir))
text = ('0024:err:module:import_dll Library MSVCP140.dll (which is needed by L"Z:\\\\g\\\\Game.exe") not found\n'
        "wine: Unhandled page fault on write access to 0000000000000000 at address 0000000140001000\n"
        "info: DXVK: Failed to create instance\n[S_API FAIL] SteamAPI_Init() failed\nLowLevelFatalError [File:Unknown] Assertion failed\n")
kinds = [f["kind"] for f in pt.scan_log(text)]
ok("what went wrong, from the log", kinds == ["dll", "crash", "graphics", "steam", "engine"], pt.scan_log(text))
ok("a missing runtime says what to do", "Visual C++" in pt.scan_log(text)[0]["hint"])
lines = []
(exe.parent / "mode.txt").write_text("dll")
e = pt.run_one(str(exe), found[0], seconds=2, fresh=True, say=lines.append, have={}, steam_root=str(steam))
ok("a smoke test that keeps running passes, and says what the log found", e["outcome"] == "passed" and e["findings"] and e["findings"][0]["kind"] == "dll"
   and any("info: DXVK" in line for line in lines), (e, lines[-6:]))
ok("…its fresh prefix thrown away, its logs kept", not Path(pt.HOME / e["build"]).joinpath("fresh").exists()
   and not any(p.name.startswith("fresh-") for p in (pt.HOME / e["build"]).iterdir()) and (Path(e["dir"]) / "steam-default.log").is_file()
   and (Path(e["dir"]) / "output.log").read_text().startswith("info: DXVK"), list((pt.HOME / e["build"]).iterdir()))
(exe.parent / "mode.txt").write_text("crash")
e2 = pt.run_one(str(exe), found[0], seconds=10, say=lambda x: None, have={}, steam_root=str(steam))
ok("a crash is a crash, where", e2["outcome"] == "crashed" and any(f["kind"] == "crash" for f in e2["findings"]) and e2["seconds"] < 8, e2)
(exe.parent / "mode.txt").write_text("quit")
e3 = pt.run_one(str(exe), found[0], seconds=0, say=lambda x: None, have={}, steam_root=str(steam))
ok("closing normally", e3["outcome"] == "closed" and e3["code"] == 0, e3)
(exe.parent / "mode.txt").write_text("stay")
flag = threading.Event()
threading.Timer(1.5, flag.set).start()
e4 = pt.run_one(str(exe), found[0], seconds=0, say=lambda x: None, have={}, steam_root=str(steam), stop_flag=flag)
ok("stopped when asked", e4["outcome"] == "stopped", e4)
hist = [h for h in pt.history() if h.get("exe") == str(exe)]
ok("each run in the history, none left saying running", len(hist) == 4 and all(h["outcome"] != "running" for h in hist), [h["outcome"] for h in hist])
missing = pt.run_one(str(proj / "build/demo/AtelierDemo.exe"), found[0], say=lambda x: None, have={})
ok("a build that isn't there yet: said plainly", missing["outcome"] == "failed" and "isn't there" in missing["findings"][0]["text"])
for i in range(13):
    (pt.HOME / e["build"] / "runs" / f"2026010{i % 10}-1{i:05d}").mkdir(parents=True, exist_ok=True)
pt.tidy(e["build"])
ok("only the last ten runs keep their logs", len(list((pt.HOME / e["build"] / "runs").iterdir())) == 10)
cli = subprocess.run([sys.executable, SRC + "/apps/huginn_protontest.py", "every", str(exe), "--seconds", "10"], capture_output=True, text=True, timeout=120,
                     env=dict(os.environ, PATH="/usr/bin:/bin"))
ok("in every Proton, from the command line", cli.returncode == 0 and "In each Proton:" in cli.stdout and "Proton-Stand-In: Passed" in cli.stdout, cli.stdout[-500:] + cli.stderr[-500:])

# Forge's Build menu
from forge_core import build as hb  # noqa: E402
tasks = {t["name"]: t for t in hb.tasks(proj, {"godot": "/usr/bin/true"})}
cmd = tasks.get("Test in Proton: Windows Desktop", {}).get("command", "")
ok("Forge: Test in Proton for the exported build", "huginn_protontest.py" in cmd and " run " in cmd and str(exe) in cmd, list(tasks))
ok("…export first for the one not exported yet", "Export and Test in Proton: Windows Demo" in tasks and "--export-release" in tasks["Export and Test in Proton: Windows Demo"]["command"]
   and tasks["Export and Test in Proton: Windows Demo"]["command"].index("--export-release") < tasks["Export and Test in Proton: Windows Demo"]["command"].index("huginn_protontest"))
ok("…and in every Proton", "Test in Every Proton (1 min each)" in tasks and tasks["Test in Every Proton (1 min each)"]["group"] == "test")

# =============================================================================== the Steam Deck
import huginn_deck as deck  # noqa: E402
dcmd = deck.deck_command(["/g/game", "--x"], {"A": "1"})
ok("as a Deck: 1280×800 at 60, filling gamescope, SteamDeck=1", dcmd["argv"][:14] == ["gamescope", "-W", "1280", "-H", "800", "-w", "1280", "-h", "800", "-r", "60", "-S", "fit",
                                                                                     "--force-windows-fullscreen"] and dcmd["argv"][-3:] == ["--", "/g/game", "--x"]
   and dcmd["env"] == {"A": "1", "SteamDeck": "1"}, dcmd)
dcmd = deck.deck_command(["g"], model="oled", fps=45, fsr=True, window=(612, 382))
ok("…the OLED at 45, drawn at 960×600 with FSR, at its real size", dcmd["argv"][1:11] == ["-W", "612", "-H", "382", "-w", "960", "-h", "600", "-r", "45"]
   and "-F" in dcmd["argv"] and dcmd["argv"][dcmd["argv"].index("-F") + 1] == "fsr", dcmd["argv"])
ok("…a frame rate the Deck doesn't have: its own", deck.deck_command(["g"], model="lcd", fps=90)["fps"] == 60)


def screen(w, h, mmw, mmh, scale=1.0, rotation=1):
    return {"outputs": [{"enabled": True, "priority": 1, "sizeMM": {"width": mmw, "height": mmh}, "currentModeId": "m", "scale": scale, "rotation": rotation,
                         "modes": [{"id": "m", "size": {"width": w, "height": h}}]}]}


ok("real size on a 27-inch 1440p screen", deck.true_size("lcd", screen(2560, 1440, 597, 336)) == (647, 404), deck.true_size("lcd", screen(2560, 1440, 597, 336)))
ok("…at 125%, and turned on its side", deck.true_size("lcd", screen(2560, 1440, 597, 336, 1.25)) == (517, 323)
   and deck.true_size("oled", screen(2560, 1440, 597, 336, 1.0, 2)) == (684, 427), (deck.true_size("lcd", screen(2560, 1440, 597, 336, 1.25)), deck.true_size("oled", screen(2560, 1440, 597, 336, 1.0, 2))))
ok("…a screen that doesn't say, or says nonsense: none", deck.true_size("lcd", screen(1920, 1080, 0, 0)) is None and deck.true_size("lcd", screen(1920, 1080, 16, 9)) is None)
from PySide6.QtGui import QImage, QPainter, QColor  # noqa: E402


def picture(path, w, h, inner):
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor(0, 0, 0))
    if inner:
        p_ = QPainter(img)
        x, y, iw, ih = inner
        p_.fillRect(x, y, iw, ih, QColor(90, 140, 200))
        p_.fillRect(x + iw // 3, y + ih // 3, iw // 4, ih // 4, QColor(10, 10, 10))          # a dark patch inside doesn't count
        p_.end()
    img.save(str(path))
    return str(path)


pics = Path(home) / "pics"
pics.mkdir()
f1 = deck.fit_of(picture(pics / "full.png", 1280, 800, (0, 0, 1280, 800)))
f2 = deck.fit_of(picture(pics / "wide.png", 1280, 800, (0, 40, 1280, 720)))
f3 = deck.fit_of(picture(pics / "narrow.png", 640, 400, (80, 0, 480, 400)))
f4 = deck.fit_of(picture(pics / "dark.png", 1280, 800, None))
ok("the fit: fills, 16:9 with bars, narrower, not drawn yet", f1["fits"] == "fills" and f2["fits"] == "letterbox" and f2["top"] == 40 and f2["contentH"] == 720
   and f3["fits"] == "other" and f3["left"] == 160 and f4["fits"] == "unknown", (f1.get("fits"), f2, f3.get("fits"), f3.get("left"), f4.get("fits")))
dhome = Path(home) / "deckstate"
st = {"kind": "windows", "runs": [{"fit": f2}], "answers": {"input.controller": {"v": "yes"}}}
rows = deck.checklist(st, [{"outcome": "crashed", "started": 5, "proton": "Proton 9.0-4", "findings": [{"kind": "crash", "text": "It crashed: x"}]},
                           {"outcome": "passed", "started": 1, "findings": [{"kind": "anticheat", "text": "Easy Anti-Cheat didn't start"}]}])
by = {r["id"]: r for r in rows}
ok("worked out: the last Proton run, anti-cheat, the fit; yours kept", by["system.proton"]["value"] == "no" and "crashed" in by["system.proton"]["why"].lower()
   and by["system.middleware"]["value"] == "no" and by["display.resolution"]["value"] == "yes" and by["input.controller"]["mine"] and by["perf.default"]["value"] == "", by)
ok("…which comes to Unsupported", deck.verdict(rows)["kind"] == "unsupported")
allyes = [dict(r, value="yes") for r in rows]
ok("every check passing: ready for Valve", deck.verdict(allyes)["kind"] == "verified" and deck.verdict([dict(r, value="") for r in rows])["kind"] == "open")
md = deck.markdown("Atelier", rows, 1764850000)
ok("as Markdown, by Valve's groups", md.startswith("# Steam Deck checklist: Atelier") and md.index("## Input") < md.index("## Display") < md.index("## System support")
   and "- [x] Everything works with the Deck's controls" in md and "- [ ] ✗ It runs on the Deck's system — " in md, md[:600])
# a run, through a stand-in gamescope that writes down what it was asked and runs the game
(Path(home) / "bin/gamescope").write_text("""#!/bin/sh
printf '%s\n' "$@" > "$HOME/gamescope-args.txt"
echo "SteamDeck=$SteamDeck PROTON_LOG_DIR=$PROTON_LOG_DIR" > "$HOME/gamescope-env.txt"
while [ "$1" != "--" ]; do shift; done
shift
exec "$@"
""")
(Path(home) / "bin/gamescope").chmod(0o755)
game = Path(home) / "Projects/Tidewalk/build/linux/Tidewalk.x86_64"
game.parent.mkdir(parents=True)
game.write_text("#!/bin/sh\necho \"Tidewalk: up\"\nsleep ${TIDE_SECONDS:-2}\n")
game.chmod(0o755)


def fake_grab(pid, png):
    picture(png, 1280, 800, (0, 40, 1280, 720))
    return True


lines = []
e = deck.run(str(game), say=lines.append, shot_after=0, grab=fake_grab, model="lcd", fps=40, real_size=True,
             displays=screen(2560, 1440, 597, 336))
args = (Path(home) / "gamescope-args.txt").read_text().split("\n")
ok("a Linux build run as a Deck: its frame rate, real size, the game itself", e["outcome"] == "closed" and args[:10] == ["-W", "647", "-H", "404", "-w", "1280", "-h", "800", "-r", "40"]
   and args[args.index("--") + 1] == str(game) and "SteamDeck=1" in (Path(home) / "gamescope-env.txt").read_text() and any("Tidewalk: up" in x for x in lines), (e, args, lines[-4:]))
st = deck.load(e["build"])
ok("…kept: the run, its picture and its fit", st["kind"] == "linux" and st["runs"][-1]["fit"]["fits"] == "letterbox" and Path(st["runs"][-1]["picture"]).is_file()
   and st["runs"][-1]["realSize"] is True, st)
os.chdir(proj)
e2 = deck.run("", ["/bin/sh", "-c", "echo engine; sleep 30"], name="Atelier", seconds=2, say=lambda x: None, shot_after=60)
st2 = deck.load(e2["build"])
ok("a game from its engine: closed after its time, and how to run it again kept", e2["outcome"] == "passed" and st2["command"][0] == "/bin/sh" and st2["cwd"] == str(proj), (e2, st2))
os.chdir(home)
e3 = deck.run(str(exe), say=lambda x: None, shot_after=60, seconds=2)
args3 = (Path(home) / "gamescope-args.txt").read_text().split("\n")
env3 = (Path(home) / "gamescope-env.txt").read_text()
ok("a Windows build: Proton inside gamescope, its log beside the run", e3["outcome"] == "passed" and args3[args3.index("--") + 1].endswith("/proton") and "run" in args3
   and f"PROTON_LOG_DIR={deck.DECK_HOME}/{e3['build']}/runs/" in env3, (e3, args3, env3))
for i in range(12):
    (deck.DECK_HOME / e3["build"] / "runs" / f"2026010{i % 10}-0{i:05d}").mkdir(parents=True, exist_ok=True)
deck.run(str(exe), say=lambda x: None, shot_after=60, seconds=1)
ok("only the last ten Deck runs keep their folders", len(list((deck.DECK_HOME / e3["build"] / "runs").iterdir())) == 10 and len(deck.load(e3["build"])["runs"]) <= 10)
tasks = {t["name"]: t for t in hb.tasks(proj, {"godot": "/usr/bin/true"})}
ok("Forge: Run as a Steam Deck, for the build and from Godot", "Run as a Steam Deck: Windows Desktop" in tasks and "huginn_deck.py" in tasks["Run as a Steam Deck: Windows Desktop"]["command"]
   and "Run the Game as a Steam Deck" in tasks and tasks["Run the Game as a Steam Deck"]["command"].endswith("-- /usr/bin/true --path ."), [t for t in tasks if "Deck" in t])
(Path(home) / "Projects/Tidewalk/build/linux/Tidewalk.x86_64").write_text("#!/bin/sh\necho up\nsleep 1\n")

# =============================================================================== Valhalla's Testing page (its own run)
Path(home, "Documents/Game Tests").mkdir(parents=True, exist_ok=True)
for f in list(runs.glob("*.csv")):
    f.unlink()
older = ft.RunWriter(ft.run_path("Hollow Fjord", time.time() - 86400, runs), ft.system_line())
older.add([18.0] * 1000)
os.utime(older.finish(), (time.time() - 86400, time.time() - 86400))
newer = ft.RunWriter(ft.run_path("Hollow Fjord", time.time(), runs), ft.system_line())
newer.add([16.7] * 900 + [60.0] + [16.7] * 99)
newer.finish()
bugs = Path(home) / "Documents/Bug Reports"
for d in list(bugs.iterdir()):
    if d.is_dir() and d.name != Path(got["folder"]).name:
        for f in sorted(d.rglob("*"), reverse=True):
            f.unlink() if f.is_file() else f.rmdir()
        d.rmdir()
        Path(str(d) + ".zip").unlink(missing_ok=True)
(Path(got["folder"]) / "note.txt").write_text("The bridge falls away.\n")
pt.HOME.joinpath("history.json").write_text(json.dumps([h for h in pt.history() if h.get("outcome") == "passed"][:1]))
proc = subprocess.Popen([sys.executable, __file__, SRC, "ui", home], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
out, err = proc.communicate(timeout=300)
for line in out.splitlines():
    if line.startswith(("ok  ", "FAIL", "WARN", "ERR")):
        print(line)
        if line.startswith(("ok  ", "FAIL")):
            passed, failed = (passed + 1, failed) if line.startswith("ok") else (passed, failed + 1)
if "passed," not in out:
    failed += 1
    print("FAIL the window's run ended badly", err[-1500:])

# =============================================================================== the shortcuts, end to end
rs = Path(SRC, "compositor/src/shortcuts.rs").read_text()
ih = Path(SRC, "compositor/src/input_handler.rs").read_text()
import huginn_settings as hs  # noqa: E402
names = {n for n, *_ in hs.SHORTCUTS} if hasattr(hs, "SHORTCUTS") else set()
ok("Super+Alt+R and Super+Alt+B: the compositor's, the shell's and Settings'", '("gamerecord", "Super+Alt+R")' in rs and '("bugcapture", "Super+Alt+B")' in rs
   and '"gamerecord" => KeyAction::Shell("gamerecord")' in ih and '"bugcapture" => KeyAction::Shell("bugcapture")' in ih
   and "what === \"gamerecord\"" in Path(SRC, "shell/qml/Shell.qml").read_text() and (not names or {"gamerecord", "bugcapture"} <= names), sorted(names)[:5])
shot = Path(home) / "gamebar.png"
pv = subprocess.run([sys.executable, SRC + "/shell/huginn_shell.py", "--preview", "--open", "gamebar", "--shot", str(shot)], capture_output=True, text=True, timeout=120,
                    env={k: v for k, v in os.environ.items() if k != "HUGINN_SHOT_DELAY"})
bad = [line for line in (pv.stdout + pv.stderr).splitlines() if any(w in line for w in ("qml:", "Error", "ReferenceError", "TypeError", "unavailable"))]
ok("the game bar draws, with its frame times and the testing buttons", shot.is_file() and shot.stat().st_size > 50000 and not bad, bad[:5])

print(f"{passed} passed, {failed} failed")
sys.exit(1 if failed or passed < 60 else 0)
