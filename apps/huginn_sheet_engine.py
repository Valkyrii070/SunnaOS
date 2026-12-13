"""Huginn Sheets' arithmetic: formulas read the way Excel reads them, worked out over a whole workbook.

No Qt here, so it can be tested and used on its own. A workbook is a list of sheets; each sheet keeps the text
typed in each cell (`raw`, keyed (row, col) from 0). Values are worked out when asked for and kept until anything
changes.

Formulas: numbers, "text", TRUE/FALSE, cell references (A1, $A$1, A:A, 3:3, Sheet2!B4, 'My sheet'!A1:C9),
+ - * / ^ & % = <> < > <= >=, and about 120 functions. References are rewritten when cells are copied, filled,
or rows and columns are put in or taken out, as in Excel. Dates are numbers of days since 30 December 1899
(Excel's way), so they add and subtract.
"""
import calendar
import datetime as dt
from decimal import Decimal, ROUND_HALF_UP, localcontext
import math
import random
import re
import statistics

EPOCH = dt.date(1899, 12, 30)
MAX_ROWS, MAX_COLS = 100000, 702          # (to ZZ)


# ------------------------------------------------------------------------------------------------ values
class Err(Exception):
    """An error value (#DIV/0! and friends); also raised to stop working out a formula."""
    CODES = ("#NULL!", "#DIV/0!", "#VALUE!", "#REF!", "#NAME?", "#NUM!", "#N/A", "#CYCLE!", "#SPILL!", "#ERROR!")

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code

    def __eq__(self, other):
        return isinstance(other, Err) and other.code == self.code

    def __hash__(self):
        return hash(self.code)

    def __repr__(self):
        return self.code


class Blank:
    """An empty cell: 0 in sums, "" in text, and not counted."""
    def __repr__(self):
        return "BLANK"


BLANK = Blank()


class Area:
    """A block of cells (a range), as values in rows."""
    __slots__ = ("rows", "sheet", "r0", "c0")

    def __init__(self, rows, sheet=None, r0=0, c0=0):
        self.rows, self.sheet, self.r0, self.c0 = rows, sheet, r0, c0

    def flat(self):
        for row in self.rows:
            yield from row

    @property
    def height(self):
        return len(self.rows)

    @property
    def width(self):
        return len(self.rows[0]) if self.rows else 0


def col_name(c: int) -> str:
    out = ""
    c = max(0, c) + 1                                               # (a column before A has no name, and would never finish)
    while c:
        c, rem = divmod(c - 1, 26)
        out = chr(65 + rem) + out
    return out


def col_index(letters: str) -> int:
    n = 0
    for ch in letters.upper():
        n = n * 26 + ord(ch) - 64
    return n - 1


def ref_name(r: int, c: int) -> str:
    return f"{col_name(c)}{r + 1}"


def parse_cell(text: str):
    m = re.fullmatch(r"\$?([A-Za-z]{1,3})\$?(\d{1,6})", text.strip())
    if not m:
        return None
    return int(m.group(2)) - 1, col_index(m.group(1))


def to_date(serial: float) -> dt.datetime:
    serial = float(serial)
    if 1 <= serial < 60:
        # Excel counts 29 Feb 1900, a day that never was (Lotus did): before it, its dates are a day on from ours
        serial += 1
    return dt.datetime.combine(EPOCH, dt.time()) + dt.timedelta(days=serial)


def from_date(d) -> float:
    if isinstance(d, dt.datetime):
        n = (d - dt.datetime.combine(EPOCH, dt.time())).total_seconds() / 86400
    else:
        n = float((d - EPOCH).days)
    return n - 1 if 2 <= n < 61 else n                      # (1 Jan – 28 Feb 1900: Excel's numbers; see to_date)


# ------------------------------------------------------------------------------------------------ reading what's typed
MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m} | {m.lower(): i for i, m in enumerate(calendar.month_name) if m}


DECIMAL = "."            # the decimal mark people type here (Sheets sets it from the system's language: 1,5 in German)


def _local_number(s: str) -> str:
    """A number typed the local way (1.234,56 or 1 234,56 with a decimal comma) as Python reads it; else as it was."""
    if DECIMAL != ",":
        return s
    m = re.fullmatch(r"([+-]?)(\d{1,3}(?:[. \u00a0\u202f]\d{3})+|\d+)(,\d*)?(%?)", s)
    if not m or (not m.group(3) and not re.search(r"[. \u00a0\u202f]", m.group(2))):
        return s
    whole = re.sub(r"[. \u00a0\u202f]", "", m.group(2))
    frac = m.group(3)[1:] if m.group(3) else ""
    return m.group(1) + whole + ("." + frac if frac else "") + m.group(4)


def literal(text: str, day_first: bool = False):
    """What a typed value is: (value, format it suggests or "")."""
    t = text.strip()
    if not t:
        return BLANK, ""
    up = t.upper()
    if up in ("TRUE", "FALSE"):
        return up == "TRUE", ""
    if up in Err.CODES:
        return Err(up), ""
    s = t.replace("−", "-").replace("–", "-")             # (a minus sign or an en dash, as from a word processor)
    acct = re.fullmatch(r"\((.+)\)", s)                       # (1,234): the accountant's way of writing −1,234
    if acct and re.fullmatch(r"[$€£¥]?\s*[\d.,  ]+", acct.group(1)):
        s = "-" + acct.group(1)
    s = _local_number(s)
    cur = ""
    m = re.fullmatch(r"(-?)([$€£¥])\s*(.+)", s) or re.fullmatch(r"(-?)(.+?)\s*([$€£¥])", s)
    if m:
        sign = m.group(1)
        sym, body = (m.group(2), m.group(3)) if m.group(2) in "$€£¥" else (m.group(3), m.group(2))
        if re.fullmatch(r"[\d,]*\.?\d+", body):
            cur, s = sym, sign + body
    num = re.fullmatch(r"([+-]?)(\d{1,3}(,\d{3})+|\d+)?(\.\d*)?([eE][+-]?\d+)?(%?)", s)
    if num and (num.group(2) or (num.group(4) or ".") != "."):
        value = float(s.rstrip("%").replace(",", ""))
        if num.group(6):
            return value / 100, "0%" if "." not in s else "0.00%"
        if cur:
            return value, cur + "#,##0.00"
        return value, "#,##0" if "," in s and "." not in s else ("#,##0.00" if "," in s else "")
    # dates and times
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?", s)
    if m:
        try:
            d = dt.datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4) or 0), int(m.group(5) or 0), int(m.group(6) or 0))
            return from_date(d), "yyyy-mm-dd hh:mm" if m.group(4) else "yyyy-mm-dd"
        except ValueError:
            pass
    m = re.fullmatch(r"(\d{1,2})[/.](\d{1,2})[/.](\d{2,4})", s)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        y = y + 2000 if y < 50 else y + 1900 if y < 100 else y
        mo, d = (b, a) if day_first else (a, b)
        try:
            return from_date(dt.date(y, mo, d)), "short-date"
        except ValueError:
            pass
    m = re.fullmatch(r"(\d{1,2})\s+([A-Za-z]{3,9})\.?\s+(\d{4})", s) or re.fullmatch(r"([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})", s)
    if m:
        g = m.groups()
        day, mon = (g[0], g[1]) if g[0].isdigit() else (g[1], g[0])
        if mon.lower() in MONTHS:
            try:
                return from_date(dt.date(int(g[2]), MONTHS[mon.lower()], int(day))), "d mmm yyyy"
            except ValueError:
                pass
    m = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?\s*([AaPp][Mm])?", s)
    if m:
        h, mi, sec = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
        if m.group(4):
            h = h % 12 + (12 if m.group(4).lower() == "pm" else 0)
        if h < 24 and mi < 60 and sec < 60:
            return (h * 3600 + mi * 60 + sec) / 86400, "hh:mm" if not m.group(3) else "hh:mm:ss"
    return t, ""


# ------------------------------------------------------------------------------------------------ formulas: reading
TOKEN = re.compile(r"""
    (?P<ws>\s+)
  | (?P<str>"(?:[^"]|"")*")
  | (?P<err>\#(?:NULL!|DIV/0!|VALUE!|REF!|NAME\?|NUM!|N/A|CYCLE!))
  | (?P<ref>(?:(?:'(?:[^']|'')+'|[A-Za-z_][\w.]*)!)?(?:\$?[A-Za-z]{1,3}\$?\d{1,6}(?::\$?[A-Za-z]{1,3}\$?\d{1,6})?|\$?[A-Za-z]{1,3}:\$?[A-Za-z]{1,3}|\$?\d{1,6}:\$?\d{1,6})(?![\w(]))
  | (?P<num>(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)
  | (?P<func>[A-Za-z_][\w.]*(?=\s*\())
  | (?P<name>[A-Za-z_][\w.]*)
  | (?P<op><>|<=|>=|[-+*/^&=<>%(),;:{}])
""", re.X)


def tokens(src: str) -> list:
    out, pos = [], 0
    while pos < len(src):
        m = TOKEN.match(src, pos)
        if not m:
            raise Err("#ERROR!")
        kind = m.lastgroup
        if kind != "ws":
            out.append((kind, m.group(kind), m.start(), m.end()))
        pos = m.end()
    return out


