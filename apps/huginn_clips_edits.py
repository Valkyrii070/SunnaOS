"""A picture of Clips' library edited in Easel, or a sound in Tempo, and its new version used in the film.

huginn_handoff does the work between the two apps. Here is what it means for a project: a library item (m3) shows another file
from now on, everywhere it's used, in one step of Undo. New versions are kept beside what other apps lent (lent_media_folder),
so they go on working when the project is renamed or copied. An item remembers the files it had before in "was".

`clips` is the Clips object (huginn_clips), which is big enough already.
"""
import weakref
from pathlib import Path

import huginn_clips as hc
import huginn_handoff

APP_FOR = {"image": "easel", "audio": "tempo"}                    # which app edits which kind of library item


def make(clips) -> huginn_handoff.Handoff:
    me = weakref.ref(clips)                                       # (Clips must be freed where it's let go of: see its engine)
    handoff = huginn_handoff.Handoff(clips, hc.STORE / "edits", lambda: me()._file.parent, hc.lent_media_folder(), look=hc.probe,
                                     least=lambda item: _item(me(), item).get("duration", 0.0))      # (no clip may reach past a sound's end)
    handoff.came.connect(lambda item, path, info, family: _came(me(), item, path, info, family))
    handoff.said.connect(clips.said)
    handoff.changed.connect(clips.changed)
    return handoff


def _item(clips, media_id: str) -> dict:
    return next((m for m in clips._root.get("media", []) if m["id"] == media_id), {})


def arrive(clips) -> None:
    """A project is open: what was being edited for it goes on. Not in a second window of it: the first one has them."""
    if not clips._demo and not clips._opened_elsewhere:
        clips._handoff.arrive()


def begin(clips, media_id: str) -> None:
    item = _item(clips, media_id)
    app = APP_FOR.get(item.get("kind"))
    if clips._demo or not app:
        return
    title = huginn_handoff.APPS[app].title
    if hc.missing(item):
        clips.said.emit(f"That file is missing, so it can't be opened in {title}.", True)
        return
    if clips._opened_elsewhere:
        clips.said.emit(f"This project is open in another window. Open it in {title} from there.", True)
        return
    clips._flush()
    clips._handoff.begin(media_id, app, item["path"], item.get("name", ""), _before(item))


def editing(clips, item: dict) -> str:
    """The app a library item is open in now, or ""."""
    return clips._handoff.editing(item["id"], item.get("path", "")) if not clips._demo else ""


def _before(item: dict) -> list:
    was = item.get("was")
    return [path for path in was if isinstance(path, str)] if isinstance(was, list) else []


def _came(clips, media_id: str, path: str, info: dict, family: list) -> None:
    title = huginn_handoff.APPS[APP_FOR[info["kind"]]].title
    if _item(clips, media_id).get("path") not in family:          # taken out of the film, or the name is another's by now
        clips.said.emit(f"What was saved in {title} isn't in this film any more. It's kept as {Path(path).name} in Videos/Clips/Media.", False)
        return
    clips._before()
    item = _item(clips, media_id)
    item.update(info, path=path, size=hc.file_size(path), was=family[:-1])
    clips._refresh_media()
    clips._keep()
    clips.said.emit(f"“{item['name']}” is now as you saved it in {title}. Undo brings the last one back.", False)
