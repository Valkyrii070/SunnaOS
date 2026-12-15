"""A versioned copy of an open file. All editor coordinates are UTF-16 units."""
import re
from bisect import bisect_right
from time import monotonic

from .file_content import FileContent
from .loop import Event
from .text_units import u16

ASTRAL = re.compile("[\U00010000-\U0010ffff]")
NEWLINE = re.compile("\n")


def _positions(text):
    # Each pair's second unit is the position that cannot separate two characters.
    pairs = [m.start() + n + 1 for n, m in enumerate(ASTRAL.finditer(text))] if not text.isascii() else []
    starts = [m.end() for m in NEWLINE.finditer(text)]
    if pairs:
        # Both lists are in Python units until we account for earlier pairs.
        count = 0
        for i, start in enumerate(starts):
            while count < len(pairs) and pairs[count] <= start + count:
                count += 1
            starts[i] += count
    return starts, pairs


def _splice(index, start, end, inserted, delta):
    # The markers at start belong to the prefix. Advance only the surviving suffix.
    left = bisect_right(index, start)
    right = bisect_right(index, end)
    replacement = [start + pos for pos in inserted]
    if delta:
        replacement.extend(pos + delta for pos in index[right:])
        index[left:] = replacement
    else:
        index[left:right] = replacement


class Document(FileContent):
    def __init__(self, path):
        super().__init__(path)
        self.editor = None
        self.changed = Event()
        self.shifts = []
        self.was_dirty = False
        self.saved_version = self.version

    @property
    def text(self):
        return self._text

    @text.setter
    def text(self, text):
        self._text = text
        self._starts = None
        self.astral = not text.isascii() and bool(ASTRAL.search(text))

    def _loaded(self, text):
        if self.editor:
            # Reload is a whole replacement. QML will take the text after restyle.
            self.editor.surface.set_text(self.editor.id, text, self.version, False)
        super()._loaded(text)
        self.saved_version = self.version

    def flush(self, then):
        """Run the continuation only once all earlier editor changes are in the copy."""
        if self.editor:
            self.editor.flush(then)
        else:
            then(self.version)

    def _index(self):
        if self._starts is None:
            starts, self._pairs = _positions(self._text)
            self._starts = [0] + starts

    @property
    def length16(self):
        if not self.astral:
            return len(self._text)
        self._index()
        return len(self._text) + len(self._pairs)

    def python_index(self, at16):
        if not self.astral:
            return at16
        self._index()
        return at16 - bisect_right(self._pairs, at16)

    def line_col(self, at16):
        self._index()
        at16 = min(max(0, at16), self.length16)
        line = bisect_right(self._starts, at16) - 1
        return line, at16 - self._starts[line]

    def _bounds(self, line):
        self._index()
        line = min(max(0, line), len(self._starts) - 1)
        end = self._starts[line + 1] - 1 if line + 1 < len(self._starts) else self.length16
        return self._starts[line], end

    def offset(self, line, col16):
        start, end = self._bounds(line)
        return min(end, start + max(0, col16))

    def line_span(self, at16):
        return self._bounds(self.line_col(at16)[0])

    def replace_snapshot(self, text, version):
        """Install the surface's version, preserving the actual edit range for marks."""
        if self.text == text:
            self.version = version
            return
        start, removed, inserted = changed_span(self.text, text)
        a = u16(self.text, start) if self.astral else start
        b = a + (u16(removed, len(removed)) if self.astral else len(removed))
        self._apply([(a, b, inserted)], version)

    def apply_changes(self, base_version, changes):
        """Apply a sequential batch with one shared revision and one notification."""
        if base_version != self.version:
            return False
        if not changes:
            return True
        self._index()
        # Validate every range before committing any part of a malformed batch.
        length = self.length16
        for start, end, inserted in changes:
            if not 0 <= start <= end <= length:
                return False
            length += len(inserted) - (end - start)
            if not inserted.isascii():
                length += sum(1 for _ in ASTRAL.finditer(inserted))
        self._apply(changes, self.version + 1)
        return True

    def _apply(self, changes, version):
        self._index()
        self.was_dirty = self.dirty
        self.shifts = []
        for start, end, inserted in changes:
            a, b = self.python_index(start), self.python_index(end)
            removed = self._text[a:b]
            starts, pairs = _positions(inserted)
            delta = len(starts) - removed.count("\n")
            if delta:
                line, col = self.line_col(start)
                if col == 0 and (inserted.endswith("\n") or removed.endswith("\n")):
                    line -= 1
                self.shifts.append((line, delta))
            size = len(inserted) + len(pairs) - (end - start)
            _splice(self._starts, start, end, starts, size)
            _splice(self._pairs, start, end, pairs, size)
            self.astral = bool(self._pairs)
            self._text = self._text[:a] + inserted + self._text[b:]
        self.version = version
        self.changed_at = monotonic()
        self.changed.emit(self, self.version, changes)


def changed_span(old: str, new: str) -> tuple:
    """Where two texts differ: (start, what was there, what is there now), the same start and end left out."""
    n = min(len(old), len(new))
    lo, hi = 0, n
    while lo < hi:                                        # (halving: a few big comparisons, not one per character)
        mid = (lo + hi + 1) // 2
        if old[:mid] == new[:mid]:
            lo = mid
        else:
            hi = mid - 1
    at = lo
    lo, hi = 0, n - at
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if old[len(old) - mid:] == new[len(new) - mid:]:
            lo = mid
        else:
            hi = mid - 1
    return at, old[at:len(old) - lo], new[at:len(new) - lo]