class Parser:
    """Formula text -> a tree of tuples: ("num", v), ("str", s), ("bool", b), ("err", code), ("ref", sheet, r0, c0, r1, c1),
    ("fn", NAME, [args]), ("op", sym, a, b), ("neg", a), ("pct", a), ("array", rows)."""
    PREC = {"=": 1, "<>": 1, "<": 1, ">": 1, "<=": 1, ">=": 1, "&": 2, "+": 3, "-": 3, "*": 4, "/": 4, "^": 5}

    def __init__(self, src: str):
        self.t = tokens(src)
        self.i = 0

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else (None, None, 0, 0)

    def take(self):
        tok = self.peek()
        self.i += 1
        return tok

    def parse(self):
        node = self.expr(0)
        if self.i != len(self.t):
            raise Err("#ERROR!")
        return node

    def expr(self, least: int):
        left = self.unary()
        while True:
            kind, val, *_ = self.peek()
            if kind != "op" or val not in self.PREC or self.PREC[val] < least:
                return left
            self.take()
            prec = self.PREC[val]
            right = self.expr(prec + 1)
            left = ("op", val, left, right)

    def unary(self):
        kind, val, *_ = self.peek()
        if kind == "op" and val in "+-":
            self.take()
            inner = self.unary()
            return ("neg", inner) if val == "-" else inner
        node = self.atom()
        while self.peek()[0] == "op" and self.peek()[1] == "%":
            self.take()
            node = ("pct", node)
        return node

    def atom(self):
        kind, val, *_ = self.take()
        if kind == "num":
            return ("num", float(val))
        if kind == "str":
            return ("str", val[1:-1].replace('""', '"'))
        if kind == "err":
            return ("err", val.upper())
        if kind == "ref":
            node = ref_node(val)
            # A0 or a row past the grid is no cell at all: #REF! (it read as an empty cell, hiding the typo)
            if not (0 <= node[2] <= node[4] < MAX_ROWS and 0 <= node[3] <= node[5] < MAX_COLS):
                return ("err", "#REF!")
            return node
        if kind == "name":
            up = val.upper()
            if up in ("TRUE", "FALSE"):
                return ("bool", up == "TRUE")
            return ("name", val)
        if kind == "func":
            name = val.upper()
            self.take()                                 # (
            args = []
            if not (self.peek()[0] == "op" and self.peek()[1] == ")"):
                while True:
                    if self.peek()[0] == "op" and self.peek()[1] in (",", ";", ")"):     # (an empty one, the last too)
                        args.append(("blank",))
                    else:
                        args.append(self.expr(0))
                    k, v, *_ = self.take()
                    if k == "op" and v == ")":
                        break
                    if not (k == "op" and v in (",", ";")):
                        raise Err("#ERROR!")
            else:
                self.take()
            return ("fn", name, args)
        if kind == "op" and val == "(":
            node = self.expr(0)
            k, v, *_ = self.take()
            if not (k == "op" and v == ")"):
                raise Err("#ERROR!")
            return node
        if kind == "op" and val == "{":                  # an array constant {1,2;3,4}
            rows, row = [], []
            while True:
                row.append(self.expr(0))
                k, v, *_ = self.take()
                if v == ",":
                    continue
                rows.append(row)
                row = []
                if v == ";":
                    continue
                if v == "}":
                    break
                raise Err("#ERROR!")
            return ("array", rows)
        raise Err("#ERROR!")


def split_ref(text: str):
    """'Sheet 2'!A1:B3 -> (sheet name or None, the cells part)."""
    if "!" in text:
        sheet, cells = text.rsplit("!", 1)
        if sheet.startswith("'"):
            sheet = sheet[1:-1].replace("''", "'")
        return sheet, cells
    return None, text


def ref_node(text: str):
    sheet, cells = split_ref(text)
    if ":" in cells:
        a, b = cells.split(":")
        if re.fullmatch(r"\$?[A-Za-z]{1,3}", a):                       # whole columns
            return ("ref", sheet, 0, col_index(a.lstrip("$")), MAX_ROWS - 1, col_index(b.lstrip("$")))
        if re.fullmatch(r"\$?\d+", a):                                  # whole rows
            return ("ref", sheet, int(a.lstrip("$")) - 1, 0, int(b.lstrip("$")) - 1, MAX_COLS - 1)
        p, q = parse_cell(a), parse_cell(b)
        return ("ref", sheet, min(p[0], q[0]), min(p[1], q[1]), max(p[0], q[0]), max(p[1], q[1]))
    r, c = parse_cell(cells)
    return ("ref", sheet, r, c, r, c)


def quote_sheet(name: str) -> str:
    return name if re.fullmatch(r"[A-Za-z_][\w.]*", name) else "'" + name.replace("'", "''") + "'"


# ------------------------------------------------------------------------------------------------ moving references
def shift_formula(src: str, dr: int, dc: int) -> str:
    """A formula copied dr rows and dc columns away: relative references move, $-fixed ones stay."""
    if not src.startswith("="):
        return src

    def cell(part: str) -> str:
        m = re.fullmatch(r"(\$?)([A-Za-z]{1,3})(\$?)(\d{1,6})", part)
        if not m:
            m2 = re.fullmatch(r"(\$?)([A-Za-z]{1,3})", part)
            if m2:
                c = col_index(m2.group(2)) + (0 if m2.group(1) else dc)
                return m2.group(1) + (col_name(c) if c >= 0 else "#REF!")
            m3 = re.fullmatch(r"(\$?)(\d{1,6})", part)
            if m3:
                r = int(m3.group(2)) + (0 if m3.group(1) else dr)
                return m3.group(1) + (str(r) if r >= 1 else "#REF!")
            return part
        c = col_index(m.group(2)) + (0 if m.group(1) else dc)
        r = int(m.group(4)) - 1 + (0 if m.group(3) else dr)
        if c < 0 or r < 0:
            return "#REF!"
        return f"{m.group(1)}{col_name(c)}{m.group(3)}{r + 1}"
    return _rewrite_refs(src, lambda sheet, cells: ":".join(cell(p) for p in cells.split(":")))


def _rewrite_refs(src: str, fn) -> str:
    def rewrite(val):
        sheet, cells = split_ref(val)
        new = fn(sheet, cells)
        if "#REF!" in new:
            return "#REF!"
        return val[:len(val) - len(cells)] + new

    return _map_refs(src, rewrite)


def _map_refs(src: str, rewrite) -> str:
    try:
        toks = tokens(src[1:])
    except Err:
        return src
    out, last = [], 0
    body = src[1:]
    for kind, val, a, b in toks:
        if kind == "ref":
            out.append(body[last:a] + rewrite(val))
            last = b
    out.append(body[last:])
    return "=" + "".join(out)


def cut_refs(src: str, old_sheet: str, new_sheet: str, source: str, target: str,
             block: tuple, dr: int, dc: int) -> str:
    """Retarget a formula from its original sheet to its current sheet after a block moves."""
    if not src.startswith("="):
        return src
    r0, c0, r1, c1 = block

    def shift(part):
        match = re.fullmatch(r"(\$?)([A-Za-z]{1,3})?(\$?)(\d{1,6})?", part)
        col_lock, col, row_lock, row = match.groups()
        col = col_name(col_index(col) + dc) if col else ""
        row = str(int(row) + dr) if row else ""
        return f"{col_lock}{col}{row_lock}{row}"

    def rewrite(val):
        explicit, cells = split_ref(val)
        prefix = val[:len(val) - len(cells)]
        sheet = explicit or old_sheet
        _, _, top, left, bottom, right = ref_node(cells)
        # A partially moved range keeps its original rectangle. For overlapping moves,
        # source cells take precedence over the old contents at the destination.
        touches_source = (sheet.lower() == source.lower()
                          and top <= r1 and bottom >= r0 and left <= c1 and right >= c0)
        if touches_source and r0 <= top <= bottom <= r1 and c0 <= left <= right <= c1:
            sheet = target
            cells = ":".join(shift(part) for part in cells.split(":"))
        elif (not touches_source and sheet.lower() == target.lower()
              and r0 + dr <= top <= bottom <= r1 + dr and c0 + dc <= left <= right <= c1 + dc):
            return "#REF!"
        if explicit is not None:
            if sheet.lower() == explicit.lower():
                return prefix + cells
        elif sheet == new_sheet:
            return cells
        return quote_sheet(sheet) + "!" + cells

    return _map_refs(src, rewrite)


def move_refs(src: str, this_sheet: str, target_sheet: str, axis: str, at: int, count: int) -> str:
    """Rows (axis 'r') or columns ('c') put in (count > 0) or taken out (count < 0) at `at` on `target_sheet`:
    the references to cells there move the same way; a reference wholly inside what was taken out becomes #REF!,
    and a range losing one end ends where the cut was."""
    if not src.startswith("="):
        return src
    gone_to = at - count if count < 0 else at          # [at, gone_to) taken out

    def moved(v: int, end: bool):
        """Where index v goes; None when it was taken out (an end of a range: to the edge of the cut)."""
        if count > 0:
            return v + count if v >= at else v
        if v >= gone_to:
            return v + count
        if v >= at:
            return None
        return v

    def fix(sheet, cells):
        if (sheet or this_sheet).lower() != target_sheet.lower():          # (Sheet1!A5 and SHEET1!A5 are one cell)
            return cells
        parts = cells.split(":")
        ends = []
        for k, p in enumerate(parts):
            m = re.fullmatch(r"(\$?)([A-Za-z]{1,3})?(\$?)(\d{1,6})?", p)
            if not m or not (m.group(2) or m.group(4)):
                return cells
            ends.append([m.group(1), m.group(2), m.group(3), m.group(4)])
        out = []
        for k, (d1, letters, d2, digits) in enumerate(ends):
            if axis == "c" and letters:
                c = moved(col_index(letters), k == len(ends) - 1)
                if c is None:
                    if len(ends) == 1:
                        return "#REF!"
                    c = at if k == 0 else at - 1
                letters = col_name(c) if c >= 0 else None
                if letters is None:
                    return "#REF!"
            if axis == "r" and digits:
                r = moved(int(digits) - 1, k == len(ends) - 1)
                if r is None:
                    if len(ends) == 1:
                        return "#REF!"
                    r = at if k == 0 else at - 1
                if r < 0:
                    return "#REF!"
                digits = str(r + 1)
            out.append(f"{d1}{letters or ''}{d2}{digits or ''}")
        if len(out) == 2:                                  # both ends in what went: the whole range went
            a, b = ends[0], ends[1]
            idx = (lambda e: col_index(e[1]) if axis == "c" else int(e[3]) - 1)
            if count < 0 and (a[1] if axis == "c" else a[3]) and at <= idx(a) and idx(b) < gone_to:
                return "#REF!"
        return ":".join(out)
    return _rewrite_refs(src, fix)


def sort_refs(src: str, this_sheet: str, block: tuple, where: dict) -> str:
    """A formula in a block of rows being sorted: a reference to a cell of the block follows that cell to its new row
    (`where`: old row -> new row); everything else stays as it is: a rate on another sheet, a fixed $row, a range.
    (Each formula used to be shifted as if copied, so a reference to a table elsewhere slid down with its row.)"""
    if not src.startswith("="):
        return src
    r0, c0, r1, c1 = block

    def fix(sheet, cells):
        if sheet is not None and sheet.lower() != this_sheet.lower():
            return cells
        m = re.fullmatch(r"(\$?)([A-Za-z]{1,3})(\$?)(\d{1,6})", cells)
        if not m or m.group(3):
            return cells
        r, c = int(m.group(4)) - 1, col_index(m.group(2))
        if not (r0 <= r <= r1 and c0 <= c <= c1) or r not in where:
            return cells
        return f"{m.group(1)}{m.group(2)}{where[r] + 1}"
    return _rewrite_refs(src, fix)


