"""Protocol replay only. No replay can create a benchmark result."""
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import results
from typing_trial import Typing, assess
from results import new_report, percentile


def batch():
    capture = Typing()
    for stamp in (2**32 - 4, 2**32 - 1, 3):
        capture.observe(dict(type="key", stamp=stamp))
    capture.observe(dict(type="timing", ms=[2, 1]))
    capture.observe(dict(type="frame", frame=2000, source=dict(type="changed", changes=[[0, 0, "xx"]])))
    assert capture.frames == [6, 3]
    capture.observe(dict(type="timing", ms=[1]))
    capture.observe(dict(type="frame", frame=8000, source=dict(type="changed", changes=[[2, 2, "x"]])))
    assert capture.frames == [6, 3, 5]
    assert not capture.sample()["error"]
    capture.observe(dict(type="key", stamp=7))
    assert capture.sample()["error"]


def result(count, delay, typed=20):
    def sample(n):
        return dict(count=n, timestamps_ms=list(range(10, 10 + n)), page_ms=[1] * n, gtk_ms=[delay] * n, error="")

    report = new_report()
    assess(report, sample(count), sample(typed))
    return report["rows"]["T3"]["status"]


def main():
    batch()
    assert percentile(list(range(1, 101)), .95) == 95
    with tempfile.TemporaryDirectory() as folder, patch.object(results, "ROOT", Path(folder)):
        assert result(279, 1) == "unmeasured"
        assert result(300, 1, 0) == "unmeasured"
        assert result(280, 16) == "pass"
        assert result(280, 17) == "fail"
    print("Frame batching, wrap, missing input and limits OK")


if __name__ == "__main__":
    main()
