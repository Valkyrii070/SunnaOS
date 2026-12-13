"""Surround speakers and 3D sound for headphones (apps/huginn_3d.py, Settings › Sound, the Control Centre's tile):
- the head responses and the filter chain made from them;
- which outputs count as headphones;
- what WirePlumber is told to do;
- the speaker layouts a card offers;
- the speaker test's sound;
- stereo fill on and off;
- passthrough;
- leaving the filter out of output and app lists.
The real thing, with PipeWire running, is sound_real_check.sh.
Usage: sound_test.py <kit root>   (never as root)"""
import json, os, re, sys, tempfile, wave
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root")
home = tempfile.mkdtemp(prefix="sound-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/config", XDG_RUNTIME_DIR=home + "/run", QT_QPA_PLATFORM="offscreen")
os.makedirs(home + "/run")
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
import huginn_3d as h3
import huginn_settings as hs

ok = bad = 0
def check(name, cond, extra=""):
    global ok, bad
    if cond:
        ok += 1
    else:
        bad += 1
        print("FAIL", name, extra, flush=True)

# ================================================================================ the head responses and the filter chain
SP = KIT / "config/overlay/usr/share/huginn/spatial"
with wave.open(str(SP / "huginn-3d-hrir.wav")) as w:
    params = w.getparams()
    raw = w.readframes(w.getnframes())
check("the head responses: 22 channels (11 speakers × 2 ears), 48 kHz, 256 taps", (params.nchannels, params.framerate, params.nframes) == (22, 48000, 256), params)
vals = [int.from_bytes(raw[i:i + 3], "little", signed=True) / 8388608 for i in range(0, len(raw), 3)]
energy = [sum(v * v for v in vals[c::22]) for c in range(22)]
speakers = ["FL", "FR", "FC", "SL", "SR", "RL", "RR", "TFL", "TFR", "TRL", "TRR"]
left = {"FL", "SL", "RL", "TFL", "TRL"}
right = {"FR", "SR", "RR", "TFR", "TRR"}
check("each speaker on the left is louder in the left ear, and on the right in the right",
      all(energy[2 * k] > 2 * energy[2 * k + 1] for k, s in enumerate(speakers) if s in left)
      and all(energy[2 * k + 1] > 2 * energy[2 * k] for k, s in enumerate(speakers) if s in right), [round(e, 3) for e in energy])
fc = speakers.index("FC")
check("the centre reaches both ears alike", 0.8 < energy[2 * fc] / energy[2 * fc + 1] < 1.25)
def onset(c):
    return next(i for i, v in enumerate(vals[c::22]) if abs(v) > 0.02)
sl = speakers.index("SL")
check("a sound from the side reaches the far ear later (the head's shadow: ~0.6 ms or more)", onset(2 * sl + 1) - onset(2 * sl) >= 25,
      (onset(2 * sl), onset(2 * sl + 1)))
check("no sample clips", max(abs(v) for v in vals) < 0.99)
conf = (SP / "huginn-3d.conf").read_text()
check("the chain: 24 convolvers (12 speakers × 2 ears, the subwoofer through the centre's)", conf.count("label = convolver") == 24)
check("each convolver reads its own ear of its speaker", all(f'name = c{p}L config = {{ filename = "/usr/share/huginn/spatial/huginn-3d-hrir.wav" channel = {2 * speakers.index(p)} }}' in conf
                                                             and f'name = c{p}R config = {{ filename = "/usr/share/huginn/spatial/huginn-3d-hrir.wav" channel = {2 * speakers.index(p) + 1} }}' in conf
                                                             for p in speakers) and 'name = cLFEL config = { filename = "/usr/share/huginn/spatial/huginn-3d-hrir.wav" channel = 4 }' in conf)
check("a 7.1.4 sink in, two ears out", "audio.position        = [ FL FR FC LFE SL SR RL RR TFL TFR TRL TRR ]" in conf and 'outputs = [ "bL:Out" "bR:Out" ]' in conf)
check("each mixer takes at most 8 inputs (PipeWire's mixer has 8)", max(int(n) for n in re.findall(r'input = "[ab][LR]:In (\d+)"', conf)) <= 8)
check("a smart filter, off until steered, its own name", "filter.smart          = true" in conf and "filter.smart.disabled = true" in conf and 'node.name             = "huginn_3d"' in conf)
readme = (SP / "README").read_text()
check("credited: SADIE, University of York, Neumann KU100, Apache 2.0, and where it came from",
      all(w in readme for w in ("SADIE", "University of York", "KU100", "Apache License", "resonance-audio", "one gain")) and "Apache License" in (SP / "LICENSE-SADIE").read_text())