def rename_sheet_refs(src: str, old: str, new: str) -> str:
    if not src.startswith("=") or "!" not in src:
        return src
    try:
        toks = tokens(src[1:])
    except Err:
        return src
    body, out, last = src[1:], [], 0
    for kind, val, a, b in toks:
        if kind == "ref":
            sheet, cells = split_ref(val)
            if sheet is not None and sheet.lower() == old.lower():
                out.append(body[last:a] + quote_sheet(new) + "!" + cells)
                last = b
    out.append(body[last:])
    return "=" + "".join(out)


def valid_name(name: str) -> bool:
    """Excel's rules for a defined name: a letter or _ first, then letters, digits, _ and dots, up to 255; never what
    reads as a cell (A1, TAX2024), R1C1 or TRUE/FALSE."""
    return (bool(re.fullmatch(r"[A-Za-z_][\w.]{0,254}", name, re.A)) and not re.fullmatch(r"[A-Za-z]{1,3}\d{1,6}", name)
            and not re.fullmatch(r"[RrCc]|[Rr]\d*[Cc]\d*", name) and name.upper() not in ("TRUE", "FALSE"))


def plain_name(ref: str) -> bool:
    """Whether a name's definition is one Sheets works out: a reference (or a constant), not a formula."""
    try:
        tree = Parser(ref.lstrip("=")).parse()
    except Err:
        return False
    if tree[0] == "neg":
        tree = tree[1]
    return tree[0] in ("ref", "num", "str", "bool", "err")


def rename_name_refs(src: str, old: str, new: str) -> str:
    """A formula using the name `old` (any case) uses `new` instead."""
    if not src.startswith("="):
        return src
    try:
        toks = tokens(src[1:])
    except Err:
        return src
    body, out, last = src[1:], [], 0
    for kind, val, a, b in toks:
        if kind == "name" and val.lower() == old.lower():
            out.append(body[last:a] + new)
            last = b
    out.append(body[last:])
    return "=" + "".join(out)


# ------------------------------------------------------------------------------------------------ working them out
class Book:
    """The workbook: sheets of cells, and the values worked out from them."""

    def __init__(self):
        self.sheets = []                 # [{"name", "raw": {(r, c): text}}]
        self._cache = {}
        self._parsed = {}
        self._bounds = {}
        self.day_first = False
        self.names = []                  # [{"name", "ref" (no "="), "scope": a sheet's name, or None for the workbook}]

    def find_name(self, name: str, s: int):
        """The name as a formula on sheet s sees it: the sheet's own first, then the workbook's (case doesn't matter)."""
        low = name.lower()
        here = self.sheets[s]["name"].lower() if 0 <= s < len(self.sheets) else None
        hits = [n for n in getattr(self, "names", ()) if n["name"].lower() == low and (n.get("scope") or "").lower() in ("", here)]
        return next((n for n in hits if n.get("scope")), hits[0] if hits else None)

    def sheet_index(self, name):
        if name is None:
            return None
        low = name.lower()
        for i, sh in enumerate(self.sheets):
            if sh["name"].lower() == low:
                return i
        return -1

    def changed(self):
        self._cache.clear()
        self._bounds = {}

    _bounds = {}

    def used(self, s: int) -> tuple:
        """(last row, last column) with anything in them on sheet s, or (-1, -1)."""
        hit = self._bounds.get(s)
        if hit is None:
            raw = self.sheets[s]["raw"]
            hit = (max(r for r, _ in raw), max(c for _, c in raw)) if raw else (-1, -1)
            self._bounds[s] = hit
        return hit

    def raw(self, s: int, r: int, c: int) -> str:
        return self.sheets[s]["raw"].get((r, c), "")

    def test_formula(self, formula: str, s: int, r: int, c: int) -> bool:
        """Whether a conditional-formatting expression is true at its current cell."""
        host, self._host = self._host, (s, r, c)
        try:
            return truth(scalar(self.eval(Parser(formula[1:]).parse(), s, set())))
        except (Err, ArithmeticError, ValueError, TypeError, IndexError, RecursionError):
            return False
        finally:
            self._host = host

    def value(self, s: int, r: int, c: int, _stack=None):
        key = (s, r, c)
        hit = self._cache.get(key)
        if hit is not None:
            return hit
        stack = _stack if _stack is not None else set()
        if key in stack:
            return Err("#CYCLE!")
        text = self.sheets[s]["raw"].get((r, c), "")
        if not text:
            v = BLANK
        elif text.startswith("=") and len(text) > 1:
            if _stack is None and not self._warming:
                try:
                    return self._top(s, r, c)
                except RecursionError:
                    # a long chain of cells, each needing the one before (a running total): worked out from its far
                    # end first, so no one step goes deep. It used to show #CYCLE!, as if it went round in a circle
                    self._warm(s, r, c)
                    try:
                        return self._top(s, r, c)
                    except RecursionError:
                        v = Err("#CYCLE!")
                        self._cache[key] = v
                        return v
            stack.add(key)
            host, self._host = self._host, key
            try:
                tree = self._parsed.get(text)
                if tree is None:
                    tree = Parser(text[1:]).parse()
                    if len(self._parsed) > 20000:
                        self._parsed.clear()
                    self._parsed[text] = tree
                v = self.eval(tree, s, stack)
                if isinstance(v, Area):                    # a range on its own: its first value (no spilling yet)
                    v = v.rows[0][0] if v.rows and v.rows[0] else BLANK
                if v is BLANK:
                    v = 0.0
                if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
                    v = Err("#NUM!")
            except Err as e:
                v = e
            except ZeroDivisionError:
                v = Err("#DIV/0!")
            except OverflowError:
                v = Err("#NUM!")                             # (too big a number: Excel's #NUM!, not #VALUE!)
            except (ValueError, TypeError, IndexError):
                v = Err("#VALUE!")
            except RecursionError:
                if _stack is not None:
                    raise                                     # (to the cell first asked for, which goes about it another way)
                v = Err("#CYCLE!")
            finally:
                stack.discard(key)
                self._host = host
            if isinstance(v, Err) and v.code in ("#NAME?", "#REF!"):
                # a function or link Sheets doesn't have: the value Excel last worked out, while the formula is as
                # it came (it showed the error, and the last value was lost from the file too)
                kept = self.sheets[s].get("cached", {}).get((r, c))
                if kept and kept[0] == text:
                    v = kept[1]
        else:
            v = literal(text, self.day_first)[0] if not text.startswith("'") else text[1:]
        self._cache[key] = v
        return v

    _warming = False
    _host = None                     # the cell being worked out (ROW() and COLUMN() with nothing in them ask it)

    def _top(self, s, r, c):
        """value() for a cell asked for from outside: a step too deep anywhere below comes back here."""
        return self.value(s, r, c, set())

    def _warm(self, s, r, c) -> None:
        """Work out the cells a formula needs from the far end of the chain first (each then finds the one before it
        already known), without going deep: a list, not recursion."""
        formulas = {}
        for si, sh in enumerate(self.sheets):
            formulas[si] = [k for k, t in sh["raw"].items() if t.startswith("=")]
        order, seen, todo = [], set(), [(s, r, c)]
        while todo and len(seen) < 200000:
            key = todo.pop()
            if key in seen:
                continue
            seen.add(key)
            order.append(key)
            text = self.sheets[key[0]]["raw"].get((key[1], key[2]), "")
            if not text.startswith("="):
                continue
            try:
                tree = self._parsed.get(text) or Parser(text[1:]).parse()
            except Err:
                continue
            nodes = [tree]
            while nodes:
                n = nodes.pop()
                if not isinstance(n, tuple) or not n:
                    continue
                if n[0] == "ref":
                    _, sheet, r0, c0, r1, c1 = n
                    si = key[0] if sheet is None else self.sheet_index(sheet)
                    if si is None or si < 0:
                        continue
                    if (r1 - r0 + 1) * (c1 - c0 + 1) <= 64:
                        todo.extend((si, rr, cc) for rr in range(r0, r1 + 1) for cc in range(c0, c1 + 1)
                                    if self.sheets[si]["raw"].get((rr, cc), "").startswith("="))
                    else:
                        todo.extend((si, rr, cc) for rr, cc in formulas[si] if r0 <= rr <= r1 and c0 <= cc <= c1)
                elif n[0] in ("fn",):
                    nodes.extend(n[2])
                elif n[0] in ("op",):
                    nodes.extend(n[2:])
                elif n[0] in ("neg", "pct"):
                    nodes.append(n[1])
                elif n[0] == "array":
                    nodes.extend(x for row in n[1] for x in row)
        self._warming = True
        try:
            for key in reversed(order):
                if key not in self._cache:
                    try:
                        self.value(*key, set())
                    except RecursionError:
                        pass
        finally:
            self._warming = False

    # -- the tree
    def eval(self, node, s, stack):
        kind = node[0]
        if kind == "num":
            return node[1]
        if kind == "str":
            return node[1]
        if kind == "bool":
            return node[1]
        if kind == "err":
            return Err(node[1])
        if kind == "blank":
            return BLANK
        if kind == "ref":
            _, sheet, r0, c0, r1, c1 = node
            si = s if sheet is None else self.sheet_index(sheet)
            if si is None or si < 0:
                raise Err("#REF!")
            if r0 == r1 and c0 == c1:
                v = self.value(si, r0, c0, stack)
                return v
            used_r, used_c = self.used(si)                   # a whole column or row: only as far as there's something
            if r1 - r0 > 2000 or c1 - c0 > 200:
                r1, c1 = min(r1, max(r0, used_r)), min(c1, max(c0, used_c))
            return Area([[self.value(si, r, c, stack) for c in range(c0, c1 + 1)] for r in range(r0, r1 + 1)], si, r0, c0)
        if kind == "array":
            return Area([[self.eval(x, s, stack) for x in row] for row in node[1]])
        if kind == "neg":
            return -num(self.eval(node[1], s, stack))
        if kind == "pct":
            return num(self.eval(node[1], s, stack)) / 100
        if kind == "op":
            return binary(node[1], self.eval(node[2], s, stack), self.eval(node[3], s, stack))
        if kind == "name":
            entry = self.find_name(node[1], s)
            if entry is None or not plain_name(entry["ref"]):      # (a formula as a name: Excel's last result is shown)
                raise Err("#NAME?")
            text = "=" + entry["ref"].lstrip("=")
            tree = self._parsed.get(text)
            if tree is None:
                tree = self._parsed[text] = Parser(text[1:]).parse()
            return self.eval(tree, s, stack)
        if kind == "fn":
            name, args = node[1], node[2]
            if name in LAZY:
                return LAZY[name](self, args, s, stack)
            fn = FUNCS.get(name) or FUNCS.get(name.replace("_XLFN.", ""))
            if fn is None:
                raise Err("#NAME?")
            vals = [self.eval(a, s, stack) for a in args]
            return fn(*vals)
        raise Err("#ERROR!")


