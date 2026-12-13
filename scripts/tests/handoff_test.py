"""huginn_handoff: a picture or sound edited in another app, and its new version brought back. The other app is a stand-in
here (this test saves where Easel and Tempo would, with their own code). Every way it can go wrong is tried: hostile and
damaged files, a full disk, the other app crashing, this one closing meanwhile, a moved project and a list made by a stranger.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/handoff_test.py .
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path
from unittest import mock

if os.geteuid() == 0:
    sys.exit("run this as an ordinary user")
home = Path(tempfile.mkdtemp(prefix="handoff-"))
os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "config"), XDG_CACHE_HOME=str(home / "cache"), XDG_DATA_HOME=str(home / "data"),
                  XDG_RUNTIME_DIR=str(home), QT_QPA_PLATFORM="offscreen", DBUS_SESSION_BUS_ADDRESS=f"unix:path={home}/none")
ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
sys.path[:0] = [ROOT + "/apps", ROOT + "/shell"]
from PySide6.QtCore import QCoreApplication  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage  # noqa: E402
import huginn_easel as ez  # noqa: E402
import huginn_handoff as hh  # noqa: E402

app = QGuiApplication([])
failures = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"   {extra}"), flush=True)
    if not cond:
        failures.append(name)


def until(test, seconds=20.0):
    end = time.monotonic() + seconds
    while not test() and time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.005)
    return bool(test())


class Other:
    """The other app's process, as far as Handoff sees it: a real one, so its number and start are real."""
    def __init__(self, words):
        self.words, self.file = words, Path(words[-1])
        self.process = subprocess.Popen([sys.executable, "-c", "import sys; sys.exit(int(sys.stdin.readline() or 1))"], stdin=subprocess.PIPE, text=True)
        self.pid, self.poll = self.process.pid, self.process.poll

    def close(self, code=0):
        self.process.communicate(f"{code}\n")


started, came, said, families = [], [], [], []


def start(words):
    started.append(Other(words))
    return started[-1]


project, media, room = home / "Film.clips", home / "Media", home / "room"
project.mkdir()
where = {"home": project, "least": 0.0}


def handoff():
    h = hh.Handoff(None, room, lambda: where["home"], media, look=lambda path: os.path.getsize(path), least=lambda item: where["least"], start=start)
    h.came.connect(lambda item, path, info, family: came.append((item, path, info)) or families.append(family))
    h.said.connect(lambda words, bad: said.append((words, bad)))
    h._timer.setInterval(40)                                      # (a second in the app)
    h.arrive()
    return h


def picture(name, colour, side=40):
    img = QImage(side, side, QImage.Format.Format_RGB32)
    img.fill(QColor(colour))
    img.save(str(home / name))
    return home / name


def paint(file, colour):
    """What Easel does: open it, paint on a new layer, save it in the old one's place."""
    doc = ez.open_any(str(file))
    layer = ez.new_layer("pixel", f"Painted {colour}", doc.w, doc.h)
    layer["image"].fill(QColor(colour))
    doc.layers.append(layer)
    doc.save_easel(str(file))


def colour(path):
    return QImage(path).pixelColor(5, 5).name()


def sound(name, seconds, *more):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=440:duration={seconds}", *more, str(home / name)], check=True)
    return home / name


def length(path):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)], capture_output=True, text=True).stdout)


def swapped(file, data):
    """Put other bytes in a file's place, as a save does."""
    part = file.with_name(".part")
    part.write_bytes(data)
    os.replace(part, file)


def begin(h, item, which, path, name):
    n, m = len(started), len(said)
    h.begin(item, which, str(path), name)
    until(lambda: len(started) > n or len(said) > m)
    return started[-1] if len(started) > n else None


