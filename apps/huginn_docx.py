"""Word documents (.docx) in and out for Huginn Writer, with Python's standard library and Qt's text document.

Out: a QTextDocument is walked paragraph by paragraph and table by table and written as WordprocessingML: styles
(Title, Heading 1-3, Quote, Code), runs (font, size, bold, italic, underline, strike, raised and lowered, colour,
shading), links, pictures (inline, embedded), lists with levels (bullets, numbers, checklists), tables (with merged
cells and a shaded header row), page breaks, line spacing and indents, and the page itself (size, orientation,
margins, header, footer, page numbers as fields).

In: the same things the other way, into HTML Qt reads, plus a plain-language list of what didn't come across.
"""
import base64
import html
import re
import zipfile

from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from PySide6.QtCore import Qt, QUrl

import huginn_ooxml as ooxml
import huginn_review as rv
from PySide6.QtGui import QFont, QTextBlockFormat, QTextCharFormat, QTextDocument, QTextFormat, QTextFrameFormat, QTextListFormat

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
PIC = "http://schemas.openxmlformats.org/drawingml/2006/picture"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
WPS = "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
MAX_PART = 64 * 1024 * 1024
TWIP_PX = 15          # 1 px (1/96 in) is 15 twips (1/1440 in)
EMU_PX = 9525         # and 9525 EMU
TABLE_EDGES = ("top", "left", "bottom", "right", "insideH", "insideV")
NO_BORDER = ("nil", "none")
PAPERS_MM = {"letter": (215.9, 279.4), "a4": (210.0, 297.0), "legal": (215.9, 355.6), "a5": (148.0, 210.0)}
HIGHLIGHT = {"yellow": "FFFF00", "green": "00FF00", "cyan": "00FFFF", "magenta": "FF00FF", "blue": "0000FF", "red": "FF0000",
             "darkBlue": "000080", "darkCyan": "008080", "darkGreen": "008000", "darkMagenta": "800080", "darkRed": "800000",
             "darkYellow": "808000", "darkGray": "808080", "lightGray": "C0C0C0", "black": "000000", "white": "FFFFFF"}


class ConvertError(Exception):
    pass


def _q(tag: str, ns: str = W) -> str:
    return f"{{{ns}}}{tag}"


def _attr(s: str) -> str:
    return escape(s, {'"': "&quot;"})


