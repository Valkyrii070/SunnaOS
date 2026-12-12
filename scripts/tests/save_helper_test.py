"""Canonical safe-save helper (apps/huginn_store.py) and repo-wide check that no ad-hoc temp+rename writers remain.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/save_helper_test.py .
"""
import ast
import json
import os
import re
import shutil
import stat
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")

sys.path.insert(0, str(ROOT / "apps"))
import huginn_store as store  # noqa: E402

ok = fail = 0


def check(what, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("FAIL", what, extra)


tmp_root = Path(tempfile.mkdtemp(prefix="save-helper-test-"))
try:
    # ======================================================================================== write_bytes / write_text / write_json
    bpath = tmp_root / "raw.bin"
    store.write_bytes(bpath, b"\x00\x01hello\xff")
    check("write_bytes writes exact bytes", bpath.read_bytes() == b"\x00\x01hello\xff")
    check("write_bytes defaults to mode 0o600", stat.S_IMODE(os.stat(bpath).st_mode) == 0o600, oct(os.stat(bpath).st_mode))

    store.write_bytes(bpath, bytearray(b"arr"), mode=0o644)
    check("write_bytes accepts bytearray and applies mode 0o644",
          bpath.read_bytes() == b"arr" and stat.S_IMODE(os.stat(bpath).st_mode) == 0o644)

    store.write_bytes(bpath, memoryview(b"view"), mode=0o640)
    check("write_bytes accepts memoryview and applies mode 0o640",
          bpath.read_bytes() == b"view" and stat.S_IMODE(os.stat(bpath).st_mode) == 0o640)

    # write_bytes refuses str clearly without touching disk
    str_target = tmp_root / "must_not_exist.bin"
    raised = None
    try:
        store.write_bytes(str_target, "plain string")
    except TypeError as err:
        raised = err
    check("write_bytes refuses str with TypeError", raised is not None and "write_text" in str(raised), raised)
    check("…and touches nothing on disk", not str_target.exists() and not list(tmp_root.glob(".*must_not_exist*")))

    # write_text
    tpath = tmp_root / "note.txt"
    store.write_text(tpath, "Tromsø — æøå\n")
    check("write_text writes UTF-8 and defaults to 0o600",
          tpath.read_text(encoding="utf-8") == "Tromsø — æøå\n" and stat.S_IMODE(os.stat(tpath).st_mode) == 0o600)

    store.write_text(tmp_root / "ascii.txt", "42", mode=0o644, encoding="ascii")
    check("write_text respects encoding and mode", (tmp_root / "ascii.txt").read_bytes() == b"42"
          and stat.S_IMODE(os.stat(tmp_root / "ascii.txt").st_mode) == 0o644)

    raised = None
    try:
        store.write_text(tmp_root / "no_bytes.txt", b"bytes")
    except TypeError as err:
        raised = err
    check("write_text refuses bytes with TypeError", raised is not None and "write_bytes" in str(raised), raised)
    check("…and touches nothing on disk", not (tmp_root / "no_bytes.txt").exists())

    # write_json
    jpath = tmp_root / "state.json"
    store.write_json(jpath, {"b": "Tromsø", "a": 1}, mode=0o600, indent=1, sort_keys=True, trailing_newline=True)
    raw_j = jpath.read_text(encoding="utf-8")
    check("write_json writes valid UTF-8 JSON with kwargs and trailing newline",
          json.loads(raw_j) == {"a": 1, "b": "Tromsø"} and raw_j.endswith("\n") and raw_j.index('"a"') < raw_j.index('"b"'), raw_j)
    check("write_json applies mode 0o600", stat.S_IMODE(os.stat(jpath).st_mode) == 0o600)

    # unserializable JSON leaves existing file intact and creates no temp file
    try:
        store.write_json(jpath, {"bad": object()})
        check("write_json raises TypeError on unserializable object", False)
    except TypeError:
        check("write_json raises TypeError on unserializable object and keeps old file",
              json.loads(jpath.read_text(encoding="utf-8")) == {"a": 1, "b": "Tromsø"}
              and not list(tmp_root.glob(".*.saving")))

    # ======================================================================================== parent creation & mode=None / preserve_mode
    nested = tmp_root / "deep" / "sub" / "dir" / "file.json"
    store.write_json(nested, {"ok": True}, mode=0o644)
    check("parent directories are created automatically", nested.is_file() and json.loads(nested.read_text()) == {"ok": True})

    um = store._umask()
    um_file = tmp_root / "umask.txt"
    with patch("os.umask", side_effect=AssertionError("must not call os.umask")):
        store.write_text(um_file, "hi", mode=None)
    check("mode=None applies process umask without calling os.umask",
          stat.S_IMODE(os.stat(um_file).st_mode) == (0o666 & ~um), oct(os.stat(um_file).st_mode))

    keep = tmp_root / "keep_mode.txt"
    keep.write_text("v1")
    os.chmod(keep, 0o640)
    store.write_text(keep, "v2", mode=0o600, preserve_mode=True)
    check("preserve_mode keeps existing 0o640 permissions",
          keep.read_text() == "v2" and stat.S_IMODE(os.stat(keep).st_mode) == 0o640, oct(os.stat(keep).st_mode))

    ro = tmp_root / "readonly.txt"
    ro.write_text("r1")
    os.chmod(ro, 0o400)
    store.write_text(ro, "r2", mode=None, preserve_mode=True)
    check("preserve_mode works on a 0o400 file and keeps 0o400",
          ro.read_text() == "r2" and stat.S_IMODE(os.stat(ro).st_mode) == 0o400, oct(os.stat(ro).st_mode))
    os.chmod(ro, 0o600)

    # ======================================================================================== mid-write failures & fsync
    guarded = tmp_root / "guarded.txt"
    store.write_text(guarded, "original", mode=0o600)

    for label, target_fn, exc in (
        ("os.replace", "os.replace", OSError(28, "No space left on device")),
        ("os.fsync", "os.fsync", OSError(5, "Input/output error")),
        ("os.fchmod", "os.fchmod", OSError(1, "Operation not permitted")),
    ):
        with patch(target_fn, side_effect=exc):
            try:
                store.write_text(guarded, "corrupted")
                failed_as_expected = False
            except OSError:
                failed_as_expected = True
        leftovers = [p.name for p in tmp_root.glob(".*.saving")]
        check(f"when {label} fails: raises, old file stays intact, temp file removed",
              failed_as_expected and guarded.read_text() == "original" and not leftovers, (failed_as_expected, leftovers))

    # verify fsync is called on both file and parent directory
    fsync_fds = []
    real_fsync = os.fsync
    with patch("os.fsync", side_effect=lambda fd: (fsync_fds.append(fd), real_fsync(fd))[1]):
        store.write_text(guarded, "synced")
    check("fsync is called on both the file and its parent directory", len(fsync_fds) == 2 and guarded.read_text() == "synced", fsync_fds)

    # ======================================================================================== symlinks
    real_target = tmp_root / "target.txt"
    real_target.write_text("untouched")
    os.chmod(real_target, 0o640)
    dest_link = tmp_root / "dest_link.txt"
    os.symlink(real_target, dest_link)

    store.write_text(dest_link, "replaced", mode=0o600)
    check("default follow_symlink=False replaces symlink at destination without following it",
          not dest_link.is_symlink() and dest_link.read_text() == "replaced" and real_target.read_text() == "untouched",
          (dest_link.is_symlink(), real_target.read_text()))

    dest_link2 = tmp_root / "dest_link2.txt"
    os.symlink(real_target, dest_link2)
    store.write_text(dest_link2, "through-link", mode=None, preserve_mode=True, follow_symlink=True)
    check("follow_symlink=True writes through symlink, keeps link, preserves target mode",
          dest_link2.is_symlink() and real_target.read_text() == "through-link"
          and stat.S_IMODE(os.stat(real_target).st_mode) == 0o640,
          (dest_link2.is_symlink(), real_target.read_text(), oct(os.stat(real_target).st_mode)))

    # ======================================================================================== shell importability
    sys.path.insert(0, str(ROOT / "shell"))
    import huginn_system as hsys  # noqa: E402
    mod = hsys.apps_module("huginn_store")
    check("shell/huginn_system.apps_module loads huginn_store",
          mod is not None and all(hasattr(mod, fn) for fn in ("write_bytes", "write_text", "write_json")),
          getattr(mod, "__file__", None))

    # Simulate running from installed /usr/share/huginn-shell with apps/ not yet on sys.path
    import subprocess as _sp
    probe = (
        "import sys; from pathlib import Path; "
        f"sys.path = [p for p in sys.path if 'apps' not in p]; sys.path.insert(0, {str(ROOT / 'shell')!r}); "
        "import huginn_shell, huginn_system; "
        "m1 = huginn_shell._store(); m2 = huginn_system.apps_module('huginn_store'); "
        "assert m1 is m2 and hasattr(m1, 'write_bytes'); "
        "assert sys.path[0].endswith('shell'), sys.path[:2]"
    )
    pr = _sp.run([sys.executable, "-I", "-c", probe], capture_output=True, text=True)
    check("shell imports huginn_store cleanly with sys.path.append (without shadowing shell/)", pr.returncode == 0, pr.stderr)

    # ======================================================================================== repo-wide check: no duplicate safe-save writers
    # Explicit allow-list of os.replace / Path.replace sites in apps/ and shell/ that are NOT in-memory
    # bytes/text/JSON writes (streaming downloads, external tools/ffmpeg/zipfile/Qt/PIL/GLib/numpy/wave writers,
    # shutil.copyfile, privilege-dropped streaming copy, or non-write file moves/renames/quarantine/rotation).
    ALLOWED_REPLACE = {
        # Canonical helper + its damaged-file quarantine
        ("apps/huginn_store.py", "write_bytes"): "canonical safe-save helper",
        ("apps/huginn_store.py", "read_json"): "quarantines unreadable JSON aside (move, not write)",
        # Streaming network / IPC downloads to .part
        ("apps/huginn_ai.py", "download_local"): "streaming multi-GB GGUF model download with resume and SHA-256",
        ("apps/huginn_dictate.py", "download"): "streaming Whisper model download",
        ("apps/huginn_extra.py", "Podcasts.keep"): "streaming podcast audio download",
        ("apps/huginn_gamemode.py", "install_decky"): "streaming PluginLoader binary download",
        ("apps/huginn_phoned.py", "Core.fetch"): "streaming TLS file transfer from phone",
        ("apps/huginn_ship.py", "get_butler"): "streaming butler download and unpack",
        ("apps/huginn_ship.py", "get_steamcmd"): "streaming steamcmd download and unpack",
        ("apps/huginn_updates.py", "install_huginn"): "streaming browser tarball download",
        # Streaming / external-tool / binary-format / copyfile writers
        ("apps/huginn_animate_export.py", "video"): "ffmpeg video export",
        ("apps/huginn_animate_export.py", "svg"): "frame-by-frame streaming SVG export",
        ("apps/huginn_app_files.py", "Files.compress"): "streaming zipfile/tarfile archive creation",
        ("apps/huginn_app_files.py", "Files._transfer"): "chunked file copy with progress + file move",
        ("apps/huginn_bugcapture.py", "zip_folder"): "streaming zipfile creation",
        ("apps/huginn_clips.py", "Clips.makeProxies"): "ffmpeg proxy transcode",
        ("apps/huginn_clips.py", "Clips.stabilise"): "ffmpeg vidstab render",
        ("apps/huginn_clips.py", "Clips._make_video"): "MLT/ffmpeg video export",
        ("apps/huginn_clips.py", "Clips._put_chapters"): "ffmpeg chapter mux",
        ("apps/huginn_clips.py", "Clips._make_smooth"): "ffmpeg optical-flow render",
        ("apps/huginn_debug.py", "get_netcoredbg"): "unpacked tarball binary placement",
        ("apps/huginn_docx.py", "document_to_docx"): "streaming ZipFile .docx writer",
        ("apps/huginn_easel.py", "Document.save_easel"): "streaming ZipFile .easel writer",
        ("apps/huginn_easel.py", "Document.save_ora"): "streaming ZipFile .ora writer",
        ("apps/huginn_easel.py", "Document.export"): "Qt/PIL image export",
        ("apps/huginn_easel.py", "Document.export_svg"): "QSvgGenerator vector export",
        ("apps/huginn_easel.py", "Document.export_pdf"): "QPdfWriter vector export",
        ("apps/huginn_frametimes.py", "RunWriter.finish"): "streaming CSV frame-time recorder",
        ("apps/huginn_iamf.py", "render"): "ffmpeg/iamf audio renderer",
        ("apps/huginn_iamf.py", "make"): "iamf_encoder output",
        ("apps/huginn_iconwrap.py", "run"): "QImage.save wrapped icon PNG",
        ("apps/huginn_lhdc.py", "place"): "shutil.copyfile of compiled .so plugin",
        ("apps/huginn_looks.py", "save_live"): "shutil.copyfile of wallpaper image/video",
        ("apps/huginn_looks.py", "set_app_icon"): "QImage.save custom app icon PNG",
        ("apps/huginn_osupdate.py", "_put"): "shutil.copyfile branch for installing system files from kit",
        ("apps/huginn_photoedit.py", "save_edit"): "PIL Image.save photo export",
        ("apps/huginn_photoedit.py", "revert"): "shutil.copy2 revert from original",
        ("apps/huginn_pptx.py", "write"): "streaming ZipFile .pptx writer",
        ("apps/huginn_recent.py", "note"): "GLib.BookmarkFile.to_file writer",
        ("apps/huginn_signind.py", "copy_as"): "forked privilege-dropped streaming file copy with chown",
        ("apps/huginn_tempo_edit.py", "write_clip"): "soundfile/ffmpeg audio export",
        ("apps/huginn_tempo_engine.py", "_gm_samples"): "numpy savez_compressed cache writer",
        ("apps/huginn_tempo_engine.py", "write_wav"): "streaming wave.open audio writer",
        ("apps/huginn_xlsx.py", "write"): "streaming ZipFile .xlsx writer",
        ("shell/huginn_greeter.py", "keep_last_pictures"): "QImage.save screen handover PNG",
        # Non-write file moves / swaps / rotations / quarantine
        ("apps/huginn_clips.py", "Clips._migrate"): "moves legacy project.json to .moved",
        ("apps/huginn_extensions.py", "install"): "swaps installed extension directory",
        ("apps/huginn_mail.py", "Mail.flushOutbox"): "renames .eml to .held on uncertain send",
        ("apps/huginn_mail.py", "Mail.sendAnyway"): "renames .held back to .eml",
        ("apps/huginn_messages.py", "Messages._connect"): "quarantines unsafe store directory",
        ("apps/huginn_more.py", "Vault._bring_old_across"): "moves legacy vault to .vault.moved",
        ("apps/huginn_more.py", "Vault.useSpare"): "moves damaged vault aside",
        ("apps/huginn_signind.py", "session_log"): "rotates session log to .1",
        ("apps/huginn_tempo.py", "Tempo.rename"): "renames project folder",
    }

    found_replace = set()
    removed_defs = []
    FORBIDDEN_DEF = re.compile(r"^\s*def\s+(write_whole|write_atomic|_save_json|private_write|write_private|_put_text|_whole|save_atomically)\b")
    ALLOWED_ALIASES = {("apps/huginn_clips.py", "write_atomic")}

    for sub in ("apps", "shell"):
        for py_file in sorted((ROOT / sub).glob("*.py")):
            rel = py_file.relative_to(ROOT).as_posix()
            text = py_file.read_text(encoding="utf-8")
            for ln_no, line in enumerate(text.splitlines(), 1):
                m = FORBIDDEN_DEF.match(line)
                if m and (rel, m.group(1)) not in ALLOWED_ALIASES:
                    removed_defs.append(f"{rel}:{ln_no} ({m.group(1)})")
            tree = ast.parse(text, filename=rel)

            def scan_fn(node, qual):
                for subnode in ast.walk(node):
                    if isinstance(subnode, ast.Call) and isinstance(subnode.func, ast.Attribute) and subnode.func.attr == "replace":
                        if isinstance(subnode.func.value, ast.Name) and subnode.func.value.id == "os":
                            found_replace.add((rel, qual))
                        elif len(subnode.args) == 1 and not subnode.keywords:
                            found_replace.add((rel, qual))

            for node in ast.iter_child_nodes(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    scan_fn(node, node.name)
                elif isinstance(node, ast.ClassDef):
                    for item in node.body:
                        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            scan_fn(item, f"{node.name}.{item.name}")

    unexpected = sorted(found_replace - set(ALLOWED_REPLACE))
    stale = sorted(set(ALLOWED_REPLACE) - found_replace)
    check("no removed safe-save helper definitions remain in apps/ or shell/", not removed_defs, removed_defs)
    check("no unallowlisted temp+rename writers remain in apps/ or shell/", not unexpected, unexpected)
    check("allow-list has no stale entries", not stale, stale)
finally:
    shutil.rmtree(tmp_root, ignore_errors=True)

print(f"{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
