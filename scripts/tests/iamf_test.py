"""Eclipsa Audio (IAMF): apps/huginn_iamf.py, and where Music, Video, Tempo and Clips use it.
Covered here:
- making it: FFmpeg's arguments for stereo, 5.1, 7.1 and 7.1.4, the substreams in IAMF's order, and the loudness
  carried along;
- for real (with FFmpeg and the image's iamfdec, when there): 7.1.4 tones come back on their own channels after
  making and rendering, a stereo song too, and a video keeps its picture;
- the render cache, and pruning it;
- the engine and the apps' hookups.
Playing it through PipeWire is iamf_real_check.py.
Usage: iamf_test.py <kit root>   (never as root)"""
import math, os, shutil, struct, subprocess, sys, tempfile, wave
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root")
home = tempfile.mkdtemp(prefix="iamf-")
os.environ.update(HOME=home, XDG_CACHE_HOME=home + "/cache", QT_QPA_PLATFORM="offscreen")
sys.path[:0] = [str(KIT / "apps")]
import huginn_iamf as hi

ok = bad = 0
def check(name, cond, extra=""):
    global ok, bad
    if cond:
        ok += 1
    else:
        bad += 1
        print("FAIL", name, extra, flush=True)

# ================================================================================ the arguments
args = hi.make_args("in.wav", hi.POSITIONS, "out.m4a", title="My Song", lufs=-14.2, peak=-1.0)
fc = args[args.index("-filter_complex") + 1]
check("7.1.4: the substreams in IAMF's order (front, side, back, top front, top back pairs; centre; LFE), by channel number",
      all(f"pan={kind}|{picks}" in fc for kind, picks in (("stereo", "c0=c0|c1=c1"), ("stereo", "c0=c4|c1=c5"), ("stereo", "c0=c6|c1=c7"),
                                                         ("stereo", "c0=c8|c1=c9"), ("stereo", "c0=c10|c1=c11"), ("mono", "c0=c2"), ("mono", "c0=c3"))), fc)
check("7.1.4: one audio element of seven substreams, its layer 7.1.4", "type=iamf_audio_element:id=1:st=0:st=1:st=2:st=3:st=4:st=5:st=6,layer=ch_layout=7.1.4" in args)
mix = next(a for a in args if a.startswith("type=iamf_mix_presentation"))
check("the mix: stereo and 7.1.4, each with the loudness measured", "layout=sound_system=stereo:integrated_loudness=-14.20:digital_peak=-1.00" in mix
      and "layout=sound_system=7.1.4:integrated_loudness=-14.20" in mix and "annotations=en-us=My_Song" in mix)
check("Opus, 96 kbit/s a channel; substream ids 0-6; MP4 itself (FFmpeg's .m4a muxer can't hold IAMF)",
      args.count("libopus") == 7 and "192k" in args and "96k" in args and ["-streamid", "6:6"] == args[args.index("-streamid") + 12: args.index("-streamid") + 14]
      and args[-3:] == ["-f", "mp4", "out.m4a"])
st = hi.make_args("in.wav", ["FL", "FR"], "song.m4a")
check("stereo: one coupled substream", "layer=ch_layout=stereo" in " ".join(st) and st.count("libopus") == 1)
s51 = hi.make_args("in.wav", ["FL", "FR", "FC", "LFE", "SL", "SR"], "x.iamf")
check("5.1: front, sides, centre, LFE (FFmpeg's 5.1(side)); a bare .iamf stream", "layer=ch_layout=5.1(side)" in " ".join(s51) and s51[-3:] == ["-f", "iamf", "x.iamf"])
vid = hi.make_args("film.mov", ["FL", "FR"], "film.mp4", video="film.mov")
check("with a picture: copied as it is, the sound from the same file, ids after it", ["-map", "0:v:0", "-c:v", "copy"] == vid[vid.index("-map"): vid.index("-map") + 4]
      and "st=1" in " ".join(vid) and ["-streamid", "1:0"] == vid[vid.index("-streamid"): vid.index("-streamid") + 2] and vid.count("-i") == 1)
for bad_layout in (["FL", "FR", "FC"], ["FL", "FR", "FC", "LFE", "RL", "RR"]):
    try:
        hi.make_args("in.wav", bad_layout, "x.m4a")
        check(f"not a layout IAMF has ({','.join(bad_layout)}): refused", False)
    except ValueError:
        check(f"not a layout IAMF has ({','.join(bad_layout)}): refused", True)

# ================================================================================ for real
have_dec = os.access(hi.IAMFDEC, os.X_OK) and shutil.which("ffmpeg")
FREQS = [300 + 150 * k for k in range(12)]
def tones(path, channels, seconds=3):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels); w.setsampwidth(2); w.setframerate(48000)
        w.writeframes(b"".join(struct.pack("<%dh" % channels, *[int(0.25 * 32767 * math.sin(2 * math.pi * FREQS[c] * i / 48000)) for c in range(channels)])
                               for i in range(48000 * seconds)))