# ================================================================================================ writing
STYLES_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="%(W)s">
<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="%(font)s" w:hAnsi="%(font)s" w:eastAsia="%(font)s" w:cs="%(font)s"/><w:sz w:val="22"/><w:szCs w:val="22"/><w:lang w:val="%(lang)s"/></w:rPr></w:rPrDefault>
<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="264" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>
<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:pPr><w:spacing w:before="90" w:after="150"/></w:pPr><w:rPr><w:b/><w:sz w:val="52"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:spacing w:before="270" w:after="90"/><w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:b/><w:sz w:val="36"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:spacing w:before="210" w:after="60"/><w:outlineLvl w:val="1"/></w:pPr><w:rPr><w:b/><w:sz w:val="28"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading3"><w:name w:val="heading 3"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:spacing w:before="180" w:after="60"/><w:outlineLvl w:val="2"/></w:pPr><w:rPr><w:b/><w:sz w:val="24"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Quote"><w:name w:val="Quote"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:pPr><w:ind w:left="540" w:right="540"/></w:pPr><w:rPr><w:i/><w:color w:val="4B5563"/><w:sz w:val="24"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="HuginnCode"><w:name w:val="Code"/><w:basedOn w:val="Normal"/><w:qFormat/><w:pPr><w:shd w:val="clear" w:color="auto" w:fill="F1F3F5"/><w:spacing w:before="30" w:after="30" w:line="240" w:lineRule="auto"/></w:pPr><w:rPr><w:rFonts w:ascii="JetBrains Mono" w:hAnsi="JetBrains Mono" w:cs="JetBrains Mono"/><w:sz w:val="20"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="ListParagraph"><w:name w:val="List Paragraph"/><w:basedOn w:val="Normal"/><w:qFormat/><w:pPr><w:spacing w:after="40"/><w:contextualSpacing/></w:pPr></w:style>
<w:style w:type="paragraph" w:styleId="Header"><w:name w:val="header"/><w:basedOn w:val="Normal"/><w:rPr><w:color w:val="5F6670"/><w:sz w:val="18"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Footer"><w:name w:val="footer"/><w:basedOn w:val="Normal"/><w:rPr><w:color w:val="5F6670"/><w:sz w:val="18"/></w:rPr></w:style>
<w:style w:type="character" w:styleId="Hyperlink"><w:name w:val="Hyperlink"/><w:rPr><w:color w:val="2361AE"/><w:u w:val="single"/></w:rPr></w:style>
<w:style w:type="table" w:default="1" w:styleId="TableNormal"><w:name w:val="Normal Table"/><w:tblPr><w:tblCellMar><w:top w:w="0" w:type="dxa"/><w:left w:w="108" w:type="dxa"/><w:bottom w:w="0" w:type="dxa"/><w:right w:w="108" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style>
<w:style w:type="table" w:styleId="TableGrid"><w:name w:val="Table Grid"/><w:basedOn w:val="TableNormal"/><w:tblPr><w:tblBorders><w:top w:val="single" w:sz="4" w:space="0" w:color="9AA0A6"/><w:left w:val="single" w:sz="4" w:space="0" w:color="9AA0A6"/><w:bottom w:val="single" w:sz="4" w:space="0" w:color="9AA0A6"/><w:right w:val="single" w:sz="4" w:space="0" w:color="9AA0A6"/><w:insideH w:val="single" w:sz="4" w:space="0" w:color="9AA0A6"/><w:insideV w:val="single" w:sz="4" w:space="0" w:color="9AA0A6"/></w:tblBorders></w:tblPr></w:style>
<w:style w:type="paragraph" w:styleId="FootnoteText"><w:name w:val="footnote text"/><w:basedOn w:val="Normal"/><w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/></w:pPr><w:rPr><w:sz w:val="20"/><w:szCs w:val="20"/></w:rPr></w:style>
<w:style w:type="character" w:styleId="FootnoteReference"><w:name w:val="footnote reference"/><w:rPr><w:vertAlign w:val="superscript"/></w:rPr></w:style>
</w:styles>"""

BULLET_GLYPHS = ("•", "◦", "▪")
NUMBER_KINDS = (("decimal", "%{n}."), ("lowerLetter", "%{n}."), ("lowerRoman", "%{n}."))


def _numbering_xml(numbered_lists: int) -> str:
    lv_b = "".join(f'<w:lvl w:ilvl="{i}"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="{BULLET_GLYPHS[i % 3]}"/><w:lvlJc w:val="left"/>'
                   f'<w:pPr><w:ind w:left="{360 * (i + 1) + 360}" w:hanging="360"/></w:pPr></w:lvl>' for i in range(9))
    lv_n = "".join(f'<w:lvl w:ilvl="{i}"><w:start w:val="1"/><w:numFmt w:val="{NUMBER_KINDS[i % 3][0]}"/><w:lvlText w:val="%{i + 1}."/><w:lvlJc w:val="left"/>'
                   f'<w:pPr><w:ind w:left="{360 * (i + 1) + 360}" w:hanging="360"/></w:pPr></w:lvl>' for i in range(9))
    nums = '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>'
    for k in range(numbered_lists):                 # each numbered list starts again from 1
        nums += f'<w:num w:numId="{k + 2}"><w:abstractNumId w:val="1"/><w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/></w:lvlOverride></w:num>'
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:numbering xmlns:w="{W}">'
            f'<w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="hybridMultilevel"/>{lv_b}</w:abstractNum>'
            f'<w:abstractNum w:abstractNumId="1"><w:multiLevelType w:val="hybridMultilevel"/>{lv_n}</w:abstractNum>{nums}</w:numbering>')


class _Out:
    """What the writer collects on the way: pictures, links, numbered lists."""

    def __init__(self, doc: QTextDocument):
        self.doc = doc
        self.rels = []                 # (id, type, target, external)
        self.media = {}                # name -> bytes
        self.lists = {}                # QTextList key -> numId
        self.next_num = 2
        self.pic = self.lost = 0
        self.review = {"changes": {}, "notes": {}}
        self.note_starts, self.note_ends = {}, {}       # position -> [comment ids]
        self.footnotes, self.fn_ids = {}, {}           # Writer's footnotes (id -> text), and each one's number in Word

    def rel(self, kind: str, target: str, external: bool = False) -> str:
        rid = f"rId{len(self.rels) + 10}"
        self.rels.append((rid, kind, target, external))
        return rid


def _run_props(cf: QTextCharFormat, default_family: str) -> str:
    out = []
    fams = cf.fontFamilies() if cf.hasProperty(QTextFormat.FontFamilies) else []
    fam = str(fams[0]) if fams else ""
    if fam and fam != default_family:
        out.append(f'<w:rFonts w:ascii="{_attr(fam)}" w:hAnsi="{_attr(fam)}" w:cs="{_attr(fam)}"/>')
    if cf.hasProperty(QTextFormat.FontWeight) and cf.fontWeight() >= QFont.DemiBold:
        out.append("<w:b/>")
    if cf.fontItalic():
        out.append("<w:i/>")
    if cf.hasProperty(QTextFormat.FontCapitalization):
        cap = cf.fontCapitalization()
        if cap == QFont.AllUppercase:
            out.append("<w:caps/>")
        elif cap == QFont.SmallCaps:
            out.append("<w:smallCaps/>")
    if cf.fontStrikeOut():
        out.append("<w:strike/>")
    if cf.foreground().style() != Qt.NoBrush:
        c = cf.foreground().color().name()[1:].upper()
        if c != "15181C":
            out.append(f'<w:color w:val="{c}"/>')
    if cf.fontPointSize() and abs(cf.fontPointSize() - 11) > 0.01:
        out.append(f'<w:sz w:val="{int(round(cf.fontPointSize() * 2))}"/><w:szCs w:val="{int(round(cf.fontPointSize() * 2))}"/>')
    if cf.fontUnderline() and not cf.isAnchor():
        out.append('<w:u w:val="single"/>')
    bg = cf.background()
    if bg.style() != Qt.NoBrush and bg.color().alpha() > 0:
        out.append(f'<w:shd w:val="clear" w:color="auto" w:fill="{bg.color().name()[1:].upper()}"/>')
    va = cf.verticalAlignment()
    if va == QTextCharFormat.AlignSuperScript:
        out.append('<w:vertAlign w:val="superscript"/>')
    elif va == QTextCharFormat.AlignSubScript:
        out.append('<w:vertAlign w:val="subscript"/>')
    if cf.isAnchor():
        out.insert(0, '<w:rStyle w:val="Hyperlink"/>')
    return f"<w:rPr>{''.join(out)}</w:rPr>" if out else ""


def _text_runs(text: str, rpr: str) -> str:
    out = []
    for k, piece in enumerate(re.split(r"(\t| |\n)", text)):
        if piece == "\t":
            out.append(f"<w:r>{rpr}<w:tab/></w:r>")
        elif piece in (" ", "\n"):
            out.append(f"<w:r>{rpr}<w:br/></w:r>")
        elif piece:
            out.append(f'<w:r>{rpr}<w:t xml:space="preserve">{escape(piece)}</w:t></w:r>')
    return "".join(out)


def _picture(o: _Out, name: str, w: float, h: float, side: str = "") -> str:
    """A picture as Word's drawing: in line with the text, or (side "left"/"right") beside it, text wrapping round
    it (Word's "Square")."""
    data, ext = None, "png"
    if name.startswith("data:"):
        m = re.match(r"data:image/([a-z0-9+.-]+);base64,(.*)", name, re.S)
        if m:
            try:
                data = base64.b64decode(m.group(2))
            except ValueError:
                data = None
    else:
        path = QUrl(name).toLocalFile() if name.startswith("file:") else name
        try:
            data = Path(path).read_bytes()
        except OSError:
            data = None
    if data:
        # in a kind Word shows, by what the bytes are (an SVG was stored as "image.png", which Word can't open)
        ext, data = _web_picture(data)
        ext = {"jpeg": "jpeg", "png": "png", "gif": "gif"}.get(ext, "")
    if not data or not ext:
        o.lost += 1                                           # (said after the export: it used to be left out silently)
        return ""
    if not (w and h):
        img = o.doc.resource(QTextDocument.ImageResource, QUrl(name))
        w, h = (img.width(), img.height()) if img is not None and hasattr(img, "width") else (200, 150)
    o.pic += 1
    fname = f"image{o.pic}.{ext}"
    o.media[fname] = data
    rid = o.rel(f"{REL}/image", f"media/{fname}")
    cx, cy = int(w * EMU_PX), int(h * EMU_PX)
    graphic = (f'<wp:docPr id="{o.pic}" name="Picture {o.pic}"/><wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>'
               f'<a:graphic><a:graphicData uri="{PIC}"><pic:pic><pic:nvPicPr><pic:cNvPr id="{o.pic}" name="{fname}"/><pic:cNvPicPr/></pic:nvPicPr>'
               f'<pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
               f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
               f'</pic:pic></a:graphicData></a:graphic>')
    if side in ("left", "right"):
        gap = 114300                                        # 0.125 in between the picture and the text
        return (f'<w:r><w:drawing><wp:anchor distT="0" distB="0" distL="{gap}" distR="{gap}" simplePos="0" relativeHeight="{251658240 + o.pic}" '
                f'behindDoc="0" locked="0" layoutInCell="1" allowOverlap="1"><wp:simplePos x="0" y="0"/>'
                f'<wp:positionH relativeFrom="column"><wp:align>{side}</wp:align></wp:positionH>'
                f'<wp:positionV relativeFrom="paragraph"><wp:posOffset>0</wp:posOffset></wp:positionV>'
                f'<wp:extent cx="{cx}" cy="{cy}"/><wp:effectExtent l="0" t="0" r="0" b="0"/><wp:wrapSquare wrapText="bothSides"/>'
                f'{graphic}</wp:anchor></w:drawing></w:r>')
    return (f'<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="{cx}" cy="{cy}"/>'
            f'{graphic}</wp:inline></w:drawing></w:r>')


def _paragraph(o: _Out, block, default_family: str, in_cell: bool = False) -> str:
    bf = block.blockFormat()
    ppr = []
    level = bf.headingLevel()
    lst = block.textList()
    check = bf.marker() != QTextBlockFormat.MarkerType.NoMarker
    style = {1: "Title", 2: "Heading1", 3: "Heading2", 4: "Heading3"}.get(level)
    if not style and bf.leftMargin() == 36 and bf.rightMargin() == 36:
        style = "Quote"
    first = block.begin()
    if not style and bf.background().style() != Qt.NoBrush and not first.atEnd() and first.fragment().charFormat().fontFixedPitch():
        style = "HuginnCode"
    if not style and lst is not None:
        style = "ListParagraph"
    if style:
        ppr.append(f'<w:pStyle w:val="{style}"/>')
    if bf.pageBreakPolicy() & QTextFormat.PageBreak_AlwaysBefore:
        ppr.append("<w:pageBreakBefore/>")
    if lst is not None and not check:
        lf = lst.format()
        numbered = lf.style() in (QTextListFormat.ListDecimal, QTextListFormat.ListLowerAlpha, QTextListFormat.ListUpperAlpha,
                                  QTextListFormat.ListLowerRoman, QTextListFormat.ListUpperRoman)
        if numbered:
            key = lst.item(0).position() if lst.count() else 0
            if key not in o.lists:
                o.lists[key] = o.next_num
                o.next_num += 1
            num = o.lists[key]
        else:
            num = 1
        ppr.append(f'<w:numPr><w:ilvl w:val="{max(0, min(8, lf.indent() - 1))}"/><w:numId w:val="{num}"/></w:numPr>')
    sp = []
    if bf.hasProperty(QTextFormat.BlockTopMargin) and not style:
        sp.append(f'w:before="{int(bf.topMargin() * TWIP_PX)}"')
    if bf.hasProperty(QTextFormat.BlockBottomMargin) and not style:
        sp.append(f'w:after="{int(bf.bottomMargin() * TWIP_PX)}"')
    if bf.lineHeightType() == 1 and bf.lineHeight():
        sp.append(f'w:line="{int(round(240 * bf.lineHeight() / 100))}" w:lineRule="auto"')
    if sp:
        ppr.append(f"<w:spacing {' '.join(sp)}/>")
    if style not in ("Quote",) and lst is None and (bf.leftMargin() or bf.indent() or bf.textIndent() or bf.rightMargin()):
        left = bf.leftMargin() + bf.indent() * 40
        ind = f'w:left="{int(left * TWIP_PX)}"'
        if bf.rightMargin():
            ind += f' w:right="{int(bf.rightMargin() * TWIP_PX)}"'
        if bf.textIndent():
            ind += f' w:firstLine="{int(bf.textIndent() * TWIP_PX)}"' if bf.textIndent() > 0 else f' w:hanging="{int(-bf.textIndent() * TWIP_PX)}"'
        ppr.append(f"<w:ind {ind}/>")
    al = bf.alignment()
    jc = "center" if al & Qt.AlignHCenter else "right" if al & Qt.AlignRight else "both" if al & Qt.AlignJustify else ""
    if jc:
        ppr.append(f'<w:jc w:val="{jc}"/>')
    runs = []
    if check:
        runs.append(_text_runs("☒ " if bf.marker() == QTextBlockFormat.MarkerType.Checked else "☐ ", ""))
        if lst is not None:
            ppr.append(f'<w:ind w:left="{360 * lst.format().indent() + 360}"/>')
    it = block.begin()
    link_open, link_xml = None, []
    while not it.atEnd():
        frag = it.fragment()
        it += 1
        if not frag.isValid():
            continue
        cf = frag.charFormat()
        if cf.isImageFormat():
            imf = cf.toImageFormat()
            side = ""
            holder = o.doc.objectForFormat(imf)              # an <img style="float: …">: Qt ties a floating frame to it
            if holder is not None:
                pos = holder.format().toFrameFormat().position()
                side = "left" if pos == QTextFrameFormat.FloatLeft else "right" if pos == QTextFrameFormat.FloatRight else ""
            for _ in frag.text():
                runs.append(_picture(o, imf.name(), imf.width(), imf.height(), side))
            continue
        fn = cf.anchorHref() if cf.isAnchor() else ""
        if fn.startswith("#fn-"):                       # a footnote's mark: Word numbers it itself
            if link_open is not None:
                runs.append("".join(link_xml) + "</w:hyperlink>")
                link_open, link_xml = None, []
            ident = fn[4:]
            if ident in o.footnotes and ident not in o.fn_ids:
                o.fn_ids[ident] = len(o.fn_ids) + 1
                runs.append(f'<w:r><w:rPr><w:rStyle w:val="FootnoteReference"/><w:vertAlign w:val="superscript"/></w:rPr><w:footnoteReference w:id="{o.fn_ids[ident]}"/></w:r>')
            continue
        marks = rv.parse(cf.toolTip())
        if marks:                                       # the text's own look, without the review's colours
            plain = cf
            for kind in rv.KINDS:
                plain = rv.without_mark(plain, kind)
            rpr = _run_props(plain, default_family)
        else:
            rpr = _run_props(cf, default_family)
        piece = _text_runs(frag.text(), rpr)
        if "del" in marks or "ins" in marks:
            kind = "del" if "del" in marks else "ins"
            ident = marks[kind][0]
            info = o.review["changes"].get(ident, {})
            if kind == "del":
                piece = piece.replace("<w:t ", "<w:delText ").replace("</w:t>", "</w:delText>")
            piece = f'<w:{kind} w:id="{ident}" w:author="{_attr(info.get("by") or "Sunna Writer")}"{_word_date(info.get("when", 0))}>{piece}</w:{kind}>'
        start, end = frag.position(), frag.position() + frag.length()
        piece = ("".join(f'<w:commentRangeStart w:id="{i}"/>' for i in o.note_starts.get(start, [])) + piece
                 + "".join(f'<w:commentRangeEnd w:id="{i}"/><w:r><w:commentReference w:id="{i}"/></w:r>' for i in o.note_ends.get(end, [])))
        href = cf.anchorHref() if cf.isAnchor() else ""
        if href:
            if link_open != href:
                if link_open is not None:
                    runs.append("".join(link_xml) + "</w:hyperlink>")
                rid = o.rel(f"{REL}/hyperlink", href, external=True)
                link_open, link_xml = href, [f'<w:hyperlink r:id="{rid}">']
            link_xml.append(piece)
            continue
        if link_open is not None:
            runs.append("".join(link_xml) + "</w:hyperlink>")
            link_open, link_xml = None, []
        runs.append(piece)
    if link_open is not None:
        runs.append("".join(link_xml) + "</w:hyperlink>")
    return f"<w:p><w:pPr>{''.join(ppr)}</w:pPr>{''.join(runs)}</w:p>"


def _frame_body(o: _Out, frame, default_family: str, content_px: float) -> str:
    out = []
    it = frame.begin()
    while not it.atEnd():
        child = it.currentFrame()
        if child is not None:
            table = _as_table(o.doc, child)
            out.append(_table(o, table, default_family, content_px) if table is not None else _frame_body(o, child, default_family, content_px))
        else:
            block = it.currentBlock()
            if block.isValid():
                out.append(_paragraph(o, block, default_family))
        it += 1
    return "".join(out)


def _as_table(doc, frame):
    from PySide6.QtGui import QTextCursor
    c = QTextCursor(doc)
    c.setPosition(frame.firstPosition())
    t = c.currentTable()
    return t if t is not None and t.firstPosition() == frame.firstPosition() else None


def _table(o: _Out, t, default_family: str, content_px: float) -> str:
    rows, cols = t.rows(), t.columns()
    widths = []
    fmt = t.format()
    cons = fmt.columnWidthConstraints()
    total = int(content_px * TWIP_PX)
    for k in range(cols):
        share = cons[k].rawValue() / 100 if k < len(cons) and cons[k].type() == cons[k].Type.PercentageLength else 1 / cols
        widths.append(max(200, int(total * share)))
    bordered = fmt.border() > 0 and fmt.borderStyle() != QTextFrameFormat.BorderStyle_None
    style = '<w:tblStyle w:val="TableGrid"/>' if bordered else ""
    borders = "" if bordered else "<w:tblBorders>" + "".join(f'<w:{edge} w:val="nil"/>' for edge in TABLE_EDGES) + "</w:tblBorders>"
    out = [f'<w:tbl><w:tblPr>{style}<w:tblW w:w="5000" w:type="pct"/>{borders}<w:tblLook w:val="04A0" w:firstRow="1"/></w:tblPr>'
           f'<w:tblGrid>{"".join(f"<w:gridCol w:w=\"{w}\"/>" for w in widths)}</w:tblGrid>']
    for r in range(rows):
        out.append("<w:tr>")
        c = 0
        while c < cols:
            cell = t.cellAt(r, c)
            span = max(1, cell.columnSpan())
            tcpr = [f'<w:tcW w:w="{sum(widths[c:c + span])}" w:type="dxa"/>']
            if span > 1:
                tcpr.append(f'<w:gridSpan w:val="{span}"/>')
            if cell.rowSpan() > 1 or cell.row() != r:
                tcpr.append('<w:vMerge w:val="restart"/>' if cell.row() == r else "<w:vMerge/>")
            bg = cell.format().background()
            if bg.style() != Qt.NoBrush:
                tcpr.append(f'<w:shd w:val="clear" w:color="auto" w:fill="{bg.color().name()[1:].upper()}"/>')
            body = ""
            if cell.row() == r:
                it = cell.begin()
                while not it.atEnd():
                    child = it.currentFrame()
                    if child is not None:
                        inner = _as_table(o.doc, child)
                        body += _table(o, inner, default_family, content_px * sum(widths[c:c + span]) / max(1, total)) if inner else ""
                    elif it.currentBlock().isValid():
                        body += _paragraph(o, it.currentBlock(), default_family, in_cell=True)
                    it += 1
            out.append(f"<w:tc><w:tcPr>{''.join(tcpr)}</w:tcPr>{body or '<w:p/>'}</w:tc>")
            c += span
        out.append("</w:tr>")
    out.append("</w:tbl><w:p/>")      # Word wants a paragraph after a table
    return "".join(out)


def _band_xml(kind: str, text: str, number: str, title: str) -> str:
    """A header or footer part: its text (fields as Word fields) and the page number where it goes."""
    tag = "hdr" if kind == "header" else "ftr"
    style = "Header" if kind == "header" else "Footer"
    paras = []

    def with_fields(t: str, jc: str = "") -> str:
        runs = []
        for piece in re.split(r"(\{page\}|\{pages\}|\{title\}|\{date\})", t):
            if piece == "{page}":
                runs.append('<w:fldSimple w:instr=" PAGE "><w:r><w:t>1</w:t></w:r></w:fldSimple>')
            elif piece == "{pages}":
                runs.append('<w:fldSimple w:instr=" NUMPAGES "><w:r><w:t>1</w:t></w:r></w:fldSimple>')
            elif piece == "{date}":
                runs.append('<w:fldSimple w:instr=" DATE \\@ &quot;d MMMM yyyy&quot; "><w:r><w:t>date</w:t></w:r></w:fldSimple>')
            elif piece == "{title}":
                runs.append(f'<w:r><w:t xml:space="preserve">{escape(title)}</w:t></w:r>')
            elif piece:
                runs.append(f'<w:r><w:t xml:space="preserve">{escape(piece)}</w:t></w:r>')
        return f'<w:p><w:pPr><w:pStyle w:val="{style}"/>{f"<w:jc w:val=\"{jc}\"/>" if jc else ""}</w:pPr>{"".join(runs)}</w:p>'
    if text:
        paras.append(with_fields(text))
    if number:
        paras.append(with_fields("{page}", "center" if number == "bottom-center" else "right"))
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:{tag} xmlns:w="{W}" xmlns:r="{R}">'
            f'{"".join(paras) or f"<w:p><w:pPr><w:pStyle w:val=\"{style}\"/></w:pPr></w:p>"}</w:{tag}>')