def scalar(v):
    if isinstance(v, Area):
        if v.height == 1 and v.width == 1:
            return v.rows[0][0]
        raise Err("#VALUE!")
    return v


def num(v) -> float:
    v = scalar(v)
    if isinstance(v, Err):
        raise v
    if v is BLANK:
        return 0.0
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        val, _ = literal(v)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return float(val)
    raise Err("#VALUE!")


TEXT_MOST = 32767        # characters in one value, as in Excel (a REPT of a billion filled the memory)


def _capped(t: str) -> str:
    if len(t) > TEXT_MOST:
        raise Err("#VALUE!")
    return t


def _rept(t, n):
    t, k = text(t), int(num(n))
    if k < 0:
        raise Err("#VALUE!")
    if len(t) * k > TEXT_MOST:
        raise Err("#VALUE!")
    return t * k


def _count_arg(n) -> int:
    k = int(num(n))
    if k < 0:
        raise Err("#VALUE!")                                  # (LEFT("abc", -1) is an error in Excel, not "")
    return k


def _mid(v, s, n):
    start, k = int(num(s)), int(num(n))
    if start < 1 or k < 0:
        raise Err("#VALUE!")
    return text(v)[start - 1:start - 1 + k]


def _char(n):
    k = int(num(n))
    if not 1 <= k <= 255:
        raise Err("#VALUE!")
    return chr(k) if k < 128 else bytes([k]).decode("cp1252", errors="replace")


def _yearfrac(a, b, basis=0.0):
    a, b = num(a), num(b)
    if a > b:
        a, b = b, a
    basis = int(num(basis))
    if basis not in (0, 1, 2, 3, 4):
        raise Err("#NUM!")
    d1, d2 = to_date(int(a)).date(), to_date(int(b)).date()
    if basis in (0, 4):                                       # 30/360: US (NASD), or European
        y1, m1, e1, y2, m2, e2 = d1.year, d1.month, d1.day, d2.year, d2.month, d2.day
        if basis == 0:
            last = lambda d: (d + dt.timedelta(days=1)).month != d.month    # noqa: E731
            if d1.month == 2 and last(d1):
                if d2.month == 2 and last(d2):
                    e2 = 30
                e1 = 30
            if e2 == 31 and e1 >= 30:
                e2 = 30
            if e1 == 31:
                e1 = 30
        else:
            e1, e2 = min(e1, 30), min(e2, 30)
        return ((y2 - y1) * 360 + (m2 - m1) * 30 + (e2 - e1)) / 360
    days = (d2 - d1).days
    if basis == 2:
        return days / 360
    if basis == 3:
        return days / 365
    # actual/actual: the average length of the years it spans
    if d1.year == d2.year or (d2.year == d1.year + 1 and (d2.month, d2.day) <= (d1.month, d1.day)):
        leap = (calendar.isleap(d1.year) and d1 <= dt.date(d1.year, 2, 29)) or (calendar.isleap(d2.year) and d2 >= dt.date(d2.year, 2, 29)) \
            if d1.year != d2.year else calendar.isleap(d1.year)
        return days / (366 if leap else 365)
    years = range(d1.year, d2.year + 1)
    return days / (sum(366 if calendar.isleap(y) else 365 for y in years) / len(years))


def text(v) -> str:
    v = scalar(v)
    if isinstance(v, Err):
        raise v
    if v is BLANK:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, float):
        return general(v)
    return str(v)


def truth(v) -> bool:
    v = scalar(v)
    if isinstance(v, Err):
        raise v
    if v is BLANK:
        return False
    if isinstance(v, str):
        up = v.upper()
        if up in ("TRUE", "FALSE"):
            return up == "TRUE"
        raise Err("#VALUE!")
    return bool(v)


def general(v: float) -> str:
    if v == int(v) and abs(v) < 1e15:
        return str(int(v))
    s = f"{v:.10g}"
    return s


def compare(op: str, a, b) -> bool:
    a, b = scalar(a), scalar(b)
    for x in (a, b):
        if isinstance(x, Err):
            raise x
    rank = lambda x: 0 if isinstance(x, (int, float)) and not isinstance(x, bool) else 1 if isinstance(x, str) else 2   # noqa: E731
    if a is BLANK:
        a = "" if isinstance(b, str) else (False if isinstance(b, bool) else 0.0)
    if b is BLANK:
        b = "" if isinstance(a, str) else (False if isinstance(a, bool) else 0.0)
    if rank(a) != rank(b):
        x, y = rank(a), rank(b)
    else:
        x, y = (a.lower(), b.lower()) if isinstance(a, str) else (a, b)
    return {"=": x == y, "<>": x != y, "<": x < y, ">": x > y, "<=": x <= y, ">=": x >= y}[op]


def binary(op, a, b):
    if isinstance(a, Area) or isinstance(b, Area):
        A = a if isinstance(a, Area) else None
        B = b if isinstance(b, Area) else None
        shape = A or B
        if A and B and (A.height, A.width) != (B.height, B.width):
            if not (A.height * A.width == 1 or B.height * B.width == 1):
                raise Err("#VALUE!")
        rows = []
        for i in range(shape.height):
            row = []
            for j in range(shape.width):
                x = A.rows[min(i, A.height - 1)][min(j, A.width - 1)] if A else a
                y = B.rows[min(i, B.height - 1)][min(j, B.width - 1)] if B else b
                try:
                    row.append(binary(op, x, y))
                except Err as e:
                    row.append(e)
                except ZeroDivisionError:
                    row.append(Err("#DIV/0!"))
            rows.append(row)
        return Area(rows)
    if op in ("=", "<>", "<", ">", "<=", ">="):
        return compare(op, a, b)
    if op == "&":
        return _capped(text(a) + text(b))
    x, y = num(a), num(b)
    if op == "+":
        return x + y
    if op == "-":
        return x - y
    if op == "*":
        return x * y
    if op == "/":
        if y == 0:
            raise Err("#DIV/0!")
        return x / y
    if op == "^":
        if x == 0 and y < 0:
            raise Err("#DIV/0!")
        r = x ** y
        if isinstance(r, complex):
            raise Err("#NUM!")
        return float(r)
    raise Err("#ERROR!")


# ------------------------------------------------------------------------------------------------ the functions
def flat(args, keep_text_args=False):
    """Every value in the arguments, ranges opened up."""
    for a in args:
        if isinstance(a, Area):
            yield from a.flat()
        else:
            yield a


def numbers(args):
    """The numbers among the arguments (Excel's way: in a range only numbers count; typed straight in, numbers,
    true/false and number-like text)."""
    out = []
    for a in args:
        if isinstance(a, Area):
            for v in a.flat():
                if isinstance(v, Err):
                    raise v
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    out.append(float(v))
        elif a is BLANK:
            continue
        else:
            out.append(num(a))
    return out


def criterion(spec):
    """A test from SUMIF's criteria: 5, ">5", "<>x", "a*", "=", ..."""
    spec = scalar(spec)
    if isinstance(spec, (int, float)) and not isinstance(spec, bool):
        return lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and float(v) == float(spec)
    if isinstance(spec, bool):
        return lambda v: v is spec
    s = text(spec)
    m = re.match(r"(<>|<=|>=|=|<|>)?(.*)", s, re.S)
    op, rest = m.group(1) or "=", m.group(2)
    val, _ = literal(rest) if rest else (BLANK, "")
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        def test(v):
            if not (isinstance(v, (int, float)) and not isinstance(v, bool)):
                return op == "<>"
            return {"=": v == val, "<>": v != val, "<": v < val, ">": v > val, "<=": v <= val, ">=": v >= val}[op]
        return test
    if rest == "" and op in ("=", "<>"):
        return (lambda v: v is BLANK or v == "") if op == "=" else (lambda v: not (v is BLANK or v == ""))
    if any(ch in rest for ch in "*?~"):
        pat = re.compile("".join(".*" if ch == "*" else "." if ch == "?" else re.escape(ch) for ch in rest), re.I | re.S)
        hit = lambda v: isinstance(v, str) and pat.fullmatch(v) is not None      # noqa: E731
        return hit if op == "=" else (lambda v: not hit(v))
    low = rest.lower()
    if op == "=":
        return lambda v: isinstance(v, str) and v.lower() == low
    if op == "<>":
        return lambda v: not (isinstance(v, str) and v.lower() == low)
    return lambda v: isinstance(v, str) and {"<": v.lower() < low, ">": v.lower() > low, "<=": v.lower() <= low, ">=": v.lower() >= low}[op]


def _ifs(agg, target, *pairs):
    if len(pairs) % 2:
        raise Err("#VALUE!")
    tests = [(p if isinstance(p, Area) else Area([[p]]), criterion(c)) for p, c in zip(pairs[::2], pairs[1::2])]
    target = target if isinstance(target, Area) else Area([[target]])
    picked = []
    for i in range(target.height):
        for j in range(target.width):
            if all(i < a.height and j < a.width and t(a.rows[i][j]) for a, t in tests):
                v = target.rows[i][j]
                picked.append(v)
    return agg(picked)


def _sum_of(vals):
    return math.fsum(float(v) for v in vals if isinstance(v, (int, float)) and not isinstance(v, bool))


def _avg_of(vals):
    xs = [float(v) for v in vals if isinstance(v, (int, float)) and not isinstance(v, bool)]
    if not xs:
        raise Err("#DIV/0!")
    return math.fsum(xs) / len(xs)


