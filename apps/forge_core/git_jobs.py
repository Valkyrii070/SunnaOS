"""Run the same Git operations against a snapshot when the caller cannot block."""
import copy
import threading

from .git import GitMixin
from .git_history import HistoryMixin
from .loop import Event
from .vcs import VersionControlMixin


OPERATIONS = {
    "_marks", "branches", "diff", "blame", "history", "commitRows", "commitInfo",
    "stage", "unstage", "stageAll", "commit", "commitAll", "discard",
    "newBranch", "deleteBranch", "switchBranch", "initRepo", "refreshGit",
    "lfsSuggest", "setUpLfs", "lockFile", "unlockFile", "claimFile",
    "p4Do", "p4Submit", "p4Reconcile", "p4Diff",
}


class _Job(GitMixin, HistoryMixin, VersionControlMixin):
    """Never hand a live tab, signal or window callback to a git worker."""

    def __init__(self, workspace):
        self._root = workspace._root
        self._roots = list(workspace._roots)
        self._demo = workspace._demo
        self._git = workspace._git
        self._branch = workspace._branch
        self._changes = list(workspace._changes)
        self._vcs = copy.deepcopy(workspace._vcs)
        self._docs = []
        for tab in workspace._docs:
            doc = copy.copy(tab)
            doc.qdoc = None
            self._docs.append(doc)
        self.messages = []
        self.reloads = []
        self.refresh_tree = False
        self.refresh_locks = False
        self.changed = False
        self.marked = set()

    def _changed(self):
        self.changed = True

    def _build_tree(self):
        self.refresh_tree = True

    def _vcs_refresh(self, network=True, wait=False):
        # Schedule a fresh query on the live workspace, using its own sequence number.
        self.refresh_locks |= network

    def _marks(self, doc):
        super()._marks(doc)
        self.marked.add(doc.path)

    def reload(self, index):
        self.reloads.append(self._docs[index].path)

    def run(self, operation, args):
        self.said = Event()
        self.said.connect(lambda text, bad: self.messages.append((text, bad)))
        if operation == "_marks":
            return self._marks(self._docs[args[0]])
        return getattr(self, operation)(*args)

    def apply(self, workspace):
        if self._root != workspace._root:
            return
        if self.refresh_tree:
            workspace._git, workspace._branch, workspace._changes = self._git, self._branch, self._changes
            workspace._repos = self._repos
            workspace._ahead = getattr(self, "_ahead", "")
            workspace._build_tree()
        if self.refresh_tree or self.refresh_locks:
            workspace._vcs_refresh(network=self.refresh_locks)
        snapshots = {d.path: d for d in self._docs}
        for index, doc in enumerate(workspace._docs):
            old = snapshots.get(doc.path)
            if old is None or old.text != doc.text:
                continue
            if doc.path in self.reloads and not doc.dirty:
                workspace.reload(index)
            elif doc.path in self.marked:
                doc.head, doc.found, doc.marks = old.head, old.found, old.marks
        if self.changed or self.marked:
            workspace._changed()
        for message in self.messages:
            workspace.said.emit(*message)


def git_async(self, operation, *args, callback):
    """Threaded form of the named synchronous operation. Deliver its result or exception on the loop."""
    if operation not in OPERATIONS:
        raise ValueError(operation)
    if operation == "switchBranch" and not self._demo:
        # Saving uses the document controller, which belongs to the loop thread.
        for index, doc in enumerate(self._docs):
            if doc.dirty and self.save(index, False):
                self.loop.post(lambda: callback("Save your changes before switching branches."))
                return
    if operation == "discard" and any(c["path"] == args[0] and c["kind"] == "new" for c in self._changes):
        self.remove_async(str(self._root / args[0]), callback)
        return
    job = _Job(self)

    def run():
        try:
            result = job.run(operation, args)
        except Exception as exc:
            self.loop.post(lambda error=exc: callback(error))
            return

        def done():
            job.apply(self)
            callback(result)

        self.loop.post(done)

    threading.Thread(target=run, daemon=True).start()