def _thumbnail(doc: QTextDocument, w_mm: float, h_mm: float, margins) -> bytes:
    """The first page, 256 wide, as JPEG; b"" without a window system to draw with, or if anything goes wrong."""
    try:
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, QSizeF
        from PySide6.QtGui import QGuiApplication, QImage, QPainter
        if QGuiApplication.instance() is None or not isinstance(QGuiApplication.instance(), QGuiApplication):
            return b""
        px = lambda mm: mm / 25.4 * 96                    # noqa: E731
        top, right, bottom, left = margins
        page_w, page_h = px(w_mm), px(h_mm)
        copy = doc.clone()
        copy.setPageSize(QSizeF(-1, -1))
        copy.setTextWidth(page_w - px(left) - px(right))
        img = QImage(256, round(256 * page_h / page_w), QImage.Format.Format_RGB32)
        img.fill(0xFFFFFF)
        painter = QPainter(img)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        painter.scale(256 / page_w, 256 / page_w)
        painter.translate(px(left), px(top))
        copy.drawContents(painter, QRectF(0, 0, page_w - px(left) - px(right), page_h - px(top) - px(bottom)))
        painter.end()
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "JPEG", 85)
        return bytes(ba)
    except Exception:                                       # noqa: BLE001  (a file without a picture is still a file)
        return b""


def _word_date(when) -> str:
    """ w:date="…" for a change or comment that has a time; nothing for one that doesn't (1 Jan 1970 was made up)."""
    import datetime as _dt
    try:
        n = int(when or 0)
        return f' w:date="{_dt.datetime.fromtimestamp(n, _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}"' if n > 0 else ""
    except (OverflowError, OSError, ValueError, TypeError):
        return ""


def _comments_xml(notes: dict, ids) -> str:
    out = []
    for ident in ids:
        n = notes.get(str(ident))
        if not n:
            continue
        by = n.get("by") or "Sunna Writer"
        lines = (n.get("text") or "").split("\n")
        for r in n.get("replies") or []:
            more = (r.get("text") or "").split("\n")
            more[0] = (f"{r.get('by')}: " if r.get("by") else "") + more[0]
            lines += more
        body = [f'<w:p>{"<w:r><w:annotationRef/></w:r>" if k == 0 else ""}<w:r><w:t xml:space="preserve">{escape(line)}</w:t></w:r></w:p>'
                for k, line in enumerate(lines)]
        initials = "".join(w[0] for w in by.split()[:2]).upper() or "H"
        out.append(f'<w:comment w:id="{ident}" w:author="{_attr(by)}"{_word_date(n.get("when", 0))} w:initials="{_attr(initials)}">{"".join(body)}</w:comment>')
    return f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:comments xmlns:w="{W}">{"".join(out)}</w:comments>'


