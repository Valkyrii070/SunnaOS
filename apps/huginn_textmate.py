"""TextMate grammars: how VS Code colours code, here for Forge. A grammar (a .tmLanguage.json, or the older plist
.tmLanguage) names what each piece of a line is ("string.quoted.double.python", "entity.name.function.js") with
patterns in Oniguruma's dialect; a theme then says what colour each name gets.

  Registry   finds grammars: the ones that come with Forge (VS Code's own, apps/data/grammars) and those of the
             extensions that are switched on (a later one wins, as in VS Code), with the languages they come with
  Tokenizer  one top grammar (and the grammars it takes in: Markdown's code blocks, HTML's scripts): a line and
             the state the line before left -> its tokens [(start, end, scopes)] and the state it leaves
  Theme      what a token's scopes come to, from a theme's rules (VS Code's way: the deepest scope decides, the
             most specific rule for it)

The patterns are run by the `regex` module, which speaks nearly all of Oniguruma; what it doesn't is translated
(translate()). A grammar comes from an extension, so nothing in it runs: patterns only, each search with a time
limit, and a line that takes too long is left as far as it got (as VS Code does)."""
import json
import plistlib
import re
import time
from pathlib import Path

try:
    import regex
except ImportError:                                           # (Huginn OS has it: python3-regex. Without it there is no colouring
    regex = None                                              # from grammars, and Forge colours as it did before)

BUNDLED = Path(__file__).resolve().parent / "data" / "grammars"
MAX_GRAMMAR = 8 * 1024 * 1024                                 # bytes: a grammar file bigger than this isn't read
SEARCH_LIMIT = 0.25                                           # seconds: one search that takes longer is given up (a pattern that
LINE_LIMIT = 0.08                                             # backtracks for ever); a line taking longer than this is left there
NEVER = r"(?!)"
COMPILING = [0.0]                                             # seconds spent compiling patterns (not counted in a line's time)
MARK = "\uFDD0"                                              # (where \A or \G stood: a character no grammar holds)


# ================================================================================================ patterns
def _hex(code: str) -> str:
    n = int(code, 16)
    return f"\\U{n:08x}" if n > 0xFFFF else f"\\u{n:04x}"


KNOWN_ESCAPES = set("abBdDfnrsStvwWAGKXxuUpP")         # what both read alike (the rest are translated, or are the letter)
QUANTIFIER = re.compile(r"\{(?:\d+(?:,\d*)?|,\d+)\}")


def _group(name: str) -> str:
    """A group's name as the regex module allows (Oniguruma's may have a -)."""
    name = re.sub(r"\W", "_", name)
    return name if not name[:1].isdigit() else "g" + name


