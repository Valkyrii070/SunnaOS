"""What Clips hands to other apps: the files in its library, dragged out of the window or copied.

The file itself goes out, only to be copied: it stays where the project knows it is. `clips` is the Clips object
(huginn_clips), which is big enough already.
"""
import os

import huginn_dragout


def _file_of(clips, media_id: str) -> str:
    return next((m["path"] for m in clips._p["media"] if m["id"] == media_id), "")


def drag_out(clips, ticket: int, media_id: str) -> None:
    clips.drag_shelf.lend(ticket, _file_of(clips, media_id))


def copy(clips, media_id: str) -> None:
    path = _file_of(clips, media_id)
    if not os.path.isfile(path):
        clips.said.emit("Click something in the library first, then copy it." if not path else "That file is missing, so it can't be copied.", True)
        return
    huginn_dragout.copy_file(path)
    clips.said.emit(f"Copied “{os.path.basename(path)}”. Paste it in a folder or another app.", False)
