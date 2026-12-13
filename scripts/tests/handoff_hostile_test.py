"""Hostile tests for Edit in Easel / Edit in Tempo (apps/huginn_handoff.py and apps/huginn_clips_edits.py).

Complements handoff_test.py and clips_edit_in_ui.py with races, hostile headers, zip bombs, odd names,
disk/permission failures, and concurrent project changes.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/handoff_hostile_test.py .
"""
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import zipfile
import zlib
from pathlib import Path
from unittest import mock

if os.geteuid() == 0:
    sys.exit("run this as an ordinary user")

home = Path(tempfile.mkdtemp(prefix="handoff-hostile-"))
os.environ.update(
    HOME=str(home),
    XDG_CONFIG_HOME=str(home / "config"),
    XDG_CACHE_HOME=str(home / "cache"),
    XDG_DATA_HOME=str(home / "data"),
    XDG_RUNTIME_DIR=str(home),
    QT_QPA_PLATFORM="offscreen",
    DBUS_SESSION_BUS_ADDRESS=f"unix:path={home}/none",
)
ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
sys.path[:0] = [ROOT + "/apps", ROOT + "/shell"]

from PySide6.QtCore import QCoreApplication  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage  # noqa: E402
import huginn_easel as ez  # noqa: E402
import huginn_handoff as hh  # noqa: E402

app = QGuiApplication([])
ok_count = 0
failures = []


def check(name, cond, extra=""):
    global ok_count
    if cond:
        ok_count += 1
        print(f"ok   {name}", flush=True)
    else:
        failures.append((name, extra))
        print(f"FAIL {name}   {extra}", flush=True)


def until(pred, seconds=15.0):
    end = time.monotonic() + seconds
    while not pred() and time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.005)
    return bool(pred())


class FakeApp:
    """Stand-in process for Easel or Tempo."""
    def __init__(self, words):
        self.words = words
        self.file = Path(words[-1])
        self.proc = subprocess.Popen(
            [sys.executable, "-c", "import sys; sys.exit(int(sys.stdin.readline() or 0))"],
            stdin=subprocess.PIPE,
            text=True,
        )
        self.pid = self.proc.pid
        self.poll = self.proc.poll

    def close(self, code=0):
        if self.proc.poll() is None:
            self.proc.communicate(f"{code}\n")


all_procs = []


def make_env(label):
    base = home / label
    project = base / "Film.clips"
    media = base / "Media"
    room = base / "room"
    project.mkdir(parents=True, exist_ok=True)
    media.mkdir(parents=True, exist_ok=True)
    state = {"home": project, "least": 0.0, "look": lambda p: os.path.getsize(p)}
    started, came, said = [], [], []

    def start(words):
        p = FakeApp(words)
        all_procs.append(p)
        started.append(p)
        return p

    h = hh.Handoff(
        None,
        room,
        lambda: state["home"],
        media,
        look=lambda p: state["look"](p),
        least=lambda _item: state["least"],
        start=start,
    )
    h.came.connect(lambda item, path, info, fam: came.append((item, path, info, fam)))
    h.said.connect(lambda msg, bad: said.append((msg, bad)))
    h._timer.setInterval(30)
    h.arrive()
    return h, project, media, room, state, started, came, said


def make_png(path: Path, colour: str, w: int = 32, h: int = 32) -> Path:
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor(colour))
    img.save(str(path), "PNG")
    return path


def make_wav(path: Path, seconds: float = 0.5) -> Path:
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=440:duration={seconds}", str(path)],
        check=True,
    )
    return path


def paint_easel(file: Path, colour: str):
    doc = ez.open_any(str(file))
    layer = ez.new_layer("pixel", f"Layer {colour}", doc.w, doc.h)
    layer["image"].fill(QColor(colour))
    doc.layers.append(layer)
    doc.save_easel(str(file))


def swap_bytes(file: Path, data: bytes):
    part = file.with_name(f".swap-{os.getpid()}-{time.monotonic_ns()}")
    part.write_bytes(data)
    os.replace(part, file)


def pixel_hex(path: str) -> str:
    return QImage(path).pixelColor(4, 4).name()