def translate(src: str) -> tuple:
    """An Oniguruma pattern as the regex module (version 1) reads it: (text, uses \\A, uses \\G). Where \\A and \\G
    stood is marked: Pattern.get() makes the forms where they can match and where they can't."""
    out, i, n, depth, has_a, has_g = [], 0, len(src), 0, False, False       # depth: inside how many [ ] at this point
    while i < n:
        ch = src[i]
        if ch == "\\" and i + 1 < n:
            nx = src[i + 1]
            if nx == "x" and i + 2 < n and src[i + 2] == "{":
                end = src.find("}", i + 3)
                codes = src[i + 3:end].split() if end > 0 else []
                if codes and all(c and len(c) <= 8 and all(x in "0123456789abcdefABCDEF" for x in c) for c in codes):
                    one = "".join(_hex(c) for c in codes)               # (Oniguruma's \x{85 2028}: several characters)
                    out.append(one if depth or len(codes) == 1 else f"(?:{one})")
                    i = end + 1
                    continue
            elif nx == "R" and depth > 0:
                out.append("\\r\\n\\v\\f\\x85\\u2028\\u2029")
                i += 2
                continue
            elif nx == "h" and depth == 0:
                out.append("[0-9a-fA-F]")
                i += 2
                continue
            elif nx == "h":
                out.append("0-9a-fA-F")
                i += 2
                continue
            elif nx == "H" and depth == 0:
                out.append("[^0-9a-fA-F]")
                i += 2
                continue
            elif nx == "z" and depth == 0:
                out.append("\\Z")                             # (regex's \Z is the very end, Oniguruma's \z)
                i += 2
                continue
            elif nx == "Z" and depth == 0:
                out.append("(?=\\n?\\Z)")                     # (Oniguruma's \Z: the end, or before a last line break)
                i += 2
                continue
            elif nx == "R" and depth == 0:
                out.append("(?:\\r\\n|[\\n\\v\\f\\r\\x85\\u2028\\u2029])")
                i += 2
                continue
            elif nx == "N" and depth == 0 and not src.startswith("{", i + 2):
                out.append("[^\\n]")
                i += 2
                continue
            elif nx == "O" and depth == 0:
                out.append("[\\s\\S]")
                i += 2
                continue
            elif nx == "g" and i + 2 < n and src[i + 2] == "<" and depth == 0:
                end = src.find(">", i + 3)
                name = src[i + 3:end] if end > 0 else ""
                if name.lstrip("+-").isdigit():
                    out.append(f"(?{name})")                  # a call of a numbered group
                    i = end + 1
                    continue
                if name and re.fullmatch(r"[\w-]+", name):
                    out.append(f"(?&{_group(name)})")         # a call of a named group
                    i = end + 1
                    continue
            elif nx == "k" and i + 2 < n and src[i + 2] == "<":
                end = src.find(">", i + 3)
                name = src[i + 3:end] if end > 0 else ""
                if name.lstrip("-").isdigit():
                    out.append(f"\\{name}" if not name.startswith("-") else "\\" + name)
                    i = end + 1
                    continue
                if name and re.fullmatch(r"[\w-]+", name):
                    out.append(f"(?P={_group(name)})")
                    i = end + 1
                    continue
            elif nx == "A" and depth == 0:
                has_a = True
                out.append(MARK + "A")
                i += 2
                continue
            elif nx == "G" and depth == 0:
                has_g = True
                out.append(MARK + "G")
                i += 2
                continue
            if nx == "e":
                out.append("\\x1b")
                i += 2
                continue
            if nx == "c" and i + 2 < n and src[i + 2].isalpha():     # a control character: \cA
                out.append("\\x%02x" % (ord(src[i + 2].upper()) & 0x1F))
                i += 3
                continue
            if nx.isalpha() and nx not in KNOWN_ESCAPES:     # (Oniguruma takes an escape it doesn't know as the letter)
                out.append(nx)
                i += 2
                continue
            out.append(src[i:i + 2])
            i += 2
            continue
        if depth == 0 and src.startswith("(?<", i) and not src.startswith(("(?<=", "(?<!"), i):
            end = src.find(">", i + 3)
            name = src[i + 3:end] if end > 0 else ""
            if name and re.fullmatch(r"[\w-]+", name):
                out.append(f"(?<{_group(name)}>")
                i = end + 1
                continue
        if depth == 0 and ch == "{":
            q = QUANTIFIER.match(src, i)
            if not q:
                out.append("\\{")                            # (not a count: Oniguruma takes it as the character)
                i += 1
                continue
            lo, _, hi = q.group(0)[1:-1].partition(",")
            if lo and hi and int(lo) > int(hi):               # Oniguruma's {n,m} with n > m: possessive, m to n times
                out.append("{%s,%s}+" % (hi, lo))
            else:
                out.append(q.group(0))
            i = q.end()
            continue
        if depth == 0 and src.startswith(("(?(<", "(?('"), i):  # a condition on a named group
            close = src.find(">)" if src[i + 3] == "<" else "')", i + 4)
            name = src[i + 4:close] if close > 0 else ""
            if name and re.fullmatch(r"[\w-]+", name):
                out.append(f"(?({_group(name)})")
                i = close + 2
                continue
        if depth == 0 and src.startswith("(?~", i):                   # Oniguruma's absent operator: anything not holding it
            close, level, j = -1, 0, i
            while j < n:
                if src[j] == "\\":
                    j += 2
                    continue
                if src[j] == "(":
                    level += 1
                elif src[j] == ")":
                    level -= 1
                    if level == 0:
                        close = j
                        break
                j += 1
            if close > 0:
                inner, ia, ig = translate(src[i + 3:close])
                has_a, has_g = has_a or ia, has_g or ig
                out.append(f"(?:(?!{inner})[\\s\\S])*")
                i = close + 1
                continue
        if ch == "[":
            if depth > 0 and src.startswith("[:", i):          # a POSIX class inside a set: [[:alpha:]]
                end = src.find(":]", i + 2)
                if end > 0:
                    out.append(src[i:end + 2])
                    i = end + 2
                    continue
            depth += 1
            out.append(ch)
            if src.startswith("^", i + 1):
                out.append("^")
                i += 1
            if src.startswith("]", i + 1):                    # a ] straight after [ (or [^) is a character
                out.append("\\]")
                i += 1
            i += 1
            continue
        if ch == "]" and depth > 0:
            depth -= 1
            out.append(ch)
            i += 1
            continue
        if depth > 0 and src.startswith(("--", "||", "~~"), i):     # set operators in regex, characters in Oniguruma
            out.append("\\" + ch + "\\" + ch)
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out), has_a, has_g


class Pattern:
    """One of a grammar's patterns, compiled in the forms the place it's tried in asks for: \\A only on a file's
    first line, \\G only where the last match ended."""
    __slots__ = ("src", "forms", "has_a", "has_g", "error", "plain")

    def __init__(self, src: str):
        self.src, self.forms, self.error = src, {}, ""
        try:
            text, self.has_a, self.has_g = translate(src)
        except (ValueError, RecursionError) as err:
            text, self.has_a, self.has_g, self.error = NEVER, False, False, str(err)
        self.forms["text"] = text
        self.plain = None                                     # (no \A, no \G: one form, compiled at first use, its finds reusable)

    def get(self, first: bool, at_anchor: bool):
        key = (first or not self.has_a, at_anchor or not self.has_g)
        rx = self.forms.get(key)
        if rx is None:
            text = self.forms["text"].replace(MARK + "A", "\\A" if key[0] else NEVER).replace(MARK + "G", "\\G" if key[1] else NEVER)
            t0 = time.monotonic()
            try:
                rx = regex.compile(text, regex.V1)
            except (regex.error, ValueError, OverflowError, RecursionError, TypeError) as err:
                self.error = self.error or str(err)
                rx = False
            COMPILING[0] += time.monotonic() - t0
            self.forms[key] = rx
            if not self.has_a and not self.has_g:
                self.plain = rx
        return rx or None


def compile_check(src: str) -> str:
    """Why a pattern can't be used ("" when it can)."""
    p = Pattern(src)
    p.get(True, True)
    return p.error


_BACKREF = re.compile(r"\\(\d+)")


def with_captures(src: str, line: str, m) -> str:
    """An end (or while) pattern's \\1 \\2 … as what the begin pattern caught, matched as written."""
    def fill(found):
        k = int(found.group(1))
        try:
            got = m.group(k) if k <= len(m.groups()) else None
        except (IndexError, regex.error):
            got = None
        return regex.escape(got or "", special_only=True)
    return _BACKREF.sub(fill, src)


