"""Clips: editing while the film plays, many times over (backlog item 14). The sound player MLT gives us also drew
every picture on a thread of its own unless told not to (video_off), so two threads drew the film at once and memory
got corrupted: a crash in about half of these runs. Each edit restarts the sound player, which made it likelier. Checked
here in a process of its own, so a crash is a failure: 600 edits at random moments while playing; the sound player is
sound only and still moves through the sound in step with the film (a machine's stand-in for listening: it can't tell
whether anything reaches the speakers). Also an export of a clip with a tone has a sound track that isn't silent;
export runs melt on its own, so that part doesn't go through the sound player above. Usage: clips_playedit_stress_test.py /src"""
import os, re, shutil, subprocess, sys, tempfile, time
if os.geteuid() == 0:
    sys.exit("not as root")
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
ok = bad = 0


def check(name, cond, extra=""):
    global ok, bad
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)
    print("ok  " if cond else "FAIL", name, "" if cond else extra, flush=True)


home = tempfile.mkdtemp(prefix="clipsplayedit-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/data", XDG_CACHE_HOME=home + "/cache", QT_QPA_PLATFORM="offscreen")
os.makedirs(home + "/Videos")
tone = home + "/tone.mp4"                  # six seconds of a test picture and a 440 Hz tone
if shutil.which("ffmpeg"):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=6", "-f", "lavfi", "-i", "sine=frequency=440:duration=6",
                    "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", tone], check=True)

CHILD = r'''
import os, sys, time, random, gc, faulthandler
faulthandler.enable()
sys.path[:0] = [sys.argv[1] + "/apps", sys.argv[1] + "/shell"]
from PySide6.QtGui import QGuiApplication
app = QGuiApplication([])
import huginn_clips as hc
if hc.mlt is None:
    print("NO-MLT"); sys.exit(0)
b = hc.Clips(False, "", provider=hc.FrameProvider())
b.addAdjustment(0.0)
b.addCaption()
size = b._preview_size()
before = b._xml(*size)
b.makeCompound()
after = b._xml(*size)
e = hc.Engine(lambda n, img: None, lambda n: None)
rng = random.Random(14)
e.load(before, size, 30)
e.play(0)
for k in range(600):
    if not e.playing:
        e.stop(); e.play(0)
    time.sleep(rng.uniform(0.005, 0.12))
    e.load(rng.choice((before, after)), size, 30)             # an edit while it plays
    if k % 10 == 0:
        gc.collect()
e.stop()
print("EDITS DONE", flush=True)
if os.path.exists(sys.argv[2]):
    e.load(f'<mlt><producer id="p"><property name="resource">{sys.argv[2]}</property>'
           '<property name="mlt_service">avformat</property></producer></mlt>', (320, 180), 25)
    e.play(0)
    time.sleep(0.3)
    a = e._audio
    p0 = e._audio_prod.position() if a is not None else -1
    time.sleep(1.5)
    p1 = e._audio_prod.position() if e._audio is not None else -1
    print("SOUND", a is not None, a is not None and a.get("video_off") == "1", p1 - p0, flush=True)
    e.stop()
print("DONE", flush=True)
'''

with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
    f.write(CHILD)
r = subprocess.run([sys.executable, "-X", "faulthandler", f.name, SRC, tone], capture_output=True, text=True, timeout=900)
os.unlink(f.name)
out = r.stdout.splitlines()
if "NO-MLT" in out:
    print("(MLT's Python bindings aren't here: nothing to check)")
    sys.exit(0)
check("no crash: 600 edits while playing came through", r.returncode == 0 and "EDITS DONE" in out and "DONE" in out,
      (r.returncode, [x for x in r.stderr.splitlines() if "Fatal" in x or "File" in x or "malloc" in x][:8]))
sound = next((x.split() for x in out if x.startswith("SOUND")), None)
if sound:
    check("the sound player starts on a clip with sound", sound[1] == "True", sound)
    check("…and only plays sound: it doesn't draw pictures as well", sound[2] == "True", sound)
    check("…and keeps going through the sound in step with the film (25 a second: about 37 in 1.5 s)", int(sound[3]) >= 30, sound)

if shutil.which("melt") and shutil.which("ffprobe") and os.path.exists(tone):
    sys.path[:0] = [SRC + "/apps", SRC + "/shell"]
    from PySide6.QtCore import QEventLoop
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication(["x", "-platform", "offscreen"])
    import huginn_clips as hc

    def wait(cond, secs):
        end = time.time() + secs
        while time.time() < end and not cond():
            app.processEvents(QEventLoop.AllEvents, 50)
            time.sleep(0.02)
        return cond()
    c = hc.Clips(demo=False)
    c._p = c._root = hc.new_project(); c._path = []
    c._p["fps"] = 25
    c.importFiles([tone])
    if wait(lambda: len(c._p["media"]) == 1, 90):
        c.place(c._p["media"][0]["id"], "v1", 0.0)
        c.export("h264", "small", "half")
        made = wait(lambda: not c._export["busy"], 300) and wait(lambda: os.path.isfile(c._export["path"] or "/nonexistent"), 30)
        check("a clip with a tone exports", made, c._export.get("log", "")[-300:])
        if made:
            kinds = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", c._export["path"]],
                                   capture_output=True, text=True).stdout
            check("the video has a sound track", "audio" in kinds, kinds)
            vol = subprocess.run(["ffmpeg", "-v", "info", "-i", c._export["path"], "-af", "volumedetect", "-vn", "-f", "null", "-"],
                                 capture_output=True, text=True).stderr
            mean = re.search(r"mean_volume: (-?[\d.]+) dB", vol)
            check("…with the tone in it, not silence", mean is not None and float(mean.group(1)) > -40, mean and mean.group(0))
    else:
        check("the tone clip imports", False, c._p["media"])
print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
