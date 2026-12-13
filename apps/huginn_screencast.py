#!/usr/bin/env python3
"""Record the screen to a video file, the way a Wayland desktop allows it.

    huginn_screencast.py /path/to/output.webm
    huginn_screencast.py --ring FOLDER --seconds 30     the last half minute, kept (bug reports: huginn_gametest.py)

It asks the desktop's own "share your screen" service (the xdg-desktop-portal ScreenCast interface) for a screen or
a window; the desktop shows its picker, so you choose what is recorded and nothing is captured behind your back. The
picture stream it hands back (PipeWire) is written to the file by GStreamer. Prints STARTED when recording begins;
stop it with Ctrl+C or SIGTERM, and the file is finished properly. Prints ERROR: … and exits 1 when it can't.

Records what the computer is playing too, unless --no-sound is given (and carries on silently if sound can't be
captured).

With --ring it keeps only the last stretch: short WebM pieces (PIECE seconds each, at most 1280×720 and 30 frames a
second, so the game in front loses as little as can be) in FOLDER: a few files (part00000.mkv or .webm and on) written
over in turn, the oldest first. H.264 when the computer has it (the graphics card's own encoder first, then x264:
both come with Ubuntu's media formats, chosen at installation), else VP8. huginn_bugcapture.py joins the newest
into one clip when a bug is captured, and makes it an MP4.

Needs: python3-gi, xdg-desktop-portal with a backend for the desktop, PipeWire, and
gstreamer1.0-pipewire with gstreamer1.0-plugins-good (VP8, WebM, PulseAudio) and -base (Opus); H.264 in MP4 is used
instead when x264 is there.
"""
import os
import shutil
import signal
import subprocess
import sys
import time
import uuid


def pipeline(fd: int, node: int, target: str, sound: bool = False) -> list:
    """The GStreamer command that turns the screen's stream (and, with `sound`, what the computer is playing) into a
    video file. The sound is whatever comes out of the speakers ("the monitor of the default output"), not the microphone."""
    mp4 = target.endswith(".mp4")
    video = ["pipewiresrc", f"fd={fd}", f"path={node}", "do-timestamp=true", "keepalive-time=1000", "!", "videorate", "!", "videoconvert", "!", "queue", "!"]
    video += ["x264enc", "speed-preset=veryfast", "tune=zerolatency", "bitrate=6000", "!", "video/x-h264,profile=main", "!"] if mp4 else \
             ["vp8enc", "deadline=1", "cpu-used=8", "target-bitrate=6000000", "keyframe-max-dist=60", "!"]
    out = ["gst-launch-1.0", "-e", "mp4mux" if mp4 else "webmmux", "name=mux", "!", "filesink", f"location={target}"] + video + ["queue", "!", "mux."]
    if sound:
        out += ["pulsesrc", "device=@DEFAULT_MONITOR@", "do-timestamp=true", "!", "audioconvert", "!", "audioresample", "!", "opusenc", "bitrate=128000", "!", "queue", "!", "mux."]
    return out


PIECE = 5
# The ring's encoders, the lightest on the game first: the graphics card's own (VA-API: GStreamer's bad plugins,
# which "Media formats from Ubuntu" adds at installation), x264 (the ugly plugins, from the same), then VP8, which is
# always there. The H.264 ones write Matroska pieces, VP8 WebM; huginn_bugcapture makes the clip an MP4 either way
# when it can.
RING_ENCODERS = ("vah264enc", "vah264lpenc", "x264enc", "vp8enc")