_CAPTURE_REF = re.compile(r"\$(\d+)|\$\{(\d+):/(downcase|upcase)\}")


def name_with(name: str, line: str, m) -> str:
    """A scope name's $1 (or ${1:/downcase}) as what group 1 caught."""
    if not name or "$" not in name or m is None:
        return name

    def fill(found):
        k = int(found.group(1) or found.group(2))
        try:
            got = m.group(k) if k <= len(m.groups()) else None
        except IndexError:
            got = None
        got = (got or "").lstrip(".")
        return got.lower() if found.group(3) == "downcase" else got.upper() if found.group(3) == "upcase" else got
    return _CAPTURE_REF.sub(fill, name)


# ================================================================================================ rules
MATCH, BEGIN_END, BEGIN_WHILE, INCLUDE_ONLY, CAPTURE = range(5)
END = -1                                                     # the scanner's answer when the open rule's end pattern matched first
WHILE = -2


class Rule:
    __slots__ = ("id", "kind", "name", "content", "match", "begin", "end", "end_back", "while_", "while_back", "captures",
                 "begin_caps", "end_caps", "while_caps", "raw_patterns", "repo", "grammar", "patterns", "end_last", "scanner")

    def __init__(self, rid: int, kind: int):
        self.id, self.kind = rid, kind
        self.name = self.content = None
        self.match = self.begin = self.end = self.while_ = None
        self.end_back = self.while_back = False
        self.captures = self.begin_caps = self.end_caps = self.while_caps = None
        self.raw_patterns, self.repo, self.grammar, self.patterns = None, None, None, None
        self.end_last, self.scanner = False, None


class Frame(tuple):
    """One open rule: (parent, rule id, its end or while pattern as filled in, the scopes of its name, the scopes
    inside it, whether its begin match ran to the line's end). Equal frames are the same state: Forge keeps one
    number for each."""
    __slots__ = ()

    parent = property(lambda self: self[0])
    rule = property(lambda self: self[1])
    end_src = property(lambda self: self[2])
    names = property(lambda self: self[3])
    content = property(lambda self: self[4])
    eol = property(lambda self: self[5])


# ================================================================================================ grammars
def load_grammar(path: Path) -> dict:
    """A grammar file (.json, or a plist .tmLanguage) as its dict; {} when it can't be read."""
    try:
        if path.stat().st_size > MAX_GRAMMAR:
            return {}
        data = path.read_bytes()
        if path.suffix.lower() == ".json" or data.lstrip()[:1] == b"{":
            got = json.loads(data.decode("utf-8", "replace"))
        else:
            got = plistlib.loads(data)                         # (plistlib refuses entity declarations: no expanding bombs)
    except (OSError, ValueError, plistlib.InvalidFileException, RecursionError, Exception):       # noqa: BLE001
        return {}
    return got if isinstance(got, dict) and isinstance(got.get("scopeName"), str) else {}


