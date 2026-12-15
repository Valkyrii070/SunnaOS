#!/usr/bin/env python3
"""Forge, round 24 (colouring as VS Code does): VS Code's grammars (TextMate), the ones that come with Forge and an
extension's, run by huginn_textmate: Oniguruma's patterns translated for the regex module; what each line is, with
VS Code's own rules (\\G, while rules, an end pattern made from what began it, injections, grammars inside others,
captures with patterns of their own); a hostile grammar can't hang the editor; theme rules picked as VS Code picks
them; the languages grammars bring; and the editor coloured by them.
Usage: code_grammars_test.py <kit root>   (QT_QPA_PLATFORM=offscreen; not as root)"""
import json
import os
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
WINDOW = "--window" in sys.argv
if os.geteuid() == 0:
    sys.exit("not as root: this test writes and removes files")
home = os.environ.get("CODEGRAM_HOME") or tempfile.mkdtemp(prefix="codegram-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/data", XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache",
                  QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"))
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
app = None if WINDOW else QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
import huginn_textmate as tm  # noqa: E402

passed = failed = 0


def ok(what, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok  ", what)
    else:
        failed += 1
        print("FAIL", what, str(extra)[:700], flush=True)


def spin(ms=50):
    lp = QEventLoop()
    QTimer.singleShot(ms, lp.quit)
    lp.exec()


def wait(cond, secs=15.0):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if cond():
            return True
        spin(40)
    return bool(cond())


def lines(tok, text):
    """[[(text, innermost scope, all scopes)…] for each line]"""
    out, state = [], None
    for k, line in enumerate(text.split("\n")):
        toks, state = tok.line(line, state, k == 0)
        out.append([(line[a:b], sc[-1], sc) for a, b, sc in toks])
    return out


def scope_of(rows, word, row=None):
    for k, r in enumerate(rows):
        if row is not None and k != row:
            continue
        for text, last, _all in r:
            if text.strip() == word:
                return last
    return None


def has(rows, word, scope, row=None):
    for k, r in enumerate(rows):
        if row is not None and k != row:
            continue
        for text, _last, scopes in r:
            if text.strip() == word and any(s == scope or s.startswith(scope + ".") for s in scopes):
                return True
    return False


if not WINDOW:
    ok("the regex module is there (python3-regex)", tm.regex is not None)

    # ============================================================================ patterns
    print("== Oniguruma's patterns, translated")
    T = lambda src: tm.translate(src)[0]                   # noqa: E731
    R = lambda src: tm.Pattern(src).get(True, True)       # noqa: E731
    ok("\\x{85 2028} is several characters", R(r"[\x{85 2028 2029}]").fullmatch("\u2028") is not None)
    ok("\\x{1F600}: past U+FFFF", R(r"\x{1F600}").fullmatch("😀") is not None)
    ok("\\h is a hex digit (not regex's horizontal space)", R(r"\h+").fullmatch("bEef") and not R(r"\h").fullmatch(" "))
    ok("{2,0}: Oniguruma's possessive 0-to-2", T("a{2,0}") == "a{0,2}+")
    ok("{document} is the characters, not a count", R(r"\\end{document}").search(r"\end{document}") is not None)
    ok("an escape Oniguruma doesn't know is its letter (\\V)", R(r"\VerbatimOut").fullmatch("VerbatimOut") is not None)
    ok("\\e and \\cA are the escape and a control character", R(r"\e\cA").fullmatch("\x1b\x01") is not None)
    ok("\\z is the very end, \\Z before a last line break", R(r"x\z").search("x\n") is None and R(r"x\Z").search("x\n") is not None)
    ok("a call of a named group (\\g<name>), even with a - in the name", R(r"(?<my-num>\d)\+\g<my-num>").fullmatch("1+2") is not None)
    ok("Oniguruma's absent operator (?~…)", R(r"/\*(?~\*/)\*/").fullmatch("/* a */") and not R(r"/\*(?~\*/)\*/").fullmatch("/* a */ */"))
    ok("a condition on a named group", R(r"(?<q>')?x(?(<q>)')").fullmatch("'x'") is not None)
    ok("-- inside a set is two characters (a set operation in regex)", R(r"[a--]").fullmatch("-") is not None)
    p = tm.Pattern(r"\Gfoo")
    ok("\\G matches only where the last match ended: two forms",
       p.get(False, True).search("xfoo", 1) is not None and p.get(False, False).search("xfoo", 1) is None)
    p = tm.Pattern(r"\Afoo")
    ok("\\A only on a file's first line", p.get(True, False).search("foo") is not None and p.get(False, False).search("foo") is None)
    total, bad = 0, []
    for f in sorted((KIT / "apps" / "data" / "grammars").glob("*/syntaxes/*.json")):
        def walk(o):
            global total
            if isinstance(o, dict):
                for k, v in o.items():
                    if k in ("match", "begin", "end", "while") and isinstance(v, str):
                        v = tm._BACKREF.sub("x", v) if k in ("end", "while") else v
                        total += 1
                        why = tm.compile_check(v)
                        if why:
                            bad.append((f.name, why[:60]))
                    else:
                        walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)
        walk(json.loads(f.read_text()))
    ok(f"all but a handful of the {total:,} patterns in Forge's grammars compile", total > 15000 and len(bad) <= 3, bad[:5])

    # ============================================================================ grammars
    print("== VS Code's grammars")
    reg = tm.Registry()
    ok("Forge has VS Code's grammars (about 80) and their languages", len(reg.scopes) >= 80 and len(reg.languages) >= 60, (len(reg.scopes), len(reg.languages)))
    for lang in ("python", "javascript", "typescript", "typescriptreact", "cpp", "c", "csharp", "java", "go", "rust", "ruby", "php", "lua", "shellscript",
                 "powershell", "markdown", "html", "css", "scss", "json", "yaml", "xml", "sql", "swift", "dart", "r", "julia", "latex", "dockerfile", "makefile"):
        t = reg.tokenizer(reg.scope_for(lang))
        if t is None:
            ok(f"{lang}: has a grammar", False)
            continue
        rows = lines(t, "x = 1 # y // z\nfoo(bar, 'baz')\n")
        if not (len(rows) == 3 and all(rows[:2])):
            ok(f"{lang}: its grammar colours a line", False, rows)
    ok("every one of 30 languages has a grammar that colours its lines", True)
    py = reg.tokenizer("source.python")
    rows = lines(py, 'def greet(name: str = "x") -> None:\n    """Say\n    hi."""\n    print(f"hi {name!r}")  # done\n    return re.compile(r"[a-z]+")')
    ok("Python: def, its name, a parameter, a type", scope_of(rows, "def") == "storage.type.function.python" and scope_of(rows, "greet") == "entity.name.function.python"
       and has(rows, "name", "variable.parameter", 0) and scope_of(rows, "str") == "support.type.python", rows[0])
    ok("…a docstring over lines (the state carried from one line to the next)", has(rows, "hi.", "string.quoted.docstring", 2), rows[2])
    ok("…an f-string's {name} and !r, a comment", has(rows, "{", "constant.character.format.placeholder", 3) and has(rows, "done", "comment.line", 3), rows[3])
    ok("…a raw string as a regular expression (MagicRegExp, a grammar inside the grammar)", has(rows, "+", "keyword.operator.quantifier.regexp", 4), rows[4])
    js = reg.tokenizer("source.js")
    rows = lines(js, "/** @param {string} url */\nexport async function load(url) { return await fetch(`${url}/x`); }\nconst re = /ab+c/gi;")
    ok("JavaScript: JSDoc in a comment (an injection grammar)", has(rows, "param", "storage.type.class.jsdoc", 0) and has(rows, "string", "entity.name.type.instance.jsdoc", 0), rows[0])
    ok("…export async function, its name, a template string's ${…}", scope_of(rows, "load") == "entity.name.function.js" and has(rows, "${", "punctuation.definition.template-expression.begin", 1), rows[1])
    ok("…a /regex/ with its flags", has(rows, "+", "keyword.operator.quantifier.regexp", 2) and scope_of(rows, "gi") == "keyword.other.js", rows[2])
    cpp = reg.tokenizer("source.cpp")
    rows = lines(cpp, 'template <typename T> class Box { int n = 0x1F; };\nauto s = R"x(raw )" here)x";\n/* a\n b */ int k;')
    ok("C++: template, its parameter, a class's name", scope_of(rows, "template") == "storage.type.template.cpp" and scope_of(rows, "Box") == "entity.name.type.class.cpp", rows[0])
    ok("…a raw string ends only at its own )x\" (the end pattern made from what began it)", has(rows, 'raw )" here', "string.quoted.double.raw", 1)
       and has(rows, "s", "variable.other", 1), rows[1])
    ok("…a block comment over lines, and code after it", has(rows, "b", "comment.block", 3) and scope_of(rows, "int", ) and has(rows, "int", "storage.type", 3), rows[3])
    rs = reg.tokenizer("source.rust")
    rows = lines(rs, 'let s = r#"a "quoted" b"#;\nprintln!("{s:?}");')
    ok("Rust: a raw string with \" inside it, ended by its own \"#, a macro", has(rows, 'a "quoted" b', "string.quoted.double", 0) and scope_of(rows, ";", 0) == "punctuation.semi.rust"
       and scope_of(rows, "println!") == "entity.name.function.macro.rust", rows)
    sh = reg.tokenizer("source.shell")
    rows = lines(sh, "cat <<EOF\nhello $USER\nEOF\necho done")
    ok("Shell: a here-document ends at its own word, and what follows is code again",
       has(rows, "hello", "string.unquoted.heredoc", 1) and scope_of(rows, "echo", 3) == "support.function.builtin.shell", rows)
    md = reg.tokenizer("text.html.markdown")
    rows = lines(md, "# Title\n\n> quoted *em*\n\n```python\nimport os\nx = 1\n```\nafter")
    ok("Markdown: a heading, a quote (a while rule), emphasis", has(rows, "Title", "markup.heading", 0) and has(rows, "quoted", "markup.quote", 2)
       and has(rows, "em", "markup.italic", 2), rows[:3])
    ok("…a ```python block's first line is Python (a rule opened at the fence line's very end)", scope_of(rows, "import") == "keyword.control.import.python", rows[5])
    ok("…and after the block, Markdown again", not any("python" in s for _t, _l, sc in rows[8] for s in sc), rows[8])
    html = reg.tokenizer("text.html.derivative")
    rows = lines(html, "<style>\nbody { color: red; }\n</style>\n<script>\nlet x = 1;\n</script>\n<p class=\"a\">hi</p>")
    ok("HTML: CSS in <style> (a grammar taken in), closed at </style>", scope_of(rows, "color") == "support.type.property-name.css" and has(rows, "p", "entity.name.tag", 6), rows[1])
    ok("…JavaScript in <script> over lines", scope_of(rows, "let") == "storage.type.js" and scope_of(rows, "class") == "entity.other.attribute-name.html", rows[4])
    yml = reg.tokenizer("source.yaml")
    rows = lines(yml, "on:\n  push:\n    branches: [main]\nrun: |\n  echo hi\nx: 1 # c")
    ok("YAML: keys, a flow list, a block scalar, a comment", scope_of(rows, "branches") == "entity.name.tag.yaml" and has(rows, "echo hi", "string", 4)
       and has(rows, "c", "comment", 5), rows)

    # ============================================================================ hostile grammars
    print("== a grammar can't hang the editor")
    ext = Path(home) / "exts" / "evil"
    (ext / "syntaxes").mkdir(parents=True)
    EVIL = {"scopeName": "source.evil", "patterns": [{"include": "#loop"}, {"match": "(a+)+$", "name": "slow"}, {"begin": "(?=z)", "end": "(?=z)", "name": "stuck"},
                                                     {"match": "(?=q)", "name": "nothing"}, {"include": "$self"}],
            "repository": {"loop": {"patterns": [{"include": "#loop"}, {"include": "$self"}]}}}
    (ext / "syntaxes" / "evil.json").write_text(json.dumps(EVIL))
    (ext / "syntaxes" / "big.json").write_text(json.dumps({"scopeName": "source.big", "patterns": [{"match": "x" * 100, "name": "x"}] * 90000}))
    (ext / "package.json").write_text(json.dumps({"name": "evil", "contributes": {
        "languages": [{"id": "evil", "extensions": [".evil"]}],
        "grammars": [{"language": "evil", "scopeName": "source.evil", "path": "./syntaxes/evil.json"}, {"scopeName": "source.out", "path": "../../../../etc/passwd"},
                     {"scopeName": "source.big", "path": "./syntaxes/big.json"}]}}))
    reg2 = tm.Registry([Path(home) / "exts"])
    t = reg2.tokenizer("source.evil")
    t0 = time.monotonic()
    rows = lines(t, "a" * 40 + "b\nzzz\nqqq\nok")
    took = time.monotonic() - t0
    ok("patterns that backtrack for ever, include themselves, or match nothing where they begin: done in time", took < 3 and len(rows) == 4, f"{took:.1f} s")
    ok("a grammar outside its extension's folder isn't read", "source.out" not in reg2.scopes)
    tm.MAX_GRAMMAR, was = 1_000_000, tm.MAX_GRAMMAR
    reg2.raws.clear()
    ok("a grammar file too big isn't read", reg2.raw("source.big") == {} and (ext / "syntaxes" / "big.json").stat().st_size > 1_000_000)
    tm.MAX_GRAMMAR = was
    bomb = b'<?xml version="1.0"?><!DOCTYPE p [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;">]><plist><dict><key>scopeName</key><string>&b;</string></dict></plist>'
    (ext / "syntaxes" / "bomb.tmLanguage").write_bytes(bomb)
    ok("a plist grammar with entity declarations is refused (no expanding bombs)", tm.load_grammar(ext / "syntaxes" / "bomb.tmLanguage") == {})

    # ============================================================================ themes
    print("== theme rules")
    th = tm.Theme([("string", {"fg": "#111111"}), ("string.quoted.double", {"fg": "#222222"}), ("source.python string", {"fg": "#333333"}),
                   ("comment", {"fg": "#444444", "style": "italic"}), ("comment.line.todo", {"style": ""}), ("keyword, storage.type", {"fg": "#555555"})])
    ok("the most specific rule for the deepest scope wins", th.style(("source.js", "string.quoted.double.js"))["fg"] == "#222222")
    ok("…a rule with a parent scope outranks one without, for the same scope", th.style(("source.python", "string.quoted.single.python"))["fg"] == "#333333")
    ok("…each setting on its own: a rule that only takes the italics away keeps the colour",
       th.style(("source.c", "comment.line.todo")) == {"fg": "#444444", "style": ""})
    ok("…a rule naming several scopes", th.style(("source.c", "storage.type.c"))["fg"] == "#555555")
    import huginn_vscode as vsc  # noqa: E402
    got = vsc.theme({"name": "T", "type": "dark", "colors": {"editor.background": "#000000"},
                     "tokenColors": [{"scope": ["comment", "string.regexp"], "settings": {"foreground": "#abc", "fontStyle": "italic bold"}},
                                     {"scope": "keyword.control", "settings": {"fontStyle": ""}}]})
    ok("a VS Code theme keeps all its rules, for grammars", got.get("rules") == [["comment", "#AABBCC", "italic bold"], ["string.regexp", "#AABBCC", "italic bold"],
                                                                                ["keyword.control", "", "none"]], got.get("rules"))

    # ============================================================================ Forge
    print("== Forge")
    import huginn_code as hc  # noqa: E402
    import huginn_extensions as hx  # noqa: E402
    proj = Path(home) / "proj"
    proj.mkdir()
    for name, text in {"a.py": "x = 1\n", "b.tsx": "const a = <div/>;\n", "c.h": "int f(void);\n", "d.scss": "$a: 1;\n", "e.rb": "puts 'x' # c\n",
                       "f.tex": "\\section{A}\n", "build": "#!/bin/bash\necho hi\n", "g.log": "ERROR x\n", "Dockerfile": "FROM x\n"}.items():
        (proj / name).write_text(text)
    be = hc.Code()
    be._apply_settings()
    lang_of = lambda n: hc.language_of(str(proj / n), (proj / n).read_text())   # noqa: E731
    scope = lambda n: be._tm_scope(lang_of(n), str(proj / n), (proj / n).read_text())   # noqa: E731
    ok("a .py file: Python, with VS Code's Python grammar", lang_of("a.py") == "Python" and scope("a.py") == "source.python")
    ok("a .tsx file: TypeScript, coloured as TypeScript React (VS Code's choice for that ending)", lang_of("b.tsx") == "TypeScript" and scope("b.tsx") == "source.tsx", scope("b.tsx"))
    ok("a .h Forge takes for C: the C grammar (not VS Code's C++ for every .h)", lang_of("c.h") == "C" and scope("c.h") == "source.c", (lang_of("c.h"), scope("c.h")))
    ok("a .scss file Forge opens as CSS: the SCSS grammar", lang_of("d.scss") == "CSS" and scope("d.scss") == "source.css.scss", (lang_of("d.scss"), scope("d.scss")))
    ok("Ruby, LaTeX and Log: languages the grammars bring", (lang_of("e.rb"), lang_of("f.tex"), lang_of("g.log")) == ("Ruby", "LaTeX", "Log")
       and scope("e.rb") == "source.ruby" and scope("f.tex") == "text.tex.latex", (lang_of("e.rb"), lang_of("f.tex"), lang_of("g.log")))
    ok("…with their comments, from the language's settings (Ruby: #, LaTeX: %)", hc.LANGS["Ruby"][1] == "#" and hc.LANGS["LaTeX"][1] == "%", (hc.LANGS["Ruby"][1:3], hc.LANGS["LaTeX"][1:3]))
    ok("a file with no ending, by its first line (#!/bin/bash): Shell", lang_of("build") == "Shell" and scope("build") == "source.shell", (lang_of("build"), scope("build")))
    ok("a Dockerfile, by its name", lang_of("Dockerfile") == "Docker" and scope("Dockerfile") == "source.dockerfile", (lang_of("Dockerfile"), scope("Dockerfile")))
    be.setSetting("huginn.editor.grammars", False)
    ok("with VS Code's grammars switched off, Forge's own colouring", scope("a.py") == "" and be.property("options")["grammars"] == "")
    be.setSetting("huginn.editor.grammars", True)

    COLOURS = {"key": "#C792EA", "comment": "#6B7385", "string": "#A5D6A7", "number": "#F78C6C", "type": "#7FDBCA", "func": "#82AAFF", "deco": "#FF8FA3",
               "head": "#7C8CFF", "param": "#F2C38F", "prop": "#B2CCD6", "ns": "#FFCB6B", "enumm": "#F78C6C", "plain": "#D4D4D4", "br0": "#FFD700", "br1": "#DA70D6", "br2": "#179FFF"}
    st = hc.CodeStyler(None, "Python", COLOURS, grammar=be._grammars().tokenizer("source.python"))
    line = 'def f(a, b=(1, [2])): return "(x)"  # [c]'
    spans, s1 = st.scan(line, -1)
    kinds = {line[a:a + n]: k for a, n, k in spans}
    ok("the editor's colours by kind: key word, function, parameter, number, string, comment",
       kinds.get("def") == "key" and kinds.get("f") == "func" and kinds.get("a") == "param" and kinds.get("1") == "number" and kinds.get('"(x)"', kinds.get("(x)")) == "string"
       and any(k == "comment" for k in kinds.values()), kinds)
    brs = [(line[a], k) for a, n, k in spans if k.startswith("br")]
    ok("brackets by how deep they are, none inside a string or a comment", brs == [("(", "br0"), ("(", "br1"), ("[", "br2"), ("]", "br2"), (")", "br1"), (")", "br0")], brs)
    _, s2 = st.scan(line, -1)
    ok("the same line from the same state leaves the same state number (Qt stops there)", s1 == s2 and st.scan("x", s1)[1] == st.scan("x", s1)[1])
    spans, s3 = st.scan("y = '" + "z" * 25000, s1)
    ok("a line over 20,000 characters isn't coloured, and the state goes on", spans == [] and s3 == s1)
    rules = got["rules"] + [["entity.name.function", "#010203", ""]]
    st2 = hc.CodeStyler(None, "Python", COLOURS, grammar=be._grammars().tokenizer("source.python"), rules=rules)
    spans, _ = st2.scan("def f(): pass  # c", -1)
    kinds = {k for a, n, k in spans}
    ok("with a VS Code theme: its own colours and styles", "tm:#010203:" in kinds and "tm:#AABBCC:italic bold" in kinds, kinds)
    f = st2.fmt["tm:#AABBCC:italic bold"]
    ok("…made into formats when first used", f.fontItalic() and f.fontWeight() >= 700 and f.foreground().color().name() == "#aabbcc")

    from PySide6.QtGui import QTextCursor, QTextDocument  # noqa: E402
    text = "\n".join((f"def f{n}(a, b):\n    return [a, (b, {{'k': {n}}})]  # c" if n % 3 else f"x{n} = \"s\" + str({n})") for n in range(4000))
    doc = QTextDocument()
    doc.documentLayout()
    live = hc.CodeStyler(doc, "Python", COLOURS, grammar=be._grammars().tokenizer("source.python"))
    doc.setPlainText(text)
    wait(lambda: live.frontier is None, 60)
    cur = QTextCursor(doc)
    cur.setPosition(doc.findBlockByNumber(5).position())
    t0 = time.monotonic()
    cur.insertText('"""')
    took = time.monotonic() - t0
    ok("typing \"\"\" near the top of 6,666 lines: the key isn't held while every line after it is coloured again",
       took < 0.4 and live.frontier is not None, f"{took * 1000:.0f} ms")
    wait(lambda: live.frontier is None, 60)

    def same_as_fresh():
        ref = QTextDocument()
        ref.documentLayout()
        fresh = hc.CodeStyler(ref, "Python", COLOURS, grammar=be._grammars().tokenizer("source.python"))
        ref.setPlainText(doc.toPlainText())
        wait(lambda: fresh.frontier is None, 60)
        f = lambda b: [(r.start, r.length, r.format.foreground().color().name()) for r in b.layout().formats()]   # noqa: E731
        a, b, diff = doc.firstBlock(), ref.firstBlock(), 0
        while a.isValid():
            diff += f(a) != f(b)
            a, b = a.next(), b.next()
        return diff
    ok("…the pass colours the rest after: the same as colouring the new text afresh", same_as_fresh() == 0)
    cur.setPosition(doc.findBlockByNumber(5).position())
    cur.setPosition(doc.findBlockByNumber(5).position() + 3, QTextCursor.MoveMode.KeepAnchor)
    cur.removeSelectedText()
    wait(lambda: live.frontier is None, 60)
    ok("…and taken away again, the same", same_as_fresh() == 0)

    # ============================================================================ an extension's grammar
    print("== an extension's grammar")
    pack = Path(home) / "zork.vsix"
    with zipfile.ZipFile(pack, "w") as z:
        z.writestr("extension/package.json", json.dumps({"name": "zork", "publisher": "astrid", "version": "1.0.0", "contributes": {
            "languages": [{"id": "zork", "aliases": ["Zork"], "extensions": [".zork"], "configuration": "./zork.language-configuration.json"}],
            "grammars": [{"language": "zork", "scopeName": "source.zork", "path": "./syntaxes/zork.tmLanguage.json"}]}}))
        z.writestr("extension/zork.language-configuration.json", '{ // comments\n "comments": {"lineComment": ";;", "blockComment": ["{-", "-}"]},}')
        z.writestr("extension/syntaxes/zork.tmLanguage.json", json.dumps({"scopeName": "source.zork", "patterns": [
            {"match": "\\b(go|take)\\b", "name": "keyword.control.zork"}, {"match": ";;.*", "name": "comment.line.zork"},
            {"begin": "\"", "end": "\"", "name": "string.quoted.zork"}]}))
        z.writestr("extension/out/extension.js", "throw 1")
    row = hx.install(str(pack))
    there = hx.DIR / "astrid.zork"
    ok("installing keeps its grammar and its language's settings", (there / "syntaxes" / "zork.tmLanguage.json").is_file() and (there / "zork.language-configuration.json").is_file()
       and not (there / "out").exists())
    ok("…and says it takes its colouring", "1 syntax grammar (colouring)" in row["takes"] and "colouring" not in row.get("leaves", ""), row)
    be._ext_changed()
    (proj / "west.zork").write_text('go west ;; the door\ntake "lamp"\n')
    ok("a .zork file opens as Zork, coloured by the extension's grammar", lang_of("west.zork") == "Zork" and scope("west.zork") == "source.zork", (lang_of("west.zork"), scope("west.zork")))
    ok("…with its comments from the extension (Toggle Comment uses ;;)", hc.LANGS["Zork"][1:3] == (";;", ("{-", "-}")), hc.LANGS["Zork"][1:3])
    zt = be._grammars().tokenizer("source.zork")
    rows = lines(zt, (proj / "west.zork").read_text())
    ok("…its words, comments and strings", scope_of(rows, "go") == "keyword.control.zork" and has(rows, ";; the door", "comment.line", 0)
       and has(rows, '"lamp"', "string", 1), rows)
    hx.set_on("astrid.zork", False)
    be._ext_changed()
    ok("switched off: its language goes too", "Zork" not in hc.LANGS and hc.language_of(str(proj / "west.zork")) == "Text" and scope("west.zork") == "")

# ================================================================================ the window
if WINDOW:
    import huginn_app as ha
    wproj = Path(home) / "win"
    wproj.mkdir(exist_ok=True)
    (wproj / "a.rb").write_text("class Foo < Bar\n  def hi(x) = puts \"#{x}\" # c\nend\n")
    (wproj / "b.md").write_text("# Head\n\n```python\nimport os\n```\n")

    def walk(item):
        yield item
        for k in item.childItems():
            yield from walk(k)

    def checks(engine):
        be = engine.rootContext().contextProperty("Backend")

        def colours_of(name):
            d = next(x for x in be._docs if x.path.endswith(name))
            out, b = [], d.editor.surface.document.firstBlock() if d.editor is not None else None
            while b is not None and b.isValid():
                out.append({b.text()[r.start:r.start + r.length]: r.format.foreground().color().name() for r in b.layout().formats()})
                b = b.next()
            return d, out
        be.openFile(str(wproj / "a.rb"), True, -1, 0)
        wait(lambda: any(x.path.endswith("a.rb") and getattr(x, "styler", None) is not None for x in be._docs), 10)
        spin(500)
        d, rows = colours_of("a.rb")
        ok("window: a Ruby file is coloured by its grammar", d.lang == "Ruby" and d.styler.tm is not None and d.styler.tm.scope == "source.ruby", d.lang)
        key = rows[0].get("class") if rows else None
        ok("window: …class and def as key words, the class's name as a type", key and key == rows[1].get("def") and rows[0].get("Foo") and rows[0]["Foo"] != key, rows[:2])
        be.openFile(str(wproj / "b.md"), True, -1, 0)
        wait(lambda: any(x.path.endswith("b.md") and getattr(x, "styler", None) is not None for x in be._docs), 10)
        spin(500)
        d, rows = colours_of("b.md")
        ok("window: a Markdown code block's Python is coloured as Python (import: a key word)", len(rows) > 3 and key and rows[3].get("import") == key, rows)
        be.setSetting("huginn.editor.grammars", False)
        spin(800)
        d, _rows = colours_of("b.md")
        ok("window: switched off, the editor goes back to Forge's own colouring", d.styler.tm is None)
        QGuiApplication.instance().quit()

    def run(engine):
        global failed
        try:
            checks(engine)
        except Exception:                                          # noqa: BLE001
            import traceback
            traceback.print_exc()
            failed += 1
            QGuiApplication.instance().quit()

    class Engine(ha.QQmlApplicationEngine):
        def load(self, *a):
            super().load(*a)
            QTimer.singleShot(900, lambda: run(self))
    ha.QQmlApplicationEngine = Engine
    sys.argv = ["huginn_app.py", "code", str(wproj), "--shot", os.path.join(home, "shot.png")]
    try:
        ha.main()
    except SystemExit:
        pass
    print(f"{passed} passed, {failed} failed")
    sys.exit(1 if failed or passed < 3 else 0)

w = subprocess.run([sys.executable, "-u", "-W", "ignore", __file__, str(KIT), "--window"], capture_output=True, text=True, timeout=600,
                   env=dict(os.environ, HUGINN_SHOT_DELAY="60000", CODEGRAM_HOME=home))
for line in w.stdout.splitlines():
    if line.startswith(("ok  ", "FAIL")):
        print(line)
        if line.startswith("ok  "):
            passed += 1
        else:
            failed += 1
if w.returncode != 0 and "FAIL" not in w.stdout:
    failed += 1
    print("FAIL the window's checks didn't run:", (w.stdout + w.stderr)[-2500:])
print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