def begin_edit(h, started, said, item, app_key, path, name):
    n, m = len(started), len(said)
    h.begin(item, app_key, str(path), name)
    until(lambda: len(started) > n or len(said) > m)
    return started[-1] if len(started) > n else None


def test_swap_between_look_and_fetch():
    """Working file swapped for a symlink, FIFO, folder, or huge sparse file between look and copy."""
    h, project, media, room, state, started, came, said = make_env("race-swap")
    orig = make_png(home / "orig_race.png", "#ff0000")
    orig_bytes = orig.read_bytes()
    secret = make_png(home / "outside_secret.png", "#abcdef")
    secret_bytes = secret.read_bytes()
    easel = begin_edit(h, started, said, "m1", "easel", orig, "orig_race.png")
    good_easel = easel.file.read_bytes()

    real_fetch = hh._fetch

    def run_swap_case(label, mutator, expect_words=""):
        came.clear()
        said.clear()
        before_media = sorted(p.name for p in media.iterdir())
        swapped_once = {"done": False}

        def intercept_fetch(file, stamp, to, most):
            if not swapped_once["done"]:
                swapped_once["done"] = True
                mutator(file)
            return real_fetch(file, stamp, to, most)

        with mock.patch.object(hh, "_fetch", side_effect=intercept_fetch):
            swap_bytes(easel.file, good_easel)
            until(lambda: said or came, 8.0)

        after_media = sorted(p.name for p in media.iterdir())
        leftover_work = [p.name for p in easel.file.parent.iterdir() if p.name.startswith(("taken", "made"))]
        check(
            f"race swap ({label}): refused with plain message, no media change, no leftover",
            not came and bool(said) and said[-1][1] is True
            and (not expect_words or expect_words in said[-1][0].lower())
            and before_media == after_media and not leftover_work
            and orig.read_bytes() == orig_bytes and secret.read_bytes() == secret_bytes,
            (said, came, after_media, leftover_work),
        )
        # Restore valid working file path for the next case
        if easel.file.is_dir() and not easel.file.is_symlink():
            shutil.rmtree(easel.file)
        elif os.path.lexists(easel.file):
            easel.file.unlink()
        easel.file.write_bytes(good_easel)

    run_swap_case("symlink to outside file", lambda f: (f.unlink(), f.symlink_to(secret)), "link")
    run_swap_case("named pipe (FIFO)", lambda f: (f.unlink(), os.mkfifo(f)), "ordinary")
    run_swap_case("folder replacing file", lambda f: (f.unlink(), f.mkdir()), "directory")

    def make_huge_sparse(f: Path):
        f.unlink()
        with open(f, "wb") as fh:
            os.truncate(fh.fileno(), hh.APPS["easel"].most + 65536)

    run_swap_case("huge sparse file over 1 GB", make_huge_sparse, "too big")

    easel.close()
    h.leave()


def test_rapid_and_concurrent_saves():
    """Saves arriving faster than once a second, and a save while the last one is being taken."""
    h, project, media, room, state, started, came, said = make_env("rapid")
    orig = make_png(home / "rapid.png", "#111111")
    orig_bytes = orig.read_bytes()
    easel = begin_edit(h, started, said, "m1", "easel", orig, "rapid.png")

    # 8 rapid saves in quick succession (< 1 second total)
    colours = ["#101010", "#202020", "#303030", "#404040", "#505050", "#606060", "#707070", "#00cc44"]
    for c in colours:
        paint_easel(easel.file, c)
    ok = until(lambda: came and pixel_hex(came[-1][1]) == "#00cc44", 10.0)
    check(
        "rapid saves (< 1s): latest version arrives cleanly and original is untouched",
        ok and not said and orig.read_bytes() == orig_bytes,
        (came, said),
    )

    # Save arriving while the previous version is mid-flight inside look()
    came.clear()
    said.clear()
    in_look = threading.Event()
    release_look = threading.Event()

    def slow_look(path):
        if not in_look.is_set():
            in_look.set()
            release_look.wait(5.0)
        return os.path.getsize(path)

    state["look"] = slow_look
    paint_easel(easel.file, "#aa00aa")
    entered = until(lambda: in_look.is_set(), 8.0)
    # While first save is mid-flight, save another colour
    paint_easel(easel.file, "#ffaa00")
    release_look.set()
    got_final = until(lambda: len(came) >= 2 and pixel_hex(came[-1][1]) == "#ffaa00", 10.0)
    check(
        "save while previous version is mid-flight: both finish in order and final colour arrives",
        entered and got_final and not said and pixel_hex(came[0][1]) == "#aa00aa" and pixel_hex(came[-1][1]) == "#ffaa00",
        ([(c[1], pixel_hex(c[1])) for c in came], said),
    )

    easel.close()
    h.leave()


