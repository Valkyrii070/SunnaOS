"""Eclipsa Audio played for real: PipeWire, WirePlumber and its PulseAudio server in a private session with no sound
card, a 7.1.4 output and a 5.1 one (null sinks), and huginn_iamf's Eclipsa follower doing what Music's and Video's
engine has it do.
- 7.1.4 tones made into IAMF, rendered, and played on the 7.1.4 output: every speaker plays its own tone.
- On the 5.1 output: the front, centre, LFE and side tones where they belong (PipeWire folds the rest in).
- Paused, it stops; moved to another place, it starts again from there; it follows the player within a quarter second.
Usage: iamf_real_check.py <kit root>   (needs PipeWire, WirePlumber, ffmpeg and /usr/libexec/huginn/iamfdec; never as root)"""
import math, os, shutil, struct, subprocess, sys, tempfile, time, wave
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root")
for tool in ("pipewire", "wireplumber", "pipewire-pulse", "pw-record", "pw-link", "pactl", "dbus-daemon", "ffmpeg", "pw-cat"):
    if not shutil.which(tool):
        sys.exit(f"needs {tool}")
tmp = Path(tempfile.mkdtemp(prefix="iamf-real-"))
run_dir, home = tmp / "run", tmp / "home"
run_dir.mkdir(mode=0o700)
home.mkdir()
ENV = dict(os.environ, XDG_RUNTIME_DIR=str(run_dir), HOME=str(home), XDG_CACHE_HOME=str(home / ".cache"), XDG_CONFIG_HOME=str(home / ".config"),
           DBUS_SESSION_BUS_ADDRESS=f"unix:path={run_dir}/bus", QT_QPA_PLATFORM="offscreen")
os.environ.update(ENV)
sys.path[:0] = [str(KIT / "apps")]
import huginn_iamf as hi
if not os.access(hi.IAMFDEC, os.X_OK):
    sys.exit(f"needs {hi.IAMFDEC}")
from PySide6.QtCore import QCoreApplication
app = QCoreApplication([])

ok = bad = 0
def check(name, cond, extra=""):
    global ok, bad
    if cond:
        ok += 1
    else:
        bad += 1
        print("FAIL", name, extra, flush=True)

def sh(*argv):
    return subprocess.run([str(a) for a in argv], env=ENV, capture_output=True, text=True, timeout=30)

procs = []
def start(*argv):
    procs.append(subprocess.Popen([str(a) for a in argv], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))

def wait(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.02)

FREQS = [300 + 150 * k for k in range(12)]
def tone_of(x):
    def power(f):
        k = 2 * math.cos(2 * math.pi * f / 48000); s1 = s2 = 0.0
        for v in x:
            s0 = v + k * s1 - s2; s2, s1 = s1, s0
        return s1 * s1 + s2 * s2 - k * s1 * s2
    p = [power(f) for f in FREQS]
    best = max(range(12), key=lambda i: p[i])
    return best if p[best] > 1e-2 else None

