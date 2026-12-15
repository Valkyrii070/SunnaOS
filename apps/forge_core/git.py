"""Forge: Git status, staging and commits."""
import os
import shutil
import subprocess
import threading
from pathlib import Path
import huginn_code_more as more

from .languages import TEXT_LIMIT
from forge_core.git_data import diff_rows, git, parse_hunks, parse_status


class GitMixin:
    @staticmethod
    def _git_status(root: Path):
        """Git's status of a folder (only the asking: safe on a worker thread): ("no", None, None) when it isn't a
        repository, ("ok", branch, changes) when it is, or None when git couldn't be asked."""
        try:
            out = git(root, "status", "--porcelain=v1", "-b", "-z", "--untracked-files=all", timeout=15)
            if out.returncode != 0:
                return ("no", None, None)
            branch, changes = parse_status(out.stdout)
            top = git(root, "rev-parse", "--show-toplevel", timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError, ValueError):
            return None
        prefix = os.path.relpath(root, top) if top else "."
        if prefix != ".":                                     # the project is a folder inside a bigger repository
            changes = [dict(c, path=c["path"][len(prefix) + 1:]) for c in changes if c["path"].startswith(prefix + "/")]
        return ("ok", branch, changes)

    def _git_far(self) -> None:
        """refreshGit's asking on a worker thread (after something changed on disk): the window never waits for Git."""
        if self._demo or not self._root or not shutil.which("git") or getattr(self, "_git_asking", False):
            return
        self._git_asking, root = True, self._root

        def work():
            got = self._git_status(root)

            def back():
                self._git_asking = False
                if self._root == root and got is not None:
                    self.refreshGit(got)
            self.loop.post(back)
        threading.Thread(target=work, daemon=True).start()

    def refreshGit(self, got=None) -> None:
        if self._demo:
            return
        if not self._root or not shutil.which("git"):
            self._git, self._branch, self._changes, self._repos = False, "", [], []
            return
        got = got or self._git_status(self._root)
        if got is None:
            return
        if got[0] != "ok":
            self._git, self._branch, self._changes = False, "", []
            self._repos = self._other_repos()
            self._build_tree()
            self._vcs_refresh(network=False)                      # (Perforce, maybe)
            self._changed()
            return
        branch, changes = got[1], got[2]
        self._git, self._branch, self._changes = True, branch.split("...")[0].replace("No commits yet on ", ""), changes
        self._ahead = branch
        self._repos = self._other_repos()
        self._build_tree()
        self._vcs_refresh(network=False)
        self._changed()

    def _status_of(self, folder: Path):
        """(branch, changes) of the repository a folder is in, its paths from the folder; None when it isn't in one."""
        try:
            out = git(folder, "status", "--porcelain=v1", "-b", "-z", "--untracked-files=all", timeout=15)
        except (OSError, subprocess.SubprocessError):
            return None
        if out.returncode != 0:
            return None
        branch, changes = parse_status(out.stdout)
        top = git(folder, "rev-parse", "--show-toplevel", timeout=5).stdout.strip()
        prefix = os.path.relpath(folder, top) if top else "."
        if prefix != ".":
            changes = [dict(c, path=c["path"][len(prefix) + 1:]) for c in changes if c["path"].startswith(prefix + "/")]
        return branch.split("...")[0].replace("No commits yet on ", ""), changes

    def _other_repos(self) -> list:
        """A workspace's folders and their Git, all at once: the working folder's from what was just read, the
        others' asked of Git here. ([] for a single folder.)"""
        if len(self._roots) < 2 or self._demo:
            return []
        out = []
        for name, r in self._root_names().items():
            if r == self._root:
                got = (self._branch, self._changes) if self._git else None
            else:
                got = self._status_of(r)
            out.append({"path": str(r), "name": name, "active": r == self._root, "isGit": got is not None, "branch": got[0] if got else "",
                        "count": len(got[1]) if got else 0, "staged": sum(1 for c in got[1] if c["staged"]) if got else 0, "changes": got[1] if got else []})
        return out

    def _marks(self, d) -> None:
        """The gutter's marks for d: what differs from the last commit. From the committed text when Git has it (so they
        follow your typing), from `git diff` for a very long file, all "add" for a file Git doesn't know yet."""
        d.marks, d.head, d.found = {}, None, (None, [])
        if self._demo or not self._root or not shutil.which("git") or d.binary or not any(d.path.startswith(str(r) + os.sep) for r in (self._roots or [self._root])):
            return
        folder, name = Path(d.path).parent, Path(d.path).name
        try:
            if not d.wide:
                was = subprocess.run(["git", "-C", str(folder), "show", "HEAD:./" + name], capture_output=True, timeout=10,
                                     env=dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0"))
                if was.returncode == 0 and len(was.stdout) <= TEXT_LIMIT and b"\0" not in was.stdout[:8192]:
                    raw = was.stdout[3:] if was.stdout.startswith(b"\xef\xbb\xbf") else was.stdout
                    d.head = raw.decode(d.encoding, "replace").replace("\r\n", "\n").replace("\r", "\n")
            if d.head is not None and max(d.head.count("\n"), d.text.count("\n")) < more.CHANGES_LIMIT:
                d.marks = more.change_marks(self._found(d), d.text.count("\n") + 1)
                return
            out = git(folder, "diff", "-U0", "--no-color", "--no-ext-diff", "HEAD", "--", name, timeout=10)
            if out.returncode == 0:
                d.marks = parse_hunks(out.stdout)
            tracked = git(folder, "ls-files", "--error-unmatch", "--", name, timeout=5)
            if tracked.returncode != 0 and git(folder, "rev-parse", timeout=5).returncode == 0:
                d.marks = {n: "add" for n in range(d.text.count("\n") + 1)}
        except (OSError, subprocess.SubprocessError):
            pass

    def _found(self, d) -> list:
        """What differs between d and its committed text (worked out once per text)."""
        if d.head is None:
            return []
        if d.found[0] is not d.text:
            d.found = (d.text, more.changes(d.head, d.text))
        return d.found[1]

    def _live_marks(self) -> None:
        moved = False
        for d in self._docs:
            if d.head is not None and d.found[0] is not d.text and max(d.head.count("\n"), d.text.count("\n")) < more.CHANGES_LIMIT:
                marks = more.change_marks(self._found(d), d.text.count("\n") + 1)
                moved, d.marks = moved or marks != d.marks, marks
        if moved:
            self._changed()

    def changeNear(self, i: int, line: int, way: int) -> int:
        """The line of the next (way 1) or previous (-1) change from `line`, going round at the ends; -1 when there are none."""
        if not 0 <= i < len(self._docs):
            return -1
        d = self._docs[i]
        found = self._found(d)
        starts = sorted({c["a"] for c in found}) if found else sorted(n for n in d.marks if n - 1 not in d.marks)
        if not starts:
            return -1
        here = next((c["a"] for c in found if c["a"] <= line < max(c["b"], c["a"] + 1)), line)
        if way >= 0:
            return next((n for n in starts if n > here), starts[0])
        return next((n for n in reversed(starts) if n < here), starts[-1])

    def putBack(self, i: int, line: int) -> dict:
        """The change on `line`, undone: {at, end, text} for the editor to put the committed lines back (so it can be undone
        there); {} when that line hasn't changed."""
        if not 0 <= i < len(self._docs):
            return {}
        d = self._docs[i]
        c = more.change_at(self._found(d), line)
        if not c or d.read_only:
            return {}
        s, e, text = more.put_back(d.text, c)
        return {"at": more.u16(d.text, s), "end": more.u16(d.text, e), "text": text, "line": min(c["a"], d.text.count("\n"))}

    def lineEdit(self, i: int, a: int, b: int, how: str) -> dict:
        """A whole-line command (more.LINE_EDITS) on the selection a..b of tab i, as one replacement for the editor to make:
        {at, end, text, a, b}; {} when there's nothing to do."""
        if not 0 <= i < len(self._docs):
            return {}
        d = self._docs[i]
        if d.read_only or d.binary:
            return {}
        t = d.text
        got = more.line_edit(t, more.from16(t, a), more.from16(t, b), how)
        if not got:
            return {}
        s, e, new, sa, sb = got
        after = t[:s] + new + t[e:]
        return {"at": more.u16(t, s), "end": more.u16(t, e), "text": new, "a": more.u16(after, sa), "b": more.u16(after, sb)}

    def diff(self, rel: str, staged: bool) -> list:
        if not self._root:
            return []
        try:
            change = next((c for c in self._changes if c["path"] == rel), None)
            mid = ["HEAD"] if change and change["kind"] == "conflict" else (["--cached"] if staged else [])   # in a conflict: against our side
            args = ["diff", "--no-color", "--no-ext-diff", "-U3"] + mid + ["--", rel]
            out = git(self._root, *args, timeout=15).stdout
            if not out.strip():
                change = next((c for c in self._changes if c["path"] == rel), None)
                if change and change["kind"] == "new":
                    text = (self._root / rel).read_text(encoding="utf-8", errors="replace")
                    return [{"text": line, "kind": "add", "old": "", "new": str(n + 1)} for n, line in enumerate(text.split("\n")[:4000])]
        except (OSError, subprocess.SubprocessError):
            return []
        return diff_rows(out)

    def _git_do(self, *args, then_say: str = "") -> str:
        if not self._root:
            return "Open a project first."
        try:
            out = git(self._root, *args, timeout=30)
        except (OSError, subprocess.SubprocessError) as e:
            return str(e)
        self.refreshGit()
        for d in self._docs:
            self._marks(d)
        self._changed()
        if out.returncode != 0:
            return (out.stderr or out.stdout).strip().split("\n")[-1][:300] or "Git said no."
        if then_say:
            self.said.emit(then_say, False)
        return ""

    def stage(self, rel: str) -> str:
        return self._git_do("add", "--", rel)

    def unstage(self, rel: str) -> str:
        return self._git_do("restore", "--staged", "--", rel)

    def stageAll(self) -> str:
        return self._git_do("add", "-A")

    def discard(self, rel: str) -> str:
        """Throw away the changes to a file (the window asks first). A new file goes to the Trash instead."""
        if self._root is None:
            return ""
        change = next((c for c in self._changes if c["path"] == rel), None)
        if change and change["kind"] == "new":
            return self.remove(str(self._root / rel))
        busy = self._unsaved_in([self._root / rel])
        if busy:
            return f"“{busy}” has changes you haven't saved: save them or undo them first."
        try:                                                  # what's thrown away stays in the file's earlier versions
            more.history_keep(str((self._root / rel).resolve()), (self._root / rel).read_text(encoding="utf-8", errors="surrogateescape"))
        except (OSError, ValueError):
            pass
        got = self._git_do("restore", "--staged", "--worktree", "--", rel)
        for i, d in enumerate(self._docs):
            if d.path == str((self._root / rel).resolve()):
                self.reload(i)
        return got

    def commit(self, message: str) -> str:
        """Commit what's staged. With nothing staged it commits nothing: the window asks first (commitAll)."""
        if not message.strip():
            return "Write a few words about what changed."
        if not any(c["staged"] for c in self._changes):
            return "Nothing is staged: stage what to commit with + beside it, or commit them all."
        return self._git_do("commit", "-m", message.strip(), then_say="Committed")

    def commitAll(self, message: str) -> str:
        """Stage every change (new files too) and commit them: only after the window showed what that takes in."""
        if not message.strip():
            return "Write a few words about what changed."
        why = self._git_do("add", "-A")
        return why or self._git_do("commit", "-m", message.strip(), then_say="Committed")

    def _unsaved_in(self, paths) -> str:
        """The name of an open tab among these files with changes not saved, or ""."""
        want = {str(Path(p).resolve()) for p in paths}
        d = next((d for d in self._docs if d.dirty and d.path in want), None)
        return Path(d.path).name if d else ""

    def _root_names(self) -> dict:
        """{the name a folder goes by: the folder}; two folders of one name get their parent's name too."""
        out = {}
        for r in self._roots:
            name = r.name or str(r)
            if name in out or sum(1 for x in self._roots if x.name == r.name) > 1:
                name = f"{r.parent.name}-{r.name}" if r.parent.name else name
            while name in out:
                name += "-"
            out[name] = r
        return out
