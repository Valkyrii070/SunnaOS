"""Forge: build tools and editor styling."""
from PySide6.QtCore import QSizeF, Slot

from .code_languages import LANGS, which
from .code_styling import CodeStyler


class BuildMixin:
    # ---------------------------------------------------------------- build tasks and the tools they need

    def _built(self, tid: str, code: int) -> None:
        return self._workspace._built(tid, code)

    def _tools_wanted(self, what: str) -> None:
        return self._workspace._tools_wanted(what)

    @Slot(str)
    def addTools(self, name: str) -> None:
        return self._workspace.addTools(name)

    def _tools_added(self, name: str, why: str) -> None:
        return self._workspace._tools_added(name, why)


    @Slot(int, result="QVariantMap")
    def marksOf(self, i: int) -> dict:
        if not 0 <= i < len(self._docs):
            return {}
        return {str(k): v for k, v in self._docs[i].marks.items()}

    @Slot(int, result="QVariantList")
    def problemsOf(self, i: int) -> list:
        return self._docs[i].problems if 0 <= i < len(self._docs) else []

    @Slot(int)
    def setSize(self, n: int) -> None:
        return self._workspace.setSize(n)

    @Slot(bool)
    def setWrap(self, on: bool) -> None:
        return self._workspace.setWrap(on)

    @Slot(int, "QVariantMap")
    def style(self, i: int, payload) -> None:
        """Called by tab i's editor: colour its text as its language, in the theme's colours."""
        payload = dict(payload)
        doc_obj, colours = payload.get("doc"), dict(payload.get("colours") or {})
        if not 0 <= i < len(self._docs) or doc_obj is None:
            return
        d = self._docs[i]
        qdoc = doc_obj.textDocument()
        old = getattr(d, "styler", None)
        scope, rules = self._tm_scope(d.lang, d.path, d.text[:400]), self._tm_rules()
        look = (d.lang, scope, getattr(self, "_tm_gen", 0), id(rules), tuple(sorted((str(k), str(v)) for k, v in colours.items())))
        if old is not None and getattr(d, "styled", None) == look and d.qdoc is qdoc:
            try:
                if old.document() is not None:                # coloured so already: doing it again would lay a long file out again
                    return
            except RuntimeError:
                pass
        if old is not None:
            old.setDocument(None)
        d.styled = look
        d.qdoc_owner = doc_obj                                # (kept: Python's handle on the document lasts only as long as this one)
        # Colouring a line tells the document's layout, which then goes over every line after it: line by line through
        # a long file that's many seconds (20,000 lines: a minute). So the layout waits while all of it is coloured,
        # then lays the whole text out once. (Text set after this is coloured as it arrives, in one go.)
        # A long file is shown at once and coloured a slice at a time after, from the top (colouring 100,000 lines first
        # would hold the window for seconds more).
        grammar = self._grammars().tokenizer(scope) if scope else None
        # (a grammar colours some 5,000 lines a second: past a screenful or two the rest comes a slice at a time)
        lazy = len(d.text) > (60_000 if grammar else self.LAZY) or d.text.count("\n") > (1500 if grammar else 8000)
        paused = qdoc.blockCount() > 200
        if paused:
            size = qdoc.pageSize()
            qdoc.setPageSize(QSizeF(0, 0))
        d.styler = CodeStyler(qdoc, d.lang, colours, lazy=lazy, grammar=grammar, rules=rules)
        if paused:
            d.styler.rehighlight()
            qdoc.setPageSize(size)
        self._track(d, qdoc)

    LAZY = 400_000                                            # characters (or 8,000 lines): coloured after it's shown, a slice at a time

    @Slot("QVariantMap")
    def styleCell(self, payload) -> None:
        """Colour a notebook cell's text (its own small document) as a language."""
        payload = dict(payload)
        doc_obj, colours, lang = payload.get("doc"), dict(payload.get("colours") or {}), str(payload.get("lang") or "Python")
        if doc_obj is None or lang not in LANGS:
            return
        td = doc_obj.textDocument()
        key = id(td)
        stylers = self.__dict__.setdefault("_cell_stylers", {})
        old = stylers.pop(key, None)
        if old is not None:
            try:
                old.setDocument(None)
            except RuntimeError:
                pass
        scope = self._tm_scope(lang)
        stylers[key] = CodeStyler(td, lang, colours, grammar=self._grammars().tokenizer(scope) if scope else None, rules=self._tm_rules())
        td.destroyed.connect(lambda *_a, k=key: stylers.pop(k, None))

    def _connect_run(self, workspace):
        workspace.which = which
        workspace._save_first = self._save_first
        workspace._place = self._place
        workspace.terminal_sender = self._terminal_sender
        workspace.decorate = self._game.decorate
        workspace._lsp_open = self._lsp_open
        workspace._lsp_root = self._lsp_root
        workspace.launchRequested.connect(self._launch)
        workspace.crashReported.connect(self.crashCheck)
        workspace.testsRequested.connect(self.discoverTests)
        workspace.shipRefresh.connect(lambda: self._get_ship().refresh())
        workspace.deckRefresh.connect(self._decks.checkAll)
        workspace.toolsDone.connect(self._tools_done.emit)
        workspace.askTrust.connect(self.askTrust.emit)
        workspace.askDeck.connect(self.askDeck.emit)
        workspace.askShip.connect(self.askShip.emit)
        workspace.askUnreal.connect(self.askUnreal.emit)
        workspace.askStudio.connect(self.askStudio.emit)
