"""Translate Qt's synchronous UTF-16 changes into Forge editor reports."""
from PySide6.QtGui import QTextCursor

from forge_core.editor_api import ordered_edits
from forge_core.loop import Event


def raw_text(document):
    # toPlainText would silently turn non-breaking spaces into ordinary ones.
    return document.toRawText().replace("\u2029", "\n")


class QtTextSurface:
    def __init__(self, document, owner=None):
        self.document = document
        # The QQuickTextDocument wrapper owns the lifetime of its Python handle.
        self.owner = owner
        self.unsynced = False
        self.presentation = Event()
        self.id = None

    def attach(self, doc_id, text, version):
        self.id = doc_id
        self.document.documentLayout()  # A standalone QTextDocument needs layout for contentsChange.
        self.document.contentsChange.connect(self.contents_changed)
        self.document.destroyed.connect(self._deleted)
        self.set_text(doc_id, text, version, False)

    def _deleted(self):
        self.document = None
        self.editor.detach()

    def detach(self, doc_id):
        if self.id != doc_id:
            return
        self.id = None
        if self.document is not None:
            try:
                self.document.contentsChange.disconnect(self.contents_changed)
                self.document.destroyed.disconnect(self._deleted)
            except (RuntimeError, TypeError):
                pass
        self.document = self.owner = None

    def set_text(self, doc_id, text, version, keep_undo):
        if doc_id != self.id:
            return
        self.version = version
        self.unsynced = True
        self.target = None
        if getattr(self.editor.doc, "cut", False):
            return
        try:
            if raw_text(self.document) == text:
                self.unsynced = False
                return
            if keep_undo:
                cursor = QTextCursor(self.document)
                cursor.select(QTextCursor.Document)
                cursor.insertText(text)
            elif self.owner is not None:
                # Code.qml assigns edit.text after restyle. Ignore the intervening
                # removal, including when an editor is reused for another tab.
                self.target = text
                return
            else:
                self.document.setPlainText(text)
            self.unsynced = False
        except RuntimeError:
            self.editor.detach()

    def contents_changed(self, at, removed, added):
        doc = self.editor.doc
        if self.id is None or getattr(doc, "cut", False):
            return
        try:
            if self.unsynced:
                if self.owner is not None and raw_text(self.document) == self.target:
                    self.unsynced = False
                    self.target = None
                return
            length = self.document.characterCount() - 1
            if removed < 0 or (at == 0 and removed >= doc.length16):
                # Qt sometimes includes the final paragraph marker. Never splice
                # those counts into the copy or count a rehighlight as an edit.
                if raw_text(self.document) != doc.text:
                    self.version += 1
                    self.editor.resync()
                return
            cursor = QTextCursor(self.document)
            cursor.setPosition(at)
            cursor.setPosition(min(at + added, length), QTextCursor.KeepAnchor)
            inserted = cursor.selectedText().replace("\u2029", "\n")
            end = at + removed
            if length == doc.length16 and inserted == doc.text[doc.python_index(at):doc.python_index(end)]:
                return
            base = self.version
            self.version += 1
            self.editor.surface_changed(self.id, base, [(at, end, inserted)], length16=length)
        except RuntimeError:
            self.editor.detach()

    def apply_edits(self, doc_id, edits, base_version, one_step=True):
        if doc_id != self.id or base_version != self.version or self.unsynced or getattr(self.editor.doc, "cut", False):
            return False
        try:
            ordered = ordered_edits(edits, self.document.characterCount() - 1)
            if ordered is None:
                return False
            cursor = QTextCursor(self.document)
            if one_step:
                cursor.beginEditBlock()
            else:
                cursor.joinPreviousEditBlock()
            try:
                for start, end, text in ordered:
                    cursor.setPosition(start)
                    cursor.setPosition(end, QTextCursor.KeepAnchor)
                    cursor.insertText(text)
            finally:
                cursor.endEditBlock()
            return True
        except RuntimeError:
            self.editor.detach()
            return False

    def flush(self, doc_id, then):
        if doc_id == self.id:
            then(self.version)

    def snapshot(self, doc_id, then):
        if doc_id == self.id:
            try:
                text = raw_text(self.document)
            except RuntimeError:
                self.editor.detach()
                return
            then(text, self.version)

    # The frozen QML page still pulls these from Code. Keep presentation requests
    # separate from text changes so they cannot advance the document revision.
    def set_diagnostics(self, doc_id, items):
        self.presentation.emit(doc_id, "diagnostics", items)

    def set_marks(self, doc_id, kind, lines):
        self.presentation.emit(doc_id, "marks", kind, lines)

    def set_decorations(self, doc_id, layer, spans):
        self.presentation.emit(doc_id, "decorations", layer, spans)

    def reveal(self, doc_id, at16, select_to16=None):
        self.presentation.emit(doc_id, "reveal", at16, select_to16)

    def run_command(self, doc_id, name, args):
        self.presentation.emit(doc_id, "command", name, args)
