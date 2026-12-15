"""Forge: project file search and replacement."""
import bisect
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
import huginn_code_more as more
import huginn_store
import huginn_vscode as vsc

from .background import background
from .languages import HEAVY, LIST_LIMIT
from .file_content import FileContent
from forge_core.git_data import git


def list_files(root: Path) -> list:
    """Every file in the project, relative paths: Git's own list (which honours .gitignore) when it's a repository."""
    if (root / ".git").exists() and shutil.which("git"):
        try:
            out = git(root, "ls-files", "-co", "--exclude-standard", "-z", timeout=20)
            if out.returncode == 0:                         # a file in conflict is listed once for each side: once is enough
                return list(dict.fromkeys(p for p in out.stdout.split("\0") if p))[:LIST_LIMIT]
        except (OSError, subprocess.SubprocessError):
            pass
    found = []
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in HEAVY)
        rel = os.path.relpath(dirpath, root)
        for f in sorted(files):
            found.append(f if rel == "." else f"{rel}/{f}")
            if len(found) >= LIST_LIMIT:
                return found
    return found


def list_files_async(loop, root, callback):
    background(loop, lambda: list_files(root), callback)


def search_files_async(loop, root, query, case, regex, word, callback, **options):
    background(loop, lambda: search_files(root, query, case, regex, word, **options), callback)


def _braces(p: str) -> list:
    """*.{gd,tscn} as *.gd and *.tscn (one level of braces, as people write them)."""
    m = re.search(r"\{([^{}]*)\}", p)
    if not m:
        return [p]
    return [x for alt in m.group(1).split(",") for x in _braces(p[:m.start()] + alt + p[m.end():])]


def scope_globs(text: str) -> list:
    """Search's "files to include" or "to exclude", as VS Code reads them: comma-separated patterns; a bare name
    (levels, *.gd) matches anywhere, ./levels only at the top; a name without a dot or a wildcard is a folder (all of
    it); {a,b} for either."""
    parts, depth, cur = [], 0, ""
    for ch in text or "":                                  # (commas inside braces don't separate)
        depth += ch == "{"
        depth -= ch == "}"
        if ch == "," and depth <= 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    out = []
    for raw in parts:
        for p in _braces(raw.strip().replace("\\", "/")):
            p = p.strip()
            if not p:
                continue
            rooted = p.startswith(("./", "/"))
            p = p[2:] if p.startswith("./") else p.lstrip("/")
            if not p:
                continue
            if p.endswith("/"):
                p += "**"
            elif not any(c in p for c in "*?[") and "." not in p.rsplit("/", 1)[-1]:
                p += "/**"
            if not rooted and not p.startswith("**/"):
                p = "**/" + p
            out.append(p)
    return out[:40]


def in_scope(rel: str, include: list, exclude: list) -> bool:
    return (not include or vsc.is_excluded(rel, include)) and not (exclude and vsc.is_excluded(rel, exclude))


def search_text(text: str, rel: str, pattern, word: bool, cap: int = 2000) -> list:
    """The matches of a compiled pattern in one file's text, as search results."""
    hits = []
    for n, line in enumerate(text.split("\n")):
        for m in pattern.finditer(line):
            if m.end() == m.start():
                continue
            if word and ((m.start() > 0 and (line[m.start() - 1].isalnum() or line[m.start() - 1] == "_")) or (m.end() < len(line) and (line[m.end()].isalnum() or line[m.end()] == "_"))):
                continue
            hits.append({"path": rel, "line": n, "col": m.start(), "length": m.end() - m.start(), "text": line[:400]})
            if len(hits) >= cap:
                return hits
    return hits


def same_case(found: str, new: str) -> str:
    """Preserve Case: the replacement written as the match was (ENEMY → BOSS, Enemy → Boss, enemy → boss)."""
    letters = [c for c in found if c.isalpha()]
    if not letters or not new:
        return new
    if all(c.isupper() for c in letters) and len(letters) > 1:
        return new.upper()
    if all(c.islower() for c in letters):
        return new.lower()
    if letters[0].isupper() and all(c.islower() for c in letters[1:]):
        return new[:1].upper() + new[1:]
    return new