def _footnotes_xml(notes: dict, ids: dict) -> str:
    """Writer's footnotes as Word's footnotes part (with the separator lines Word draws above them)."""
    sep = '<w:p><w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/></w:pPr><w:r><w:%s/></w:r></w:p>'
    out = [f'<w:footnote w:type="separator" w:id="-1">{sep % "separator"}</w:footnote>',
           f'<w:footnote w:type="continuationSeparator" w:id="0">{sep % "continuationSeparator"}</w:footnote>']
    for ident, n in sorted(ids.items(), key=lambda kv: kv[1]):
        lines = (notes.get(ident) or "").split("\n") or [""]
        paras = []
        for k, line in enumerate(lines):
            mark = '<w:r><w:rPr><w:rStyle w:val="FootnoteReference"/><w:vertAlign w:val="superscript"/></w:rPr><w:footnoteRef/></w:r>' if k == 0 else ""
            text = _text_runs((" " if k == 0 else "") + line, '<w:rPr><w:sz w:val="20"/><w:szCs w:val="20"/></w:rPr>') if line or k == 0 else ""
            paras.append(f'<w:p><w:pPr><w:pStyle w:val="FootnoteText"/><w:spacing w:after="0" w:line="240" w:lineRule="auto"/></w:pPr>{mark}{text}</w:p>')
        out.append(f'<w:footnote w:id="{n}">{"".join(paras)}</w:footnote>')
    return f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:footnotes xmlns:w="{W}">{"".join(out)}</w:footnotes>'


def document_to_docx(doc: QTextDocument, setup: dict, path, title: str = "", review: dict = None, footnotes: dict = None) -> int:
    """Write a QTextDocument and Writer's page setup as a .docx (with its tracked changes and comments, from
    Writer's review: huginn_review, and its footnotes)."""
    o = _Out(doc)
    o.footnotes = dict(footnotes or {})
    if review:
        o.review = review
        for ident, (a, b) in rv.spans(doc, "note").items():
            if str(ident) in (review.get("notes") or {}):
                o.note_starts.setdefault(a, []).append(ident)
                o.note_ends.setdefault(b, []).append(ident)
    family = doc.defaultFont().family() or "Inter"
    w_mm, h_mm = PAPERS_MM.get(setup.get("paper"), PAPERS_MM["a4"])
    if setup.get("landscape"):
        w_mm, h_mm = h_mm, w_mm
    tw = lambda mm: int(round(mm / 25.4 * 1440))        # noqa: E731
    top, right, bottom, left = setup.get("margins", [25.4] * 4)
    content_px = (w_mm - left - right) / 25.4 * 96
    body = _frame_body(o, doc.rootFrame(), family, content_px)
    parts = {}
    sect = []
    numbers = setup.get("numbers", "none")
    head_text, foot_text = setup.get("header", ""), setup.get("footer", "")
    if head_text or numbers == "top-right":
        parts["word/header1.xml"] = _band_xml("header", head_text, "top-right" if numbers == "top-right" else "", title)
        sect.append(f'<w:headerReference w:type="default" r:id="{o.rel(f"{REL}/header", "header1.xml")}"/>')
    if foot_text or numbers.startswith("bottom"):
        parts["word/footer1.xml"] = _band_xml("footer", foot_text, numbers if numbers.startswith("bottom") else "", title)
        sect.append(f'<w:footerReference w:type="default" r:id="{o.rel(f"{REL}/footer", "footer1.xml")}"/>')
    orient = ' w:orient="landscape"' if setup.get("landscape") else ""
    sect.append(f'<w:pgSz w:w="{tw(w_mm)}" w:h="{tw(h_mm)}"{orient}/>')
    sect.append(f'<w:pgMar w:top="{tw(top)}" w:right="{tw(right)}" w:bottom="{tw(bottom)}" w:left="{tw(left)}" w:header="{tw(max(5, top / 2))}" '
                f'w:footer="{tw(max(5, bottom / 2))}" w:gutter="0"/>')
    if not setup.get("firstPage", True) and sect[:1] and "Reference" in sect[0]:
        sect.append("<w:titlePg/>")
    document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="{W}" xmlns:r="{R}" xmlns:wp="{WP}" xmlns:a="{A}" xmlns:pic="{PIC}">'
                f'<w:body>{body}<w:sectPr>{"".join(sect)}</w:sectPr></w:body></w:document>')
    lang = "en-US"
    try:
        from PySide6.QtCore import QLocale
        lang = QLocale.system().name().replace("_", "-") or "en-US"
    except Exception:                                       # noqa: BLE001
        pass
    parts["word/document.xml"] = document
    parts["word/styles.xml"] = STYLES_XML % {"W": W, "font": _attr(family), "lang": _attr(lang)}
    parts["word/numbering.xml"] = _numbering_xml(o.next_num - 2)
    noted = sorted({i for ids in o.note_starts.values() for i in ids})
    if noted:
        parts["word/comments.xml"] = _comments_xml(o.review.get("notes") or {}, noted)
        o.rel(f"{REL}/comments", "comments.xml")
    if o.fn_ids:
        parts["word/footnotes.xml"] = _footnotes_xml(o.footnotes, o.fn_ids)
        o.rel(f"{REL}/footnotes", "footnotes.xml")
    if (review or {}).get("track"):
        parts["word/settings.xml"] = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:settings xmlns:w="{W}"><w:trackRevisions/></w:settings>'
        o.rel(f"{REL}/settings", "settings.xml")
    rels = [f'<Relationship Id="rId1" Type="{REL}/styles" Target="styles.xml"/>', f'<Relationship Id="rId2" Type="{REL}/numbering" Target="numbering.xml"/>']
    for rid, kind, target, external in o.rels:
        rels.append(f'<Relationship Id="{rid}" Type="{kind}" Target="{_attr(target)}"{" TargetMode=\"External\"" if external else ""}/>')
    parts["word/_rels/document.xml.rels"] = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{PKG}">{"".join(rels)}</Relationships>'
    for name, data in o.media.items():
        parts[f"word/media/{name}"] = data
    overrides = ['<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>',
                 '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>',
                 '<Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/>',
                 '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>']
    if "word/comments.xml" in parts:
        overrides.append('<Override PartName="/word/comments.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"/>')
    if "word/footnotes.xml" in parts:
        overrides.append('<Override PartName="/word/footnotes.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml"/>')
    if "word/settings.xml" in parts:
        overrides.append('<Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/>')
    if "word/header1.xml" in parts:
        overrides.append('<Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>')
    if "word/footer1.xml" in parts:
        overrides.append('<Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>')
    parts["[Content_Types].xml"] = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                                    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                                    '<Default Extension="xml" ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/>'
                                    '<Default Extension="jpeg" ContentType="image/jpeg"/><Default Extension="gif" ContentType="image/gif"/>'
                                    + "".join(overrides) + "</Types>")
    parts["_rels/.rels"] = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{PKG}">'
                            f'<Relationship Id="rId1" Type="{REL}/officeDocument" Target="word/document.xml"/>'
                            f'<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/></Relationships>')
    thumb = _thumbnail(doc, w_mm, h_mm, (top, right, bottom, left))   # the first page, small, as Word keeps one when asked:
    if thumb:                                                         # file managers show it
        parts["docProps/thumbnail.jpeg"] = thumb
        parts["_rels/.rels"] = parts["_rels/.rels"].replace("</Relationships>", '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/thumbnail" Target="docProps/thumbnail.jpeg"/></Relationships>')
    parts["docProps/core.xml"] = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
                                  'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>' + escape(title) + '</dc:title><dc:creator>Sunna Writer</dc:creator></cp:coreProperties>')
    tmp = Path(str(path) + ".part")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for name, data in parts.items():
                info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_STORED if name.startswith("word/media/") else zipfile.ZIP_DEFLATED
                z.writestr(info, data if isinstance(data, bytes) else data.encode("utf-8"))
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return o.lost                                             # pictures that couldn't be read, so aren't in it


# ================================================================================================ reading
def _part(z, name: str):
    """A part as XML, from a SafeZip (huginn_ooxml): size, DOCTYPE and well-formedness checked there."""
    return z.xml(name)


def _num(v, default: int = 0) -> int:
    """A whole number from an attribute a file supplies (a non-number is the default, not a crash)."""
    try:
        return int(v)
    except (TypeError, ValueError):
        try:
            return int(float(v))
        except (TypeError, ValueError, OverflowError):
            return default


def _rels(z, part: str) -> dict:
    folder, _, name = part.rpartition("/")
    root = _part(z, f"{folder}/_rels/{name}.rels" if folder else f"_rels/{name}.rels")
    out = {}
    for rel in root if root is not None else []:
        target = rel.get("Target", "")
        if rel.get("TargetMode") == "External":
            out[rel.get("Id")] = (target, rel.get("Type", ""), True)
            continue
        pieces = (target.lstrip("/") if target.startswith("/") else f"{folder}/{target}").split("/")
        stack = []
        for piece in pieces:
            if piece == "..":
                if stack:
                    stack.pop()
            elif piece not in ("", "."):
                stack.append(piece)
        out[rel.get("Id")] = ("/".join(stack), rel.get("Type", ""), False)
    return out


def _val(el, tag: str, attr: str = "val"):
    x = el.find(_q(tag)) if el is not None else None
    return None if x is None else x.get(_q(attr))


def _on(el, tag: str) -> bool:
    x = el.find(_q(tag)) if el is not None else None
    return x is not None and x.get(_q("val"), "true") not in ("0", "false", "none")


