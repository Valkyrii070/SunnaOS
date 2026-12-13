"""Large Perforce operations keep reading until p4 finishes."""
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

cmd = sys.argv[3]
if cmd == "changes":
    print('{"change":"93","desc":"' + "a" * 90000 + '"}')
    sys.exit(0)
if cmd == "submit" and sys.argv[5] == "error":
    print('{"data":"submit failed","severity":3}')
    sys.exit(1)
row = b'{"depotFile":"//depot/' + b"a" * 280 + b'","clientFile":"file","action":"edit"}\n'
out = sys.stdout.buffer
if "-n" not in sys.argv:
    out.write(b'{"oversized":"' + b"x" * 300000 + b'"}\nbad line\n')
for _ in range(60):
    out.write(row * 1000)
if cmd == "submit":
    print('{"submittedChange":"93"}')
    print('{"data":"a warning","severity":2}')
out.flush()
if cmd == "sync":
    with open(os.path.join(os.getcwd(), "finished"), "w"):
        pass
''', encoding="utf-8")
    fake.chmod(0o700)
    with patch.dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"], HOME=tmp, XDG_CONFIG_HOME=tmp):
        sync = vcs.p4_sync(root)
        submit = vcs.p4_submit(root, "success")
        assert (sync, submit) == ((60_000, ""), ("93", "")), (sync, submit)
        assert (root / "finished").is_file()
        assert vcs.p4_submit(root, "error") == ("", "submit failed")
        rows, why = vcs.p4_reconcile(root, apply=True)
        assert not why and len(rows) == 50_000 and rows[0] == {"path": "file", "action": "edit"}
        rows, why = vcs.p4_reconcile(root)
        assert rows == [] and "too much output" in why
        assert vcs.p4_changes(root, {"client": "stand-in"}) == [{"change": "93", "description": "a" * 90000}]

print("Perforce large sync, submit and reconcile checks passed")