def pictures():
    h = handoff()
    red = picture("Holiday 2023.png", "#ff0000")
    before = red.read_bytes()
    easel = begin(h, "m1", "easel", red, "Holiday 2023.png")
    check("Easel is started with a list of words, on a copy that isn't the original", easel and easel.words[0] == sys.executable and easel.words[1].endswith("huginn_app.py")
          and easel.words[2] == "easel" and room in easel.file.parents and easel.file.name == "Holiday 2023.easel", easel and easel.words)
    check("…in a folder only this person can look into", (easel.file.parent.stat().st_mode & 0o777) == 0o700)
    check("…and it's known to be open there", h.editing("m1", str(red)) == "Easel" and h.editing("m1", "/another.png") == "")
    h.begin("m1", "easel", str(red), "Holiday 2023.png")
    check("asked for again: it's said, and not opened twice", len(started) == 1 and "already open" in said[0][0], said)
    until(lambda: False, 0.3)
    check("nothing comes while nothing is saved", not came)
    paint(easel.file, "#00ff00")
    until(lambda: came)
    first = came[0][1]
    check("saved there: the new picture comes", came[0][0] == "m1" and first == str(media / "Holiday 2023 (edited).png") and colour(first) == "#00ff00" and came[0][2] > 0, came)
    check("…and the original is as it was", red.read_bytes() == before)
    check("…and it's said which files it was before, as another may have its name by now", families[0] == [str(red), first], families)
    paint(easel.file, "#0000ff")
    until(lambda: len(came) > 1)
    second = came[1][1]
    check("saved once more: another file, so the one before can be gone back to", second == str(media / "Holiday 2023 (edited 2).png") and colour(second) == "#0000ff"
          and colour(first) == "#00ff00", came)
    easel.close()
    until(lambda: not h.editing("m1", str(home / "Holiday 2023.png")))
    check("Easel closed: the working copy is gone, and nothing is written down", not list(room.iterdir()) and not (project / hh.LIST).exists(), list(room.iterdir()))

    again = begin(h, "m1", "easel", first, "Holiday 2023.png")
    check("edited again, from the first version: it has that one's layers", len(ez.open_any(str(again.file)).layers) == 2, len(ez.open_any(str(again.file)).layers))
    paint(again.file, "#ffffff")
    again.close()                                                 # (saved, and closed at once)
    until(lambda: len(came) > 2)
    check("saved and closed at once: it still comes", len(came) == 3 and colour(came[2][1]) == "#ffffff", came)
    until(lambda: not list(room.iterdir()))
    said.clear()
    begin(h, "m2", "easel", picture("odd.png", "#123456").with_name("not there.png"), "gone.png")
    check("a picture that isn't there: said, nothing left behind", said and "couldn't be opened in Easel" in said[0][0] and not list(room.iterdir()) and not h.editing("m2", str(home / "Blue.png")), said)
    h.leave()


