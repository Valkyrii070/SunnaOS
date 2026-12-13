"""Music groups tracks by album title and album artist, including compilations."""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication

if os.geteuid() == 0:
    sys.exit("not as root")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
import huginn_app as ha

app = QCoreApplication([])
library = ha.Library(ha.AUDIO, Path("."), demo=True)
library._items = []
for number, (title, artist, extra) in enumerate([
    ("Greatest Hits", "First Band", {}),
    ("Greatest Hits", "Second Band", {}),
    ("Live", "First Band and guest", {"ALBUMARTIST": "First Band"}),
    ("Live", "First Band", {"album_artist": "First Band"}),
    ("Mix", "First Band", {"album_artist": "Various Artists"}),
    ("Mix", "Second Band", {"compilation": "1"}),
]):
    path = Path(f"track-{number}.mp3")
    probe = {"format": {"tags": {"album": title, "artist": artist, **extra}}}
    with patch.object(ha.subprocess, "run", return_value=SimpleNamespace(stdout=json.dumps(probe))):
        library._tags[str(path)] = ha.media_tags(str(path))
    library._items.append(library._row(path))

albums = {
    (a["name"], a["artist"]): [t["artist"] for t in library.items if t["albumKey"] == a["key"]]
    for a in library.albums
}
assert albums == {
    ("Greatest Hits", "First Band"): ["First Band"],
    ("Greatest Hits", "Second Band"): ["Second Band"],
    ("Live", "First Band"): ["First Band and guest", "First Band"],
    ("Mix", "Various Artists"): ["First Band", "Second Band"],
}, albums
print("Music album grouping passed")
