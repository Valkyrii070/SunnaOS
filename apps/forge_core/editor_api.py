"""One versioned conversation per open editor. Only the surface owns Undo."""
import logging
from collections.abc import Callable
from typing import Protocol

from .document import Document
from .loop import Event
from .text_units import u16

Change = tuple[int, int, str]
CHANGED = "The file changed while Forge was working. Nothing was replaced."


def ordered_edits(edits, length16):
    """Check one shared base before touching Undo. Adjacent ranges may meet."""
    ordered = sorted(edits, key=lambda edit: (edit[0], edit[1]), reverse=True)
    limit = length16
    for start, end, _ in ordered:
        if not 0 <= start <= end <= limit:
            return None
        # Work backwards so replacing a later range cannot move an earlier one.
        limit = start
    return ordered


class TextSurface(Protocol):
    def attach(self, doc_id: str, text: str, version: int) -> None: ...
    def detach(self, doc_id: str) -> None: ...
    def set_text(self, doc_id: str, text: str, version: int, keep_undo: bool) -> None: ...
    def apply_edits(self, doc_id: str, edits: list[Change], base_version: int, one_step: bool = True) -> bool: ...
    def flush(self, doc_id: str, then: Callable[[int], None]) -> None: ...
    def snapshot(self, doc_id: str, then: Callable[[str, int], None]) -> None: ...
    def set_diagnostics(self, doc_id, items) -> None: ...
    def set_marks(self, doc_id, kind, lines) -> None: ...
    def set_decorations(self, doc_id, layer, spans) -> None: ...
    def reveal(self, doc_id, at16, select_to16=None) -> None: ...
    def run_command(self, doc_id, name, args) -> None: ...


class Editor:
    """Surface callbacks arrive on the owner's loop, synchronously for Qt."""

    def __init__(self, doc: Document, surface: TextSurface):
        self.doc = doc
        # A tab can be renamed or saved under another path without reattaching.
        self.id = str(id(doc))
        self.surface = surface
        self.cursors = Event()
        self.gutter = Event()
        self.wants = Event()
        self.said = Event()
        self.attached = False

    def attach(self):
        self.doc.editor = self
        self.attached = True
        self.surface.attach(self.id, self.doc.text, self.doc.version)

    def detach(self):
        if self.attached:
            self.attached = False
            self.doc.editor = None
            self.surface.detach(self.id)

    def _current(self, doc_id):
        return self.attached and doc_id == self.id

    def surface_cursors(self, doc_id, selections):
        if self._current(doc_id):
            self.cursors.emit(selections)

    def surface_gutter_click(self, doc_id, line, kind):
        if self._current(doc_id):
            self.gutter.emit(line, kind)

    def surface_wants(self, doc_id, what, at16, req_id):
        if self._current(doc_id):
            self.wants.emit(what, at16, req_id)

    def surface_changed(self, doc_id, base_version, changes, *, length16=None):
        if not self._current(doc_id) or getattr(self.doc, "cut", False):
            return
        if not self.doc.apply_changes(base_version, changes):
            self.resync()
        elif length16 is not None and self.doc.length16 != length16:
            self.resync()

    def resync(self, then=None):
        """Recover the authoritative text without sending the snapshot back as an edit."""
        def received(text, version):
            if not self.attached:
                return
            logging.getLogger(__name__).warning("Resynchronising Forge editor %s at version %s", self.id, version)
            self.doc.replace_snapshot(text, version)
            if then:
                then(version)

        self.surface.snapshot(self.id, received)

    def flush(self, then):
        def flushed(version):
            if not self.attached:
                return
            if version != self.doc.version:
                self.resync(then)
            else:
                then(version)

        self.surface.flush(self.id, flushed)

    def apply(self, edits, base_version, *, retry=None, one_step=True):
        """A retry must compute fresh edits after pending typing has reached the copy."""
        if not self.attached or getattr(self.doc, "cut", False):
            self.said.emit(CHANGED, True)
            return False
        if base_version == self.doc.version and self.surface.apply_edits(self.id, edits, base_version, one_step):
            return True
        if retry is not None:
            self.flush(retry)
        else:
            self.said.emit(CHANGED, True)
        return False


def submit(doc, edits, *, qt_offsets=False, join=False, retry=None):
    """None means no surface. False means refusal and must never fall back to writing the copy."""
    editor = getattr(doc, "editor", None)
    if editor is None:
        return None
    if qt_offsets or not doc.astral:
        changes = [(int(a), int(b), text) for a, b, text in edits]
    else:
        changes = [(u16(doc.text, a), u16(doc.text, b), text) for a, b, text in edits]
    return editor.apply(changes, doc.version, retry=retry, one_step=not join)


def after_reports(docs, then):
    """Check a multi-file reply only after all affected editors have caught up."""
    pending = {doc.editor for doc in docs if getattr(doc, "editor", None)}
    if not pending:
        then()
        return

    def ready(editor):
        pending.remove(editor)
        if not pending:
            then()

    for editor in list(pending):
        editor.flush(lambda version, editor=editor: ready(editor))
