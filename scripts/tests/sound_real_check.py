"""Surround and 3D sound with PipeWire really running. It starts a private session with no sound card: PipeWire,
WirePlumber and its PulseAudio server, under its own runtime folder. Then it adds a pair of test headphones and a
5.1 output (null sinks), and records what each output itself plays (its monitor ports, linked by hand).
- 3D sound: huginn_3d's service, with the kit's filter chain. A click from the front left reaches the left ear first
  and louder, and the right ear later and quieter. From the side it's later still. Off when the output isn't
  headphones.
- Stereo fill: stereo noise into the 5.1 output reaches the centre, subwoofer and back speakers. Turned off as
  Settings does it, it stays in the front two.
- The speaker test: Settings' sound for the back left comes out of the back left only.
Usage: sound_real_check.py <kit root>   (in a system with PipeWire and WirePlumber installed; never as root)"""
import json, math, os, shutil, struct, subprocess, sys, tempfile, time, wave
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root")
for tool in ("pipewire", "wireplumber", "pipewire-pulse", "pw-play", "pw-record", "pw-link", "pactl", "dbus-daemon"):
    if not shutil.which(tool):
        sys.exit(f"needs {tool}")
tmp = Path(tempfile.mkdtemp(prefix="sound-real-"))
run_dir, home = tmp / "run", tmp / "home"
run_dir.mkdir(mode=0o700)
home.mkdir()
ENV = dict(os.environ, XDG_RUNTIME_DIR=str(run_dir), HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"),
           DBUS_SESSION_BUS_ADDRESS=f"unix:path={run_dir}/bus", PIPEWIRE_LOG_SYSTEMD="false")
sys.path[:0] = [str(KIT / "apps")]
os.environ.update(ENV)
import huginn_settings as hs

ok = bad = 0
def check(name, cond, extra=""):
    global ok, bad
    if cond:
        ok += 1
    else:
        bad += 1
        print("FAIL", name, extra, flush=True)

def sh(*argv, **kw):
    return subprocess.run([str(a) for a in argv], env=ENV, capture_output=True, text=True, timeout=kw.pop("timeout", 30), **kw)

procs = []
def start(*argv):
    procs.append(subprocess.Popen([str(a) for a in argv], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))

def write_wav(path, channels, frames):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels); w.setsampwidth(2); w.setframerate(48000)
        w.writeframes(b"".join(struct.pack("<" + "h" * channels, *[int(v * 32767) for v in f]) for f in frames))