unit = (KIT / "config/overlay/usr/lib/systemd/user/huginn-3d.service").read_text()
check("the service comes and goes with PipeWire, and runs huginn_3d", "WantedBy=pipewire.service" in unit and "PartOf=pipewire.service" in unit and "huginn_3d.py run" in unit)
check("the generator is in the kit", (KIT / "scripts/make-huginn-3d.py").stat().st_mode & 0o111)

# ================================================================================ which outputs are headphones
def sink(name, props=None, ports=None, active=None, desc=""):
    return {"name": name, "description": desc or name, "properties": props or {}, "ports": ports or [], "active_port": active}
bt_phones = sink("bluez_output.AA.1", {"device.api": "bluez5", "device.form_factor": "headphone", "device.id": "60"})
bt_speaker = sink("bluez_output.BB.1", {"device.api": "bluez5", "device.form_factor": "speaker", "device.icon_name": "audio-speakers-bluetooth"})
usb = sink("alsa_output.usb-headset", {"device.form_factor": "headset"})
jack = sink("alsa_output.pci.analog-stereo", {"device.form_factor": "internal"}, [{"name": "analog-output-speaker", "type": "Speaker"},
                                                                                {"name": "analog-output-headphones", "type": "Headphones"}], "analog-output-headphones")
speakers_now = dict(jack, active_port="analog-output-speaker")
hdmi = sink("alsa_output.pci.hdmi-stereo", {}, [{"name": "hdmi-output-0", "type": "HDMI"}], "hdmi-output-0")
check("headphones: Bluetooth headphones, a USB headset, the jack with headphones in",
      h3.is_headphones(bt_phones) and h3.is_headphones(usb) and h3.is_headphones(jack))
check("not headphones: a Bluetooth speaker, the same jack on its speakers, HDMI", not h3.is_headphones(bt_speaker) and not h3.is_headphones(speakers_now) and not h3.is_headphones(hdmi))
loop = sink("bluez_output.CC", {"device.api": "bluez5", "device.form_factor": "headset", "bluez5.sink-loopback": "true", "device.id": "70"})
dev = sink("bluez_output.CC.1", {"device.api": "bluez5", "device.form_factor": "headset", "bluez5.sink-loopback-target": "true", "device.id": "70"})
check("a headset behind WirePlumber's own Bluetooth loopback: the filter goes in front of the device node", h3.real_target(loop, [loop, dev]) == "bluez_output.CC.1")
check("choose: headphones in use → that target; speakers → none; the filter itself → none",
      h3.choose("bluez_output.AA.1", [bt_phones, hdmi])["target"] == "bluez_output.AA.1" and h3.choose("alsa_output.pci.hdmi-stereo", [bt_phones, hdmi])["target"] == ""
      and h3.choose("huginn_3d", [sink("huginn_3d")])["target"] == "")

calls = []
def fake(argv, timeout=5):
    calls.append(argv)
    if argv[:2] == ["pw-dump", "-N"]:
        return 0, json.dumps([{"id": 7, "type": "PipeWire:Interface:Node", "info": {"props": {"node.name": "phones"}}},
                              {"id": 143, "type": "PipeWire:Interface:Node", "info": {"props": {"node.name": "huginn_3d"}}}])
    if argv[:3] == ["systemctl", "--user", "is-enabled"]:
        return 0, "enabled\n"
    return 0, ""
h3.RUN = fake
check("the filter found by its name", h3.filter_id() == 143)
calls.clear()
h3.steer(143, "bluez_output.AA.1")
check("steering: the target, then switched on, in the filters metadata",
      calls == [["pw-metadata", "-n", "filters", "143", "filter.smart.target", '{"node.name": "bluez_output.AA.1"}', "Spa:String:JSON"],
                ["pw-metadata", "-n", "filters", "143", "filter.smart.disabled", "false", "Spa:String:JSON"]], calls)
