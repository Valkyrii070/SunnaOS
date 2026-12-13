"""Two-window protection and atomic untitled naming for Clips, Flipbook and Tempo (backlog item 77, audit F25).

Verifies for all three apps (Clips, Flipbook, Tempo):
- Opening the same project in a second window warns the second window and prevents it from silently overwriting
  the first window's file (saving edits into a separate "(my changes)" copy instead, following Office's pattern).
- Even without OS locks (network share / USB stick where flock/lock-creation is unsupported), the project still
  opens cleanly and the Office-style changed-on-disk stamp still prevents silent overwrite.
- A crashed window (killed with SIGKILL in a real child process) does not leave the project locked.
- Creating untitled projects concurrently from two windows / threads never gives two projects the same name.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/two_windows_project_test.py .
"""
import errno
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if hasattr(os, "geteuid") and os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")

tmp_home = Path(tempfile.mkdtemp(prefix="two-win-test-"))
os.environ.update(
    HOME=str(tmp_home),
    XDG_DATA_HOME=str(tmp_home / ".local/share"),
    XDG_CONFIG_HOME=str(tmp_home / ".config"),
    XDG_CACHE_HOME=str(tmp_home / ".cache"),
    XDG_STATE_HOME=str(tmp_home / ".local/state"),
    XDG_RUNTIME_DIR=str(tmp_home / "run"),
    QT_QPA_PLATFORM="offscreen",
)
(tmp_home / "run").mkdir(parents=True, exist_ok=True)
(tmp_home / "Documents").mkdir(parents=True, exist_ok=True)
(tmp_home / "Music").mkdir(parents=True, exist_ok=True)
(tmp_home / "Videos").mkdir(parents=True, exist_ok=True)

sys.path[:0] = [str(ROOT / "apps"), str(ROOT / "shell")]

from PySide6.QtGui import QGuiApplication  # noqa: E402
app = QGuiApplication(["two-win-test", "-platform", "offscreen"])

import huginn_animate as ha  # noqa: E402
import huginn_clips as hc  # noqa: E402
import huginn_tempo as ht  # noqa: E402

ok = fail = 0


