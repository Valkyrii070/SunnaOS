"""The editor session shared by Forge frontends."""
from .commands import BY_ID
from .loop import Event, Loop
from .settings import SettingsMixin


class Workspace(SettingsMixin):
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
        self._load_state()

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
