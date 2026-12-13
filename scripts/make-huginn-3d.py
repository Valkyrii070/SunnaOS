#!/usr/bin/env python3
"""Make the head responses Huginn's 3D sound for headphones uses (data/spatial/huginn-3d-hrir.wav): one channel per
ear for each speaker of a 7.1.4 layout (ITU-R BS.2051 System J: front ±30°, centre, sides ±90°, rears ±135°, and four
up at 45° elevation, ±45° and ±135°), from the SADIE database's Neumann KU100 (subject 002), diffuse-field
compensated, 48 kHz, 256 taps: Apache 2.0, as Google's Resonance Audio carries it (third_party/SADIE_hrtf_database).
All are scaled by one gain, so stereo in phase in both front speakers peaks at -3 dB at any frequency.

    make-huginn-3d.py <SADIE_hrtf_database/WAV/Subject_002/DFC/48K_24bit> <out folder>
writes huginn-3d-hrir.wav (channel 2k is speaker k's left ear, 2k+1 its right, speakers in SPEAKERS' order) and
huginn-3d.conf, the PipeWire filter chain that uses it (huginn-3d.service runs `pipewire -c` on it)."""
import cmath, math, sys, wave
from pathlib import Path

# (PipeWire's position, SADIE azimuth (anticlockwise, 90 = left), elevation)
SPEAKERS = [("FL", 30, 0), ("FR", 330, 0), ("FC", 0, 0), ("SL", 90, 0), ("SR", 270, 0), ("RL", 135, 0), ("RR", 225, 0),
            ("TFL", 45, 45), ("TFR", 315, 45), ("TRL", 135, 45), ("TRR", 225, 45)]


def load(folder: Path, az: int, el: int) -> tuple:
    with wave.open(str(folder / f"azi_{az}_ele_{el}_DFC.wav")) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (2, 3, 48000), w.getparams()
        raw = w.readframes(w.getnframes())
    s = [int.from_bytes(raw[i:i + 3], "little", signed=True) / 8388608 for i in range(0, len(raw), 3)]
    return s[0::2], s[1::2]


def peak_gain(h: list, bins: int = 1024) -> float:
    return max(abs(sum(v * cmath.exp(-2j * math.pi * k * n / bins) for n, v in enumerate(h))) for k in range(bins // 2 + 1))


HRIR = "/usr/share/huginn/spatial/huginn-3d-hrir.wav"
POSITIONS = ["FL", "FR", "FC", "LFE", "SL", "SR", "RL", "RR", "TFL", "TFR", "TRL", "TRR"]   # 7.1.4, as the sink takes it


def conf() -> str:
    """The filter chain: each speaker through its two ears' responses, summed per ear (LFE through the centre's)."""
    index = {p: i for i, (p, _az, _el) in enumerate(SPEAKERS)}
    nodes, links = [], []
    for pos in POSITIONS:
        nodes.append(f'{{ type = builtin label = copy name = in{pos} }}')
    for ear, side in ((0, "L"), (1, "R")):
        for pos in POSITIONS:
            ch = 2 * index["FC" if pos == "LFE" else pos] + ear
            nodes.append(f'{{ type = builtin label = convolver name = c{pos}{side} config = {{ filename = "{HRIR}" channel = {ch} }} }}')
            links.append(f'{{ output = "in{pos}:Out" input = "c{pos}{side}:In" }}')
        nodes.append(f'{{ type = builtin label = mixer name = a{side} }}')
        nodes.append(f'{{ type = builtin label = mixer name = b{side} }}')
        for i, pos in enumerate(POSITIONS[:8]):
            links.append(f'{{ output = "c{pos}{side}:Out" input = "a{side}:In {i + 1}" }}')
        links.append(f'{{ output = "a{side}:Out" input = "b{side}:In 1" }}')
        for i, pos in enumerate(POSITIONS[8:]):
            links.append(f'{{ output = "c{pos}{side}:Out" input = "b{side}:In {i + 2}" }}')
    ind = "                    "
    return f"""# Sunna OS: 3D sound for headphones. Made by scripts/make-huginn-3d.py; huginn-3d.service runs
# `pipewire -c` on it. A 7.1.4 sink, each speaker heard through a Neumann KU100's two ears where that speaker would
# stand (SADIE database, Apache 2.0: /usr/share/huginn/spatial/README). It's a smart filter: WirePlumber puts it in
# front of the headphones huginn-3d names (the "filters" metadata), and leaves it out for anything else.
context.properties = {{
    log.level = 0
}}
context.spa-libs = {{
    audio.convert.* = audioconvert/libspa-audioconvert
    support.*       = support/libspa-support
}}
context.modules = [
    {{ name = libpipewire-module-rt args = {{ }} flags = [ ifexists nofail ] }}
    {{ name = libpipewire-module-protocol-native }}
    {{ name = libpipewire-module-client-node }}
    {{ name = libpipewire-module-adapter }}
    {{ name = libpipewire-module-filter-chain
        args = {{
            node.description = "3D sound for headphones"
            media.name       = "3D sound for headphones"
            filter.graph = {{
                nodes = [
{chr(10).join(ind + n for n in nodes)}
                ]
                links = [
{chr(10).join(ind + n for n in links)}
                ]
                inputs  = [ {" ".join(f'"in{p}:In"' for p in POSITIONS)} ]
                outputs = [ "bL:Out" "bR:Out" ]
            }}
            capture.props = {{
                node.name             = "huginn_3d"
                media.class           = Audio/Sink
                audio.channels        = {len(POSITIONS)}
                audio.position        = [ {" ".join(POSITIONS)} ]
                filter.smart          = true
                filter.smart.name     = "huginn-3d"
                filter.smart.disabled = true
            }}
            playback.props = {{
                node.name       = "huginn_3d.out"
                node.passive    = true
                audio.channels  = 2
                audio.position  = [ FL FR ]
                stream.dont-remix = true
            }}
        }}
    }}
]
"""


def main(folder: str, outdir: str) -> None:
    folder, outdir = Path(folder), Path(outdir)
    out = str(outdir / "huginn-3d-hrir.wav")
    irs = [load(folder, az, el) for _p, az, el in SPEAKERS]
    fl, fr = irs[0], irs[1]
    worst = max(peak_gain([a + b for a, b in zip(fl[ear], fr[ear])]) for ear in (0, 1))
    gain = 10 ** (-3 / 20) / worst
    frames = len(fl[0])
    chans = [[v * gain for v in ir[ear]] for ir in irs for ear in (0, 1)]
    top = max(abs(v) for c in chans for v in c)
    assert top < 1, top
    data = bytearray()
    for n in range(frames):
        for c in chans:
            data += int(round(c[n] * 8388607)).to_bytes(3, "little", signed=True)
    with wave.open(out, "wb") as w:
        w.setnchannels(len(chans))
        w.setsampwidth(3)
        w.setframerate(48000)
        w.writeframes(bytes(data))
    (outdir / "huginn-3d.conf").write_text(conf())
    print(f"{out}: {len(chans)} channels, {frames} taps, gain {20 * math.log10(gain):.1f} dB, peak sample {top:.3f}")


if __name__ == "__main__":
    main(*sys.argv[1:3])