class Tokenizer:
    """A top grammar, and every grammar it takes in, compiled into one set of rules (as vscode-textmate does: $base
    is the top grammar wherever it's named)."""

    def __init__(self, registry, scope: str):
        self.registry, self.scope = registry, scope
        self.rules = [None]                                   # (rule 0: none)
        self.ids = {}                                         # id(raw dict) -> rule id
        self.raws = {}                                        # scope -> its grammar, copied in (kept: ids name them)
        self._keep = []
        top = self._grammar(scope)
        self.ok = bool(top)
        self.root = self._root(top) if top else 0
        self.inject = None                                    # [(selector parts, priority, rule id)], worked out at first use
        self.patterns = {}                                    # end/while text -> Pattern
        self.errors = []                                      # (pattern, why) for the ones that can't be used

    # ---- grammars and their rules
    def _grammar(self, scope: str) -> dict:
        if scope not in self.raws:
            raw = self.registry.raw(scope) if self.registry else {}
            self.raws[scope] = raw
        return self.raws[scope]

    def _root(self, grammar: dict) -> int:
        repo = dict(grammar.get("repository") or {}) if isinstance(grammar.get("repository"), dict) else {}
        top = {"patterns": grammar.get("patterns") or [], "name": grammar.get("scopeName"), "repository": repo}
        key = ("root", id(grammar))
        if key in self.ids:
            return self.ids[key]
        self._keep.append(top)
        rid = self._rule(top, repo, grammar, outer=True)
        self.ids[key] = rid
        return rid

    def _pattern(self, src):
        if not isinstance(src, str):
            return None
        p = Pattern(src)
        if p.error:
            self.errors.append((src[:200], p.error))
        return p

    def _rule(self, desc: dict, repo: dict, grammar: dict, outer: bool = False) -> int:
        if not isinstance(desc, dict):
            return 0
        if id(desc) in self.ids:
            return self.ids[id(desc)]
        self._keep.append(desc)
        rid = len(self.rules)
        self.ids[id(desc)] = rid
        if isinstance(desc.get("repository"), dict) and not outer:
            repo = {**repo, **desc["repository"]}
        if isinstance(desc.get("match"), str):
            r = Rule(rid, MATCH)
            r.match = self._pattern(desc["match"])
            r.captures = desc.get("captures")
        elif isinstance(desc.get("begin"), str) and isinstance(desc.get("while"), str):
            r = Rule(rid, BEGIN_WHILE)
            r.begin = self._pattern(desc["begin"])
            r.while_ = desc["while"]
            r.while_back = bool(_BACKREF.search(desc["while"]))
            r.begin_caps = desc.get("beginCaptures") or desc.get("captures")
            r.while_caps = desc.get("whileCaptures") or desc.get("captures")
        elif isinstance(desc.get("begin"), str):
            r = Rule(rid, BEGIN_END)
            r.begin = self._pattern(desc["begin"])
            r.end = desc.get("end") if isinstance(desc.get("end"), str) else "\uFFFF"
            r.end_back = bool(_BACKREF.search(r.end))
            r.begin_caps = desc.get("beginCaptures") or desc.get("captures")
            r.end_caps = desc.get("endCaptures") or desc.get("captures")
            r.end_last = bool(desc.get("applyEndPatternLast"))
        else:
            r = Rule(rid, INCLUDE_ONLY)
            if isinstance(desc.get("include"), str):
                desc = {"patterns": [desc]}
        r.name = desc.get("name") if isinstance(desc.get("name"), str) else None
        r.content = desc.get("contentName") if isinstance(desc.get("contentName"), str) else None
        r.raw_patterns = desc.get("patterns") if isinstance(desc.get("patterns"), list) else []
        r.repo, r.grammar = repo, grammar
        self.rules.append(r)
        return rid

    def _capture_rule(self, caps, k: int, repo, grammar):
        """The rule for a match's group k (a capture with a name, or with patterns of its own), or None."""
        if not isinstance(caps, dict):
            return None
        desc = caps.get(str(k))
        if not isinstance(desc, dict):
            return None
        if id(desc) in self.ids:
            return self.rules[self.ids[id(desc)]]
        self._keep.append(desc)
        rid = len(self.rules)
        self.ids[id(desc)] = rid
        r = Rule(rid, CAPTURE)
        r.name = desc.get("name") if isinstance(desc.get("name"), str) else None
        r.content = desc.get("contentName") if isinstance(desc.get("contentName"), str) else None
        r.raw_patterns = desc.get("patterns") if isinstance(desc.get("patterns"), list) else []
        r.repo, r.grammar = repo, grammar
        self.rules.append(r)
        return r

    def _include(self, ref: str, repo: dict, grammar: dict) -> int:
        if ref in ("$self",):
            return self._root(grammar)
        if ref == "$base":
            return self.root
        if ref.startswith("#"):
            desc = repo.get(ref[1:])
            return self._rule(desc, repo, grammar) if isinstance(desc, dict) else 0
        scope, _, name = ref.partition("#")
        other = self._grammar(scope)
        if not other:
            return 0
        if not name:
            return self._root(other)
        orepo = other.get("repository") if isinstance(other.get("repository"), dict) else {}
        desc = orepo.get(name)
        return self._rule(desc, orepo, other) if isinstance(desc, dict) else 0

    def _patterns(self, r: Rule) -> list:
        """A rule's own patterns as rule ids (what they include looked up)."""
        if r.patterns is None:
            r.patterns = []
            for desc in r.raw_patterns or []:
                if not isinstance(desc, dict):
                    continue
                if isinstance(desc.get("include"), str) and not any(k in desc for k in ("match", "begin", "patterns")):
                    rid = self._include(desc["include"], r.repo, r.grammar)
                else:
                    rid = self._rule(desc, r.repo, r.grammar)
                if rid:
                    r.patterns.append(rid)
        return r.patterns

    def _candidates(self, r: Rule) -> list:
        """What can be found inside rule r: [(rule id, Pattern)] in order, includes followed (once each)."""
        if r.scanner is None:
            out, seen = [], set()

            def add(rid):
                if rid in seen:
                    return
                seen.add(rid)
                q = self.rules[rid]
                if q is None:
                    return
                if q.kind == MATCH and q.match is not None:
                    out.append((rid, q.match))
                elif q.kind in (BEGIN_END, BEGIN_WHILE) and q.begin is not None:
                    out.append((rid, q.begin))
                elif q.kind in (INCLUDE_ONLY, CAPTURE):
                    for k in self._patterns(q):
                        add(k)
            for k in self._patterns(r):
                add(k)
            r.scanner = out
        return r.scanner

    def _end_pattern(self, text: str) -> Pattern:
        p = self.patterns.get(text)
        if p is None:
            if len(self.patterns) > 4000:
                self.patterns.clear()
            p = self.patterns[text] = Pattern(text)
        return p

    # ---- injections
    def _injections(self) -> list:
        if self.inject is None:
            self.inject = []
            top = self._grammar(self.scope)
            for selector, desc in (top.get("injections") or {}).items() if isinstance(top.get("injections"), dict) else ():
                repo = top.get("repository") if isinstance(top.get("repository"), dict) else {}
                rid = self._rule(desc if isinstance(desc, dict) else {}, repo, top)
                for sel, prio in parse_selector(selector):
                    self.inject.append((sel, prio, rid))
            for scope in self.registry.injections_for(self.scope) if self.registry else []:
                g = self._grammar(scope)
                if g:
                    rid = self._root(g)
                    for sel, prio in parse_selector(str(g.get("injectionSelector") or "")):
                        self.inject.append((sel, prio, rid))
        return self.inject

    # ---- a line
    def line(self, text: str, state, first: bool = False) -> tuple:
        """The tokens of one line [(start, end, scopes)] and the state after it. `state` None: the file's start."""
        if not self.ok or regex is None:
            return [(0, len(text), (self.scope,))], state
        if state is None:
            r = self.rules[self.root]
            names = tuple(s for s in (r.name or self.scope).split() if s)
            state = Frame((None, self.root, None, names, names, False))
        tokens = Tokens(len(text))
        line = text + "\n"
        try:
            state = self._run(line, state, first, 0, tokens, time.monotonic() - COMPILING[0] + LINE_LIMIT, outer=True)
        except _TooLong as stop:
            state = stop.state
            tokens.produce(state.content, len(line))
        except RecursionError:
            tokens.produce(state.content, len(line))
        return tokens.done(), state

    def _run(self, line: str, stack: Frame, first: bool, pos: int, tokens, until: float, outer: bool = False) -> Frame:
        """vscode-textmate's loop: find what comes first, open or close a rule or colour a match, and go on from
        there. A rule that moves nowhere ends the line rather than looping."""
        anchor = 0 if outer and stack.eol else -1
        n = len(line)
        if outer:
            stack, pos, anchor = self._whiles(line, stack, first, pos, anchor, tokens)
        cache, entered = {}, {}                              # entered: id(frame) -> (where it opened, the anchor before it)
        while True:                                          # (at the line's very end too: a rule can open there, as Markdown's
                                                             # code blocks do, so the next line starts inside it)
            if time.monotonic() - COMPILING[0] > until:
                raise _TooLong(stack)
            found = self._next(line, stack, first, pos, anchor, cache, n)
            if found is None:
                tokens.produce(stack.content, n)
                return stack
            rid, m = found
            start, end = m.span()
            moved = end > pos
            if rid == END:
                popped = stack
                r = self.rules[popped.rule]
                tokens.produce(popped.content, start)
                self._captures(line, popped, m, r.end_caps, r, tokens, first, until)
                tokens.produce(popped.names, end)
                if popped.parent is None:                     # (the top rule's end: a grammar that ends itself)
                    tokens.produce(popped.content, n)
                    return popped
                stack = popped.parent
                at, anchor = entered.get(id(popped), (-1, -1))
                if not moved and at == pos:                    # opened and closed here without moving: it would loop
                    tokens.produce(stack.content, n)
                    return stack
            else:
                r = self.rules[rid]
                tokens.produce(stack.content, start)
                name = name_with(r.name, line, m)
                names = stack.content + tuple(s for s in (name or "").split() if s)
                if r.kind == MATCH:
                    here = Frame((stack, rid, None, names, names, False))
                    self._captures(line, here, m, r.captures, r, tokens, first, until)
                    tokens.produce(names, end)
                    if not moved:                             # (as vscode-textmate: the open rule is let go, the line ends)
                        stack = stack.parent or stack
                        tokens.produce(stack.content, n)
                        return stack
                else:
                    pushed = Frame((stack, rid, None, names, names, end == n))
                    caps = r.begin_caps
                    self._captures(line, pushed, m, caps, r, tokens, first, until)
                    tokens.produce(names, end)
                    content = names + tuple(s for s in (name_with(r.content, line, m) or "").split() if s)
                    if r.kind == BEGIN_END:
                        src = with_captures(r.end, line, m) if r.end_back else r.end
                    else:
                        src = with_captures(r.while_, line, m) if r.while_back else r.while_
                    if not moved and self._again(stack, rid, pos, entered):
                        tokens.produce(stack.content, n)
                        return stack
                    new = Frame((stack, rid, src, names, content, end == n))
                    entered[id(new)] = (pos, anchor)
                    stack = new
                    anchor = end
            if moved:
                pos = end
                first = False
        return stack

    def _again(self, stack, rid, pos, entered) -> bool:
        """Whether rule rid is already open, opened at this same place (pushing it again would never end)."""
        s = stack
        while s is not None and entered.get(id(s), (-1,))[0] == pos:
            if s.rule == rid:
                return True
            s = s.parent
        return stack.rule == rid and entered.get(id(stack), (-1,))[0] == pos

    def _whiles(self, line, stack, first, pos, anchor, tokens):
        """At a line's start: each open begin/while rule (outermost first) goes on only if its while pattern still
        matches; the first that doesn't closes, with all inside it."""
        chain, s = [], stack
        while s is not None:
            if self.rules[s.rule] is not None and self.rules[s.rule].kind == BEGIN_WHILE:
                chain.append(s)
            s = s.parent
        for frame in reversed(chain):
            rx = self._end_pattern(frame.end_src or NEVER).get(first, anchor == pos)
            m = None
            if rx is not None:
                try:
                    m = rx.search(line, pos, timeout=SEARCH_LIMIT)
                except (TimeoutError, regex.error, ValueError):
                    m = None
            if m is None:
                stack = frame.parent
                break
            r = self.rules[frame.rule]
            tokens.produce(frame.content, m.start())
            self._captures(line, frame, m, r.while_caps, r, tokens, first, time.monotonic() - COMPILING[0] + LINE_LIMIT)
            tokens.produce(frame.content, m.end())
            anchor = m.end()
            if m.end() > pos:
                pos = m.end()
                first = False
        return stack, pos, anchor

    def _next(self, line, stack, first, pos, anchor, cache, n):
        """The first match at or after pos among what the open rule can find (its end too), with injections. As
        vscode's scanner: a pattern's find is kept for the line and used again while it still lies ahead."""
        r = self.rules[stack.rule]
        best, best_at, best_rank = None, n + 1, 0
        end = self._end_pattern(stack.end_src or NEVER) if r.kind == BEGIN_END else None
        if end is not None and not r.end_last:
            m = self._search(end, line, pos, first, anchor, cache)
            if m is not None:
                best, best_at = (END, m), m.start()
        if best_at != pos:
            got = self._scan(r.scanner if r.scanner is not None else self._candidates(r), line, pos, first, anchor, cache, best_at)
            if got is not None:
                best, best_at = got, got[1].start()
            if end is not None and r.end_last and best_at != pos:
                m = self._search(end, line, pos, first, anchor, cache)
                if m is not None and m.start() < best_at:
                    best, best_at = (END, m), m.start()
        inj = self.inject if self.inject is not None else self._injections()
        if inj:
            scopes = stack.content
            for sel, prio, rid in inj:
                if best_at == pos and prio >= 0:
                    continue
                if not sel(scopes):
                    continue
                q = self.rules[rid]
                got = self._scan(q.scanner if q.scanner is not None else self._candidates(q), line, pos, first, anchor, cache, best_at + 1)
                if got is not None:
                    at = got[1].start()
                    if at < best_at or (at == best_at and prio < 0 and best_rank >= 0):
                        best, best_at, best_rank = got, at, prio
        if best is None or best_at > n:
            return None
        return best

    def _scan(self, cands, line, pos, first, anchor, cache, before):
        """The first find among [(rule id, Pattern)] starting before `before`: (rule id, match) or None."""
        best, best_at = None, before
        get = cache.get
        for rid, p in cands:
            if p.plain is not None:
                hit = get(p)
                if hit is not None and hit[0] <= pos:
                    m = hit[1]
                    if m is None:
                        continue
                    at = m.start()
                    if at >= pos:
                        if at < best_at:
                            best, best_at = (rid, m), at
                            if at == pos:
                                break
                        continue
                rx = p.plain
            else:
                rx = p.get(first and pos == 0, anchor == pos)
                if rx is None:
                    continue
            try:
                m = rx.search(line, pos, timeout=SEARCH_LIMIT)
            except (TimeoutError, regex.error, ValueError, IndexError):
                m = None
            if p.plain is not None:
                cache[p] = (pos, m)
            if m is not None:
                at = m.start()
                if at < best_at:
                    best, best_at = (rid, m), at
                    if at == pos:
                        break
        return best

    def _search(self, p: Pattern, line, pos, first, anchor, cache):
        got = self._scan(((0, p),), line, pos, first, anchor, cache, len(line) + 1)
        return got[1] if got is not None else None

    def _captures(self, line, frame, m, caps, r, tokens, first, until):
        """The groups a match caught, each with its capture's scope (nested groups inside each other), and a group
        with patterns of its own coloured by them."""
        if not isinstance(caps, dict) or not caps:
            return
        open_ = []                                           # [(end, scopes)]
        base = frame.names
        count = len(m.groups())
        for k in range(0, count + 1):
            cr = self._capture_rule(caps, k, r.repo, r.grammar)
            if cr is None:
                continue
            try:
                a, b = m.span(k)
            except IndexError:
                continue
            if a < 0 or b <= a:
                continue
            while open_ and open_[-1][0] <= a:
                end, scopes = open_.pop()
                tokens.produce(scopes, end)
            scopes = open_[-1][1] if open_ else base
            tokens.produce(scopes, a)
            name = name_with(cr.name, line, m)
            inner = scopes + tuple(s for s in (name or "").split() if s)
            if cr.raw_patterns:
                content = inner + tuple(s for s in (name_with(cr.content, line, m) or "").split() if s)
                sub = Frame((frame, cr.id, None, inner, content, False))
                self._run(line[:b], sub, first and a == 0, a, tokens, until)
                tokens.produce(inner, b)
                continue
            open_.append((b, inner))
        while open_:
            end, scopes = open_.pop()
            tokens.produce(scopes, end)


