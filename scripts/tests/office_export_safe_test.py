"""Office exports never overwrite or destroy the last good copy (backlog 110 / audit F49, Office part).

Covers Writer (PDF, ODT, MD, TXT, HTML), Sheets (CSV, PDF) and Slides (PDF, PNG, ODP).

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/office_export_safe_test.py .
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")

tmp = Path(tempfile.mkdtemp(prefix="f49-office-"))
home = tmp / "home"
(home / "Documents").mkdir(parents=True)
(home / "c").mkdir(parents=True)
(home / "d").mkdir(parents=True)
os.environ.update(
    HOME=str(home),
    XDG_CONFIG_HOME=str(home / "c"),
    XDG_DATA_HOME=str(home / "d"),
    XDG_RUNTIME_DIR=str(home),
    QT_QPA_PLATFORM="offscreen",
)
sys.path[:0] = [str(ROOT / "apps")]

from PySide6.QtGui import QGuiApplication, QImage, QTextDocument  # noqa: E402

app = QGuiApplication([])


class _QuickDoc:
    def __init__(self):
        self.d = QTextDocument()

    def textDocument(self):
        return self.d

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
    import huginn_sheets as hs
    import huginn_slides as hsl
    import huginn_slides_model as sm
    import huginn_writer as hw

    # ====================================================================================== 1. Writer
    w = hw.Writer(demo=False)
    w.attach(_QuickDoc())
    w_dir = tmp / "writer"
    w_dir.mkdir()
    doc_path = w_dir / "Essay.html"
    doc_path.write_text('<!doctype html><meta name="huginn-writer"><p>Hello Sunna OS</p>', encoding="utf-8")
    w.open(str(doc_path))

    # write_pdf fsyncs and leaves no leftovers
    pdf_out = w_dir / "Essay.pdf"
    pages, n_sync = count_fsyncs(lambda: w.write_pdf(pdf_out))
    check("writer: write_pdf writes non-empty PDF, fsyncs file and folder, leaves no leftovers",
          pages >= 1 and pdf_out.is_file() and pdf_out.stat().st_size > 100 and n_sync >= 2
          and not list(w_dir.glob("*.saving*")),
          (pages, n_sync, list(w_dir.glob("*.saving*"))))

    # mid-export failure in write_pdf leaves previous good PDF intact and no leftovers
    pdf_out.write_bytes(b"%PDF-GOOD-PREVIOUS-COPY")
    with patch.object(hw.Writer, "numberFor", side_effect=OSError("disk full mid-page")):
        raised = False
        try:
            w.write_pdf(pdf_out)
        except OSError:
            raised = True
    check("writer: failed write_pdf leaves existing PDF intact and cleans up part file",
          raised and pdf_out.read_bytes() == b"%PDF-GOOD-PREVIOUS-COPY"
          and not list(w_dir.glob("*.saving*")),
          (raised, pdf_out.read_bytes()[:40], list(w_dir.glob("*.saving*"))))

    # ODT, MD, TXT, HTML exports all fsync through huginn_store
    for kind in ("odt", "md", "txt", "html"):
        exported, ns = count_fsyncs(lambda k=kind: w.export(k))
        ep = Path(exported) if exported else None
        check(f"writer: export({kind}) stages with fsync and leaves no leftovers",
              ep is not None and ep.is_file() and ep.stat().st_size > 0 and ns >= 2
              and not list(w_dir.glob("*.saving*")),
              (exported, ns))

    # failed ODT export preserves existing target file (if target existed) and cleans up
    odt_target = w_dir / "Keep.odt"
    odt_target.write_bytes(b"GOOD-ODT-BYTES")
    with patch.object(hw, "fresh_path", return_value=odt_target), \
         patch.object(hw.QTextDocumentWriter, "write", return_value=False):
        res_odt = w.export("odt")
    check("writer: failed ODT export preserves existing file and leaves no leftovers",
          res_odt == "" and odt_target.read_bytes() == b"GOOD-ODT-BYTES"
          and not list(w_dir.glob("*.saving*")),
          (res_odt, odt_target.read_bytes(), list(w_dir.glob("*.saving*"))))

    # ====================================================================================== 2. Sheets
    s = hs.Sheets(demo=False)
    s_dir = tmp / "sheets"
    s_dir.mkdir()
    sh = hs.blank_sheet("Budget")
    sh["raw"][(0, 0)], sh["raw"][(0, 1)] = "Item", "Cost"
    sh["raw"][(1, 0)], sh["raw"][(1, 1)] = "Cabin", "6300"
    sh_path = s_dir / "Budget.hsheet"
    sh_path.write_text(hs.write_hsheet([sh], 0), encoding="utf-8")
    s.open(str(sh_path))

    # sheet_pdf fsyncs and leaves no leftovers
    spdf = s_dir / "Budget.pdf"
    _, s_sync = count_fsyncs(lambda: hs.sheet_pdf(s, spdf))
    check("sheets: sheet_pdf writes non-empty PDF, fsyncs file and folder, leaves no leftovers",
          spdf.is_file() and spdf.stat().st_size > 100 and s_sync >= 2
          and not list(s_dir.glob("*.saving*")),
          (s_sync, list(s_dir.glob("*.saving*"))))

    # mid-export failure in sheet_pdf leaves existing PDF intact and cleans up
    spdf.write_bytes(b"%PDF-SHEETS-PREVIOUS")
    with patch.object(s, "cell", side_effect=OSError("disk full mid-sheet")):
        raised_s = False
        try:
            hs.sheet_pdf(s, spdf)
        except OSError:
            raised_s = True
    check("sheets: failed sheet_pdf leaves existing PDF intact and cleans up part file",
          raised_s and spdf.read_bytes() == b"%PDF-SHEETS-PREVIOUS"
          and not list(s_dir.glob("*.saving*")),
          (raised_s, spdf.read_bytes()[:40], list(s_dir.glob("*.saving*"))))

    # CSV export stages and fsyncs through huginn_store
    csv_out, c_sync = count_fsyncs(lambda: s.export("csv"))
    check("sheets: export('csv') stages with fsync and leaves no leftovers",
          bool(csv_out) and Path(csv_out).is_file() and "6300" in Path(csv_out).read_text()
          and c_sync >= 2 and not list(s_dir.glob("*.saving*")),
          (csv_out, c_sync))

    # ====================================================================================== 3. Slides
    sl_dir = tmp / "slides"
    sl_dir.mkdir()
    deck = sm.upgrade({"slides": [{"layout": "title"}]})

    # sm.write_pdf fsyncs and leaves no leftovers
    sl_pdf = sl_dir / "Deck.pdf"
    _, sl_sync = count_fsyncs(lambda: sm.write_pdf(deck, str(sl_pdf), "Deck"))
    check("slides: write_pdf writes non-empty PDF, fsyncs file and folder, leaves no leftovers",
          sl_pdf.is_file() and sl_pdf.stat().st_size > 100 and sl_sync >= 2
          and not list(sl_dir.glob("*.saving*")),
          (sl_sync, list(sl_dir.glob("*.saving*"))))

    # mid-export failure in sm.write_pdf preserves previous PDF
    sl_pdf.write_bytes(b"%PDF-SLIDES-PREVIOUS")
    with patch.object(sm, "paint_slide", side_effect=OSError("boom mid-slide")):
        raised_sl = False
        try:
            sm.write_pdf(deck, str(sl_pdf), "Deck")
        except OSError:
            raised_sl = True
    check("slides: failed write_pdf leaves existing PDF intact and cleans up part file",
          raised_sl and sl_pdf.read_bytes() == b"%PDF-SLIDES-PREVIOUS"
          and not list(sl_dir.glob("*.saving*")),
          (raised_sl, sl_pdf.read_bytes()[:40], list(sl_dir.glob("*.saving*"))))

    # sm.render_png stages with fsync and preserves previous PNG on save failure
    sl_png = sl_dir / "Slide1.png"
    _, png_sync = count_fsyncs(lambda: sm.render_png(deck, deck["slides"][0], str(sl_png), 320))
    check("slides: render_png stages with fsync and leaves no leftovers",
          sl_png.is_file() and not QImage(str(sl_png)).isNull() and png_sync >= 2
          and not list(sl_dir.glob("*.saving*")),
          (png_sync, list(sl_dir.glob("*.saving*"))))

    sl_png.write_bytes(b"PNG-PREVIOUS-GOOD")
    with patch.object(QImage, "save", return_value=False):
        raised_png = False
        try:
            sm.render_png(deck, deck["slides"][0], str(sl_png), 320)
        except OSError:
            raised_png = True
    check("slides: failed render_png raises, leaves existing PNG intact, cleans up part file",
          raised_png and sl_png.read_bytes() == b"PNG-PREVIOUS-GOOD"
          and not list(sl_dir.glob("*.saving*")),
          (raised_png, sl_png.read_bytes(), list(sl_dir.glob("*.saving*"))))

    # Slides.export('odp') uses verified copy_file and rejects empty conversion without touching existing ODP
    slides_app = hsl.Slides(demo=False)
    deck_path = sl_dir / "Talk.hslides"
    import json
    deck_path.write_text(json.dumps(deck), encoding="utf-8")
    slides_app.open(str(deck_path))
    odp_existing = sl_dir / "Talk.odp"
    odp_existing.write_bytes(b"GOOD-ODP-OLD")

    def fake_convert_empty(src, ext, work):
        p = Path(work) / "Talk.odp"
        p.write_bytes(b"")
        return p

    with patch.object(hsl.Bridge, "available", return_value=True), \
         patch.object(hsl.Bridge, "convert", side_effect=fake_convert_empty), \
         patch.object(hsl, "fresh_path", return_value=odp_existing):
        res_empty = slides_app.export("odp")
    check("slides: empty ODP conversion is rejected and leaves existing ODP intact",
          res_empty == "" and odp_existing.read_bytes() == b"GOOD-ODP-OLD"
          and not list(sl_dir.glob("*.saving*")),
          (res_empty, odp_existing.read_bytes()))

    def fake_convert_ok(src, ext, work):
        p = Path(work) / "Talk.odp"
        p.write_bytes(b"NEW-VALID-ODP-DATA")
        return p

    with patch.object(hsl.Bridge, "available", return_value=True), \
         patch.object(hsl.Bridge, "convert", side_effect=fake_convert_ok), \
         patch.object(hsl, "fresh_path", return_value=odp_existing):
        res_ok, odp_sync = count_fsyncs(lambda: slides_app.export("odp"))
    check("slides: valid ODP export copies safely with fsync and replaces target",
          res_ok == str(odp_existing) and odp_existing.read_bytes() == b"NEW-VALID-ODP-DATA"
          and odp_sync >= 2 and not list(sl_dir.glob("*.saving*")),
          (res_ok, odp_sync))
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print(f"{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
