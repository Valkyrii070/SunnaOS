"""Protocol replay only. No replay can create a benchmark result."""
import sys
import tempfile
from math import isclose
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
        capture.observe(dict(type="key", stamp=stamp, handled=(stamp + 1) / 1000))
    capture.observe(dict(type="timing", ms=[2, 1]))
    capture.observe(dict(type="frame", frame=2000, end=.006, presentation=9000, source=dict(type="changed", changes=[[0, 0, "xx"]])))
    assert capture.frames == [10, 7]
    capture.observe(dict(type="timing", ms=[1]))
    capture.observe(dict(type="frame", frame=8000, end=.021, source=dict(type="changed", changes=[[2, 2, "x"]])))
    assert capture.frames == [10, 7, 18]
    sample = capture.sample()
    assert not sample["error"]
    assert all(isclose(offset, 1, abs_tol=1e-6) for offset in sample["offsets_ms"])
    assert sample["paints"][0] == dict(frame_us=2000, end_s=.006, presentation_us=9000)
    assert sample["paints"][2]["presentation_us"] is None
    capture.observe(dict(type="key", stamp=7, handled=.008))
    assert capture.sample()["error"]


def clocks():
    # A single outlier disqualifies the whole run even when the median is good.
    for handled, verdict in [(2.0, "pass"), (4.0, "unmeasured"), (.999, "unmeasured")]:
        capture = Typing()
        capture.observe(dict(type="key", stamp=1000, handled=handled))
        capture.observe(dict(type="timing", ms=[1]))
        capture.observe(dict(type="frame", frame=1000000, end=handled + .001,
                             source=dict(type="changed", changes=[[0, 0, "x"]])))
        report = new_report()
        assess(report, sample(299, 1), capture.sample())
        row = report["rows"]["T3"]
        assert row["status"] == verdict
        assert row["sentence"]["offsets_ms"] == [(handled * 1000 - 1000) % 2**32]
        if verdict == "unmeasured":
            assert "Median offset 1.00 ms" in row["note"]


def sample(n, delay):
    return dict(count=n, timestamps_ms=list(range(10, 10 + n)), offsets_ms=[1] * n,
                page_ms=[1] * n, gtk_ms=[delay] * n, error="")


def result(count, delay, typed=20):
    report = new_report()
    assess(report, sample(count, delay), sample(typed, delay))
    return report["rows"]["T3"]["status"]


def main():
    batch()
    assert percentile(list(range(1, 101)), .95) == 95
    with tempfile.TemporaryDirectory() as folder, patch.object(results, "ROOT", Path(folder)):
        clocks()
        assert result(279, 1) == "unmeasured"
        assert result(300, 1, 0) == "unmeasured"
        assert result(280, 16) == "pass"
        assert result(280, 17) == "fail"
    print("Frame batching, wrap, missing input and limits OK")


if __name__ == "__main__":
    main()