class _TooLong(Exception):
    def __init__(self, state):
        super().__init__("line too long to colour")
        self.state = state


class Tokens:
    """A line's tokens, made as the scanner goes: produce(scopes, end) says what the text up to `end` is."""
    __slots__ = ("out", "at", "n")

    def __init__(self, n: int):
        self.out, self.at, self.n = [], 0, n

    def produce(self, scopes, end: int) -> None:
        end = min(end, self.n)
        if end <= self.at:
            return
        if self.out and self.out[-1][2] == scopes and self.out[-1][1] == self.at:
            self.out[-1] = (self.out[-1][0], end, scopes)
        else:
            self.out.append((self.at, end, scopes))
        self.at = end

    def done(self) -> list:
        return self.out


# ================================================================================================ selectors
_SEL_TOKEN = re.compile(r"([LR]:|[\w.:][\w.:\-]*|[,|\-()])")


def parse_selector(text: str) -> list:
    """A scope selector as vscode-textmate reads it: alternatives (`,` or `|`) of conjunctions (operands side by
    side, all needed); an operand is a path of scopes (in order, outermost first), `-` one (it mustn't match), or a
    group in ( ). An alternative may start L: (wins a tie, as an injection) or R:. Returns [(matcher, priority)]:
    a matcher takes a token's scopes."""
    toks, at = _SEL_TOKEN.findall(text or ""), [0]

    def peek():
        return toks[at[0]] if at[0] < len(toks) else None

    def ident(t):
        return t is not None and t not in ",|-()" and t not in ("L:", "R:")

    def operand():
        t = peek()
        if t == "-":
            at[0] += 1
            inner = operand()
            return (lambda sc: not inner(sc)) if inner else None
        if t == "(":
            at[0] += 1
            inner = alternatives()
            if peek() == ")":
                at[0] += 1
            return inner
        names = []
        while ident(peek()):
            names.append(peek())
            at[0] += 1
        return (lambda sc, names=tuple(names): _path(names, sc)) if names else None

    def conjunction():
        parts = []
        while True:
            m = operand()
            if m is None:
                break
            parts.append(m)
        return (lambda sc: all(m(sc) for m in parts)) if parts else None

    def alternatives():
        alts = []
        while True:
            m = conjunction()
            if m is not None:
                alts.append(m)
            if peek() in (",", "|"):
                at[0] += 1
                continue
            break
        return (lambda sc: any(m(sc) for m in alts)) if alts else None

    out = []
    while at[0] < len(toks):
        prio = 0
        if peek() in ("L:", "R:"):
            prio = -1 if peek() == "L:" else 1
            at[0] += 1
        m = conjunction()
        if m is not None:
            out.append((m, prio))
        if peek() in (",", "|"):
            at[0] += 1
        elif m is None:
            at[0] += 1                                        # (something it can't read: passed over)
    return out


