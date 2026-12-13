#!/usr/bin/env python3
"""Version control the way game studios use it: big art files and locks, beside the Git Forge already speaks.

Git LFS (git-lfs, in the image)
    Large files (art, sound, levels) kept on the LFS server, a small pointer in Git. What's tracked is read from
    .gitattributes; `git lfs ls-files` says which are here and which are still pointers (not downloaded). Setting it
    up tracks a sensible list for the project (Unreal's .uasset/.umap, Godot's binary scenes, pictures, sound, models,
    Easel and Flipbook files), the ones that can't be merged as "lockable": Git LFS then keeps them read-only until
    you lock them, and a lock tells everyone else who's changing it. Locks live on the server (`git lfs locks`).

Perforce (Helix Core)
    Many Unreal studios keep their projects in Perforce. Huginn doesn't include Perforce's own command, p4 (it comes
    from perforce.com); when it's there, a folder inside a Perforce workspace is recognised (`p4 info`) and its files
    work as Perforce expects: read-only until checked out, checked out when you start changing them, a file someone
    has open exclusively said so, changelists submitted with a description, synced, reverted, reconciled. Spoken to
    with `p4 -ztag -Mj` (one JSON object per line).

Both: whoever has a file (locked in LFS, opened in Perforce) is said in Forge's status bar and its Changes panel,
and as a small lock on the file in Files. Changing a file checks it out or locks it first, when that's allowed
("Claim files when you start changing them", on by default).
"""
import json
import logging
import os
import re
import selectors
import shutil
import subprocess
import time
from fnmatch import fnmatch
from pathlib import Path

# ------------------------------------------------------------------------------------------------ Git LFS
# What a game project usually keeps in LFS: (pattern, lockable). Lockable: binary files nobody can merge.
COMMON = [("*.psd", True), ("*.kra", True), ("*.blend", True), ("*.easel", True), ("*.hanim", True), ("*.tempo", True),
          ("*.fbx", False), ("*.glb", False), ("*.png", False), ("*.jpg", False), ("*.jpeg", False), ("*.tga", False), ("*.exr", False),
          ("*.hdr", False), ("*.wav", False), ("*.ogg", False), ("*.mp3", False), ("*.flac", False), ("*.mp4", False), ("*.webm", False),
          ("*.ttf", False), ("*.otf", False)]
SUGGEST = {"unreal": [("*.uasset", True), ("*.umap", True)] + COMMON,
           "godot": [("*.scn", True), ("*.res", True)] + COMMON,
           "": COMMON}
PATTERN = re.compile(r"^[\w*?.\[\]/-][\w*?.\[\]/ -]{0,120}$")          # a .gitattributes pattern Forge will write


def project_kind(root: Path) -> str:
    """"unreal" for a folder with a .uproject, "godot" for one with project.godot, "" otherwise."""
    try:
        if (root / "project.godot").is_file():
            return "godot"
        if any(p.suffix == ".uproject" for p in root.iterdir() if p.is_file()):
            return "unreal"
    except OSError:
        pass
    return ""


def _git(root: Path, *args, timeout: int = 30) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                          env=dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0"))


def lfs_installed() -> bool:
    return bool(shutil.which("git-lfs"))


def top_of(root: Path):
    """The top of the Git repository root is in, or None: found on disk, by its .git (asking git means starting a
    program, which a window asking often can feel)."""
    try:
        here = Path(root).resolve()
    except OSError:
        return None
    for d in (here, *here.parents):
        if (d / ".git").exists():
            return d
    return None


def parse_gitattributes(text: str) -> list:
    """The LFS patterns in a .gitattributes: [{"pattern", "lockable"}] in the file's order."""
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        attrs = set(parts[1:])
        if "filter=lfs" in attrs:
            rows.append({"pattern": parts[0], "lockable": "lockable" in attrs})
    return rows


def parse_ls_files(out: str) -> list:
    """`git lfs ls-files` -> [{"path", "here"}]: "*" after the object id when the file is here, "-" when only its
    pointer is (not downloaded)."""
    rows = []
    for line in out.splitlines():
        m = re.match(r"^([0-9a-f]{10,64}) ([*-]) (.+)$", line)
        if m:
            rows.append({"path": m.group(3), "here": m.group(2) == "*"})
    return rows


