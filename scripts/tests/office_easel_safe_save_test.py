"""Word, Excel, PowerPoint and Easel safe streaming saves and exports (item 75 / F23).

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/office_easel_safe_save_test.py .
"""
import errno
import os
import shutil
import stat
import sys
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import patch

if hasattr(os, "geteuid") and os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
home = Path(tempfile.mkdtemp(prefix="office-easel-safe-"))
os.environ.update(
    HOME=str(home),
    QT_QPA_PLATFORM="offscreen",
    XDG_DATA_HOME=str(home / ".local/share"),
    XDG_CONFIG_HOME=str(home / ".config"),
    XDG_CACHE_HOME=str(home / ".cache"),
    XDG_STATE_HOME=str(home / ".local/state"),
)
work = home / "work"
work.mkdir(parents=True)

sys.path[:0] = [str(ROOT / "apps"), str(ROOT / "shell")]

from PySide6.QtGui import QColor, QGuiApplication, QPainter, QTextDocument  # noqa: E402

app = QGuiApplication([])

import huginn_docx as hd  # noqa: E402
import huginn_easel as ez  # noqa: E402
import huginn_pptx as hp  # noqa: E402
import huginn_sheet_engine as se  # noqa: E402
import huginn_sheets as hs  # noqa: E402
import huginn_slides_model as sm  # noqa: E402
import huginn_store as store  # noqa: E402
import huginn_xlsx as hx  # noqa: E402

ok = fail = 0


