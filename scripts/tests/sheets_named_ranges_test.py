"""Sheets: named ranges (backlog item 46). Names work in formulas (scope and case as Excel has them), come in from
Excel files and go back out, follow cut cells and inserted rows, go to #REF! when their cells are overwritten, are
undone in one step, and bad names are refused.
    python3 sheets_named_ranges_test.py <kit root>"""
import os
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = sys.argv[1] if len(sys.argv) > 1 else "."
if os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")
sys.path[:0] = [ROOT + "/apps", ROOT + "/shell"]
from PySide6.QtGui import QGuiApplication

ok = fail = 0


def check(what, actual, expected):
    global ok, fail
    if actual == expected:
        ok += 1
    else:
        fail += 1
        print("FAIL", what, repr(actual), "!=", repr(expected))


S_NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
PK = "http://schemas.openxmlformats.org/package/2006/relationships"
OD = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def excel_file(path: Path) -> Path:
    """A small workbook made the way Excel writes one, with three defined names: a plain one, one for sheet S only,
    and a formula one Sheets can't work out."""
    rows = ('<row r="1"><c r="A1"><v>10</v></c><c r="B1"><v>0.5</v></c><c r="C1"><f>SUM(Sales)*Rate</f><v>30</v></c>'
            '<c r="D1"><f>SUM(Moving)</f><v>60</v></c></row><row r="2"><c r="A2"><v>20</v></c></row><row r="3"><c r="A3"><v>30</v></c></row>')
    names = ('<definedNames><definedName name="Sales">S!$A$1:$A$3</definedName><definedName name="Rate" localSheetId="0">S!$B$1</definedName>'
             '<definedName name="Moving">OFFSET(S!$A$1,0,0,COUNTA(S!$A:$A),1)</definedName>'
             '<definedName name="_xlnm.Print_Area" localSheetId="0">S!$A$1:$D$3</definedName></definedNames>')
    parts = {"xl/workbook.xml": f'<?xml version="1.0"?><workbook {S_NS}><sheets><sheet name="S" sheetId="1" r:id="rId1"/>'
                                f'<sheet name="T" sheetId="2" r:id="rId2"/></sheets>{names}</workbook>',
             "xl/_rels/workbook.xml.rels": f'<?xml version="1.0"?><Relationships xmlns="{PK}"><Relationship Id="rId1" Type="{OD}/worksheet" Target="worksheets/sheet1.xml"/>'
                                           f'<Relationship Id="rId2" Type="{OD}/worksheet" Target="worksheets/sheet2.xml"/></Relationships>',
             "xl/worksheets/sheet1.xml": f'<?xml version="1.0"?><worksheet {S_NS}><sheetData>{rows}</sheetData></worksheet>',
             "xl/worksheets/sheet2.xml": f'<?xml version="1.0"?><worksheet {S_NS}><sheetData><row r="1"><c r="A1"><f>Rate</f><v>0</v></c></row></sheetData></worksheet>'}
    with zipfile.ZipFile(path, "w") as z:
        for name, data in parts.items():
            z.writestr(name, data)
    return path


