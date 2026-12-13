"""Pictures dropped on Writer's window: they go into the document, where the cursor is.

huginn_dropin reads them on a thread and takes only what's sound. The document keeps the picture itself, not where the file
was. All that come at once are one step of Undo.

These are functions on the Writer object (huginn_writer), which is big enough already.
"""
from PySide6.QtGui import QTextCursor, QTextImageFormat

import huginn_dropin


def put_in(writer, position: int, paths: list) -> None:
    """Put these picture files in at `position`."""
    cursor = writer._cursor(position, position)                   # (it moves along with what's typed before it)
    another = []                                                  # filled when another document comes into the editor

    def left() -> None:
        another.append(True)

    def put(pictures: list, problems: list) -> None:
        writer.loaded.disconnect(left)
        if another:
            problems = ["That document was closed before the picture could be put in."]
        elif pictures:
            cursor.beginEditBlock()
            for picture in pictures:
                place(writer, cursor, *picture)
            cursor.endEditBlock()
        if problems:
            writer.failed.emit(huginn_dropin.in_a_few_words(problems))
    writer.loaded.connect(left)
    huginn_dropin.read_for_document(writer, paths, put)


def place(writer, cursor: QTextCursor, uri: str, width: int, height: int) -> None:
    """One picture at the cursor, as wide as the text at most."""
    scale = min(1.0, writer.text_width() / max(1, width))
    picture = QTextImageFormat()
    picture.setName(uri)
    picture.setWidth(round(width * scale))
    picture.setHeight(round(height * scale))
    cursor.insertImage(picture)
