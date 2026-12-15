"""An independently versioned surface with deliberately delayed change reports."""
from forge_core.editor_api import ordered_edits
from forge_core.text_units import from16, u16


class StandIn:
    def __init__(self):
        self.pending = []
        self.calls = []
        self.paused = False

    def attach(self, doc_id, text, version):
        self.id = doc_id
        self.set_text(doc_id, text, version, False)

    def detach(self, doc_id):
        self.calls.append(("detach", doc_id))
        self.pending.clear()

    def set_text(self, doc_id, text, version, keep_undo):
        self.text, self.version = text, version
        self.pending.clear()
        self.calls.append(("set_text", version, keep_undo))

    def type(self, changes):
        self.pending.append((self.version, changes))
        self.version += 1
        for a, b, insert in changes:
            self.text = self.text[:from16(self.text, a)] + insert + self.text[from16(self.text, b):]
        if not self.paused:
            self.deliver()

    def deliver(self):
        while self.pending:
            base, changes = self.pending.pop(0)
            size = None if self.pending else u16(self.text, len(self.text))
            self.editor.surface_changed(self.id, base, changes, length16=size)

    def apply_edits(self, doc_id, edits, base_version, one_step=True):
        self.calls.append(("apply", base_version, one_step))
        if base_version != self.version:
            return False
        ordered = ordered_edits(edits, u16(self.text, len(self.text)))
        if ordered is None:
            return False
        if ordered:
            self.type(ordered)
        return True

    def snapshot(self, doc_id, then):
        self.calls.append(("snapshot", self.version))
        self.pending.clear()
        then(self.text, self.version)

    def flush(self, doc_id, then):
        self.calls.append(("flush", self.version))
        self.deliver()
        then(self.version)

    def set_diagnostics(self, doc_id, items):
        self.calls.append(("diagnostics", items))

    def set_marks(self, doc_id, kind, lines):
        self.calls.append(("marks", kind, lines))

    def set_decorations(self, doc_id, layer, spans):
        self.calls.append(("decorations", layer, spans))

    def reveal(self, doc_id, at16, select_to16=None):
        self.calls.append(("reveal", at16, select_to16))

    def run_command(self, doc_id, name, args):
        self.calls.append(("command", name, args))
