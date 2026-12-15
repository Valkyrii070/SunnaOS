"""Huginn AI across a project, for Code: a question about the project is answered after the model has looked at the
files it needs, and the changes it proposes, to as many files as it takes, are shown one file at a time and put in only
when you say so (as unsaved changes, each file one step of its Undo).

How the model looks around is plain text, so any model behind Huginn AI can do it (on this computer, or a service):
it replies with READ, FIND or LIST lines, Code answers with what they find, and after a few rounds it answers. Its
changes come as SEARCH/REPLACE blocks, placed in the file as it is when you apply them (so what you typed meanwhile
stays). It never sees what looks like a secret (.env files, keys), nor anything outside the project, and it can't
change anything outside it either. What was sent, and where, is said under each answer."""
import difflib
import re
from pathlib import Path


LOOKS = 6                                         # rounds of looking before it must answer
READ_LINES = 400                                  # lines a READ gives at most (it can ask for more)
FIND_HITS = 60
SECRET = re.compile(r"(^|/)(\.env(\.[\w.-]+)?|[^/]*\.(pem|key|p12|pfx|keystore|jks|kdbx|gpg)|id_(rsa|dsa|ecdsa|ed25519)(\.pub)?|\.netrc|\.npmrc|"
                    r"\.pypirc|\.git-credentials|credentials(\.json)?|secrets?(\.[\w-]+)?\.(json|ya?ml|toml|env))$", re.I)
PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)")
SECRET_VALUE = re.compile(
    r"""(?ix)(?P<label>\b[\w.-]*(?:api[-_]?key|access[-_]?key|private[-_]?key|client[-_]?secret|password|passwd|token|secret)"""
    r"""[\w.-]*["']?\s*[:=]\s*(?:\r?\n[ \t]*)?)"""
    r"""(?:\[redacted\]|""" + r'"""[\s\S]*?(?:"""|\Z)' + r"""|'''[\s\S]*?(?:'''|\Z)|"(?:\\.|[^"\r\n])*"?|'(?:\\.|[^'\r\n])*'?|[^\s,;\]}]+)"""
)
TOKEN = re.compile(
    r"(?i)\b(?:bearer\s+[\w.+/=-]+|sk-[\w-]{12,}|gh[pousr]_[\w]{12,}|github_pat_[\w]{12,}|"
    r"xox[baprs]-[\w-]{12,}|(?:AKIA|ASIA)[A-Z0-9]{16}|AIza[\w-]{25,}|eyJ[\w-]+\.[\w-]+\.[\w-]+)\b"
)
AUTH_VALUE = re.compile(r"""(?i)(authorization["']?\s*[:=]\s*["']?)(?:bearer|basic)\s+[\w.+/=-]+""")
URL_PASSWORD = re.compile(r"(?<=://)[^/\s:@]+:[^/\s@]+(?=@)")
REDACTION_MARKERS = ("[redacted]", "[selection omitted because the file contains a possible secret]",
                     "[file omitted because it may contain passwords or keys]")
REDACTION_EDIT_ERROR = "Forge left the file unchanged because the AI edit adds a secret-redaction placeholder."


def redact(text: str) -> str:
    def hide(match):
        return "[redacted]" + "\n" * match[0].count("\n")

    text = PRIVATE_KEY.sub(hide, text)
    text = AUTH_VALUE.sub(r"\1[redacted]", text)
    text = SECRET_VALUE.sub(lambda m: m["label"] + "[redacted]" + "\n" * (m[0].count("\n") - m["label"].count("\n")), text)
    return URL_PASSWORD.sub("[redacted]", TOKEN.sub("[redacted]", text))


def cloud_messages(messages: list, *, preview=True) -> tuple:
    safe = [{**m, "content": redact(m["content"])} for m in messages]
    return safe, "\n\n".join(f"{m['role'].title()}\n{m['content']}" for m in safe) if preview else ""


def secret(*names) -> bool:
    """One of these names (as the model gave it, cleaned up as _resolve cleans it, or the real file it reaches through
    a link) looks like a file of passwords or keys."""
    for n in names:
        if n is None:
            continue
        text = str(n).strip().replace("\\", "/")
        if SECRET.search(text) or SECRET.search(text.rstrip("/ .")):
            return True
        try:
            if SECRET.search(str(Path(text).resolve())) if text.startswith("/") else False:
                return True
        except (OSError, RuntimeError):
            return True
    return False


SKIP_PARTS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".mypy_cache", ".ruff_cache", ".pytest_cache"}

PROTOCOL = """You're helping with a software project in Code, Sunna OS's code editor. You're given the project's files
by name, and the file open in the editor. You can look at the project before you answer: reply with nothing but one
or more of these lines, and you'll be given what they find.
READ path              a file (paths as listed, relative to the project)
READ path 120-260      some of its lines
FIND text              where the text appears in the project's files (not case-sensitive)
LIST folder            what's in a folder
You have a few rounds of looking; look at a file before you change it.

Then answer the person: plainly and briefly, in their language. If files should change, put each change after your
answer, like this (no code fences round it):

path/to/file.py
<<<<<<< SEARCH
the lines as they are now, exactly, and enough of them to be found only once
=======
the lines to put there instead
>>>>>>> REPLACE

Use as many blocks as it takes, one change each. A block with nothing between SEARCH and the ======= line makes a new
file of what follows it. You can't delete or rename files: say which, and the person will. Change only what's needed
for what was asked."""

COMMAND = re.compile(r"^(READ|FIND|LIST)(?:[ \t]+(.*?))?[ \t]*$", re.I)


LOOSE = re.compile(r"^(READ|FIND|LIST)[ \t]+(\S.*?)[ \t]*$")


