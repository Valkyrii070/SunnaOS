"""Forge: build tools and editor styling."""
import threading
from PySide6.QtCore import QSizeF, Slot
from forge_core import build as hb

from .code_languages import LANGS
from .code_styling import CodeStyler


class BuildMixin:
    # ---------------------------------------------------------------- build tasks and the tools they need

    def _built(self, tid: str, code: int) -> None:
        """A task finished: what it made may be new files, and a fresh compile_commands.json is what clangd reads."""
        self._files_cache = None
        self._soon.start()
        if code != 0 and self._build.task_group() == "run" and not self._build.was_stopped():
            self.crashCheck(self._build.output())             # the game crashed: a crash report, and Forge at its line
        waiting, self._after_build = getattr(self, "_after_build", None), None
        if waiting and waiting[0] == tid:
            if code == 0:
                self._launch(waiting[1])
            else:
                self.said.emit("The task before debugging failed, so the debugger wasn't started.", True)
        if code == 0 and tid in ("ue:clangd", "cmake:configure", "cmake:build") and self._root:
            made = next((p for p in (self._root / "compile_commands.json", self._root / "build" / "compile_commands.json") if p.is_file()), None)
            link = self._root / "compile_commands.json"
            if made and made != link and not link.exists():
                try:
                    link.symlink_to(made.relative_to(self._root))        # (clangd looks beside the sources)
                except OSError:
                    pass
            for lang in ("C", "C++"):
                c = self._servers.pop((self._root, lang), None)          # start clangd again so it reads the new list
                if c and c.alive:
                    c.proc.kill()
            for d in self._docs:
                if d.lang in ("C", "C++"):
                    self._lsp_open(d)

    def _tools_wanted(self, what: str) -> None:
        if what == "unreal":
            self.askUnreal.emit()
        elif what == "ship":
            self._get_ship().refresh()
            self.askShip.emit()
        elif what == "deck":
            self._decks.checkAll()
            self.askDeck.emit()
        elif what == "studio":
            self._studio.reopen()
            self.askStudio.emit()
        else:
            self.addTools(what)

    @Slot(str)
    def addTools(self, name: str) -> None:
        """Put in one of the tool packs a game project needs (huginn_build.TOOL_PACKS)."""
        pack = hb.TOOL_PACKS.get(name)
        adding = getattr(self, "_adding", set())
        if not pack or self._demo or name in adding:
            return
        self._adding = adding | {name}
        self._changed()
        self.said.emit(f"Adding {name}…" + (" The system may ask for your password." if pack.get("apt") else " This comes from Flathub and can take a few minutes."), False)

        def work():
            self._tools_done.emit(name, hb.install_pack(pack, self._installed))
        threading.Thread(target=work, daemon=True).start()

    def _tools_added(self, name: str, why: str) -> None:
        self._adding = getattr(self, "_adding", set()) - {name}
        self._servers = {k: v for k, v in self._servers.items() if v is not None}        # helpers that weren't there may be now
        self._build.refresh()
        self._changed()
        self.said.emit(why or f"{name} is ready.", bool(why))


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
        self._set_user("editor.fontSize", max(9, min(32, n)))
        self._keep()
        self._changed()

    @Slot(bool)
    def setWrap(self, on: bool) -> None:
        self._set_user("editor.wordWrap", "on" if on else "off")
        self._keep()
        self._changed()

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
