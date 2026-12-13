#!/usr/bin/env python3
"""Select Subject keeps separate figures and rejects a speck. Needs OpenCV.

Usage: easel_subject_group_test.py <kit root> (offscreen, as a normal user).
"""
import os
import sys
from pathlib import Path
from unittest.mock import patch

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("run this test as a normal user")
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
import huginn_easel as ez  # noqa: E402
import numpy as np  # noqa: E402

cv2 = ez.cv2
if cv2 is None:
    sys.exit("this test needs OpenCV")


def scene(cluttered):
    rgba = np.full((220, 360, 4), (205, 218, 225, 255), np.uint8)
    if cluttered:
        rng = np.random.default_rng(3)
        for x, y in rng.integers((0, 0), (360, 220), size=(100, 2)):
            cv2.circle(rgba, (int(x), int(y)), 7, (160, 145, 132, 255), -1)
    figures = []
    for x, y, size in ((74, 106, 23), (170, 117, 16), (270, 124, 11)):
        mask = np.zeros(rgba.shape[:2], np.uint8)
        cv2.circle(mask, (x, y - size), size, 1, -1)
        cv2.ellipse(mask, (x, y + size), (size + 4, 2 * size), 0, 0, 360, 1, -1)
        figures.append(mask.astype(bool))
    rgba[np.logical_or.reduce(figures)] = (25, 60, 110, 255)
    rgba[90:93, 320:323] = (25, 60, 110, 255)
    return rgba, figures


def guess(rgb):
    # Supply repeatable model scores, including a confident false positive.
    # Real GrabCut and edge refinement still run on the image.
    fg = (rgb[..., 0] == 25).astype(np.float32)
    return fg * 0.6 + cv2.erode(fg, np.ones((3, 3), np.uint8)) * 0.4


passed = failed = 0
with patch.object(ez, "_subject_guess", guess):
    for cluttered in (False, True):
        rgba, figures = scene(cluttered)
        box = (32, 44, 335, 185)
        for mode, alpha in (
            ("box", ez.select_subject(rgba, 170, 117, box)),
            ("whole picture", ez._subject_cut(rgba, 170, 117, None, False)),
            ("click", ez.select_subject(rgba, 170, 117)),
        ):
            label = f"{'cluttered' if cluttered else 'plain'} background, {mode}"
            try:
                selected = alpha > 127
                coverage = [selected[figure].mean() for figure in figures]
                if mode == "click":
                    assert coverage[1] > 0.95 and max(coverage[0], coverage[2]) < 0.01, coverage
                else:
                    assert min(coverage) > 0.95, coverage
                assert not alpha[90:93, 320:323].any(), "speck was selected"
                assert (selected & ~np.logical_or.reduce(figures)).sum() < 25, "too much background was selected"
            except AssertionError as exc:
                failed += 1
                print("FAIL", label, exc)
            else:
                passed += 1
                print("ok  ", label)

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