def test_project_closed_switched_renamed_midflight():
    """Project closed, switched, or renamed while a version is mid-flight."""
    # 1. Closed mid-flight
    h, project, media, room, state, started, came, said = make_env("mid-close")
    orig = make_png(home / "mid.png", "#222222")
    easel = begin_edit(h, started, said, "m1", "easel", orig, "mid.png")
    in_look = threading.Event()
    release_look = threading.Event()
    state["look"] = lambda p: (in_look.set(), release_look.wait(5.0), os.path.getsize(p))[2]

    paint_easel(easel.file, "#00ffaa")
    until(lambda: in_look.is_set(), 8.0)
    h.leave()
    release_look.set()
    until(lambda: False, 0.4)
    check(
        "project closed mid-flight: no came signal and no orphan file left in Media",
        not came and not list(media.iterdir()),
        (came, list(media.iterdir())),
    )

    # Re-open project: the version that was dropped when closing is picked up cleanly
    state["look"] = lambda p: os.path.getsize(p)
    h.arrive()
    got = until(lambda: came and pixel_hex(came[0][1]) == "#00ffaa", 8.0)
    check("reopened after mid-flight close: saved version arrives cleanly", got, came)
    easel.close()
    h.leave()

    # 2. Switched to Project B mid-flight
    h2, proj_a, media2, room2, state2, started2, came2, said2 = make_env("mid-switch")
    proj_b = proj_a.parent / "ProjectB.clips"
    proj_b.mkdir()
    orig2 = make_png(home / "switch.png", "#333333")
    easel2 = begin_edit(h2, started2, said2, "m1", "easel", orig2, "switch.png")
    in_look2 = threading.Event()
    release_look2 = threading.Event()
    state2["look"] = lambda p: (in_look2.set(), release_look2.wait(5.0), os.path.getsize(p))[2]

    paint_easel(easel2.file, "#4455ff")
    until(lambda: in_look2.is_set(), 8.0)
    state2["home"] = proj_b
    h2.arrive()
    release_look2.set()
    until(lambda: False, 0.4)
    check(
        "project switched mid-flight: Project B receives nothing and Media has no orphan",
        not came2 and not list(media2.iterdir()) and not (proj_b / hh.LIST).exists(),
        (came2, list(media2.iterdir())),
    )
    easel2.close()
    h2.leave()

    # 3. Project renamed while version is mid-flight
    h3, proj_old, media3, room3, state3, started3, came3, said3 = make_env("mid-rename")
    orig3 = make_png(home / "rename.png", "#444444")
    easel3 = begin_edit(h3, started3, said3, "m1", "easel", orig3, "rename.png")
    in_look3 = threading.Event()
    release_look3 = threading.Event()
    state3["look"] = lambda p: (in_look3.set(), release_look3.wait(5.0), os.path.getsize(p))[2]

    paint_easel(easel3.file, "#ee6622")
    until(lambda: in_look3.is_set(), 8.0)
    proj_new = proj_old.parent / "RenamedMidFlight.clips"
    proj_old.rename(proj_new)
    state3["home"] = proj_new
    release_look3.set()
    got3 = until(lambda: came3 and pixel_hex(came3[0][1]) == "#ee6622", 8.0)
    check(
        "project renamed mid-flight: version arrives, old folder is not recreated, edits.json in new folder",
        got3 and not proj_old.exists() and (proj_new / hh.LIST).exists(),
        (got3, proj_old.exists(), (proj_new / hh.LIST).exists()),
    )
    easel3.close()
    h3.leave()


