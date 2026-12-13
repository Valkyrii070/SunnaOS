"""Easel on a really big picture (48 megapixels and five layers, or the size given): what you wait for, and the memory.
Prints timings and memory; nothing is asserted (easel_round13_test.py checks the pictures are right).

    easel_big_check.py /src [width height]          (as an ordinary user)
"""
import os as _os
import sys as _sys
if _os.geteuid() == 0:
    _sys.exit("run this as an ordinary user")
import gc  # noqa: E402
import os  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402

home = tempfile.mkdtemp(prefix="easelbig-")
os.environ.update(HOME=home, XDG_DATA_HOME=home + "/d", XDG_CONFIG_HOME=home + "/c", XDG_CACHE_HOME=home + "/cache", QT_QPA_PLATFORM="offscreen")
SRC = sys.argv[1] if len(sys.argv) > 1 else "/src"
W, H = (int(sys.argv[2]), int(sys.argv[3])) if len(sys.argv) > 3 else (8000, 6000)
sys.path.insert(0, SRC + "/apps")
sys.path.insert(0, SRC + "/shell")
from PySide6.QtCore import QRectF  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

app = QGuiApplication(sys.argv[:1])
import huginn_easel_ui as eu  # noqa: E402

VIEW = (1400, 860)                       # the canvas's size on screen


def rss():
    with open("/proc/self/statm") as f:
        return int(f.read().split()[1]) * 4096 // (1 << 20)


def line(label, ms, extra=""):
    print(f"  {label:58s} {ms:8.0f} ms   {extra}", flush=True)


def timed(label, fn, n=1):
    t = time.time()
    for _ in range(n):
        out = fn()
    line(label, (time.time() - t) * 1000 / n, f"({rss()} MB)")
    return out


def show(e, zoom, cx=None, cy=None):
    """Look at the picture as the canvas would: at this zoom, centred on (cx, cy)."""
    e.zoom = zoom
    cx = W / 2 if cx is None else cx
    cy = H / 2 if cy is None else cy
    vw, vh = VIEW[0] / zoom, VIEW[1] / zoom
    if hasattr(e, "setViewport"):
        e.setViewport(QRectF(cx - vw / 2, cy - vh / 2, vw, vh), zoom)
    return frame(e)


def frame(e):
    return e.render_view() if hasattr(e, "render_view") else e.render()


def stroke(e, y, x0, x1, frames=True):
    e.press(x0, y, 1, 0)
    times = []
    for k in range(1, 31):
        t = time.time()
        e.move(x0 + k * (x1 - x0) / 30, y + (30 if k % 2 else -30), 0)
        if frames:
            frame(e)
        times.append((time.time() - t) * 1000)
    t = time.time()
    e.release(x1, y, 0)
    frame(e)
    return max(times), sum(times) / len(times), (time.time() - t) * 1000


print(f"{W} x {H} ({W * H / 1e6:.0f} MP), memory at the start {rss()} MB", flush=True)
e = eu.Easel(False, "")
timed("new picture", lambda: e.newDoc(W, H, "#FFFFFF"))
e.setTool("brush")
e.setBrush("size", 60)
fit = min(VIEW[0] / W, VIEW[1] / H)
show(e, fit)
for k in range(4):
    e.addLayer("pixel")
    stroke(e, H * (0.2 + 0.15 * k), 200, W - 200, frames=False)
e.selectLayer(e.doc.layers[-1]["id"])
e.addAdjustment("colour")
e.setAdjust("hue", 0.15)
e.selectLayer(e.doc.layers[3]["id"])
e.markFx()
e.setFx("shadow", "on", True)
e.selectLayer(e.doc.layers[2]["id"])
print(f"five layers, an adjustment on top and a shadow on one: {rss()} MB, {len(e._undo)} steps of undo kept", flush=True)

print("fitted to the window:")
timed("the canvas drawn after a change to one layer", lambda: (e.doc.touch(e.doc.layers[1]), show(e, fit)), 2)
mx, mean, rel = stroke(e, H * 0.5, W * 0.2, W * 0.8)
line("a brush stroke: each frame", mean, f"(slowest {mx:.0f}, letting go {rel:.0f})")
adj = next(l for l in e.doc.layers if l["kind"] == "adjust")
here = e.doc.active
e.selectLayer(adj["id"])
timed("dragging an adjustment's slider: two steps", lambda: (e.setAdjust("hue", 0.2), frame(e), e.setAdjust("hue", 0.15), frame(e)), 2)
e.selectLayer(here)
timed("moving a layer (press, two steps, let go)", lambda: (e.setTool("move"), e.press(50, 50, 1, 0), e.move(180, 120, 0), frame(e), e.move(220, 160, 0), frame(e), e.release(220, 160, 0)))
e.setTool("brush")

print("at 100% (the middle of the picture):")
timed("the canvas drawn", lambda: show(e, 1.0), 2)
timed("panning a screenful and back: drawn twice", lambda: (show(e, 1.0, W / 2 + VIEW[0]), show(e, 1.0)), 1)
mx, mean, rel = stroke(e, H / 2, W / 2 - 500, W / 2 + 500)
line("a brush stroke: each frame", mean, f"(slowest {mx:.0f}, letting go {rel:.0f})")
e.selectLayer(adj["id"])
timed("dragging an adjustment's slider: two steps", lambda: (e.setAdjust("hue", 0.2), frame(e), e.setAdjust("hue", 0.15), frame(e)), 2)
e.selectLayer(here)

print("commands:")
timed("Undo", lambda: (e.undo(), frame(e)))
timed("Redo", lambda: (e.redo(), frame(e)))
timed("Blur the layer", lambda: (e.applyFilter("blur", 0.3), frame(e)))
show(e, fit)
for k in range(20):
    stroke(e, H * (0.1 + 0.04 * k), 300, W * 0.4, frames=False)
gc.collect()
print(f"memory after 20 more strokes ({len(e._undo)} steps of undo kept): {rss()} MB", flush=True)
p = home + "/big.easel"
timed("Save", lambda: e.saveAs(p))
print(f"  {'':58s} {os.path.getsize(p) / 1e6:8.1f} MB on disk", flush=True)
e.closeDoc()
gc.collect()
timed("Open it again (and draw it fitted)", lambda: (e.open(p), show(e, fit)))
print(f"memory with it open: {rss()} MB", flush=True)
sys.stdout.flush()
os._exit(0)