def record(sink, channels, positions, play_argv, stdin=None):
    """Play, recording what `sink` plays: [[samples] per channel]."""
    raw = tmp / "rec.raw"
    rec = subprocess.Popen(["pw-record", "--target", "0", "-P", "{ node.name = huginn-test-rec }", "--rate", "48000", "--channels", str(channels),
                            "--channel-map", ",".join(positions), "--format", "s16", "--raw", str(raw)], env=ENV, stderr=subprocess.DEVNULL)
    time.sleep(0.6)
    for p in positions:
        sh("pw-link", f"{sink}:monitor_{p}", f"huginn-test-rec:input_{p}")
    time.sleep(0.2)
    subprocess.run(play_argv, env=ENV, input=stdin, capture_output=True, timeout=30)
    time.sleep(0.4)
    rec.send_signal(2)
    rec.wait(10)
    data = raw.read_bytes()
    vals = struct.unpack("<%dh" % (len(data) // 2), data[: len(data) // (2 * channels) * 2 * channels])
    return [[v / 32768 for v in vals[c::channels]] for c in range(channels)]

def rms(x):
    return math.sqrt(sum(v * v for v in x) / max(1, len(x)))

def onset(x):
    return next((i for i, v in enumerate(x) if abs(v) > 0.003), None)

try:
    sh("dbus-daemon", "--session", "--fork", f"--address=unix:path={run_dir}/bus")
    start("pipewire")
    time.sleep(1)
    start("wireplumber")
    start("pipewire-pulse")
    for _ in range(40):
        if sh("pactl", "info").returncode == 0:
            break
        time.sleep(0.25)
    sh("pactl", "load-module", "module-null-sink", "sink_name=phones", "sink_properties=device.description=Test-Headphones device.form_factor=headphones")
    sh("pactl", "load-module", "module-null-sink", "sink_name=room", "channels=6", "channel_map=front-left,front-right,front-center,lfe,rear-left,rear-right",
       "sink_properties=device.description=Test-5.1")
    sh("pactl", "set-default-sink", "phones")

    # ------------------------------------------------------------------ 3D sound
    conf = tmp / "huginn-3d.conf"
    conf.write_text((KIT / "config/overlay/usr/share/huginn/spatial/huginn-3d.conf").read_text()
                    .replace("/usr/share/huginn/spatial/huginn-3d-hrir.wav", str(KIT / "config/overlay/usr/share/huginn/spatial/huginn-3d-hrir.wav")))
    start(sys.executable, "-c", f"import sys; sys.path.insert(0, {str(KIT / 'apps')!r}); import huginn_3d as h; h.CONF = {str(conf)!r}; sys.exit(h.Service().run())")
    state = {}
    for _ in range(40):
        time.sleep(0.25)
        try:
            state = json.loads((run_dir / "huginn-3d.json").read_text())
        except (OSError, ValueError):
            continue
        if state.get("active"):
            break
    check("3D sound steers itself in front of the headphones in use", state == {"active": True, "headphones": True, "output": "Test-Headphones"}, state)
    click = tmp / "click.wav"
    write_wav(click, 1, [(0.6 if i == 48000 else 0.0,) for i in range(96000)])
    time.sleep(1)
    ears = {}
    for pos in ("FL", "SL", "RR"):
        L, R = record("phones", 2, ["FL", "FR"], ["pw-play", "--channel-map", pos, str(click)])
        ears[pos] = (rms(L), rms(R), onset(L), onset(R), max(map(abs, L)))
    fl, sl, rr = ears["FL"], ears["SL"], ears["RR"]
    check("a click from the front left is heard through the head: louder and earlier in the left ear, spread in time (not passed through)",
          fl[0] > 2 * fl[1] > 0 and fl[3] > fl[2] and fl[4] < 0.5, fl)
    check("from the side, the far ear hears it later still", sl[0] > 3 * sl[1] > 0 and (sl[3] - sl[2]) > (fl[3] - fl[2]), (fl, sl))
    check("from the back right, the right ear first", rr[1] > 2 * rr[0] > 0 and rr[2] > rr[3], rr)
    sh("pactl", "set-default-sink", "room")
    time.sleep(2)
    state = json.loads((run_dir / "huginn-3d.json").read_text())
    check("on speakers, 3D sound steps aside", state == {"active": False, "headphones": False, "output": "Test-5.1"}, state)
    left = record("room", 6, ["FL", "FR", "FC", "LFE", "RL", "RR"], ["pw-play", "--channel-map", "FL", str(click)])
    check("...so the front left plays a click as it is", max(map(abs, left[0])) > 0.55 and all(rms(c) == 0 for c in left[1:]), [rms(c) for c in left])

    # ------------------------------------------------------------------ stereo fill
    import random
    random.seed(3)
    noise = tmp / "stereo.wav"
    write_wav(noise, 2, [((c + random.uniform(-0.1, 0.1)), (c + random.uniform(-0.1, 0.1))) for c in (random.uniform(-0.2, 0.2) for _ in range(96000))])
    user = home / ".config/pipewire/client.conf.d"
    user.mkdir(parents=True)
    shutil.copy(KIT / "config/overlay/etc/pipewire/client.conf.d/50-huginn-upmix.conf", user / "50-huginn-upmix.conf")
    six = record("room", 6, ["FL", "FR", "FC", "LFE", "RL", "RR"], ["pw-play", str(noise)])
    levels = [rms(c) for c in six]
    check("stereo fill (Sunna's default): the centre, the subwoofer and the back speakers play too", all(v > 0.001 for v in levels), levels)
    (user / "50-huginn-upmix.conf").write_text(hs.upmix_conf(False))
    six = record("room", 6, ["FL", "FR", "FC", "LFE", "RL", "RR"], ["pw-play", str(noise)])
    levels = [rms(c) for c in six]
    check("stereo fill turned off as Settings does: the front two only", levels[0] > 0.05 and levels[1] > 0.05 and all(v == 0 for v in levels[2:]), levels)

    # ------------------------------------------------------------------ the speaker test
    voice = Path("/usr/share/sounds/alsa/Rear_Left.wav")
    if voice.is_file():
        positions = ["FL", "FR", "FC", "LFE", "RL", "RR"]
        pcm = hs.speaker_pcm(voice, positions, "RL")
        six = record("room", 6, positions, ["pw-play", "--target", "room", "--raw", "--rate", "48000", "--channels", "6", "--channel-map", ",".join(positions),
                                            "--format", "s16", "-"], stdin=pcm)
        levels = [rms(c) for c in six]
        check("the speaker test for the back left: the back left only", levels[4] > 0.01 and all(v == 0 for k, v in enumerate(levels) if k != 4), levels)
    else:
        print("(no alsa-utils voices here: the speaker test isn't checked)")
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