def gst_has(element: str) -> bool:
    try:
        return subprocess.run(["gst-inspect-1.0", "--exists", element], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def ring_encoders(exists=gst_has) -> list:
    """The ring's encoders this computer has, in the order to try them (VA-API's need h264parse, which comes with them)."""
    parse = exists("h264parse")
    return [e for e in RING_ENCODERS[:-1] if exists(e) and (parse or e == "x264enc")] + ["vp8enc"]


def ring_pipeline(source: list, folder: str, seconds: int, sound: bool = False, encoder: str = "vp8enc", parse: bool = True) -> list:
    """The GStreamer command that keeps the last `seconds` of `source` (its elements, up to the first "!") as
    pieces in `folder`, with what the computer plays when `sound`, encoded by `encoder` (RING_ENCODERS)."""
    keep = max(3, -(-int(seconds) // PIECE) + 2)                 # a piece more each side: the one being written, and its partner
    h264 = encoder != "vp8enc"
    out = ["gst-launch-1.0", "-e", "splitmuxsink", "name=mux", f"location={folder}/part%05d.{'mkv' if h264 else 'webm'}",
           f"muxer-factory={'matroskamux' if h264 else 'webmmux'}", f"max-size-time={PIECE * 1_000_000_000}", f"max-files={keep}", "send-keyframe-requests=true"]
    fmt = "NV12" if encoder.startswith("va") else "I420"
    out += source + ["!", "videorate", "max-rate=30", "!", "videoscale", "!", "videoconvert", "!",
                     f"video/x-raw,format={fmt},width=[16,1280],height=[16,720],pixel-aspect-ratio=1/1", "!", "queue", "!"]
    if encoder.startswith("va"):
        out += [encoder, "bitrate=5000", "key-int-max=150", "!", "h264parse"]
    elif encoder == "x264enc":
        out += ["x264enc", "speed-preset=ultrafast", "tune=zerolatency", "bitrate=5000", "key-int-max=150"] + (["!", "h264parse"] if parse else [])
    else:
        out += ["vp8enc", "deadline=1", "cpu-used=16", "target-bitrate=4000000", "keyframe-max-dist=150", "threads=4"]
    out += ["!", "queue", "!", "mux.video"]
    if sound:
        out += ["pulsesrc", "device=@DEFAULT_MONITOR@", "do-timestamp=true", "!", "audioconvert", "!", "audioresample", "!",
                "opusenc", "bitrate=96000", "!", "queue", "!", "mux.audio_0"]
    return out


def clear_ring(folder: str) -> None:
    try:
        for f in os.listdir(folder):
            if f.startswith("part") and f.endswith((".webm", ".mkv")):
                os.unlink(os.path.join(folder, f))
    except OSError:
        pass


def ring_start(source: list, folder: str, seconds: int, sound: bool, encoders: list, popen=subprocess.Popen, settle: float = 3.0, say=print):
    """Start the ring with the first encoder that keeps going (a graphics card's encoder can be listed and still
    refuse), with sound, else without: (the process, the encoder), or (None, "") when none would."""
    parse = gst_has("h264parse")
    for with_sound in ([True, False] if sound else [False]):
        for enc in encoders:
            clear_ring(folder)
            proc = popen(ring_pipeline(source, folder, seconds, with_sound, enc, parse), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.PIPE, text=True)
            until = time.monotonic() + settle
            while time.monotonic() < until and proc.poll() is None:
                time.sleep(0.1)
            if proc.poll() is None:
                if sound and not with_sound:
                    say("NOTE: the computer's sound couldn't be recorded, so the clips are silent.")
                return proc, enc
    return None, ""


def main() -> int:
    ring = "--ring" in sys.argv[1:]
    seconds = 30
    args, it = [], iter(sys.argv[1:])
    for a in it:
        if a == "--ring":
            continue
        if a == "--seconds":
            try:
                seconds = max(5, min(300, int(next(it, "30"))))
            except ValueError:
                seconds = 30
        elif a != "--no-sound":
            args.append(a)
    if len(args) != 1:
        print("ERROR: say where to save the recording.", flush=True)
        return 1
    target, want_sound = args[0], "--no-sound" not in sys.argv[1:]
    if not shutil.which("gst-launch-1.0"):
        print("ERROR: GStreamer isn't installed, so the screen can't be recorded.", flush=True)
        return 1
    try:
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib
    except (ImportError, ValueError):
        print("ERROR: the part that talks to the desktop (python3-gi) isn't installed.", flush=True)
        return 1
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    except GLib.Error:
        print("ERROR: couldn't reach the desktop session.", flush=True)
        return 1
    name, path, iface = "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop", "org.freedesktop.portal.ScreenCast"
    sender = bus.get_unique_name().lstrip(":").replace(".", "_")
    loop, state = GLib.MainLoop(), {"session": "", "gst": None, "code": 1}

    def fail(why: str) -> None:
        print("ERROR: " + why, flush=True)
        loop.quit()

    def ask(method: str, args: tuple, then) -> None:
        """Call the portal; `then(results)` runs when the desktop (and you, at its picker) have answered."""
        token = "huginn" + uuid.uuid4().hex[:10]
        request = f"{path}/request/{sender}/{token}"
        sub = [0]

        def answered(_bus, _sender, _path, _iface, _signal, params):
            bus.signal_unsubscribe(sub[0])
            code, results = params.unpack()
            if code != 0:
                fail("Nothing was chosen to record." if code == 1 else "The desktop wouldn't share the screen.")
            else:
                then(results)
        sub[0] = bus.signal_subscribe(name, "org.freedesktop.portal.Request", "Response", request, None, Gio.DBusSignalFlags.NONE, answered)
        options = dict(args[-1], handle_token=GLib.Variant("s", token))
        try:
            bus.call_sync(name, path, iface, method, GLib.Variant(SIGNATURES[method], args[:-1] + (options,)), None, Gio.DBusCallFlags.NONE, 30000, None)
        except GLib.Error as err:
            bus.signal_unsubscribe(sub[0])
            fail("This desktop has no screen-sharing service: " + err.message[:120])

    SIGNATURES = {"CreateSession": "(a{sv})", "SelectSources": "(oa{sv})", "Start": "(osa{sv})"}

    def created(results):
        state["session"] = results["session_handle"]
        ask("SelectSources", (state["session"], {"types": GLib.Variant("u", 3), "multiple": GLib.Variant("b", False), "cursor_mode": GLib.Variant("u", 2)}), lambda _r: ask("Start", (state["session"], "", {}), started))

    def started(results):
        streams = results.get("streams") or []
        if not streams:
            fail("The desktop shared nothing.")
            return
        node = streams[0][0]
        try:
            reply, fds = bus.call_with_unix_fd_list_sync(name, path, iface, "OpenPipeWireRemote", GLib.Variant("(oa{sv})", (state["session"], {})), None, Gio.DBusCallFlags.NONE, 30000, None, None)
            fd = fds.get(reply.unpack()[0])
        except GLib.Error as err:
            fail("Couldn't open the screen's stream: " + err.message[:120])
            return
        os.makedirs(target if ring else (os.path.dirname(target) or "."), exist_ok=True)
        state.update(fd=fd, node=node)
        launch(want_sound)
        if state["gst"] is None:
            return
        print("STARTED" + (f" {state['encoder']}" if ring else ""), flush=True)
        GLib.timeout_add(500, watch)

    def launch(sound: bool) -> None:
        state.update(sound=sound, since=time.monotonic())
        if ring:                                                   # (it waits a moment on each encoder it tries)
            source = ["pipewiresrc", f"fd={state['fd']}", f"path={state['node']}", "do-timestamp=true", "keepalive-time=1000"]
            proc, enc = ring_start(source, target, seconds, sound, ring_encoders(),
                                   popen=lambda argv, **kw: subprocess.Popen(argv, pass_fds=[state["fd"]], **kw), say=lambda line: print(line, flush=True))
            if proc is None:
                fail("the screen couldn't be recorded: none of this computer's video encoders would start.")
            state.update(gst=proc, sound=False, encoder=enc)              # (any sound fallback is done already)
            return
        argv = pipeline(state["fd"], state["node"], target, sound)
        state["gst"] = subprocess.Popen(argv, pass_fds=[state["fd"]], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)

    def watch() -> bool:
        gst = state["gst"]
        if gst is not None and gst.poll() is not None:              # the recorder ended by itself: the window closed, or it broke
            err = (gst.stderr.read() or "").strip().splitlines()
            if gst.returncode != 0 and state.get("sound") and not state.get("stopping") and time.monotonic() - state["since"] < 4:
                print("NOTE: the computer's sound couldn't be recorded, so this video is silent.", flush=True)
                try:
                    os.unlink(target)
                except OSError:
                    pass
                launch(False)                                      # the picture is what matters: carry on without sound
                return True
            state["code"] = 0 if gst.returncode == 0 else 1
            if gst.returncode != 0:
                print("ERROR: the recording stopped: " + (err[-1][:160] if err else "no reason given"), flush=True)
            loop.quit()
            return False
        return True

    def stop(*_args) -> bool:
        gst = state["gst"]
        if gst is None:
            loop.quit()
        elif gst.poll() is None:
            state["stopping"] = True
            gst.send_signal(signal.SIGINT)                          # with -e this ends the file properly
        return True

    for sig in (signal.SIGINT, signal.SIGTERM):
        GLib.unix_signal_add(GLib.PRIORITY_HIGH, sig, stop)
    ask("CreateSession", ({"session_handle_token": GLib.Variant("s", "huginn" + uuid.uuid4().hex[:10])},), created)
    loop.run()
    gst = state["gst"]
    if gst is not None:
        try:
            gst.wait(timeout=10)
            state["code"] = 0 if gst.returncode == 0 else state["code"]
        except subprocess.TimeoutExpired:
            gst.kill()
    return state["code"]


if __name__ == "__main__":
    sys.exit(main())