def _is(scope: str, sel: str) -> bool:
    return scope == sel or scope.startswith(sel + ".")


def _path(names: tuple, scopes) -> bool:
    i = 0
    for name in names:
        while i < len(scopes) and not _is(scopes[i], name):
            i += 1
        if i == len(scopes):
            return False
        i += 1
    return True


def matches(sel, scopes) -> bool:
    return sel(scopes)


# ================================================================================================ themes
class Theme:
    """A theme's token rules [(scope selector, settings)] as what each token comes to. VS Code's way: going from the
    outermost scope in, each scope a rule names overrides what came before, the most specific rule for it winning
    (more of the name matched, then more parents, then the later rule); each setting (colour, style, Forge's kind)
    on its own."""

    def __init__(self, rules: list):
        self.rules = []
        for order, (selector, settings) in enumerate(rules):
            if not isinstance(selector, str) or not isinstance(settings, dict):
                continue
            for one in selector.split(","):
                path = [s for s in one.strip().split() if not s.startswith("-")]
                if path:
                    self.rules.append((tuple(path[:-1]), path[-1], path[-1].count(".") + 1, order, settings))
        self.by_head = {}
        for rule in self.rules:
            self.by_head.setdefault(rule[1].split(".")[0], []).append(rule)
        self.cache = {}

    def style(self, scopes: tuple) -> dict:
        got = self.cache.get(scopes)
        if got is not None:
            return got
        out = {}
        for i, scope in enumerate(scopes):
            found = []
            for parents, last, size, order, settings in self.by_head.get(scope.split(".")[0], ()):
                if not _is(scope, last):
                    continue
                if parents and not _parents(parents, scopes, i):
                    continue
                found.append(((size, len(parents), order), settings))
            for _key, settings in sorted(found, key=lambda f: f[0]):     # (a more specific rule keeps what a less
                out.update(settings)                                    # specific one set and it doesn't, as VS Code)
        if len(self.cache) > 20000:
            self.cache.clear()
        self.cache[scopes] = out
        return out


