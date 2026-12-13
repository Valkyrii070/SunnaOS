"""Check that a synthetic two-hour video fits on the Clips timeline. Usage: clips_long_import_test.py ."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

from PySide6.QtCore import QThread
from PySide6.QtGui import QGuiApplication


def main(src: Path, folder: Path) -> None:
    os.environ["HOME"] = str(folder)                       # (projects go in Videos/Clips/Projects: this one, not the real one)
    sys.path[:0] = [str(src / "apps"), str(src / "shell")]
    import huginn_clips as hc

    recording = folder / "two-hours.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=16x16:r=1:d=7200",
                    "-c:v", "mpeg4", str(recording)], check=True, timeout=60)
    app = QGuiApplication([])
    hc.STORE = folder / "project"
    with patch.object(hc, "melt_has", return_value=False), patch.object(hc.Clips, "_make_thumbs"), \
            patch.object(hc.Clips, "_show_frame"):
        clips = hc.Clips()
        clips.importFiles([str(recording)])
        deadline = time.monotonic() + 35
        while not clips._p["media"] and time.monotonic() < deadline:
            app.processEvents()
            QThread.msleep(10)
        assert clips._p["media"], "The synthetic recording did not import"
        [media] = clips._p["media"]
        assert media["duration"] == 7200, media
        mid = media["id"]

        assert clips.place(mid, "v1", 0.0) == ""
        assert clips.length == 7200, f"Placement ended at {clips.length} seconds"
        clips.undo()
        for how in ("insert", "overwrite"):
            clips.seek(0.0)
            assert clips.edit(mid, how, "v1") == ""
            assert clips.length == 7200, f"{how} ended at {clips.length} seconds"
            clips.undo()

        assert clips.place(mid, "v1", 0.0) == ""
        clips.seek(5400.0)
        clips.markRange("out")
        assert clips.edit(mid, "overwrite", "v1") == ""
        first = min(clips._p["clips"], key=lambda clip: clip["at"])
        assert (first["at"], first["in"], first["out"]) == (0, 0, 5400), first
    print("Clips imported the full synthetic two-hour recording through all three timeline actions")


if __name__ == "__main__":
    if os.geteuid() == 0:
        sys.exit("Run this test as a normal user.")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    with tempfile.TemporaryDirectory(prefix="clips-long-import-") as temp:
        main(Path(sys.argv[1]).resolve(), Path(temp))
