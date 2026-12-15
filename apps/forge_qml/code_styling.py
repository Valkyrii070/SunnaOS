"""Forge: syntax colouring and semantic tokens."""
import re
import time
from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat, QTextLayout
import huginn_textmate as tmg

from .code_languages import HASH_LINES, LANGS, TYPES
from .code_document import LONG_LINE


# ============================================================================================ colouring
# The language helper's semantic tokens (what each name is: a parameter, a property, a type…) as the styler's kinds.
# Comments, strings, numbers, key words and operators are left to the styler's own reading of the line.
SEM_TYPES = ["namespace", "type", "class", "enum", "interface", "struct", "typeParameter", "parameter", "variable", "property", "enumMember", "event",
             "function", "method", "macro", "keyword", "modifier", "comment", "string", "number", "regexp", "operator", "decorator", "label"]
SEM_MODS = ["declaration", "definition", "readonly", "static", "deprecated", "abstract", "async", "modification", "documentation", "defaultLibrary"]
SEM_KIND = {"namespace": "ns", "type": "type", "class": "type", "enum": "type", "interface": "type", "struct": "type", "typeParameter": "type",
            "concept": "type", "parameter": "param", "property": "prop", "field": "prop", "enumMember": "enumm", "event": "prop", "function": "func",
            "method": "func", "member": "func", "macro": "deco", "decorator": "deco", "attribute": "deco", "label": "deco", "variable": "plain"}


def decode_semantic(data: list, types: list, lines: list) -> dict:
    """LSP's semantic tokens (five numbers each: lines down, characters along in UTF-16, length, type, modifiers) as
    {line: [(start, length, kind)]} in the line's own characters."""
    from huginn_code_more import from16
    out, line, col = {}, 0, 0
    for k in range(0, len(data) - 4, 5):
        try:
            dl, ds, n, tt = int(data[k]), int(data[k + 1]), int(data[k + 2]), int(data[k + 3])
        except (TypeError, ValueError):
            return out
        if dl:
            line, col = line + dl, ds
        else:
            col += ds
        kind = SEM_KIND.get(types[tt]) if 0 <= tt < len(types) else None
        if kind is None or line >= len(lines) or n <= 0:
            continue
        text = lines[line]
        a, b = from16(text, col), from16(text, col + n)
        if b > a:
            out.setdefault(line, []).append((a, b - a, kind))
    return out


def _rule_settings(rule) -> dict:
    """A theme rule [scope, colour, style] as what it sets: its colour if it has one, its style if it says one ("none"
    takes a style away: a theme's "fontStyle": "")."""
    out = {}
    if rule[1]:
        out["fg"] = rule[1]
    if rule[2]:
        out["style"] = "" if rule[2] == "none" else rule[2]
    return out


class _Formats(dict):
    """A highlighter's formats by kind; a VS Code theme's own colours ("tm:#RRGGBB:italic bold") made when first used."""

    def __missing__(self, key):
        if not isinstance(key, str) or not key.startswith("tm:"):
            raise KeyError(key)
        _, fg, how = key.split(":", 2)
        f = QTextCharFormat()
        if fg:
            f.setForeground(QColor(fg))
        f.setFontItalic("italic" in how)
        if "bold" in how:
            f.setFontWeight(QFont.Weight.Bold)
        f.setFontUnderline("underline" in how)
        f.setFontStrikeOut("strikethrough" in how)
        self[key] = f
        return f