def _lookup_eq(a, b, exact=True):
    if isinstance(a, str) and isinstance(b, str):
        if exact and any(ch in b for ch in "*?"):
            return criterion(b)(a)
        return a.lower() == b.lower()
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool):
        return float(a) == float(b)
    return a == b


def _match(value, values, mode=1.0):
    value = scalar(value)
    mode = int(num(mode))
    if mode == 0:
        for i, v in enumerate(values):
            if _lookup_eq(v, value):
                return i
        raise Err("#N/A")
    best = None
    for i, v in enumerate(values):                      # sorted: the last one not past it (or not before it, for -1)
        if v is BLANK or type(v) is not type(value) and not (isinstance(v, (int, float)) and isinstance(value, (int, float))):
            continue
        try:
            ok = compare("<=", v, value) if mode > 0 else compare(">=", v, value)
        except Err:
            continue
        if ok:
            best = i
        else:
            break
    if best is None:
        raise Err("#N/A")
    return best


def _vlookup(value, table, col, approx=True, horizontal=False):
    if not isinstance(table, Area):
        raise Err("#VALUE!")
    col = int(num(col)) - 1
    rows = table.rows if not horizontal else [list(x) for x in zip(*table.rows)]
    if col < 0 or (rows and col >= len(rows[0])):
        raise Err("#REF!")
    keys = [r[0] for r in rows]
    exact = not truth(approx) if approx is not BLANK else True
    i = _match(value, keys, 0 if exact else 1)
    return rows[i][col]


def _xlookup(value, look, back, missing=None, mode=0.0, *_):
    lv = list(look.flat()) if isinstance(look, Area) else [look]
    mode = int(num(mode)) if mode is not None and mode is not BLANK else 0
    value = scalar(value)
    idx = None
    for i, v in enumerate(lv):
        if _lookup_eq(v, value, exact=True):
            idx = i
            break
    if idx is None and mode in (-1, 1):
        cands = [(v, i) for i, v in enumerate(lv) if isinstance(v, (int, float)) and isinstance(value, (int, float))]
        cands = [c for c in cands if (c[0] < value if mode == -1 else c[0] > value)]
        if cands:
            idx = (max(cands) if mode == -1 else min(cands))[1]
    if idx is None:
        if missing is not None and missing is not BLANK:
            return missing
        raise Err("#N/A")
    if isinstance(back, Area):
        if back.height == len(lv) and back.width >= 1 and look.height == len(lv):
            return back.rows[idx][0] if back.width == 1 else Area([back.rows[idx]])
        flatb = list(back.flat())
        return flatb[idx] if idx < len(flatb) else Err("#N/A")
    return back


def _index(area, row, col=None):
    if not isinstance(area, Area):
        return area
    r = int(num(row)) if row is not BLANK else 0
    c = int(num(col)) if col is not None and col is not BLANK else 0
    if area.height == 1 and col is None:
        r, c = 1, r
    if r < 0 or c < 0 or r > area.height or c > area.width:
        raise Err("#REF!")
    if r == 0:
        return Area([[row_[c - 1]] for row_ in area.rows])
    if c == 0:
        return Area([area.rows[r - 1]]) if area.width > 1 else area.rows[r - 1][0]
    return area.rows[r - 1][c - 1]


def _text_fmt(v, fmt):
    return format_value(v, text(fmt))


def _round(v, d, how):
    x, d = num(v), int(num(d)) if d is not BLANK else 0
    f = 10 ** d
    if how == "half":
        q = abs(x) * f
        r = math.floor(q + 0.5 + 1e-9)
        return math.copysign(r / f, x) if x else 0.0
    if how == "up":
        return math.copysign(math.ceil(abs(x) * f - 1e-9) / f, x)
    return math.copysign(math.floor(abs(x) * f + 1e-9) / f, x)


def _mround(v, m):
    x, multiple = num(v), num(m)
    if not x or not multiple:
        return 0.0
    if not math.isfinite(x) or not math.isfinite(multiple) or (x < 0) != (multiple < 0):
        raise Err("#NUM!")
    # Divide the decimal representations so decimal ties survive binary floating point.
    value, step = Decimal(str(x)), Decimal(str(multiple))
    return float((value / step).to_integral_value(rounding=ROUND_HALF_UP) * step)


def _dollar(v, d=2.0):
    x, places = num(v), int(num(d))
    if places < 0:
        x = _round(x, places, "half")
    return format_value(x, "$#,##0" + ("." + "0" * places if places > 0 else ""))


def _second(v):
    d = to_date(num(v))
    return float((d.second + (d.microsecond >= 500_000)) % 60)


def _date(y, m, d):
    y, m, d = int(num(y)), int(num(m)), int(num(d))
    if y < 1900:
        y += 1900
    y += (m - 1) // 12
    m = (m - 1) % 12 + 1
    base = dt.date(y, m, 1)
    return from_date(base) + d - 1


def _edate(start, months, end_of_month=False):
    d = to_date(num(start)).date()
    m = d.month - 1 + int(num(months))
    y, m = d.year + m // 12, m % 12 + 1
    last = calendar.monthrange(y, m)[1]
    return from_date(dt.date(y, m, last if end_of_month else min(d.day, last)))


def _datedif(a, b, unit):
    d1, d2 = to_date(num(a)).date(), to_date(num(b)).date()
    if d1 > d2:
        raise Err("#NUM!")
    u = text(unit).upper()
    months = (d2.year - d1.year) * 12 + d2.month - d1.month - (1 if d2.day < d1.day else 0)
    if u == "D":
        return float((d2 - d1).days)
    if u == "M":
        return float(months)
    if u == "Y":
        return float(months // 12)
    if u == "YM":
        return float(months % 12)
    if u == "MD":                                     # the days, as if in the same month
        if d2.day >= d1.day:
            return float(d2.day - d1.day)
        py, pm = (d2.year, d2.month - 1) if d2.month > 1 else (d2.year - 1, 12)
        return float(calendar.monthrange(py, pm)[1] - d1.day + d2.day)
    if u == "YD":
        x = d1.replace(year=d2.year)
        if x > d2:
            x = d1.replace(year=d2.year - 1)
        return float((d2 - x).days)
    raise Err("#NUM!")


def _networkdays(a, b, holidays=None):
    d1, d2 = to_date(num(a)).date(), to_date(num(b)).date()
    sign = 1
    if d1 > d2:
        d1, d2, sign = d2, d1, -1
    off = {to_date(v).date() for v in numbers([holidays])} if holidays is not None and holidays is not BLANK else set()
    n = sum(1 for k in range((d2 - d1).days + 1) if (d1 + dt.timedelta(k)).weekday() < 5 and (d1 + dt.timedelta(k)) not in off)
    return float(n * sign)


def _workday(start, days, holidays=None):
    d = to_date(num(start)).date()
    n = int(num(days))
    off = {to_date(v).date() for v in numbers([holidays])} if holidays is not None and holidays is not BLANK else set()
    step = 1 if n >= 0 else -1
    while n:
        d += dt.timedelta(step)
        if d.weekday() < 5 and d not in off:
            n -= step
    return from_date(d)


def _pmt(rate, nper, pv, fv=0.0, when=0.0):
    r, n, p, f, w = num(rate), num(nper), num(pv), num(fv) if fv is not BLANK else 0.0, num(when) if when is not BLANK else 0.0
    if n == 0:
        raise Err("#NUM!")
    if r == 0:
        return -(p + f) / n
    g = (1 + r) ** n
    return -(r * (p * g + f)) / ((1 + r * w) * (g - 1))


def _fv(rate, nper, pmt, pv=0.0, when=0.0):
    r, n, m, p, w = num(rate), num(nper), num(pmt), num(pv) if pv is not BLANK else 0.0, num(when) if when is not BLANK else 0.0
    if r == 0:
        return -(p + m * n)
    g = (1 + r) ** n
    return -(p * g + m * (1 + r * w) * (g - 1) / r)


def _pv(rate, nper, pmt, fv=0.0, when=0.0):
    r, n, m, f, w = num(rate), num(nper), num(pmt), num(fv) if fv is not BLANK else 0.0, num(when) if when is not BLANK else 0.0
    if r == 0:
        return -(f + m * n)
    g = (1 + r) ** n
    return -(f + m * (1 + r * w) * (g - 1) / r) / g


def _nper(rate, pmt, pv, fv=0.0, when=0.0):
    r, m, p, f, w = num(rate), num(pmt), num(pv), num(fv) if fv is not BLANK else 0.0, num(when) if when is not BLANK else 0.0
    if r == 0:
        if m == 0:
            raise Err("#NUM!")
        return -(p + f) / m
    z = m * (1 + r * w) / r
    if (-f + z) / (p + z) <= 0:
        raise Err("#NUM!")
    return math.log((-f + z) / (p + z)) / math.log(1 + r)


def _npv(rate, *flows):
    r = num(rate)
    return math.fsum(v / (1 + r) ** (i + 1) for i, v in enumerate(numbers(flows)))


def _irr(values, guess=0.1):
    flows = numbers([values])
    r = num(guess) if guess is not BLANK else 0.1
    for _ in range(100):
        f = sum(v / (1 + r) ** i for i, v in enumerate(flows))
        d = sum(-i * v / (1 + r) ** (i + 1) for i, v in enumerate(flows))
        if d == 0:
            break
        nr = r - f / d
        if abs(nr - r) < 1e-10:
            return nr
        r = nr
    raise Err("#NUM!")


def _rate(nper, pmt, pv, fv=0.0, when=0.0, guess=0.1):
    n, m, p = num(nper), num(pmt), num(pv)
    f = num(fv) if fv is not BLANK else 0.0
    w = num(when) if when is not BLANK else 0.0
    r = num(guess) if guess is not BLANK else 0.1
    for _ in range(200):
        if abs(r) < 1e-12:
            r = 1e-12
        g = (1 + r) ** n
        y = p * g + m * (1 + r * w) * (g - 1) / r + f
        dg = n * (1 + r) ** (n - 1)
        dy = p * dg + m * ((1 + r * w) * (dg * r - (g - 1)) / r ** 2 + w * (g - 1) / r)
        if dy == 0:
            break
        nr = r - y / dy
        if abs(nr - r) < 1e-12:
            return nr
        r = nr
    raise Err("#NUM!")


def _textjoin(sep, skip, *args):
    s, sk = text(sep), truth(skip)
    parts = [text(v) for v in flat(args)]
    return _capped(s.join(p for p in parts if not (sk and p == "")))


def _proper(v):
    return re.sub(r"[A-Za-z]+", lambda m: m.group(0)[0].upper() + m.group(0)[1:].lower(), text(v))


def _find(needle, hay, start=1.0, case=True):
    n, h, st = text(needle), text(hay), int(num(start)) if start is not BLANK else 1
    if st < 1 or st > len(h) + 1:
        raise Err("#VALUE!")
    if case:
        i = h.find(n, st - 1)
    else:
        if any(ch in n for ch in "*?"):
            pat = re.compile("".join(".*?" if ch == "*" else "." if ch == "?" else re.escape(ch) for ch in n), re.I)
            m = pat.search(h, st - 1)
            i = m.start() if m else -1
        else:
            i = h.lower().find(n.lower(), st - 1)
    if i < 0:
        raise Err("#VALUE!")
    return float(i + 1)


def _substitute(t, old, new, which=None):
    t, o, n = text(t), text(old), text(new)
    if not o:
        return t
    if which is None or which is BLANK:
        return t.replace(o, n)
    k, idx = int(num(which)), -1
    for _ in range(k):
        idx = t.find(o, idx + 1)
        if idx < 0:
            return t
    return t[:idx] + n + t[idx + len(o):]


def _switch(value, *rest):
    v = scalar(value)
    pairs = list(rest)
    default = pairs.pop() if len(pairs) % 2 else None
    for a, b in zip(pairs[::2], pairs[1::2]):
        if _lookup_eq(v, scalar(a), exact=False):
            return b
    if default is None:
        raise Err("#N/A")
    return default


def _percentile(area, k, exclusive=False):
    xs = sorted(numbers([area]))
    p = num(k)
    if not xs or not 0 <= p <= 1:
        raise Err("#NUM!")
    pos = p * (len(xs) - 1)
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def _rank(v, area, order=0.0):
    x = num(v)
    xs = numbers([area])
    if x not in xs:
        raise Err("#N/A")
    asc = order is not BLANK and num(order) != 0
    return float(1 + sum(1 for y in xs if (y < x if asc else y > x)))


def _countif(area, spec):
    t = criterion(spec)
    return float(sum(1 for v in (area.flat() if isinstance(area, Area) else [area]) if t(v)))


def _choose(i, *opts):
    k = int(num(i))
    if not 1 <= k <= len(opts):
        raise Err("#VALUE!")
    return opts[k - 1]


def _weeknum(d, kind=1.0):
    day = to_date(num(d)).date()
    k = int(num(kind)) if kind is not BLANK else 1
    if k == 21:
        return float(day.isocalendar()[1])
    first = dt.date(day.year, 1, 1)
    start = 6 if k == 1 else 0                         # weeks start on Sunday (1) or Monday (2)
    offset = (first.weekday() - start) % 7
    return float((day - first).days + offset) // 7 + 1


def _sumproduct(*areas):
    rows = [list(a.flat()) if isinstance(a, Area) else [a] for a in areas]
    n = len(rows[0])
    if any(len(r) != n for r in rows):
        raise Err("#VALUE!")
    total = 0.0
    for k in range(n):
        p = 1.0
        for r in rows:
            v = r[k]
            p *= float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else (1.0 if v is True else 0.0)
        total += p
    return total


def _value(v):
    v = scalar(v)
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    val, _ = literal(text(v))
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val)
    raise Err("#VALUE!")