def _plural(n: int, one: str, many: str = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def docx_to_html(path) -> tuple:
    """(html, setup, dropped): the document as HTML Qt reads (pictures inside), Writer's page setup, and a list of
    what didn't come across, in plain words. Anything wrong with the file is a ConvertError, said in plain words (a
    damaged part, a bad number in it or nesting thousands deep used to escape as a crash)."""
    try:
        return _docx_to_html(path)
    except ConvertError:
        raise
    except ooxml.Refused as err:
        raise ConvertError(str(err))
    except RecursionError:
        raise ConvertError("This Word file is nested too deeply to open.")
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError, zipfile.BadZipFile,
            RuntimeError, ET.ParseError, UnicodeError) as err:
        raise ConvertError(f"This Word file is damaged ({type(err).__name__}).")


def _web_picture(data: bytes) -> tuple:
    """A picture in a kind Writer shows: (kind, bytes). BMP, TIFF, WebP and the like are turned into PNG when Qt can
    read them; ("", b"") when it can't (a Windows metafile, say)."""
    kind = "jpeg" if data[:3] == b"\xff\xd8\xff" else "png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "gif" if data[:3] == b"GIF" else ""
    if kind:
        return kind, data
    try:
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        from PySide6.QtGui import QImageReader
        reader = QImageReader()
        buf = QBuffer()
        buf.setData(QByteArray(data))
        buf.open(QIODevice.ReadOnly)
        reader.setDevice(buf)
        size = reader.size()
        if not size.isValid() or size.width() * size.height() > 60_000_000:
            return "", b""
        img = reader.read()
        if img.isNull():
            return "", b""
        out = QBuffer()
        out.open(QIODevice.WriteOnly)
        img.save(out, "PNG")
        return "png", bytes(out.data())
    except Exception:                                         # noqa: BLE001  (no Qt here: the picture is reported)
        return "", b""


def _docx_to_html(path) -> tuple:
    with ooxml.SafeZip(path, "Word file", MAX_PART) as z:
        doc = _part(z, "word/document.xml")
        if doc is None:
            raise ConvertError("This doesn't look like a Word document.")
        styles = _part(z, "word/styles.xml")
        numbering = _part(z, "word/numbering.xml")
        rels = _rels(z, "word/document.xml")
        names = z.names
        uris = {}

        def media(target: str) -> str:
            """A picture as a data URI, made once however often it's used ("" when it can't be shown)."""
            if target in uris:
                return uris[target]
            uri = ""
            if target in names and 0 <= z.size(target) <= 40 * 1024 * 1024:
                kind, data = _web_picture(z.bytes(target, 40 * 1024 * 1024))
                if kind:
                    uri = f"data:image/{kind};base64," + base64.b64encode(data).decode()
            uris[target] = uri
            return uri

        reader = _Reader(doc, styles, numbering, rels, media)
        body = doc.find(_q("body"))
        if body is None:
            raise ConvertError("The Word document has no text body.")
        reader.read_comments(_part(z, "word/comments.xml") if "word/comments.xml" in names else None)
        reader.read_footnotes(_part(z, "word/footnotes.xml") if "word/footnotes.xml" in names else None, "w")
        reader.read_footnotes(_part(z, "word/endnotes.xml") if "word/endnotes.xml" in names else None, "e")
        markup = reader.body(body)
        setup, extra = reader.setup(body, z, names)
        settings = _part(z, "word/settings.xml") if "word/settings.xml" in names else None
        if settings is not None and settings.find(_q("trackRevisions")) is not None and _val(settings, "trackRevisions") not in ("0", "false"):
            reader.review["track"] = True
    head = '<meta charset="utf-8"/>'
    if reader.review["changes"] or reader.review["notes"] or reader.review.get("track"):
        import json as _json
        reader.review["next"] = reader.next_id
        head += f'<meta name="huginn-review" content="{html.escape(_json.dumps(reader.review), quote=True)}" />'
    if reader.fn_used:
        import json as _json
        notes = {k: reader.footnotes[k] for k in reader.fn_used}
        head += f'<meta name="huginn-footnotes" content="{html.escape(_json.dumps({"notes": notes, "next": len(notes) + 1}), quote=True)}" />'
    return "<html><head>" + head + "</head><body>" + markup + "</body></html>", setup, reader.dropped(doc, names) + extra


