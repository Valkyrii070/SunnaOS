"""Exercise Clips' Save Frame action during playback in a crash-isolated process.

Usage: clips_saveframe_stress_test.py REPO_ROOT [SEED]
Requires MLT's Python bindings and ffmpeg. Uses generated footage and a temporary home.
"""
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import time


SAVE_COUNT = 220


def exercise(repo, source, seed):
    sys.path[:0] = [str(repo / "apps"), str(repo / "shell")]
    from PySide6.QtGui import QGuiApplication, QImageReader
    import huginn_clips as hc

    assert hc.mlt is not None, "Save Frame playback test needs MLT's Python bindings"
    app = QGuiApplication([])
    clips = hc.Clips(False, "", provider=hc.FrameProvider())
    rng = random.Random(seed)
    saved = []
    errors = []

    def notice(message, error):
        if message.startswith("Saved the frame to Pictures/Clips: "):
            saved.append(message.removeprefix("Saved the frame to Pictures/Clips: "))
        elif error and "save that frame" in message:
            errors.append(message)

    def wait_until(condition, timeout):
        deadline = time.monotonic() + timeout
        while not condition() and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.005)
        return condition()

    clips.said.connect(notice)
    try:
        clips.importFiles([str(source)])
        assert wait_until(lambda: len(clips._p["media"]) == 1, 60), "Generated clip did not import"
        clips._p.update(size="720p", fps=25)
        problem = clips.place(clips._p["media"][0]["id"], "v1", 0.0)
        assert not problem, problem
        clips.play()
        for batch in range(SAVE_COUNT // 2):
            # Loop well before the end of the source, so a natural stop cannot mask a playback failure.
            if clips._head >= 8:
                clips.seek(0.0)
            start = clips._head
            target = start + rng.uniform(0.01, 0.12)
            assert wait_until(lambda: clips._head >= target, 10), f"Playback stopped advancing at batch {batch}"
            paths = []
            for _ in range(2):
                assert clips.playing, f"Playback stopped before save {2 * batch + len(paths) + 1}"
                path = clips.saveFrame()
                assert path, f"Save Frame did not return a path at batch {batch}"
                paths.append(Path(path))
            if rng.random() < 0.4:
                # Change the playing graph while both saves can still be rendering.
                clips.setTrack("v1", "gain", rng.uniform(-12.0, 0.0))
                clips._ensure_engine()
            assert wait_until(lambda: len(saved) >= 2 * (batch + 1) or errors, 60), f"Save timed out at batch {batch}"
            assert not errors, errors
            assert set(saved[-2:]) == {path.name for path in paths}, f"Unexpected save results at batch {batch}"
            for path in paths:
                reader = QImageReader(str(path), b"png")
                image = reader.read()
                assert not image.isNull(), f"{path.name}: {reader.errorString()}"
                assert (image.width(), image.height()) == (1280, 720), f"{path.name}: got {image.size()}"
            assert clips.playing, f"Playback stopped after batch {batch}"
        start = clips._head
        assert wait_until(lambda: clips._head > start, 10), "Playback did not advance after the last save"
    finally:
        clips.leaving()


def main():
    if os.geteuid() == 0:
        sys.exit("not as root")
    if len(sys.argv) > 1 and sys.argv[1] == "--child":
        exercise(Path(sys.argv[2]), Path(sys.argv[3]), int(sys.argv[4]))
        return
    repo = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path("/src")
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 15
    with tempfile.TemporaryDirectory(prefix="clips-saveframe-") as folder:
        home = Path(folder)
        env = os.environ.copy()
        env.update(HOME=folder, XDG_DATA_HOME=str(home / "data"), XDG_CACHE_HOME=str(home / "cache"),
                   XDG_CONFIG_HOME=str(home / "config"), XDG_STATE_HOME=str(home / "state"),
                   XDG_PICTURES_DIR=str(home / "Pictures"), QT_QPA_PLATFORM="offscreen", PYTHONUNBUFFERED="1")
        source = home / "test.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=15",
                        "-f", "lavfi", "-i", "sine=frequency=440:duration=15", "-shortest",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(source)],
                       env=env, check=True, timeout=60)
        result = subprocess.run([sys.executable, "-X", "faulthandler", __file__, "--child", str(repo), str(source), str(seed)],
                                env=env, capture_output=True, text=True, timeout=300)
        if result.returncode:
            print(result.stdout, end="")
            print(result.stderr, end="", file=sys.stderr)
            sys.exit(f"Save Frame playback test failed (child exit {result.returncode}, seed {seed})")
    print(f"{SAVE_COUNT} full-size PNGs saved while playing, including during edits (seed {seed})")


if __name__ == "__main__":
    main()
