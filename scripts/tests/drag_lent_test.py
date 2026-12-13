"""Clips and Tempo remember where a file is. One that another app only lent for a drag (huginn_dragout's shelf) is gone a
day later, so they keep a copy of their own; a file of yours stays where it is. Needs ffmpeg.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/drag_lent_test.py .
"""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("run this as an ordinary user")
home = Path(tempfile.mkdtemp(prefix="drag-lent-"))
os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "config"), XDG_CACHE_HOME=str(home / "cache"), XDG_DATA_HOME=str(home / "data"),
                  QT_QPA_PLATFORM="offscreen")
ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
sys.path[:0] = [str(ROOT / "apps"), str(ROOT / "shell")]
for folder in ("Videos", "Music", "Pictures"):
    (home / folder).mkdir()
from PySide6.QtGui import QColor, QGuiApplication, QImage  # noqa: E402
import huginn_clips  # noqa: E402
import huginn_dragout as dragout  # noqa: E402
import huginn_tempo  # noqa: E402

failures = []
app = QGuiApplication(sys.argv[:1])


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"   {extra}"), flush=True)
    if not cond:
        failures.append(name)


def until(test, seconds=30.0):
    end = time.monotonic() + seconds
    while not test() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    return bool(test())


def lent(name):
    """A place on the shelf, as Shelf.put makes one."""
    return os.path.join(tempfile.mkdtemp(prefix=dragout.ENTRY, dir=dragout.private_folder()), name)


def a_day_later():
    dragout.clear_old(time.time() + dragout.KEEP_SECONDS + 60)


picture = QImage(320, 180, QImage.Format.Format_RGB32)
picture.fill(QColor("#3377aa"))
from_easel, mine = lent("Poster.png"), str(home / "Pictures/mine.png")
picture.save(from_easel)
picture.save(mine)
clips = huginn_clips.Clips()
said = []
clips.said.connect(lambda words, bad: said.append(words))
clips.importFiles([dragout.file_url(from_easel), dragout.file_url(mine)])
until(lambda: len(clips._p["media"]) == 2)
media = {m["name"]: m["path"] for m in clips._p["media"]}
a_day_later()
check("Clips: a lent picture is kept in Videos/Clips/Media, and still there when the shelf is cleared",
      not os.path.exists(from_easel) and media.get("Poster.png") == str(home / "Videos/Clips/Media/Poster.png") and os.path.isfile(media["Poster.png"]), (media, said))
check("…and a file of yours stays where it is", media.get("mine.png") == mine, media)

# a picture of the same name is missing from the project: the lent one is brought in, not pointed to on the shelf
os.remove(media["Poster.png"])
again = lent("Poster.png")
picture.save(again)
clips.importFiles([again])
until(lambda: len(clips._p["media"]) == 3, 10)
check("Clips: one lent in place of a missing file isn't remembered on the shelf", all(str(dragout.shelf_folder()) not in m["path"] for m in clips._p["media"]),
      [m["path"] for m in clips._p["media"]])
nonsense = lent("broken.mp4")
Path(nonsense).write_text("no film")
said.clear()
clips.importFiles([nonsense])
until(lambda: said, 10)
check("…and one that can't be read leaves no copy behind", said and not (home / "Videos/Clips/Media/broken.mp4").exists(), said)

film = lent("Boat.mp4")
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=160x90:r=25:d=1", "-c:v", "mpeg4", film], check=True)
tempo = huginn_tempo.Tempo()
tempo.importFiles([dragout.file_url(film)])
kept = tempo._p["video"]["file"]
a_day_later()
check("Tempo: a lent film is kept among the songs", not os.path.exists(film) and kept == str(home / "Music/Tempo/Media/Boat.mp4") and os.path.isfile(kept), kept)
print(f"\n{'all fine' if not failures else f'failed: {failures}'}", flush=True)
os._exit(1 if failures else 0)