def which_tone(path):
    with wave.open(str(path)) as w:
        ch, n = w.getnchannels(), w.getnframes()
        raw = w.readframes(n)
    vals = struct.unpack("<%dh" % (len(raw) // 2), raw)
    out = []
    for c in range(ch):
        x = [v / 32768 for v in vals[c::ch][24000:33600]]
        def power(f):
            k = 2 * math.cos(2 * math.pi * f / 48000); s1 = s2 = 0.0
            for v in x:
                s0 = v + k * s1 - s2; s2, s1 = s1, s0
            return s1 * s1 + s2 * s2 - k * s1 * s2
        p = [power(f) for f in FREQS]
        best = max(range(12), key=lambda i: p[i])
        out.append(best if p[best] > 1e-3 else None)
    return out
if have_dec:
    w = Path(home)
    tones(w / "t714.wav", 12)
    good, why = hi.make(str(w / "t714.wav"), str(w / "t714.m4a"), positions=hi.POSITIONS, title="Tones")
    info = hi.probe(str(w / "t714.m4a"))
    check("made from 7.1.4: an IAMF MP4 the probe knows (no picture)", good and info.get("mp4") and not info.get("video") and 2.9 < info["duration"] < 3.2, (why, info))
    cached = hi.render(str(w / "t714.m4a"), info)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(cached), "-c:a", "pcm_s16le", str(w / "back.wav")])
    got = which_tone(w / "back.wav")
    check("rendered back: each of the twelve speakers carries its own tone, in PipeWire's order", got == list(range(12)), got)
    check("the render is cached: the second time is the same file, untouched", hi.render(str(w / "t714.m4a"), info) == cached)
    tones(w / "song.wav", 2)
    good, _ = hi.make(str(w / "song.wav"), str(w / "song.m4a"))
    cached = hi.render(str(w / "song.m4a"), hi.probe(str(w / "song.m4a")))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(cached), "-c:a", "pcm_s16le", str(w / "song-back.wav")])
    got = which_tone(w / "song-back.wav")
    check("a stereo song: its two channels in the front two of the 7.1.4, nothing elsewhere", got[:2] == [0, 1] and all(g is None for g in got[2:]), got)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=160x120:d=3", "-i", str(w / "song.wav"), "-map", "0:v", "-map", "1:a",
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "pcm_s24le", "-f", "mov", str(w / "film.part.mp4")])
    good, why = hi.make(str(w / "film.part.mp4"), str(w / "film.mp4"), video=str(w / "film.part.mp4"), title="Film")
    info = hi.probe(str(w / "film.mp4"))
    check("Clips' way: the picture kept, the sound now Eclipsa Audio", good and info.get("video") and info.get("mp4"), (why, info))
    check("a file that isn't IAMF isn't taken for it", hi.probe(str(w / "song.wav")) == {} and hi.probe(str(w / "nothing.m4a")) == {})
    # pruning: oldest first, never the newest
    for i, age in enumerate((300, 200, 100)):
        f = hi.cache_dir() / f"old{i}.mka"
        f.write_bytes(b"x" * 1000)
        os.utime(f, (1_000_000 + age, 1_000_000 + age))
    newest = hi.cache_dir() / "new.mka"
    newest.write_bytes(b"x" * 1000)
    before = {f.name for f in hi.cache_dir().glob("*.mka")}
    hi.prune(keep=newest, limit=sum(f.stat().st_size for f in hi.cache_dir().glob("*.mka")) - 1500)
    after = {f.name for f in hi.cache_dir().glob("*.mka")}
    check("pruning: the oldest go first, until it fits; the newest stays", before - after == {"old2.mka", "old1.mka"} and "new.mka" in after, before - after)
else:
    print("(no iamfdec or ffmpeg here: making and rendering aren't checked)")

# ================================================================================ the engine and the apps
eng = (KIT / "apps/qml/Engine.qml").read_text()
check("the engine: its own sound off while Eclipsa plays, opened with each new file, kept in step five times a second",
      "audioOutput: eng.eclipsa ? null : out" in eng and "Eclipsa.open(source.toString())" in eng and "interval: 200" in eng
      and "Eclipsa.sync(mp.playbackState === MediaPlayer.PlayingState, mp.position, mp.playbackRate, out.volume, out.muted)" in eng)
app, core = (KIT / "apps/huginn_app.py").read_text(), (KIT / "apps/huginn_app_core.py").read_text()
check("Music and Video have it; Music lists bare .iamf streams", 'ctx.setContextProperty("Eclipsa", eclipsa)' in app and '".iamf"' in core.split("AUDIO = ", 1)[1].split("\n")[0])
check("Music shows its status, Video flashes it", "eclipsaStatus" in (KIT / "apps/qml/Music.qml").read_text() and "onEclipsaStatusChanged" in (KIT / "apps/qml/Video.qml").read_text())
check("Tempo exports it (.m4a)", '["iamf", "Eclipsa Audio (IAMF)"]' in (KIT / "apps/qml/Tempo.qml").read_text() and 'huginn_iamf.make(str(wav), str(target), title=name)' in (KIT / "apps/huginn_tempo.py").read_text())
import huginn_clips
check("Clips has a preset for it: H.264 with uncompressed sound from MLT, then IAMF", huginn_clips.PRESETS["iamf"]["then"] == "iamf" and "acodec=pcm_s24le" in huginn_clips.PRESETS["iamf"]["args"])
build = (KIT / "scripts/build.sh").read_text()
check("the image builds libiamf's decoder against Ubuntu's codecs, its licence and patent grant alongside",
      "build_iamf" in build and "-DIAMF_ENABLE_BINAURALIZER=OFF -DENABLE_BUILD_CODECS=OFF" in build and "huginn-iamf/PATENTS" in build
      and all(p in (KIT / "config/package-lists/20-desktop.list").read_text() for p in ("libopus0", "libflac14", "libfdk-aac2")))
src = (KIT / "third_party/libiamf/SOURCE.txt").read_text()
check("libiamf and oar recorded by commit, the binaural renderer and test streams left out", "67eaf127c78e4ca02f84c187a1511e731a459ad4" in src
      and "fd429b5bfb4dc0b138bca76d47ea8e6c6482e3a4" in src and not (KIT / "third_party/libiamf/code/dep_external/src/oar/src/renderer/obr").exists())

print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
