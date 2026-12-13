"""Office: .docx, .xlsx and .pptx files are edited in place, with a safety copy of the original.
    python3 office_inplace_test.py <repo root>"""
import os
import shutil
import sys
import tempfile
import zipfile

if hasattr(os, "geteuid") and os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")
ROOT = sys.argv[1] if len(sys.argv) > 1 else "."
home = tempfile.mkdtemp(prefix="office-inplace-")
os.environ.update(HOME=home, QT_QPA_PLATFORM="offscreen", XDG_DATA_HOME=home + "/.local/share", XDG_CACHE_HOME=home + "/.cache",
                  XDG_CONFIG_HOME=home + "/.config", XDG_STATE_HOME=home + "/.local/state")
docs = os.path.join(home, "Documents")
os.makedirs(docs)
sys.path[:0] = [ROOT + "/apps", ROOT + "/shell"]
from pathlib import Path  # noqa: E402

from PySide6.QtGui import QGuiApplication, QTextCursor, QTextDocument  # noqa: E402

app = QGuiApplication([])
import huginn_docx as hd  # noqa: E402
import huginn_pptx as hp  # noqa: E402
import huginn_sheet_engine as se  # noqa: E402
import huginn_sheets as hs  # noqa: E402
import huginn_slides as hsl  # noqa: E402
import huginn_slides_model as sm  # noqa: E402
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


def names(folder):
    return sorted(p.name for p in Path(folder).iterdir() if p.is_file())


def writer():
    w = hw.Writer()
    w.attach(Quick())
    return w


SETUP = {"paper": "a4", "landscape": False, "margins": [25.4, 25.4, 25.4, 25.4], "header": "", "footer": "", "numbers": "none", "firstPage": True}

# ---------------------------------------------------------------- build real Office files
report = Path(docs) / "Report.docx"
doc = QTextDocument()
doc.setPlainText("Quarterly report\n\nSales rose this quarter.")
hd.document_to_docx(doc, SETUP, report, "Report")
report_bytes = report.read_bytes()

budget = Path(docs) / "Budget.xlsx"
book = se.Book()
sh = hs.blank_sheet("Sheet 1")
sh["raw"][(0, 0)] = "Item"
sh["raw"][(0, 1)] = "Cost"
sh["raw"][(1, 0)] = "Flights"
sh["raw"][(1, 1)] = "4200"
book.sheets = [sh]
hx.write(book, budget, None)
budget_bytes = budget.read_bytes()

talk = Path(docs) / "Talk.pptx"
deck0 = sm.upgrade({"slides": [{"layout": "title", "title": "Original talk", "body": "First words"}]})
hp.write(deck0, talk, "Talk")
talk_bytes = talk.read_bytes()

check("the three real files were built", report.is_file() and budget.is_file() and talk.is_file())

# ---------------------------------------------------------------- Writer: open, edit, save in place
said = []
w = writer()
w.failed.connect(said.append)
w.open(str(report))
check("Writer opens a .docx as itself, not a copy", w._path == report, w._path)
check("Writer says it is editing the file itself", w.importedFile == "Report.docx" and not w.importedCopy, (w.importedFile, w.importedCopy))
check("opening made no copy and no safety copy yet", names(docs) == ["Budget.xlsx", "Report.docx", "Talk.pptx"], names(docs))
check("the original is unchanged at open", report.read_bytes() == report_bytes)
c = QTextCursor(w._doc)
c.movePosition(QTextCursor.End)
c.insertText(" Edited in Writer.")
check("saving a .docx works", w.save(), said)
check("the same .docx changed", report.read_bytes() != report_bytes)
html_back, _, _ = hd.docx_to_html(report)
check("the edit is in the .docx", "Edited in Writer" in html_back, html_back[:300])
safety = Path(docs) / "Report (original).docx"
check("the safety copy holds the exact original bytes", safety.is_file() and safety.read_bytes() == report_bytes)
check("no private copy and no numbered copy appeared", names(docs) == ["Budget.xlsx", "Report (original).docx", "Report.docx", "Talk.pptx"], names(docs))
c = QTextCursor(w._doc)
c.movePosition(QTextCursor.End)
c.insertText(" Second edit.")
check("a second save works", w.save())
check("the safety copy is made only once", safety.read_bytes() == report_bytes)
check("exporting Word from a Word file just saves it", w.export("docx") == str(report) and names(docs) == ["Budget.xlsx", "Report (original).docx", "Report.docx", "Talk.pptx"], names(docs))

