"""Tempo recording editor crash-recovery autosave (backlog item 78, audit F26).

Verifies:
- Unsaved edits trigger a background recovery copy (off the GUI thread, without blocking or setting editor.busy).
- Autosave is deferred while audio playback or microphone recording is active (avoiding stutter/drop-outs), and
  runs once playback/recording stops.
- A crashed session (or SIGKILL child process holding the slot lock) leaves a recovery copy that is offered on the
  next start; live sessions' locked autosaves are NOT offered as crashed recoveries.
- Recovering restores exact 32-bit float audio samples, original source path, labels and dirty state.
- Normal save, clean undo, and normal close remove the recovery copy.
- Disk limits for long recordings (512 MiB per-recording cap, 512 MiB minimum free-space floor, max 3 copies /
  1 GiB total cap) prevent filling the disk and keep any previous good recovery copy intact on mid-write failure.
- planCloseBackup / confirmClose remain untouched and keep their separate unsaved/Recovery-... folder.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/tempo_editor_autosave_test.py .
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

import numpy as np

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if hasattr(os, "geteuid") and os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")

tmp_home = Path(tempfile.mkdtemp(prefix="tempo-autosave-test-"))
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
(tmp_home / "Music").mkdir(parents=True, exist_ok=True)

sys.path[:0] = [str(ROOT / "apps"), str(ROOT / "shell")]

from PySide6.QtGui import QGuiApplication  # noqa: E402
app = QGuiApplication(["tempo-autosave-test", "-platform", "offscreen"])

import huginn_tempo_edit as ed  # noqa: E402
import huginn_tempo_editor as te  # noqa: E402

ok = fail = 0


def check(what, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("FAIL", what, extra, flush=True)


def wait_until(cond, timeout=8.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return cond()


try:
    autosave_root = te.Editor._autosave_root()
    src = tmp_home / "voice.wav"
    orig_samples = np.linspace(-0.5, 0.5, 9600, dtype=np.float32)[:, None]
    d0 = ed.Doc.from_array(orig_samples, "Voice")
    ed.write_clip(str(src), d0.clip)
    d0.close()

    # ======================================================================================== 1. Background autosave (off GUI thread, non-blocking)
    gui_tid = threading.get_ident()
    write_threads = []
    real_write_clip = ed.write_clip

    def _track_write(*a, **kw):
        write_threads.append(threading.get_ident())
        return real_write_clip(*a, **kw)

    e1 = te.Editor(demo=False)
    e1.AUTOSAVE_MS = 60
    e1.AUTOSAVE_DEFER_MS = 40
    e1.openFile(str(src))
    check("editor opens test WAV", wait_until(lambda: e1.open and not e1.busy))
    e1.select(0, 1200)
    with patch.object(ed, "write_clip", side_effect=_track_write):
        e1.silence()
        e1.addLabel("Intro cut")
        expected_v1 = e1.doc().clip.read(0, e1.doc().length)
        slot = e1._autosave_slot
        slot_dir = autosave_root / slot
        busy_seen = e1.busy
        done = wait_until(lambda: (slot_dir / "Recording.wav").is_file() and (slot_dir / "Recording.json").is_file() and not e1._autosave_busy)
    check("unsaved edits create recovery copy in background without setting editor.busy",
          done and busy_seen == "" and write_threads and all(tid != gui_tid for tid in write_threads),
          (done, busy_seen, write_threads, gui_tid))

    # ======================================================================================== 2. Deferred while playing or recording (no audio drop-outs)
    e1.select(1200, 2400)
    e1.silence()
    expected_v2 = e1.doc().clip.read(0, e1.doc().length)
    v2 = e1.doc().version
    # Simulate active playback -> autosave must defer!
    e1._play.running = True
    time.sleep(0.15)
    for _ in range(10):
        app.processEvents()
        time.sleep(0.01)
    check("autosave defers while playback is running (no stutter/drop-outs)",
          e1._autosaved_ver != v2 and not e1._autosave_busy, (e1._autosaved_ver, v2, e1._autosave_busy))
    # Stop playback -> deferred autosave runs immediately!
    e1._stop_play()
    check("deferred autosave runs promptly once playback stops",
          wait_until(lambda: e1._autosaved_ver == v2 and not e1._autosave_busy), (e1._autosaved_ver, v2))

    # Same check while recording
    e1.select(2400, 3000)
    e1.silence()
    v3 = e1.doc().version
    e1._rec = {"bytes": bytearray(), "at": (0, 0), "t0": time.monotonic()}
    time.sleep(0.15)
    for _ in range(10):
        app.processEvents()
        time.sleep(0.01)
    check("autosave defers while microphone recording is active",
          e1._autosaved_ver != v3 and not e1._autosave_busy, (e1._autosaved_ver, v3))
    e1._rec = None
    e1._maybe_flush_deferred_autosave()
    check("deferred autosave runs once recording ends",
          wait_until(lambda: e1._autosaved_ver == v3 and not e1._autosave_busy), (e1._autosaved_ver, v3))
    expected_v3 = e1.doc().clip.read(0, e1.doc().length)

    # ======================================================================================== 3. Live locked slot is NOT offered; crashed (SIGKILL) slot IS offered & recovered
    e_peer = te.Editor(demo=False)
    check("another live Tempo window does NOT offer the active window's locked autosave",
          not e_peer.hasRecovery, e_peer.recovery)

    # Simulate a real child process holding the lock, then SIGKILL it (crash!)
    e1._release_autosave_lock(remove_lock_file=False)   # hand off lock file to child process
    lock_file = autosave_root / f"{slot}.lock"
    child_code = (
        "import fcntl, os, time\n"
        f"fd = os.open({str(lock_file)!r}, os.O_RDWR | os.O_CREAT, 0o600)\n"
        "fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
        "print('LOCKED', flush=True)\n"
        "time.sleep(60)\n"
    )
    child = subprocess.Popen([sys.executable, "-c", child_code], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    assert child.stdout.readline().strip() == "LOCKED"
    try:
        e_while_alive = te.Editor(demo=False)
        check("external live process holding autosave lock is not treated as crashed", not e_while_alive.hasRecovery)
    finally:
        os.kill(child.pid, signal.SIGKILL)
        child.wait(timeout=5)
    # Detach e1 without calling close() so it mirrors a crashed process leaving slot_dir behind
    e1._autosave_timer.stop()
    e1._autosave_slot = ""
    e1._doc.close()
    e1._doc = None

    e2 = te.Editor(demo=False)
    check("after a crash (SIGKILL), next Tempo startup offers the recovery copy",
          e2.hasRecovery and e2.recovery.get("name") == "voice" and e2.recovery.get("source") == str(src),
          e2.recovery)
    e2.recoverUnsaved()
    check("recoverUnsaved() opens exact audio samples, source path, labels and dirty=True",
          wait_until(lambda: e2.open and not e2.busy)
          and e2.dirty
          and e2.doc().path == str(src)
          and len(e2.doc().labels) == 1 and e2.doc().labels[0]["text"] == "Intro cut"
          and np.array_equal(e2.doc().clip.read(0, e2.doc().length), expected_v3)
          and not e2.hasRecovery,
          (e2.open, e2.dirty, e2.doc().path if e2.doc() else None, e2.hasRecovery))

    # ======================================================================================== 4. Normal save removes recovery copy
    e2.AUTOSAVE_MS = 50
    e2.select(0, 100)
    e2.silence()
    slot2 = e2._autosave_slot
    check("recovered session makes its own recovery copy while still unsaved",
          wait_until(lambda: (autosave_root / slot2 / "Recording.wav").is_file() and not e2._autosave_busy))
    e2.save()
    check("normal save removes the recovery copy",
          wait_until(lambda: not e2.dirty and not e2.busy)
          and not (autosave_root / slot2).exists(),
          (e2.dirty, (autosave_root / slot2).exists()))

    # ======================================================================================== 5. Normal close removes recovery copy (and clean undo removes it)
    e2.select(0, 100)
    e2.silence()
    check("edit creates recovery copy again",
          wait_until(lambda: (autosave_root / slot2 / "Recording.wav").is_file() and not e2._autosave_busy))
    e2.undo()
    check("undoing back to clean removes the recovery copy",
          not e2.dirty and not (autosave_root / slot2).exists())

    e2.select(0, 100)
    e2.silence()
    check("edit creates recovery copy before normal close",
          wait_until(lambda: (autosave_root / slot2 / "Recording.wav").is_file() and not e2._autosave_busy))
    e2.close()
    check("normal close removes the recovery copy", not (autosave_root / slot2).exists())

    # ======================================================================================== 6. Mid-write failure keeps previous good recovery copy & cleans staging
    e3 = te.Editor(demo=False)
    e3.AUTOSAVE_MS = 50
    e3.openFile(str(src))
    wait_until(lambda: e3.open and not e3.busy)
    e3.select(0, 200)
    e3.silence()
    slot3 = e3._autosave_slot
    check("first recovery copy written cleanly",
          wait_until(lambda: (autosave_root / slot3 / "Recording.wav").is_file() and not e3._autosave_busy))
    good_wav_bytes = (autosave_root / slot3 / "Recording.wav").read_bytes()
    good_json_text = (autosave_root / slot3 / "Recording.json").read_text(encoding="utf-8")

    # Fail next autosave mid-write -> previous good recovery copy MUST stay intact and no .staging left!
    with patch.object(ed, "write_clip", side_effect=OSError(errno.ENOSPC, "No space left on device")):
        e3.select(200, 400)
        e3.silence()
        time.sleep(0.15)
        wait_until(lambda: not e3._autosave_busy)
    stale_dirs = list(autosave_root.glob(".staging-*")) + list(autosave_root.glob(".old-*"))
    check("mid-write autosave failure keeps previous good recovery copy intact and cleans up staging",
          (autosave_root / slot3 / "Recording.wav").read_bytes() == good_wav_bytes
          and (autosave_root / slot3 / "Recording.json").read_text(encoding="utf-8") == good_json_text
          and not stale_dirs,
          stale_dirs)
    e3.close()

    # ======================================================================================== 7. Disk limits: long recording cap, free-space floor, max copies pruning
    e4 = te.Editor(demo=False)
    e4.AUTOSAVE_MS = 40
    e4.AUTOSAVE_MAX_BYTES = 1024    # tiny cap to trigger long-recording guard cleanly
    said4 = []
    e4.said.connect(lambda m, b: said4.append(m))
    e4.openFile(str(src))
    wait_until(lambda: e4.open and not e4.busy)
    slot4 = e4._autosave_slot
    e4.select(0, 100)
    e4.silence()
    time.sleep(0.15)
    for _ in range(10):
        app.processEvents()
        time.sleep(0.01)
    check("recording over per-recording cap skips autosave and warns once without writing",
          not (autosave_root / slot4).exists() and any("512 MB" in m for m in said4),
          ((autosave_root / slot4).exists(), said4))
    e4.close()

    # Low free disk space floor
    e5 = te.Editor(demo=False)
    e5.AUTOSAVE_MS = 40
    said5 = []
    e5.said.connect(lambda m, b: said5.append(m))
    e5.openFile(str(src))
    wait_until(lambda: e5.open and not e5.busy)
    slot5 = e5._autosave_slot
    fake_usage = shutil._ntuple_diskusage(total=10**9, used=10**9 - 10**7, free=10**7)  # only 10 MB free (< 512 MB floor)
    with patch("shutil.disk_usage", return_value=fake_usage):
        e5.select(0, 100)
        e5.silence()
        wait_until(lambda: any("free disk space" in m for m in said5))
    check("low free disk space skips autosave and warns without filling disk",
          not (autosave_root / slot5).exists() and any("free disk space" in m for m in said5),
          ((autosave_root / slot5).exists(), said5))
    e5.close()

    # Retention cap: creating 5 unlocked crashed copies prunes down to AUTOSAVE_MAX_COPIES (3)
    autosave_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    for k in range(5):
        d = autosave_root / f"crashed-{k}"
        d.mkdir(exist_ok=True)
        (d / "Recording.wav").write_bytes(b"RIFF" + b"\x00" * 100)
        (d / "Recording.json").write_text(json.dumps({"name": f"Rec {k}", "saved_at": 1000.0 + k}), encoding="utf-8")
    e6 = te.Editor(demo=False)
    kept_names = sorted(p.name for p in autosave_root.iterdir() if p.is_dir())
    check("autosave retention prunes crashed copies down to AUTOSAVE_MAX_COPIES (3 newest)",
          kept_names == ["crashed-2", "crashed-3", "crashed-4"] and e6.hasRecovery and e6.recovery["name"] == "Rec 4",
          (kept_names, e6.recovery))
    e6.discardRecovery()
    check("discardRecovery removes the offered copy and advances to the next newest",
          not (autosave_root / "crashed-4").exists() and e6.hasRecovery and e6.recovery["name"] == "Rec 3",
          e6.recovery)

    # ======================================================================================== 8. Mid-swap crash rescue & live-staging isolation
    shutil.rmtree(autosave_root, ignore_errors=True)
    autosave_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    # 8a. Crash right after renaming target -> .old.<slot>.<rand> before renaming staging -> target
    old_swap = autosave_root / ".old.crashed-midswap.abc123"
    old_swap.mkdir()
    (old_swap / "Recording.wav").write_bytes(b"RIFF" + b"\x00" * 100)
    (old_swap / "Recording.json").write_text(json.dumps({"name": "MidSwap", "saved_at": 2000.0}), encoding="utf-8")
    # 8b. Another live window writing .staging.<live-slot>.<rand> while holding <live-slot>.lock
    live_slot = "session-live-9999"
    live_staging = autosave_root / f".staging.{live_slot}.xyz789"
    live_staging.mkdir()
    (live_staging / "Recording.wav").write_bytes(b"partial")
    holder = subprocess.Popen(
        [sys.executable, "-c",
         "import fcntl, os, sys, time; fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT, 0o600); "
         "fcntl.flock(fd, fcntl.LOCK_EX); sys.stdout.write('LOCKED\\n'); sys.stdout.flush(); time.sleep(30)",
         str(autosave_root / f"{live_slot}.lock")],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        assert holder.stdout.readline().strip() == "LOCKED"
        e7 = te.Editor(demo=False)
        check("crash mid-swap rescues .old.<slot>.<rand> back to <slot> and offers it",
              (autosave_root / "crashed-midswap").is_dir() and e7.hasRecovery and e7.recovery["name"] == "MidSwap",
              (e7.hasRecovery, e7.recovery))
        check("second window starting does not delete a live window's .staging.<slot>.<rand>",
              live_staging.is_dir(), live_staging)
        e7.discardRecovery()
        e7.close()
    finally:
        holder.kill()
        holder.wait(timeout=5)

    # ======================================================================================== 9. recoverUnsaved keeps folder if adopt rename fails (review #3)
    shutil.rmtree(autosave_root, ignore_errors=True)
    autosave_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    keep_dir = autosave_root / "crashed-keep"
    keep_dir.mkdir()
    shutil.copy2(src, keep_dir / "Recording.wav")
    (keep_dir / "Recording.json").write_text(json.dumps({
        "name": "KeepMe", "source": str(src), "region": "", "labels": [], "saved_at": 3000.0, "frames": 24000,
    }), encoding="utf-8")
    e8 = te.Editor(demo=False)
    e8.AUTOSAVE_MS = 60_000
    real_rename = os.rename

    def _fail_adopt_rename(a, b, *args, **kw):
        if Path(a) == keep_dir:
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        return real_rename(a, b, *args, **kw)

    with patch("os.rename", side_effect=_fail_adopt_rename):
        e8.recoverUnsaved()
        wait_until(lambda: e8.open and not e8.busy)
    check("recoverUnsaved keeps crashed folder on disk if adopt rename fails, until replaced or saved/closed",
          keep_dir.is_dir() and (keep_dir / "Recording.wav").is_file() and not e8.hasRecovery,
          (keep_dir.exists(), e8.hasRecovery))
    # Once a new recovery copy is written for the session, the old fallback folder is cleaned up
    e8.AUTOSAVE_MS = 40
    e8._autosave_timer.start(40)
    wait_until(lambda: (autosave_root / e8._autosave_slot / "Recording.wav").is_file() and not keep_dir.exists())
    check("fallback recovery folder is removed once a new recovery copy succeeds",
          (autosave_root / e8._autosave_slot / "Recording.wav").is_file() and not keep_dir.exists(),
          (e8._autosave_slot, keep_dir.exists()))
    e8.close()

    # ======================================================================================== 10. _on_autosave_done reschedules after gen change while busy (review #4)
    shutil.rmtree(autosave_root, ignore_errors=True)
    e9 = te.Editor(demo=False)
    e9.AUTOSAVE_MS = 40
    e9.openFile(str(src))
    wait_until(lambda: e9.open and not e9.busy)
    started_ev = threading.Event()
    release_ev = threading.Event()
    orig_write_clip = ed.write_clip
    first_call = [True]

    def _slow_first_write(*args, **kw):
        if first_call[0]:
            first_call[0] = False
            started_ev.set()
            release_ev.wait(timeout=5.0)
        return orig_write_clip(*args, **kw)

    with patch.object(ed, "write_clip", side_effect=_slow_first_write):
        e9.select(0, 100)
        e9.silence()
        wait_until(lambda: started_ev.is_set() and e9._autosave_busy, timeout=5.0)
        # Switch to a new dirty document while the first autosave is still writing (changes _autosave_gen)
        doc_b = ed.Doc.from_array(np.full((4800, 1), 0.25, np.float32), "DocB")
        e9._set_doc(doc_b)
        slot_b = e9._autosave_slot
        e9.select(0, 100)
        e9.silence()
        # Now let the stale gen's worker finish; DocB must get its own recovery copy without any further edit
        release_ev.set()
        wait_until(lambda: (autosave_root / slot_b / "Recording.wav").is_file(), timeout=5.0)
    check("_on_autosave_done schedules recovery copy when generation changed while previous write was in flight",
          (autosave_root / slot_b / "Recording.wav").is_file() and (autosave_root / slot_b / "Recording.json").is_file(),
          (slot_b, (autosave_root / slot_b).exists()))
    e9.close()

    # ======================================================================================== 11. planCloseBackup remains independent in unsaved/
    e6.openFile(str(src))
    wait_until(lambda: e6.open and not e6.busy)
    planned = Path(e6.planCloseBackup())
    check("planCloseBackup still targets unsaved/Recovery-... separate from autosave/",
          "unsaved" in planned.parts and planned.parent.parent != autosave_root, planned)
    e6.close()

finally:
    shutil.rmtree(tmp_home, ignore_errors=True)

print(f"{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
