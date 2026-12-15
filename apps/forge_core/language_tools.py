"""Workspace connections for the language server and document controller."""
from .loop import Event
from .lsp import LspClient
from .lsp_servers import LanguageServersMixin
from .lsp_completion import LanguageCompletionMixin
from .lsp_history import LanguageHistoryMixin
from .lsp_actions import LanguageActionsMixin
from .lsp_edits import LanguageEditsMixin
from .lsp_navigation import LanguageNavigationMixin


class LanguageTools(
        LanguageServersMixin,
        LanguageCompletionMixin,
        LanguageHistoryMixin,
        LanguageActionsMixin,
        LanguageEditsMixin,
        LanguageNavigationMixin):
    def _init_languages(self):
        self._checks = set()
        self._dbg = None
        self.fileClosing.connect(self._lsp_close)
        self.fileOpened.connect(self._lsp_open)
        self.serversClosed.connect(self._close_servers)
        self.semanticTokens = Event()
        self.lintRequested = Event()
        self.runTestRequested = Event()
        self.completionInfo = Event()
        self.completions = Event()
        self.fixesFound = Event()
        self.hierarchyChanged = Event()
        self.highlighted = Event()
        self.hinted = Event()
        self.hoverText = Event()
        self.jump = Event()
        self.lensed = Event()
        self.peeked = Event()
        self.resultsShown = Event()
        self.selectionRanges = Event()
        self.signature = Event()
        self.textLoaded = Event()

    def has_styler(self, doc):
        return True

    def language_client(self, argv, root, language):
        return LspClient(self.loop, argv, root, language)

    def dispose_checks(self):
        for check in list(self._checks):
            check.dispose()
        self._checks.clear()

    def _close_servers(self):
        for server in list(self._servers.values()):
            if server:
                server.stop()
        self._servers = {}
        self.dispose_checks()

    def saved_line(self, index, line):
        lines = self._docs[index].text.split("\n")
        return lines[line] if 0 <= line < len(lines) else ""

    def line_text(self, index, line):
        return self.saved_line(index, line)

    def _doc_edit(self, doc, edits):
        # Without an attached editor, apply_edits changes the text buffer directly.
        return False

    def _tab_width(self, doc):
        return self.setting("editor.tabSize", doc)

    def _unit(self, doc):
        return " " * self._tab_width(doc) if self.setting("editor.insertSpaces", doc) else "\t"

    def tests_for_lenses(self):
        return []

    def scene_refs(self, path, name):
        return []

    def rename_in_scenes(self, path, old, new):
        return 0
