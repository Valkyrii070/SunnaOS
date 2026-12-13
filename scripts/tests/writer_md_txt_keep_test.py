"""Writer: rich edits on a Markdown (.md) or plain text (.txt) file are never thrown away at the next save. What the file
can't hold (comments, footnotes, tracked changes, page setup, colours…) makes the document go on as a Writer document
beside it, and that's said; ordinary Markdown keeps saving to the .md as before (backlog Office item 8, 2026-12-07).
    python3 writer_md_txt_keep_test.py <repo root>"""
import os
import shutil
import sys
import tempfile

if hasattr(os, "geteuid") and os.geteuid() == 0:
    sys.exit("not as root: this writes and removes files")
ROOT = sys.argv[1] if len(sys.argv) > 1 else "."
home = tempfile.mkdtemp(prefix="writer-keep-")
os.environ.update(HOME=home, QT_QPA_PLATFORM="offscreen", XDG_DATA_HOME=home + "/.local/share", XDG_CACHE_HOME=home + "/.cache",
                  XDG_CONFIG_HOME=home + "/.config", XDG_STATE_HOME=home + "/.local/state")
docs = os.path.join(home, "Documents")
os.makedirs(docs)
sys.path[:0] = [ROOT + "/apps", ROOT + "/shell"]
from pathlib import Path  # noqa: E402  (after HOME is set: the modules read it as they load)

from PySide6.QtGui import QGuiApplication, QTextCursor, QTextDocument  # noqa: E402

app = QGuiApplication([])
import huginn_writer as hw  # noqa: E402

ok = fail = 0


