"""Recent files and the KDE activity service use separate safe clear paths."""
import errno
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
import huginn_settings as settings

if os.geteuid() == 0:
    raise SystemExit("Run as an ordinary user")

service = "org.kde.ActivityManager"
cleared = "Recent files are forgotten."
delete_args = ["DeleteRecentStats", "sis", "", "0", "everything"]


def reply(kind, value):
    return 0, json.dumps({"type": kind, "data": [value]}), ""


def fails_with(responses, message):
    with patch.object(settings, "RUN", side_effect=responses):
        try:
            settings.clear_history()
        except settings.Failed as err:
            assert message in str(err)
        else:
            raise AssertionError("KDE's failure was hidden")


with TemporaryDirectory() as tmp, patch.object(settings, "DATA", Path(tmp)):
    db = Path(tmp) / "kactivitymanagerd" / "resources" / "database"
    db.parent.mkdir(parents=True)
    pieces = [db, db.with_name("database-wal"), db.with_name("database-shm")]
    for path in pieces:
        path.write_bytes(b"live")
    recent = Path(tmp) / "recently-used.xbel"
    recent.write_text("<xbel><bookmark/></xbel>")

    missing_bus = (1, "", "no bus")
    missing_tool = (127, "", "missing")
    timeout = (124, "", "timed out")
    refused = (1, "", "refused")
    present = reply("b", True)
    absent = reply("b", False)
    activatable = reply("as", [service])
    other_names = reply("as", ["org.freedesktop.systemd1"])
    unknown = [([result], "available") for result in (missing_bus, missing_tool, timeout, (0, "bad JSON", ""))]
    unknown += [([absent, timeout], "available"), ([absent, other_names, timeout], "available")]
    for responses, message in unknown:
        fails_with(responses, message)
        assert all(p.read_bytes() == b"live" for p in pieces)
    assert "<bookmark" not in recent.read_text()

    for available in ([present], [absent, activatable], [absent, other_names, present]):
        with patch.object(settings, "RUN", side_effect=[*available, (0, "", "")]) as run:
            assert settings.clear_history() == cleared
            assert run.call_args.args[0][-5:] == delete_args
        assert all(p.read_bytes() == b"live" for p in pieces)

    fails_with([present, refused], "left in place")
    fails_with([absent, activatable, timeout], "left in place")
    assert all(p.read_bytes() == b"live" for p in pieces)

    confirmed_absent = [absent, other_names, absent]
    with patch.object(settings, "RUN", side_effect=confirmed_absent) as run:
        assert settings.clear_history() == cleared
        assert all("DeleteRecentStats" not in call.args[0] for call in run.call_args_list)
    assert not any(path.exists() for path in pieces)

    with patch.object(settings, "RUN", return_value=missing_bus):
        assert settings.clear_history() == cleared

    pieces[0].write_bytes(b"old database")
    pieces[1].write_bytes(b"old WAL")
    unlink = Path.unlink

    def deny_database(path, *args, **kwargs):
        if path == pieces[0]:
            raise PermissionError(errno.EACCES, "Permission denied")
        return unlink(path, *args, **kwargs)

    with patch.object(Path, "unlink", deny_database):
        fails_with(confirmed_absent, "Couldn't remove KDE's database")
    assert pieces[0].read_bytes() == b"old database" and not pieces[1].exists()

print("14 of 14 clear-history checks passed")