class _Reader:
    def __init__(self, doc, styles, numbering, rels, media):
        self.doc, self.rels, self.media = doc, rels, media
        self.style_kind = {}            # styleId -> title | h1 | h2 | h3 | quote | code | list
        self.style_rpr = {}             # styleId -> its run properties (font, size, bold...)
        self.style_based = {}
        self.pictures = self.anchored = self.boxes = 0
        self.hidden = self.inner_links = self.odd_links = self.lost_pictures = self.linked_pictures = 0
        self.deep_styles = set()
        self.pending_boxes = []                 # text boxes met in a paragraph: (inner html, width px, side)
        self.review, self.ids, self.next_id = {"next": 1, "changes": {}, "notes": {}}, {}, 1
        self.comments, self.open_notes = {}, []
        self.footnotes, self.fn_used = {}, []      # Word's footnotes and endnotes ("w<id>", "e<id>"), and those marked in the text, in order
        self.after = 8                 # px after a paragraph when it doesn't say (Word's default, from the styles below)
        if styles is not None:
            dflt = styles.find(f"{_q('docDefaults')}/{_q('pPrDefault')}/{_q('pPr')}/{_q('spacing')}")
            normal = next((st for st in styles.findall(_q("style")) if st.get(_q("default")) == "1" and st.get(_q("type")) == "paragraph"), None)
            nsp = normal.find(f"{_q('pPr')}/{_q('spacing')}") if normal is not None else None
            for sp in (dflt, nsp):
                if sp is not None and (sp.get(_q("after")) or "").isdigit():
                    self.after = round(int(sp.get(_q("after"))) / TWIP_PX)
            for st in styles.findall(_q("style")):
                sid = st.get(_q("styleId")) or ""
                name = (_val(st, "name") or sid).lower().replace(" ", "")
                kind = ""
                if name == "title":
                    kind = "title"
                elif re.fullmatch(r"heading([1-9])", name):
                    kind = "h" + str(min(3, int(name[-1])))
                    if int(name[-1]) > 3:
                        self.deep_styles.add(sid)
                elif "quote" in name:
                    kind = "quote"
                elif "code" in name or name in ("htmlpreformatted", "plaintext", "macrotext"):
                    kind = "code"
                lvl = st.find(f"{_q('pPr')}/{_q('outlineLvl')}")
                if not kind and lvl is not None and (lvl.get(_q("val")) or "").isdigit() and int(lvl.get(_q("val"))) < 3:
                    kind = "h" + str(int(lvl.get(_q("val"))) + 1)
                self.style_kind[sid] = kind
                self.style_rpr[sid] = st.find(_q("rPr"))
                self.style_based[sid] = _val(st, "basedOn") or ""
        # numId -> {level: numbered?}
        self.num = {}
        if numbering is not None:
            abstract = {}
            for an in numbering.findall(_q("abstractNum")):
                levels = {}
                for lvl in an.findall(_q("lvl")):
                    fmt = _val(lvl, "numFmt") or "bullet"
                    levels[min(8, max(0, _num(lvl.get(_q("ilvl"), "0"))))] = (fmt != "bullet" and fmt != "none", fmt)
                abstract[an.get(_q("abstractNumId"))] = levels
            for n in numbering.findall(_q("num")):
                self.num[n.get(_q("numId"))] = abstract.get(_val(n, "abstractNumId"), {})

    # ---- tracked changes and comments (Writer's own marks: huginn_review)
    def our_id(self, kind: str, word_id: str) -> int:
        key = (kind, word_id)
        if key not in self.ids:
            self.ids[key] = self.next_id
            self.next_id += 1
        return self.ids[key]

    @staticmethod
    def _when(text: str) -> int:
        import datetime as _dt
        try:
            return int(_dt.datetime.fromisoformat((text or "").replace("Z", "+00:00")).timestamp())
        except ValueError:
            return 0

    def change(self, el, kind: str) -> tuple:
        ident = self.our_id("change", el.get(_q("id")) or str(id(el)))
        self.review["changes"].setdefault(str(ident), {"by": el.get(_q("author")) or "", "when": self._when(el.get(_q("date")) or "")})
        return (kind, ident)

    def read_footnotes(self, part, prefix: str) -> None:
        """Word's footnotes (or endnotes, which become footnotes) by their ids: their text, a line for each paragraph."""
        if part is None:
            return
        for fn in part:
            if fn.get(_q("type")) in ("separator", "continuationSeparator", "continuationNotice"):
                continue
            paras = []
            for p in fn.iter(_q("p")):
                paras.append("".join(t.text or "" for t in p.iter(_q("t"))))
            self.footnotes[prefix + (fn.get(_q("id")) or "")] = "\n".join(paras).strip()

    def footnote_mark(self, prefix: str, word_id: str) -> str:
        ident = prefix + word_id
        if ident not in self.footnotes:
            return ""
        if ident not in self.fn_used:
            self.fn_used.append(ident)
        n = self.fn_used.index(ident) + 1
        return f'<a href="#fn-{_attr(ident)}"><span style="vertical-align:super">{n}</span></a>'

    def read_comments(self, part) -> None:
        if part is None:
            return
        for c in part.findall(_q("comment")):
            paras = ["".join(t.text or "" for t in p.iter(_q("t"))) for p in c.iter(_q("p"))]
            self.comments[c.get(_q("id")) or ""] = {"by": c.get(_q("author")) or "", "when": self._when(c.get(_q("date")) or ""),
                                                   "text": "\n".join(paras).strip(), "done": False, "replies": []}

    def note_start(self, word_id: str) -> None:
        info = self.comments.get(word_id)
        if info is None:
            return
        ident = self.our_id("note", word_id)
        self.review["notes"].setdefault(str(ident), dict(info))
        self.open_notes.append(ident)

    def note_end(self, word_id: str) -> None:
        if ("note", word_id) in self.ids and self.ids[("note", word_id)] in self.open_notes:
            self.open_notes.remove(self.ids[("note", word_id)])

    def marked(self, css: list, mark) -> tuple:
        """The run's CSS with the review's look added, and its title (Writer's marks), when it's in a change or a comment."""
        if mark is None and not self.open_notes:
            return css, ""
        deco, colour, back, rest = [], "", "", []
        for c in css:
            k, _, v = c.partition(":")
            if k == "text-decoration":
                deco = v.split()
            elif k == "color":
                colour = v
            elif k == "background-color":
                back = v
            else:
                rest.append(c)
        marks = {}
        if mark and mark[0] == "ins":
            marks["ins"] = [str(mark[1]), "1" if "underline" in deco else "0"]
            deco = sorted(set(deco) | {"underline"})
            rest.append("text-decoration-color:" + rv.INS_LINE)
        elif mark and mark[0] == "del":
            marks["del"] = [str(mark[1]), colour.lstrip("#").lower() if colour else "-", "1" if "line-through" in deco else "0"]
            deco = sorted(set(deco) | {"line-through"})
            colour = rv.DEL_INK
        if self.open_notes:
            marks["note"] = [str(self.open_notes[-1]), back.lstrip("#").lower() if back else "-"]
            back = rv.NOTE_BG
        out = rest + ([f"text-decoration:{' '.join(deco)}"] if deco else []) + ([f"color:{colour}"] if colour else []) + ([f"background-color:{back}"] if back else [])
        return out, rv.unparse(marks)

    def kind_of(self, sid: str) -> str:
        seen = 0
        while sid and seen < 10:
            k = self.style_kind.get(sid, "")
            if k:
                return k
            sid = self.style_based.get(sid, "")
            seen += 1
        return ""

    # ---- runs
    def run_css(self, rpr) -> tuple:
        css, wrap = [], []
        if rpr is None:
            return css, wrap
        fonts = rpr.find(_q("rFonts"))
        if fonts is not None:
            fam = fonts.get(_q("ascii")) or fonts.get(_q("hAnsi"))
            if fam:
                css.append(f"font-family:'{_attr(fam)}'")
        sz = _val(rpr, "sz")
        if sz and sz.isdigit():
            css.append(f"font-size:{int(sz) / 2:g}pt")
        col = _val(rpr, "color")
        if col and re.fullmatch(r"[0-9A-Fa-f]{6}", col):
            css.append(f"color:#{col}")
        hl = _val(rpr, "highlight")
        if hl in HIGHLIGHT:
            css.append(f"background-color:#{HIGHLIGHT[hl]}")
        shd = rpr.find(_q("shd"))
        if shd is not None and re.fullmatch(r"[0-9A-Fa-f]{6}", shd.get(_q("fill"), "")):
            css.append(f"background-color:#{shd.get(_q('fill'))}")
        if _on(rpr, "b"):
            css.append("font-weight:700")
        if _on(rpr, "i"):
            css.append("font-style:italic")
        deco = []
        u = _val(rpr, "u")
        if u and u != "none":
            deco.append("underline")
        if _on(rpr, "strike") or _on(rpr, "dstrike"):
            deco.append("line-through")
        if deco:
            css.append("text-decoration:" + " ".join(deco))
        va = _val(rpr, "vertAlign")
        if va in ("superscript", "subscript"):
            css.append("vertical-align:" + ("super" if va == "superscript" else "sub"))
        if _on(rpr, "caps"):
            # shown in capitals, kept as written (the words themselves used to be upper-cased, for good)
            css.append("text-transform:uppercase")
        elif _on(rpr, "smallCaps"):
            css.append("font-variant:small-caps")
        return css, wrap

    def runs(self, par, mark=None) -> str:
        out = []
        for child in par:
            tag = child.tag
            if tag == _q("r"):
                out.append(self.run(child, mark))
            elif tag in (_q("ins"), _q("moveTo")):
                out.append(self.runs(child, self.change(child, "ins")))
            elif tag in (_q("del"), _q("moveFrom")):
                out.append(self.runs(child, self.change(child, "del")))
            elif tag == _q("commentRangeStart"):
                self.note_start(child.get(_q("id")) or "")
            elif tag == _q("commentRangeEnd"):
                self.note_end(child.get(_q("id")) or "")
            elif tag == _q("hyperlink"):
                rid = child.get(_q("id", R))
                inner = "".join(self.run(r, mark) for r in child.iter(_q("r")))
                target = self.rels.get(rid, ("", "", False))
                if target[2] and re.match(r"^(https?|mailto|ftp):", target[0], re.I):
                    out.append(f'<a href="{_attr(target[0])}">{inner}</a>')
                else:
                    if child.get(_q("anchor")) and not rid:
                        self.inner_links += 1
                    elif rid:
                        self.odd_links += 1
                    out.append(inner)
            elif tag in (_q("smartTag"), _q("sdt"), _q("customXml"), _q("fldSimple")):
                content = child.find(_q("sdtContent")) if tag == _q("sdt") else child
                if content is not None:
                    out.append(self.runs(content, mark))
        return "".join(out)

    def run(self, run, mark=None) -> str:
        rpr = run.find(_q("rPr"))
        style_rpr = self.style_rpr.get(_val(rpr, "rStyle") or "") if rpr is not None else None
        if (_on(rpr, "vanish") if rpr is not None and rpr.find(_q("vanish")) is not None else _on(style_rpr, "vanish")):
            # hidden text stays hidden: it used to come in as ordinary words, and go out to Word visible
            if any(c.tag == _q("t") and (c.text or "").strip() for c in run):
                self.hidden += 1
            return ""
        css, wrap = self.run_css(style_rpr)
        css2, wrap2 = self.run_css(rpr)
        css += css2
        text = []
        for child in run:
            if child.tag == _q("t") or (child.tag == _q("delText") and mark and mark[0] == "del"):
                text.append(html.escape(child.text or ""))
            elif child.tag == _q("tab"):
                text.append('<span style="white-space:pre">\t</span>')
            elif child.tag in (_q("br"), _q("cr")):
                if child.get(_q("type")) == "page":
                    text.append("\x0c")             # a page break inside a paragraph: split there (see body)
                else:
                    text.append("<br/>")
            elif child.tag == _q("drawing") or child.tag == _q("pict"):
                if any(True for _ in child.iter(_q("txbxContent"))):
                    self.text_box(child)                    # its words go after this paragraph (body: pending_boxes)
                else:
                    text.append(self.picture(child))
            elif child.tag == _q("AlternateContent", MC):
                # Word 2010's shapes and text boxes, with an older form to fall back on: the first choice only
                choice = child.find(_q("Choice", MC))
                chosen = choice if choice is not None else child.find(_q("Fallback", MC))
                for inner in (chosen if chosen is not None else []):
                    if inner.tag in (_q("drawing"), _q("pict")):
                        if any(True for _ in inner.iter(_q("txbxContent"))):
                            self.text_box(inner)
                        else:
                            text.append(self.picture(inner))
            elif child.tag == _q("sym"):
                text.append(html.escape(chr(int(child.get(_q("char"), "20"), 16)) if re.fullmatch(r"[0-9A-Fa-f]{1,4}", child.get(_q("char"), "")) else ""))
            elif child.tag == _q("noBreakHyphen"):
                text.append("‑")
            elif child.tag in (_q("footnoteReference"), _q("endnoteReference")):
                text.append(self.footnote_mark("w" if child.tag == _q("footnoteReference") else "e", child.get(_q("id")) or ""))
        piece = "".join(text)
        if not piece:
            return ""
        css, title = self.marked(css, mark)
        tip = f' title="{_attr(title)}"' if title else ""
        return f'<span style="{";".join(css)}"{tip}>{piece}</span>' if css or tip else piece

    def picture(self, el) -> str:
        blip = next((b for b in el.iter(_q("blip", A))), None)
        if blip is None:
            return ""
        rid = blip.get(_q("embed", R))
        target = self.rels.get(rid, ("", "", True))
        if target[2]:
            self.linked_pictures += 1                          # (a picture kept elsewhere, by link: said)
            return ""
        uri = self.media(target[0])
        if not uri:
            self.lost_pictures += 1                            # (a kind that can't be shown, an EMF say: said)
            return ""
        self.pictures += 1
        ext = next((e for e in el.iter(_q("extent", WP))), None)
        size = ""
        if ext is not None and (ext.get("cx") or "").isdigit() and (ext.get("cy") or "").isdigit():
            size = f' width="{int(ext.get("cx")) / EMU_PX:.0f}" height="{int(ext.get("cy")) / EMU_PX:.0f}"'
        side = self.beside(el, ext)
        if side:
            return f'<img src="{uri}"{size} align="{side}"/>'
        if any(True for _ in el.iter(_q("anchor", WP))) and not self.wrap_of(el) in ("topAndBottom", "none"):
            self.anchored += 1
        return f'<img src="{uri}"{size}/>'

    @staticmethod
    def wrap_of(el) -> str:
        """How Word wraps text round an anchored drawing: square, tight, through, topAndBottom, none ('' in line)."""
        anchor = next((a for a in el.iter(_q("anchor", WP))), None)
        if anchor is None:
            return ""
        for kind in ("wrapSquare", "wrapTight", "wrapThrough", "wrapTopAndBottom", "wrapNone"):
            if anchor.find(_q(kind, WP)) is not None:
                return kind[4].lower() + kind[5:]
        return "none"

    def beside(self, el, ext) -> str:
        """A picture Word places beside the text, the text wrapping round it: which side ('left', 'right'), or ''.
        From its horizontal alignment, else from where it sits across the text's width (about 6.5 in)."""
        if self.wrap_of(el) not in ("square", "tight", "through"):
            return ""
        anchor = next((a for a in el.iter(_q("anchor", WP))), None)
        pos = anchor.find(_q("positionH", WP)) if anchor is not None else None
        if pos is None:
            return "left"
        align = pos.find(_q("align", WP))
        if align is not None and (align.text or "").strip():
            a = align.text.strip()
            return {"right": "right", "outside": "right", "center": "right"}.get(a, "left")
        off = pos.find(_q("posOffset", WP))
        try:
            x = int((off.text or "0").strip()) if off is not None else 0
        except ValueError:
            x = 0
        width = int(ext.get("cx")) if ext is not None and (ext.get("cx") or "").isdigit() else 0
        if pos.get("relativeFrom") == "page":
            x -= 914400                                     # a usual 1 in margin
        return "right" if x + width / 2 > 2971800 else "left"

    def text_box(self, el) -> None:
        """A text box (DrawingML's wps:txbx, or VML's v:textbox): its words, kept for after the paragraph it's in."""
        content = next((c for c in el.iter(_q("txbxContent")) ), None)
        if content is None:
            return
        anchor = next((a for a in el.iter(_q("anchor", WP))), None)
        ext = next((e for e in el.iter(_q("extent", WP))), None)
        width = int(ext.get("cx")) / EMU_PX if ext is not None and (ext.get("cx") or "").isdigit() else 0
        side = ""
        if anchor is not None:
            side = self.beside(el, ext) if self.wrap_of(el) in ("square", "tight", "through") else ""
        self.boxes += 1
        self.pending_boxes.append((self.body(content), width, side))

    # ---- paragraphs
    def paragraph(self, par) -> tuple:
        """(list info or None, opening tag, inner html, closing tag, page break before?)"""
        ppr = par.find(_q("pPr"))
        sid = _val(ppr, "pStyle") or ""
        kind = self.kind_of(sid)
        css = []
        jc = _val(ppr, "jc")
        if jc in ("center", "right", "end", "both", "distribute"):
            css.append("text-align:" + {"center": "center", "right": "right", "end": "right", "both": "justify", "distribute": "justify"}[jc])
        sp = ppr.find(_q("spacing")) if ppr is not None else None
        numpr = ppr.find(_q("numPr")) if ppr is not None else None
        if kind not in ("title", "h1", "h2", "h3"):
            if sp is None or sp.get(_q("after")) is None:
                css.append(f"margin-bottom:{self.after if numpr is None else 2}px")
            if sp is None or sp.get(_q("before")) is None:
                css.append("margin-top:0px")
        if sp is not None:
            for a, prop in (("before", "margin-top"), ("after", "margin-bottom")):
                v = sp.get(_q(a))
                if v and v.lstrip("-").isdigit():
                    css.append(f"{prop}:{max(0, int(v)) / TWIP_PX:.0f}px")
            line, rule = sp.get(_q("line")), sp.get(_q("lineRule"), "auto")
            if line and line.isdigit() and rule == "auto" and abs(int(line) - 240) > 6 and kind not in ("title", "h1", "h2", "h3"):
                css.append(f"line-height:{int(line) / 240 * 100:.0f}%")
        ind = ppr.find(_q("ind")) if ppr is not None else None
        list_info = None
        if numpr is not None:
            nid, lvl = _val(numpr, "numId"), _val(numpr, "ilvl") or "0"
            if nid and nid != "0" and nid in self.num:
                lv = int(lvl) if lvl.isdigit() else 0
                numbered, fmt = self.num[nid].get(lv, (False, "bullet"))
                list_info = (nid, lv, numbered, fmt)
        if ind is not None and list_info is None and kind != "quote":
            left = ind.get(_q("left")) or ind.get(_q("start"))
            if left and left.lstrip("-").isdigit() and int(left) > 0:
                css.append(f"margin-left:{int(left) / TWIP_PX:.0f}px")
            first = ind.get(_q("firstLine"))
            if first and first.isdigit():
                css.append(f"text-indent:{int(first) / TWIP_PX:.0f}px")
        shd = ppr.find(_q("shd")) if ppr is not None else None
        if shd is not None and re.fullmatch(r"[0-9A-Fa-f]{6}", shd.get(_q("fill"), "")) and shd.get(_q("fill")).upper() != "FFFFFF":
            css.append(f"background-color:#{shd.get(_q('fill'))}")
        brk = _on(ppr, "pageBreakBefore")
        inner = self.runs(par)
        check = None
        plain = re.sub(r"<[^>]+>", "", inner)
        if plain[:2] in ("☐ ", "☒ ", "☑ "):     # a checklist item (Writer writes them so)
            check = plain[0] != "☐"
            inner = re.sub("(☐|☒|☑) ", "", inner, count=1)
        style = f' style="{";".join(css)}"' if css else ""
        if kind == "title":
            return list_info, f"<h1{style}>", inner, "</h1>", brk, check
        if kind in ("h1", "h2", "h3"):
            n = int(kind[1]) + 1
            return list_info, f"<h{n}{style}>", inner, f"</h{n}>", brk, check
        if kind == "quote":
            return list_info, f'<p style="margin-left:36px;margin-right:36px;font-style:italic;color:#4B5563{";" + ";".join(css) if css else ""}">', inner, "</p>", brk, check
        if kind == "code":
            return list_info, f'<pre style="background-color:{"#F1F3F5"}{";" + ";".join(css) if css else ""}">', inner, "</pre>", brk, check
        return list_info, f"<p{style}>", inner or "", "</p>", brk, check

    def body(self, body) -> str:
        out = []
        stack = []                 # open lists: (numId, level, tag)

        def close_to(level: int):
            while stack and stack[-1][1] >= level:
                out.append(f"</{stack.pop()[2]}>")

        def boxes_after():
            """The text boxes the last paragraph held: each a one-cell table with a thin border (Writer has no
            floating text box), at its width, to the side Word placed it."""
            if not self.pending_boxes:
                return
            close_to(0)
            for inner, width, side in self.pending_boxes:
                w = f' width="{min(width, 640):.0f}"' if width >= 40 else ' width="100%"'
                al = f' align="{side}"' if side == "right" else ""
                out.append(f'<table border="1" cellspacing="0" cellpadding="8"{w}{al} style="border-collapse:collapse;border-color:#9AA0A6">'
                           f'<tr><td>{inner or "<p><br/></p>"}</td></tr></table>')
            self.pending_boxes = []

        for child in body:
            if child.tag == _q("p"):
                saved, self.pending_boxes = self.pending_boxes, []
                info, opening, inner, closing, brk, check = self.paragraph(child)
                mine, self.pending_boxes = self.pending_boxes, saved
                pieces = inner.split("\x0c")
                for k, piece in enumerate(pieces):
                    page_break = brk if k == 0 else True
                    if info is None and check is None:
                        close_to(0)
                        tag = opening
                        if page_break:
                            tag = re.sub(r"^<(\w+)", r'<\1 style="page-break-before:always"', tag) if "style=" not in tag else tag.replace('style="', 'style="page-break-before:always;', 1)
                        out.append(f"{tag}{piece or ('<br/>' if opening.startswith('<p') else '')}{closing}")
                        continue
                    if info is None:                  # a checklist item without a Word list
                        info = ("check", 0, False, "bullet")
                    nid, lvl, numbered, fmt = info
                    tag = "ol" if numbered else "ul"
                    # close lists deeper than this item, or at its level but another list
                    while stack and (stack[-1][1] > lvl or (stack[-1][1] == lvl and (stack[-1][0] != nid or stack[-1][2] != tag))):
                        out.append(f"</{stack.pop()[2]}>")
                    # and open lists down to its level (one step at a time, inside the list above)
                    while not stack or stack[-1][1] < lvl:
                        depth = stack[-1][1] + 1 if stack else lvl
                        kind = ({"lowerLetter": "lower-alpha", "upperLetter": "upper-alpha", "lowerRoman": "lower-roman",
                                 "upperRoman": "upper-roman"}.get(fmt, "decimal") if numbered else ("disc", "circle", "square")[depth % 3])
                        out.append(f'<{tag} style="list-style-type:{kind}">')
                        stack.append((nid, depth, tag))
                    mark = "" if check is None else (' class="checked"' if check else ' class="unchecked"')
                    out.append(f"<li{mark}>{piece}</li>")
                if mine:
                    self.pending_boxes = mine
                    boxes_after()
            elif child.tag == _q("tbl"):
                close_to(0)
                out.append(self.table(child))
            elif child.tag == _q("sdt"):
                content = child.find(_q("sdtContent"))
                if content is not None:
                    close_to(0)
                    out.append(self.body(content))
        close_to(0)
        return "".join(out)

    def table(self, tbl) -> str:
        grid = [max(0, _num(g.get(_q("w"), "0") or 0)) for g in tbl.findall(f"{_q('tblGrid')}/{_q('gridCol')}")]
        total = sum(grid) or 1
        rows = tbl.findall(_q("tr"))
        # work out the merged cells: rowspan from vMerge restart/continue
        layout = []
        for row in rows:
            cells, col = [], 0
            for tc in row.findall(_q("tc")):
                tcpr = tc.find(_q("tcPr"))
                span = int(_val(tcpr, "gridSpan") or 1) if (_val(tcpr, "gridSpan") or "1").isdigit() else 1
                vm = tcpr.find(_q("vMerge")) if tcpr is not None else None
                state = None if vm is None else (vm.get(_q("val")) or "continue")
                cells.append({"tc": tc, "col": col, "span": span, "vm": state, "rows": 1})
                col += span
            layout.append(cells)
        for r, cells in enumerate(layout):
            for cell in cells:
                if cell["vm"] == "restart":
                    rr = r + 1
                    while rr < len(layout):
                        below = next((c for c in layout[rr] if c["col"] == cell["col"]), None)
                        if below is None or below["vm"] != "continue":
                            break
                        cell["rows"] += 1
                        rr += 1
        borders = tbl.find(f"{_q('tblPr')}/{_q('tblBorders')}")
        styled = _val(tbl.find(_q("tblPr")), "tblStyle")
        border_values = {edge.tag: edge.get(_q("val")) for edge in borders} if borders is not None else {}
        # DOCX also uses start and end for the horizontal edges.
        for edge, alias in (("left", "start"), ("right", "end")):
            if _q(alias) in border_values:
                border_values[_q(edge)] = border_values.pop(_q(alias))
        edges = [border_values.get(_q(edge)) for edge in TABLE_EDGES]
        visible = any(value is not None and value not in NO_BORDER for value in edges)
        styled_grid = (styled or "").lower() not in ("", "tablenormal")
        bordered = visible or (styled_grid and not all(value in NO_BORDER for value in edges))
        out = [f'<table border="{1 if bordered else 0}" cellspacing="0" cellpadding="6" width="100%" style="border-collapse:collapse;border-color:#9AA0A6">']
        for cells in layout:
            out.append("<tr>")
            for cell in cells:
                if cell["vm"] == "continue":
                    continue
                tcpr = cell["tc"].find(_q("tcPr"))
                attrs = ""
                if cell["span"] > 1:
                    attrs += f' colspan="{cell["span"]}"'
                if cell["rows"] > 1:
                    attrs += f' rowspan="{cell["rows"]}"'
                if grid:
                    attrs += f' width="{100 * sum(grid[cell["col"]:cell["col"] + cell["span"]]) / total:.0f}%"'
                shd = tcpr.find(_q("shd")) if tcpr is not None else None
                if shd is not None and re.fullmatch(r"[0-9A-Fa-f]{6}", shd.get(_q("fill"), "")):
                    attrs += f' bgcolor="#{shd.get(_q("fill"))}"'
                out.append(f"<td{attrs}>{self.body(cell['tc'])}</td>")
            out.append("</tr>")
        out.append("</table>")
        return "".join(out)

    # ---- the page and what didn't come across
    def setup(self, body, z, names) -> tuple:
        setup = {"paper": "a4", "landscape": False, "margins": [25.4] * 4, "header": "", "footer": "", "numbers": "none", "firstPage": True}
        extra = []
        sects = list(body.iter(_q("sectPr")))
        sect = body.find(_q("sectPr")) or (sects[-1] if sects else None)
        if len(sects) > 1:
            extra.append(f"{len(sects)} sections (the whole document takes the last one's page setup)")
        if sect is None:
            return setup, extra
        pg = sect.find(_q("pgSz"))
        if pg is not None and (pg.get(_q("w")) or "").isdigit() and (pg.get(_q("h")) or "").isdigit():
            w, h = int(pg.get(_q("w"))) / 1440 * 25.4, int(pg.get(_q("h"))) / 1440 * 25.4
            landscape = w > h
            a, b = (h, w) if landscape else (w, h)
            best = min(PAPERS_MM, key=lambda k: abs(PAPERS_MM[k][0] - a) + abs(PAPERS_MM[k][1] - b))
            if abs(PAPERS_MM[best][0] - a) + abs(PAPERS_MM[best][1] - b) > 8:
                extra.append(f"its paper size ({a:.0f} × {b:.0f} mm; {best.upper() if best.startswith('a') else best.title()} is used)")
            setup["paper"], setup["landscape"] = best, landscape
        mar = sect.find(_q("pgMar"))
        if mar is not None:
            vals = []
            for k in ("top", "right", "bottom", "left"):
                v = mar.get(_q(k)) or "1440"
                vals.append(abs(int(v)) / 1440 * 25.4 if v.lstrip("-").isdigit() else 25.4)
            setup["margins"] = [round(max(5.0, min(80.0, v)), 2) for v in vals]
        setup["firstPage"] = sect.find(_q("titlePg")) is None
        cols = sect.find(_q("cols"))
        if cols is not None and (cols.get(_q("num")) or "1").isdigit() and int(cols.get(_q("num")) or 1) > 1:
            extra.append("text in columns (shown as one column)")
        others = sum(1 for kind in ("header", "footer") for r in sect.findall(_q(f"{kind}Reference")) if r.get(_q("type")) in ("first", "even"))
        if others:
            # (Writer has one header and one footer: the first page's own, and even pages', aren't kept; now said)
            extra.append("a different header or footer on the first page or on even pages (the main ones are kept)")
        for kind in ("header", "footer"):
            ref = next((r for r in sect.findall(_q(f"{kind}Reference")) if r.get(_q("type")) in (None, "default")), None)
            if ref is None:
                continue
            target = self.rels.get(ref.get(_q("id", R)), ("", "", True))
            part = _part(z, target[0]) if not target[2] else None
            if part is None:
                continue
            if any(True for _ in part.iter(_q("drawing"))) or any(True for _ in part.iter(_q("pict"))) or part.find(f".//{_q('tbl')}") is not None:
                extra.append(f"pictures or tables in the {kind} (its words are kept)")
            text, number = _band_text(part)
            setup[kind] = text
            if number:
                setup["numbers"] = ("top-right" if kind == "header" else number)
        return setup, extra

    def dropped(self, doc, names) -> list:
        count = lambda tag, ns=W: sum(1 for _ in doc.iter(_q(tag, ns)))      # noqa: E731
        out = []
        if count("endnoteReference"):
            out.append("endnotes (they're footnotes now)")
        if any(el.tag.endswith("}oMath") for el in doc.iter()):
            out.append("equations")
        # shapes with no words (text boxes come in as boxed text; a shape is counted once, not with its fallback)
        shapes = 0
        for alt in doc.iter(_q("AlternateContent", MC)):
            choice = alt.find(_q("Choice", MC))
            if choice is not None and any(el.tag == _q("wsp", WPS) for el in choice.iter()) and not any(True for _ in choice.iter(_q("txbxContent"))) \
                    and not any(True for _ in choice.iter(_q("blip", A))):
                shapes += 1
        if shapes:
            out.append(_plural(shapes, "shape", "shapes") + " (drawn shapes aren't kept; their words are)")
        if self.boxes:
            out.append(_plural(self.boxes, "text box", "text boxes") + " (kept as boxed text where they were)")
        charts = sum(1 for el in doc.iter() if el.tag.endswith("}chart") or el.tag.endswith("}relIds"))
        if charts:
            out.append(_plural(charts, "chart or diagram", "charts and diagrams"))
        if self.anchored:
            out.append(_plural(self.anchored, "picture placed freely on the page", "pictures placed freely on the page") + " (kept in line with the text)")
        if self.lost_pictures:
            out.append(_plural(self.lost_pictures, "picture") + " in a kind Writer can't show (such as a Windows metafile)")
        if self.linked_pictures:
            out.append(_plural(self.linked_pictures, "linked picture") + " (kept outside the file, so not brought in)")
        if self.hidden:
            out.append(_plural(self.hidden, "piece of hidden text", "pieces of hidden text") + " (left out, as Word hides them)")
        fields = count("fldSimple") + sum(1 for f in doc.iter(_q("fldChar")) if f.get(_q("fldCharType")) == "begin")
        if fields:
            out.append(_plural(fields, "field") + " (a table of contents, date or page reference: its text is kept, but won't update)")
        marks = sum(1 for b in doc.iter(_q("bookmarkStart")) if not (b.get(_q("name")) or "_").startswith("_"))
        if marks:
            out.append(_plural(marks, "bookmark"))
        if self.inner_links:
            out.append(_plural(self.inner_links, "link to another place in the document", "links to other places in the document") + " (kept as text)")
        if self.odd_links:
            out.append(_plural(self.odd_links, "link") + " of a kind Writer doesn't follow (kept as text)")
        if self.deep_styles:
            deep = sum(1 for ps in doc.iter(_q("pStyle")) if ps.get(_q("val")) in self.deep_styles)
            if deep:
                out.append(_plural(deep, "heading") + " below level 3 (they're level 3 here)")
        return out