def check(what, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("FAIL", what, extra)


SETUP = {"paper": "a4", "landscape": False, "margins": [25.4, 25.4, 25.4, 25.4],
         "header": "", "footer": "", "numbers": "none", "firstPage": True}


def make_easel_doc(colour="#3366CC"):
    doc = ez.Document(64, 48, "#FFFFFF")
    p = QPainter(doc.layers[0]["image"])
    p.fillRect(8, 8, 48, 32, QColor(colour))
    p.end()
    return doc


def make_docx_doc(text="Safe document words."):
    d = QTextDocument()
    d.setPlainText(text)
    return d


def make_book(val="42"):
    b = se.Book()
    sh = hs.blank_sheet("Sheet 1")
    sh["raw"][(0, 0)] = "Answer"
    sh["raw"][(0, 1)] = val
    b.sheets = [sh]
    return b


def make_deck(title="Safe deck"):
    return sm.upgrade({"slides": [{"layout": "title", "title": title}]})


def saving_leftovers(folder: Path) -> list:
    return [x.name for x in folder.iterdir() if ".saving" in x.name or x.name.endswith(".part")]


try:
    um = store._umask()
    expected_umask_mode = 0o666 & ~um

    writers = [
        ("docx", "doc.docx", lambda p, v: hd.document_to_docx(make_docx_doc(f"v{v}"), SETUP, p, f"Doc {v}"),
         lambda p: "v1" in hd.docx_to_html(p)[0]),
        ("xlsx", "book.xlsx", lambda p, v: hx.write(make_book(str(v)), p, None),
         lambda p: hx.read(p)[0][0]["raw"].get((0, 1)) == "1"),
        ("pptx", "deck.pptx", lambda p, v: hp.write(make_deck(f"Deck {v}"), p, f"Deck {v}"),
         lambda p: "Deck 1" in str(hp.read(p)[0])),
        ("easel", "art.easel", lambda p, v: make_easel_doc("#224488" if v == 1 else "#882244").save_easel(str(p)),
         lambda p: ez.Document.load_easel(str(p)).w == 64),
        ("ora", "art.ora", lambda p, v: make_easel_doc("#224488" if v == 1 else "#882244").save_ora(str(p)),
         lambda p: ez.Document.load_ora(str(p)).w == 64),
        ("png", "art.png", lambda p, v: make_easel_doc("#224488" if v == 1 else "#882244").export(str(p), 92),
         lambda p: ez.open_any(str(p)).w == 64),
        ("svg", "art.svg", lambda p, v: make_easel_doc("#224488" if v == 1 else "#882244").export_svg(str(p)),
         lambda p: b"<svg" in Path(p).read_bytes()),
        ("pdf", "art.pdf", lambda p, v: make_easel_doc("#224488" if v == 1 else "#882244").export_pdf(str(p)),
         lambda p: Path(p).read_bytes().startswith(b"%PDF-")),
        ("psd", "art.psd", lambda p, v: ez.write_psd(make_easel_doc("#224488" if v == 1 else "#882244"), str(p)),
         lambda p: ez.read_psd(str(p)).w == 64),
    ]

    real_fsync = os.fsync

    for label, fname, save_fn, verify_v1 in writers:
        sub = work / label
        sub.mkdir()
        target = sub / fname

        # Plant symlinks at old predictable temp names to prove they are never followed or overwritten
        bait = sub / "bait.txt"
        bait.write_bytes(b"UNTOUCHED-BAIT")
        for old_tmp in (sub / f"{fname}.part", sub / f"{fname}.saving", sub / f".{fname}.saving{target.suffix}"):
            os.symlink(bait, old_tmp)

        # 1. Fresh save: fsync on file + parent dir, umask permissions, readable, bait untouched, no temp leftovers
        fsync_fds = []
        with patch("os.fsync", side_effect=lambda fd: (fsync_fds.append(fd), real_fsync(fd))[1]):
            save_fn(target, 1)
        check(f"{label}: fresh save fsyncs file and folder, uses umask mode, passes read-back",
              target.is_file() and len(fsync_fds) == 2
              and stat.S_IMODE(os.stat(target).st_mode) == expected_umask_mode
              and verify_v1(target) and bait.read_bytes() == b"UNTOUCHED-BAIT",
              (len(fsync_fds), oct(os.stat(target).st_mode)))

        # Remove our planted bait symlinks before leftover check
        for old_tmp in (sub / f"{fname}.part", sub / f"{fname}.saving", sub / f".{fname}.saving{target.suffix}"):
            old_tmp.unlink()
        check(f"{label}: no temp files left behind after fresh save", not saving_leftovers(sub), saving_leftovers(sub))

        # 2. Existing file permissions preserved (0640 stays 0640)
        os.chmod(target, 0o640)
        save_fn(target, 1)
        good_bytes = target.read_bytes()
        check(f"{label}: existing 0640 permissions preserved on overwrite",
              stat.S_IMODE(os.stat(target).st_mode) == 0o640, oct(os.stat(target).st_mode))

        # 3. Stop save at every step: full disk (fchmod/ENOSPC), flush (fsync), replace (os.replace)
        for step_name, target_fn, exc in (
            ("full disk", "os.fchmod", OSError(errno.ENOSPC, "No space left on device")),
            ("flush", "os.fsync", OSError(errno.EIO, "Input/output error")),
            ("replace", "os.replace", OSError(errno.ENOSPC, "No space left on device")),
        ):
            with patch(target_fn, side_effect=exc):
                try:
                    save_fn(target, 2)
                    failed_as_expected = False
                except OSError:
                    failed_as_expected = True
            check(f"{label}: when {step_name} fails, good copy stays intact and temp files are cleaned up",
                  failed_as_expected and target.read_bytes() == good_bytes and not saving_leftovers(sub),
                  (failed_as_expected, saving_leftovers(sub)))

        # 4. Symlink at destination behaves as before (replaced, symlink target untouched)
        sym_real = sub / f"real_{fname}"
        sym_real.write_bytes(b"SYMLINK-TARGET-UNTOUCHED")
        sym_link = sub / f"link_{fname}"
        os.symlink(sym_real, sym_link)
        save_fn(sym_link, 1)
        check(f"{label}: symlink at destination is replaced without modifying symlink target",
              not sym_link.is_symlink() and sym_real.read_bytes() == b"SYMLINK-TARGET-UNTOUCHED"
              and verify_v1(sym_link))

    # 5. Verify Easel save_easel streams straight to a disk temp file (never buffers via write_bytes or BytesIO)
    stream_dir = work / "stream_check"
    stream_dir.mkdir()
    stream_target = stream_dir / "big.easel"
    zip_args = []
    real_zip = zipfile.ZipFile
    def _spy_zip(file, *a, **kw):
        zip_args.append(file)
        return real_zip(file, *a, **kw)
    with patch.object(store, "write_bytes", side_effect=AssertionError("save_easel must stream, not buffer in write_bytes")):
        with patch("zipfile.ZipFile", side_effect=_spy_zip):
            make_easel_doc().save_easel(str(stream_target))
    check("save_easel streams directly to a unique temp Path on disk without buffering whole archive in memory",
          len(zip_args) == 1 and isinstance(zip_args[0], (str, os.PathLike))
          and Path(zip_args[0]).parent == stream_dir and Path(zip_args[0]) != stream_target
          and ez.Document.load_easel(str(stream_target)).w == 64,
          zip_args)

    # 6. Easel export with ICC colour profile (Pillow save_with_profile branch) also uses staged_write and cleans up
    icc_dir = work / "icc_check"
    icc_dir.mkdir()
    icc_target = icc_dir / "profiled.png"
    from PySide6.QtGui import QColorSpace
    cs = QColorSpace(QColorSpace.NamedColorSpace.DisplayP3)
    icc_bytes = bytes(cs.iccProfile())
    doc_icc = make_easel_doc("#CC4422")
    doc_icc.icc = icc_bytes
    fsync_icc = []
    with patch("os.fsync", side_effect=lambda fd: (fsync_icc.append(fd), real_fsync(fd))[1]):
        doc_icc.export(str(icc_target), 92)
    icc_good = icc_target.read_bytes()
    check("Easel ICC export fsyncs file and folder and leaves no leftovers",
          icc_target.is_file() and len(fsync_icc) == 2 and not saving_leftovers(icc_dir))
    with patch("os.replace", side_effect=OSError(errno.ENOSPC, "No space left on device")):
        try:
            doc_icc.export(str(icc_target), 92)
            check("Easel ICC export raises on replace failure", False)
        except OSError:
            check("Easel ICC export keeps previous file intact and cleans up temp on failure",
                  icc_target.read_bytes() == icc_good and not saving_leftovers(icc_dir))
finally:
    shutil.rmtree(home, ignore_errors=True)

print(f"{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
