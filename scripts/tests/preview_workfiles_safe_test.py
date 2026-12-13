"""Per-window previews, atomic caches, damaged-image rebuilds, Tempo crash logs and region saves (backlog 116 / F55).

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/preview_workfiles_safe_test.py .
"""
import base64
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

import numpy as np

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")

tmp = Path(tempfile.mkdtemp(prefix="f55-preview-"))
home = tmp / "home"
for sub in ("Documents", "Videos", "Music", "Pictures", "c", "d", "cache", "rt"):
    (home / sub).mkdir(parents=True)
os.chmod(home / "rt", 0o700)
os.environ.update(
    HOME=str(home),
    XDG_CONFIG_HOME=str(home / "c"),
    XDG_DATA_HOME=str(home / "d"),
    XDG_CACHE_HOME=str(home / "cache"),
    XDG_RUNTIME_DIR=str(home / "rt"),
    QT_QPA_PLATFORM="offscreen",
)
sys.path[:0] = [str(ROOT / "apps")]

from PySide6.QtCore import QBuffer, QByteArray, QCoreApplication, QIODevice, QSize  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage  # noqa: E402

app = QGuiApplication([])

ok = fail = 0


def check(what, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
        print("ok  ", what)
    else:
        fail += 1
        print("FAIL", what, extra)


def count_fsyncs(fn):
    fds = []
    real_fsync = os.fsync
    with patch("os.fsync", side_effect=lambda fd: (fds.append(fd), real_fsync(fd))[1]):
        res = fn()
    return res, len(fds)


def make_png_bytes(color="#3388CC") -> bytes:
    img = QImage(32, 32, QImage.Format.Format_ARGB32)
    img.fill(QColor(color))
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return bytes(ba)


try:
    import huginn_app_thumbs as thumbs
    import huginn_clips as hc
    import huginn_slides as hsl
    import huginn_slides_model as sm
    import huginn_tempo as ht
    import huginn_tempo_edit as te

    # ====================================================================================== 1. Clips
    hc.CACHE = tmp / "clips_cache"
    c1 = hc.Clips(demo=False)
    c2 = hc.Clips(demo=False)
    check("clips: two windows have separate work directories",
          hasattr(c1, "_work_dir") and hasattr(c2, "_work_dir") and c1._work_dir != c2._work_dir,
          (getattr(c1, "_work_dir", None), getattr(c2, "_work_dir", None)))

    # _render_still uses per-window unique files (not shared CACHE/still/p.mlt or frame.png) and cleans up
    c1._p["clips"].append(hc.blank_title("ct1", "v1", 0.0, 2.0, "Title", "plain"))
    seen_args = []

    def fake_melt(cmd, **kwargs):
        empty = "" if kwargs.get("text") else b""
        if not cmd or cmd[0] != "melt":
            return subprocess.CompletedProcess(cmd, 0, empty, empty)
        seen_args.append(list(cmd))
        out_arg = next((a.split("avformat:", 1)[1] for a in cmd if isinstance(a, str) and a.startswith("avformat:")), "")
        if out_arg:
            Path(out_arg).write_bytes(make_png_bytes("#22AA66"))
        return subprocess.CompletedProcess(cmd, 0, empty, empty)

    with patch.object(hc, "mlt", None), \
         patch.object(hc.shutil, "which", return_value="/usr/bin/melt"), \
         patch.object(hc.subprocess, "run", side_effect=fake_melt):
        c1._render_still()
        end_t = time.monotonic() + 5.0
        while time.monotonic() < end_t and c1._melt_busy:
            QCoreApplication.processEvents()
            time.sleep(0.01)
        QCoreApplication.processEvents()
    used_mlt = seen_args[0][1] if seen_args else ""
    used_png = next((a.split("avformat:", 1)[1] for a in (seen_args[0] if seen_args else []) if a.startswith("avformat:")), "")
    check("clips: _render_still uses per-window unique MLT and PNG inside _work_dir and cleans up",
          str(c1._work_dir) in used_mlt and str(c1._work_dir) in used_png
          and not Path(used_mlt).exists() and not Path(used_png).exists()
          and not (hc.CACHE / "still" / "p.mlt").exists() and not (hc.CACHE / "still" / "frame.png").exists(),
          (used_mlt, used_png))

    # _make_thumbs checks damaged cached thumbnails and replaces atomically
    clip_img = tmp / "clip_src.png"
    clip_img.write_bytes(make_png_bytes("#AA5522"))
    t_folder = hc.CACHE / "thumbs" / hc.file_key(str(clip_img))
    t_folder.mkdir(parents=True, exist_ok=True)
    bad_thumb = t_folder / "0.jpg"
    bad_thumb.write_bytes(b"BROKEN-JPG")

    def fake_thumb_ff(cmd, **kwargs):
        empty = "" if kwargs.get("text") else b""
        if not cmd or cmd[0] != "ffmpeg":
            return subprocess.CompletedProcess(cmd, 0, empty, empty)
        out_p = Path(cmd[-1])
        img = QImage(32, 32, QImage.Format.Format_RGB32)
        img.fill(QColor("#33AA55"))
        img.save(str(out_p), "JPG")
        return subprocess.CompletedProcess(cmd, 0, empty, empty)

    with patch.object(hc.subprocess, "run", side_effect=fake_thumb_ff):
        c1._pictured["m_th"] = str(clip_img)                  # (the file this item has now: pictures of an older one are dropped)
        c1._make_thumbs({"id": "m_th", "kind": "image", "path": str(clip_img), "duration": 5.0})
        end_t = time.monotonic() + 5.0
        while time.monotonic() < end_t and not c1._thumbs.get("m_th"):
            QCoreApplication.processEvents()
            time.sleep(0.01)
        QCoreApplication.processEvents()
    check("clips: damaged cached thumbnail is detected and replaced atomically",
          bool(c1._thumbs.get("m_th")) and not QImage(str(bad_thumb)).isNull()
          and not list(t_folder.glob("*.saving*")),
          (c1._thumbs.get("m_th"), bad_thumb.stat().st_size if bad_thumb.exists() else 0))

    # scope() writes inside each window's own _work_dir so two windows never overwrite or delete each other's scopes
    if hc.FrameProvider is not None:
        p1, p2 = hc.FrameProvider(), hc.FrameProvider()
        p1.image = QImage(32, 32, QImage.Format.Format_ARGB32)
        p1.image.fill(QColor("#224488"))
        p2.image = QImage(32, 32, QImage.Format.Format_ARGB32)
        p2.image.fill(QColor("#884422"))
        c1._provider, c2._provider = p1, p2

        def fake_scope_ff(cmd, **kwargs):
            empty = "" if kwargs.get("text") else b""
            if not cmd or cmd[0] != "ffmpeg":
                return subprocess.CompletedProcess(cmd, 0, empty, empty)
            Path(cmd[-1]).write_bytes(make_png_bytes("#44CC88"))
            return subprocess.CompletedProcess(cmd, 0, empty, empty)

        with patch.object(hc.subprocess, "run", side_effect=fake_scope_ff):
            s1 = c1.scope("waveform")
            s2 = c2.scope("waveform")
            end_t = time.monotonic() + 5.0
            while time.monotonic() < end_t and (not c1._scope_url or not c2._scope_url):
                QCoreApplication.processEvents()
                time.sleep(0.01)
            QCoreApplication.processEvents()
        check("clips: two windows keep separate scope files and don't delete each other's",
              s1 != s2 and str(c1._work_dir) in s1 and str(c2._work_dir) in s2
              and Path(s1).is_file() and Path(s2).is_file(),
              (s1, s2))

    # crashed window cleanup sweeps dead-PID work dirs and preserves live-PID ones
    dead_run = hc.CACHE / "runs" / "99999999-deadbeef"
    dead_run.mkdir(parents=True)
    (dead_run / "p-1234.mlt").write_text("<mlt/>")
    dead_still = hc.CACHE / "still"
    dead_still.mkdir(parents=True, exist_ok=True)
    dead_mlt = dead_still / "full-99999999-abcd1234.mlt"
    dead_mlt.write_text("<mlt/>")
    live_run = hc.CACHE / "runs" / f"{os.getpid()}-livekeep"
    live_run.mkdir(parents=True)
    hc._sweep_stale_work(hc.CACHE)
    check("clips: stale work from dead PID is swept while live PID work stays",
          not dead_run.exists() and not dead_mlt.exists() and live_run.exists(),
          (dead_run.exists(), dead_mlt.exists(), live_run.exists()))
    shutil.rmtree(live_run, ignore_errors=True)

    c1._work_dir.mkdir(parents=True, exist_ok=True)
    (c1._work_dir / "left.mlt").write_text("x")
    c1.leaving()
    c2.leaving()
    check("clips: leaving() removes the window's work directory", not c1._work_dir.exists())

    # ====================================================================================== 2. Slides cache
    sl = hsl.Slides(demo=False)
    sl._cache = tmp / "slides_cache"
    sl._cache.mkdir()
    look = sm.THEMES["realm"]
    table_item = {"id": "t1", "kind": "table", "x": 10, "y": 10, "w": 300, "h": 140,
                  "cells": [["A", "B"], ["1", "2"]], "header": True}
    uri1, sl_sync1 = count_fsyncs(lambda: sl._drawn(table_item, look))
    drawn_path = Path(uri1.removeprefix("file://"))
    check("slides: _drawn writes atomically with fsync, 0o600, and valid PNG",
          drawn_path.is_file() and sl_sync1 >= 2 and stat.S_IMODE(os.stat(drawn_path).st_mode) == 0o600
          and not QImage(str(drawn_path)).isNull() and not list(sl._cache.glob("*.saving*")),
          (uri1, sl_sync1))

    # corrupt the cached _drawn picture -> next read detects damage and regenerates it!
    drawn_path.write_bytes(b"NOT-A-VALID-PNG-TRUNCATED")
    uri2 = sl._drawn(table_item, look)
    check("slides: damaged cached _drawn picture is detected and regenerated",
          uri2 == uri1 and not QImage(str(drawn_path)).isNull() and drawn_path.stat().st_size > 100,
          (uri2, drawn_path.stat().st_size))

    # _file_for writes atomically and regenerates if damaged on disk
    raw_png = make_png_bytes("#DD4455")
    data_uri = "data:image/png;base64," + base64.b64encode(raw_png).decode()
    furi1, sl_sync2 = count_fsyncs(lambda: sl._file_for(data_uri))
    fpath = Path(furi1.removeprefix("file://"))
    check("slides: _file_for writes atomically with fsync and 0o600",
          fpath.is_file() and sl_sync2 >= 2 and stat.S_IMODE(os.stat(fpath).st_mode) == 0o600
          and not QImage(str(fpath)).isNull(),
          (furi1, sl_sync2))

    fpath.write_bytes(b"BROKEN-IMAGE")
    furi2 = sl._file_for(data_uri)
    check("slides: damaged cached _file_for picture is detected and regenerated",
          furi2 == furi1 and not QImage(str(fpath)).isNull() and fpath.read_bytes() == raw_png)

    # trim_cache sweeps stale .saving* leftovers from crashed windows
    stale_sv = sl._cache / ".item-dead.png.1234.saving.png"
    stale_sv.write_bytes(b"half")
    old_t = time.time() - 600
    os.utime(stale_sv, (old_t, old_t))
    hsl.trim_cache(sl._cache)
    check("slides: trim_cache sweeps stale .saving temp files left by crashed windows", not stale_sv.exists())

    # ====================================================================================== 3. Files thumbnails
    th_cache = tmp / "thumbs_cache"
    th_cache.mkdir()
    stale_th = th_cache / ".dead.png.xyz.saving.png"
    stale_th.write_bytes(b"half")
    os.utime(stale_th, (old_t, old_t))
    with patch.dict(os.environ, {"XDG_CACHE_HOME": str(tmp / "thumbs_xdg")}):
        ft = thumbs.FileThumb()
    ft._cache = th_cache
    # re-run stale sweep via fresh init pointing at th_cache
    (tmp / "thumbs_xdg" / "huginn" / "thumbs").mkdir(parents=True, exist_ok=True)
    stale_th2 = tmp / "thumbs_xdg" / "huginn" / "thumbs" / ".dead.png.xyz.saving.png"
    stale_th2.write_bytes(b"half")
    os.utime(stale_th2, (old_t, old_t))
    with patch.dict(os.environ, {"XDG_CACHE_HOME": str(tmp / "thumbs_xdg")}):
        ft2 = thumbs.FileThumb()
    check("thumbs: FileThumb startup cleans stale .saving temp files from crashed windows", not stale_th2.exists())

    src_pic = tmp / "photo.png"
    src_pic.write_bytes(make_png_bytes("#55CC77"))
    img_out, th_sync = count_fsyncs(lambda: ft2.requestImage(str(src_pic), QSize(), QSize()))
    cached_pngs = list(ft2._cache.glob("*.png"))
    check("thumbs: requestImage saves thumbnail atomically with fsync and 0o600",
          not img_out.isNull() and img_out.width() == ft2.W and th_sync >= 2
          and len(cached_pngs) == 1 and stat.S_IMODE(os.stat(cached_pngs[0]).st_mode) == 0o600
          and not list(ft2._cache.glob("*.saving*")),
          (th_sync, cached_pngs))

    # corrupt cached thumbnail -> requestImage detects damage and regenerates valid PNG
    cached_pngs[0].write_bytes(b"TRUNCATED-THUMB")
    rebuilt = ft2.requestImage(str(src_pic), QSize(), QSize())
    check("thumbs: damaged cached thumbnail is detected and rebuilt cleanly",
          not rebuilt.isNull() and rebuilt.width() == ft2.W
          and not QImage(str(cached_pngs[0])).isNull() and cached_pngs[0].stat().st_size > 100)

    # concurrent threads requesting the same thumbnail never read a torn/null image
    cached_pngs[0].unlink()
    results, errs = [], []

    def worker():
        try:
            im = ft2.requestImage(str(src_pic), QSize(), QSize())
            results.append(not im.isNull() and im.width() == ft2.W)
        except Exception as err:  # noqa: BLE001
            errs.append(err)

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    check("thumbs: 6 concurrent threads generating the same thumbnail all get valid pictures",
          not errs and len(results) == 6 and all(results) and not list(ft2._cache.glob("*.saving*")),
          (errs, results))

    # ====================================================================================== 4. Tempo crash log & video pictures
    ht.STATE = tmp / "tempo_state" / "state.json"
    ht.OPEN_MARK = ht.STATE.parent / "open.json"
    ht.CRASH_LOG = ht.STATE.parent / "crash.log"
    ht.CRASH_RUNS = ht.STATE.parent / "runs"

    t1 = ht.Tempo(demo=False)
    t1.newProject("empty", "Song One")
    t1._watch_crashes()
    m1, l1 = t1._open_mark, t1._crash_log
    l1.write_text("run1-sentinel\n", encoding="utf-8")

    t2 = ht.Tempo(demo=False)
    t2.newProject("empty", "Song Two")
    t2._watch_crashes()
    m2, l2 = t2._open_mark, t2._crash_log

    check("tempo: two windows get distinct crash logs and open marks, and window 2 doesn't truncate window 1's log",
          m1 != m2 and l1 != l2 and m1.exists() and m2.exists()
          and "run1-sentinel" in l1.read_text(encoding="utf-8"),
          (m1, m2, l1, l2))

    # closing window 2 cleans only window 2's mark/log, leaving window 1 intact
    t2.leaving()
    check("tempo: closing window 2 leaves window 1's crash log and open mark intact",
          not m2.exists() and not l2.exists() and m1.exists() and l1.exists())

    # live process mark is NOT treated as a crash by last_time()
    check("tempo: live run is not misreported as a crash", ht.last_time() == "")
    t1.leaving()
    check("tempo: closing window 1 removes its mark and crash log", not m1.exists() and not l1.exists())

    # simulated crashed dead-PID run IS reported and cleaned up by last_time(consume=True)
    runs_dir = ht.STATE.parent / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    dead_m = runs_dir / "open-99999999-dead1234.json"
    dead_l = runs_dir / "crash-99999999-dead1234.log"
    dead_m.write_text(json.dumps({"pid": 99999999, "plugins": ["Hall Reverb"]}), encoding="utf-8")
    dead_l.write_text("Fatal Python error: Segmentation fault\n\nCurrent thread 0x1:\n  File \"huginn_tempo_lv2.py\", line 1\n\n", encoding="utf-8")
    msg = ht.last_time(consume=True)
    check("tempo: crashed dead-PID run is reported with its plugin and cleaned up",
          "Hall Reverb" in msg and "inside a plugin" in msg and not dead_m.exists() and not dead_l.exists(),
          (msg, dead_m.exists(), dead_l.exists()))

    # videoFrame detects damaged JPEG frame, drops done marker and triggers regeneration
    ht.PICTURES = tmp / "tempo_pics"
    vid_file = tmp / "movie.mp4"
    vid_file.write_bytes(b"fake-video")
    pdir = ht.picture_dir(str(vid_file))
    pdir.mkdir(parents=True)
    (pdir / "done").write_text(json.dumps({"rate": 10.0, "count": 5}), encoding="utf-8")
    (pdir / "f00001.jpg").write_bytes(b"NOT-A-JPEG")
    t1._p["video"] = {"file": str(vid_file), "name": "movie.mp4", "duration": 1.0, "offset": 0.0, "fps": 25.0}
    regen_called = []
    with patch.object(t1, "_make_pictures", side_effect=lambda: regen_called.append(True)):
        got_url = t1.videoFrame(0.0)
    check("tempo: videoFrame rejects damaged JPEG, clears done marker, and regenerates",
          got_url == "" and not (pdir / "done").exists() and len(regen_called) == 1,
          (got_url, (pdir / "done").exists(), regen_called))

    # ====================================================================================== 5. Tempo editor region audio
    ed_dir = tmp / "region_audio"
    ed_dir.mkdir()
    orig_wav = ed_dir / "vocal.wav"
    tone = (0.2 * np.sin(2 * np.pi * 440.0 * np.arange(te.SR // 5) / te.SR)).astype(np.float32)
    stereo = np.stack([tone, tone], axis=1)
    ed_obj = t1._editor
    saved_paths = []
    ed_obj.finished.connect(lambda _rid, p: saved_paths.append(p))

    def save_one_region(doc_arr):
        d = te.Doc.from_array(doc_arr, "vocal")
        d.path = str(orig_wav)
        ed_obj._set_doc(d)
        ed_obj._doc.saved = -1
        ed_obj._region = "r1"
        ed_obj._save_region()
        end_t = time.monotonic() + 10.0
        while time.monotonic() < end_t and ed_obj._busy:
            QCoreApplication.processEvents()
            time.sleep(0.01)
        QCoreApplication.processEvents()

    # Two region saves in the exact same second must never collide or overwrite what Undo needs
    with patch("time.time", return_value=1700012345.0):
        save_one_region(stereo)
        first_bytes = Path(saved_paths[0]).read_bytes() if saved_paths else b""
        save_one_region(stereo * 0.5)
    check("tempo_editor: two region saves in the same second get distinct files and never overwrite Undo's file",
          len(saved_paths) == 2 and saved_paths[0] != saved_paths[1]
          and Path(saved_paths[0]).read_bytes() == first_bytes
          and Path(saved_paths[1]).is_file() and Path(saved_paths[1]).stat().st_size > 100,
          (saved_paths,))
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print(f"{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