def check(what, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("FAIL", what, extra)


class Quick:                                   # what the editor hands Writer: its document
    def __init__(self):
        self.d = QTextDocument()

    def textDocument(self):
        return self.d


PIC = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
PLAIN_MD = ("# Garden notes\n\n## Spring\n\nSow the **peas** in *April*; ~~not~~ the beans after the [last frost](https://example.org).\n\n"
            "`code` and\n\n```\nblock of code\n```\n\n> a quote\n\n- [ ] dig\n- [x] buy seeds\n\n1. one\n2. two\n\n"
            "|Plant|When|\n|-|-|\n|Peas|April|\n\n![pic](" + PIC + ")\n")


def writer():
    w = hw.Writer()
    w.attach(Quick())
    return w


def fresh(name, text):
    p = Path(docs) / name
    p.write_text(text, encoding="utf-8")
    return p


def type_at_end(w, text):
    c = QTextCursor(w._doc)
    c.movePosition(QTextCursor.End)
    c.insertText(text)


said = []

# ------------------------------------------------------------------ ordinary Markdown and text stay where they are
w = writer()
w.failed.connect(said.append)
md = fresh("Garden notes.md", PLAIN_MD)
w.open(str(md))
check("a Markdown file opened has nothing it can't keep", w._cant_keep(".md") == [], w._cant_keep(".md"))
type_at_end(w, " More words.")
w.style(0, 6, "heading")                       # Writer's own heading, quote and code styles are Markdown's too
w.style(20, 25, "bold")
check("words, bold and a heading still fit in Markdown", w._cant_keep(".md") == [], w._cant_keep(".md"))
check("…and it saves to the .md as before", w.save() and w._path == md and "More words." in md.read_text(encoding="utf-8"), w._path)
check("…with no note", not w.keptAs)
check("no Writer document was made beside it", not (Path(docs) / "Garden notes.html").exists())

styled = fresh("Styles.md", "one\n\ntwo\n\nthree\n\nfour\n")
w.open(str(styled))
w.style(0, 0, "title")
w.style(4, 4, "quote")
w.style(8, 8, "code")
w.style(14, 14, "bullet")
check("Writer's title, quote, code and list styles fit in Markdown", w._cant_keep(".md") == [], (w._cant_keep(".md"), w._doc.toPlainText()))

txt = fresh("List.txt", "milk\neggs\n")
w.open(str(txt))
check("a text file opened has nothing it can't keep", w._cant_keep(".txt") == [], w._cant_keep(".txt"))
type_at_end(w, "bread\n")
check("typing in a text file saves to it", w.save() and w._path == txt and "bread" in txt.read_text(encoding="utf-8"))

# ------------------------------------------------------------------ each rich edit: the .md is left alone, all of it is kept


def rich(name, do, word, reopen_check):
    p = fresh(name + ".md", "# " + name + "\n\nSome words here to work on.\n")
    before = p.read_bytes()
    w.open(str(p))
    do(w)
    lost = w._cant_keep(".md")
    check(f"{name}: said as something Markdown can't keep", any(word in x for x in lost), lost)
    check(f"{name}: saved", w.save())
    check(f"{name}: the .md is untouched", p.read_bytes() == before)
    html_path = Path(docs) / (name + ".html")
    check(f"{name}: a Writer document beside it", w._path == html_path and html_path.is_file(), w._path)
    check(f"{name}: the note names the files and the reason", w.keptAs.get("from") == p.name and w.keptAs.get("to") == html_path.name
          and any(word in x for x in w.keptAs.get("why", [])), w.keptAs)
    type_at_end(w, " Later.")
    w.save()
    check(f"{name}: later saves go to the Writer document", "Later." in html_path.read_text(encoding="utf-8") and p.read_bytes() == before)
    w2 = writer()
    w2.open(str(html_path))
    check(f"{name}: it comes back when the Writer document is opened", reopen_check(w2))
    return html_path


def comment(w):
    w.addNote(len(w._doc.toPlainText()) - 10, len(w._doc.toPlainText()) - 4, "Check this")


rich("Comment", comment, "comments", lambda x: any(n.get("text") == "Check this" for n in x._review["notes"].values()))


def footnote(w):
    ident = w.insertFootnote(10)
    w.setFootnote(ident, "Source: the almanac")


rich("Footnote", footnote, "footnotes", lambda x: "Source: the almanac" in x._foot["notes"].values())
rich("Tracking", lambda w: w.setTracking(True), "tracked changes", lambda x: x._review.get("track"))
rich("Header", lambda w: w.setPage("header", "Allotment 12"), "page setup", lambda x: x._setup["header"] == "Allotment 12")
rich("Colour", lambda w: w.style(12, 17, "#C0392B"), "text colours", lambda x: "c0392b" in x.html_text().lower())
rich("Centred", lambda w: w.style(12, 12, "center"), "centred", lambda x: "center" in x.html_text())
rich("Highlight", lambda w: w.style(12, 17, "mark:#FFE58F"), "highlighting", lambda x: "ffe58f" in x.html_text().lower())
rich("Size", lambda w: w.style(12, 17, "size:20"), "text sizes", lambda x: "20pt" in x.html_text())

# a name that's taken is never written over
fresh("Taken.html", "<p>someone else's</p>")
p = fresh("Taken.md", "Words.\n")
w.open(str(p))
comment(w)
w.save()
check("an existing Writer document of that name is left alone", (Path(docs) / "Taken.html").read_text() == "<p>someone else's</p>"
      and w._path.name == "Taken 2.html", w._path)

# ------------------------------------------------------------------ plain text: styles, headings and tables can't stay
for name, do, word in (("Bold", lambda w: w.style(0, 4, "bold"), "bold"), ("Heading", lambda w: w.style(0, 0, "heading"), "headings"),
                       ("Table", lambda w: w.insertTable(0, 2, 2), "tables"),
                       ("Picture", lambda w: QTextCursor(w._doc).insertHtml(f'<img src="{PIC}"/>'), "pictures")):
    p = fresh(name + ".txt", "Some words in a text file.\n")
    before = p.read_bytes()
    w.open(str(p))
    do(w)
    w.save()
    check(f"text file + {name}: the .txt is untouched and it went on as a Writer document",
          p.read_bytes() == before and w._path.suffix == ".html" and any(word in x for x in w.keptAs.get("why", [])), (w._path, w.keptAs))

# ------------------------------------------------------------------ the note goes with the document; leaving keeps everything
w.open(str(md))
check("opening another document takes the note away", not w.keptAs)
p = fresh("Leaving.md", "Words to leave.\n")
w.open(str(p))
footnote(w)
other = fresh("Other.md", "Other.\n")
w.open(str(other))                             # (saved on the way out: the switch happens there too)
check("a footnote added just before opening another file is kept", (Path(docs) / "Leaving.html").is_file()
      and "Source: the almanac" in (Path(docs) / "Leaving.html").read_text(encoding="utf-8")
      and p.read_text() == "Words to leave.\n")

# ------------------------------------------------------------------ a folder that can't be written: the Writer document goes to Documents
locked = Path(home) / "locked"
locked.mkdir()
p = locked / "Readonly.md"
p.write_text("Words.\n")
os.chmod(locked, 0o555)
if os.access(locked, os.W_OK):
    print("(skipped the read-only folder check: this user can write anywhere)")
else:
    w.open(str(p))
    comment(w)
    check("a read-only folder: saved in Documents instead", w.save() and w._path.parent == Path(docs) and w._path.suffix == ".html", w._path)
    check("…and the .md is untouched", p.read_text() == "Words.\n")
os.chmod(locked, 0o755)

# ------------------------------------------------------------------ export to Markdown says what the copy leaves out
p = fresh("Export me.md", "Words to export.\n")
w.open(str(p))
comment(w)
said.clear()
out = w.export("md")
check("export to Markdown still writes the copy", out and Path(out).is_file(), out)
check("…and says it leaves out the comments", any("comments" in s and "leaves out" in s for s in said), said)
said.clear()
w.open(str(md))
out = w.export("md")
check("an export with nothing left out says nothing", out and not said, said)

print(f"{ok} passed, {fail} failed")
shutil.rmtree(home, ignore_errors=True)
sys.exit(1 if fail else 0)
