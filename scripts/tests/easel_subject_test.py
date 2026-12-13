#!/usr/bin/env python3
"""Easel, Select Subject (backlog item 6): drag a box round a character, or click it, and it's selected whole. U²-Net
small (apps/data/models/u2netp.onnx, run by OpenCV) guesses the subject and GrabCut fits the guess to the picture.
Checked on a made-up game scene whose character's true outline is known: how much of it is found, and nothing else;
a click, a box, Shift and Alt, undo, a click on nothing, the tool off the window's thread (a stale answer is dropped),
without the model (GrabCut alone) and without OpenCV (it says so and changes nothing), and how long a big picture takes.
Without OpenCV (the CI venv) only the parts that don't need it run; the rest print "skip".
Usage: easel_subject_test.py <kit root>   (QT_QPA_PLATFORM=offscreen; not as root)"""
import os
import sys
import tempfile
import time
from pathlib import Path

KIT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
if os.geteuid() == 0:
    sys.exit("not as root: this test writes and removes files")
home = tempfile.mkdtemp(prefix="easel-subject-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/data", XDG_CONFIG_HOME=home + "/config", XDG_CACHE_HOME=home + "/cache",
                  QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"))
sys.path[:0] = [str(KIT / "apps"), str(KIT / "shell")]
from PySide6.QtGui import QGuiApplication  # noqa: E402
app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
import numpy as np  # noqa: E402
import huginn_easel as ez  # noqa: E402
import huginn_easel_ui as eu  # noqa: E402

passed = failed = 0
said = []


def ok(what, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print("ok  ", what)
    else:
        failed += 1
        print("FAIL", what, str(extra)[:700], flush=True)


def iou(alpha, truth):
    got = alpha > 127
    return float((got & truth).sum()) / max(1, int((got | truth).sum()))


def pieces(alpha):
    return ez.cv2.connectedComponents((alpha > 127).astype(np.uint8), connectivity=8)[0] - 1


def scene(w=800, h=450, seed=3):
    """A cartoon character (outlined, with a sword) on a sky full of clutter and a game's health bar. (rgba, truth, click, box)"""
    cv2 = ez.cv2
    rng = np.random.default_rng(seed)
    yy = np.mgrid[0:h, 0:w][0].astype(np.float32)
    img = np.dstack([200 - yy / h * 80, 170 - yy / h * 40, 120 + yy / h * 30]).astype(np.uint8)   # (BGR, as OpenCV draws)
    s, cx, cy = h * 0.28, int(w * 0.47), int(h * 0.52)
    keep_out = (cx - 1.2 * s, cy - 1.5 * s, cx + 1.2 * s, cy + 1.4 * s)
    for _ in range(60):
        c = tuple(int(v) for v in rng.integers(0, 255, 3))
        x, y = int(rng.integers(0, w)), int(rng.integers(0, h))
        if keep_out[0] - 40 < x < keep_out[2] + 40 and keep_out[1] - 40 < y < keep_out[3] + 40:
            continue                                                    # (clutter round it, not touching it)
        cv2.circle(img, (x, y), int(rng.integers(6, 30)), c, -1, cv2.LINE_AA)
    cv2.rectangle(img, (20, 20), (220, 40), (30, 30, 200), -1)
    mask = np.zeros((h, w), np.uint8)
    parts = [("ell", (cx, cy - int(1.05 * s)), (int(0.22 * s), int(0.26 * s)), (150, 180, 240)),
             ("ell", (cx, cy - int(1.25 * s)), (int(0.24 * s), int(0.12 * s)), (30, 40, 90)),
             ("poly", np.array([[cx - 0.32 * s, cy - 0.75 * s], [cx + 0.32 * s, cy - 0.75 * s], [cx + 0.26 * s, cy + 0.3 * s], [cx - 0.26 * s, cy + 0.3 * s]], np.int32),
              None, (200, 60, 50))]
    for sx in (-1, 1):
        parts.append(("line", (cx + int(sx * 0.3 * s), cy - int(0.65 * s)), (cx + int(sx * 0.62 * s), cy + int(0.05 * s)), (200, 60, 50), int(0.13 * s)))
        parts.append(("line", (cx + int(sx * 0.13 * s), cy + int(0.25 * s)), (cx + int(sx * 0.22 * s), cy + int(1.25 * s)), (60, 50, 40), int(0.17 * s)))
    ow = max(2, int(0.025 * s))
    for target, colour, extra in ((img, (20, 18, 25), ow), (img, None, 0), (mask, 255, ow)):
        for p in parts:
            c = colour if colour is not None else p[3]
            if p[0] == "ell":
                cv2.ellipse(target, p[1], (p[2][0] + extra, p[2][1] + extra), 0, 0, 360, c, -1, cv2.LINE_AA)
            elif p[0] == "poly":
                cv2.fillPoly(target, [p[1]], c, cv2.LINE_AA)
                if extra:
                    cv2.polylines(target, [p[1]], True, c, extra * 2, cv2.LINE_AA)
            else:
                cv2.line(target, p[1], p[2], c, p[4] + extra * 2, cv2.LINE_AA)
    img = np.clip(img + rng.normal(0, 5, img.shape), 0, 255).astype(np.uint8)
    rgba = np.ascontiguousarray(np.dstack([img[..., ::-1], np.full((h, w), 255, np.uint8)]))
    truth = mask > 127
    ys, xs = np.nonzero(truth)
    bw, bh = xs.max() - xs.min(), ys.max() - ys.min()
    box = (max(0, xs.min() - 0.08 * bw), max(0, ys.min() - 0.08 * bh), min(w, xs.max() + 0.08 * bw), min(h, ys.max() + 0.08 * bh))
    return rgba, truth, (cx, cy - int(0.2 * s)), box


def easel_with(rgba):
    e = eu.Easel(False, "")
    e.said.connect(lambda text, bad: said.append(text))
    e.newDoc(rgba.shape[1], rgba.shape[0], "#FFFFFF")
    e.addLayer("pixel")
    lay = e.doc.layer()
    lay["image"] = ez.array_to_image(rgba)
    e.doc.touch(lay)
    return e


def settle(e, limit=60.0):
    """Wait for the tool's answer to come back to the window's thread."""
    t = time.monotonic()
    while e.busy and time.monotonic() - t < limit:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()
    return not e.busy


def drag(e, box, mods=0):
    e.press(box[0], box[1], 1, mods)
    e.move((box[0] + box[2]) / 2, (box[1] + box[3]) / 2, mods)
    e.move(box[2], box[3], mods)
    e.release(box[2], box[3], mods)


def click(e, x, y, mods=0):
    e.press(x, y, 1, mods)
    e.release(x, y, mods)


def sel(e):
    return ez.alpha_of(e.doc.selection) if e.doc.selection is not None else np.zeros((e.doc.h, e.doc.w), np.uint8)


# ============================================================================ always
print("== the tool and its files")
e = eu.Easel(False, "")
e.said.connect(lambda text, bad: said.append(text))
e.newDoc(320, 200, "#FFFFFF")
ok("Select Subject is a pixel tool", "subject" in [t["id"] for t in e.tools] and eu.TOOL_NAMES["subject"] == "Select subject")
said.clear()
e.selectSubject()
ok("Select › Select Subject picks the tool and says how to use it", e.tool == "subject" and any(s.startswith("Select Subject:") for s in said), said)
ok("the network ships with Easel, with its licence", ez.SUBJECT_MODEL.is_file() and ez.SUBJECT_MODEL.stat().st_size > 4_000_000
   and "Apache License" in (ez.SUBJECT_MODEL.parent / "u2netp.LICENSE").read_text(encoding="utf-8"))

print("== without OpenCV")
keep_cv2 = ez.cv2
ez.cv2 = None
try:
    ok("select_subject says it can't (None)", ez.select_subject(np.zeros((40, 40, 4), np.uint8), 20, 20) is None)
    said.clear()
    steps = len(e._undo)
    drag(e, (20, 20, 200, 150))
    ok("the tool says OpenCV is needed, and changes nothing", any("OpenCV" in s for s in said) and e.doc.selection is None and len(e._undo) == steps
       and not e.busy, said)
finally:
    ez.cv2 = keep_cv2

# ============================================================================ with OpenCV
if ez.cv2 is None:
    print("skip  the rest needs OpenCV (python3-opencv, as Sunna OS has it)")
else:
    print("== the cut-out")
    rgba, truth, (cx, cy), box = scene()
    t = time.monotonic()
    a = ez.select_subject(rgba, cx, cy, box)
    ok(f"a box round the character: it's found ({iou(a, truth):.3f} of it, and nothing else), in one piece", iou(a, truth) >= 0.9 and pieces(a) == 1,
       (iou(a, truth), pieces(a)))
    ok("its edge is soft where the picture's is (not cut in hard steps)", ((a > 10) & (a < 245)).any())
    a = ez.select_subject(rgba, cx, cy)
    ok(f"a click on the character: it's found ({iou(a, truth):.3f})", iou(a, truth) >= 0.85 and pieces(a) == 1, (iou(a, truth), pieces(a)))
    see = rgba.copy()
    see[:, :60, 3] = 0
    ok("a click on a see-through part finds nothing", not ez.select_subject(see, 30, 200).any())
    ok("a box too small to hold anything finds nothing", not ez.select_subject(rgba, 10, 10, (10, 10, 12, 12)).any())

    keep_model, keep_net = ez.SUBJECT_MODEL, list(ez._subject_net)
    ez.SUBJECT_MODEL, ez._subject_net[:] = Path(home) / "missing.onnx", []
    try:
        a = ez.select_subject(rgba, cx, cy, box)
        ok(f"without the network a box still works, by GrabCut alone ({iou(a, truth):.3f})", iou(a, truth) >= 0.75, iou(a, truth))
    finally:
        ez.SUBJECT_MODEL, ez._subject_net[:] = keep_model, keep_net

    print("== the tool")
    e = easel_with(rgba)
    e.setTool("subject")
    said.clear()
    e.press(box[0], box[1], 1, 0)
    e.move(box[2], box[3], 0)
    shown = e.overlay().get("rect")
    ok("dragging a box shows the box while it's dragged", shown is not None and abs(shown[1].width() - (box[2] - box[0])) < 1, shown)
    e.release(box[2], box[3], 0)
    ok("the answer comes back", settle(e))
    ok(f"a dragged box selects the character ({iou(sel(e), truth):.3f})", iou(sel(e), truth) >= 0.9 and e._undo[-1][0] == "Select subject",
       (iou(sel(e), truth), said))
    e.undo()
    ok("undo takes the selection back off", e.doc.selection is None)
    click(e, cx, cy)
    settle(e)
    ok(f"a click selects the character ({iou(sel(e), truth):.3f})", iou(sel(e), truth) >= 0.85, iou(sel(e), truth))
    before = sel(e).copy()
    drag(e, box, eu.ALT)
    settle(e)
    ok("Alt and a box takes it away again", (sel(e) > 127).sum() < (before > 127).sum() * 0.1, int((sel(e) > 127).sum()))
    e.deselect()
    said.clear()
    click(e, 30, 30)                                                     # (the health bar's corner: sky, clutter, nothing whole)
    settle(e)
    found = sel(e)
    ok("a click on the empty sky selects no character", iou(found, truth) < 0.1, iou(found, truth))

    e.deselect()
    said.clear()
    drag(e, box)
    ok("while it works, the window says so", e.busy != "")
    drag(e, box)
    ok("and another try then is turned away", any("Still working" in s for s in said), said)
    e.selectAll()                                                        # (the picture changes before the answer comes)
    settle(e)
    ok("an answer for a picture that changed meanwhile is dropped, and said so", any("changed while" in s for s in said) and sel(e).min() == 255, said)

    print("== a big picture")
    big, btruth, (bx, by), bbox = scene(1920, 1080, seed=5)
    t = time.monotonic()
    a = ez.select_subject(big, bx, by, bbox)
    secs = time.monotonic() - t
    ok(f"1920×1080, a box: {secs:.2f} s (under 3), {iou(a, btruth):.3f} found", secs < 3.0 and iou(a, btruth) >= 0.9, (secs, iou(a, btruth)))
    t = time.monotonic()
    a = ez.select_subject(big, bx, by)
    secs = time.monotonic() - t
    ok(f"1920×1080, a click: {secs:.2f} s (under 5), {iou(a, btruth):.3f} found", secs < 5.0 and iou(a, btruth) >= 0.85, (secs, iou(a, btruth)))

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