def test_two_projects_same_item_name():
    """Two projects editing items with the same name share Media without clobbering each other."""
    base = home / "two-proj"
    media = base / "Media"
    media.mkdir(parents=True)
    proj1, room1 = base / "P1.clips", base / "room1"
    proj2, room2 = base / "P2.clips", base / "room2"
    proj1.mkdir()
    proj2.mkdir()
    started1, came1, said1 = [], [], []
    started2, came2, said2 = [], [], []

    def mk(proj, room, started, came, said):
        def st(w):
            p = FakeApp(w)
            all_procs.append(p)
            started.append(p)
            return p
        h = hh.Handoff(None, room, lambda: proj, media, look=lambda p: os.path.getsize(p), start=st)
        h.came.connect(lambda i, p, info, fam: came.append((i, p)))
        h.said.connect(lambda m, b: said.append((m, b)))
        h._timer.setInterval(30)
        h.arrive()
        return h

    h1 = mk(proj1, room1, started1, came1, said1)
    h2 = mk(proj2, room2, started2, came2, said2)
    pic1 = make_png(base / "p1_hero.png", "#110000")
    pic2 = make_png(base / "p2_hero.png", "#000011")
    e1 = begin_edit(h1, started1, said1, "m1", "easel", pic1, "Hero.png")
    e2 = begin_edit(h2, started2, said2, "m1", "easel", pic2, "Hero.png")
    paint_easel(e1.file, "#ff2222")
    paint_easel(e2.file, "#2222ff")
    both = until(lambda: came1 and came2, 10.0)
    check(
        "two projects with same item name: separate files in Media, neither overwrites the other",
        both and came1[0][1] != came2[0][1]
        and pixel_hex(came1[0][1]) == "#ff2222" and pixel_hex(came2[0][1]) == "#2222ff",
        (came1, came2),
    )
    e1.close()
    e2.close()
    h1.leave()
    h2.leave()


def test_media_missing_readonly_file_and_enospc():
    """Videos/Clips/Media missing, read-only, replaced by a file, or out of disk space."""
    h, project, media, room, state, started, came, said = make_env("media-bad")
    orig = make_png(home / "mtest.png", "#555555")
    orig_bytes = orig.read_bytes()
    easel = begin_edit(h, started, said, "m1", "easel", orig, "mtest.png")

    # 1. Media folder missing -> recreated cleanly
    shutil.rmtree(media)
    paint_easel(easel.file, "#11aa22")
    got = until(lambda: came, 8.0)
    check(
        "Media folder missing: recreated cleanly and version saved",
        got and media.is_dir() and pixel_hex(came[0][1]) == "#11aa22" and orig.read_bytes() == orig_bytes,
        (got, came, said),
    )

    # 2. Media folder read-only -> plain error, no half file
    came.clear()
    said.clear()
    before_files = sorted(p.name for p in media.iterdir())
    os.chmod(media, 0o500)
    try:
        paint_easel(easel.file, "#aa1122")
        until(lambda: said or came, 8.0)
        check(
            "Media folder read-only: plain error, no crash, no half files",
            not came and bool(said) and said[-1][1] is True and sorted(p.name for p in media.iterdir()) == before_files,
            (came, said, sorted(p.name for p in media.iterdir())),
        )
    finally:
        os.chmod(media, 0o700)

    # 3. ENOSPC on first file (.png) -> plain error, zero files left in Media
    came.clear()
    said.clear()
    shutil.rmtree(media)
    media.mkdir()
    with mock.patch.object(hh.huginn_store, "copy_file", side_effect=OSError(28, "No space left on device")):
        paint_easel(easel.file, "#998877")
        until(lambda: said or came, 8.0)
    check(
        "ENOSPC on Media copy: plain error and no half files left in Media",
        not came and bool(said) and said[-1][1] is True and "space" in said[-1][0].lower() and not list(media.iterdir()),
        (came, said, list(media.iterdir())),
    )

    # 4. Media is a file, or a link to nothing: mkdir says "it exists" for both, as a name that is taken does
    for label, put in (
        ("a regular file", lambda: media.write_bytes(b"MINE")),
        ("a link to nothing", lambda: media.symlink_to(home / "gone")),
    ):
        came.clear()
        said.clear()
        shutil.rmtree(media)
        put()
        paint_easel(easel.file, "#446688")
        until(lambda: said or came, 8.0)
        check(
            f"Media is {label}: said plainly within seconds, and left as it is",
            not came and len(said) == 1 and said[0][1] is True and "isn't a folder" in said[0][0]
            and (media.is_symlink() or media.read_bytes() == b"MINE"),
            (came, said),
        )
        media.unlink()
        media.mkdir()
    came.clear()
    said.clear()
    paint_easel(easel.file, "#66aa22")
    check("…and with the folder back, the next save comes in", until(lambda: came, 8.0) and not said, (came, said))

    easel.close()
    h.leave()


