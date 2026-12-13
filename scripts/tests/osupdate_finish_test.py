#!/usr/bin/env python3
"""Exercise applying on the running system and the next boot in a temporary system."""
import io
import json
import os
import sys
import tarfile
import tempfile
from pathlib import Path
from unittest.mock import patch

repo = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root")
sys.path.insert(0, str(repo / "apps"))
import huginn_osupdate as up
import huginn_release

OLD, NEW = "1" * 40, "2" * 40
DATE = "2026-12-09"
APP = "usr/share/huginn-apps/huginn_app.py"


class PowerLoss(BaseException):
    pass


def check_flow(interrupt):
    with tempfile.TemporaryDirectory(prefix="osupdate-finish-") as temp:
        root = Path(temp) / "system"
        kit = Path(temp) / "kit"
        for rel in up.NEEDED:
            path = kit / rel
            if path.suffix or path.name == "huginn-session":
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("{}" if path.suffix == ".json" else "VERSION = 2\n")
            else:
                path.mkdir(parents=True)
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive, mode="w:gz") as tar:
            tar.add(kit, arcname="HuginnOS")
        up.write_source(root, "example/HuginnOS", "huginn-os", OLD, "2026-12-08")
        (root / APP).parent.mkdir(parents=True)
        (root / APP).write_text("VERSION = 1\n")

        def get(url, *_args):
            if "/commits/" in url:
                return json.dumps({"sha": NEW, "commit": {"committer": {"date": DATE}, "message": "Test update"}}).encode()
            if "/compare/" in url:
                return b'{"commits":[]}'
            assert url.endswith("/" + NEW), url
            return archive.getvalue()

        apply_plan = up.apply_plan
        write_source = up.write_source

        def stop_after_plan(*args):
            apply_plan(*args)
            raise PowerLoss

        def stop_after_source(*args):
            write_source(*args)
            raise PowerLoss

        def assert_interrupted():
            try:
                up.main(["apply"])
            except PowerLoss:
                return
            raise AssertionError("Apply did not reach the interruption point")

        with patch.dict(os.environ, {"HUGINN_OSUPDATE_ROOT": str(root)}):
            up.stage(root, get)
            up.mark_ready(root)
            if interrupt == "caught failure":
                with patch.object(up, "check_kit", return_value=["invalid for now"]):
                    assert up.main(["apply"]) == 1
                stage = up.stage
                with patch.object(up, "stage", side_effect=lambda root, **kw: stage(root, get, **kw)), patch.object(huginn_release, "auto", return_value=""):
                    assert up.main(["auto"]) == 0
                assert not (up.state_dir(root) / "ready").exists(), "The timer requeued the failed update"
                assert up.main(["apply"]) == 0
            elif interrupt == "after files":
                with patch.object(up, "apply_plan", side_effect=stop_after_plan):
                    assert_interrupted()
                with patch.object(up, "apply_plan", side_effect=AssertionError("Boot retried an interrupted update")) as plan:
                    assert up.main(["apply-at-start"]) == 0
                    plan.assert_not_called()
                assert up.source(root)["commit"] == OLD
                assert not (up.state_dir(root) / "ready").exists()
                assert up.load_state(root)["problem"]
                try:
                    up.stage(root, get)
                except up.Problem as err:
                    assert "interrupted" in str(err)
                else:
                    raise AssertionError("The timer could queue the interrupted update again")
                assert up.main(["apply"]) == 0
            elif interrupt == "after version":
                with patch.object(up, "write_source", side_effect=stop_after_source):
                    assert_interrupted()
            else:
                assert up.main(["apply"]) == 0
            with patch.object(up, "apply_plan", side_effect=AssertionError("Boot reapplied the installed commit")) as plan:
                assert up.main(["apply-at-start"]) == 0
                plan.assert_not_called()
            state = up.load_state(root)
            assert state["staged"] is None and state["applied"]["sha"] == NEW
            assert not (up.state_dir(root) / "ready").exists()
            assert (root / APP).read_text() == "VERSION = 2\n"
            assert not up.look(root, get)["waiting"]
            assert up.main(["back"]) == 0
            assert up.source(root)["commit"] == OLD
            assert (root / APP).read_text() == "VERSION = 1\n"


for interruption in (None, "after version", "after files", "caught failure"):
    check_flow(interruption)
print("4 apply and recovery scenarios passed")
