"""Run with system Python, including on a copy without Qt, Node or GTK."""
import hashlib
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import results
from channel import Copy, ORIGIN, POLICY, receive, resource
from colour_check import compare


def files():
    for line in (ROOT / "dist/SHA256SUMS").read_text().splitlines():
        expected, path = line.split()
        assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == expected
    assert f'content="{POLICY}"' in (ROOT / "index.html").read_text()
    for name in ("index.html", "forge-editor.js", "forge-editor.css"):
        path, mime = resource(ORIGIN + name)
        assert mime.startswith("text/") and (ROOT / path).is_file()
    for uri in ("file:///index.html", "https://local/index.html", ORIGIN + "../index.html",
                ORIGIN + "%2e%2e/index.html", ORIGIN + "player.gd", ORIGIN + "index.html?x"):
        assert resource(uri) is None
    spans = json.loads((ROOT / "reference.json").read_text())["spans"]
    assert compare(spans)["pass"]
    print("Expect one deliberately missing class below")
    assert not compare(spans[1:])["pass"]


def wire():
    doc = Copy("a😀b")

    def send(kind, **fields):
        msg = {"v": 1, "doc": "player", "type": kind, **fields}
        return receive(json.dumps(msg), {"player": doc})

    payload = "</script>\x60$" + "{}\u2028\udfff"
    send("changed", base=1, changes=[[1, 3, ""], [2, 2, payload]])
    assert doc.text == "ab" + payload and doc.version == 2
    send("cursors", selections=[[doc.length, 0]])
    assert send("flushed", version=2, req=5)["version"] == 2
    assert send("snapshotted", version=2, req=6, text=doc.text)["text"] == doc.text
    for kind, fields in [
            ("changed", {"base": 2, "changes": [[0, 1, "x"], [0, doc.length + 1, ""]]}),
            ("changed", {"base": 1, "changes": [[0, 1, "x"]]}),
            ("cursors", {"selections": [[True, 1]]}),
            ("cursors", {"selections": [[0, doc.length + 1]]}),
            ("flushed", {"version": 1, "req": 5}),
            ("command", {"id": "save", "path": "player.gd"}),
            ("command", {"id": "unknown"}),
            ("ready", {"bundleVersion": "g0-1"}),
            ("timing", {"ms": [float("inf")]}),
            ("unknown", {})]:
        try:
            send(kind, **fields)
        except ValueError:
            continue
        raise AssertionError((kind, fields))
    assert doc.text == "ab" + payload and doc.version == 2


def incomplete():
    with tempfile.TemporaryDirectory() as folder:
        results.ROOT = Path(folder)
        report = results.new_report()
        results.write(report)
        rows = json.loads((results.ROOT / "trial-results.json").read_text())["rows"]
        markdown = (results.ROOT / "trial-results.md").read_text()
        assert len(rows) == 10
        for key, row in rows.items():
            assert row["status"] == "unmeasured" and f"| {key} " in markdown


if __name__ == "__main__":
    files()
    wire()
    incomplete()
    print("Trial resources, reference, channel and incomplete reports OK")