def test_putting_away_always_ends():
    """Every way of finding no free name comes to an end."""
    folder, made = home / "crowded", home / "made.bin"
    folder.mkdir()
    made.write_bytes(b"new")
    asked = []

    def always_taken(_src, dst, **_kw):
        asked.append(dst)
        if len(asked) > 500:
            raise SystemExit                                       # (it would go on for ever)
        raise FileExistsError(17, "File exists")

    with mock.patch.object(hh.huginn_store, "copy_file", side_effect=always_taken):
        try:
            hh._put_away("Pic", {".png": made}, folder)
            how = "nothing"
        except BaseException as err:                               # noqa: BLE001  (which one is what's checked)
            how = type(err).__name__
    check("another program takes every name first: given up after a few", how == "FileExistsError" and len(asked) <= 50, (how, len(asked)))

    for n in ("", " 2", " 3"):
        (folder / f"Pic (edited{n}).png").write_bytes(b"old")
    with mock.patch.object(hh, "MOST_VERSIONS", 3, create=True):
        try:
            how = hh._put_away("Pic", {".png": made}, folder)
        except hh.Refused as err:
            how = str(err)
    check("every version's name is used: said, and none is written over", "3 versions" in how
          and all(f.read_bytes() == b"old" for f in folder.iterdir()) and len(list(folder.iterdir())) == 3, how)

    # a WAV that is gigabytes of empty pieces, which take no room on the disk: 8 bytes at a time it took many minutes
    zeros = home / "zeros.wav"
    with open(zeros, "wb") as f:
        f.write(b"RIFF\xff\xff\xff\xffWAVE")
        f.truncate(200 << 20)
    t0 = time.monotonic()
    bad = hh._wav_cut_short(zeros)
    check("a WAV of nothing but empty pieces is refused at once", bad and time.monotonic() - t0 < 1.0, (bad, time.monotonic() - t0))


