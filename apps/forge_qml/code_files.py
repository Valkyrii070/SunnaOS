"""Forge: new files and numeric conversions."""
from pathlib import Path


def make_new(folder: Path, first: str, text: str = "", pattern: str = "{stem}-{n}{ext}") -> Path:
    """A new file that wasn't there: made with O_EXCL, so a file that appears meanwhile is never written over; the
    next free name (stem-2.ext …) if it's taken."""
    stem, ext = (first, "") if "." not in first else (first.rsplit(".", 1)[0], "." + first.rsplit(".", 1)[1])
    for n in range(1, 1000):
        path = folder / (first if n == 1 else pattern.format(stem=stem, n=n, ext=ext))
        try:
            with open(path, "x", encoding="utf-8") as f:
                f.write(text)
            return path
        except FileExistsError:
            continue
    raise FileExistsError(f"no free name for {first}")


def as_float(v, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def as_int(v, default: int = 0) -> int:
    """A number git printed, or the default when what came isn't one (a damaged repository, a stand-in git)."""
    try:
        return int(v)
    except (TypeError, ValueError):
        return default
