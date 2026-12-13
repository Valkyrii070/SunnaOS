"""Writer DOCX table borders through import, native HTML storage and export."""
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZipFile

if hasattr(os, "geteuid") and os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")
sys.path.insert(0, str(root.resolve() / "apps"))

from PySide6.QtGui import QGuiApplication, QTextDocument, QTextTable

from huginn_docx import W, document_to_docx, docx_to_html


def read_table(path):
    html, setup, _ = docx_to_html(path)
    doc = QTextDocument()
    doc.setHtml(html)
    return doc, setup


def check_table(doc, bordered):
    table, = doc.rootFrame().childFrames()
    assert isinstance(table, QTextTable)
    assert (table.format().border() > 0) == bordered
    assert (table.rows(), table.columns()) == (2, 2)
    assert table.cellAt(0, 0).columnSpan() == 2
    assert table.cellAt(0, 0).firstCursorPosition().block().text() == "Merged title"
    assert table.cellAt(1, 0).firstCursorPosition().block().text() == "Left"
    assert table.cellAt(1, 1).firstCursorPosition().block().text() == "Right"


app = QGuiApplication([])
grid_style = '<w:tblStyle w:val="TableGrid"/>'
edges = ("top", "left", "bottom", "right", "insideH", "insideV")
no_borders = "<w:tblBorders>" + "".join(f'<w:{edge} w:val="nil"/>' for edge in edges) + "</w:tblBorders>"
cases = (
    ("plain", "", False),
    ("explicit", grid_style + no_borders, False),
    ("logical-edges", grid_style + no_borders.replace("w:left", "w:start").replace("w:right", "w:end").replace('"nil"', '"none"'), False),
    ("grid", grid_style, True),
    ("direct-grid", no_borders.replace('w:val="nil"', 'w:val="single" w:sz="4"'), True),
)

with TemporaryDirectory(prefix="writer-borders-") as tmp:
    for name, properties, bordered in cases:
        source = Path(tmp) / f"{name}.docx"
        with ZipFile(source, "w") as z:
            z.writestr("word/document.xml", f'''<w:document xmlns:w="{W}"><w:body><w:tbl>
                <w:tblPr>{properties}</w:tblPr>
                <w:tblGrid><w:gridCol w:w="2400"/><w:gridCol w:w="2400"/></w:tblGrid>
                <w:tr><w:tc><w:tcPr><w:gridSpan w:val="2"/></w:tcPr><w:p><w:r><w:t>Merged title</w:t></w:r></w:p></w:tc></w:tr>
                <w:tr><w:tc><w:p><w:r><w:t>Left</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Right</w:t></w:r></w:p></w:tc></w:tr>
                </w:tbl></w:body></w:document>''')

        doc, setup = read_table(source)
        check_table(doc, bordered)
        reopened = QTextDocument()
        reopened.setHtml(doc.toHtml())
        check_table(reopened, bordered)

        exported = Path(tmp) / f"{name}-export.docx"
        document_to_docx(reopened, setup, exported)
        with ZipFile(exported) as z:
            document = ET.fromstring(z.read("word/document.xml"))
        ns = {"w": W}
        table_properties = document.find(".//w:tblPr", ns)
        if bordered:
            assert table_properties.find("w:tblStyle", ns).get(f"{{{W}}}val") == "TableGrid"
        else:
            for edge in edges:
                border = table_properties.find(f"w:tblBorders/w:{edge}", ns)
                assert border is not None and border.get(f"{{{W}}}val") == "nil"
        round_tripped, _ = read_table(exported)
        check_table(round_tripped, bordered)

print("PASS: Writer DOCX borderless and grid tables survive a round trip")