def test_edits_json_hostile():
    """edits.json damaged, huge, or naming paths outside."""
    h, project, media, room, state, started, came, said = make_env("edits-json")
    h.leave()

    # 1. Damaged JSON is moved aside safely (not silently destroyed)
    edits_file = project / hh.LIST
    edits_file.write_bytes(b'{"edits": [corrupted\x00bytes')
    h.arrive()
    damaged_copies = [p.name for p in project.iterdir() if "damaged" in p.name or "broken" in p.name or p.name != hh.LIST]
    check(
        "damaged edits.json: arrive() does not crash and quarantines damaged file",
        not h._edits and bool(damaged_copies),
        (h._edits, [p.name for p in project.iterdir()]),
    )
    h.leave()

    # 2. Huge edits.json (5,000 entries, ~1 MB) -> capped at MOST_EDITS, no hang
    row = {"id": "abcdef012345", "item": "m1", "app": "easel", "name": "Pic.easel", "family": ["/tmp/a.png"], "seen": [1, 2, 3], "pid": 0, "born": ""}
    t0 = time.monotonic()
    edits_file.write_text(json.dumps({"edits": [row] * 5000}), encoding="utf-8")
    h.arrive()
    elapsed = time.monotonic() - t0
    check("large edits.json (5000 rows): arrive() finishes promptly without crashing", elapsed < 3.0 and len(h._edits) <= hh.MOST_EDITS, (elapsed, len(h._edits)))
    h.leave()

    # 3. edits.json with absolute/traversal paths in name, id, and family
    outside = home / "outside_edits_target"
    outside.mkdir(exist_ok=True)
    victim = outside / "victim.easel"
    victim.write_bytes(b"KEEP-ME")
    bad_rows = [
        dict(row, id="../../outside_edits_target", name="victim.easel"),
        dict(row, id="0123456789cd", name="../outside_edits_target/victim.easel"),
        dict(row, id="0123456789ce", name="/etc/passwd"),
        dict(row, id="0123456789cf", name="ok.easel\x00.png"),
        dict(row, id="0123456789d0", item="x" * 200),
    ]
    edits_file.write_text(json.dumps({"edits": bad_rows}), encoding="utf-8")
    h.arrive()
    check(
        "edits.json with traversal / control chars / oversized item: rejected and outside file untouched",
        not h._edits and victim.read_bytes() == b"KEEP-ME",
        (h._edits, victim.exists()),
    )
    h.leave()