def _parents(parents: tuple, scopes: tuple, i: int) -> bool:
    j = i - 1
    for p in reversed(parents):
        while j >= 0 and not _is(scopes[j], p):
            j -= 1
        if j < 0:
            return False
        j -= 1
    return True


# Forge's own colours have kinds, not scopes: these say which scopes are which kind (as VS Code's Dark Modern does)
KINDS = [
    ("comment, punctuation.definition.comment", "comment"),
    ("string, punctuation.definition.string, constant.other.symbol, markup.inline.raw, markup.fenced_code.block, markup.raw", "string"),
    ("string.regexp, constant.character.escape, constant.other.placeholder, constant.character.format", "deco"),
    ("constant.numeric, constant.language, support.constant, constant.other.color, keyword.other.unit", "number"),
    ("keyword, storage, storage.type, storage.modifier, keyword.operator.new, keyword.operator.expression, keyword.operator.word, "
     "keyword.operator.logical.python, keyword.operator.sizeof, keyword.operator.instanceof, keyword.operator.delete, variable.language, "
     "keyword.control, constant.language.import-export-all", "key"),
    ("keyword.operator", "plain"),                                          # (punctuation keeps what it's inside: a heading's #)
    ("entity.name.type, entity.name.class, entity.name.struct, entity.name.enum, entity.name.interface, support.type, support.class, "
     "entity.other.inherited-class, storage.type.cs, storage.type.java, storage.type.primitive, storage.type.built-in, "
     "entity.name.type.parameter, storage.type.generic", "type"),
    ("entity.name.function, support.function, meta.function-call.generic, entity.name.method, variable.function, "
     "entity.name.function.macro, support.function.builtin", "func"),
    ("variable.parameter, meta.function.parameters variable", "param"),
    ("variable.other.property, variable.other.object.property, support.variable.property, meta.object-literal.key, "
     "entity.other.attribute-name, support.type.property-name, variable.other.member", "prop"),
    ("entity.name.namespace, entity.name.type.namespace, entity.name.type.module, entity.name.module, storage.modifier.import, "
     "storage.modifier.package", "ns"),
    ("variable.other.enummember, variable.other.constant, constant.other.enum", "enumm"),
    ("meta.decorator, entity.name.function.decorator, punctuation.definition.decorator, meta.preprocessor, keyword.control.directive, "
     "punctuation.definition.directive, entity.name.function.preprocessor, entity.name.tag, support.other.namespace-prefix, "
     "meta.attribute, storage.type.annotation, punctuation.definition.annotation, invalid", "deco"),
    ("markup.heading, entity.name.section, markup.heading entity.name", "head"),
    ("markup.underline.link, markup.link, string.other.link", "func"),
    ("markup.bold", "bold"),
    ("markup.italic", "italic"),
    ("markup.inserted", "string"),
    ("markup.deleted", "deco"),
    ("markup.changed, meta.diff.header, meta.diff.range", "type"),
    ("log.error, log.exception", "deco"),                                   # (VS Code's log grammar: by level)
    ("log.warning", "number"),
    ("log.info", "func"),
    ("log.debug, log.verbose, log.date", "comment"),
    ("log.constant", "number"),
    ("log.string", "string"),
]
KIND_THEME = None


def kind_theme() -> Theme:
    global KIND_THEME
    if KIND_THEME is None:
        KIND_THEME = Theme([(sel, {"kind": kind}) for sel, kind in KINDS])
    return KIND_THEME