def commands_in(reply: str) -> list:
    """[(verb, argument)] when a reply is looking rather than answering: only READ/FIND/LIST lines; or, with no
    changes in it, some such lines in capitals among a few words ("Let me look.\nREAD app/main.py", as models do)."""
    out, only = [], True
    for line in reply.strip().strip("`").split("\n"):
        line = line.strip()
        if not line or line.startswith("```"):
            continue
        m = COMMAND.match(line)
        if not m:
            only = False
            break
        out.append((m.group(1).upper(), (m.group(2) or "").strip().strip("`\"'")))
    if only:
        return out
    if "<<<<<<< SEARCH" in reply:
        return []
    out = []
    for line in reply.split("\n"):
        m = LOOSE.match(line.strip().strip("`"))
        if m and (m.group(1) != "READ" or re.search(r"[./]", m.group(2))):
            out.append((m.group(1), m.group(2).strip().strip("`\"'")))
    return out


def _clean_path(line: str) -> str:
    p = line.strip().strip("*`'\"").strip()
    p = re.sub(r"^(#+\s*|(?:file|path|in)\s*:\s*)", "", p, flags=re.I).strip().strip("*`'\"").rstrip(":").strip()
    return p


def parse_answer(text: str) -> tuple:
    """(what's said to the person, [(path, search, replace)]) from an answer with SEARCH/REPLACE blocks."""
    lines = text.split("\n")
    edits, said_until, i = [], None, 0
    while i < len(lines):
        if lines[i].strip().startswith("<<<<<<< SEARCH"):
            j = i - 1
            while j >= 0 and (not lines[j].strip() or lines[j].strip().startswith("```")):
                j -= 1
            path = _clean_path(lines[j]) if j >= 0 else ""
            if said_until is None:
                said_until = max(0, j)
            mid = next((k for k in range(i + 1, len(lines)) if lines[k].strip() == "======="), None)
            end = next((k for k in range((mid or i) + 1, len(lines)) if lines[k].strip().startswith(">>>>>>> REPLACE")), None) if mid else None
            if mid is None or end is None:                    # (cut short: the rest is left as it was said)
                break
            edits.append((path, "\n".join(lines[i + 1:mid]), "\n".join(lines[mid + 1:end])))
            i = end + 1
            continue
        i += 1
    said = "\n".join(lines[:said_until] if said_until is not None else lines)
    said = re.sub(r"\n```\w*\s*$", "", said.rstrip()).rstrip()
    return said, edits


def _indent(s: str) -> str:
    return s[:len(s) - len(s.lstrip())]


def place(text: str, search: str, replace: str):
    """The text with `search` replaced by `replace`: exactly where it can be, else line by line with the spaces at
    the ends of lines (then the indentation too) not counting, the new lines indented as the found ones were. None if
    it isn't there."""
    if not search.strip():
        return None
    k = text.find(search)
    if k >= 0:
        return text[:k] + replace + text[k + len(search):]
    tl, sl, rl = text.split("\n"), search.split("\n"), replace.split("\n")
    while sl and not sl[-1].strip():                          # (a blank line more or less at the end)
        sl, rl = sl[:-1], (rl[:-1] if rl and not rl[-1].strip() else rl)
    while sl and not sl[0].strip():
        sl, rl = sl[1:], (rl[1:] if rl and not rl[0].strip() else rl)
    if not sl:
        return None
    for same in (str.rstrip, str.strip):
        want = [same(x) for x in sl]
        for at in range(len(tl) - len(sl) + 1):
            if same(tl[at]) == want[0] and all(same(tl[at + n]) == want[n] for n in range(1, len(sl))):
                new = rl
                if same is str.strip:                         # re-indent: the found lines' indentation, not the model's
                    have, said = _indent(tl[at]), _indent(sl[0])
                    new = [(have + x[len(said):] if x.startswith(said) else have + x.lstrip() if x.strip() else x) for x in rl]
                return "\n".join(tl[:at] + new + tl[at + len(sl):])
    return None


def counts(old: str, new: str) -> tuple:
    added = removed = 0
    for tag, a1, a2, b1, b2 in difflib.SequenceMatcher(None, old.split("\n"), new.split("\n"), autojunk=False).get_opcodes():
        if tag != "equal":
            removed += a2 - a1
            added += b2 - b1
    return added, removed


# ============================================================================================ demo (screenshots, no AI)
DEMO_REPLIES = [
    "READ aurora/forecast.py\nREAD tests/test_forecast.py",
    "The dark hours stop at midnight, so a clear sky at 1 in the morning scores 0. I've made the small hours count as "
    "dark too, and added a test for it.\n\n"
    "aurora/forecast.py\n<<<<<<< SEARCH\nDARK_HOURS = range(20, 24)\n=======\nDARK_HOURS = set(range(20, 24)) | set(range(0, 4))  # evening and the small hours\n>>>>>>> REPLACE\n\n"
    "tests/test_forecast.py\n<<<<<<< SEARCH\ndef test_cloudy():\n    assert score(Sky(kp=5, clouds=100, hour=22)) == 0\n=======\n"
    "def test_cloudy():\n    assert score(Sky(kp=5, clouds=100, hour=22)) == 0\n\n\ndef test_small_hours():\n"
    "    assert score(Sky(kp=6, clouds=0, hour=1)) == 100\n>>>>>>> REPLACE\n",
]


def __getattr__(name):
    # Older window callers still import this name from the toolkit-free helpers.
    if name == "ProjectAI":
        from forge_qml.project_ai_qt import ProjectAI
        return ProjectAI
    raise AttributeError(name)