def test_hostile_wav_headers():
    """WAVs with lying headers: RF64 / 0xFFFFFFFF truncation, zero channels, zero rate, empty data, lying sizes."""
    h, project, media, room, state, started, came, said = make_env("wav-lies")
    good_wav = make_wav(home / "good_tone.wav", 0.5)
    orig_bytes = good_wav.read_bytes()
    tempo = begin_edit(h, started, said, "m1", "tempo", good_wav, "good_tone.wav")
    real_wav = tempo.file.read_bytes()

    def build_wav_bytes(riff_tag=b"RIFF", riff_size=None, channels=1, rate=44100, bits=16, fmt_tag=1, data_size_field=None, payload=b"\x00\x00" * 400, extra_chunks=b""):
        block_align = max(0, channels * (bits // 8))
        byte_rate = rate * block_align
        fmt = b"fmt " + struct.pack("<IHHIIHH", 16, fmt_tag, channels, rate, byte_rate, block_align, bits)
        dlen = len(payload) if data_size_field is None else data_size_field
        data_chunk = b"data" + struct.pack("<I", dlen) + payload
        body = b"WAVE" + extra_chunks + fmt + data_chunk
        rsize = len(body) if riff_size is None else riff_size
        return riff_tag + struct.pack("<I", rsize) + body

    # 1. Zero channels
    zero_ch = build_wav_bytes(channels=0)
    # 2. Zero sample rate
    zero_rate = build_wav_bytes(rate=0)
    # 3. Valid header, 0-byte data chunk (no audio)
    zero_data = build_wav_bytes(payload=b"")
    # 4. Unknown codec tag
    bad_codec = build_wav_bytes(fmt_tag=0x9999)
    # 5. Lying data size (claims 10 MB, only 800 bytes present)
    lying_data = build_wav_bytes(data_size_field=10_000_000, payload=b"\x00\x00" * 400)
    # 6. RIFF WAV with data size = 0xFFFFFFFF and truncated audio
    riff_ffff = build_wav_bytes(riff_tag=b"RIFF", data_size_field=0xFFFFFFFF, payload=real_wav[44:444])
    # 7. RF64 WAV whose ds64 claims 5 MB of data, while only 400 bytes exist
    ds64_body = struct.pack("<QQQI", 5_000_000, 5_000_000, 2_500_000, 0)
    ds64_chunk = b"ds64" + struct.pack("<I", len(ds64_body)) + ds64_body
    rf64_trunc = build_wav_bytes(riff_tag=b"RF64", riff_size=0xFFFFFFFF, data_size_field=0xFFFFFFFF, payload=real_wav[44:444], extra_chunks=ds64_chunk)

    for label, blob in (
        ("zero channels WAV", zero_ch),
        ("zero sample rate WAV", zero_rate),
        ("zero-length data WAV", zero_data),
        ("unknown format tag WAV", bad_codec),
        ("lying data chunk size WAV", lying_data),
        ("RIFF with 0xFFFFFFFF data size (truncated)", riff_ffff),
        ("RF64 with ds64 claiming 5 MB on truncated file", rf64_trunc),
    ):
        came.clear()
        said.clear()
        before_media = sorted(p.name for p in media.iterdir())
        swap_bytes(tempo.file, blob)
        until(lambda: said or came, 10.0)
        check(
            f"hostile WAV ({label}): refused with plain message and Media unchanged",
            not came and bool(said) and said[-1][1] is True
            and sorted(p.name for p in media.iterdir()) == before_media
            and good_wav.read_bytes() == orig_bytes,
            (label, came, said),
        )

    tempo.close()
    h.leave()


def test_hostile_easel_files():
    """Hostile .easel archives: zip bomb in manifest/layer, huge/zero/negative layer sizes, path traversal in layer id."""
    h, project, media, room, state, started, came, said = make_env("easel-hostile")
    orig = make_png(home / "easel_orig.png", "#336699")
    orig_bytes = orig.read_bytes()
    easel = begin_edit(h, started, said, "m1", "easel", orig, "easel_orig.png")

    def pack_easel(entries: dict) -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for k, v in entries.items():
                z.writestr(k, v)
        return buf.getvalue()

    def make_fake_png_header(w: int, h: int, pad_zeros: int = 0) -> bytes:
        # Valid PNG signature + IHDR claiming w x h
        sig = b"\x89PNG\r\n\x1a\n"
        ihdr_data = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
        ihdr = struct.pack(">I", 13) + b"IHDR" + ihdr_data + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr_data) & 0xFFFFFFFF)
        iend = struct.pack(">I", 0) + b"IEND" + struct.pack(">I", zlib.crc32(b"IEND") & 0xFFFFFFFF)
        return sig + ihdr + (b"\x00" * pad_zeros) + iend

    # 1. Zero canvas size
    z_zero = pack_easel({"manifest.json": json.dumps({"format": "huginn-easel", "version": 1, "w": 0, "h": 0, "layers": []})})
    # 2. Negative canvas size
    z_neg = pack_easel({"manifest.json": json.dumps({"format": "huginn-easel", "version": 1, "w": -100, "h": 50, "layers": []})})
    # 3. Huge canvas size (100000 x 100000)
    z_huge_canvas = pack_easel({"manifest.json": json.dumps({"format": "huginn-easel", "version": 1, "w": 100000, "h": 100000, "layers": []})})
    # 4. Layer PNG claiming 20000 x 20000 in IHDR (exceeds SIDE_LIMIT)
    z_huge_layer = pack_easel({
        "manifest.json": json.dumps({"format": "huginn-easel", "version": 1, "w": 32, "h": 32, "layers": [{"id": "l1", "kind": "pixel", "name": "L1"}]}),
        "layers/l1.png": make_fake_png_header(20000, 20000),
    })
    # 5. Layer PNG zip bomb (corrupt payload): small IHDR followed by 60 MB of deflated zeros
    z_layer_bomb = pack_easel({
        "manifest.json": json.dumps({"format": "huginn-easel", "version": 1, "w": 32, "h": 32, "layers": [{"id": "l1", "kind": "pixel", "name": "L1"}]}),
        "layers/l1.png": make_fake_png_header(10, 10, pad_zeros=60 * 1024 * 1024),
    })
    # 6. Path traversal in layer id (../../outside)
    z_traversal = pack_easel({
        "manifest.json": json.dumps({"format": "huginn-easel", "version": 1, "w": 32, "h": 32, "layers": [{"id": "../../etc/passwd", "kind": "pixel", "name": "L1"}]}),
    })
    # 7. A sound manifest with 60 MB of padding in it, packed to a few KB
    sound = {"format": "huginn-easel", "version": 1, "w": 32, "h": 32, "layers": [{"id": "l1", "kind": "pixel", "name": "L1"}]}
    png = make_png(home / "sound_layer.png", "#336699").read_bytes()
    z_manifest_bomb = pack_easel({"manifest.json": json.dumps(dict(sound, pad="x" * (60 << 20))), "layers/l1.png": png})
    # 8. A sound PNG with 50 MB of words in it
    words = b"tEXt" + b"Comment\0" + b"A" * (50 << 20)
    text = struct.pack(">I", len(words) - 4) + words + struct.pack(">I", zlib.crc32(words))
    z_text_bomb = pack_easel({"manifest.json": json.dumps(sound), "layers/l1.png": png[:33] + text + png[33:]})

    for label, blob in (
        ("zero canvas 0x0", z_zero),
        ("negative canvas -100x50", z_neg),
        ("huge canvas 100000x100000", z_huge_canvas),
        ("layer PNG claiming 20000x20000", z_huge_layer),
        ("layer PNG 60 MB zip bomb", z_layer_bomb),
        ("layer id path traversal", z_traversal),
        ("60 MB manifest", z_manifest_bomb),
        ("layer PNG with a 50 MB tEXt chunk", z_text_bomb),
    ):
        came.clear()
        said.clear()
        before_media = sorted(p.name for p in media.iterdir())
        swap_bytes(easel.file, blob)
        until(lambda: said or came, 15.0)
        check(
            f"hostile .easel ({label}): refused cleanly and Media unchanged",
            not came and bool(said) and said[-1][1] is True
            and sorted(p.name for p in media.iterdir()) == before_media
            and orig.read_bytes() == orig_bytes,
            (label, came, said),
        )

    easel.close()
    h.leave()