def search_files(root: Path, query: str, case: bool, regex: bool, word: bool, cap: int = 2000, include: list = (), exclude: list = ()) -> list:
    """Every line in the project matching `query`: [{path, line, col, length, text}]. Uses ripgrep when it's there.
    `include` and `exclude`: glob patterns (scope_globs) the files must and mustn't match."""
    if not query:
        return []
    hits = []
    if shutil.which("rg"):
        args = ["rg", "--json", "--max-columns", "400", "--max-columns-preview", "--max-filesize", "4M"]
        args += ["-s" if case else "-i"]
        if not regex:
            args.append("-F")
        if word:
            args.append("-w")
        for g in include:
            args += ["-g", g]
        for g in exclude:
            args += ["-g", "!" + g]
        args += ["-g", "!.git", "--", query, "."]
        proc = None
        try:
            proc = subprocess.Popen(args, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace")
            for raw in proc.stdout:
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                if msg.get("type") != "match":
                    continue
                data = msg["data"]
                text = data["lines"].get("text", "").rstrip("\n")
                rel = data["path"]["text"].removeprefix("./")
                if (include or exclude) and not in_scope(rel, list(include), list(exclude)):
                    continue                                  # (ripgrep's globs and VS Code's differ at the edges: VS Code's decide)
                for sub in data.get("submatches", [])[:20]:
                    col = len(data["lines"].get("text", "").encode("utf-8")[:sub["start"]].decode("utf-8", "ignore"))
                    length = len(sub["match"].get("text", ""))
                    hits.append({"path": rel, "line": data["line_number"] - 1, "col": col, "length": length, "text": text})
                if len(hits) >= cap:
                    break
            return hits[:cap]
        except (OSError, subprocess.SubprocessError, KeyError, TypeError):
            hits = []
        finally:                                              # (rg never left running, whatever happened)
            if proc is not None:
                if proc.poll() is None:
                    proc.kill()
                try:
                    proc.wait(timeout=5)
                except subprocess.SubprocessError:
                    pass
                if proc.stdout:
                    proc.stdout.close()
    flags = 0 if case else re.I
    try:
        pattern = re.compile(query if regex else re.escape(query), flags)
    except re.error:
        return []
    for rel in list_files(root):
        if (include or exclude) and not in_scope(rel, list(include), list(exclude)):
            continue
        p = root / rel
        try:
            if p.stat().st_size > 4 * 1024 * 1024:
                continue
            data = p.read_bytes()
        except OSError:
            continue
        if b"\0" in data[:8192]:
            continue
        hits += search_text(data.decode("utf-8", "replace"), rel, pattern, word, cap - len(hits))
        if len(hits) >= cap:
            return hits[:cap]
    return hits


# -------------------------------------------------------------------------------- replacing in a file that isn't open
CHANGED_SINCE = "It changed on disk after it was searched. Search again to see it as it is now."


class LeftAlone(Exception):
    """Why a file was deliberately not touched, in words for the person."""


def file_stamp(st: os.stat_result) -> tuple:
    return st.st_mtime_ns, st.st_ctime_ns, st.st_size


def replace_in_file(path: str, stamp: tuple, edits_of, write: bool) -> int:
    """Make `edits_of(text)` ([[start, end, text]]) in a file, whole or not at all, and return how many. Every byte outside
    the edits stays as it was: the encoding, the byte-order mark and each line's own ending. Raises LeftAlone when it
    shouldn't be touched (it isn't as `stamp` says any more, say) and OSError when it couldn't be saved. `write` False: only
    look, with the same checks. `path` has no links in it (Path.resolve), so one put there since shows as a change."""
    def same() -> None:
        try:
            now = os.lstat(path)
        except FileNotFoundError as err:
            raise LeftAlone("It isn't there any more.") from err
        if file_stamp(now) != stamp:
            raise LeftAlone(CHANGED_SINCE)
    same()
    if os.lstat(path).st_nlink > 1:
        raise LeftAlone("It's a hard link: the same file under another name too. Open it to change it.")
    d = FileContent(path)
    d.load()
    if d.binary or d.read_only:
        raise LeftAlone(d.why)
    data = Path(path).read_bytes()
    mark = d.wide or (b"\xef\xbb\xbf" if d.bom else b"")
    try:
        raw = data[len(mark):].decode(d.encoding)
    except UnicodeDecodeError as err:                         # (not what was read a moment ago)
        raise LeftAlone(CHANGED_SINCE) from err
    same()
    edits = edits_of(d.text)
    if not edits:
        raise LeftAlone("There's nothing to replace in it.")
    ends = [m.start() - k for k, m in enumerate(re.finditer("\r\n", raw))]     # where d.text has one letter for the file's two
    out, at = [], 0
    for a, b, t in edits:
        out += [raw[at:a + bisect.bisect_left(ends, a)], t.replace("\n", "\r\n") if d.crlf else t]
        at = b + bisect.bisect_left(ends, b)
    try:
        data = mark + "".join(out + [raw[at:]]).encode(d.encoding)
    except UnicodeEncodeError as err:
        raise LeftAlone(f"The new text has letters this file's encoding ({d.encoding}) can't hold.") from err
    if write:
        if not more.history_kept(path, d.text):
            raise LeftAlone("What it holds now couldn't be kept in its earlier versions first (it's over 2 MB, or there's no room).")
        same()
        huginn_store.write_bytes(path, data, mode=None, preserve_mode=True)
    return len(edits)
