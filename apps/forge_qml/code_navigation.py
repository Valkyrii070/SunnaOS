"""Forge: code lenses, navigation, hints and folding."""
from pathlib import Path
from PySide6.QtCore import Slot
import huginn_code_more as more
import huginn_emmet as emmet

from .code_document import Doc
from forge_core.workspace import Workspace


class NavigationMixin:
    # ---------------------------------------------------------------- CodeLens: what can be done at a line

    @Slot(int)
    def codeLenses(self, i: int) -> None:
        return self._workspace.codeLenses(i)

    @Slot(str, result=str)
    def useLens(self, key: str) -> str:
        return self._workspace.useLens(key)

    @Slot(int, int, int, int)
    def highlights(self, i: int, line: int, col: int, ticket: int) -> None:
        return self._workspace.highlights(i, line, col, ticket)

    def _word_completions(self, d: Doc, line: int, col: int) -> list:
        return self._workspace._word_completions(d, line, col)

    @Slot(int, int, int)
    def definition(self, i: int, line: int, col: int) -> None:
        return self._workspace.definition(i, line, col)


    @staticmethod
    def _locations(result) -> list:
        return Workspace._locations(result)

    @Slot(int, int, int, str)
    def goTo(self, i: int, line: int, col: int, kind: str) -> None:
        return self._workspace.goTo(i, line, col, kind)

    # ---------------------------------------------------------------- peek: the definition shown where you are

    @Slot(int, int, int)
    def peek(self, i: int, line: int, col: int) -> None:
        return self._workspace.peek(i, line, col)

    # ---------------------------------------------------------------- inlay hints: what the helper adds beside the code

    @Slot(int, int, int)
    def inlayHints(self, i: int, first: int, last: int) -> None:
        return self._workspace.inlayHints(i, first, last)

    @Slot(int)
    def semantic(self, i: int) -> None:
        return self._workspace.semantic(i)

    # ---------------------------------------------------------------- folding

    def _text_doc(self, d: Doc):
        return d.styler.document() if getattr(d, "styler", None) is not None else None

    def _fold_ranges(self, d: Doc, now: bool = False) -> list:
        tab = self._tab_width(d)
        return self._far(d, "folds", lambda text: more.fold_ranges(text, tab), now)

    @Slot(int, result="QVariantList")
    def foldRanges(self, i: int) -> list:
        """[[start, end]…]: the lines that can be folded away under their first."""
        if not 0 <= i < len(self._docs) or not self.setting("editor.folding"):
            return []
        return [list(r) for r in self._fold_ranges(self._docs[i])]

    @Slot(int, result="QVariantList")
    def hiddenOf(self, i: int) -> list:
        """[[first, last]…]: the runs of lines that are folded away now, in order."""
        doc = self._text_doc(self._docs[i]) if 0 <= i < len(self._docs) else None
        out = []
        if doc is None:
            return out
        block, n, run = doc.firstBlock(), 0, None
        while block.isValid():
            if not block.isVisible():
                run = [n, n] if run is None else [run[0], n]
            elif run is not None:
                out.append(run)
                run = None
            block, n = block.next(), n + 1
        if run is not None:
            out.append(run)
        return out

    def _set_hidden(self, i: int, hide: set, show: set) -> bool:
        """Hide and show lines of tab i's text. Returns whether anything changed (and says so to the window)."""
        doc = self._text_doc(self._docs[i])
        if doc is None:
            return False
        changed = False
        for n in sorted(hide | show):
            block = doc.findBlockByNumber(n)
            want = n not in hide
            if block.isValid() and block.isVisible() != want and (n > 0 or want):
                block.setVisible(want)
                changed = True
        if changed:
            doc.markContentsDirty(0, doc.characterCount())
            self.folded.emit(i)
        return changed

    @Slot(int, int)
    def toggleFold(self, i: int, line: int) -> None:
        """Fold what's under this line, or unfold it if it is folded."""
        if not 0 <= i < len(self._docs):
            return
        run = next((r for r in self.hiddenOf(i) if r[0] == line + 1), None)
        if run:
            self._set_hidden(i, set(), set(range(run[0], run[1] + 1)))
            return
        r = more.fold_range_at(self._fold_ranges(self._docs[i], now=True), line)
        if r and self.setting("editor.folding"):
            self._set_hidden(i, set(range(r[0] + 1, r[1] + 1)), set())

    @Slot(int, int)
    def foldAt(self, i: int, line: int) -> None:
        if 0 <= i < len(self._docs) and not any(r[0] == line + 1 for r in self.hiddenOf(i)):
            self.toggleFold(i, line)

    @Slot(int, int)
    def unfoldAt(self, i: int, line: int) -> None:
        """Show a line that is folded away (with the rest of its fold), or what's folded under it."""
        if not 0 <= i < len(self._docs):
            return
        run = next((r for r in self.hiddenOf(i) if r[0] - 1 <= line <= r[1]), None)
        if run:
            self._set_hidden(i, set(), set(range(run[0], run[1] + 1)))

    @Slot(int)
    def foldAll(self, i: int) -> None:
        if 0 <= i < len(self._docs) and self.setting("editor.folding"):
            hide = set()
            for start, end in self._fold_ranges(self._docs[i], now=True):
                hide.update(range(start + 1, end + 1))
            self._set_hidden(i, hide, set())

    @Slot(int)
    def unfoldAll(self, i: int) -> None:
        if 0 <= i < len(self._docs):
            self._set_hidden(i, set(), {n for r in self.hiddenOf(i) for n in range(r[0], r[1] + 1)})

    @Slot(int)
    def checkFolds(self, i: int) -> None:
        """After the text changed: nothing stays hidden unless a line that can still be folded stands over it (text
        you can't see, with no way to bring it back, must never be)."""
        if not 0 <= i < len(self._docs):
            return
        runs = self.hiddenOf(i)
        if not runs:
            return
        starts = {start: end for start, end in self._fold_ranges(self._docs[i])}
        orphans = set()
        for first, last in runs:
            if starts.get(first - 1, -1) < last:
                orphans.update(range(first, last + 1))
        if orphans:
            self._set_hidden(i, set(), orphans)

    # ---------------------------------------------------------------- Emmet
    @Slot(int, str, result="QVariantMap")
    def emmetAt(self, i: int, before: str) -> dict:
        """Tab after an abbreviation in HTML or CSS: {back: how many characters of it to replace, body: the snippet},
        or {} when what's before the cursor isn't one."""
        if not 0 <= i < len(self._docs):
            return {}
        lang = self._docs[i].lang
        kind = "css" if lang == "CSS" else "html" if lang in ("HTML", "PHP", "Vue", "Svelte", "XML") or Path(self._docs[i].path).suffix in (".jsx", ".tsx", ".html", ".htm", ".vue") else ""
        if not kind:
            return {}
        abbr = emmet.abbreviation_before(before[-400:], kind)
        body = (emmet.expand_css(abbr) if kind == "css" else emmet.expand(abbr)) if abbr else None
        return {"back": len(abbr), "body": body} if body else {}