def _unique_rows(area):
    seen, out = set(), []
    rows = area.rows if isinstance(area, Area) else [[area]]
    for row in rows:
        key = tuple(str(v).lower() if isinstance(v, str) else v for v in row)
        if key not in seen:
            seen.add(key)
            out.append(row)
    return Area(out)


def _sort_rows(area, idx=1.0, order=1.0):
    rows = list(area.rows) if isinstance(area, Area) else [[area]]
    k = int(num(idx)) - 1 if idx is not BLANK else 0
    desc = order is not BLANK and num(order) < 0
    key = lambda r: (0, float(r[k])) if isinstance(r[k], (int, float)) and not isinstance(r[k], bool) else (1, str(r[k]).lower())   # noqa: E731
    return Area(sorted(rows, key=key, reverse=desc))


def _filter_rows(area, include, empty=None):
    rows = area.rows if isinstance(area, Area) else [[area]]
    flags = list(include.flat()) if isinstance(include, Area) else [include]
    out = [row for row, f in zip(rows, flags) if truth(f)]
    if not out:
        if empty is not None:
            return empty
        raise Err("#N/A")
    return Area(out)


def _nonzero(v, msg="#NUM!"):
    if v == 0:
        raise Err(msg)
    return v


def _stdev(args, pop):
    xs = numbers(args)
    if len(xs) < (1 if pop else 2):
        raise Err("#DIV/0!")
    return statistics.pstdev(xs) if pop else statistics.stdev(xs)


def _var(args, pop):
    xs = numbers(args)
    if len(xs) < (1 if pop else 2):
        raise Err("#DIV/0!")
    return statistics.pvariance(xs) if pop else statistics.variance(xs)


def _mode(*a):
    xs = numbers(a)
    if not xs:
        raise Err("#N/A")
    counts = {}
    for x in xs:
        counts[x] = counts.get(x, 0) + 1
    best = max(counts.values())
    if best == 1:
        raise Err("#N/A")
    return next(x for x in xs if counts[x] == best)


def _large(area, k, small=False):
    xs = sorted(numbers([area]), reverse=not small)
    k = int(num(k))
    if not 1 <= k <= len(xs):
        raise Err("#NUM!")
    return xs[k - 1]


def _ceiling(x, sig=1.0):
    x, s = num(x), num(sig) if sig is not BLANK else 1.0
    if s == 0:
        return 0.0
    return math.ceil(x / s - 1e-12) * s


def _floor(x, sig=1.0):
    x, s = num(x), num(sig) if sig is not BLANK else 1.0
    if s == 0:
        raise Err("#DIV/0!")
    return math.floor(x / s + 1e-12) * s


def _log(x, base=10.0):
    v, b = num(x), num(base) if base is not BLANK else 10.0
    if v <= 0 or b <= 0 or b == 1:
        raise Err("#NUM!")
    return math.log(v, b)


def _sqrt(x):
    v = num(x)
    if v < 0:
        raise Err("#NUM!")
    return math.sqrt(v)


def _ln(x):
    v = num(x)
    if v <= 0:
        raise Err("#NUM!")
    return math.log(v)


def _iserr(v):
    return isinstance(scalar(v) if not isinstance(v, Area) else v, Err)


