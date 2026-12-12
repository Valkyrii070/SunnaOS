"""Office: verified atomic '(original)' safety copy for .docx, .xlsx and .pptx (item 74 / F22).

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/office_safety_copy_test.py .
"""
import errno
import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

if hasattr(os, "geteuid") and os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
home = Path(tempfile.mkdtemp(prefix="office-safety-copy-"))
os.environ.update(
    HOME=str(home),
    QT_QPA_PLATFORM="offscreen",
    XDG_DATA_HOME=str(home / ".local/share"),
    XDG_CONFIG_HOME=str(home / ".config"),
    XDG_CACHE_HOME=str(home / ".cache"),
    XDG_STATE_HOME=str(home / ".local/state"),
)
docs = home / "Documents"
docs.mkdir(parents=True)

sys.path[:0] = [str(ROOT / "apps"), str(ROOT / "shell")]

from PySide6.QtGui import QGuiApplication, QTextCursor, QTextDocument  # noqa: E402

app = QGuiApplication([])

import huginn_docx as hd  # noqa: E402
import huginn_pptx as hp  # noqa: E402
import huginn_sheet_engine as se  # noqa: E402
import huginn_sheets as hs  # noqa: E402
import huginn_slides as hsl  # noqa: E402
import huginn_slides_model as sm  # noqa: E402
import huginn_store as store  # noqa: E402
import huginn_writer as hw  # noqa: E402
import huginn_xlsx as hx  # noqa: E402

ok = fail = 0


