"""The editor session shared by Forge frontends."""
from .commands import BY_ID
from .git import GitMixin
from .git_data import VCS_EMPTY
from .git_history import HistoryMixin
from .vcs import VersionControlMixin
from .git_jobs import git_async
from .loop import Event, Loop
from .settings import SettingsMixin


class Workspace(SettingsMixin, GitMixin, HistoryMixin, VersionControlMixin):
    def git_async(self, operation, *args, callback):
        return git_async(self, operation, *args, callback=callback)

    def __init__(self, loop: Loop, demo=False, normalize_key=str):
        self.loop = loop
        self._demo = demo
        self.normalize_key = normalize_key
        self.changed = Event()
        self.said = Event()
        self.keysChanged = Event()
        self.refreshRequested = Event()
        self.projectRequested = Event()
        self.fileRequested = Event()
        self.commandRequested = Event()
        # Debugger state is supplied by the attached debugger when one is present.
        self.breakpoints = dict
        self.debug_settings = dict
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
        self._load_state()

    # The document controller supplies these operations when the workspace has live tabs.
    def save(self, index, ask):
        return "No document controller is attached."

    def reload(self, index):
        self.fileRequested.emit(self._docs[index].path, True)

    def remove(self, path):
        return "No trash service is attached."

    def remove_async(self, path, callback):
        self.loop.post(lambda: callback("No trash service is attached."))

    def _build_tree(self):
        self.refreshRequested.emit()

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
