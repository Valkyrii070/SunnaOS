"""Forge reports Perforce preflight and submit outcomes clearly."""
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch

root = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(root / "apps"), str(root / "shell")]

with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, HOME=home, XDG_CONFIG_HOME=home, XDG_DATA_HOME=home, XDG_CACHE_HOME=home):
    import huginn_vcs as vcs
    from huginn_code import Code

    backend = Mock(_root=Path(home), _vcs={"p4": True}, _docs=[])
    backend._vcs_busy.side_effect = lambda _message, work, after: after(work())
    with (
        patch.object(vcs, "p4_reconcile", return_value=([], "Perforce sent too much output.")),
        patch.object(vcs, "p4_sync", return_value=(1, "")) as sync,
    ):
        Code.p4Sync(backend)
    preview_ok = not sync.called and backend.said.emit.call_args.args == (
        "Couldn't check for files that need reconciling. Perforce sent too much output.", True
    )
    backend.said.emit.reset_mock()
    with patch.object(vcs, "p4_submit", return_value=("", "")):
        why = Code.p4Submit(backend, "Everything", "")
    submit_ok = why == "" and backend.said.emit.call_args.args == ("Perforce submitted your changes but didn't give a change number.", False)
    backend.said.emit.reset_mock()
    with patch.object(vcs, "p4_submit", return_value=("", "Submit refused.")):
        why = Code.p4Submit(backend, "Everything", "")
    failure_ok = why == "Submit refused." and not backend.said.emit.called
    assert (preview_ok, submit_ok, failure_ok) == (True, True, True), (preview_ok, submit_ok, failure_ok)

print("Forge stops on an incomplete Perforce preview and distinguishes successful submits")