class CodeStyler(QSyntaxHighlighter):
    """Comments (line and block), strings (including Python's triple quotes), numbers, key words, types, function
    names, decorators and preprocessor lines, carried across lines with the block state; brackets by how deep they
    are (the depth carried in the state too: state = what's open % 8 + depth * 8); and, laid over those, what the
    language's helper says each name is (semantic tokens), for lines that still read as they did when it said."""
    BRACKETS = "()[]{}"
    WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
    NUMBER = re.compile(r"0[xX][0-9a-fA-F_]+|0[bB][01_]+|\d[\d_]*(\.\d+)?([eE][+-]?\d+)?")
    COLON = re.compile(r"\s*:")
    QUOTED = {q: re.compile(r"(?:[^%s\\]|\\.)*" % re.escape(q)) for q in "\"'`"}     # a string's inside, its escapes stepped over
    LONG = 10000              # a line longer than this is coloured only so far (a minified file's one line of megabytes)

    def __init__(self, document, language: str, colours: dict, lazy: bool = False, grammar=None, rules=None):
        super().__init__(None)
        # with a grammar (VS Code's, huginn_textmate): its tokens, coloured by the theme's own rules when a VS Code theme
        # is in use, else by kind (huginn_textmate.KINDS) in Forge's colours. The line state is then a number for each
        # different grammar state and bracket depth there has been (Qt keeps a number for each line)
        self.tm = grammar
        self.tm_theme = tmg.Theme([(r[0], _rule_settings(r)) for r in rules if isinstance(r, (list, tuple)) and len(r) >= 3 and isinstance(r[0], str)]) \
            if rules else tmg.kind_theme()
        self.tm_kinds = not rules
        self.tm_states, self.tm_ids = [], {}
        self.burst_start = self.burst_last = 0.0
        self.cascade = False                                  # (the long pass took over a change's colouring: it may stop early)
        self.frontier = None                                  # where the long pass has got to (None: every line coloured when asked)
        self.lazy = False                                     # (set when the long pass is used: shown first, coloured after)
        _, self.line, self.block, words, *_ = LANGS.get(language, LANGS["Text"])
        self.words = set(words.split())
        self.types = TYPES.get(language, frozenset())
        self.lang = language
        # a run of characters that can't start anything coloured is passed over in one step (the same colours as
        # looking at each, many times faster): not a word's or a number's, a quote, @ $ %, nor a comment's first
        starts = "".join(sorted({c[0] for c in (self.line, *(self.block or ())) if c}))
        self.pairs = bool(colours.get("br0")) and language not in ("Text", "Markdown", "Diff")
        self.plain = re.compile(r"[^\w\"'`@$%%%s%s]+" % (re.escape(starts), re.escape(self.BRACKETS) if self.pairs else ""))
        self.fmt = _Formats()
        for name in ("key", "comment", "string", "number", "type", "func", "deco", "head", "br0", "br1", "br2", "param", "prop", "ns", "enumm", "plain"):
            f = QTextCharFormat()
            f.setForeground(QColor(colours.get(name) or (colours.get("type") if name in ("ns", "enumm") else colours.get("plain") if name in ("param", "prop") else None)
                                   or colours.get("key", "#888888")))
            self.fmt[name] = f
        self.fmt["key"].setFontWeight(QFont.Weight.DemiBold)
        self.fmt["head"].setFontWeight(QFont.Weight.Bold)
        self.fmt["comment"].setFontItalic(True)
        self.fmt["param"].setFontItalic(True)
        for name, how in (("bold", "bold"), ("italic", "italic")):         # (Markdown's **bold** and *italic*: the text's own colour)
            f = QTextCharFormat()
            f.setFontWeight(QFont.Weight.Bold) if how == "bold" else f.setFontItalic(True)
            self.fmt[name] = f
        self.sem = {}                                         # line -> (its text when the helper said, ((start, length, kind)…))
        if document is not None and lazy and (grammar is not None or language not in ("Text", "Markdown", "Diff")):
            self.frontier = 0
            self.lazy = True
            document.contentsChange.connect(self._moved)      # (before the highlighter's own reading of it: it asks where the pass is)
            QTimer.singleShot(0, self._slice)
        elif document is not None and grammar is not None:
            document.contentsChange.connect(self._moved)      # (the pass may take over a long change: it follows the text)
        if document is not None:
            self.setDocument(document)

    def scan(self, text: str, state: int) -> tuple:
        """A line's colours as ([(start, length, kind)…], the state it leaves for the next line), from the state the
        line before left (-1 for none). What colouring a line means, apart from where it goes."""
        out, st = [], -1
        lang = self.lang
        if self.tm is not None:
            if len(text) > LONG_LINE:
                return out, state
            return self._tm_scan(text, state)
        if lang == "Text":
            return out, st
        if lang == "Markdown":
            if text.startswith("#"):
                out.append((0, len(text), "head"))
            elif text.startswith("```"):
                out.append((0, len(text), "comment"))
            elif text.lstrip().startswith(("- ", "* ", "> ", "1. ")):
                out.append((0, len(text) - len(text.lstrip()) + 1, "key"))
            return out, st
        if lang == "Diff":
            if text.startswith("+"):
                out.append((0, len(text), "string"))
            elif text.startswith("-"):
                out.append((0, len(text), "deco"))
            elif text.startswith("@@"):
                out.append((0, len(text), "type"))
            return out, st
        if len(text) > LONG_LINE:                             # (as VS Code: a line this long isn't coloured. Drawn in coloured
            return out, state                                 # pieces, it took seconds a key, the line laid out again for each)
        if len(text) > self.LONG:
            text = text[:self.LONG]
        out, st = self._scan(text, state)
        return out, st

    TM_PLAIN = ("string", "comment", "constant.character", "constant.other.symbol", "markup.raw", "markup.inline.raw")

    def _tm_scan(self, text: str, state: int) -> tuple:
        """A line coloured by its grammar: (spans, the state after it). The spans don't overlap and neighbours that
        look the same are one, as Qt makes them (so a line coloured in the long pass is the same as one coloured
        when shown)."""
        frame, depth = self.tm_states[state] if 0 <= state < len(self.tm_states) else (None, 0)
        tokens, frame = self.tm.line(text, frame, state < 0)
        out, style, kinds, pairs, same = [], self.tm_theme.style, self.tm_kinds, self.pairs, self._same

        def add(a, n, kind):
            if not kind or kind == "plain" or n <= 0:
                return
            if out and out[-1][0] + out[-1][1] == a and (out[-1][2] == kind or same(out[-1][2], kind)):
                out[-1] = (out[-1][0], out[-1][1] + n, out[-1][2])
            else:
                out.append((a, n, kind))
        for a, b, scopes in tokens:
            got = style(scopes)
            if kinds:
                kind = got.get("kind")
            else:
                fg, how = got.get("fg", ""), got.get("style", "")
                kind = f"tm:{fg}:{how}" if fg or how else None
            if pairs and not any(sc.startswith(self.TM_PLAIN) for sc in scopes):
                piece = text[a:b]
                if "(" in piece or ")" in piece or "[" in piece or "]" in piece or "{" in piece or "}" in piece:
                    k0 = a
                    for k, ch in enumerate(piece, a):
                        if ch in "([{":
                            add(k0, k - k0, kind)
                            add(k, 1, f"br{depth % 3}")
                            depth += 1
                            k0 = k + 1
                        elif ch in ")]}":
                            depth = max(0, depth - 1)
                            add(k0, k - k0, kind)
                            add(k, 1, f"br{depth % 3}")
                            k0 = k + 1
                    add(k0, b - k0, kind)
                    continue
            add(a, b - a, kind)
        key = (frame, depth)
        sid = self.tm_ids.get(key)
        if sid is None:
            sid = self.tm_ids[key] = len(self.tm_states)
            self.tm_states.append(key)
        return out, sid

    def _same(self, k1: str, k2: str) -> bool:
        """Whether two kinds look the same here (Qt makes one range of them)."""
        cache = self.__dict__.setdefault("_same_cache", {})
        got = cache.get((k1, k2))
        if got is None:
            got = cache[(k1, k2)] = self.fmt[k1] == self.fmt[k2]
        return got

    def _scan(self, text: str, state: int) -> tuple:
        base, depth = (state % 8, state // 8) if state >= 0 else (-1, 0)
        out, st = self._code(text, base, depth)
        return out, st

    def _code(self, text: str, state: int, depth: int) -> tuple:
        out, lang, pairs = [], self.lang, self.pairs
        i, n = 0, len(text)
        st = 0
        if state == 1 and self.block:                        # inside a block comment
            end = text.find(self.block[1])
            if end < 0:
                out.append((0, n, "comment"))
                st = 1
                return out, st + depth * 8
            out.append((0, end + len(self.block[1]), "comment"))
            i = end + len(self.block[1])
        elif state in (2, 3):                                # inside a Python triple-quoted string
            quote = '"""' if state == 2 else "'''"
            end = text.find(quote)
            if end < 0:
                out.append((0, n, "string"))
                st = (state)
                return out, st + depth * 8
            out.append((0, end + 3, "string"))
            i = end + 3
        if lang in HASH_LINES and text.lstrip().startswith("#"):
            out.append((0, n, "deco"))
            return out, st + depth * 8
        if lang in ("Settings", "Godot Resource"):
            lead = text.lstrip()
            if lang == "Settings" and lead.startswith(";"):            # (Windows-style .ini files, Unreal's among them)
                out.append((0, n, "comment"))
                return out, st + depth * 8
            if lead.startswith("[") and (lang == "Settings" or state != 1):
                end = text.find(" ") if lang == "Godot Resource" and " " in text else n
                out.append((0, end, "head"))               # [Section], or [node …] with its attributes after
                i = end
        plain = self.plain
        while i < n:
            m = plain.match(text, i)
            if m:
                i = m.end()
                if i >= n:
                    break
            ch = text[i]
            if self.block and text.startswith(self.block[0], i):
                end = text.find(self.block[1], i + len(self.block[0]))
                if end < 0:
                    out.append((i, n - i, "comment"))
                    st = (1)
                    return out, st + depth * 8
                out.append((i, end + len(self.block[1]) - i, "comment"))
                i = end + len(self.block[1])
                continue
            if self.line and text.startswith(self.line, i) and (self.line != "#" or lang not in ("C", "C++")):
                if self.line == "#" and lang == "Shell" and i > 0 and text[i - 1] not in " \t;":
                    i += 1
                    continue
                out.append((i, n - i, "comment"))
                return out, st + depth * 8
            if lang in ("Python", "GDScript") and text.startswith(('"""', "'''"), i):
                quote = text[i:i + 3]
                end = text.find(quote, i + 3)
                if end < 0:
                    out.append((i, n - i, "string"))
                    st = (2 if quote == '"""' else 3)
                    return out, st + depth * 8
                out.append((i, end + 3 - i, "string"))
                i = end + 3
                continue
            if ch in "\"'`":
                j = self.QUOTED[ch].match(text, i + 1).end()
                if j < n and text[j] == "\\":                          # a lone \ at the very end: the string runs out with the line
                    j = n + 1
                out.append((i, min(j + 1, n) - i, "string"))
                i = j + 1
                continue
            if ch in "$%" and lang == "GDScript" and i + 1 < n and (text[i + 1].isalpha() or text[i + 1] in '_"'):
                j = i + 1                                              # $Node/Path and %UniqueName: a node in the scene
                if text[j] == '"':
                    j = text.find('"', j + 1)
                    j = n if j < 0 else j + 1
                else:
                    while j < n and (text[j].isalnum() or text[j] in "_/"):
                        j += 1
                out.append((i, j - i, "deco"))
                i = j
                continue
            if ch == "@" and lang in ("Python", "Java", "TypeScript", "C#", "GDScript"):
                m = self.WORD.match(text, i + 1)
                if m:
                    out.append((i, m.end() - i, "deco"))
                    i = m.end()
                    continue
            if pairs and ch in "([{":
                out.append((i, 1, ("br0", "br1", "br2")[depth % 3]))
                depth += 1
                i += 1
                continue
            if pairs and ch in ")]}":
                depth = max(0, depth - 1)
                out.append((i, 1, ("br0", "br1", "br2")[depth % 3]))
                i += 1
                continue
            if ch.isdigit() and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] == "_")):
                m = self.NUMBER.match(text, i)
                if m:
                    out.append((i, m.end() - i, "number"))
                    i = m.end()
                    continue
            m = self.WORD.match(text, i)
            if m:
                word = m.group()
                if word in self.words:
                    out.append((i, len(word), "key"))
                elif word in self.types:
                    out.append((i, len(word), "type"))
                elif m.end() < n and text[m.end()] == "(":
                    out.append((i, len(word), "func"))
                elif word[0].isupper() and len(word) > 1 and lang not in ("Shell", "SQL", "Docker"):
                    out.append((i, len(word), "type"))
                elif lang == "JSON" and m.end() < n and self.COLON.match(text, m.end()):
                    out.append((i, len(word), "type"))
                i = m.end()
                continue
            i += 1
        return out, st + depth * 8

    def highlightBlock(self, text: str) -> None:
        if self.frontier is not None and self.currentBlock().position() >= self.frontier:
            if self.cascade:                                  # (handed to the pass: as it was, so Qt goes no further)
                return
            self.setCurrentBlockState(-1)                     # (its turn in the long pass hasn't come)
            return
        if self.tm is not None:
            # one change can colour every line after it again (a quote opened near the top): past 30 ms of that in
            # one go, the rest is the long pass's, a slice at a time, stopping where lines come out as they were
            now = time.monotonic()
            if now - self.burst_last > 0.005:
                self.burst_start = now
            self.burst_last = now
            if now - self.burst_start > 0.03 and self.document() is not None:
                at = self.currentBlock().position()
                self.frontier = at if self.frontier is None else min(self.frontier, at)
                self.cascade = True
                QTimer.singleShot(0, self._slice)
                return
        spans, st = self.scan(text, self.previousBlockState())
        fmt = self.fmt
        for start, length, kind in spans:
            self.setFormat(start, length, fmt[kind])
        sem = self.sem.get(self.currentBlock().blockNumber()) if self.sem else None
        if sem and sem[0] == text:                            # (a line changed since the helper said waits for it to say again)
            for start, length, kind in sem[1]:
                self.setFormat(start, length, fmt[kind])
        if st != -1 or self.currentBlockState() != -1:
            self.setCurrentBlockState(st)

    # ---- what the language's helper says each name is
    def set_semantic(self, spans: dict, lines: list) -> int:
        """The helper's tokens for the whole text ({line: [(start, length, kind)]}, as `lines` read): the lines whose
        colours change are coloured again, together. Returns how many."""
        new = {ln: (lines[ln], tuple(sp)) for ln, sp in spans.items() if 0 <= ln < len(lines)}
        old, self.sem = self.sem, new
        changed = sorted(ln for ln in set(old) | set(new) if old.get(ln) != new.get(ln))
        self._restyle(changed)
        return len(changed)

    def shift(self, at_line: int, delta: int) -> None:
        """Lines were added (delta > 0) or removed below at_line: what the helper said moves with its lines."""
        if delta and self.sem:
            self.sem = {(ln + delta if ln > at_line else ln): v for ln, v in self.sem.items() if not (delta < 0 and at_line < ln <= at_line - delta)}

    def _restyle(self, lines: list) -> None:
        doc = self.document()
        if doc is None or not lines:
            return
        if len(lines) <= 40:
            for ln in lines:
                b = doc.findBlockByNumber(ln)
                if b.isValid():
                    self.rehighlightBlock(b)
            return
        # many lines: their formats set straight on their layouts and the document laid out once (as the long pass)
        fmt, first, last = self.fmt, None, None
        for ln in lines:
            b = doc.findBlockByNumber(ln)
            if not b.isValid() or (self.frontier is not None and b.position() >= self.frontier):
                continue
            prev = b.previous()
            spans, _st = self.scan(b.text(), prev.userState() if prev.isValid() else -1)
            sem = self.sem.get(ln)
            if sem and sem[0] == b.text():
                spans = spans + list(sem[1])
            ranges = []
            for a, n, kind in spans:
                if n > 0:
                    r = QTextLayout.FormatRange()
                    r.start, r.length, r.format = a, n, fmt[kind]
                    ranges.append(r)
            b.layout().setFormats(ranges)
            first = b.position() if first is None else min(first, b.position())
            last = max(last or 0, b.position() + b.length())
        if first is not None:
            doc.markContentsDirty(first, min(last, doc.characterCount()) - first)

    # A long text is coloured a slice at a time after it's shown, from the top: each slice's lines get their colours
    # and the document lays out that stretch once (line by line, a long file would be laid out thousands of times).
    def _moved(self, at: int, gone: int, came: int) -> None:
        f = self.frontier                                     # (lines from `frontier` on haven't had their turn yet)
        self.typed_at = time.monotonic()
        if f is not None and at < f:
            self.frontier = f + came - gone if at + gone <= f else at
        h = getattr(self, "held_from", None)                  # (coloured, not told yet: told from where it now is)
        if h is not None and at < h:
            self.held_from = max(0, h + came - gone) if at + gone <= h else at

    def _slice(self) -> None:
        doc = self.document()
        if doc is None or self.frontier is None:
            return
        if self.frontier >= doc.characterCount() - 1:
            self.frontier = None
            if getattr(self, "held_from", None) is not None and self.held_from < doc.characterCount() - 1:
                doc.markContentsDirty(self.held_from, doc.characterCount() - 1 - self.held_from)
            self.held_from = None
            return
        if time.monotonic() - getattr(self, "typed_at", 0) < 0.4:     # someone is typing: the pass waits for a pause
            QTimer.singleShot(250, self._slice)
            return
        block = doc.findBlock(self.frontier)
        start, prev = block.position(), block.previous()
        state = prev.userState() if prev.isValid() else -1
        fmt, t0, last = self.fmt, time.perf_counter(), None
        budget = 0.04 if self.tm is not None else 0.02        # (a grammar's lines are slower: more of them a slice)
        stop = False
        while block.isValid() and (last is None or time.perf_counter() - t0 < budget):
            was = block.userState()
            spans, st = self.scan(block.text(), state)
            ranges = []
            for a, n, kind in spans:
                if n <= 0:
                    continue
                r = QTextLayout.FormatRange()
                r.start, r.length, r.format = a, n, fmt[kind]
                ranges.append(r)
            block.layout().setFormats(ranges)
            block.setUserState(st)
            state, last, block = st, block, block.next()
            if self.cascade and st == was and st != -1 and last.position() > start:
                stop = True                                   # (from here on the lines are as they were)
                break
        end = last.position() + last.length()
        self.frontier = end if block.isValid() and not stop else None
        if self.frontier is None:
            self.cascade = False
        # the editor is told what's coloured in batches (each telling costs it a fixed while, besides laying the
        # lines out): at once near the top, where it's seen first, else every quarter second and at the end
        held = getattr(self, "held_from", None)
        held = start if held is None else held
        now = time.monotonic()
        if self.frontier is None or end < 40_000 or now - getattr(self, "told_at", 0.0) > 0.25:
            doc.markContentsDirty(held, min(end, doc.characterCount()) - held)
            self.held_from, self.told_at = None, now
        else:
            self.held_from = held
        if self.frontier is not None:
            QTimer.singleShot(0, self._slice)
