"""Forge: the minimap image provider."""
import re
from typing import TYPE_CHECKING
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtQuick import QQuickImageProvider

from .code_languages import LANGS

if TYPE_CHECKING:
    from .code import Code


class MinimapProvider(QQuickImageProvider):
    """image://minimap/<tab>/<version>: the whole file drawn small, a line every two pixels, words as little bars,
    comments and strings in their own colours: for seeing where you are in a long file."""

    def __init__(self, code: "Code"):
        super().__init__(QQuickImageProvider.ImageType.Image)
        self.code = code

    def requestImage(self, ident, size, requested):
        try:
            i = int(ident.split("/")[0])
            d = self.code._docs[i]
        except (ValueError, IndexError):
            return QImage(1, 1, QImage.Format.Format_ARGB32_Premultiplied)
        lines = d.text.split("\n")
        lines = lines[::max(1, -(-len(lines) // 3000))]          # (a long file: every so many lines, so the whole of it is there)
        w, step = 120, 2
        img = QImage(w, max(2, len(lines) * step), QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(0)
        info = LANGS.get(d.lang)
        comment = info[1] if info else ""
        plain, faint, green, orange = QColor(170, 176, 190, 150), QColor(170, 176, 190, 90), QColor(110, 190, 120, 170), QColor(230, 160, 90, 170)
        p = QPainter(img)
        for n, line in enumerate(lines):
            text = line.expandtabs(4)
            stripped = text.lstrip()
            if not stripped:
                continue
            ink = green if comment and stripped.startswith(comment) else plain
            x = len(text) - len(stripped)
            for m in re.finditer(r"\S+", text[:w]):
                word = m.group()
                c = orange if word[:1] in "\"'`" else ink if ink is green or not word[:1].isalpha() or len(word) > 2 else faint
                p.fillRect(m.start(), n * step, len(word), step - 1 if step > 1 else 1, c)
            del x
        p.end()
        if size is not None:
            size.setWidth(img.width())
            size.setHeight(img.height())
        return img
