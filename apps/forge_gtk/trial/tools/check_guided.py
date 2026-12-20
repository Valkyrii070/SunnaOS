"""Exercise the guided stopping rules without sending system keys or scoring a trial."""
import sys
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import guided
import results


def swallowed_or_doubled(actions):
    driver = Mock(doc="player.gd", actions=[], ranges=[])
    report = results.new_report()

    def answer(prompt):
        driver.actions.extend(actions)
        return True, "y"

    with patch("builtins.input", return_value="test layout"), patch.object(guided, "ask", answer), \
            patch.object(guided, "snapshot", return_value=("health := 100", True)):
        assert not guided.guided(driver, report)
    assert report["rows"]["T7"]["status"] == "fail"
    assert "Path A" in report["stop"]
    assert report["rows"]["T8"]["status"] == "unmeasured"


def input_cases():
    expected = ["😀", "", "👩‍👩‍👧", "你好", "你好", "日本語", "日本語"]
    for mismatch in (True, False):
        report = results.new_report()
        snapshots = [(s, True) for s in expected]
        if mismatch:
            snapshots[2] = (expected[2], False)
        with patch.object(guided, "ask", return_value=(True, "y")), \
                patch.object(guided, "snapshot", side_effect=snapshots) as observed:
            assert guided.inputs(Mock(), report) is not mismatch
        assert observed.call_count == (3 if mismatch else 7)
        assert ("stop" in report) == mismatch
        assert report["rows"]["T8"]["status"] == ("fail" if mismatch else "pass")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder, patch.object(results, "ROOT", Path(folder)):
        swallowed_or_doubled([])
        swallowed_or_doubled(["palette", "palette"])
        input_cases()
    print("Swallowed and doubled actions, input snapshots and hard stops OK")