def lfs_info(root: Path, count: bool = True) -> dict:
    """What Git LFS is doing in the repository root is in: {installed, top, patterns, files, missing (paths of
    pointers not downloaded, from the top), kind (the project's), hooked (Git LFS set up for this repository)}."""
    info = {"installed": lfs_installed(), "top": "", "patterns": [], "files": 0, "missing": [], "kind": project_kind(root), "hooked": False}
    top = top_of(root)
    if top is None:
        return info
    info["top"] = str(top)
    try:
        info["patterns"] = parse_gitattributes((top / ".gitattributes").read_text(encoding="utf-8", errors="replace"))
    except OSError:
        pass
    if not info["installed"]:
        return info
    try:
        hook = top / ".git" / "hooks" / "pre-push"
        info["hooked"] = hook.is_file() and "git lfs" in hook.read_text(encoding="utf-8", errors="replace")
        if info["patterns"] and count:                        # (only then is git asked anything)
            rows = parse_ls_files(_git(top, "lfs", "ls-files", timeout=30).stdout)
            info["files"] = len(rows)
            info["missing"] = [r["path"] for r in rows if not r["here"]]
    except (OSError, subprocess.SubprocessError):
        pass
    return info


def suggestions(root: Path, have: list = ()) -> list:
    """The patterns to offer for this project, ticked unless already tracked: [{"pattern", "lockable", "on", "here"}]
    (here: how many files in the project match it, so the list can show what it would take in)."""
    kind = project_kind(root)
    tracked = {p["pattern"] for p in have}
    counts = {}
    try:
        for n, p in enumerate(root.rglob("*")):
            if n > 50000:
                break
            if p.is_file() and ".git" not in p.parts:
                for pat, _ in SUGGEST[kind]:
                    if fnmatch(p.name.lower(), pat):
                        counts[pat] = counts.get(pat, 0) + 1
    except OSError:
        pass
    return [{"pattern": pat, "lockable": lock, "on": pat not in tracked and (counts.get(pat, 0) > 0 or pat in ("*.uasset", "*.umap", "*.scn", "*.res")),
             "here": counts.get(pat, 0), "tracked": pat in tracked} for pat, lock in SUGGEST[kind]]


def lfs_setup(root: Path, patterns: list) -> str:
    """Set Git LFS up for this repository and track [{"pattern", "lockable"}]. "" when done, else why not."""
    if not lfs_installed():
        return "Git LFS isn't installed (the git-lfs package)."
    top = top_of(root)
    if top is None:
        return "This folder isn't a Git repository."
    bad = [p["pattern"] for p in patterns if not PATTERN.match(str(p.get("pattern", "")))]
    if bad:
        return f"“{bad[0]}” isn't a pattern Forge will write."
    try:
        out = _git(top, "lfs", "install", "--local")
        if out.returncode != 0:
            return (out.stderr or out.stdout).strip().splitlines()[-1][:300] if (out.stderr or out.stdout).strip() else "Git LFS couldn't be set up."
        for lockable in (True, False):
            pats = [p["pattern"] for p in patterns if bool(p.get("lockable")) == lockable]
            if pats:
                out = _git(top, "lfs", "track", *(["--lockable"] if lockable else []), "--", *pats)
                if out.returncode != 0:
                    return (out.stderr or out.stdout).strip()[:300] or "Git LFS couldn't track those."
        _git(top, "add", "--", ".gitattributes", timeout=10)
    except (OSError, subprocess.SubprocessError) as e:
        return str(e)
    return ""


def lfs_download(root: Path, paths: list = ()) -> str:
    """Download what's still a pointer: these paths (from the repository's top), or all of it."""
    top = top_of(root)
    if top is None:
        return "This folder isn't a Git repository."
    args = ["lfs", "pull"] + (["--include", ",".join(p.replace(",", "?") for p in paths)] if paths else [])
    try:
        out = _git(top, *args, timeout=3600)
    except (OSError, subprocess.SubprocessError) as e:
        return str(e)
    return "" if out.returncode == 0 else _said(out) or "Git LFS couldn't download them."