def check(what, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("FAIL", what, extra)


class Quick:
    def __init__(self):
        self.d = QTextDocument()

    def textDocument(self):
        return self.d


SETUP = {"paper": "a4", "landscape": False, "margins": [25.4, 25.4, 25.4, 25.4],
         "header": "", "footer": "", "numbers": "none", "firstPage": True}


def make_docx(name: str, text: str = "Original words.") -> tuple:
    p = docs / name
    d = QTextDocument()
    d.setPlainText(text)
    hd.document_to_docx(d, SETUP, p, p.stem)
    return p, p.read_bytes()


def make_xlsx(name: str) -> tuple:
    p = docs / name
    b = se.Book()
    sh = hs.blank_sheet("Sheet 1")
    sh["raw"][(0, 0)] = "Revenue"
    sh["raw"][(1, 0)] = "100"
    b.sheets = [sh]
    hx.write(b, p, None)
    return p, p.read_bytes()


def make_pptx(name: str) -> tuple:
    p = docs / name
    deck = sm.upgrade({"slides": [{"layout": "title", "title": "Original deck"}]})
    hp.write(deck, p, p.stem)
    return p, p.read_bytes()


def saving_leftovers(folder: Path) -> list:
    return [x.name for x in folder.iterdir() if x.name.startswith(".") and ".saving" in x.name]


try:
    # 1. Stop safety copy at every step (copy/ENOSPC, flush, check, place) for Writer, Sheets and Slides
    for step_name, mod, attr, exc in (
        ("full disk during copy", store, "copy_file", OSError(errno.ENOSPC, "No space left on device")),
        ("flush (fsync)", os, "fsync", OSError(errno.EIO, "Input/output error")),
        ("verify check", store, "_verify_copy", OSError(errno.EIO, "copied file failed integrity check")),
        ("place (os.link)", os, "link", OSError(errno.ENOSPC, "No space left on device")),
    ):
        p, orig = make_docx(f"Fail_{step_name.split()[0]}.docx")
        safety = docs / f"{p.stem} (original).docx"
        w = hw.Writer()
        w.attach(Quick())
        said = []
        w.failed.connect(said.append)
        w.open(str(p))
        c = QTextCursor(w._doc)
        c.movePosition(QTextCursor.End)
        c.insertText(" Edited.")
        with patch.object(mod, attr, side_effect=exc):
            res = w.save()
        check(f"Writer safety copy stopped at {step_name}: save refused, original untouched, person told, no leftovers",
              not res and p.read_bytes() == orig and not safety.exists()
              and not saving_leftovers(docs) and any("safety copy" in m and "hasn't been changed" in m for m in said),
              (res, safety.exists(), saving_leftovers(docs), said))

    # Sheets failure at verification check
    px, orig_x = make_xlsx("SheetFail.xlsx")
    safety_x = docs / "SheetFail (original).xlsx"
    s = hs.Sheets()
    said_x = []
    s.failed.connect(said_x.append)
    s.open(str(px))
    s.put(1, 0, "999")
    with patch.object(store, "_verify_copy", side_effect=OSError(errno.EIO, "integrity mismatch")):
        res_x = s.save()
    check("Sheets safety copy verify failure leaves .xlsx untouched, tells person, cleans up",
          not res_x and px.read_bytes() == orig_x and not safety_x.exists()
          and not saving_leftovers(docs) and any("safety copy" in m for m in said_x),
          (res_x, said_x))

    # Slides failure at flush
    pp, orig_p = make_pptx("DeckFail.pptx")
    safety_p = docs / "DeckFail (original).pptx"
    sl = hsl.Slides()
    said_p = []
    sl.failed.connect(said_p.append)
    sl.open(str(pp))
    sl.setText(sl._deck["slides"][0]["items"][0]["id"], "Changed title")
    with patch("os.fsync", side_effect=OSError(errno.EIO, "flush error")):
        res_p = sl.save()
    check("Slides safety copy flush failure leaves .pptx untouched, tells person, cleans up",
          not res_p and pp.read_bytes() == orig_p and not safety_p.exists()
          and not saving_leftovers(docs) and any("safety copy" in m for m in said_p),
          (res_p, said_p))

    # 2. Existing "(original)" file is NEVER replaced or deleted
    pe, orig_e = make_docx("PreExisting.docx", "Version 2.")
    safety_e = docs / "PreExisting (original).docx"
    earlier_backup = b"FIRST-EVER-ORIGINAL-BYTES"
    safety_e.write_bytes(earlier_backup)
    we = hw.Writer()
    we.attach(Quick())
    we.open(str(pe))
    c = QTextCursor(we._doc)
    c.movePosition(QTextCursor.End)
    c.insertText(" Version 3.")
    check("existing (original) file is never replaced or deleted on save",
          we.save() and safety_e.read_bytes() == earlier_backup and not saving_leftovers(docs))

    # 3. Concurrent creator winning right before os.link (and on drive without hard links)
    pr, orig_r = make_docx("Raced.docx", "Before race.")
    safety_r = docs / "Raced (original).docx"
    raced_bytes = b"CONCURRENT-SAFETY-COPY"
    def _race_on_link(_a, b):
        Path(b).write_bytes(raced_bytes)
        raise FileExistsError(errno.EEXIST, "File exists", b)
    wr = hw.Writer()
    wr.attach(Quick())
    wr.open(str(pr))
    c = QTextCursor(wr._doc)
    c.movePosition(QTextCursor.End)
    c.insertText(" After race.")
    with patch("os.link", side_effect=_race_on_link):
        ok_r = wr.save()
    check("concurrently created (original) is kept intact and never overwritten",
          ok_r and safety_r.read_bytes() == raced_bytes and not saving_leftovers(docs))

    # 4. Drive without hard links (os.link raises EPERM): creates (original) safely and passes verification
    pn, orig_n = make_docx("NoHardLink.docx", "FAT32 drive file.")
    safety_n = docs / "NoHardLink (original).docx"
    wn = hw.Writer()
    wn.attach(Quick())
    wn.open(str(pn))
    c = QTextCursor(wn._doc)
    c.movePosition(QTextCursor.End)
    c.insertText(" Edited on FAT32.")
    with patch("os.link", side_effect=OSError(errno.EPERM, "Operation not permitted")):
        ok_n = wn.save()
    check("safety copy succeeds on drive without hard links via exclusive create",
          ok_n and safety_n.is_file() and safety_n.read_bytes() == orig_n and not saving_leftovers(docs))

    # 5. Broken symlink at safety path: refuses save and never overwrites original or deletes symlink
    pb, orig_b = make_docx("BrokenLink.docx", "Protected.")
    safety_b = docs / "BrokenLink (original).docx"
    os.symlink(docs / "does_not_exist.docx", safety_b)
    wb = hw.Writer()
    wb.attach(Quick())
    said_b = []
    wb.failed.connect(said_b.append)
    wb.open(str(pb))
    c = QTextCursor(wb._doc)
    c.movePosition(QTextCursor.End)
    c.insertText(" Nope.")
    res_b = wb.save()
    check("broken symlink at safety path blocks save, keeps original and symlink intact",
          not res_b and pb.read_bytes() == orig_b and safety_b.is_symlink()
          and any("safety copy" in m for m in said_b) and not saving_leftovers(docs),
          (res_b, safety_b.is_symlink(), said_b))
finally:
    shutil.rmtree(home, ignore_errors=True)

print(f"{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
