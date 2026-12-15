"""Exercise UTF-16 coordinates, incremental line starts and large documents."""
import os
import sys
import tempfile
from pathlib import Path
from time import perf_counter

if not os.geteuid():
    sys.exit("Run as a regular user.")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
from forge_core.document import Document
from forge_core import text_units
import huginn_code_more as more

assert more.u16 is text_units.u16 and more.from16 is text_units.from16
with tempfile.TemporaryDirectory() as folder:
    path = Path(folder) / "game.gd"
    path.write_bytes("a\U0001f680\r\nb\r\n".encode())
    d = Document(str(path))
    d.load()
    assert d.text == "a\U0001f680\nb\n" and d.crlf and d.astral
    assert d.line_col(3) == (0, 3) and d.line_span(4) == (4, 5)
    assert d.offset(0, 99) == 3 and d.offset(1, -10) == 4
    assert d.offset(90, 42) == 6 and d.line_col(-1) == (0, 0)
    assert d.offset(2, 0) == 6 and d.line_span(100) == (6, 6)
    assert not hasattr(d, "qdoc")
    seen = []
    d.changed.connect(lambda doc, version, edits: seen.append((doc.text, version, edits)))
    edits = [(1, 3, "b\n"), (3, 4, ""), (4, 4, "\U0001f680")]
    assert d.apply_changes(1, edits)
    assert seen == [("ab\nb\U0001f680\n", 2, edits)]
    assert d.line_span(5) == (3, 6) and d.line_col(7) == (2, 0)
    assert not d.apply_changes(1, edits)
    assert not d.apply_changes(2, [(0, 0, "x"), (2, 22, "")])
    assert d.version == 2 and d.text == seen[0][0] and len(seen) == 1
    assert d.apply_changes(2, [(4, 6, "")]) and not d.astral
    assert d.line_col(5) == (2, 0) and d.line_col(4) == (1, 1)

# Include an astral character well before the queries so a full scan would be visible.
size = 8 * 1024 * 1024
d.text = "\U0001f680" + ("x" * 63 + "\n") * (size // 64 - 1) + "x" * 60
assert len(d.text.encode()) == size
assert d.line_col(66) == (1, 0)
queries = 20_000
start = perf_counter()
for index in range(queries):
    at = 2 + index * 397
    expected = divmod(at - 2, 64) if at >= 66 else (0, at)
    assert d.line_col(at) == expected
elapsed = (perf_counter() - start) * 1000 / queries
assert elapsed < 1, elapsed
print(f"Document batches, UTF-16 and CRLF passed. 8 MiB line_col averaged {elapsed:.6f} ms.")
