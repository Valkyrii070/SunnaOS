"""Reading what's packed inside a file someone else made, without trusting what the file says about itself.

A zip says how big each part is, and a small file can say anything: read whole, a part that claims 100 bytes can fill the
memory. Here what is unpacked is counted as it comes out, and it stops at the limit.

    with huginn_unpack.open_zip(path) as z:
        data = huginn_unpack.unpacked_part(z, "content.xml", 16 << 20)      # TooBig when it's more

A PNG can hold words (a camera's notes, a program's) and those can be packed again: 400 KB of them took the picture's reader
900 MB. without_words and read_png leave them out; a picture has no use for them.

Standard library only, as the office readers, Easel and Files all use it.
"""
import io
import zipfile

MOST_LIST = 8 << 20           # bytes of a zip's list of what's in it: some 100,000 names. In memory each takes many times that
BESIDES_PIXELS = 17 << 20     # in a PNG: a colour profile, and small things
PNG = b"\x89PNG\r\n\x1a\n"
WORDS = (b"tEXt", b"zTXt", b"iTXt")
MOVING = b"fdAT"              # the further pictures of a moving PNG, which Qt doesn't read either


class TooBig(ValueError):
    """It unpacks to more than may be taken, or can't be stopped in time. str() is for the person."""


# ---------------------------------------------------------------- zips
def open_zip(path) -> zipfile.ZipFile:
    """A zip to read, if its list isn't there to fill the memory: all of it is read as the zip is opened."""
    with open(path, "rb") as f:
        # zipfile's own search for the list's size, as this has to find the very one that zipfile will believe
        end = zipfile._EndRecData(f)
    if end and end[zipfile._ECD_SIZE] > MOST_LIST:
        raise TooBig("There are more parts in this file than can be opened.")
    return zipfile.ZipFile(path)


def unpacked_part(z: zipfile.ZipFile, name: str, most: int) -> bytes:
    """A part of a zip, if it unpacks to at most `most` bytes. No more than that is ever unpacked, whatever it claims."""
    data = start_of(z, name, most + 1)
    if len(data) > most:
        raise TooBig(f"“{name}” in this file unpacks to more than can be opened.")
    return data


def start_of(z: zipfile.ZipFile, name: str, count: int) -> bytes:
    """The first `count` bytes of a part."""
    info = z.getinfo(name)
    if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):        # (the other kinds can't be stopped half way)
        raise TooBig("This file is packed in a way that can't be read safely.")
    with z.open(info) as part:
        return part.read(count)


# ---------------------------------------------------------------- PNGs
def png_size(head: bytes):
    """(width, height) from the start of a PNG (its IHDR), or None when it isn't one."""
    if len(head) >= 24 and head[:8] == PNG and head[12:16] == b"IHDR":
        return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
    return None


def png_limit(w: int, h: int) -> int:
    """How many bytes the PNG of a picture this big can need: pixels that can't be packed at all, at 16 bits a colour."""
    pixels = h * (1 + w * 8)
    return pixels + pixels // 100 + BESIDES_PIXELS


def read_png(f, size: int, most: int) -> bytes:
    """The PNG in the open file `f`, which is `size` bytes long, without its words: at most `most` bytes of it. TooBig when
    it's more, or chopped into more pieces than any program makes, which would take minutes to go through."""
    kept, total = [f.read(8)], 8
    for _piece in range(size // 1024 + 10_000):
        head = f.read(8)                                          # (a piece: its length, its kind, what's in it, a checksum)
        if len(head) < 8:
            return b"".join([*kept, head])
        rest = int.from_bytes(head[:4], "big") + 4
        if head[4:] in WORDS or head[4:] == MOVING:
            f.seek(rest, io.SEEK_CUR)
            continue
        total += 8 + rest
        if total > most and f.tell() + rest <= size:              # (one that says more than is there: a file cut short)
            raise TooBig("This picture's file is far bigger than the picture.")
        kept += [head, f.read(min(rest, most))]
    raise TooBig("This picture is in more pieces than can be read.")


def without_words(png: bytes) -> bytes:
    """read_png for one that's in memory already. Empty when it can't be taken."""
    if not png.startswith(PNG) or not any(kind in png for kind in WORDS):
        return png
    try:
        return read_png(io.BytesIO(png), len(png), len(png))
    except TooBig:
        return b""
