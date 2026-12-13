"""Writer, Sheets, Slides and what they share: the office deep dive's findings (2026-12-05).
    python3 office_round1_test.py <kit root>"""
import os, shutil, stat, sys, tempfile, time, zipfile
ROOT = sys.argv[1] if len(sys.argv) > 1 else "."
if os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")
home = tempfile.mkdtemp(prefix="offtry-")
os.environ.update(HOME=home, QT_QPA_PLATFORM="offscreen", XDG_DATA_HOME=home + "/.local/share", XDG_CACHE_HOME=home + "/.cache")
docs = os.path.join(home, "Documents")
os.makedirs(docs)
sys.path[:0] = [ROOT + "/apps", ROOT + "/shell"]
from pathlib import Path
from PySide6.QtGui import QGuiApplication, QImage, QTextDocument, QColor
app = QGuiApplication([])
import huginn_office as ho
import huginn_sheet_engine as se
import huginn_sheets as hs
import huginn_xlsx as hx
import huginn_docx as hd
import huginn_pptx as hp
import huginn_slides as hsl
import huginn_writer as hw

ok = fail = 0


def check(what, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("FAIL", what, extra)


def zipped(path, parts):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name, data if isinstance(data, bytes) else data.encode("utf-8"))
    return path


class Quick:                                   # what the editor hands Writer: its document
    def __init__(self):
        self.d = QTextDocument()

    def textDocument(self):
        return self.d


said = []

# ============================================================================================ the shared layer
# write_text: the file's permissions kept, through a link to the file, no temporary left behind
import huginn_store as hst
p = Path(docs) / "secret.txt"
p.write_text("a")
os.chmod(p, 0o600)
hst.write_text(p, "b", mode=None, preserve_mode=True, follow_symlink=True)
check("a 0600 file stays 0600 after a save", stat.S_IMODE(os.stat(p).st_mode) == 0o600, oct(os.stat(p).st_mode))
link = Path(docs) / "link.txt"
os.symlink(p, link)
hst.write_text(link, "through", mode=None, preserve_mode=True, follow_symlink=True)
check("a save through a link writes the file, and the link stays a link", link.is_symlink() and p.read_text() == "through", (link.is_symlink(), p.read_text()))
check("no temporary file is left beside it", not [x for x in os.listdir(docs) if x.endswith(".saving")], os.listdir(docs))
link.unlink(); p.unlink()

# text files: encodings found, NULs refused, size capped
w1252 = Path(docs) / "café.txt"
w1252.write_bytes("naïve café — ok".encode("cp1252"))
t, how = ho.read_text_file(w1252)
check("a Windows-1252 file reads right and says so", t == "naïve café — ok" and "1252" in how, (t, how))
nul = Path(docs) / "bin.txt"
nul.write_bytes(b"abc\x00def")
try:
    ho.read_text_file(nul)
    check("a file with a NUL in it isn't text", False)
except OSError:
    check("a file with a NUL in it isn't text", True)
nul.unlink()

# ============================================================================================ Writer
w = hw.Writer()
w.failed.connect(said.append)
w.attach(Quick())
before = w1252.read_bytes()
w.open(str(w1252))
check("a non-UTF-8 text file opens as a copy (W-C1)", w._path != w1252 and w._path.suffix == ".txt", w._path)
check("the copy is on disk at once", w._path.is_file(), w._path)
check("and the original's bytes are as they were", w1252.read_bytes() == before)
check("the notice says what happened", any("1252" in d for d in w.importedDropped), w.importedDropped)
odd = Path(docs) / "photo.bin"
odd.write_bytes(b"\x89PNG\r\n\x1a\nxxxx")
said.clear()
here = w._path
w.open(str(odd))
check("Writer won't open a kind it doesn't keep (D-H7)", w._path == here and said, (w._path, said))

# a failed save keeps the document: open, new and close don't throw it away (D-H1)
w.create()
doc_path = w._path
w._doc.setPlainText("words that matter")
w.touch()
os.chmod(docs, 0o555)
os.chmod(doc_path, 0o444)
said.clear()
w.open(str(w1252))
check("a document that can't be saved isn't replaced by the next one opened", w._path == doc_path and w._dirty, (w._path, w._dirty))
check("and why is said", any("stays open" in s for s in said), said)
check("the status knows it isn't saved", w.saveProblem.startswith("Couldn't save"), w.saveProblem)
w.create()
check("nor by a new one", w._path == doc_path, w._path)
os.chmod(docs, 0o755)
os.chmod(doc_path, 0o644)
check("once it can be saved, it is", w.save() and not w._dirty and "words that matter" in doc_path.read_text())