def record(sink, positions, seconds, during):
    """Record what `sink` plays for `seconds`, calling during(t) about every 0.2 s: [[samples] per channel]."""
    raw = tmp / "rec.raw"
    rec = subprocess.Popen(["pw-record", "--target", "0", "-P", "{ node.name = huginn-test-rec }", "--rate", "48000", "--channels", str(len(positions)),
                            "--channel-map", ",".join(positions), "--format", "s16", "--raw", str(raw)], env=ENV, stderr=subprocess.DEVNULL)
    wait(0.6)
    for p in positions:
        sh("pw-link", f"{sink}:monitor_{p}", f"huginn-test-rec:input_{p}")
    t0 = time.monotonic()
    while time.monotonic() - t0 < seconds:
        during(time.monotonic() - t0)
        wait(0.2)
    rec.send_signal(2)
    rec.wait(10)
    data = raw.read_bytes()
    n = len(positions)
    vals = struct.unpack("<%dh" % (len(data) // 2), data[: len(data) // (2 * n) * 2 * n])
    return [[v / 32768 for v in vals[c::n]] for c in range(n)]

try:
    sh("dbus-daemon", "--session", "--fork", f"--address=unix:path={run_dir}/bus")
    start("pipewire")
    wait(1)
    start("wireplumber")
    start("pipewire-pulse")
    for _ in range(40):
        if sh("pactl", "info").returncode == 0:
            break
        wait(0.25)
    pulse714 = "front-left,front-right,front-center,lfe,side-left,side-right,rear-left,rear-right,top-front-left,top-front-right,top-rear-left,top-rear-right"
    sh("pactl", "load-module", "module-null-sink", "sink_name=big", "channels=12", f"channel_map={pulse714}", "sink_properties=device.description=Test-7.1.4")
    sh("pactl", "load-module", "module-null-sink", "sink_name=room", "channels=6", "channel_map=front-left,front-right,front-center,lfe,side-left,side-right",
       "sink_properties=device.description=Test-5.1")
    sh("pactl", "set-default-sink", "big")
    # no stereo fill here: the 7.1.4 is placed as it is
    (home / ".config/pipewire/client.conf.d").mkdir(parents=True)
    (home / ".config/pipewire/client.conf.d/50-huginn-upmix.conf").write_text("stream.properties = { channelmix.upmix = false }\n")

    src = tmp / "tones.wav"
    with wave.open(str(src), "wb") as w:
        w.setnchannels(12); w.setsampwidth(2); w.setframerate(48000)
        w.writeframes(b"".join(struct.pack("<12h", *[int(0.25 * 32767 * math.sin(2 * math.pi * f * i / 48000)) for f in FREQS]) for i in range(48000 * 8)))
    made = tmp / "tones.m4a"
    good, why = hi.make(str(src), str(made), positions=hi.POSITIONS, title="Tones")
    check("7.1.4 tones made into Eclipsa Audio", good, why)

    e = hi.Eclipsa("Music")
    e.open("file://" + str(made))
    for _ in range(150):
        wait(0.1)
        if e.property("ready"):
            break
    check("opened: recognised and rendered, ready to play", e.property("active") and e.property("ready") and e.property("status") == "Eclipsa Audio", e.property("status"))

    clock = {"t0": None, "pos": 1000.0}
    def player(t):
        e.sync(True, clock["pos"] + t * 1000, 1.0, 1.0, False)
    chans = record("big", hi.POSITIONS, 2.5, player)
    got = [tone_of(c[48000:57600]) for c in chans]
    check("on 7.1.4: every speaker plays its own tone", got == list(range(12)), got)
    e.stop()

    sh("pactl", "set-default-sink", "room")
    wait(1)
    chans = record("room", ["FL", "FR", "FC", "LFE", "SL", "SR"], 2.5, player)
    got = [tone_of(c[48000:57600]) for c in chans]
    check("on 5.1: front, centre, LFE and sides where they belong (the rest folded in by PipeWire)", got == [0, 1, 2, 3, 4, 5], got)
    e.stop()

    # following the player
    starts = []
    real_start = e._start
    def counting(pos, rate, volume, muted):
        starts.append(round(pos))
        real_start(pos, rate, volume, muted)
    e._start = counting
    e.sync(True, 2000, 1.0, 1.0, False)
    wait(0.5)
    e.sync(True, 2500, 1.0, 1.0, False)
    check("playing on, in step: not started again", starts == [2000], starts)
    e.sync(True, 6000, 1.0, 1.0, False)
    check("moved to another place: started again from there", starts == [2000, 6000], starts)
    e.sync(False, 6100, 1.0, 1.0, False)
    check("paused: its stream is gone", e._pipe is None and "huginn-eclipsa" not in sh("pactl", "-f", "json", "list", "sink-inputs").stdout)
    e.sync(True, 6100, 1.5, 1.0, False)
    check("faster: started again at that speed", starts[-1] == 6100 and e._pipe and abs(e._pipe[4] - 1.5) < 0.01)
    e.stop()
    e.open("file://" + str(src))
    wait(2)
    check("a file that isn't Eclipsa Audio: left to the player", not e.property("active") and e.property("status") == "")
finally:
    for p in reversed(procs):
        p.terminate()
    for p in procs:
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()
    subprocess.run(["pkill", "-u", str(os.getuid()), "-f", f"dbus-daemon --session --fork --address=unix:path={run_dir}/bus"], capture_output=True)
    shutil.rmtree(tmp, ignore_errors=True)

print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