def check(what, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("FAIL", what, extra, flush=True)


def pump(rounds=10):
    for _ in range(rounds):
        app.processEvents()
        time.sleep(0.005)


def hold_lock_then_kill(lock_file: Path):
    """Start a real child process that takes flock on `lock_file`, verify it's busy, then SIGKILL it."""
    code = (
        "import fcntl, os, sys, time\n"
        f"fd = os.open({str(lock_file)!r}, os.O_RDWR | os.O_CREAT, 0o600)\n"
        "fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
        "print('LOCKED', flush=True)\n"
        "time.sleep(60)\n"
    )
    proc = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    line = proc.stdout.readline().strip()
    assert line == "LOCKED", f"child failed to lock: {line} {proc.stderr.read()}"
    return proc


try:
    # Patch heavy media/audio startup in Clips and Tempo so tests stay fast and deterministic offscreen
    with patch.object(hc, "melt_has", return_value=False), \
            patch.object(hc.Clips, "_show_frame"), \
            patch.object(hc.Clips, "_refresh_media"):

        # ======================================================================================== 1. CLIPS
        # Two Clips windows starting on an empty library must get two distinct untitled names on first edit
        c_u1 = hc.Clips(demo=False)
        c_u2 = hc.Clips(demo=False)
        c_u1.addBin("FromU1")
        c_u2.addBin("FromU2")
        check("two Clips windows starting empty get distinct untitled projects on first edit",
              c_u1._file != c_u2._file and c_u1._file.is_file() and c_u2._file.is_file()
              and "FromU1" in json.loads(c_u1._file.read_text(encoding="utf-8"))["bins"]
              and "FromU2" not in json.loads(c_u1._file.read_text(encoding="utf-8"))["bins"]
              and "FromU2" in json.loads(c_u2._file.read_text(encoding="utf-8"))["bins"],
              (c_u1._file, c_u2._file))
        c_u1.leaving()
        c_u2.leaving()

        c1 = hc.Clips(demo=False)
        c1.newProject("Main Edit", "")
        c1.addBin("Window1Bin")
        clips_folder = Path(c1.projectPath)
        clips_json = clips_folder / "project.json"
        check("Clips window 1 creates project and takes open lock",
              clips_json.is_file() and not c1.openedElsewhere and c1._lock_fd >= 0, (clips_folder, c1._lock_fd))

        # Second window opens same Clips project -> warns and marks openedElsewhere
        c2 = hc.Clips(demo=False)
        c2_said = []
        c2.said.connect(lambda m, w: c2_said.append((m, w)))
        pump()
        check("Clips window 2 warns when opening the same project",
              c2.openedElsewhere and c2._file == clips_json and any("another window" in m for m, _w in c2_said),
              (c2.openedElsewhere, c2_said))

        # Window 2 edits -> saves to a separate "(my changes)" copy, leaving window 1's file untouched!
        c2.addBin("Window2Bin")
        pump()
        w1_bins = json.loads(clips_json.read_text(encoding="utf-8"))["bins"]
        w2_bins = json.loads(c2._file.read_text(encoding="utf-8"))["bins"]
        check("Clips window 2 saves edits into a separate copy without overwriting window 1",
              c2._file != clips_json and "(my changes)" in c2._file.parent.name
              and "Window1Bin" in w1_bins and "Window2Bin" not in w1_bins
              and "Window2Bin" in w2_bins,
              (c2._file, w1_bins, w2_bins))
        c1.leaving()
        c2.leaving()

        # Point Clips state.json back to clips_folder so startup opens clips_folder directly
        import huginn_store as _store
        _store.write_json(hc.STORE / "state.json", {"last": str(clips_folder)}, mode=0o600)

        # Crashed process holding Clips lock (SIGKILL) must NOT leave project locked
        lock_file = clips_folder / ".huginn-open.lock"
        child = hold_lock_then_kill(lock_file)
        try:
            c_busy = hc.Clips(demo=False)
            check("Clips detects live external process holding lock", c_busy.openedElsewhere and c_busy._file == clips_json)
            c_busy.leaving()
        finally:
            os.kill(child.pid, signal.SIGKILL)
            child.wait(timeout=5)
        c_after = hc.Clips(demo=False)
        check("Clips opens unlocked immediately after crashed window (SIGKILL), even with .huginn-open.lock on disk",
              lock_file.exists() and not c_after.openedElsewhere and c_after._lock_fd >= 0 and c_after._file == clips_json,
              (lock_file.exists(), c_after.openedElsewhere, c_after._file))
        c_after.leaving()

        # Network share / USB stick without flock: project still opens AND stamp check prevents silent overwrite
        with patch("fcntl.flock", side_effect=OSError(errno.ENOLCK, "No locks available")):
            cn1 = hc.Clips(demo=False)
            cn2 = hc.Clips(demo=False)
            check("Clips opens on a lock-less network share / USB stick",
                  not cn1.openedElsewhere and not cn2.openedElsewhere and cn1._file == cn2._file == clips_json)
            cn1.addBin("ShareEdit1")
            time.sleep(0.02)
            cn2_said = []
            cn2.said.connect(lambda m, w: cn2_said.append((m, w)))
            cn2.addBin("ShareEdit2")
            w1_after = json.loads(clips_json.read_text(encoding="utf-8"))["bins"]
            w2_after = json.loads(cn2._file.read_text(encoding="utf-8"))["bins"]
            check("Clips stamp check prevents silent overwrite on a lock-less share",
                  cn2._file != clips_json and "ShareEdit1" in w1_after and "ShareEdit2" not in w1_after
                  and "ShareEdit2" in w2_after and any("another window" in m for m, _w in cn2_said),
                  (cn2._file, w1_after, w2_after, cn2_said))
            cn1.leaving()
            cn2.leaving()

        # Concurrent untitled Clips project creation never collides
        claim_root = tmp_home / "clips_race"
        barrier = threading.Barrier(6)
        claimed = []
        claim_lock = threading.Lock()

        def _claim_clips():
            barrier.wait(5)
            f = hc._claim_folder(claim_root, "My Movie")
            with claim_lock:
                claimed.append(f.name)

        threads = [threading.Thread(target=_claim_clips) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        check("Clips atomic untitled folder creation gives 6 unique names under concurrency",
              len(claimed) == 6 and len(set(claimed)) == 6, claimed)

        # ======================================================================================== 2. FLIPBOOK (Animate)
        anim_path = tmp_home / "Documents" / "Bounce.hanim"
        a1 = ha.Animate(demo=False)
        a1.newDoc()
        a1._doc["fps"] = 24
        a1._dirty = True
        check("Flipbook saves initial animation", a1.saveAs(str(anim_path)) and anim_path.is_file())

        a2 = ha.Animate(demo=False)
        a2_said = []
        a2.said.connect(lambda m, w: a2_said.append((m, w)))
        a2.open(str(anim_path))
        check("Flipbook window 2 warns when opening the same animation",
              a2.openedElsewhere and a2._path == anim_path and any("another window" in m for m, _w in a2_said),
              (a2.openedElsewhere, a2_said))

        a2._doc["fps"] = 60
        a2._dirty = True
        a2_said.clear()
        check("Flipbook window 2 save succeeds into a separate copy without overwriting window 1",
              a2.save() and a2._path != anim_path and "(my changes)" in a2._path.name
              and json.loads(anim_path.read_text(encoding="utf-8"))["fps"] == 24
              and json.loads(a2._path.read_text(encoding="utf-8"))["fps"] == 60
              and any("another window" in m for m, _w in a2_said),
              (a2._path, a2_said))
        a1.leaving()
        a2.leaving()

        # Crashed process holding Flipbook lock (SIGKILL) must NOT leave animation locked
        anim_lock = anim_path.with_name(f".{anim_path.name}.lock")
        child = hold_lock_then_kill(anim_lock)
        try:
            a_busy = ha.Animate(demo=False)
            a_busy.open(str(anim_path))
            check("Flipbook detects live external process holding lock", a_busy.openedElsewhere)
            a_busy.leaving()
        finally:
            os.kill(child.pid, signal.SIGKILL)
            child.wait(timeout=5)
        a_after = ha.Animate(demo=False)
        a_after.open(str(anim_path))
        check("Flipbook opens unlocked immediately after crashed window (SIGKILL)",
              anim_lock.exists() and not a_after.openedElsewhere and a_after._lock_fd >= 0)
        a_after.leaving()

        # Network share / USB stick without flock: Flipbook opens AND stamp check prevents silent overwrite
        with patch("fcntl.flock", side_effect=OSError(errno.ENOLCK, "No locks available")):
            an1 = ha.Animate(demo=False)
            an2 = ha.Animate(demo=False)
            an1.open(str(anim_path))
            an2.open(str(anim_path))
            check("Flipbook opens on a lock-less network share / USB stick",
                  not an1.openedElsewhere and not an2.openedElsewhere)
            an1._doc["fps"] = 30
            an1._dirty = True
            an1.save()
            time.sleep(0.02)
            an2._doc["fps"] = 48
            an2._dirty = True
            an2_said = []
            an2.said.connect(lambda m, w: an2_said.append((m, w)))
            an2.save()
            check("Flipbook stamp check prevents silent overwrite on a lock-less share",
                  an2._path != anim_path
                  and json.loads(anim_path.read_text(encoding="utf-8"))["fps"] == 30
                  and json.loads(an2._path.read_text(encoding="utf-8"))["fps"] == 48
                  and any("another window" in m for m, _w in an2_said),
                  (an2._path, an2_said))
            an1.leaving()
            an2.leaving()

        # Two Flipbook windows both saving new untitled animations get distinct names
        au1, au2 = ha.Animate(demo=False), ha.Animate(demo=False)
        au1.newDoc()
        au2.newDoc()
        au1._doc["fps"], au1._dirty = 12, True
        au2._doc["fps"], au2._dirty = 15, True
        check("two Flipbook windows saving untitled docs get distinct files",
              au1.save() and au2.save() and au1._path != au2._path
              and json.loads(au1._path.read_text(encoding="utf-8"))["fps"] == 12
              and json.loads(au2._path.read_text(encoding="utf-8"))["fps"] == 15,
              (au1._path, au2._path))
        au1.leaving()
        au2.leaving()

        # Concurrent untitled Flipbook creation never collides
        anim_race = tmp_home / "anim_race"
        barrier = threading.Barrier(6)
        claimed_anim = []

        def _claim_anim():
            barrier.wait(5)
            p = ha._claim_file(anim_race, "Untitled Animation", ".hanim")
            with claim_lock:
                claimed_anim.append(p.name)

        threads = [threading.Thread(target=_claim_anim) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        check("Flipbook atomic untitled file creation gives 6 unique names under concurrency",
              len(claimed_anim) == 6 and len(set(claimed_anim)) == 6, claimed_anim)

        # ======================================================================================== 3. TEMPO
        t1 = ht.Tempo(demo=False)
        t1.newProject("empty", "Midnight Groove")
        song_folder = t1._folder
        song_json = song_folder / "project.json"
        (song_folder / "audio" / "take.wav").write_bytes(b"RIFFdemo")
        t1._p["tempo"] = 120
        t1._write()
        check("Tempo window 1 creates song and takes open lock",
              song_json.is_file() and not t1.openedElsewhere and t1._lock_fd >= 0)

        t2 = ht.Tempo(demo=False)
        t2_said = []
        t2.said.connect(lambda m, w: t2_said.append((m, w)))
        t2.openProject(str(song_folder))
        check("Tempo window 2 warns when opening the same song and does not rewrite project.json on open",
              t2.openedElsewhere and t2._folder == song_folder
              and any("another window" in m for m, _w in t2_said)
              and json.loads(song_json.read_text(encoding="utf-8"))["tempo"] == 120,
              (t2.openedElsewhere, t2_said))

        # Closing window 2 without edits must NOT create a conflict copy
        before_songs = sorted(p.name for p in song_folder.parent.glob("*.tempo"))
        t2.leaving()
        after_songs = sorted(p.name for p in song_folder.parent.glob("*.tempo"))
        check("Tempo window 2 closing without edits leaves no spurious copy", before_songs == after_songs, (before_songs, after_songs))

        # Window 2 opens and DOES edit -> branches into "(my changes)" with audio/ copied, leaving window 1 untouched
        t2 = ht.Tempo(demo=False)
        t2_said = []
        t2.said.connect(lambda m, w: t2_said.append((m, w)))
        t2.openProject(str(song_folder))
        t2._p["tempo"] = 145
        t2._ver += 1
        t2._write()
        check("Tempo window 2 saves edits to a separate copy with audio preserved, leaving window 1 untouched",
              t2._folder != song_folder and "(my changes)" in t2._folder.name
              and (t2._folder / "audio" / "take.wav").read_bytes() == b"RIFFdemo"
              and json.loads(song_json.read_text(encoding="utf-8"))["tempo"] == 120
              and json.loads((t2._folder / "project.json").read_text(encoding="utf-8"))["tempo"] == 145,
              (t2._folder, t2_said))
        t2.leaving()

        # Window 2 "(my changes)" copy when copying audio fails (e.g. disk full): warns clearly and points regions at original audio
        import numpy as np
        import huginn_store
        import huginn_tempo_engine as se
        real_wav = song_folder / "audio" / "vocal.wav"
        tone = (0.4 * np.sin(2 * np.pi * 440.0 * np.arange(se.SR // 4) / se.SR)).astype(np.float32)
        se.write_wav(str(real_wav), np.column_stack([tone, tone]), 24)
        t1._p["tracks"].append({"id": "t_aud", "kind": "audio", "name": "Vocal", "volume": 0.0, "pan": 0.0, "mute": False, "solo": False, "effects": []})
        t1._p["regions"].append({
            "id": "r_aud", "track": "t_aud", "start": 0.0, "length": 1.0, "kind": "audio", "name": "Vocal",
            "file": "audio/vocal.wav", "offset": 0.0, "gain": 0.0,
            "takes": [{"name": "Take 1", "file": "audio/vocal.wav"}], "take": 0,
        })
        t1._write()

        t2_fail = ht.Tempo(demo=False)
        t2_fail_said = []
        t2_fail.said.connect(lambda m, w: t2_fail_said.append((m, w)))
        t2_fail.openProject(str(song_folder))
        t2_fail._before()
        t2_fail._p["tempo"] = 132
        real_link = os.link
        real_copy = huginn_store.copy_file

        def _fail_vocal_link(a, b, *args, **kw):
            if Path(a).name == "vocal.wav":
                raise OSError(errno.EXDEV, "cross-device")
            return real_link(a, b, *args, **kw)

        def _fail_vocal_copy(a, b, *args, **kw):
            if Path(a).name == "vocal.wav":
                raise OSError(errno.ENOSPC, "No space left on device")
            return real_copy(a, b, *args, **kw)

        with patch("os.link", side_effect=_fail_vocal_link), \
                patch.object(huginn_store, "copy_file", side_effect=_fail_vocal_copy):
            t2_fail._write()
        saved_copy_doc = json.loads((t2_fail._folder / "project.json").read_text(encoding="utf-8"))
        saved_reg = next((r for r in saved_copy_doc.get("regions", []) if r["id"] == "r_aud"), {})
        expected_orig = str(real_wav.resolve())
        mixer = se.Mixer(saved_copy_doc, t2_fail._folder)
        rendered = mixer.track_block(next(t for t in saved_copy_doc["tracks"] if t["id"] == "t_aud"), 0, 2048)
        check("Tempo '(my changes)' warns when audio copy fails and points affected regions/takes at original file so sound still plays",
              any(w and "couldn't be copied" in m.lower() for m, w in t2_fail_said)
              and saved_reg.get("file") == expected_orig
              and (saved_reg.get("takes") or [{}])[0].get("file") == expected_orig
              and float(np.max(np.abs(rendered))) > 0.1,
              (t2_fail_said, saved_reg, float(np.max(np.abs(rendered)))))
        t2_fail.undo()
        undone = next((r for r in t2_fail._p["regions"] if r["id"] == "r_aud"), {})
        check("Undo after that copy keeps pointing at the original recording",
              t2_fail._p["tempo"] != 132 and undone.get("file") == expected_orig
              and undone["takes"][0]["file"] == expected_orig, (t2_fail._p["tempo"], undone))
        t1.leaving()
        t2_fail.leaving()

        # Crashed process holding Tempo lock (SIGKILL) must NOT leave song locked
        song_lock = song_folder / ".huginn-open.lock"
        child = hold_lock_then_kill(song_lock)
        try:
            t_busy = ht.Tempo(demo=False)
            t_busy.openProject(str(song_folder))
            check("Tempo detects live external process holding lock", t_busy.openedElsewhere)
            t_busy.leaving()
        finally:
            os.kill(child.pid, signal.SIGKILL)
            child.wait(timeout=5)
        t_after = ht.Tempo(demo=False)
        t_after.openProject(str(song_folder))
        check("Tempo opens unlocked immediately after crashed window (SIGKILL)",
              song_lock.exists() and not t_after.openedElsewhere and t_after._lock_fd >= 0)
        t_after.leaving()

        # Network share / USB stick without flock: Tempo opens AND stamp check prevents silent overwrite
        with patch("fcntl.flock", side_effect=OSError(errno.ENOLCK, "No locks available")):
            tn1 = ht.Tempo(demo=False)
            tn2 = ht.Tempo(demo=False)
            tn1.openProject(str(song_folder))
            tn2.openProject(str(song_folder))
            check("Tempo opens on a lock-less network share / USB stick",
                  not tn1.openedElsewhere and not tn2.openedElsewhere)
            tn1._p["tempo"] = 128
            tn1._ver += 1
            tn1._write()
            time.sleep(0.02)
            tn2._p["tempo"] = 152
            tn2._ver += 1
            tn2_said = []
            tn2.said.connect(lambda m, w: tn2_said.append((m, w)))
            tn2._write()
            check("Tempo stamp check prevents silent overwrite on a lock-less share",
                  tn2._folder != song_folder
                  and json.loads(song_json.read_text(encoding="utf-8"))["tempo"] == 128
                  and json.loads((tn2._folder / "project.json").read_text(encoding="utf-8"))["tempo"] == 152
                  and any("another window" in m for m, _w in tn2_said),
                  (tn2._folder, tn2_said))
            tn1.leaving()
            tn2.leaving()

        # Concurrent untitled Tempo project creation never collides
        tempo_race = tmp_home / "tempo_race"
        barrier = threading.Barrier(6)
        claimed_tempo = []

        def _claim_tempo():
            barrier.wait(5)
            d = ht._claim_song_folder(tempo_race, "My Song")
            with claim_lock:
                claimed_tempo.append(d.name)

        threads = [threading.Thread(target=_claim_tempo) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        check("Tempo atomic untitled song creation gives 6 unique names under concurrency",
              len(claimed_tempo) == 6 and len(set(claimed_tempo)) == 6, claimed_tempo)

finally:
    shutil.rmtree(tmp_home, ignore_errors=True)

print(f"{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