FUNCS = {
    # maths
    "SUM": lambda *a: math.fsum(numbers(a)), "PRODUCT": lambda *a: math.prod(numbers(a)) if numbers(a) else 0.0,
    "AVERAGE": lambda *a: math.fsum(numbers(a)) / _nonzero(len(numbers(a)), "#DIV/0!"),
    "AVERAGEA": lambda *a: math.fsum(num(v) if not isinstance(v, str) else 0.0 for v in flat(a) if v is not BLANK) / _nonzero(sum(1 for v in flat(a) if v is not BLANK), "#DIV/0!"),
    "MIN": lambda *a: min(numbers(a), default=0.0), "MAX": lambda *a: max(numbers(a), default=0.0),
    "COUNT": lambda *a: float(sum(1 for v in flat(a) if isinstance(v, (int, float)) and not isinstance(v, bool))),
    "COUNTA": lambda *a: float(sum(1 for v in flat(a) if v is not BLANK and v != "")),
    "COUNTBLANK": lambda *a: float(sum(1 for v in flat(a) if v is BLANK or v == "")),
    "ROUND": lambda v, d=0.0: _round(v, d, "half"), "ROUNDUP": lambda v, d=0.0: _round(v, d, "up"), "ROUNDDOWN": lambda v, d=0.0: _round(v, d, "down"),
    "INT": lambda v: float(math.floor(num(v))), "TRUNC": lambda v, d=0.0: _round(v, d, "down"), "ABS": lambda v: abs(num(v)),
    "SQRT": _sqrt, "POWER": lambda a, b: binary("^", a, b), "MOD": lambda a, b: num(a) - num(b) * math.floor(num(a) / _nonzero(num(b), "#DIV/0!")),
    "EXP": lambda v: math.exp(num(v)), "LN": _ln, "LOG": _log, "LOG10": lambda v: _log(v, 10.0), "PI": lambda: math.pi,
    "RAND": lambda: random.random(), "RANDBETWEEN": lambda a, b: float(random.randint(math.ceil(num(a)), math.floor(num(b)))),
    "CEILING": _ceiling, "CEILING.MATH": _ceiling, "FLOOR": _floor, "FLOOR.MATH": _floor, "SIGN": lambda v: float((num(v) > 0) - (num(v) < 0)),
    "MROUND": _mround, "EVEN": lambda v: math.copysign(math.ceil(abs(num(v)) / 2) * 2, num(v)),
    "ODD": lambda v: math.copysign(math.ceil((abs(num(v)) - 1) / 2) * 2 + 1, num(v)), "QUOTIENT": lambda a, b: float(int(num(a) / _nonzero(num(b), "#DIV/0!"))),
    "MEDIAN": lambda *a: statistics.median(numbers(a)) if numbers(a) else (_ for _ in ()).throw(Err("#NUM!")),
    "MODE": _mode, "MODE.SNGL": _mode,
    "STDEV": lambda *a: _stdev(a, False), "STDEV.S": lambda *a: _stdev(a, False), "STDEV.P": lambda *a: _stdev(a, True), "STDEVP": lambda *a: _stdev(a, True),
    "VAR": lambda *a: _var(a, False), "VAR.S": lambda *a: _var(a, False), "VAR.P": lambda *a: _var(a, True), "VARP": lambda *a: _var(a, True),
    "LARGE": lambda a, k: _large(a, k), "SMALL": lambda a, k: _large(a, k, True),
    "RANK": _rank, "RANK.EQ": _rank, "PERCENTILE": _percentile, "PERCENTILE.INC": _percentile,
    "QUARTILE": lambda a, q: _percentile(a, num(q) / 4), "QUARTILE.INC": lambda a, q: _percentile(a, num(q) / 4),
    "SUMPRODUCT": _sumproduct, "SUMSQ": lambda *a: math.fsum(x * x for x in numbers(a)),
    "SUMIF": lambda area, spec, target=None: _ifs(_sum_of, target if target is not None else area, area, spec),
    "SUMIFS": lambda target, *pairs: _ifs(_sum_of, target, *pairs),
    "AVERAGEIF": lambda area, spec, target=None: _ifs(_avg_of, target if target is not None else area, area, spec),
    "AVERAGEIFS": lambda target, *pairs: _ifs(_avg_of, target, *pairs),
    "COUNTIF": _countif, "COUNTIFS": lambda *pairs: _ifs(lambda vals: float(len(vals)), pairs[0], *pairs),
    "MAXIFS": lambda target, *pairs: _ifs(lambda vals: max([float(v) for v in vals if isinstance(v, (int, float)) and not isinstance(v, bool)], default=0.0), target, *pairs),
    "MINIFS": lambda target, *pairs: _ifs(lambda vals: min([float(v) for v in vals if isinstance(v, (int, float)) and not isinstance(v, bool)], default=0.0), target, *pairs),
    "FACT": lambda v: float(math.factorial(int(num(v)))) if num(v) >= 0 else (_ for _ in ()).throw(Err("#NUM!")),
    "GCD": lambda *a: float(math.gcd(*[int(x) for x in numbers(a)])), "LCM": lambda *a: float(math.lcm(*[int(x) for x in numbers(a)])),
    "DEGREES": lambda v: math.degrees(num(v)), "RADIANS": lambda v: math.radians(num(v)),
    "SIN": lambda v: math.sin(num(v)), "COS": lambda v: math.cos(num(v)), "TAN": lambda v: math.tan(num(v)),
    "ASIN": lambda v: math.asin(num(v)), "ACOS": lambda v: math.acos(num(v)), "ATAN": lambda v: math.atan(num(v)), "ATAN2": lambda x, y: math.atan2(num(y), num(x)),
    # logic
    "IF": None, "IFS": None, "IFERROR": None, "IFNA": None, "AND": None, "OR": None,   # (worked out lazily: see LAZY)
    "NOT": lambda v: not truth(v), "XOR": lambda *a: sum(1 for v in flat(a) if truth(v)) % 2 == 1,
    "TRUE": lambda: True, "FALSE": lambda: False, "SWITCH": _switch, "CHOOSE": _choose, "NA": lambda: (_ for _ in ()).throw(Err("#N/A")),
    # lookups
    "VLOOKUP": lambda v, t, c, a=True: _vlookup(v, t, c, a), "HLOOKUP": lambda v, t, r, a=True: _vlookup(v, t, r, a, horizontal=True),
    "XLOOKUP": _xlookup, "INDEX": _index,
    "MATCH": lambda v, area, mode=1.0: float(_match(v, list(area.flat()) if isinstance(area, Area) else [area], mode) + 1),
    "XMATCH": lambda v, area, mode=0.0: float(_match(v, list(area.flat()) if isinstance(area, Area) else [area], mode) + 1),
    "ROWS": lambda a: float(a.height if isinstance(a, Area) else 1), "COLUMNS": lambda a: float(a.width if isinstance(a, Area) else 1),
    "UNIQUE": _unique_rows, "SORT": _sort_rows, "FILTER": _filter_rows, "TRANSPOSE": lambda a: Area([list(r) for r in zip(*a.rows)]) if isinstance(a, Area) else a,
    # text
    "LEN": lambda v: float(len(text(v))), "UPPER": lambda v: text(v).upper(), "LOWER": lambda v: text(v).lower(), "PROPER": _proper,
    "TRIM": lambda v: " ".join(text(v).split()), "CLEAN": lambda v: "".join(ch for ch in text(v) if ch >= " "),
    "LEFT": lambda v, n=1.0: text(v)[:_count_arg(n)], "RIGHT": lambda v, n=1.0: text(v)[-_count_arg(n):] if _count_arg(n) > 0 else "",
    "MID": lambda v, s, n: _mid(v, s, n),
    "FIND": lambda a, b, s=1.0: _find(a, b, s, True), "SEARCH": lambda a, b, s=1.0: _find(a, b, s, False),
    "SUBSTITUTE": _substitute, "REPLACE": lambda t, s, n, new: text(t)[:int(num(s)) - 1] + text(new) + text(t)[int(num(s)) - 1 + int(num(n)):],
    "CONCAT": lambda *a: _capped("".join(text(v) for v in flat(a))), "CONCATENATE": lambda *a: _capped("".join(text(v) for v in a)),
    "TEXTJOIN": _textjoin, "TEXT": _text_fmt, "VALUE": _value, "NUMBERVALUE": _value, "REPT": _rept,
    "EXACT": lambda a, b: text(a) == text(b), "CHAR": _char, "CODE": lambda t: float(ord(text(t)[0])) if text(t) else (_ for _ in ()).throw(Err("#VALUE!")),
    "UNICHAR": lambda n: chr(int(num(n))), "UNICODE": lambda t: float(ord(text(t)[0])) if text(t) else (_ for _ in ()).throw(Err("#VALUE!")),
    "T": lambda v: scalar(v) if isinstance(scalar(v), str) else "", "N": lambda v: num(v) if not isinstance(scalar(v), str) else 0.0,
    "DOLLAR": _dollar,
    "FIXED": lambda v, d=2.0, nc=False: format_value(_round(v, d, "half"), ("0" if truth(nc) else "#,##0") + ("." + "0" * int(num(d)) if int(num(d)) > 0 else "")),
    # dates
    "TODAY": lambda: float(from_date(dt.date.today())), "NOW": lambda: from_date(dt.datetime.now()),
    "DATE": _date, "TIME": lambda h, m, s: (num(h) * 3600 + num(m) * 60 + num(s)) % 86400 / 86400,
    "YEAR": lambda d: float(to_date(num(d)).year), "MONTH": lambda d: float(to_date(num(d)).month), "DAY": lambda d: float(to_date(num(d)).day),
    "HOUR": lambda d: float(to_date(num(d)).hour), "MINUTE": lambda d: float(to_date(num(d)).minute),
    "SECOND": _second,
    "WEEKDAY": lambda d, k=1.0: float({1: (to_date(num(d)).weekday() + 1) % 7 + 1, 2: to_date(num(d)).weekday() + 1, 3: to_date(num(d)).weekday()}[int(num(k)) if k is not BLANK else 1]),
    "WEEKNUM": _weeknum, "ISOWEEKNUM": lambda d: float(to_date(num(d)).isocalendar()[1]),
    "EDATE": lambda s, m: _edate(s, m), "EOMONTH": lambda s, m: _edate(s, m, True), "DATEDIF": _datedif,
    "DAYS": lambda a, b: float(math.floor(num(a)) - math.floor(num(b))), "NETWORKDAYS": _networkdays, "WORKDAY": _workday,
    "DATEVALUE": lambda t: float(math.floor(_value(t))), "TIMEVALUE": lambda t: _value(t) % 1,
    "YEARFRAC": _yearfrac,
    # information
    "ISBLANK": lambda v: scalar(v) is BLANK, "ISNUMBER": lambda v: isinstance(scalar(v), (int, float)) and not isinstance(scalar(v), bool),
    "ISTEXT": lambda v: isinstance(scalar(v), str), "ISNONTEXT": lambda v: not isinstance(scalar(v), str), "ISLOGICAL": lambda v: isinstance(scalar(v), bool),
    "ISERROR": _iserr, "ISERR": lambda v: _iserr(v) and scalar(v) != Err("#N/A"), "ISNA": lambda v: scalar(v) == Err("#N/A") if not isinstance(v, Area) else False,   # (LAZY has them)
    "ISEVEN": lambda v: int(num(v)) % 2 == 0, "ISODD": lambda v: int(num(v)) % 2 == 1,
    # money
    "PMT": _pmt, "FV": _fv, "PV": _pv, "NPER": _nper, "NPV": _npv, "IRR": _irr, "RATE": _rate,
    "IPMT": lambda r, per, n, pv, fv=0.0, w=0.0: _ipmt(r, per, n, pv, fv, w), "PPMT": lambda r, per, n, pv, fv=0.0, w=0.0: _pmt(r, n, pv, fv, w) - _ipmt(r, per, n, pv, fv, w),
}


def _ipmt(rate, per, nper, pv, fv=0.0, when=0.0):
    r, p = num(rate), int(num(per))
    payment = _pmt(rate, nper, pv, fv, when)
    balance = _fv(rate, p - 1, payment, pv, when)
    return balance * r if not (num(when) if when is not BLANK else 0) else (balance - payment) * r if p > 1 else 0.0


def _lazy_if(book, args, s, stack):
    if len(args) < 1:
        raise Err("#VALUE!")
    cond = book.eval(args[0], s, stack)
    if isinstance(cond, Area):
        return Area([[book.eval(args[1], s, stack) if truth(v) else (book.eval(args[2], s, stack) if len(args) > 2 else False) for v in row] for row in cond.rows])
    if truth(cond):
        return book.eval(args[1], s, stack) if len(args) > 1 else True
    return book.eval(args[2], s, stack) if len(args) > 2 else False


def _lazy_ifs(book, args, s, stack):
    for c, v in zip(args[::2], args[1::2]):
        if truth(book.eval(c, s, stack)):
            return book.eval(v, s, stack)
    raise Err("#N/A")


def _lazy_iferror(book, args, s, stack, only=None):
    try:
        v = book.eval(args[0], s, stack)
        if isinstance(v, Area):
            return v
        if isinstance(v, Err) and (only is None or v.code == only):
            return book.eval(args[1], s, stack)
        return v
    except Err as e:
        if only is None or e.code == only:
            return book.eval(args[1], s, stack)
        raise
    except ZeroDivisionError:
        if only is None:
            return book.eval(args[1], s, stack)
        raise


def _lazy_bool(book, args, s, stack, every):
    vals = []
    for a in args:
        v = book.eval(a, s, stack)
        for x in (v.flat() if isinstance(v, Area) else [v]):
            if isinstance(x, Err):
                raise x
            if x is BLANK or isinstance(x, str) and isinstance(v, Area):
                continue
            vals.append(truth(x))
    if not vals:
        raise Err("#VALUE!")
    return all(vals) if every else any(vals)