calls.clear()
h3.steer(143, "")
check("no headphones: only switched off", calls == [["pw-metadata", "-n", "filters", "143", "filter.smart.disabled", "true", "Spa:String:JSON"]])
h3.write_runtime({"active": True, "headphones": True, "output": "Studio Headphones"})
check("status: on, heard now, through what", h3.status() == {"on": True, "active": True, "headphones": True, "output": "Studio Headphones"})
calls.clear()
h3.switch(True)
h3.switch(False)
check("on and off: the service enabled or disabled, now", calls == [["systemctl", "--user", "enable", "--now", "huginn-3d.service"], ["systemctl", "--user", "disable", "--now", "huginn-3d.service"]])

# ================================================================================ Settings: speakers
def card(name, profiles, active, oid="47"):
    return {"name": name, "properties": {"object.id": oid}, "active_profile": active,
            "profiles": {p: {"description": p, "sinks": 0 if p == "off" else 1, "sources": 1 if "input" in p else 0, "available": True} for p in profiles}}
analog = card("alsa_card.pci-0000_00_1f.3", ["off", "output:analog-stereo+input:analog-stereo", "output:analog-stereo", "output:analog-surround-51+input:analog-stereo",
                                             "output:analog-surround-51", "output:analog-surround-71", "output:analog-surround-21", "output:hdmi-stereo", "input:analog-stereo",
                                             "pro-audio"], "output:analog-surround-51+input:analog-stereo")
s51 = {"index": 5, "name": "alsa_output.pci.analog-surround-51", "channel_map": "front-left,front-right,front-center,lfe,rear-left,rear-right",
       "properties": {"device.id": "47"}, "ports": [{"name": "analog-output-lineout", "type": "Line"}], "active_port": "analog-output-lineout", "formats": ["pcm"]}
sp = hs.parse_speakers(json.dumps([s51]), json.dumps([analog]), s51["name"])
check("the output's speakers, by name, in its order", [c["pos"] for c in sp["channels"]] == ["FL", "FR", "FC", "LFE", "RL", "RR"] and sp["channels"][3]["label"] == "Subwoofer")
check("layouts: the same connector only (no HDMI, no pro audio), each once, fewest speakers first",
      [x["label"] for x in sp["layouts"]] == ["Stereo", "2.1", "5.1", "7.1"] and sp["layout"] == "5.1" and sp["card"] == analog["name"], sp["layouts"])
check("a layout keeps the microphone when it can", next(x["id"] for x in sp["layouts"] if x["label"] == "Stereo") == "output:analog-stereo+input:analog-stereo"
      and next(x["id"] for x in sp["layouts"] if x["label"] == "7.1") == "output:analog-surround-71")
check("analog: nothing to send to a receiver", sp["passthrough"] is None)
hdmi_card = card("alsa_card.pci-0000_01_00.1", ["off", "output:hdmi-stereo", "output:hdmi-surround", "output:hdmi-surround71", "output:hdmi-stereo-extra1",
                                                "output:hdmi-surround-extra1"], "output:hdmi-surround-extra1", "52")
hd = {"index": 9, "name": "alsa_output.pci-0000_01_00.1.hdmi-surround-extra1", "channel_map": "front-left,front-right,rear-left,rear-right,front-center,lfe",
      "properties": {"device.id": "52"}, "ports": [{"name": "hdmi-output-1", "type": "HDMI"}], "active_port": "hdmi-output-1",
      "formats": ["pcm", "ac3-iec61937, format.rate = \"[ 32000, 44100, 48000 ]\"", "eac3-iec61937, format.rate = \"[ 32000, 44100, 48000, 88200, 96000, 176400, 192000 ]\""]}
sp = hs.parse_speakers(json.dumps([hd]), json.dumps([hdmi_card]), hd["name"])
check("HDMI: the layouts of that one HDMI output (-extra1), not the first one's", [x["id"] for x in sp["layouts"]] == ["output:hdmi-stereo-extra1", "output:hdmi-surround-extra1"]
      and sp["layout"] == "5.1", sp["layouts"])
check("HDMI: Dolby Digital and Dolby Digital Plus on (what it's set to now), TrueHD and DTS offered", [(p["id"], p["on"]) for p in sp["passthrough"]] ==
      [("ac3", True), ("eac3", True), ("truehd", False), ("dts", False), ("dtshd", False)])
