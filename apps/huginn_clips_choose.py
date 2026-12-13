"""What Clips asks for in the desktop's Open window: footage, captions and looks (LUTs), and the check of a file chosen there.

It may come from anyone, so it's read with huginn_dropin: an ordinary file of this computer, of a sensible size. (Footage is
looked at by Clips itself, as when it's dropped on the window.)
"""
import re

import huginn_dropin

MOST_CAPTIONS = 16 << 20                                          # bytes: far more than a long film has
MOST_LOOK = 64 << 20
LOOK_SIZES = range(2, 129)                                        # how fine a look may be, in steps a side
_SIZE = re.compile(rb"^\s*LUT_3D_SIZE\s+(\d{1,4})\s*$", re.M)


def kind(name: str, endings) -> list:
    """A row for Picker: the endings as patterns, in small and in capital letters (the window tells them apart)."""
    return [name, " ".join(f"*{e}" for e in (*endings, *(e.upper() for e in endings)))]


def captions_text(path: str) -> str:
    """The words in a captions file. ValueError (Refused) or OSError when it isn't one to read."""
    return huginn_dropin.read_file(path, MOST_CAPTIONS).decode("utf-8", errors="replace")


def why_not_a_look(path: str) -> str:
    """"" when the file is a look Clips can use, else why not: a damaged one would make the whole picture fail."""
    name = huginn_dropin.shown_name(path)
    try:
        data = huginn_dropin.read_file(path, MOST_LOOK)
    except huginn_dropin.Refused as err:
        return str(err)
    size = _SIZE.search(data)
    if not size or int(size[1]) not in LOOK_SIZES:
        return f"“{name}” isn't a look Clips can use (a 3D .cube file)."
    rows = sum(1 for line in data.splitlines() if line.strip()[:1] in b"-.0123456789" and line.strip())
    if rows < int(size[1]) ** 3:
        return f"“{name}” is damaged: part of it is missing."
    return ""
