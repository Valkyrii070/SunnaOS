"""Recent files and the KDE activity service use separate safe clear paths."""
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
import huginn_settings as settings

if os.geteuid() == 0:
    raise SystemExit("Run as an ordinary user")

with TemporaryDirectory() as tmp, patch.object(settings, "DATA", Path(tmp)):
    db = Path(tmp) / "kactivitymanagerd" / "resources" / "database"
    db.parent.mkdir(parents=True)
    pieces = [db, db.with_name("database-wal"), db.with_name("database-shm")]
    for path in pieces:
        path.write_bytes(b"live")
    recent = Path(tmp) / "recently-used.xbel"
    recent.write_text("<xbel><bookmark/></xbel>")

    with patch.object(settings, "RUN", return_value=(1, "", "no bus")):
        try:
            settings.clear_history()
        except settings.Failed as err:
            assert "KDE" in str(err)
        else:
            raise AssertionError("KDE's failure was hidden")
    assert "<bookmark" not in recent.read_text()
    assert all(p.read_bytes() == b"live" for p in pieces)

    with patch.object(settings, "RUN", return_value=(0, "", "")) as run:
        assert settings.clear_history() == "Recent files are forgotten."
        args = run.call_args.args[0]
        assert args[-5:] == ["DeleteRecentStats", "sis", "", "0", "everything"]
    assert all(p.read_bytes() == b"live" for p in pieces)

print("3 of 3 clear-history checks passed")
