"""What Tempo hands to other apps: the song, or the sound of one region, dragged out or copied as a WAV.

Either is made on a thread and put on the shelf (huginn_dragout), which keeps it for a day: it isn't an export, so nothing
is left in Music. `tempo` is the Tempo object (huginn_tempo), which is big enough already.
"""
import json

import huginn_dragout
import huginn_tempo_engine as se

COPY = -1                                                         # the shelf's ticket for a copy (a drag's are 1, 2, 3…)


def drag_out(tempo, ticket: int, region: str) -> None:
    """Have the sound written for a drag: a region's, as it is in the song on its own, or with "" the whole song's."""
    if tempo._p is None or not tempo._p.get("regions"):
        tempo.drag_shelf.failed.emit(ticket, "there's nothing in the song yet.")
        return
    song, folder = json.loads(json.dumps(tempo._p)), tempo._folder
    name, start = song.get("name", "Song"), 0.0
    if region:
        only = tempo._r(region)
        if only is None:
            tempo.drag_shelf.failed.emit(ticket, "that region isn't there any more.")
            return
        name, start = f"{name} - {only.get('name') or tempo._t(only['track'])['name']}", float(only["start"])
        song["regions"] = [r for r in song["regions"] if r["id"] == region]

    def write(path: str) -> None:
        tracks = [song["regions"][0]["track"]] if region else None
        se.write_wav(path, se.render_song(song, folder, tracks=tracks, start_beats=start), 24)
    # (the number goes up with every edit: until then the same file does, so a second try starts at once)
    tempo.drag_shelf.put(ticket, f"{folder} {tempo._ver} {region}", f"{name}.wav", write)


def copy(tempo, region: str) -> None:
    """The same without a mouse: copied, to paste as a file."""
    tempo.said.emit("Getting the sound ready…", False)
    drag_out(tempo, COPY, region)


def copied(tempo, ticket: int, urls: list) -> None:
    """What the shelf has ready, when it was made for a copy."""
    if ticket == COPY:
        huginn_dragout.copy_urls(urls)
        tempo.said.emit("Copied. Paste it in a folder or another app.", False)


def not_copied(tempo, ticket: int, why: str) -> None:
    if ticket == COPY:
        tempo.said.emit(f"That can't be copied: {why}", True)
