"""Forge: language servers and diagnostics."""
from pathlib import Path
from PySide6.QtCore import Slot

from .code_languages import which
from .code_document import Doc
from .code_client import LspClient
from .workspace_fields import workspace_field


class ServersMixin:
    _comp_raw = workspace_field("_comp_raw")
    _edits_all = workspace_field("_edits_all")
    _fixes = workspace_field("_fixes")
    _foreign_said = workspace_field("_foreign_said")
    _hier = workspace_field("_hier")
    _hier_client = workspace_field("_hier_client")
    _hier_items = workspace_field("_hier_items")
    _hier_n = workspace_field("_hier_n")
    _lens_do = workspace_field("_lens_do")
    _pending = workspace_field("_pending")
    _picked = workspace_field("_picked")
    _quiet_failed = workspace_field("_quiet_failed")
    _rest = workspace_field("_rest")
    _restarts = workspace_field("_restarts")
    _client_for = workspace_field("_client_for")

    # ---------------------------------------------------------------- language servers
    def _lsp_root(self, d: Doc) -> Path:
        return self._workspace._lsp_root(d)

    def _lsp_allowed(self, root: Path) -> bool:
        return self._workspace._lsp_allowed(root)

    def _godot_ok(self, retry, root: Path) -> bool:
        return self._workspace._godot_ok(retry, root)

    def _gdscript_gone(self, client, quiet: bool) -> None:
        return self._workspace._gdscript_gone(client, quiet)

    def _helper_stopped(self, lang: str, client) -> None:
        return self._workspace._helper_stopped(lang, client)

    _lsp_open = workspace_field("_lsp_open")

    def _lsp_close(self, d: Doc) -> None:
        return self._workspace._lsp_close(d)

    def _push_changes(self) -> None:
        return self._workspace._push_changes()

    def _lint_python(self, d: Doc) -> None:
        return self._workspace._lint_python(d)


    def _lint_far(self, d: Doc) -> None:
        return self._workspace._lint_far(d)

    def _got_diagnostics(self, uri: str, items: list) -> None:
        return self._workspace._got_diagnostics(uri, items)

    @Slot(int, int, int)
    def complete(self, i: int, line: int, col: int) -> None:
        return self._workspace.complete(i, line, col)

    def _connect_languages(self, workspace):
        # Resolve these when a helper starts. The executable can change after installing tools.
        workspace.which = lambda name: which(name)
        workspace.language_client = lambda argv, root, lang: LspClient(argv, root, lang, self)
        workspace.scene_refs = self._scenes.refs
        workspace.rename_in_scenes = self._scenes.rename_in_scenes
        workspace.tests_for_lenses = lambda: self._tests
        workspace.runTestRequested.connect(lambda ids: self.runTests(ids))
        workspace._doc_edit = self._doc_edit
        workspace._unit = self._unit
        workspace._tab_width = self._tab_width
        workspace.line_text = self._line_text
        workspace.has_styler = lambda doc: getattr(doc, "styler", None) is not None
        workspace.semanticTokens.connect(self._semantic_tokens)
        workspace.lintRequested.connect(self._lint.start)
        workspace._dbg = self._dbg
        self.destroyed.connect(workspace.dispose_checks)
        workspace.completionInfo.connect(self.completionInfo.emit)
        workspace.completions.connect(self.completions.emit)
        workspace.fixesFound.connect(self.fixesFound.emit)
        workspace.hierarchyChanged.connect(self.hierarchyChanged.emit)
        workspace.highlighted.connect(self.highlighted.emit)
        workspace.hinted.connect(self.hinted.emit)
        workspace.hoverText.connect(self.hoverText.emit)
        workspace.jump.connect(self.jump.emit)
        workspace.lensed.connect(self.lensed.emit)
        workspace.peeked.connect(self.peeked.emit)
        workspace.resultsShown.connect(self.resultsShown.emit)
        workspace.selectionRanges.connect(self.selectionRanges.emit)
        workspace.signature.connect(self.signature.emit)
        workspace.textLoaded.connect(self.textLoaded.emit)

    def _line_text(self, index, line):
        doc, _ = self._qdoc(index)
        if doc is None:
            return self._workspace.saved_line(index, line)
        return doc.findBlockByNumber(line).text() if 0 <= line < doc.blockCount() else ""

    def _semantic_tokens(self, doc, spans, lines):
        styler = getattr(doc, "styler", None)
        if styler is not None:
            try:
                styler.set_semantic(spans, lines)
            except RuntimeError:  # The editor was closed while the server was answering.
                pass