# another program changes the file: what's here goes beside it, theirs is kept (D-H4)
doc_path.write_text("<html><body>theirs</body></html>")
st = os.stat(doc_path)
os.utime(doc_path, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
w._doc.setPlainText("mine")
w.touch()
said.clear()
w.save()
check("a file changed elsewhere isn't written over", "theirs" in doc_path.read_text(), doc_path.read_text()[:80])
check("this version is saved beside it", "my changes" in w._path.name and "mine" in w._path.read_text(), w._path)

# links: the web, mail and phones only (W-M14)
check("https links are fine", hw.link_ok("https://example.org") and hw.link_ok("mailto:a@b.c"))
check("file: and javascript: links aren't (W-M14)", not hw.link_ok("file:///etc/passwd") and not hw.link_ok("javascript:alert(1)"))

# ------------------------------------------------------------------------------------------- the Word reader
W_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'


def docx(path, body, extra=None, rels=""):
    parts = {"[Content_Types].xml": '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
             "word/document.xml": f'<?xml version="1.0" encoding="UTF-8"?><w:document {W_NS}><w:body>{body}</w:body></w:document>',
             "word/_rels/document.xml.rels": f'<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{rels}</Relationships>'}
    parts.update(extra or {})
    return zipped(path, parts)


t = Path(home) / "t"
t.mkdir()
bad = docx(t / "bad.docx", "<w:p><w:r><w:t>unclosed")
try:
    hd.docx_to_html(bad)
    check("a damaged part is a ConvertError, not a crash (W-H2)", False)
except hd.ConvertError:
    check("a damaged part is a ConvertError, not a crash (W-H2)", True)
except Exception as err:                                      # noqa: BLE001
    check("a damaged part is a ConvertError, not a crash (W-H2)", False, type(err).__name__)

numbering = (f'<?xml version="1.0"?><w:numbering {W_NS}><w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="x"><w:numFmt w:val="decimal"/></w:lvl>'
             '</w:abstractNum></w:numbering>')
grid = '<w:tbl><w:tblGrid><w:gridCol w:w="abc"/></w:tblGrid><w:tr><w:tc><w:p><w:r><w:t>cell</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
try:
    html_, _, _ = hd.docx_to_html(docx(t / "nums.docx", grid, {"word/numbering.xml": numbering}))
    check("a number that isn't one in the file is passed over (W-H3)", "cell" in html_)
except Exception as err:                                      # noqa: BLE001
    check("a number that isn't one in the file is passed over (W-H3)", False, repr(err))

hidden = ('<w:p><w:r><w:t>shown </w:t></w:r><w:r><w:rPr><w:vanish/></w:rPr><w:t>SECRET</w:t></w:r></w:p>'
          '<w:p><w:fldSimple w:instr="DATE"><w:r><w:t>5 Dec</w:t></w:r></w:fldSimple><w:bookmarkStart w:id="1" w:name="Intro"/>'
          '<w:hyperlink w:anchor="Intro"><w:r><w:t>see intro</w:t></w:r></w:hyperlink><w:hyperlink r:id="rL"><w:r><w:t>LOUD</w:t></w:r></w:hyperlink>'
          '<w:r><w:rPr><w:caps/></w:rPr><w:t>quiet words</w:t></w:r></w:p>')
html_, _, dropped = hd.docx_to_html(docx(t / "hidden.docx", hidden, rels='<Relationship Id="rL" Type="x/hyperlink" Target="HTTPS://EXAMPLE.ORG" TargetMode="External"/>'))
check("hidden text stays hidden (W-H4)", "SECRET" not in html_ and "shown" in html_)
check("and the notice says so", any("hidden text" in d for d in dropped), dropped)
check("fields, bookmarks and links within are said (W-H7)", any("field" in d for d in dropped) and any("bookmark" in d for d in dropped)
      and any("other places" in d or "another place" in d for d in dropped), dropped)
check("an upper-case HTTPS link is kept (W-H7)", 'href="HTTPS://EXAMPLE.ORG"' in html_, html_[-400:])
check("capitals are shown, the words kept as written (W-M10)", "quiet words" in html_ and "uppercase" in html_)

bmp = QImage(4, 3, QImage.Format_RGB32)
bmp.fill(QColor("#336699"))
from PySide6.QtCore import QBuffer, QIODevice
qb = QBuffer()
qb.open(QIODevice.WriteOnly)
bmp.save(qb, "BMP")
pic = ('<w:p><w:r><w:drawing><a:blip xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" r:embed="rB"/></w:drawing></w:r>'
       '<w:r><w:drawing><a:blip xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" r:embed="rE"/></w:drawing></w:r>'
       '<w:r><w:drawing><a:blip xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" r:embed="rX"/></w:drawing></w:r></w:p>')
rels = ('<Relationship Id="rB" Type="x/image" Target="media/a.bmp"/><Relationship Id="rE" Type="x/image" Target="media/b.emf"/>'
        '<Relationship Id="rX" Type="x/image" Target="http://example.org/c.png" TargetMode="External"/>')
html_, _, dropped = hd.docx_to_html(docx(t / "pics.docx", pic, {"word/media/a.bmp": bytes(qb.data()), "word/media/b.emf": b"\x01\x00\x00\x00junk"}, rels))
check("a BMP picture comes in, as PNG (W-H5)", "data:image/png" in html_, html_[:200])
check("a picture it can't show is said (W-H5)", any("can't show" in d for d in dropped), dropped)
check("a linked picture is said (W-H5)", any("linked picture" in d for d in dropped), dropped)

doctype16 = '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE x [<!ENTITY a "b">]><w:document/>'.encode("utf-16")
try:
    hd.docx_to_html(zipped(t / "dt.docx", {"word/document.xml": doctype16}))
    check("a DOCTYPE in UTF-16 is refused too (W-M1)", False)
except hd.ConvertError:
    check("a DOCTYPE in UTF-16 is refused too (W-M1)", True)

with zipfile.ZipFile(t / "bomb.docx", "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("word/document.xml", b"<a>" + b" " * (60 * 1024 * 1024) + b"</a>")
try:
    hd.docx_to_html(t / "bomb.docx")
    check("a file built to expand is refused before it does (W-H1)", False)
except hd.ConvertError as err:
    check("a file built to expand is refused before it does (W-H1)", "expand" in str(err) or "large" in str(err), str(err))

deep = "<w:sdt><w:sdtContent>" * 3000 + "<w:p/>" + "</w:sdtContent></w:sdt>" * 3000
try:
    hd.docx_to_html(docx(t / "deep.docx", deep))
    check("nesting thousands deep doesn't crash (W-M2)", True)
except hd.ConvertError:
    check("nesting thousands deep doesn't crash (W-M2)", True)
except Exception as err:                                      # noqa: BLE001
    check("nesting thousands deep doesn't crash (W-M2)", False, type(err).__name__)

check("an undated comment gets no made-up 1970 date (W-L6)", hd._word_date(0) == "" and "2026" in hd._word_date(1780000000))

# ============================================================================================ Sheets
s = hs.Sheets()
told = []
s.failed.connect(told.append)
s.told.connect(told.append)
s.create()
s.put(0, 0, "1")
s.put(1, 0, "2")
s.addSheet()
s._front(1)
s.put(0, 0, "='Sheet 1'!A2*10")
check("a formula on another sheet", s.shown(0, 0) == "20", s.shown(0, 0))
s._front(0)
s.insert("r", 0, 1)
check("inserting rows moves another sheet's references", s.book.sheets[1]["raw"][(0, 0)] == "='Sheet 1'!A3*10", s.book.sheets[1]["raw"][(0, 0)])
s.undo()
check("and undo puts them back too (S-C1)", s.book.sheets[1]["raw"][(0, 0)] == "='Sheet 1'!A2*10", s.book.sheets[1]["raw"][(0, 0)])
s.redo()
check("redo does it again", s.book.sheets[1]["raw"][(0, 0)] == "='Sheet 1'!A3*10", s.book.sheets[1]["raw"][(0, 0)])
s.undo()

# typing is kept cell by cell for undo (not the whole sheet), and undoes right (S-M12)
s._front(0)
s.put(5, 5, "typed")
check("typing keeps one cell for undo", s._undo[-1][0] == "cell", s._undo[-1][:2])
s.undo()
check("and undoing it clears the cell", s.raw(5, 5) == "", s.raw(5, 5))

# a sheet deleted can be had back (S-H7)
s.removeSheet(1)
check("a sheet with things in it, deleted, is said", any("Undo brings it back" in x for x in told), told)
s.undo()
check("and undo brings it back", len(s.book.sheets) == 2 and s.book.sheets[1]["raw"].get((0, 0)) == "='Sheet 1'!A2*10", len(s.book.sheets))

# a cut, then the sheets reordered: the paste clears the sheet it was cut from (S-L12)
s._front(1)
s.put(3, 3, "cut me")
s.copy(3, 3, 3, 3, True)
s.moveSheet(1, 0)
s._front(1)
s.paste(9, 9, 9, 9, "")
check("a cut follows its sheet when sheets move", s.book.sheets[0]["raw"].get((3, 3)) is None and s.raw(9, 9) == "cut me",
      (s.book.sheets[0]["raw"].get((3, 3)), s.raw(9, 9)))

# sorting: a formula's reference to a table elsewhere stays (S-C2)
s2 = hs.Sheets()
s2.create()
s2.book.sheets.append(hs.blank_sheet("Rates"))
s2.book.sheets[1]["raw"][(4, 1)] = "2"
for r, (k, v) in enumerate([("c", "3"), ("a", "1"), ("b", "2")]):
    s2.put(r, 0, k)
    s2.put(r, 1, v)
    s2.put(r, 2, f"=B{r + 1}*Rates!$B$5+Rates!B5*0")
s2.sort(0, 0, 2, 2, 0, False, False)
check("sorted", [s2.raw(r, 0) for r in range(3)] == ["a", "b", "c"], [s2.raw(r, 0) for r in range(3)])
check("a sorted formula follows its row's cells, and the rate stays put (S-C2)",
      [s2.raw(r, 2) for r in range(3)] == ["=B1*Rates!$B$5+Rates!B5*0", "=B2*Rates!$B$5+Rates!B5*0", "=B3*Rates!$B$5+Rates!B5*0"],
      [s2.raw(r, 2) for r in range(3)])
check("and works out the same", [s2.shown(r, 2) for r in range(3)] == ["2", "4", "6"], [s2.shown(r, 2) for r in range(3)])
s2.put(5, 0, "2024 Sales")
s2.put(6, 0, "5")
s2.put(7, 0, "3")
check("a header that starts with a number is a header (S-M7)", s2.hasHeader(5, 0, 7, 0))
check("a first row of numbers isn't", not s2.hasHeader(6, 0, 7, 0))

# pasted text: spaces kept, quoted tabs and line breaks kept in their cell (S-L5)
s2.paste(10, 0, 10, 0, '" lead"\t"two\tparts"\n"a\nb"\tz')
check("pasted text keeps spaces and quoted tabs (S-L5)", s2.raw(10, 0) == " lead" and s2.raw(10, 1) == "two\tparts" and s2.raw(11, 0) == "a\nb",
      (s2.raw(10, 0), s2.raw(10, 1), s2.raw(11, 0)))

# a CSV holds one sheet: with two, it's saved as a Sheets file beside it (D-H2)
csvp = Path(docs) / "list.csv"
csvp.write_text("a,b\n1,2\n")
s3 = hs.Sheets()
s3.failed.connect(told.append)
s3.open(str(csvp))
s3.book.sheets.append(hs.blank_sheet("More"))
s3.book.sheets[1]["raw"][(0, 0)] = "kept"
s3.touch()
s3.save()
check("a CSV with a second sheet becomes a Sheets file (D-H2)", s3._path.suffix == ".hsheet" and "kept" in s3._path.read_text(), s3._path)
check("and the CSV is as it was", csvp.read_text() == "a,b\n1,2\n", csvp.read_text())
check("duplicating isn't offered on a CSV", (lambda n: (s3.__setattr__("_path", csvp), s3.duplicateSheet(0), len(s3.book.sheets) == n)[-1])(len(s3.book.sheets)))

# ------------------------------------------------------------------------------------------- the engine
b = se.Book()
sh = {"name": "Sheet1", "raw": {}}
b.sheets = [sh]


def ev(f):
    sh["raw"][(0, 0)] = f
    b.changed()
    return b.value(0, 0, 0)


check("ISERROR of an error worked out inside (S-H2)", ev("=ISERROR(1/0)") is True and ev("=ISNA(NA())") is True and ev("=ISERR(NA())") is False)
check("REPT can't fill the memory (S-H9)", ev('=REPT("ab",100000000)') == se.Err("#VALUE!"))
check("text joined is held to Excel's size", ev('=REPT("a",20000)&REPT("b",20000)') == se.Err("#VALUE!"))
check("-2^2 is 4, as Excel has it (S-H1 checked)", ev("=-2^2") == 4.0)
# Powers group left to right as in Excel and Calc, and unary minus binds tighter as in Excel, Calc and Google Sheets.
check("2^3^2 groups left to right", ev("=2^3^2") == 64.0)
check("2^2^3 groups left to right", ev("=2^2^3") == 64.0)
check("unary minus binds tighter than power", ev("=-2^2") == 4.0)
check("A0 and rows past the grid are #REF! (S-M8)", ev("=A0") == se.Err("#REF!") and ev("=A100001") == se.Err("#REF!"))
check("too big a number is #NUM! (S-L2)", ev("=FACT(171)") == se.Err("#NUM!") and ev("=EXP(1000)") == se.Err("#NUM!"))
check("CHAR(0) and LEFT(…,-1) are errors (S-L3)", ev("=CHAR(0)") == se.Err("#VALUE!") and ev('=LEFT("abc",-1)') == se.Err("#VALUE!"))
check("a last empty argument is allowed (S-L4)", ev("=SUM(1,)") == 1.0)
check("ROW() and COLUMN() say where they are (S-M5)", ev("=ROW()") == 1.0 and ev("=COLUMN()") == 1.0)
check("YEARFRAC's default basis is 30/360 (S-M2)", abs(ev("=YEARFRAC(DATE(2024,1,1),DATE(2025,1,1))") - 1.0) < 1e-9)
check("and its bases are told apart", abs(ev("=YEARFRAC(DATE(2024,1,1),DATE(2024,7,1),3)") - 182 / 365) < 1e-9)
check("1 Jan 1900 is 1, as in Excel (S-M9)", se.from_date(se.dt.date(1900, 1, 1)) == 1.0 and se.to_date(1).date() == se.dt.date(1900, 1, 1)
      and se.from_date(se.dt.date(1900, 3, 1)) == 61.0)
check("typed: 5. and (1,234) and an en dash (S-L11)", se.literal("5.")[0] == 5.0 and se.literal("(1,234)")[0] == -1234.0 and se.literal("–5")[0] == -5.0)
se.DECIMAL = ","
check("a decimal comma where it's the custom (S-M1)", se.literal("1,5")[0] == 1.5 and se.literal("1.234,56")[0] == 1234.56)
se.DECIMAL = "."
check("Sheet references told apart without regard to case (S-H8)",
      se.move_refs("=sheet1!A5+SHEET1!A6", "Mine", "Sheet1", "r", 0, 1) == "=sheet1!A6+SHEET1!A7"
      and se.rename_sheet_refs("=sheet1!A1", "Sheet1", "New") == "=New!A1")

sh["raw"].update({(0, 1): "10", (0, 2): "ten", (1, 1): "20", (1, 2): "twenty",
                  (3, 1): "10", (3, 2): "20", (4, 1): "ten", (4, 2): "twenty"})
check("VLOOKUP with an empty fourth argument requires an exact match", ev("=VLOOKUP(15,B1:C2,2, )") == se.Err("#N/A"))
check("VLOOKUP with FALSE requires an exact match", ev("=VLOOKUP(15,B1:C2,2,FALSE)") == se.Err("#N/A"))
check("VLOOKUP with TRUE finds an approximate match", ev("=VLOOKUP(15,B1:C2,2,TRUE)") == "ten")
check("HLOOKUP with an empty fourth argument requires an exact match", ev("=HLOOKUP(15,B4:C5,2, )") == se.Err("#N/A"))
sh["raw"].clear()
sh["raw"][(0, 1)] = "1"
for i in range(1, 2500):
    sh["raw"][(i, 1)] = f"=B{i}+1"
b.changed()
check("a long chain isn't taken for a circle (S-H3)", b.value(0, 2499, 1) == 2500.0, b.value(0, 2499, 1))
sh["raw"][(0, 1)] = "=B2500"
b.changed()
check("a real circle still is", b.value(0, 2499, 1) == se.Err("#CYCLE!"))

# ------------------------------------------------------------------------------------------- the Excel reader
S_NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
PK = "http://schemas.openxmlformats.org/package/2006/relationships"
OD = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def xlsx(path, cells, extra_wb="", extra_sheet="", sheets_listed='<sheet name="S" sheetId="1" r:id="rId1"/>', extra_parts=None, wrels=""):
    parts = {"xl/workbook.xml": f'<?xml version="1.0"?><workbook {S_NS}><sheets>{sheets_listed}</sheets>{extra_wb}</workbook>',
             "xl/_rels/workbook.xml.rels": f'<?xml version="1.0"?><Relationships xmlns="{PK}"><Relationship Id="rId1" Type="{OD}/worksheet" Target="worksheets/sheet1.xml"/>{wrels}</Relationships>',
             "xl/worksheets/sheet1.xml": f'<?xml version="1.0"?><worksheet {S_NS}><sheetData><row r="1">{cells}</row></sheetData>{extra_sheet}</worksheet>'}
    parts.update(extra_parts or {})
    return zipped(path, parts)


cells = ('<c r="A1" t="inlineStr"><is><t>123</t></is></c><c r="B1" t="inlineStr"><is><t>=SUM(A1:A2)</t></is></c>'
         '<c r="C1" t="inlineStr"><is><t>2024-01-15</t></is></c><c r="D1"><f>SEQUENCE(1)</f><v>42</v></c>'
         '<c r="E1"><f>A1*TaxRate</f><v>7</v></c><c r="F1"><f t="array" ref="F1">SUM(A1:A2*B1:B2)</f><v>3</v></c>')
sheets_, dropped = hx.read(xlsx(t / "a.xlsx", cells, '<definedNames><definedName name="TaxRate">S!$Z$1</definedName></definedNames>',
                                '<hyperlinks><hyperlink ref="A1" r:id="rH"/></hyperlinks>',
                                '<sheet name="S" sheetId="1" r:id="rId1"/><sheet name="Gone" sheetId="2" r:id="rId9"/>'))
raw = sheets_[0]["raw"]
check("inline text stays text (S-H6)", raw[(0, 0)] == "'123" and raw[(0, 1)] == "'=SUM(A1:A2)" and raw[(0, 2)] == "'2024-01-15", raw)
book = se.Book()
book.sheets = sheets_
check("an unknown function shows Excel's last result (S-M10)", book.value(0, 0, 3) == 42.0, book.value(0, 0, 3))
check("so does a named range (S-H5)", book.value(0, 0, 4) == 7.0, book.value(0, 0, 4))
for words, what in (("array formula", "S-H4"), ("on a cell", "S-H5"), ("doesn't contain", "S-L7")):
    check(f"the notice names {words} ({what})", any(words in d for d in dropped), dropped)
check("a plain named range is kept, not in the notice (item 46)", not any("TaxRate" in d for d in dropped), dropped)
out = Path(docs) / "back.hsheet"
out.write_text(hs.write_hsheet(sheets_, 0))
again, _ = hs.read_hsheet(out.read_text())
book.sheets = again
check("Excel's last results are kept in a Sheets file", book.value(0, 0, 3) == 42.0 and book.value(0, 0, 4) == 7.0)
try:
    hx.read(xlsx(t / "b.xlsx", '<c r="A1" s="x"><v>1</v></c><c r="A2"><v>1'))
    check("a damaged Excel file is a ConvertError", False)
except hx.ConvertError:
    check("a damaged Excel file is a ConvertError", True)
except Exception as err:                                      # noqa: BLE001
    check("a damaged Excel file is a ConvertError", False, type(err).__name__)

# ============================================================================================ Slides
sl = hsl.Slides()
sl.failed.connect(told.append)
sl.create()
good = Path(sl.export("pptx"))
with zipfile.ZipFile(good) as z:
    parts = {n: z.read(n) for n in z.namelist()}
check("the exported file has its title (P-P1)", b"<dc:title>Untitled Talk</dc:title>" in parts["docProps/core.xml"], parts["docProps/core.xml"][-120:])
broken = dict(parts)
broken["ppt/slides/slide1.xml"] = b"<p:sld"
try:
    hp.read(zipped(t / "broken.pptx", broken))
    check("a damaged slide refuses the file, saying so (P-H2)", False)
except ValueError as err:
    check("a damaged slide refuses the file, saying so (P-H2)", "damaged" in str(err), str(err))
wide = dict(parts)
import re as _re
wide["ppt/presentation.xml"] = _re.sub(rb'cy="\d+"', b'cy="7620000"', parts["ppt/presentation.xml"], count=1)
check("(the size was changed)", wide["ppt/presentation.xml"] != parts["ppt/presentation.xml"])
_, dropped = hp.read(zipped(t / "wide.pptx", wide))
check("a slide size Slides doesn't have is said (P-H5)", any("slide size" in d for d in dropped), dropped)
video = dict(parts)
video["ppt/slides/slide1.xml"] = parts["ppt/slides/slide1.xml"].replace(
    b"</p:spTree>", b'<p:pic><p:nvPicPr><p:cNvPr id="99" name="v"/><p:cNvPicPr/><p:nvPr><a:videoFile r:link="rV"/></p:nvPr></p:nvPicPr>'
    b'<p:blipFill><a:blip/></p:blipFill><p:spPr/></p:pic></p:spTree>', 1)
_, dropped = hp.read(zipped(t / "video.pptx", video))
check("a video is said, not passed off as a picture (P-H3)", any("video" in d for d in dropped), dropped)

cfg = Path(docs) / "settings.json"
cfg.write_text('{"volume": 3}')
told.clear()
here = sl._path
sl.open(str(cfg))
check("a JSON file isn't opened as a presentation (P-H6)", sl._path == here and told and cfg.read_text() == '{"volume": 3}', (sl._path, told))
messy = {"slides": [{"items": [{"kind": "text", "id": "a"}, {"kind": "text", "id": "a", "x": "nope"}, {"no": "kind"}, "junk"]}],
         "look": {"accents": []}, "size": "weird"}
clean = sl._clean(messy)
items = clean["slides"][0]["items"]
check("a hand-edited deck is made safe (P-M5)", len(items) == 2 and items[0]["id"] != items[1]["id"] and items[1]["x"] == 0.0
      and clean["look"] is None and clean["size"] == "16:9", (items, clean["look"], clean["size"]))
from PySide6.QtCore import QMimeData
md = QMimeData()
md.setData(hsl.MIME, b'[{"kind": "text", "x": "a"}, 5, {"id": 1}]')
QGuiApplication.clipboard().setMimeData(md)
del md                                         # (the clipboard has it now)
try:
    sl.pasteItems()
    check("odd clipboard items don't stop a paste (P-M6)", True)
except Exception as err:                                      # noqa: BLE001
    check("odd clipboard items don't stop a paste (P-M6)", False, repr(err))
real = hsl.time.monotonic
clock = [1000.0]
hsl.time.monotonic = lambda: clock[0]
n = len(sl._undo)
for k in range(20):
    sl._keep("typing")
    clock[0] += 0.4
check("a long run of typing is more than one undo step (P-M11)", len(sl._undo) - n >= 2, len(sl._undo) - n)
hsl.time.monotonic = real
orig = hp.write
hp.write = lambda *a, **k: (_ for _ in ()).throw(IndexError("no accents"))
told.clear()
check("an export that fails says so, not a crash (P-M8)", sl.export("pptx") == "" and any("Couldn't export" in x for x in told), told)
hp.write = orig

# ============================================================================================ the rest of the shared layer
fl = hs.Sheets(Path(docs) / "gone.hsheet")
gone = Path(docs) / "gone.hsheet"
gone.write_text(hs.write_hsheet([hs.blank_sheet("S")], 0))
fl._extra = gone
gone.unlink()
try:
    rows = fl.files
    check("a file gone from the list doesn't break it (D-M1)", isinstance(rows, list))
except Exception as err:                                      # noqa: BLE001
    check("a file gone from the list doesn't break it (D-M1)", False, repr(err))
lo = Path(tempfile.mkdtemp(prefix="huginn-office-")) / "x.docx"
lo.write_text("x")
ho.Bridge.done(lo)
check("LibreOffice's copy in /tmp is taken away (D-L1)", not lo.parent.exists())
old = Path(docs) / "old.txt"
old.write_text("x")
then = time.time() - 400 * 86400
os.utime(old, (then, then))
check("a file from another year says the year (D-P1)", ", 20" in ho.when(old), ho.when(old))

print(f"{ok} passed, {fail} failed")
QGuiApplication.clipboard().clear()
os.chmod(docs, 0o755)
shutil.rmtree(home, ignore_errors=True)
sys.exit(1 if fail else 0)
