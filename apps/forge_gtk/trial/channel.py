"""Trial-only transport checks and a numbered copy, independent of either frontend."""
import json
import math
from dataclasses import dataclass

POLICY = "default-src 'none'; script-src forge-editor:; style-src forge-editor:; img-src forge-editor: data:; font-src forge-editor:"
ORIGIN = "forge-editor://local/"
FILES = {"index.html": ("index.html", "text/html"),
         "forge-editor.js": ("dist/forge-editor.js", "text/javascript"),
         "forge-editor.css": ("dist/forge-editor.css", "text/css")}
COMMANDS = {"next", "previous", "save", "palette", "add-cursor", "single-cursor", "comment"}
FIELDS = {"ready": "bundleVersion", "changed": "base changes", "cursors": "selections",
          "flushed": "req version", "snapshotted": "req version text", "wants": "what at req sent",
          "command": "id", "paint": "req", "timing": "ms", "listed": "ms req",
          "colours": "spans", "error": "text"}
MAX_MESSAGE = 8 * 1024 * 1024
MAX_ITEMS = 10000


def resource(uri):
    # Exact matches only, including scheme, host and path. Never open a path from a URL.
    if uri.startswith(ORIGIN):
        return FILES.get(uri[len(ORIGIN):])
    return None


def require(ok):
    if not ok:
        raise ValueError("Invalid trial message")


def offset(n, limit):
    return type(n) is int and 0 <= n <= limit


def units(text):
    return text.encode("utf-16-le", "surrogatepass")


@dataclass
class Copy:
    text: str
    version: int = 1

    def __post_init__(self):
        self.length = len(units(self.text)) // 2

    def change(self, base, changes):
        require(type(base) is int and base == self.version)
        require(isinstance(changes, list) and 0 < len(changes) <= MAX_ITEMS)
        data = units(self.text)
        for edit in changes:
            require(isinstance(edit, list) and len(edit) == 3)
            start, end, insert = edit
            require(offset(end, len(data) // 2) and offset(start, end) and isinstance(insert, str))
            data = data[:2 * start] + units(insert) + data[2 * end:]
            require(len(data) <= MAX_MESSAGE)
        self.text = data.decode("utf-16-le", "surrogatepass")
        self.length = len(data) // 2
        self.version += 1


def duration(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def receive(raw, copies):
    """Validate before dispatch, including the entire sequential batch before committing."""
    require(isinstance(raw, str) and len(raw) <= MAX_MESSAGE)
    m = json.loads(raw)
    require(isinstance(m, dict) and type(m.get("v")) is int and m["v"] == 1)
    kind = m.get("type")
    require(isinstance(kind, str) and kind in FIELDS)
    require(set(m) == {"v", "type", "doc", *FIELDS[kind].split()})
    name = m["doc"]
    require(isinstance(name, str))
    if kind == "ready":
        require(name == "" and m["bundleVersion"] == "g0-1")
        return m
    if kind == "error":
        require(isinstance(m["text"], str) and len(m["text"]) <= 2048)
        return m
    require(name in copies)
    doc = copies[name]
    if "req" in m:
        require(offset(m["req"], 2**31 - 1))
    if kind == "changed":
        doc.change(m["base"], m["changes"])
    elif kind == "cursors":
        ranges = m["selections"]
        require(isinstance(ranges, list) and 0 < len(ranges) <= MAX_ITEMS)
        for pair in ranges:
            require(isinstance(pair, list) and len(pair) == 2 and all(offset(n, doc.length) for n in pair))
    elif kind in ("flushed", "snapshotted"):
        require(type(m["version"]) is int and m["version"] == doc.version)
        if kind == "snapshotted":
            require(isinstance(m["text"], str))
    elif kind == "wants":
        require(offset(m["sent"], 2**53 - 1))
        require(m["what"] == "completion" and offset(m["at"], doc.length))
    elif kind == "command":
        require(isinstance(m["id"], str) and m["id"] in COMMANDS)
    elif kind == "timing":
        require(isinstance(m["ms"], list) and 0 < len(m["ms"]) <= MAX_ITEMS and all(map(duration, m["ms"])))
    elif kind == "listed":
        require(duration(m["ms"]))
    elif kind == "colours":
        require(isinstance(m["spans"], list) and len(m["spans"]) <= MAX_ITEMS)
        for row in m["spans"]:
            require(isinstance(row, list) and len(row) == 4 and isinstance(row[3], str))
            require(all(offset(n, doc.length) for n in row[:3]))
    return m