# ================================================================================================ the registry
class Registry:
    """The grammars there are, and the languages they come with. Folders are read in order, a later one's grammar
    for the same scope (or language) winning: Forge's own first, then the extensions'."""

    def __init__(self, folders: list = None, read_json=None):
        self.scopes = {}                                      # scope -> grammar file
        self.languages = {}                                   # VS Code language id -> {"scope", "aliases", "extensions", …}
        self.inject = {}                                      # scope injected into -> [injecting scope]
        self.raws, self.tokenizers = {}, {}
        self._read = read_json or (lambda p: json.loads(Path(p).read_text(encoding="utf-8", errors="replace")))
        for folder in [BUNDLED] + list(folders or []):
            self.add_folder(Path(folder))

    def add_folder(self, folder: Path) -> None:
        """A folder of extensions (each a folder with its package.json), or one extension's own folder."""
        if (folder / "package.json").is_file():
            self.add_extension(folder)
            return
        try:
            kids = sorted(p for p in folder.iterdir() if p.is_dir())
        except OSError:
            return
        for p in kids:
            if (p / "package.json").is_file():
                self.add_extension(p)

    def add_extension(self, folder: Path, manifest: dict = None) -> None:
        try:
            manifest = manifest if manifest is not None else self._read(folder / "package.json")
        except (OSError, ValueError):
            return
        con = manifest.get("contributes") if isinstance(manifest, dict) and isinstance(manifest.get("contributes"), dict) else {}
        base = folder.resolve()
        inside = lambda rel: _inside(base, rel)                # noqa: E731
        for lang in con.get("languages") if isinstance(con.get("languages"), list) else []:
            if not isinstance(lang, dict) or not isinstance(lang.get("id"), str):
                continue
            row = self.languages.setdefault(lang["id"], {"aliases": [], "extensions": [], "filenames": [], "patterns": [], "first": "", "config": None, "scope": ""})
            if isinstance(lang.get("aliases"), list) and lang["aliases"] and not row["aliases"]:
                row["aliases"] = [a for a in lang["aliases"] if isinstance(a, str)]
            for key, theirs in (("extensions", "extensions"), ("filenames", "filenames"), ("patterns", "filenamePatterns")):
                for v in lang.get(theirs) if isinstance(lang.get(theirs), list) else []:
                    if isinstance(v, str) and v and v not in row[key]:
                        row[key].append(v)
            if isinstance(lang.get("firstLine"), str):
                row["first"] = lang["firstLine"]
            conf = inside(lang.get("configuration"))
            if conf is not None:
                row["config"] = conf
        for g in con.get("grammars") if isinstance(con.get("grammars"), list) else []:
            if not isinstance(g, dict) or not isinstance(g.get("scopeName"), str):
                continue
            path = inside(g.get("path"))
            if path is None:
                continue
            self.scopes[g["scopeName"]] = path
            self.raws.pop(g["scopeName"], None)
            if isinstance(g.get("language"), str):
                self.languages.setdefault(g["language"], {"aliases": [], "extensions": [], "filenames": [], "patterns": [], "first": "",
                                                          "config": None, "scope": ""})["scope"] = g["scopeName"]
            for target in g.get("injectTo") if isinstance(g.get("injectTo"), list) else []:
                if isinstance(target, str) and g["scopeName"] not in self.inject.setdefault(target, []):
                    self.inject[target].append(g["scopeName"])
        self.tokenizers.clear()

    def raw(self, scope: str) -> dict:
        if scope not in self.raws:
            path = self.scopes.get(scope)
            self.raws[scope] = load_grammar(path) if path else {}
        return self.raws[scope]

    def injections_for(self, scope: str) -> list:
        return list(self.inject.get(scope, []))

    def tokenizer(self, scope: str):
        """The tokenizer for a top grammar (None when there's no such grammar or nothing to run its patterns)."""
        if regex is None or not scope or scope not in self.scopes:
            return None
        if scope not in self.tokenizers:
            t = Tokenizer(self, scope)
            self.tokenizers[scope] = t if t.ok else None
        return self.tokenizers[scope]

    def scope_for(self, lang_id: str) -> str:
        return (self.languages.get(lang_id) or {}).get("scope", "")

    def language_for(self, path: str, first_line: str = "") -> str:
        """VS Code's language id for a file, by its name, its ending, a pattern, or its first line ("" for none).
        The longest ending wins (".d.ts" over ".ts"), as in VS Code."""
        name = Path(path).name
        low = name.lower()
        best, best_len = "", 0
        for lid, row in self.languages.items():
            if not row.get("scope"):
                continue
            if name in row["filenames"] or low in (f.lower() for f in row["filenames"]):
                return lid
            for end in row["extensions"]:
                if low.endswith(end.lower()) and len(end) > best_len:
                    best, best_len = lid, len(end)
        if best:
            return best
        for lid, row in self.languages.items():
            if row.get("scope") and any(_glob(name, pat) for pat in row["patterns"]):
                return lid
        if first_line:
            for lid, row in self.languages.items():
                if row.get("scope") and row.get("first"):
                    try:
                        if regex is not None and regex.match(translate(row["first"])[0], first_line, timeout=SEARCH_LIMIT):
                            return lid
                    except (regex.error, ValueError, TimeoutError):
                        pass
        return ""


def _glob(name: str, pattern: str) -> bool:
    import fnmatch
    return fnmatch.fnmatch(name, pattern.split("/")[-1].replace("**", "*"))


def _inside(base: Path, rel):
    """A file an extension names, only if it's inside the extension's folder."""
    if not isinstance(rel, str) or not rel:
        return None
    try:
        p = (base / rel).resolve()
    except (OSError, ValueError, RuntimeError):
        return None
    return p if str(p).startswith(str(base) + "/") and p.is_file() else None