# comments and footnotes go back into the Word file, as Export writes them
annotated = Path(docs) / "Annotated.docx"
doc_a = QTextDocument()
doc_a.setPlainText("Words to annotate here.")
hd.document_to_docx(doc_a, SETUP, annotated, "Annotated")
wa = writer()
wa.open(str(annotated))
wa.addNote(6, 15, "Check this phrase")
fn_id = wa.insertFootnote(5)
wa.setFootnote(fn_id, "Source: the almanac")
check("saving an annotated .docx in place works", wa.save())
wa2 = writer()
wa2.open(str(annotated))
check("the comment is still in the saved .docx", any(n.get("text") == "Check this phrase" for n in wa2._review["notes"].values()), wa2._review)
check("the footnote is still in the saved .docx", "Source: the almanac" in wa2._foot["notes"].values(), wa2._foot)

# ---------------------------------------------------------------- Sheets: open, edit, save in place
s = hs.Sheets()
said_s = []
s.failed.connect(said_s.append)
s.open(str(budget))
check("Sheets opens an .xlsx as itself, not a copy", s._path == budget, s._path)
check("Sheets says it is editing the file itself", s.importedFile == "Budget.xlsx" and not s.importedCopy, (s.importedFile, s.importedCopy))
check("opening the .xlsx made no copy yet", "Budget.hsheet" not in names(docs) and "Budget (original).xlsx" not in names(docs), names(docs))
s.put(1, 0, "Trains")
check("saving an .xlsx works", s.save(), said_s)
check("the same .xlsx changed", budget.read_bytes() != budget_bytes)
sheets_back, _ = hx.read(budget)
check("the edit is in the .xlsx", sheets_back[0]["raw"].get((1, 0)) == "Trains", sheets_back[0]["raw"])
check("the .xlsx safety copy holds the exact original", (Path(docs) / "Budget (original).xlsx").read_bytes() == budget_bytes)
check("no Sheets copy and no numbered copy appeared", "Budget.hsheet" not in names(docs) and "Budget 2.xlsx" not in names(docs), names(docs))
s.put(1, 1, "99")
check("a second .xlsx save works", s.save())
check("the .xlsx safety copy is still the first original", (Path(docs) / "Budget (original).xlsx").read_bytes() == budget_bytes)
check("exporting Excel from an Excel file just saves it", s.export("xlsx") == str(budget) and "Budget 2.xlsx" not in names(docs), names(docs))

# ---------------------------------------------------------------- Slides: open, edit, save in place
sl = hsl.Slides()
said_p = []
sl.failed.connect(said_p.append)
sl.open(str(talk))
check("Slides opens a .pptx as itself, not a copy", sl._path == talk, sl._path)
check("Slides says it is editing the file itself", sl.importedFile == "Talk.pptx" and not sl.importedCopy, (sl.importedFile, sl.importedCopy))
check("opening the .pptx made no copy yet", "Talk.hslides" not in names(docs) and "Talk (original).pptx" not in names(docs), names(docs))
first_item = sl._deck["slides"][0]["items"][0]
sl.setText(first_item["id"], "Edited talk title")
check("saving a .pptx works", sl.save(), said_p)
check("the same .pptx changed", talk.read_bytes() != talk_bytes)
deck_back, _ = hp.read(talk)
check("the edit is in the .pptx", "Edited talk title" in deck_back["slides"][0]["items"][0]["paras"][0]["runs"][0]["t"] or
      any("Edited talk title" in (r.get("t", "") for p in it.get("paras", []) for r in p.get("runs", [])) for it in deck_back["slides"][0]["items"]),
      deck_back["slides"][0]["items"][:1])