check("the 3D filter isn't speakers", hs.parse_speakers(json.dumps([{"name": "huginn_3d", "channel_map": "front-left,front-right"}]), "[]", "huginn_3d") == {})
voice = Path(home) / "v.wav"
with wave.open(str(voice), "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(48000)
    w.writeframes(b"".join((1000 + i).to_bytes(2, "little", signed=True) for i in range(100)))
pcm = hs.speaker_pcm(voice, ["FL", "FR", "FC", "LFE", "RL", "RR"], "RL")
frames = [[int.from_bytes(pcm[f * 12 + c * 2: f * 12 + c * 2 + 2], "little", signed=True) for c in range(6)] for f in range(100)]
check("the speaker test: the voice in that one channel of the output's layout, silence in the rest",
      len(pcm) == 1200 and all(fr[4] == 1000 + i and sum(abs(v) for k, v in enumerate(fr) if k != 4) == 0 for i, fr in enumerate(frames)))
os.makedirs(home + "/config/pipewire/pipewire-pulse.conf.d")
Path(home + "/config/pipewire/pipewire-pulse.conf.d/50-huginn-upmix.conf").write_text(hs.upmix_conf(False))
check("stereo fill: the person's file says off", hs.upmix_on() is False)
Path(home + "/config/pipewire/pipewire-pulse.conf.d/50-huginn-upmix.conf").write_text(hs.upmix_conf(True))
check("...and on", hs.upmix_on() is True and "channelmix.upmix-method = psd" in hs.upmix_conf(True))
for d in ("pipewire-pulse.conf.d", "client.conf.d"):
    sysconf = (KIT / f"config/overlay/etc/pipewire/{d}/50-huginn-upmix.conf").read_text()
    check(f"the system's default ({d}): on, passive surround decoding, the subwoofer below 150 Hz",
          "channelmix.upmix        = true" in sysconf and "upmix-method = psd" in sysconf and "lfe-cutoff   = 150" in sysconf)
lst = hs.parse_endpoints(json.dumps([{"name": "phones", "description": "Phones"}, {"name": "huginn_3d", "description": "3D sound for headphones",
                                                                                  "properties": {"filter.smart": "true"}},
                                     {"name": "bluez_output.CC", "description": "Headset", "properties": {"filter.smart": "true", "bluez5.sink-loopback": "true"}}]), "phones")
check("outputs to pick: not the 3D filter, but a Bluetooth headset's own loopback is the headset", [e["name"] for e in lst] == ["phones", "bluez_output.CC"])
streams = json.dumps([{"index": 1, "properties": {"application.name": "Music"}}, {"index": 2, "properties": {"node.name": "huginn_3d.out", "node.link-group": "filter-chain-1-7"}}])
check("apps playing: the filter's own stream isn't one", [x["app"] for x in hs.parse_streams(streams)] == ["Music"])
import huginn_system
check("the Control Centre's app volumes leave it out too", [x["app"] for x in huginn_system.app_streams(streams)] == ["Music"])

# ================================================================================ the pages
page = (KIT / "apps/qml/SetSound.qml").read_text()
check("Sound page: layout, a room to click each speaker in, stereo fill, the receiver, 3D",
      all(w in page for w in ("Backend.setSpeakerLayout(v)", "Backend.testSpeaker(modelData.pos)", "Backend.setUpmix(v)", "Backend.setPassthrough(", "Backend.setSpatial(v)")))
check("Sound page credits the measurements", "University of York's SADIE project" in page)
cc = (KIT / "shell/qml/ControlCentre.qml").read_text()
shell = (KIT / "shell/huginn_shell.py").read_text()
check("a 3D Audio quick tile", 'spatial: { label: "3D Audio", glyph: "headphones" }' in cc and "Status.setSpatial(!Status.spatial.on)" in cc and '"spatial")' in shell)
s = hs.SystemSettings(demo=True)
s.setSpatial(True)
s.setUpmix(False)
check("Settings (preview): 3D on is heard at once on the preview's headphones; stereo fill off", s._state["sound"]["spatial"]["active"] and s._state["sound"]["upmix"] is False)

print(f"{ok} passed, {bad} failed")
sys.exit(1 if bad else 0)