with tempfile.TemporaryDirectory(prefix="sheets-names-") as home:
    os.environ.update(HOME=home, QT_QPA_PLATFORM="offscreen")
    app = QGuiApplication([])
    import huginn_sheet_engine as se
    import huginn_sheets as hs
    import huginn_xlsx as xlsx

    # ---------------------------------------------------------------- the engine: names in formulas, scope and case
    book = se.Book()
    book.sheets = [hs.blank_sheet("Data"), hs.blank_sheet("Other")]
    raw = book.sheets[0]["raw"]
    raw.update({(0, 0): "1", (1, 0): "2", (2, 0): "3", (1, 1): "10"})
    book.names = getattr(book, "names", [])
    book.names += [{"name": "Sales", "ref": "Data!$A$1:$A$3", "scope": None}, {"name": "Rate", "ref": "Data!$A$2", "scope": None},
                   {"name": "Rate", "ref": "Data!$A$3", "scope": "Other"}]
    raw.update({(0, 2): "=SUM(Sales)", (1, 2): "=Rate*B2", (2, 2): "=sum(sALES)", (3, 2): "=Nobody*2", (4, 2): "=Sales"})
    book.sheets[1]["raw"][(0, 0)] = "=Rate"
    check("=SUM(Sales) adds the named range", book.value(0, 0, 2), 6.0)
    check("=Rate*B2 uses a named cell", book.value(0, 1, 2), 20.0)
    check("names aren't case-sensitive", book.value(0, 2, 2), 6.0)
    check("an unknown name stays #NAME?", book.value(0, 3, 2), se.Err("#NAME?"))
    check("a sheet's own name wins over the workbook's", book.value(1, 0, 0), 3.0)
    for good in ("Sales", "_tax", "Q1.total", "Tax_2024b", "ABCD1"):
        check(f"{good} is a fine name", se.valid_name(good), True)
    for bad in ("A1", "tax2024", "1st", "my name", "TRUE", "R1C1", "R", "c", "a-b", "", "x" * 256):
        check(f"{bad!r} is refused as a name", se.valid_name(bad), False)

    # ---------------------------------------------------------------- Excel in: kept, worked out, only the formula name reported
    names = []
    sheets, dropped = xlsx.read(excel_file(Path(home) / "in.xlsx"), names)
    check("plain names and the formula name kept; Excel's own (print area) not",
          sorted((n["name"], n["ref"], n["scope"]) for n in names),
          [("Moving", "OFFSET(S!$A$1,0,0,COUNTA(S!$A:$A),1)", None), ("Rate", "S!$B$1", "S"), ("Sales", "S!$A$1:$A$3", None)])
    check("plain names aren't reported as dropped", [d for d in dropped if "Sales" in d or "Rate" in d or "named range" in d], [])
    check("only the formula name is reported", any("Moving" in d for d in dropped), True)
    xb = se.Book()
    xb.sheets, xb.names = sheets, names
    check("an Excel name works out in Sheets", xb.value(0, 0, 2), 30.0)
    check("a formula name shows Excel's last result", xb.value(0, 0, 3), 60.0)
    check("a name for sheet S only isn't seen from sheet T", xb.value(1, 0, 0), 0.0)     # (Excel's last value: #NAME? kept as 0)

    # ---------------------------------------------------------------- Excel out and back in
    out = Path(home) / "out.xlsx"
    xlsx.write(xb, out)
    again = []
    sheets2, dropped2 = xlsx.read(out, again)
    check("names round-trip through an Excel file", sorted((n["name"], n["ref"], n["scope"]) for n in again),
          sorted((n["name"], n["ref"], n["scope"]) for n in names))
    with zipfile.ZipFile(out) as z:
        wb = z.read("xl/workbook.xml").decode()
    check("the formula name is written back unchanged", "OFFSET(S!$A$1,0,0,COUNTA(S!$A:$A),1)</definedName>" in wb, True)

    # ---------------------------------------------------------------- Sheets' own format, and older files
    kept = []
    shs, _ = hs.read_hsheet(hs.write_hsheet(sheets, 0, names), kept)
    check("names are saved in Sheets' own files", kept, names)
    old = []
    check("a file from before names still opens", len(hs.read_hsheet(hs.write_hsheet(sheets, 0), old)[0]), 2)
    check("…with no names", old, [])

    # ---------------------------------------------------------------- the window's backend: make, refuse, use
    s = hs.Sheets(False)
    s.create()
    here = se.quote_sheet(s.sh["name"])
    for r, v in enumerate(("1", "2", "3")):
        s.put(r, 0, v)
    s.put(0, 1, "7")
    check("a name is made for a range", s.addName("Sales", "A1:A3", ""), "")
    check("…and kept with its sheet, fixed with $", s.definedNames[0]["ref"], f"{here}!$A$1:$A$3")
    check("a name like a cell is refused", s.addName("B2", "A1", "") != "", True)
    check("a name with a space is refused", s.addName("my sales", "A1", "") != "", True)
    check("the same name twice (any case) is refused", s.addName("SALES", "A1", "") != "", True)
    check("a reference that isn't one is refused", s.addName("Elsewhere", "Nowhere!A1", "") != "", True)
    check("refused names weren't made", len(s.definedNames), 1)
    s.put(0, 2, "=SUM(Sales)")
    check("a formula uses the name", s.shown(0, 2), "6")
    check("the name box names the selection", s.nameBox("Spot", 0, 1, 0, 1), [])
    check("the name box goes to a name", s.nameBox("sales", 5, 5, 5, 5), [0, 0, 2, 0])
    s.put(1, 2, "=Spot*2")
    check("a name made in the name box works", s.shown(1, 2), "14")

    # ---------------------------------------------------------------- cut and paste: names follow; overwritten -> #REF!
    s.paste(4, 4, 4, 4, s.copy(0, 0, 2, 0, True))
    refs = {n["name"]: n["ref"] for n in s.definedNames}
    check("a name follows its cut cells", refs["Sales"], f"{here}!$E$5:$E$7")
    check("…and the formula still adds them", s.shown(0, 2), "6")
    s.undo()
    refs = {n["name"]: n["ref"] for n in s.definedNames}
    check("one undo puts the name back", (refs["Sales"], s.raw(0, 0)), (f"{here}!$A$1:$A$3", "1"))
    s.put(5, 0, "100")
    s.paste(0, 1, 0, 1, s.copy(5, 0, 5, 0, True))
    refs = {n["name"]: n["ref"] for n in s.definedNames}
    check("a name whose cell is pasted over becomes #REF!", refs["Spot"], "#REF!")
    check("…and so does a formula using it", s.shown(1, 2), "#REF!")
    s.undo()
    check("undo brings the name back", {n["name"]: n["ref"] for n in s.definedNames}["Spot"], f"{here}!$B$1")

    # ---------------------------------------------------------------- rows put in, renaming, deleting
    s.insert("r", 0, 2)
    check("rows put in above move the name", {n["name"]: n["ref"] for n in s.definedNames}["Sales"], f"{here}!$A$3:$A$5")
    s.undo()
    check("renaming a name", s.renameName("Sales", "", "Takings"), "")
    check("…changes the formulas that use it", s.raw(0, 2), "=SUM(Takings)")
    check("renaming to a bad name is refused", s.renameName("Takings", "", "A1") != "", True)
    s.renameSheet(0, "Shop")
    check("a renamed sheet's names follow", {n["name"]: n["ref"] for n in s.definedNames}["Takings"], "Shop!$A$1:$A$3")
    s.removeName("Takings", "")
    check("a deleted name leaves #NAME?", s.shown(0, 2), "#NAME?")
    s.undo()
    check("undo brings a deleted name back", s.shown(0, 2), "6")

    # ---------------------------------------------------------------- opening an Excel file in the window, saving it back
    s.open(str(excel_file(Path(home) / "Documents" / "named.xlsx") if (Path(home) / "Documents").is_dir()
               else excel_file(Path(home) / "named.xlsx")))
    check("the window opens an Excel file's names", sorted(n["name"] for n in s.definedNames), ["Moving", "Rate", "Sales"])
    check("…and works them out", s.shown(0, 2), "30")
    s.put(3, 1, "x")
    check("it saves", s.save(), True)
    back = []
    xlsx.read(s._path if s._path.suffix == ".xlsx" else Path(home) / "named.xlsx", back)
    check("the saved Excel file keeps its names", sorted(n["name"] for n in back), ["Moving", "Rate", "Sales"])

print(f"{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
