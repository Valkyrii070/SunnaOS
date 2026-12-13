"""Notes search uses the whole note, including edits waiting to be saved."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from PySide6.QtCore import QCoreApplication

if os.geteuid() == 0:
    sys.exit("not as root")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
import huginn_app as ha

app = QCoreApplication([])
with TemporaryDirectory() as folder:
    root = Path(folder)
    first = root / "First.md"
    second = root / "Second.txt"
    first.write_text("# First\nShort preview\n" + "a" * 500 + "\nStraße\n", encoding="utf-8")
    second.write_text("Second\nAnother preview\n", encoding="utf-8")
    notes = ha.Notes()
    notes._folder = root
    notes.open(str(second))

    notes.searchQuery = "STRASSE"
    rows = notes.searchResults
    assert [(r["title"], r["preview"]) for r in rows] == [("First", "Short preview")]
    notes.edit("Second\nAnother preview\nSTRASSE")
    assert {r["path"] for r in notes.searchResults} == {str(first), str(second)}
    first.write_text("# First\nNow without the match\n", encoding="utf-8")
    assert [r["path"] for r in notes.searchResults] == [str(second)]
    notes.searchQuery = ""
    assert len(notes.searchResults) == 2
print("Notes search passed")