check("the .pptx safety copy holds the exact original", (Path(docs) / "Talk (original).pptx").read_bytes() == talk_bytes)
check("no Slides copy and no numbered copy appeared", "Talk.hslides" not in names(docs) and "Talk 2.pptx" not in names(docs), names(docs))
check("exporting PowerPoint from a PowerPoint file just saves it", sl.export("pptx") == str(talk) and "Talk 2.pptx" not in names(docs), names(docs))

# ---------------------------------------------------------------- what cannot be carried over is named, before any save
# Word: an equation
eq = Path(docs) / "Formula.docx"
doc2 = QTextDocument()
doc2.setPlainText("Words before the equation.")
hd.document_to_docx(doc2, SETUP, eq, "Formula")
with zipfile.ZipFile(eq) as z:
    parts = {n: z.read(n) for n in z.namelist()}
parts["word/document.xml"] = parts["word/document.xml"].replace(
    b"</w:body>", b'<w:p><m:oMath xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"><m:r><m:t>x+y</m:t></m:r></m:oMath></w:p></w:body>')
with zipfile.ZipFile(eq, "w", zipfile.ZIP_DEFLATED) as z:
    for n, data in parts.items():
        z.writestr(n, data)
w2 = writer()
w2.open(str(eq))
check("a Word equation is named when the file opens", any("equation" in d for d in w2.importedDropped), w2.importedDropped)

# Excel: a formula Sheets does not know
odd = Path(docs) / "Odd.xlsx"
book2 = se.Book()
sh2 = hs.blank_sheet("Sheet 1")
sh2["raw"][(0, 0)] = "=FOOBAR(1)"
book2.sheets = [sh2]
hx.write(book2, odd, None)
s2 = hs.Sheets()
s2.open(str(odd))
check("an unknown Excel formula is named when the file opens", any("FOOBAR" in d for d in s2.importedDropped), s2.importedDropped)

# PowerPoint: a slide size Slides does not have (named by the reader)
wide = Path(docs) / "Wide.pptx"
with zipfile.ZipFile(talk) as z:
    parts = {n: z.read(n) for n in z.namelist()}
import re as _re
parts["ppt/presentation.xml"] = _re.sub(rb'cx="\d+" cy="\d+"', b'cx="10000000" cy="10000000"', parts["ppt/presentation.xml"], count=1)
with zipfile.ZipFile(wide, "w", zipfile.ZIP_DEFLATED) as z:
    for n, data in parts.items():
        z.writestr(n, data)
sl2 = hsl.Slides()
sl2.open(str(wide))
check("a PowerPoint slide size is named when the file opens", any("slide size" in d for d in sl2.importedDropped), sl2.importedDropped)