def _band_text(part) -> tuple:
    """A header or footer part as Writer's text (fields as {page}, {pages}, {date}), and where a lone page number sits."""
    paras = []
    number = ""
    for p in part.iter(_q("p")):
        bits, in_field, instr = [], False, ""
        shown = {id(t) for f in p.iter(_q("fldSimple")) for t in f.iter(_q("t"))}     # what a simple field shows
        for el in p.iter():
            if id(el) in shown:
                continue
            if el.tag == _q("fldSimple"):
                code = (el.get(_q("instr")) or "").strip().split(" ")[0].upper()
                bits.append({"PAGE": "{page}", "NUMPAGES": "{pages}", "DATE": "{date}", "TIME": "{date}"}.get(code, ""))
            elif el.tag == _q("fldChar"):
                t = el.get(_q("fldCharType"))
                if t == "begin":
                    in_field, instr = True, ""
                elif t == "separate":
                    code = instr.strip().split(" ")[0].upper() if instr.strip() else ""
                    bits.append({"PAGE": "{page}", "NUMPAGES": "{pages}", "DATE": "{date}"}.get(code, ""))
                elif t == "end":
                    in_field = False
            elif el.tag == _q("instrText"):
                instr += el.text or ""
            elif el.tag == _q("t") and not in_field:
                bits.append(el.text or "")
            elif el.tag == _q("tab"):
                bits.append("  ")
        text = "".join(bits).strip()
        if not text:
            continue
        jc = _val(p.find(_q("pPr")), "jc")
        if text == "{page}" or re.fullmatch(r"(Page\s*)?\{page\}(\s*(of|/)\s*\{pages\})?", text):
            number = "bottom-right" if jc in ("right", "end") else "bottom-center"
            if text != "{page}":
                paras.append(text)
                number = ""
            continue
        paras.append(text)
    return "  ".join(paras)[:300], number