def _said(out) -> str:
    """The last thing git (or git-lfs) said, for a person: its JSON error's message when it gave one."""
    text = (out.stderr or out.stdout or "").strip()
    for line in reversed(text.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                got = json.loads(line)
                return str(got.get("message") or got.get("error") or line)[:300]
            except ValueError:
                pass
        if line:
            return line[:300]
    return ""


def lockable(root: Path, rel_paths: list) -> set:
    """Which of these (paths from the repository's top) are lockable."""
    top = top_of(root)
    if top is None or not rel_paths:
        return set()
    try:
        out = subprocess.run(["git", "-C", str(top), "check-attr", "-z", "lockable", "--stdin"], input="\0".join(rel_paths) + "\0",
                             capture_output=True, text=True, timeout=15, env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
    except (OSError, subprocess.SubprocessError):
        return set()
    parts = out.stdout.split("\0")
    return {parts[i] for i in range(0, len(parts) - 2, 3) if parts[i + 2] in ("set", "true")}


def lfs_locks(root: Path) -> tuple:
    """Every lock on the server: ({path from the top: {"who", "mine", "id", "since"}}, why when it couldn't ask)."""
    top = top_of(root)
    if top is None:
        return {}, ""
    try:
        out = _git(top, "lfs", "locks", "--verify", "--json", timeout=30)
        if out.returncode == 0:
            got = json.loads(out.stdout or "{}")
            rows = [(l, True) for l in got.get("ours") or []] + [(l, False) for l in got.get("theirs") or []]
        else:                                                   # a server that can't verify: everyone's, and our own from the cache
            out = _git(top, "lfs", "locks", "--json", timeout=30)
            if out.returncode != 0:
                return {}, _said(out) or "The LFS server didn't answer."
            mine = {l.get("path") for l in json.loads(_git(top, "lfs", "locks", "--local", "--json", timeout=10).stdout or "[]")}
            rows = [(l, l.get("path") in mine) for l in json.loads(out.stdout or "[]")]
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        return {}, str(e)[:300]
    return {l.get("path", ""): {"who": ((l.get("owner") or {}).get("name") or "someone"), "mine": mine, "id": str(l.get("id", "")),
                                "since": l.get("locked_at", "")} for l, mine in rows if l.get("path")}, ""


def lfs_lock(root: Path, rel: str) -> str:
    top = top_of(root)
    if top is None:
        return "This folder isn't a Git repository."
    try:
        out = _git(top, "lfs", "lock", "--json", "--", rel)
    except (OSError, subprocess.SubprocessError) as e:
        return str(e)
    if out.returncode == 0:
        return ""
    why = _said(out)
    m = re.search(r"already (?:created|locked)|Lock exists", why, re.I)
    return f"Someone already has {Path(rel).name} locked." if m else why or "It couldn't be locked."


def lfs_unlock(root: Path, rel: str, force: bool = False) -> str:
    top = top_of(root)
    if top is None:
        return "This folder isn't a Git repository."
    try:
        out = _git(top, "lfs", "unlock", "--json", *(["--force"] if force else []), "--", rel)
    except (OSError, subprocess.SubprocessError) as e:
        return str(e)
    if out.returncode == 0:
        return ""
    why = _said(out)
    if "uncommitted" in why.lower() or "modified" in why.lower():
        return f"{Path(rel).name} has changes that aren't committed: commit or throw them away first."
    return why or "It couldn't be unlocked."


# ------------------------------------------------------------------------------------------------ Perforce
def p4_installed() -> bool:
    return bool(shutil.which("p4"))


_P4_OUTPUT_LIMIT = 16 * 1024 * 1024
_P4_LINE_LIMIT = 256 * 1024
_P4_RECORD_LIMIT = 50_000
_P4_TOO_OLD = "Perforce's p4 command is too old to read its replies safely. Update to p4 2020.1 or newer."


def _p4_old_option(message: str) -> bool:
    return "-Mj" in message and "option" in message.lower()


def _p4_capture(cwd: Path, args: tuple, timeout: int, output) -> tuple:
    """Drain both pipes. Query output is capped, but ongoing operations can report indefinitely up to the deadline."""
    env = dict(os.environ, PWD=str(cwd))
    with subprocess.Popen(["p4", "-ztag", "-Mj", *args], cwd=str(cwd), stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env) as proc:
        try:
            deadline = time.monotonic() + timeout
            errors, total = bytearray(), 0
            with selectors.DefaultSelector() as streams:
                streams.register(proc.stdout, selectors.EVENT_READ)
                streams.register(proc.stderr, selectors.EVENT_READ)
                while streams.get_map():
                    ready = streams.select(max(0, deadline - time.monotonic()))
                    if time.monotonic() >= deadline:
                        raise subprocess.TimeoutExpired(proc.args, timeout)
                    for key, _ in ready:
                        chunk = os.read(key.fd, 65536)
                        if not chunk:
                            streams.unregister(key.fileobj)
                            continue
                        if not output.streaming:
                            total += len(chunk)
                            if total > _P4_OUTPUT_LIMIT:
                                raise ValueError("Perforce sent too much output.")
                        if key.fileobj is proc.stdout:
                            output.feed(chunk)
                        else:
                            errors.extend(chunk[:1024 - len(errors)])
            return proc.wait(timeout=max(0, deadline - time.monotonic())), errors
        finally:
            if proc.poll() is None:
                proc.kill()


def _p4_record(line: bytes) -> dict:
    row = json.loads(line.decode("utf-8", "replace"))
    if not isinstance(row, dict):
        raise ValueError("Perforce sent an invalid record.")
    for key, value in row.items():
        if key in ("severity", "generic", "level") and type(value) is int:
            value = row[key] = str(value)
        if not isinstance(value, str) or "\0" in key or "\0" in value:
            raise ValueError("Perforce sent an invalid record.")
        key.encode("utf-8")
        value.encode("utf-8")
    return row


class _P4Output:
    def __init__(self, take):
        self.streaming = take is not None
        self.take = take
        self.records, self.error = [], ""
        self.warning = ""
        self.pending, self.discarding, self.skipped = b"", False, 0

    def invalid(self, why):
        if not self.streaming:
            raise ValueError(why)
        self.skipped += 1

    def feed(self, data: bytes) -> None:
        lines = data.split(b"\n")
        if self.discarding:
            if len(lines) == 1:
                return
            lines = lines[1:]
            self.discarding = False
        else:
            lines[0] = self.pending + lines[0]
        self.pending = lines.pop()
        if len(self.pending) > _P4_LINE_LIMIT:
            self.invalid("Perforce sent an oversized record.")
            self.pending, self.discarding = b"", True
        for line in lines:
            if len(line) > _P4_LINE_LIMIT:
                self.invalid("Perforce sent an oversized record.")
                continue
            if not line.strip():
                continue
            try:
                row = _p4_record(line)
            except (ValueError, RecursionError):
                if _p4_old_option(line[:1024].decode("utf-8", "replace")):
                    self.error = _P4_TOO_OLD
                else:
                    self.invalid("Perforce sent an invalid record.")
                continue
            if row.get("severity") == "2" and self.streaming:
                self.warning = row.get("data", "").strip()[:300]
            elif row.get("severity") in ("2", "3", "4"):
                self.error = row.get("data", "").strip()[:300] or "Perforce said no."
            elif self.take is not None:
                self.take(row)
            else:
                if len(self.records) >= _P4_RECORD_LIMIT:
                    raise ValueError("Perforce sent too many records.")
                self.records.append(row)

    def finish(self) -> None:
        if self.pending:
            self.invalid("Perforce sent an incomplete record.")
        if self.skipped:
            logging.getLogger(__name__).warning("Perforce sent %d unreadable records while running a command.", self.skipped)


def p4(cwd: Path, *args, timeout: int = 60, take=None) -> tuple:
    """Run Perforce in cwd with tagged JSON text output: (records, why it failed or "")."""
    if not p4_installed():
        return [], "Perforce's p4 command isn't installed."
    output = _P4Output(take)
    try:
        status, stderr = _p4_capture(cwd, args, timeout, output)
        output.finish()
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        return [], str(e)[:300]
    error = output.error
    if status and not error:
        error = stderr.decode("utf-8", "replace").strip()[:300] or output.warning or "Perforce said no."
    if _p4_old_option(error):
        error = _P4_TOO_OLD
    return output.records, error


def p4_info(root: Path):
    """The Perforce workspace root is in, or None: {user, client, root, stream, server}."""
    if not p4_installed():
        return None
    recs, why = p4(root, "info", timeout=15)
    if why or not recs:
        return None
    r = recs[0]
    client, croot = r.get("clientName", ""), r.get("clientRoot", "")
    if not client or client == "*unknown*" or not croot:
        return None
    try:
        inside = str(root.resolve()).startswith(str(Path(croot).resolve()).rstrip("/") + "/") or root.resolve() == Path(croot).resolve()
    except (OSError, RuntimeError):
        inside = False
    if not inside:
        return None
    return {"user": r.get("userName", ""), "client": client, "root": croot, "stream": r.get("clientStream", ""), "server": r.get("serverAddress", "")}


def _who_has(rec: dict) -> tuple:
    """From an fstat record: (others who have it open ["bob@bob-ws"], who holds a lock on it "" if nobody)."""
    others = [rec[k] for k in sorted(rec) if re.fullmatch(r"otherOpen\d+", k)]
    lock = next((rec[k] for k in sorted(rec) if re.fullmatch(r"otherLock\d+", k)), "") or ("someone" if "otherLock" in rec and not others else "")
    return others, lock


def p4_files(root: Path) -> tuple:
    """The files opened in this workspace under root: ([{path (from root), abs, action, change, type, locked (ours),
    others, otherLock}], why)."""
    recs, why = p4(root, "fstat", "-Ro", str(root) + "/...")
    if why and "not opened" in why.lower() or why and "no such file" in why.lower():
        return [], ""
    rows = []
    for r in recs:
        path = r.get("clientFile", "")
        if not path:
            continue
        others, lock = _who_has(r)
        try:
            rel = os.path.relpath(path, root)
        except ValueError:
            rel = path
        rows.append({"path": rel, "abs": path, "action": r.get("action", ""), "change": r.get("change", "default"), "type": r.get("type", r.get("headType", "")),
                     "locked": "ourLock" in r, "others": others, "otherLock": lock})
    return sorted(rows, key=lambda x: x["path"].lower()), why


def p4_state(root: Path, path: str) -> dict:
    """One file: {tracked, opened (its action or ""), exclusive (+l), others, otherLock, locked}."""
    recs, why = p4(root, "fstat", path, timeout=20)
    r = recs[0] if recs else {}
    if why or not r.get("depotFile"):
        return {"tracked": False, "opened": "", "exclusive": False, "others": [], "otherLock": "", "locked": False}
    others, lock = _who_has(r)
    ftype = r.get("type") or r.get("headType", "")
    exclusive = "l" in (ftype.split("+", 1)[1] if "+" in ftype else "")        # binary+l, binary+Fl: one person at a time
    return {"tracked": r.get("headAction", "") not in ("", "delete", "move/delete") or bool(r.get("action")), "opened": r.get("action", ""),
            "exclusive": exclusive, "others": others, "otherLock": lock or (others[0] if others and exclusive else ""), "locked": "ourLock" in r}


def p4_escape(path: str) -> str:
    """A path in Perforce's own spelling (% first, so it isn't escaped twice)."""
    return path.replace("%", "%25").replace("@", "%40").replace("#", "%23").replace("*", "%2A")


def p4_do(root: Path, verb: str, paths: list) -> str:
    """edit / add / delete / revert / lock / unlock some files: "" or why not."""
    if verb not in ("edit", "add", "delete", "revert", "lock", "unlock") or not paths:
        return "Nothing to do."
    # a file's name as Perforce reads it: @ # * % are its own syntax (a revision, a changelist, wildcards), so they're
    # written as %40 %23 %2A %25 (notes@2x.png was read as "notes" at changelist "2x.png"); add takes them as they are
    # with -f, as Perforce asks
    if verb == "add":
        recs, why = p4(root, "add", "-f", *paths) if any(c in "".join(map(str, paths)) for c in "@#*%") else p4(root, verb, *paths)
    else:
        recs, why = p4(root, verb, *[p4_escape(str(x)) for x in paths])
    if why:
        if "exclusive" in why and "already opened" in why:
            st = p4_state(root, paths[0])
            who = st["otherLock"] or (st["others"][0] if st["others"] else "someone")
            return f"{who.split('@')[0]} has {Path(paths[0]).name} checked out, and only one person can (an exclusive file)."
        return why
    return ""


def p4_sync(root: Path) -> tuple:
    """Get the latest of everything under root: (how many files came, why not)."""
    count = 0

    def take(row):
        nonlocal count
        count += bool(row.get("depotFile"))

    _, why = p4(root, "sync", str(root) + "/...", timeout=3600, take=take)
    if why and "up-to-date" in why:
        return 0, ""
    return count, why


def p4_submit(root: Path, description: str, change: str = "default") -> tuple:
    """Submit a changelist (the default one, or a number): (the submitted change's number, why not)."""
    if not description.strip():
        return "", "Write a few words about what changed."
    done = ""

    def take(row):
        nonlocal done
        done = done or row.get("submittedChange", "")

    if change == "default":
        _, why = p4(root, "submit", "-d", description.strip(), timeout=3600, take=take)
    else:
        if not str(change).isdigit():
            return "", "That isn't a changelist."
        _, why = p4(root, "submit", "-c", str(change), timeout=3600, take=take)
    if why:
        return "", why
    return done, ""


def p4_changes(root: Path, info: dict) -> list:
    """The workspace's pending changelists besides the default one: [{change, description}]."""
    recs, why = p4(root, "changes", "-s", "pending", "-c", info["client"])
    return [] if why else [{"change": r.get("change", ""), "description": (r.get("desc") or "").strip()} for r in recs if r.get("change")]


def p4_reconcile(root: Path, apply: bool = False) -> tuple:
    """What changed in the workspace without Perforce being told (edited without checking out, added, deleted):
    ([{path, action}], why). apply: open them all for what they need."""
    rows, kept = [], 0

    def take(r):
        nonlocal kept
        path = r.get("clientFile", "")
        action = r.get("action", "")
        size = len(path) + len(action)
        if path and kept + size <= _P4_OUTPUT_LIMIT and len(rows) < _P4_RECORD_LIMIT:
            kept += size
            rows.append({"path": os.path.relpath(path, root) if path.startswith("/") else path, "action": action})

    recs, why = p4(root, "reconcile", *([] if apply else ["-n"]), str(root) + "/...", timeout=600, take=take if apply else None)
    if why and ("no file(s) to reconcile" in why.lower() or "no such file" in why.lower()):
        return [], ""
    if not apply:
        if why:
            return [], why
        for r in recs:
            take(r)
    return rows, why


def p4_diff(root: Path, path: str) -> str:
    """The unified diff of an opened file against the depot (p4 diff -du), as text."""
    if not p4_installed():
        return ""
    try:
        got = subprocess.run(["p4", "diff", "-du", path], cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    except (OSError, subprocess.SubprocessError):
        return ""
    return got.stdout


# ------------------------------------------------------------------------------------------------ for Files
def folder_marks(folder: Path) -> dict:
    """Locks and check-outs for one folder's files, for Files: {name: {"kind": "lock"|"p4", "mine": bool, "who": str,
    "text": what to say}}. Empty when the folder isn't in an LFS repository with locks or a Perforce workspace."""
    marks = {}
    info = p4_info(folder) if p4_installed() else None
    if info:
        recs, _ = p4(folder, "fstat", str(folder) + "/*", timeout=20)
        for r in recs:
            name = Path(r.get("clientFile", "")).name
            if not name:
                continue
            others, lock = _who_has(r)
            if r.get("action"):
                marks[name] = {"kind": "p4", "mine": True, "who": info["user"], "text": "Checked out by you" + (" · locked" if "ourLock" in r else "")}
            elif lock or others:
                who = (lock or others[0]).split("@")[0]
                marks[name] = {"kind": "p4", "mine": False, "who": who, "text": f"Checked out by {who}" + (" · locked" if lock else "")}
        return marks
    top = top_of(folder)
    if top is None or not lfs_installed():
        return marks
    try:
        if not any(p["lockable"] for p in parse_gitattributes((top / ".gitattributes").read_text(encoding="utf-8", errors="replace"))):
            return marks
    except OSError:
        return marks
    locks, _ = lfs_locks(top)
    rel_folder = os.path.relpath(folder, top)
    for path, l in locks.items():
        if os.path.dirname(path) == ("" if rel_folder == "." else rel_folder):
            marks[os.path.basename(path)] = {"kind": "lock", "mine": l["mine"], "who": l["who"], "text": "Locked by you" if l["mine"] else f"Locked by {l['who']}"}
    return marks


def claim(path: str) -> str:
    """Files' “Check Out” / “Lock”: whichever this file's place uses. "" when done."""
    p = Path(path)
    folder = p.parent
    if p4_installed() and p4_info(folder):
        st = p4_state(folder, str(p))
        return "" if st["opened"] else p4_do(folder, "edit", [str(p)])
    top = top_of(folder)
    if top is None:
        return "This file isn't in Perforce or a Git LFS repository."
    return lfs_lock(top, os.path.relpath(p, top))


def release(path: str) -> str:
    """Files' “Revert” / “Unlock”: a Perforce file checked out without changes is reverted (with changes it's left:
    Forge submits or reverts those); an LFS lock is let go."""
    p = Path(path)
    folder = p.parent
    if p4_installed() and p4_info(folder):
        recs, why = p4(folder, "revert", "-a", str(p))
        if why and "not opened" not in why:
            return why
        st = p4_state(folder, str(p))
        return "" if not st["opened"] else f"{p.name} has changes: submit or revert them in Forge."
    top = top_of(folder)
    if top is None:
        return "This file isn't in Perforce or a Git LFS repository."
    return lfs_unlock(top, os.path.relpath(p, top))
