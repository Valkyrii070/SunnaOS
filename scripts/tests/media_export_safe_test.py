"""Media exports never overwrite or destroy the last good copy (backlog 110 / audit F49, part 2).

Covers Flipbook (PNG frames, WebP/APNG, SVG, sprite sheets, ffmpeg video, recovery copy),
Clips (captions, MLT, chapter mux), and Tempo (WAV, ffmpeg encode, game audio batch, clip writer, MIDI).

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/media_export_safe_test.py .
"""
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

import numpy as np

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")

tmp = Path(tempfile.mkdtemp(prefix="f49-media-"))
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

from PySide6.QtCore import QCoreApplication  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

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


try:
    import huginn_animate as ha
    import huginn_animate_doc as ad
    import huginn_animate_export as ax
    import huginn_clips as hc
    import huginn_tempo as ht
    import huginn_tempo_edit as te
    import huginn_tempo_engine as se
    import huginn_tempo_game as tg

    # ====================================================================================== 1. Flipbook
    doc = ad.new_doc(w=64, h=64, fps=12)
    doc["length"] = 4
    fb_dir = tmp / "flipbook"
    fb_dir.mkdir()

    # sprite_sheet: fsyncs and never mixes PNG/JSON/TRES from two runs
    sheet_png = fb_dir / "hero.png"
    sheet_json = fb_dir / "hero.json"
    sheet_tres = fb_dir / "hero.tres"
    _, n_sync = count_fsyncs(lambda: ax.export(doc, "sheet", sheet_png, {}))
    check("flipbook: sprite_sheet writes PNG, JSON and TRES with fsync and no leftovers",
          sheet_png.is_file() and sheet_json.is_file() and sheet_tres.is_file()
          and n_sync >= 6 and not list(fb_dir.glob("*.saving*")),
          (n_sync, list(fb_dir.glob("*.saving*"))))

    sheet_png.write_bytes(b"OLD-PNG-RUN1")
    sheet_json.write_text('{"run": 1}', encoding="utf-8")
    sheet_tres.write_text("OLD-TRES-RUN1", encoding="utf-8")

    real_write_text = Path.write_text

    def fail_on_tres(self_p, *args, **kwargs):
        if str(self_p).endswith(".saving.tres") or str(self_p).endswith(".tres"):
            raise OSError("disk full writing tres")
        return real_write_text(self_p, *args, **kwargs)

    with patch.object(Path, "write_text", fail_on_tres):
        raised_sh = False
        try:
            ax.export(doc, "sheet", sheet_png, {})
        except OSError:
            raised_sh = True
    check("flipbook: failed sprite_sheet leaves all 3 old files intact (never mixed) and no leftovers",
          raised_sh
          and sheet_png.read_bytes() == b"OLD-PNG-RUN1"
          and sheet_json.read_text() == '{"run": 1}'
          and sheet_tres.read_text() == "OLD-TRES-RUN1"
          and not list(fb_dir.glob("*.saving*")),
          (raised_sh, sheet_png.read_bytes()[:20], sheet_json.read_text(), list(fb_dir.glob("*.saving*"))))

    # PNG sequence: cancelling midway leaves all old frames untouched and no leftovers
    seq_dir = fb_dir / "frames"
    seq_dir.mkdir()
    for i in range(1, 5):
        (seq_dir / f"frame-{i:05d}.png").write_bytes(f"OLD-FRAME-{i}".encode())

    def cancel_on_2(frac):
        if frac >= 0.4:
            raise ax.Cancelled()

    cancelled_png = False
    try:
        ax.export(doc, "png", seq_dir, {}, step=cancel_on_2)
    except ax.Cancelled:
        cancelled_png = True
    check("flipbook: cancelled PNG folder export keeps all old frames untouched and leaves no leftovers",
          cancelled_png
          and all((seq_dir / f"frame-{i:05d}.png").read_bytes() == f"OLD-FRAME-{i}".encode() for i in range(1, 5))
          and not list(seq_dir.glob("*.saving*")),
          (cancelled_png, [(seq_dir / f"frame-{i:05d}.png").read_bytes() for i in range(1, 5)]))

    # PNG sequence re-export with shorter range cleans stale trailing frames
    ax.export(doc, "png", seq_dir, {"range": [0, 1]})
    check("flipbook: shorter PNG folder export removes stale trailing frames from earlier run",
          (seq_dir / "frame-00001.png").is_file() and (seq_dir / "frame-00002.png").is_file()
          and not (seq_dir / "frame-00003.png").exists() and not (seq_dir / "frame-00004.png").exists())

    # WebP export stages with fsync and preserves old file on failure
    webp_out = fb_dir / "anim.webp"
    _, w_sync = count_fsyncs(lambda: ax.export(doc, "webp", webp_out, {}))
    check("flipbook: webp export stages with fsync and leaves no leftovers",
          webp_out.is_file() and webp_out.stat().st_size > 0 and w_sync >= 2
          and not list(fb_dir.glob("*.saving*")), (w_sync,))

    webp_out.write_bytes(b"OLD-WEBP-GOOD")
    with patch("PIL.Image.Image.save", side_effect=OSError("disk full")):
        raised_w = False
        try:
            ax.export(doc, "webp", webp_out, {})
        except OSError:
            raised_w = True
    check("flipbook: failed webp export preserves existing file and leaves no leftovers",
          raised_w and webp_out.read_bytes() == b"OLD-WEBP-GOOD"
          and not list(fb_dir.glob("*.saving*")), (raised_w, webp_out.read_bytes()))

    # SVG export fsyncs and preserves old file on cancel
    svg_out = fb_dir / "anim.svg"
    _, svg_sync = count_fsyncs(lambda: ax.export(doc, "svg", svg_out, {}))
    check("flipbook: svg export uses unique part file, fsyncs, leaves no leftovers",
          svg_out.is_file() and "<svg" in svg_out.read_text() and svg_sync >= 2
          and not list(fb_dir.glob("*.part*")), (svg_sync,))

    svg_out.write_text("<svg>OLD-GOOD</svg>", encoding="utf-8")
    cancelled_svg = False
    try:
        ax.export(doc, "svg", svg_out, {}, step=cancel_on_2)
    except ax.Cancelled:
        cancelled_svg = True
    check("flipbook: cancelled svg export keeps existing SVG intact and cleans up part file",
          cancelled_svg and svg_out.read_text() == "<svg>OLD-GOOD</svg>"
          and not list(fb_dir.glob("*.part*")), (cancelled_svg, list(fb_dir.glob("*.part*"))))

    # ffmpeg video export: keeps .mp4 ending on part file, rejects empty/error, preserves old file
    if shutil.which("ffmpeg"):
        mp4_out = fb_dir / "clip.mp4"
        _, v_sync = count_fsyncs(lambda: ax.export(doc, "mp4", mp4_out, {}))
        check("flipbook: ffmpeg mp4 export stages with .mp4 ending, fsyncs, leaves no leftovers",
              mp4_out.is_file() and mp4_out.stat().st_size > 100 and v_sync >= 2
              and not list(fb_dir.glob("*.part*")), (v_sync,))
        mp4_out.write_bytes(b"OLD-MP4-GOOD")
        cancelled_mp4 = False
        try:
            ax.export(doc, "mp4", mp4_out, {}, step=cancel_on_2)
        except ax.Cancelled:
            cancelled_mp4 = True
        check("flipbook: cancelled ffmpeg mp4 export preserves old file and cleans up part file",
              cancelled_mp4 and mp4_out.read_bytes() == b"OLD-MP4-GOOD"
              and not list(fb_dir.glob("*.part*")), (cancelled_mp4, list(fb_dir.glob("*.part*"))))

    # Flipbook._keep_safe: private 0600 copy (never /tmp) and keeps _dirty True
    fb = ha.Animate(demo=False)
    fb._doc = ad.new_doc()
    fb._path = fb_dir / "locked_dir" / "story.hanim"
    fb._path.parent.mkdir()
    fb._dirty = True
    ha.RECOVERY = fb_dir / "recovery"
    with patch.object(fb, "save", return_value=False):
        kept_ok = fb._keep_safe()
    rec_files = list(ha.RECOVERY.glob("*.hanim"))
    check("flipbook: _keep_safe keeps private 0600 copy in private folder and keeps _dirty True",
          kept_ok and fb._dirty is True and len(rec_files) == 1
          and stat.S_IMODE(os.stat(ha.RECOVERY).st_mode) == 0o700
          and stat.S_IMODE(os.stat(rec_files[0]).st_mode) == 0o600,
          (kept_ok, fb._dirty, rec_files))

    # ====================================================================================== 2. Clips
    cl = hc.Clips(demo=False)
    cl_dir = tmp / "clips_out"
    cl_dir.mkdir()
    with patch.object(hc, "clips_folder", return_value=cl_dir):
        cl._p["tracks"].append({"id": "cap1", "kind": "video", "name": "Captions", "role": "captions", "hidden": False, "locked": False})
        cl._p["clips"].append(hc.blank_title("c99", "cap1", 0.0, 2.0, "Hello world", "caption"))
        srt_path, srt_sync = count_fsyncs(lambda: cl.exportCaptions("srt"))
        mlt_err, mlt_sync = count_fsyncs(lambda: cl.saveMlt())
    check("clips: exportCaptions and saveMlt write safely with fsync and no leftovers",
          bool(srt_path) and Path(srt_path).is_file() and srt_sync >= 2
          and mlt_err == "" and mlt_sync >= 2 and not list(cl_dir.glob("*.saving*")),
          (srt_path, srt_sync, mlt_err, mlt_sync))

    # _put_chapters failure preserves existing video and cleans up temp files
    chap_mp4 = cl_dir / "Movie.mp4"
    chap_mp4.write_bytes(b"GOOD-VIDEO-BEFORE-CHAPTERS")
    cl._put_chapters(chap_mp4, [(0.0, 5.0, "Intro"), (5.0, 10.0, "End")], "Saved Movie.mp4")
    end_t = time.monotonic() + 10.0
    while time.monotonic() < end_t and list(cl_dir.glob(".*chapters*")):
        QCoreApplication.processEvents()
        time.sleep(0.02)
    QCoreApplication.processEvents()
    check("clips: failed _put_chapters leaves existing video intact and cleans up temp files",
          chap_mp4.read_bytes() == b"GOOD-VIDEO-BEFORE-CHAPTERS"
          and not list(cl_dir.glob(".*chapter*")),
          (chap_mp4.read_bytes()[:30], list(cl_dir.glob(".*chapter*"))))

    # ====================================================================================== 3. Tempo
    tp_dir = tmp / "tempo"
    tp_dir.mkdir()
    tone = (0.2 * np.sin(2 * np.pi * 440.0 * np.arange(se.SR // 4) / se.SR)).astype(np.float32)
    stereo = np.stack([tone, tone], axis=1)

    # se.write_wav fsyncs and preserves existing WAV on failure
    w_path = tp_dir / "mix.wav"
    _, wav_sync = count_fsyncs(lambda: se.write_wav(str(w_path), stereo, 24))
    check("tempo_engine: write_wav uses unique part file, fsyncs file and dir, no leftovers",
          w_path.is_file() and w_path.stat().st_size > 100 and wav_sync >= 2
          and not list(tp_dir.glob("*.part*")), (wav_sync,))

    w_path.write_bytes(b"OLD-WAV-GOOD")
    with patch.object(se, "_write_wav_stream", side_effect=OSError("disk full")):
        raised_wav = False
        try:
            se.write_wav(str(w_path), stereo, 24)
        except OSError:
            raised_wav = True
    check("tempo_engine: failed write_wav preserves existing WAV and cleans up part file",
          raised_wav and w_path.read_bytes() == b"OLD-WAV-GOOD"
          and not list(tp_dir.glob("*.part*")), (raised_wav, list(tp_dir.glob("*.part*"))))

    # se.encode uses part file keeping format ending, fsyncs, preserves old file on failure/empty
    if shutil.which("ffmpeg"):
        flac_path = tp_dir / "mix.flac"
        ok_enc, enc_sync = count_fsyncs(lambda: se.encode(stereo, str(flac_path), "flac"))
        check("tempo_engine: encode stages with format ending and fsyncs",
              ok_enc and flac_path.is_file() and flac_path.stat().st_size > 100 and enc_sync >= 2
              and not list(tp_dir.glob("*.part*")), (ok_enc, enc_sync))

        flac_path.write_bytes(b"OLD-FLAC-GOOD")
        with patch.object(se.subprocess, "run", return_value=subprocess.CompletedProcess([], 1, b"", b"err")):
            bad_enc = se.encode(stereo, str(flac_path), "flac")
        check("tempo_engine: failed encode returns False, preserves old file, no leftovers",
              bad_enc is False and flac_path.read_bytes() == b"OLD-FLAC-GOOD"
              and not list(tp_dir.glob("*.part*")), (bad_enc, list(tp_dir.glob("*.part*"))))

        # empty output despite rc=0 is rejected
        with patch.object(se.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b"", b"")):
            empty_enc = se.encode(stereo, str(flac_path), "flac")
        check("tempo_engine: empty ffmpeg output is rejected and preserves old file",
              empty_enc is False and flac_path.read_bytes() == b"OLD-FLAC-GOOD"
              and not list(tp_dir.glob("*.part*")), (empty_enc,))

    # tg.write_wav and tg.encode
    gw_path = tp_dir / "game.wav"
    _, gw_sync = count_fsyncs(lambda: tg.write_wav(str(gw_path), stereo, 24, se.SR))
    check("tempo_game: write_wav writes safely with fsync and no leftovers",
          gw_path.is_file() and gw_sync >= 2 and not list(tp_dir.glob("*.saving*")), (gw_sync,))

    if shutil.which("ffmpeg"):
        g_ogg = tp_dir / "game.ogg"
        ok_g, go_sync = count_fsyncs(lambda: tg.encode(stereo, str(g_ogg), "ogg", se.SR))
        check("tempo_game: encode stages with .ogg ending and fsyncs",
              ok_g and g_ogg.is_file() and g_ogg.stat().st_size > 100 and go_sync >= 2
              and not list(tp_dir.glob("*.part*")), (ok_g, go_sync))
        g_ogg.write_bytes(b"OLD-OGG-GOOD")
        with patch.object(tg.subprocess, "run", return_value=subprocess.CompletedProcess([], 1, b"", b"err")):
            bad_g = tg.encode(stereo, str(g_ogg), "ogg", se.SR)
        check("tempo_game: failed encode preserves old file and leaves no leftovers",
              bad_g is False and g_ogg.read_bytes() == b"OLD-OGG-GOOD"
              and not list(tp_dir.glob("*.part*")), (bad_g, list(tp_dir.glob("*.part*"))))

    # te.write_clip checks non-empty and fsyncs
    clip = te.Clip([(te.Chunk(stereo), 0, len(stereo))], 2)
    clip_out = tp_dir / "edited.wav"
    _, cl_sync = count_fsyncs(lambda: te.write_clip(str(clip_out), clip, "wav"))
    check("tempo_edit: write_clip verifies non-empty, fsyncs file and dir, no leftovers",
          clip_out.is_file() and clip_out.stat().st_size > 100 and cl_sync >= 2
          and not list(tp_dir.glob("*.saving*")), (cl_sync,))

    # Tempo.gameExport batch: failing on item 2 leaves item 1's previous good file untouched
    game_dir = tp_dir / "game_batch"
    game_dir.mkdir()
    tempo = ht.Tempo(demo=False)
    tempo.newProject("songwriter", "Quest")
    # give the song 2 sections so gameExport writes 2 files
    tempo._p["sections"] = [
        {"id": "s1", "name": "Intro", "start": 0.0, "length": 2.0},
        {"id": "s2", "name": "Loop", "start": 2.0, "length": 2.0},
    ]
    tr_id = tempo._p["tracks"][0]["id"]
    tempo._p["regions"] = [
        {"id": "r1", "track": tr_id, "start": 0.0, "length": 4.0, "kind": "midi", "name": "Part",
         "notes": [{"t": 0.0, "d": 1.0, "p": 60, "v": 100}, {"t": 2.0, "d": 1.0, "p": 64, "v": 100}]},
    ]
    f1 = game_dir / "intro.wav"
    f2 = game_dir / "loop.wav"
    f1.write_bytes(b"OLD-GAME-FILE-1")
    f2.write_bytes(b"OLD-GAME-FILE-2")

    calls = [0]
    real_tg_write = tg.write

    def fail_on_second(*args, **kwargs):
        calls[0] += 1
        if calls[0] == 2:
            return False
        return real_tg_write(*args, **kwargs)

    with patch.object(tg, "write", side_effect=fail_on_second):
        err_msg = tempo.gameExport({"what": "sections", "format": "wav24", "folder": str(game_dir), "tail": 0.0})
        end_t = time.monotonic() + 20.0
        while time.monotonic() < end_t and tempo.gameBusy:
            QCoreApplication.processEvents()
            time.sleep(0.02)
        QCoreApplication.processEvents()
    check("tempo: failed multi-file gameExport leaves all previous good files intact (never mixed) and no leftovers",
          err_msg == "" and calls[0] == 2
          and f1.read_bytes() == b"OLD-GAME-FILE-1" and f2.read_bytes() == b"OLD-GAME-FILE-2"
          and not list(game_dir.glob("*.part*")),
          (err_msg, calls[0], f1.read_bytes()[:20], f2.read_bytes()[:20], list(game_dir.glob("*.part*"))))

    # Tempo.export("midi") uses safe write with fsync
    midi_out, m_sync = count_fsyncs(lambda: tempo.export("midi"))
    check("tempo: export('midi') writes safely with fsync and no leftovers",
          bool(midi_out) and Path(midi_out).is_file() and m_sync >= 2
          and not list(Path(midi_out).parent.glob("*.saving*")), (midi_out, m_sync))
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print(f"{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
