"""Forge: Git LFS, Perforce and branches."""
import fnmatch
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from PySide6.QtCore import Slot
import huginn_code_more as more
import huginn_vcs as vcs

from .code_document import Doc
from .code_git_data import VCS_EMPTY, diff_rows, git


class VersionControlMixin:
    # ---- large files and locks (Git LFS), and Perforce: huginn_vcs.py does the asking
    def _vcs_refresh(self, network: bool = True, wait: bool = False) -> None:
        """Ask again what Git LFS (and, over the network, its locks) or Perforce says of the project, on a worker
        thread; the window hears when it's known. network=False keeps the locks already known (after a save, say).
        Each asking is numbered, so an answer that comes back late never covers a newer one."""
        if self._demo or not self._root:
            self._vcs = dict(VCS_EMPTY)
            return
        self._vcs_seq += 1
        root, is_git, seq = self._root, self._git, self._vcs_seq
        count = network or time.monotonic() - getattr(self, "_lfs_counted", 0) > 30     # (LFS's file list: not at every save)
        if count:
            self._lfs_counted = time.monotonic()
        known = self._vcs.get("lfs") or {}

        def work():
            st = dict(VCS_EMPTY)
            try:
                if is_git:
                    st["lfs"] = vcs.lfs_info(root, count)
                    if not count and known.get("top") == st["lfs"]["top"]:
                        st["lfs"].update(files=known.get("files", 0), missing=known.get("missing", []))
                    if network and any(p["lockable"] for p in st["lfs"]["patterns"]) and st["lfs"]["installed"]:
                        st["locks"], st["lockWhy"] = vcs.lfs_locks(root)
                else:
                    info = vcs.p4_info(root)
                    if info:
                        st["p4"] = info
                        st["p4files"], st["p4why"] = vcs.p4_files(root)
                        st["p4changes"] = vcs.p4_changes(root, info)
            except Exception as e:                            # noqa: BLE001  (it's said, not raised into the window)
                st["p4why"] = st["lockWhy"] = str(e)[:300]
            return root, st, seq, network
        if wait:
            self._vcs_after(work())
            return
        def run():
            got = work()
            try:
                self._vcs_done.emit(got)
            except RuntimeError:                              # (the window closed meanwhile)
                pass
        threading.Thread(target=run, daemon=True).start()

    def _vcs_after(self, res) -> None:
        root, st, seq, network = res
        if root != self._root:
            return
        before = (self._vcs, [(d.guard, d.guard_who, d.read_only) for d in self._docs])
        fresh_locks = network and seq > self._locks_shown
        if fresh_locks:
            self._locks_shown = seq
        if seq < self._vcs_shown:                             # late: only its locks, when they're the newest asked for
            if not fresh_locks:
                return
            self._vcs["locks"], self._vcs["lockWhy"] = st["locks"], st["lockWhy"]
        else:
            if not fresh_locks:
                st["locks"], st["lockWhy"] = self._vcs.get("locks") or {}, self._vcs.get("lockWhy", "")
            st["busy"] = self._vcs.get("busy", "")
            self._vcs_shown = seq
            self._vcs = st
        for d in self._docs:
            if not d.claiming:
                self._guard(d)
        if [(d.guard, d.guard_who, d.read_only) for d in self._docs] != before[1]:     # a file became (or stopped being) yours to change
            self._changed()
        elif self._vcs != before[0]:                         # only what the panel and the status bar show
            self.vcsChanged.emit()

    def _lfs_rel(self, path: str) -> str:
        top = (self._vcs.get("lfs") or {}).get("top")
        return os.path.relpath(path, top) if top and path.startswith(top + os.sep) else ""

    def _guard(self, d: Doc) -> None:
        """Perforce and Git LFS keep some files read-only until they're checked out or locked. Such a file opens
        editable here and is checked out or locked when you start changing it (or when you save, at the latest);
        one someone else has locked stays read-only, saying who has it."""
        d.guard, d.guard_who = "", ""
        if d.why.startswith("Locked by"):                     # (asked again: whoever had it may have let go)
            d.read_only = not os.access(d.path, os.W_OK)
            d.why = "You don't have permission to change this file." if d.read_only else ""
        if self._demo or d.binary or d.path.startswith("untitled:") or not self._root:
            return
        p, st = Path(d.path), self._vcs
        if st.get("p4"):
            if not d.path.startswith(st["p4"]["root"].rstrip("/") + "/") or any(f["abs"] == d.path for f in st["p4files"]):
                return
            if p.exists() and not os.access(p, os.W_OK):
                d.guard = "p4"
        elif (st.get("lfs") or {}).get("patterns"):
            rel = self._lfs_rel(d.path)
            if not rel:
                return
            lock = st["locks"].get(rel)
            if lock and lock["mine"]:
                if d.why.startswith("Locked by"):
                    d.read_only, d.why = False, ""
                return
            if not any(pt["lockable"] and (fnmatch.fnmatch(p.name, pt["pattern"]) or fnmatch.fnmatch(rel, pt["pattern"])) for pt in st["lfs"]["patterns"]):
                return
            d.guard = "lfs"
            if lock:
                d.guard_who = lock["who"]
                d.read_only, d.why = True, f"Locked by {lock['who']}: you can look, but only they can change it until they unlock it."
                return
        if d.guard and d.read_only and d.why.startswith("You don't have permission"):
            d.read_only, d.why = False, ""

    def _claim_ask(self, d: Doc) -> tuple:
        """Ask Perforce or Git LFS for d (only the asking: safe on a worker thread). (kind, why); why "" = yours."""
        kind, path, top = d.guard, d.path, (self._vcs.get("lfs") or {}).get("top", "")
        if kind == "p4":
            return kind, vcs.p4_do(Path(path).parent, "edit", [path])
        if kind == "lfs":
            return kind, vcs.lfs_lock(Path(top), self._lfs_rel(path)) if top else "This file isn't in the repository."
        return "", ""

    def _claim_took(self, d: Doc, kind: str, why: str) -> str:
        """What a claim's answer changes (the window's thread only)."""
        if kind and not why:
            d.guard, d.guard_who = "", ""
            if d.read_only and (d.why.startswith("You don't have permission") or d.why.startswith("Locked by")):
                d.read_only, d.why = False, ""
            if kind == "lfs":
                self._vcs["locks"] = dict(self._vcs.get("locks") or {}, **{self._lfs_rel(d.path): {"who": "you", "mine": True, "id": "", "since": ""}})
        return why

    def _claim_now(self, d: Doc) -> str:
        """Check d out (Perforce) or lock it (Git LFS), now (the window's thread). "" when it's yours to change."""
        kind, why = self._claim_ask(d)
        return self._claim_took(d, kind, why)

    def _claim_soon(self, d: Doc) -> None:
        """You've started changing a checked-in or lockable file: check it out or lock it, on a worker thread."""
        if d.claiming or not d.guard or not self.setting("huginn.claimOnEdit"):
            return
        d.claiming = True
        kind, name = d.guard, Path(d.path).name

        def work():
            got_kind, why = self._claim_ask(d)                # (only the asking here: what it changes is done on the window's thread)

            def back():
                self._claim_took(d, got_kind, why)
                d.claiming = False
                if why:
                    d.guard_who = d.guard_who or "someone"
                    self.said.emit(f"{name}: {why} Your changes stay here until it's yours to save.", True)
                else:
                    self.said.emit(f"Checked out {name}" if kind == "p4" else f"Locked {name} for you", False)
                self._changed()
                self._vcs_refresh(network=True)
            self._back.emit(back)
        threading.Thread(target=work, daemon=True).start()

    def _vcs_note(self, d: Doc) -> dict:
        """For the status bar: what Perforce or Git LFS says of this file. {} when nothing."""
        st = self._vcs
        if st.get("p4") and d.path.startswith(st["p4"]["root"].rstrip("/") + "/"):
            row = next((f for f in st["p4files"] if f["abs"] == d.path), None)
            if row:
                others = [o.split("@")[0] for o in row["others"]]
                return {"kind": "p4", "state": "mine", "text": "Checked out" + (" · locked" if row["locked"] else "") + (f" · also by {', '.join(others)}" if others else "")}
            return {"kind": "p4", "state": "blocked" if d.guard_who else "needs", "text": f"{d.guard_who.split('@')[0]} has it" if d.guard_who else
                    "Checked in · changing it checks it out" if self.setting("huginn.claimOnEdit") else "Checked in · Check Out to change it"} if d.guard else {}
        rel = self._lfs_rel(d.path)
        if not rel or not (st.get("lfs") or {}).get("patterns"):
            return {}
        lock = (st.get("locks") or {}).get(rel)
        if lock:
            return {"kind": "lfs", "state": "mine" if lock["mine"] else "blocked", "text": "Locked by you" if lock["mine"] else f"Locked by {lock['who']}"}
        if d.guard == "lfs":
            return {"kind": "lfs", "state": "needs", "text": "Lockable · changing it locks it" if self.setting("huginn.claimOnEdit") else "Lockable · Lock to change it"}
        return {}


    def _vcs_view(self) -> dict:
        st, lfs = self._vcs, self._vcs.get("lfs") or {}
        top, root = lfs.get("top", ""), str(self._root or "")
        by_rel = {}
        for path, l in (st.get("locks") or {}).items():          # the locks again, by path from the project folder (as the changes are)
            full = os.path.join(top, path)
            if root and full.startswith(root + os.sep):
                by_rel[os.path.relpath(full, root)] = l
        return {"kind": "p4" if st.get("p4") else "git" if self._git else "",
                "lfs": {"installed": bool(lfs.get("installed")), "on": bool(lfs.get("patterns")), "patterns": len(lfs.get("patterns") or []),
                        "lockable": any(p["lockable"] for p in lfs.get("patterns") or []), "files": lfs.get("files", 0), "missing": len(lfs.get("missing") or []),
                        "kind": lfs.get("kind", ""), "hooked": bool(lfs.get("hooked"))},
                "locks": sorted([{"path": k, "who": v["who"], "mine": v["mine"], "since": v.get("since", "")} for k, v in (st.get("locks") or {}).items()],
                                key=lambda r: (not r["mine"], r["path"].lower())),
                "lockMap": by_rel, "lockWhy": st.get("lockWhy", ""), "busy": st.get("busy", ""),
                "p4": st.get("p4") or {}, "p4files": st.get("p4files") or [], "p4changes": st.get("p4changes") or [], "p4why": st.get("p4why", ""),
                "p4installed": vcs.p4_installed(),
                "p4hint": not self._git and not st.get("p4") and not vcs.p4_installed() and bool(self._root) and not self._demo
                          and any((self._root / n).exists() for n in (".p4config", "p4config.txt", ".p4ignore", "P4CONFIG"))}

    def _vcs_busy(self, what: str, work, done) -> None:
        """Something slow (a download, a sync, a submit) on a worker thread, said while it runs; done(result) after."""
        self._vcs["busy"] = what
        self._changed()

        def run():
            try:
                res = work()
            except Exception as e:                            # noqa: BLE001
                res = e

            def back():
                self._vcs["busy"] = ""
                done(res)
                self.refreshGit() if self._git else None
                self._vcs_refresh(network=True)
                self._changed()
            self._back.emit(back)
        threading.Thread(target=run, daemon=True).start()

    @Slot(result="QVariantList")
    def lfsSuggest(self) -> list:
        if not self._root:
            return []
        return vcs.suggestions(self._root, (self._vcs.get("lfs") or {}).get("patterns") or [])

    @Slot("QVariantList", result=str)
    def setUpLfs(self, patterns: list) -> str:
        if not self._root or not self._git:
            return "Open a Git repository first."
        rows = [{"pattern": str(p.get("pattern", "")), "lockable": bool(p.get("lockable"))} for p in patterns or [] if p.get("pattern")]
        why = vcs.lfs_setup(self._root, rows)
        if not why:
            self.said.emit(f"Git LFS keeps {len(rows)} kinds of file now" if rows else "Git LFS is set up", False)
        self.refreshGit()
        self._vcs_refresh(network=True, wait=True)
        return why

    @Slot(str)
    def lfsDownload(self, rel: str) -> None:
        """Download what's only a pointer: one file (from the project folder) or "" for all."""
        if not self._root:
            return
        top = (self._vcs.get("lfs") or {}).get("top", "")
        paths = [os.path.relpath(self._root / rel, top)] if rel and top else []
        n = len((self._vcs.get("lfs") or {}).get("missing") or []) if not rel else 1
        self._vcs_busy("Downloading large files", lambda: vcs.lfs_download(self._root, paths),
                       lambda why: self.said.emit(str(why), True) if why else self.said.emit(f"Downloaded {n} large file{'s' if n != 1 else ''}", False))

    def _lock_target(self, rel: str):
        top = (self._vcs.get("lfs") or {}).get("top", "")
        if not top or not self._root:
            return None, ""
        return Path(top), os.path.relpath((self._root / rel).resolve(), top)

    @Slot(str, result=str)
    def lockFile(self, rel: str) -> str:
        top, path = self._lock_target(rel)
        if top is None:
            return "This isn't a Git LFS repository."
        why = vcs.lfs_lock(top, path)
        if not why:
            self.said.emit(f"Locked {Path(path).name}", False)
        self._vcs_refresh(network=True, wait=True)
        return why

    @Slot(str, bool, result=str)
    def unlockFile(self, rel: str, force: bool) -> str:
        top, path = self._lock_target(rel)
        if top is None:
            return "This isn't a Git LFS repository."
        why = vcs.lfs_unlock(top, path, force)
        if not why:
            self.said.emit(f"Unlocked {Path(path).name}", False)
        self._vcs_refresh(network=True, wait=True)
        return why

    @Slot(str, result=bool)
    def isLockable(self, rel: str) -> bool:
        """Whether a file (from the project folder) is one Git LFS keeps lockable."""
        if not self._root:
            return False
        full, name = str(self._root / rel), Path(rel).name
        inner = self._lfs_rel(full)
        return any(p["lockable"] and (fnmatch.fnmatch(name, p["pattern"]) or fnmatch.fnmatch(inner, p["pattern"]))
                   for p in (self._vcs.get("lfs") or {}).get("patterns") or [])

    @Slot()
    def refreshLocks(self) -> None:
        self._vcs_refresh(network=True)

    @Slot(int, result=str)
    def claimFile(self, i: int) -> str:
        """The status bar's Check Out / Lock, for the file in tab i."""
        if not 0 <= i < len(self._docs):
            return ""
        d = self._docs[i]
        if not d.guard:
            self._guard(d)
        why = self._claim_now(d)
        if not why:
            self.said.emit(f"{Path(d.path).name} is yours to change", False)
        self._vcs_refresh(network=True, wait=True)
        return why

    # Perforce
    @Slot(str, str, result=str)
    def p4Do(self, verb: str, rel: str) -> str:
        """edit / add / delete / revert / lock / unlock a file (from the project folder)."""
        if not self._root or not self._vcs.get("p4"):
            return "This folder isn't in a Perforce workspace."
        path = str((self._root / rel).resolve())
        if verb == "revert":
            busy = self._unsaved_in([path])
            if busy:
                return f"“{busy}” has changes you haven't saved: save them or undo them first."
            try:
                more.history_keep(path, Path(path).read_text(encoding="utf-8", errors="surrogateescape"))
            except (OSError, ValueError):
                pass
        why = vcs.p4_do(self._root, verb, [path])
        if not why and verb == "revert":
            for i, d in enumerate(self._docs):
                if d.path == path:
                    self.reload(i)
        self._vcs_refresh(network=True, wait=True)
        for d in self._docs:
            if d.path == path:
                self._guard(d)
        self._changed()
        return why

    @Slot()
    def p4Sync(self) -> None:
        if not self._root or not self._vcs.get("p4"):
            return
        root = self._root

        def sync():
            # files changed here without being checked out would be in the way (or, with clobber on, written over):
            # they're named first, and nothing is got until they're reconciled
            loose, why = vcs.p4_reconcile(root, apply=False)
            if why:
                return 0, f"Couldn't check for files that need reconciling. {why}"
            edited = [r for r in loose if r.get("action") in ("edit", "delete")]
            if edited:
                names = ", ".join(r["path"] for r in edited[:4]) + ("…" if len(edited) > 4 else "")
                return 0, (f"{len(edited)} file{'s' if len(edited) != 1 else ''} changed here without being checked out ({names}): "
                           "Reconcile first (open them in Perforce), then Get Latest, so nothing of yours is written over.")
            return vcs.p4_sync(root)

        def done(result):
            if isinstance(result, Exception):
                self.said.emit(str(result), True)
            elif result[1]:
                self.said.emit(result[1], True)
            else:
                count = result[0]
                self.said.emit("Up to date" if not count else f"Got {count} file{'s' if count != 1 else ''}", False)

        self._vcs_busy("Getting the latest", sync, done)

    @Slot(str, str, result=str)
    def p4Submit(self, description: str, change: str) -> str:
        if not self._root or not self._vcs.get("p4"):
            return "This folder isn't in a Perforce workspace."
        done, why = vcs.p4_submit(self._root, description, change or "default")
        if not why:
            self.said.emit(f"Submitted change {done}" if done else "Perforce submitted your changes but didn't give a change number.", False)
        self._vcs_refresh(network=True, wait=True)
        for d in self._docs:
            self._guard(d)
        self._changed()
        return why

    @Slot(bool, result="QVariantList")
    def p4Reconcile(self, apply: bool) -> list:
        """What changed without Perforce being told (preview), or open them all (apply)."""
        if not self._root or not self._vcs.get("p4"):
            return []
        rows, why = vcs.p4_reconcile(self._root, apply)
        if why:
            self.said.emit(why, True)
        if apply:
            self._vcs_refresh(network=True, wait=True)
            self.said.emit(f"Opened {len(rows)} file{'s' if len(rows) != 1 else ''} in Perforce" if rows else "Nothing to reconcile", False)
        return rows

    @Slot(str, result="QVariantList")
    def p4Diff(self, rel: str) -> list:
        if not self._root or not self._vcs.get("p4"):
            return []
        return diff_rows(vcs.p4_diff(self._root, str((self._root / rel).resolve())))

    # ---- branches: what's there, switch, start a new one, delete one that's merged
    @Slot(result="QVariantList")
    def branches(self) -> list:
        if not self._root or not self._git:
            return []
        if self._demo:
            return [{"name": "main", "current": True, "when": "2 hours ago", "subject": "Kp index from the forecast"},
                    {"name": "clouds-layer", "current": False, "when": "yesterday", "subject": "Cloud cover by the hour"}]
        try:
            out = git(self._root, "for-each-ref", "--sort=-committerdate", "--format=%(HEAD)\t%(refname:short)\t%(committerdate:relative)\t%(subject)",
                      "refs/heads", timeout=10)
        except (OSError, subprocess.SubprocessError):
            return []
        rows = []
        for line in out.stdout.splitlines():
            head, name, when, subject = (line.split("\t") + ["", "", "", ""])[:4]
            if name:
                rows.append({"name": name, "current": head.strip() == "*", "when": when, "subject": subject})
        if not rows and self._branch:                              # a repository with no commits yet
            rows.append({"name": self._branch, "current": True, "when": "", "subject": "No commits yet"})
        return rows

    @Slot(str, result=str)
    def switchBranch(self, name: str) -> str:
        """Switch to a branch. Unsaved files are saved first; git keeps changes that don't clash with the branch."""
        if self._demo:
            self._branch = name
            self._changed()
            return ""
        if not re.fullmatch(r"[^\s~^:?*\[\\]+", name or "") or name.startswith("-"):
            return "That isn't a branch name."
        for i, d in enumerate(self._docs):
            if d.text != d.saved and self.save(i, False) != "":
                return f"“{Path(d.path).name}” couldn't be saved (it changed on disk, or can't be written), so the branch wasn't switched."
        got = self._git_do("switch", name, then_say=f"On {name} now")
        if not got:
            for i, d in enumerate(self._docs):
                if not d.dirty:
                    self.reload(i)
        return self._why_not_switch(got)

    @staticmethod
    def _why_not_switch(got: str) -> str:
        if "overwritten" in got or "would be" in got:
            return "Some of your changes would be lost switching: commit them (or stash them) first."
        if "while merging" in got or "merge" in got and "quit" in got:
            return "A merge is under way here: finish it (resolve and commit) first."
        if "rebase" in got:
            return "A rebase is under way here: finish it first."
        return got

    @Slot(str, result=str)
    def newBranch(self, name: str) -> str:
        name = re.sub(r"\s+", "-", name.strip())
        if not name:
            return "Give it a name."
        if self._demo:
            self._branch = name
            self._changed()
            return ""
        check = git(self._root, "check-ref-format", "--branch", name, timeout=5) if self._root else None
        if check is not None and check.returncode != 0:
            return "That can't be a branch's name (no spaces, no .. or ~ ^ : ? * [)."
        return self._why_not_switch(self._git_do("switch", "-c", name, then_say=f"Started {name}"))

    @Slot(str, result=str)
    def deleteBranch(self, name: str) -> str:
        """Delete a branch that's merged (git refuses one with work that's only there, and says why)."""
        if name == self._branch:
            return "Switch to another branch first."
        if not re.fullmatch(r"[^\s~^:?*\[\\]+", name or "") or name.startswith("-"):
            return "That isn't a branch name."
        if self._demo:
            return ""
        got = self._git_do("branch", "-d", "--", name, then_say=f"Deleted {name}")
        if "not fully merged" in got:
            return f"{name} has work that isn't anywhere else yet, so it's kept."
        return got

    @Slot()
    def initRepo(self) -> None:
        self._git_do("init", then_say="This folder is now a Git repository")

    @Slot(str)
    def sync(self, what: str) -> None:
        """Pull, then push (or just one), off the window's thread. Sign-in prompts can't appear, so they fail with a reason."""
        if not self._root or what not in ("pull", "push", "sync"):
            return
        self._busy = {"pull": "pulling", "push": "pushing", "sync": "syncing"}[what]
        self._changed()
        root = self._root

        def go():
            msgs = []
            for step in (["pull", "--ff-only"], ["push"]) if what == "sync" else ([["pull", "--ff-only"]] if what == "pull" else [["push"]]):
                try:
                    out = git(root, *step, timeout=120)
                except (OSError, subprocess.SubprocessError) as e:
                    msgs.append((str(e), True))
                    break
                if out.returncode != 0:
                    err = (out.stderr or out.stdout).strip()
                    if "could not read Username" in err or "terminal prompts disabled" in err or "Authentication failed" in err:
                        err = "The server wants you to sign in. Run the same command in the terminal below once; Git can remember it after that."
                    msgs.append((err.split("\n")[-1][:300] if "sign in" not in err else err, True))
                    break
                msgs.append(({"pull": "Up to date with the server", "push": "Pushed"}[step[0]], False))

            def done():
                self._busy = ""
                self.refreshGit()
                for d in self._docs:
                    self._marks(d)
                for i, d in enumerate(self._docs):
                    if not d.dirty:
                        try:
                            if abs(Path(d.path).stat().st_mtime - d.mtime) > 0.001:
                                self.reload(i)
                        except OSError:
                            pass
                if msgs:
                    self.said.emit(*msgs[-1])
                self._changed()
            self._back.emit(done)
        threading.Thread(target=go, daemon=True).start()
