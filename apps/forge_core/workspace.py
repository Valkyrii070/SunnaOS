"""The editor session shared by Forge frontends."""
import threading

from .folders import FoldersMixin
from .project import ProjectMixin
from .search import SearchMixin
from .commands import BY_ID
from .git import GitMixin
from .git_data import VCS_EMPTY
from .git_history import HistoryMixin
from .vcs import VersionControlMixin
from .git_jobs import git_async
from .loop import Event, Loop
from .settings import SettingsMixin
from .run import RunMixin
from .language_tools import LanguageTools
from .debug_commands import DebugCommands
from .launch import LaunchMixin
from .notebooks import Notebooks
from .test_runner import TestRunner
from .remote import RemoteFolders
from .containers import Containers


class Workspace(SettingsMixin, GitMixin, HistoryMixin, VersionControlMixin, ProjectMixin, FoldersMixin, SearchMixin, RunMixin,
                LanguageTools, DebugCommands, LaunchMixin, Notebooks, TestRunner, RemoteFolders, Containers):
    def git_async(self, operation, *args, callback):
        return git_async(self, operation, *args, callback=callback)

    def __init__(self, loop: Loop, demo=False, normalize_key=str, *, load_state=True, env_path=(), debugger=None):
        self.loop = loop
        self._demo = demo
        self.normalize_key = normalize_key
        self.changed = Event()
        self.said = Event()
        self.keysChanged = Event()
        self.refreshRequested = Event()
        self.fileRequested = Event()
        self.commandRequested = Event()
        self._root, self._docs, self._at = None, [], -1
        self._open_dirs, self._tree, self._files_cache = set(), [], None
        self._recent, self._size, self._wrap = [], 14, False
        self._user, self._proj, self._hide, self._theme = {}, {}, [], {}
        self._places, self._closed = {}, []                      # where the cursor was in each file; the tabs closed, latest last
        self._roots, self._shut_roots, self._space_file = [], set(), ""      # a workspace's folders (the first is where it is remembered), the ones folded shut, its .code-workspace file
        self._branch, self._changes, self._git = "", [], False
        self._vcs = dict(VCS_EMPTY)                                 # Git LFS and its locks, or Perforce: what's known of the project
        self._vcs_seq, self._vcs_shown, self._locks_shown = 0, 0, 0  # each asking numbered: an older answer never covers a newer one
        self._busy = ""
        self._vcs_done = Event()
        self._vcs_done.connect(self._vcs_after)
        self.vcsChanged = Event()
        self._launch_list = []
        self._results, self._searching, self._query = [], False, ""
        self._searched = {}                                      # {a file the search found: its stamp then, or None if it was changing}
        self._asked = ()
        self._rep = {"phase": "", "done": 0, "total": 0, "name": ""}      # Replace All: "looking", then (once agreed to) "working"
        self._rep_plan, self._rep_thread, self._rep_stop, self._rep_told = None, None, threading.Event(), None
        self._results_title = ""
        self.treeChanged = Event()
        self.searchDone = Event()
        self.replaceChanged = Event()
        self.replaceReady = Event()
        self.replaceDone = Event()
        self.studioChanged = Event()
        self.studioRefresh = Event()
        self.restoreDebug = Event()
        self.containerRequested = Event()
        self.containerClosed = Event()
        self.restoreTabs = Event()
        self.fileClosing = Event()
        self.fileOpened = Event()
        self.configChanged = Event()
        self.closing = Event()
        self.notebookClosed = Event()
        self.serversClosed = Event()
        self.pathsChanged = Event()
        self.checkWatches = Event()
        self.rootChanged = Event()
        self._trash = None
        self._space = {}
        self._init_run(env_path)
        self._init_languages()
        self._init_debugger(debugger)
        self._init_notebooks()
        self._project = None
        self._decks = None
        self._ship = None
        self.shipRefresh.connect(lambda: self.ship.refresh())
        self.deckRefresh.connect(lambda: self.decks.checkAll())
        self._init_runner()
        self._init_remote()
        self._init_containers()
        if load_state:
            self._load_state()

    def running(self):
        return self._dbg.active or self._build.running

    def relocated(self, src, dst):
        return 0, 0

    def openFile(self, path, focus=True, line=-1, col=0):
        self.fileRequested.emit(path, focus, line, col)

    def select(self, index):
        self._at = index

    def close(self, index, force):
        del self._docs[index]
        self._at = min(self._at, len(self._docs) - 1)

    @staticmethod
    def _span(old: str, new: str) -> tuple:
        """Where two texts differ: (start, what was there, what is there now), the same start and end left out."""
        n = min(len(old), len(new))
        lo, hi = 0, n
        while lo < hi:                                        # (halving: a few big comparisons, not one per character)
            mid = (lo + hi + 1) // 2
            if old[:mid] == new[:mid]:
                lo = mid
            else:
                hi = mid - 1
        at = lo
        lo, hi = 0, n - at
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if old[len(old) - mid:] == new[len(new) - mid:]:
                lo = mid
            else:
                hi = mid - 1
        return at, old[at:len(old) - lo], new[at:len(new) - lo]

    def _edit_text(self, index, edits):
        doc = self._docs[index]
        from .editor_api import submit
        result = submit(doc, edits)
        if result is not None:
            return result
        for start, end, text in sorted(edits, reverse=True):
            doc.text = doc.text[:start] + text + doc.text[end:]
        doc.version += 1
        self._changed()

    # The document controller supplies these operations when the workspace has live tabs.
    def save(self, index, ask):
        return "No document controller is attached."

    def reload(self, index):
        self.fileRequested.emit(self._docs[index].path, True)

    def _changed(self):
        self.changed.emit()

    def run_command(self, ident):
        command = BY_ID[ident]
        if command.handler == "request_action":
            return self.request_action(ident)
        return getattr(self, command.handler)(*command.args)

    def request_action(self, ident):
        """Actions needing a window, selection or prompt belong to the frontend."""
        self.commandRequested.emit(ident)

    @property
    def project(self):
        if self._project is None:
            from .project_ai import ProjectAI
            self._project = ProjectAI(self.loop, self)
        return self._project

    @property
    def decks(self):
        if self._decks is None:
            from .deck import DeckSide
            self._decks = DeckSide(self.loop, self)
            self._decks.said.connect(self.said.emit)
        return self._decks

    def make_shipping(self):
        from .shipping import Shipping
        return Shipping(self.loop, lambda: self._root, self._demo)

    @property
    def ship(self):
        if self._ship is None:
            self._ship = self.make_shipping()
        return self._ship
