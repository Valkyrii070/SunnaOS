"""Exercise Perforce text output with a local stand-in, without a server."""
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
import huginn_vcs as vcs  # noqa: E402

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    fake = root / "p4"
    fake.write_text(f"#!{sys.executable}\n" + r'''
import os
import sys

if sys.argv[1:3] != ["-ztag", "-Mj"]:
    sys.exit(2)
case = sys.argv[3]
if case == "records":
    os.write(1, b'{"desc":"first\\n... clientFile fake\\nlast","depotFile0":"one","depotFile1":"two","empty":""}\n'
                b'{"clientFile":"real path","name":"bad\xff"}\n')
elif case == "error":
    os.write(2, b"Perforce server unavailable\n")
    sys.exit(1)
elif case == "old":
    os.write(2, b"Invalid option: -Mj\n")
    sys.exit(1)
elif case == "old-stdout":
    print("Unknown option: -Mj")
    sys.exit(1)
elif case == "warning":
    print('{"data":"file(s) not opened","severity":2,"generic":17}')
elif case == "truncated":
    print('{"clientFile":"ok"}')
    os.write(1, b'{"clientFile":"partial')
elif case == "long":
    print('{"data":"' + "a" * 65536 + '"}')
elif case == "nested":
    print('{"clientRoot":{"not":"text"}}')
elif case == "flood":
    while True:
        os.write(2, b"x" * 8192)
''', encoding="utf-8")
    fake.chmod(0o700)
    with patch.dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"], HOME=tmp, XDG_CONFIG_HOME=tmp):
        rows, why = vcs.p4(root, "records")
        assert not why and rows == [
            {"desc": "first\n... clientFile fake\nlast", "depotFile0": "one", "depotFile1": "two", "empty": ""},
            {"clientFile": "real path", "name": "bad\ufffd"},
        ], (rows, why)
        assert vcs.p4(root, "error") == ([], "Perforce server unavailable")
        for case in ("old", "old-stdout"):
            why = vcs.p4(root, case)[1]
            assert "too old" in why and "2020.1" in why
        assert vcs.p4(root, "warning") == ([], "file(s) not opened")
        with patch.object(vcs, "_P4_LINE_LIMIT", 64 * 1024):
            for case in ("truncated", "long", "nested"):
                rows, why = vcs.p4(root, case)
                assert rows == [] and "record" in why, (case, rows, why)
        with patch.object(vcs, "_P4_RECORD_LIMIT", 1):
            assert vcs.p4(root, "records") == ([], "Perforce sent too many records.")
        with patch.object(vcs, "_P4_OUTPUT_LIMIT", 128 * 1024):
            assert vcs.p4(root, "flood", timeout=5) == ([], "Perforce sent too much output.")

print("Perforce text output checks passed")
