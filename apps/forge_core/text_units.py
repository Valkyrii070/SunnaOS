"""Conversion between Python string indices and editor UTF-16 offsets."""


def u16(text: str, offset: int) -> int:
    """A character offset as Qt counts it (UTF-16: characters past U+FFFF are two)."""
    if text.isascii():
        return offset
    return len(text[:offset].encode("utf-16-le", "surrogatepass")) // 2


def from16(text: str, n: int) -> int:
    """A position the editor counts (UTF-16 units) as a position in the Python string."""
    n = max(0, int(n))
    if text.isascii():
        return min(n, len(text))
    return len(text.encode("utf-16-le", "surrogatepass")[:2 * n].decode("utf-16-le", "ignore"))