def hostile():
    came.clear()
    said.clear()
    h = handoff()
    easel = begin(h, "m1", "easel", home / "Holiday 2023.png", "Holiday 2023.png")
    good = easel.file.read_bytes()
    secret = picture("secret.png", "#abcdef")

    def refused(name, how, words=""):
        said.clear()
        files = sorted(media.iterdir())
        how()
        until(lambda: said, 10)
        check(f"{name}: said, and the last good version stays", len(said) == 1 and said[0][1] and words in said[0][0] and not came and sorted(media.iterdir()) == files, said)

    def link():
        easel.file.unlink()
        easel.file.symlink_to(secret)

    def pipe():
        easel.file.unlink()
        os.mkfifo(easel.file)
    refused("a link to another file", link, "link")
    refused("a pipe", pipe, "ordinary file")
    refused("half a picture", lambda: swapped(easel.file, good[:len(good) // 2]), "damaged")
    refused("a picture of another kind", lambda: swapped(easel.file, secret.read_bytes()))
    refused("an empty file", lambda: swapped(easel.file, b""), "empty")
    with mock.patch.dict(hh.APPS, {"easel": hh.App("Easel", ".easel", 100)}):
        refused("one that's too big", lambda: swapped(easel.file, good), "too big")
    real, full = hh.huginn_store.copy_file, OSError(28, "No space left on device")

    def no_room(src, dst, **how):
        if str(dst).endswith(".easel"):                           # (the picture fits, its layers don't)
            raise full
        return real(src, dst, **how)
    with mock.patch.object(hh.huginn_store, "copy_file", no_room):
        refused("a full disk", lambda: swapped(easel.file, good), "No space left")
    said.clear()
    paint(easel.file, "#00ff00")
    until(lambda: came)
    check("and a good one after all that is taken", len(came) == 1 and not said, (came, said))
    check("nothing half done is left in the working folder", [p.name for p in easel.file.parent.iterdir()] == [easel.file.name], list(easel.file.parent.iterdir()))
    easel.close()
    until(lambda: not h.editing("m1", str(home / "Holiday 2023.png")))
    h.leave()


def comings_and_goings():
    came.clear()
    said.clear()
    h = handoff()
    red, blue = home / "Holiday 2023.png", picture("Blue.png", "#0000ff")
    one, two = begin(h, "m1", "easel", red, "Holiday 2023.png"), begin(h, "m2", "easel", blue, "Blue.png")
    paint(one.file, "#111111")
    paint(two.file, "#222222")
    until(lambda: len(came) == 2)
    check("two at once: each comes back as itself", sorted((i, colour(p)) for i, p, _ in came) == [("m1", "#111111"), ("m2", "#222222")], came)

    h.leave()                                                     # this app closes; the others go on
    came.clear()
    paint(one.file, "#333333")
    two.close()
    moved = home / "Renamed.clips"
    project.rename(moved)
    where["home"] = moved
    h = handoff()
    check("opened again, the project renamed meanwhile: what's still open there is known", h.editing("m1", str(home / "Holiday 2023.png")) == "Easel" and h.editing("m2", str(home / "Blue.png")) == "", (h.editing("m1", str(home / "Holiday 2023.png")), h.editing("m2", str(home / "Blue.png"))))
    until(lambda: came)
    check("…and what was saved meanwhile comes", [(i, colour(p)) for i, p, _ in came] == [("m1", "#333333")], came)

    one.close(1)                                                  # a crash
    until(lambda: not h.editing("m1", str(home / "Holiday 2023.png")))
    check("the other app crashed: the working copy is kept, for what it recovers", one.file.exists() and (moved / hh.LIST).exists())
    came.clear()
    paint(one.file, "#444444")                                    # (Easel started by hand, and its recovered picture saved)
    until(lambda: came)
    check("…and that still comes", came and colour(came[0][1]) == "#444444", came)
    back = begin(h, "m1", "easel", red, "Holiday 2023.png")
    check("edited again after a crash: it goes on with that copy", back.file == one.file)
    back.close()
    until(lambda: not one.file.exists())
    h.leave()
    for folder in room.iterdir():                                 # (m2's: closed while nobody looked)
        os.utime(folder, (0, 0))
    h = handoff()
    check("one nobody came back to is cleared after a week", not list(room.iterdir()), list(room.iterdir()))

    outside = home / "outside"
    outside.mkdir()
    (outside / "Holiday.easel").write_bytes(b"x")
    (room / "0123456789ab").symlink_to(outside)
    row = {"id": "0123456789ab", "item": "m1", "app": "easel", "name": "Holiday.easel", "family": ["/a.png"], "seen": [1, 2, 3], "pid": 1, "born": ""}
    hostile = [row, dict(row, id="../outside"), dict(row, name="../../outside/Holiday.easel"), dict(row, app="terminal"), dict(row, seen="x"), dict(row, item=5), dict(row, family=[5]), 7, None]
    (moved / hh.LIST).write_text(json.dumps({"edits": hostile}))
    came.clear()
    h = handoff()
    until(lambda: False, 0.4)
    check("a list made by a stranger: nothing outside the app's own room is read or taken away", not came and not h._edits and (outside / "Holiday.easel").exists(), h._edits)
    for text in ("{", "[]", '{"edits": 4}'):
        (moved / hh.LIST).write_text(text)
        handoff()
    check("…and one that makes no sense is fine too", True)
    (room / "0123456789ab").unlink()


def sounds():
    came.clear()
    said.clear()
    h = handoff()
    song = sound("Song.mp3", 2)
    before = song.read_bytes()
    tempo = begin(h, "m5", "tempo", song, "Song.mp3")
    check("an MP3 goes to Tempo as a WAV, which it can always save", tempo and tempo.words[2] == "tempo" and tempo.file.name == "Song.wav" and tempo.file.read_bytes()[:4] == b"RIFF"
          and abs(length(tempo.file) - 2) < 0.1, said)
    where["least"] = 2.0
    swapped(tempo.file, sound("short.wav", 1).read_bytes())
    until(lambda: came or said)
    check("a shorter one that comes back has silence up to its old length", came and came[0][1] == str(media / "Song (edited).wav") and abs(length(came[0][1]) - 2) < 0.01, (came, said))
    check("…and the original is as it was", song.read_bytes() == before)
    where["least"] = 0.0
    for name, data in (("a sound cut short", (home / "short.wav").read_bytes()[:9000]), ("a playlist called .wav", b"#EXTM3U\n#EXT-X-TARGETDURATION:9\n#EXTINF:9,\nfile:///etc/passwd\n"),
                       ("an MP3 called .wav", before)):
        came.clear()
        said.clear()
        swapped(tempo.file, data)
        until(lambda: said or came)
        check(f"{name}: said, and not taken", not came and len(said) == 1 and "damaged" in said[0][0], (came, said))
    tempo.close()
    h.leave()


try:
    for part in (pictures, hostile, comings_and_goings, sounds):
        part()
except Exception:
    traceback.print_exc()
    failures.append("stopped")
for other in started:
    if other.poll() is None:
        other.close()
shutil.rmtree(home, ignore_errors=True)
print(f"\n{'all fine' if not failures else f'failed: {failures}'}", flush=True)
os._exit(1 if failures else 0)