def _lazy_is(book, args, s, stack, which):
    """ISERROR, ISERR, ISNA: about what their argument works out to, error included (an error worked out inside it,
    as in ISERROR(1/0), used to come out as the error itself)."""
    if len(args) != 1:
        raise Err("#VALUE!")
    try:
        v = book.eval(args[0], s, stack)
    except Err as e:
        v = e
    except ZeroDivisionError:
        v = Err("#DIV/0!")
    except OverflowError:
        v = Err("#NUM!")
    except (ValueError, TypeError, IndexError):
        v = Err("#VALUE!")
    if isinstance(v, Area):
        v = v.rows[0][0] if v.rows and v.rows[0] else BLANK
    if which == "NA":
        return v == Err("#N/A")
    return isinstance(v, Err) and (which == "ERROR" or v != Err("#N/A"))


def _lazy_row(book, args, s, stack, col=False):
    if not args:
        host = book._host                                    # ROW() alone: the row of the cell it's in
        if host is None:
            raise Err("#VALUE!")
        return float((host[2] if col else host[1]) + 1)
    node = args[0]
    if node[0] != "ref":
        raise Err("#VALUE!")
    return float((node[3] if col else node[2]) + 1)


LAZY = {"IF": _lazy_if, "IFS": _lazy_ifs, "IFERROR": _lazy_iferror,
        "IFNA": lambda b, a, s, st: _lazy_iferror(b, a, s, st, "#N/A"),
        "AND": lambda b, a, s, st: _lazy_bool(b, a, s, st, True), "OR": lambda b, a, s, st: _lazy_bool(b, a, s, st, False),
        "ROW": _lazy_row, "COLUMN": lambda b, a, s, st: _lazy_row(b, a, s, st, True),
        "ISERROR": lambda b, a, s, st: _lazy_is(b, a, s, st, "ERROR"), "ISERR": lambda b, a, s, st: _lazy_is(b, a, s, st, "ERR"),
        "ISNA": lambda b, a, s, st: _lazy_is(b, a, s, st, "NA")}
FUNCS = {k: v for k, v in FUNCS.items() if v is not None}
NAMES = sorted(set(FUNCS) | set(LAZY))


# ------------------------------------------------------------------------------------------------ showing values
def _thousands(s: str) -> str:
    head, _, tail = s.partition(".")
    neg = head.startswith("-")
    head = head.lstrip("-")
    out = ""
    while len(head) > 3:
        out = "," + head[-3:] + out
        head = head[:-3]
    return ("-" if neg else "") + head + out + ("." + tail if tail else "")


def format_value(v, fmt: str = "") -> str:
    """A value as it shows in its cell, by its number format (a subset of Excel's codes)."""
    if isinstance(v, Area):
        v = v.rows[0][0] if v.rows and v.rows[0] else BLANK
    if v is BLANK:
        return ""
    if isinstance(v, Err):
        return v.code
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, str):
        return v
    x = float(v)
    f = fmt or "General"
    if f in ("General", ""):
        if x == int(x) and abs(x) < 1e15:
            return str(int(x))
        if abs(x) >= 1e11 or (abs(x) < 1e-9 and x != 0):
            return f"{x:.5E}"
        s = f"{x:.10f}".rstrip("0").rstrip(".")
        digits = len(s.replace("-", "").replace(".", ""))
        if digits > 11:
            s = f"{x:.{max(0, 10 - len(str(int(abs(x)))))}f}".rstrip("0").rstrip(".")
        return s
    if f == "@":
        return general(x)
    if f in ("short-date", "yyyy-mm-dd", "d mmm yyyy", "mmm d, yyyy", "yyyy-mm-dd hh:mm", "m/d/yyyy", "d/m/yyyy", "dd/mm/yyyy", "mm/dd/yyyy", "dddd"):
        try:
            d = to_date(x)
        except (OverflowError, ValueError):
            return "#####"
        return {"yyyy-mm-dd": d.strftime("%Y-%m-%d"), "d mmm yyyy": f"{d.day} {d.strftime('%b %Y')}", "mmm d, yyyy": f"{d.strftime('%b')} {d.day}, {d.year}",
                "yyyy-mm-dd hh:mm": d.strftime("%Y-%m-%d %H:%M"), "m/d/yyyy": f"{d.month}/{d.day}/{d.year}", "d/m/yyyy": f"{d.day}/{d.month}/{d.year}",
                "dd/mm/yyyy": d.strftime("%d/%m/%Y"), "mm/dd/yyyy": d.strftime("%m/%d/%Y"), "dddd": d.strftime("%A"),
                "short-date": f"{d.month}/{d.day}/{d.year}"}[f]
    if f in ("hh:mm", "hh:mm:ss", "h:mm AM/PM"):
        secs = int(_round((x % 1) * 86400, 0, "half"))
        h, m, sec = secs // 3600 % 24, secs // 60 % 60, secs % 60
        if f == "h:mm AM/PM":
            return f"{(h % 12) or 12}:{m:02d} {'AM' if h < 12 else 'PM'}"
        return f"{h:02d}:{m:02d}" + (f":{sec:02d}" if f == "hh:mm:ss" else "")
    m = re.fullmatch(r"([$€£¥]?)(#,##)?0(\.0+)?(%?)(E\+00)?([$€£¥]?)", f.replace('"', ""))
    if m:
        cur, comma, dec, pct, sci, cur2 = m.groups()
        places = len(dec) - 1 if dec else 0
        y = Decimal(str(x))
        with localcontext(rounding=ROUND_HALF_UP):
            if pct:
                y = y.scaleb(2)
            if sci:
                if not y or not y.is_finite():
                    return f"{float(y):.{places}E}"
                mantissa, exponent = f"{y:.{places}E}".split("E")
                return f"{mantissa}E{int(exponent):+03d}"
            s = f"{y.copy_abs():.{places}f}"
        negative = y.is_signed() and float(s) != 0
        if comma:
            s = _thousands(s)
        s = (cur or "") + s + (cur2 or "") + ("%" if pct else "")
        return "-" + s if negative else s
    if ";" in f:                                       # positive;negative: use the first part's shape
        return format_value(x, f.split(";")[0])
    return general(x)


FORMATS = [("General", "General", ""), ("Number", "#,##0.00", "1,234.50"), ("Whole number", "#,##0", "1,235"),
           ("Currency", "$#,##0.00", "$1,234.50"), ("Percent", "0%", "12%"), ("Percent, 2 places", "0.00%", "12.34%"),
           ("Date", "short-date", "11/19/2026"), ("Date (ISO)", "yyyy-mm-dd", "2026-11-19"), ("Long date", "d mmm yyyy", "19 Nov 2026"),
           ("Time", "hh:mm", "14:30"), ("Scientific", "0.00E+00", "1.23E+03"), ("Text", "@", "plain text")]


def more_places(fmt: str, delta: int) -> str:
    """A number format with one decimal place more or fewer."""
    if fmt in ("General", "", "@"):
        return "0." + "0" * max(1, delta + 1) if delta > 0 else "0"
    m = re.fullmatch(r"([$€£¥]?(?:#,##)?0)(\.0+)?(%?)(E\+00)?", fmt)
    if not m:
        return fmt
    places = len(m.group(2)) - 1 if m.group(2) else 0
    places = max(0, min(10, places + delta))
    return m.group(1) + ("." + "0" * places if places else "") + m.group(3) + (m.group(4) or "")


# ------------------------------------------------------------------------------------------------ filling
SERIES = [[calendar.day_name[i] for i in range(7)], [calendar.day_abbr[i] for i in range(7)],
          [calendar.month_name[i] for i in range(1, 13)], [calendar.month_abbr[i] for i in range(1, 13)], ["Q1", "Q2", "Q3", "Q4"]]
FILL_DATE_FORMATS = ("short-date", "yyyy-mm-dd", "d mmm yyyy")


def fill_values(seed: list, count: int, day_first: bool = False) -> list:
    """What dragging the fill handle over `count` more cells puts in them, from the cells already there (`seed`, raw
    texts, in order): numbers and dates go on by their step, names of days and months go round, "Item 3" counts up,
    formulas move their references, and anything else repeats."""
    if not seed:
        return [""] * count
    vals = [literal(t, day_first) for t in seed]
    nums = [v for v, _ in vals]
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in nums) and not any(t.startswith("=") for t in seed):
        fmt = vals[-1][1]
        if fmt == "short-date" and day_first:
            fmt = "d/m/yyyy"                  # the generated text will be parsed in the same order as the seeds
        if len(nums) == 1:
            if vals[0][1] not in FILL_DATE_FORMATS:
                return [seed[0]] * count
            step = 1
        else:
            step = (nums[-1] - nums[0]) / (len(nums) - 1)
            if all(f in FILL_DATE_FORMATS for _, f in vals):
                dates = [to_date(n) for n in nums]
                months = [d.year * 12 + d.month for d in dates]
                month_step = months[1] - months[0]
                if month_step and all(d.day == dates[0].day and m == months[0] + i * month_step
                                      for i, (d, m) in enumerate(zip(dates, months))):
                    try:
                        return [format_value(_edate(nums[-1], month_step * k), fmt) for k in range(1, count + 1)]
                    except (ValueError, OverflowError):
                        pass                         # use the day step if a target is outside the date range
        return [format_value(nums[-1] + step * k, fmt) if fmt else general(nums[-1] + step * k) for k in range(1, count + 1)]
    for names in SERIES:
        low = [n.lower() for n in names]
        if all(t.strip().lower() in low for t in seed):
            idx = [low.index(t.strip().lower()) for t in seed]
            step = (idx[-1] - idx[0]) // max(1, len(idx) - 1) if len(idx) > 1 else 1
            case = (lambda s: s.upper()) if seed[-1].isupper() and len(seed[-1]) > 1 else (lambda s: s.lower()) if seed[-1].islower() else (lambda s: s)
            return [case(names[(idx[-1] + step * k) % len(names)]) for k in range(1, count + 1)]
    m = [re.fullmatch(r"(.*?)(\d+)(\D*)", t) for t in seed]
    if all(m) and not any(t.startswith("=") for t in seed) and len({(x.group(1), x.group(3)) for x in m}) == 1:
        ns = [int(x.group(2)) for x in m]
        step = (ns[-1] - ns[0]) // max(1, len(ns) - 1) if len(ns) > 1 else 1
        width = len(m[-1].group(2))
        return [f"{m[-1].group(1)}{str(ns[-1] + step * k).zfill(width)}{m[-1].group(3)}" for k in range(1, count + 1)]
    return [seed[k % len(seed)] for k in range(count)]
