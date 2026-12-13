"""Check the first video import's project frame rate offscreen. Usage: clips_frame_rate_test.py ."""
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
from xml.etree import ElementTree

from PySide6.QtGui import QGuiApplication


def main(src: Path, folder: Path) -> None:
    os.environ["HOME"] = str(folder)                       # (projects go in Videos/Clips/Projects: this one, not the real one)
    sys.path[:0] = [str(src / "apps"), str(src / "shell")]
    import huginn_clips as hc

    app = QGuiApplication([])
    hc.STORE = folder / "project"
    media = {
        "bad.mp4": None,
        "audio.wav": ("audio", 0),
        "still.png": ("image", 0),
        "unknown.mp4": ("video", 0),
        "invalid.mp4": ("video", float("nan")),
        "game.mp4": ("video", 60),
        "fractional.mp4": ("video", 59.94),
        "film.mp4": ("video", 24),
    }
    for name in media:
        (folder / name).touch()

    def probe(path):
        info = media[Path(path).name]
        if info is None:
            raise ValueError("unreadable fixture")
        kind, fps = info
        return dict(kind=kind, fps=fps, duration=2, width=320, height=180, audio=False)

    with patch.object(hc, "probe", probe), patch.object(hc, "melt_has", return_value=False), \
            patch.object(hc.Clips, "_refresh_media"), patch.object(hc.Clips, "_show_frame"):
        def queue(backend, *names):
            pending = []
            with patch.object(backend, "_bg", side_effect=lambda work, done: pending.append((work, done))):
                backend.importFiles([str(folder / name) for name in names])
            [(work, done)] = pending
            return lambda: done(work())

        backend = hc.Clips()
        assert backend.fps == 30
        queue(backend, "bad.mp4", "audio.wav", "still.png", "unknown.mp4", "invalid.mp4")()
        assert backend.fps == 30
        backend = hc.Clips()  # reopen with pending inference and existing media
        queue(backend, "game.mp4", "film.mp4")()
        assert backend.fps == 60
        profile = ElementTree.fromstring(backend._xml(320, 180, export=True)).find("profile")
        assert profile.get("frame_rate_num") == "60"
        backend.undo()
        assert backend.fps == 30
        backend.redo()
        assert backend.fps == 60
        backend.undo()
        queue(backend, "film.mp4")()
        assert backend.fps == 24
        queue(backend, "game.mp4")()
        assert backend.fps == 24

        backend.startOver()
        queue(backend, "fractional.mp4")()
        assert backend.fps == 60
        backend = hc.Clips()
        queue(backend, "film.mp4")()
        assert backend.fps == 60

        backend.startOver()
        backend.setProject("fps", 30)
        backend = hc.Clips()
        queue(backend, "game.mp4")()
        assert backend.fps == 30
        backend.startOver()
        finish = queue(backend, "game.mp4")
        backend.setProject("fps", 25)
        finish()
        assert backend.fps == 25
        backend.startOver()
        finish = queue(backend, "game.mp4")
        backend.startOver()
        finish()
        assert backend.fps == 30 and backend._p["media"] == []
        queue(backend, "film.mp4")()
        assert backend.fps == 24

        legacy = hc.new_project()
        del legacy["fpsPending"]
        for data in (legacy, {"version": 1, "clips": []}):
            (hc.STORE / "project.json").write_text(json.dumps(data), encoding="utf-8")
            backend = hc.Clips()
            queue(backend, "game.mp4")()
            assert backend.fps == 30
    app.processEvents()
    print("Clips first-video frame rate checks passed")


if __name__ == "__main__":
    if os.geteuid() == 0:
        sys.exit("Run this test as a normal user.")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    with tempfile.TemporaryDirectory(prefix="clips-fps-") as temp:
        main(Path(sys.argv[1]).resolve(), Path(temp))