# ---------------------------------------------------------------- changed elsewhere: theirs is kept, mine goes beside it
w3 = writer()
w3.open(str(report))
before_theirs = report.read_bytes()
report.write_bytes(report_bytes)  # someone else puts the first version back, with a new time
st = os.stat(report)
os.utime(report, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
c = QTextCursor(w3._doc)
c.movePosition(QTextCursor.End)
c.insertText(" Mine instead.")
said3 = []
w3.failed.connect(said3.append)
check("saving after another program changed the file still saves mine", w3.save(), said3)
check("the other program's file is untouched", report.read_bytes() == report_bytes)
check("mine is saved beside it as (my changes)", w3._path.name == "Report (my changes).docx" and w3._path.is_file(), w3._path)
check("and that is said", any("my changes" in x for x in said3), said3)

s3 = hs.Sheets()
s3.open(str(budget))
budget.write_bytes(budget_bytes)
st = os.stat(budget)
os.utime(budget, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
s3.put(0, 0, "Mine")
check("Sheets: saving after another program changed the file saves mine beside it", s3.save() and s3._path.name == "Budget (my changes).xlsx", s3._path)
check("Sheets: the other program's .xlsx is untouched", budget.read_bytes() == budget_bytes)

sl3 = hsl.Slides()
sl3.open(str(talk))
talk.write_bytes(talk_bytes)
st = os.stat(talk)
os.utime(talk, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
sl3.setText(sl3._deck["slides"][0]["items"][0]["id"], "Mine title")
check("Slides: saving after another program changed the file saves mine beside it", sl3.save() and sl3._path.name == "Talk (my changes).pptx", sl3._path)
check("Slides: the other program's .pptx is untouched", talk.read_bytes() == talk_bytes)

# ---------------------------------------------------------------- a safety copy that cannot be made: no overwrite
blocked = Path(docs) / "Blocked.docx"
doc3 = QTextDocument()
doc3.setPlainText("Do not lose these words.")
hd.document_to_docx(doc3, SETUP, blocked, "Blocked")
blocked_bytes = blocked.read_bytes()
(Path(docs) / "Blocked (original).docx").mkdir()  # the safety copy's place is taken by a folder
w4 = writer()
said4 = []
w4.failed.connect(said4.append)
w4.open(str(blocked))
c = QTextCursor(w4._doc)
c.movePosition(QTextCursor.End)
c.insertText(" Still here.")
check("a failed safety copy means the save does not happen", not w4.save(), said4)
check("and the original is untouched", blocked.read_bytes() == blocked_bytes)
check("and the edits stay on screen", "Still here" in w4._doc.toPlainText())
check("and why is said", any("safety copy" in x for x in said4), said4)
shutil.rmtree(Path(docs) / "Blocked (original).docx")

# ---------------------------------------------------------------- a folder that cannot be written: a copy, said as a copy
locked = Path(home) / "locked"
locked.mkdir()
sealed = locked / "Sealed.docx"
doc4 = QTextDocument()
doc4.setPlainText("Sealed words.")
hd.document_to_docx(doc4, SETUP, sealed, "Sealed")
sealed_bytes = sealed.read_bytes()
sealed_x = locked / "Sealed.xlsx"
book_s = se.Book()
sh_s = hs.blank_sheet("Sheet 1")
sh_s["raw"][(0, 0)] = "Sealed"
book_s.sheets = [sh_s]
hx.write(book_s, sealed_x, None)
sealed_x_bytes = sealed_x.read_bytes()
sealed_p = locked / "Sealed.pptx"
hp.write(sm.upgrade({"slides": [{"layout": "title", "title": "Sealed talk"}]}), sealed_p, "Sealed")
sealed_p_bytes = sealed_p.read_bytes()
os.chmod(locked, 0o555)
if os.access(locked, os.W_OK):
    print("(skipped the read-only folder checks: this user can write anywhere)")
else:
    w5 = writer()
    w5.open(str(sealed))
    check("a read-only folder falls back to a copy in Documents", w5._path != sealed and w5._path.parent == Path(docs) and w5._path.suffix == ".html", w5._path)
    check("and it is said to be a copy", w5.importedCopy and w5.importedFile == "Sealed.docx", (w5.importedCopy, w5.importedFile))
    check("and the original is unchanged", sealed.read_bytes() == sealed_bytes)
    s5 = hs.Sheets()
    s5.open(str(sealed_x))
    check("Sheets: a read-only folder falls back to a copy in Documents", s5._path != sealed_x and s5._path.parent == Path(docs) and s5._path.suffix == ".hsheet", s5._path)
    check("Sheets: and it is said to be a copy, the original unchanged", s5.importedCopy and sealed_x.read_bytes() == sealed_x_bytes, (s5.importedCopy, s5._path))
    sl5 = hsl.Slides()
    sl5.open(str(sealed_p))
    check("Slides: a read-only folder falls back to a copy in Documents", sl5._path != sealed_p and sl5._path.parent == Path(docs) and sl5._path.suffix == ".hslides", sl5._path)
    check("Slides: and it is said to be a copy, the original unchanged", sl5.importedCopy and sealed_p.read_bytes() == sealed_p_bytes, (sl5.importedCopy, sl5._path))
os.chmod(locked, 0o755)

print(f"{ok} passed, {fail} failed")
shutil.rmtree(home, ignore_errors=True)
sys.exit(1 if fail else 0)