def test_odd_item_names():
    """Item names with quotes, newlines, emoji, and 250-byte lengths."""
    h, project, media, room, state, started, came, said = make_env("odd-names")
    orig = make_png(home / "odd_base.png", "#224466")
    orig_bytes = orig.read_bytes()

    cases = [
        ("quotes", 'She said "hello" \'world\'.png'),
        ("newlines", "Line1\nLine2\r\nTab\tName.png"),
        ("emoji", "🎬🔥太阳_clip.png"),
        ("250-byte ASCII", ("a" * 246) + ".png"),
        ("250-byte multi-byte emoji", ("🎬" * 61) + ".png"),
    ]
    for idx, (label, item_name) in enumerate(cases, 1):
        came.clear()
        said.clear()
        easel = begin_edit(h, started, said, f"m{idx}", "easel", orig, item_name)
        if easel is None:
            check(f"odd name ({label}): opens and saves back cleanly", False, said)
            continue
        paint_easel(easel.file, "#44aa88")
        got = until(lambda: came, 10.0)
        saved_path = Path(came[0][1]) if got else None
        check(
            f"odd name ({label}): opens and saves back inside Media without crashing",
            got and not said and saved_path is not None and saved_path.parent == media
            and len(saved_path.name.encode("utf-8")) <= 255
            and "\n" not in saved_path.name and "\r" not in saved_path.name
            and pixel_hex(str(saved_path)) == "#44aa88" and orig.read_bytes() == orig_bytes,
            (label, came, said),
        )
        easel.close()
        until(lambda: not h.editing(f"m{idx}", str(orig)), 5.0)
    h.leave()


try:
    for fn in (
        test_swap_between_look_and_fetch,
        test_rapid_and_concurrent_saves,
        test_project_closed_switched_renamed_midflight,
        test_two_projects_same_item_name,
        test_media_missing_readonly_file_and_enospc,
        test_putting_away_always_ends,
        test_edits_json_hostile,
        test_hostile_wav_headers,
        test_hostile_easel_files,
        test_odd_item_names,
    ):
        try:
            fn()
        except Exception:
            traceback.print_exc()
            failures.append((fn.__name__, "unhandled exception"))
except Exception:
    traceback.print_exc()
    failures.append(("unhandled exception", ""))
finally:
    for p in all_procs:
        try:
            p.close()
        except Exception:
            pass
    shutil.rmtree(home, ignore_errors=True)

print(f"\n{ok_count} passed, {len(failures)} failed")
sys.exit(1 if failures else 0)
