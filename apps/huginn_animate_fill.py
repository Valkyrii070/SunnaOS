"""Animate's paint bucket: colour in a space closed off by lines, the way cartoons and anime are coloured. The lines of
every visible layer (or just this one) are drawn into a mask; small gaps in them are closed first (a drawn line rarely
meets the next one exactly); the space clicked in is flooded; and the colour is grown a little under the lines, so no
pale edge shows between colour and line. What's flooded is traced back into a drawing (holes too: eyes stay open),
which goes behind the lines on its layer. A click on colour put down this way recolours it instead.

OpenCV does the flooding and tracing (python3-opencv, which Huginn OS has for its scanner)."""
import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPathStroker

import huginn_animate_doc as ad

GAPS = {"none": 0, "small": 4, "medium": 9, "large": 18}       # gaps closed, in stage units
MOST_PIXELS = 1800                                           # the mask's longer side (finer than that adds nothing)


def _draw_lines(p: QPainter, s: dict, lib: dict, depth: int, k: float) -> None:
    """One drawing's lines into the mask: a line as wide as it's drawn; a shape with no line, its edge."""
    white = QColor("#FFFFFF")
    if s.get("bucket"):
        return                                               # (colour that's already in isn't a wall)
    if s["kind"] in ("symbol", "text"):
        ad.draw_shape(p, s, white, 1.0, lib, depth)
        return
    p.save()
    p.setTransform(ad.shape_matrix(s), True)
    path = ad.shape_path(s)
    scale = max(1e-6, (abs(s.get("sx", 1)) + abs(s.get("sy", 1))) / 2)
    if s.get("stroke") and s.get("sw", 0) > 0:
        if s["kind"] == "path" and s.get("pw") and not s.get("c"):
            p.fillPath(ad.stroke_outline(s.get("pts") or [], s["pw"], s["sw"]), white)
        else:
            st = QPainterPathStroker()
            st.setWidth(s["sw"])
            st.setCapStyle(Qt.PenCapStyle.RoundCap)
            st.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.fillPath(st.createStroke(path), white)
    else:
        st = QPainterPathStroker()
        st.setWidth(1.6 / (k * scale))
        p.fillPath(st.createStroke(path), white)
    p.restore()


def line_mask(doc_w: int, doc_h: int, layers: list, frame: int, lib: dict, origin=(0.0, 0.0), only=None, gap: float = 0.0):
    """The lines as a mask (255 on a line), and the scale it was drawn at: fine enough that a gap of `gap` stage
    units is at least 3 mask pixels across (on an 8K stage the small gap had come to nothing), up to 4800 on a side."""
    k = min(1.0, MOST_PIXELS / max(doc_w, doc_h))
    if gap > 0:
        k = min(1.0, max(k, 3.0 / gap), 4800 / max(doc_w, doc_h))
    w, h = max(1, round(doc_w * k)), max(1, round(doc_h * k))
    img = QImage(w, h, QImage.Format.Format_Grayscale8)
    img.fill(0)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(k, k)
    p.translate(*origin)
    states = ad.layer_states(layers)
    for la in reversed(layers):
        if la.get("kind", "art") != "art" or not states[la["id"]][0] or (only is not None and la["id"] not in only):
            continue
        for s in ad.shapes_at(la, frame):
            _draw_lines(p, s, lib, 0, k)
    p.end()
    ptr = img.constBits()
    a = np.frombuffer(ptr, dtype=np.uint8, count=img.bytesPerLine() * h).reshape(h, img.bytesPerLine())[:, :w].copy()
    return np.where(a >= 64, 255, 0).astype(np.uint8), k


def flood(lines: np.ndarray, seed, gap: float, k: float):
    """The space around `seed` (mask pixels) that the lines close off, with gaps up to `gap` closed, grown under the
    lines; and whether it reached the edge. None when the seed is on a line."""
    import cv2
    h, w = lines.shape
    sx, sy = int(seed[0]), int(seed[1])
    if not (0 <= sx < w and 0 <= sy < h):
        return None, False
    r = max(0, round(gap * k / 2))
    walls = cv2.dilate(lines, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))) if r else lines
    if walls[sy, sx]:
        # (on a line, or in a gap's closing: the nearest open point close by, not the first one found in the square,
        # which could be on the far side of the line)
        x0, y0 = max(0, sx - 3), max(0, sy - 3)
        ys, xs = np.nonzero(walls[y0:sy + 4, x0:sx + 4] == 0)
        if not len(xs):
            return None, False
        near = int(np.argmin((xs + x0 - sx) ** 2 + (ys + y0 - sy) ** 2))
        sx, sy = x0 + int(xs[near]), y0 + int(ys[near])
    room = np.where(walls > 0, 0, 255).astype(np.uint8)
    cv2.floodFill(room, None, (sx, sy), 128)
    region = (room == 128).astype(np.uint8)
    edge = bool(region[0, :].any() or region[-1, :].any() or region[:, 0].any() or region[:, -1].any())
    grow = r + 3                                   # (back over the gap-closing margin, then a little under the line)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * grow + 1, 2 * grow + 1))
    region = cv2.dilate(region, kernel) & ((region > 0) | (walls > 0)).astype(np.uint8)    # (into the lines, never across a gap)
    return region, edge


def trace(region: np.ndarray, k: float, origin=(0.0, 0.0)):
    """A flooded space as points (stage units): its outside, and its holes."""
    import cv2
    found = cv2.findContours(region.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    contours, tree = found[-2], found[-1]
    if not contours or tree is None:
        return [], []
    tree = tree[0]
    outer = max((i for i in range(len(contours)) if tree[i][3] < 0), key=lambda i: cv2.contourArea(contours[i]), default=None)
    if outer is None:
        return [], []

    def pts(c):
        c = cv2.approxPolyDP(c, 0.8, True)
        return [[round(float(q[0][0]) / k - origin[0], 2), round(float(q[0][1]) / k - origin[1], 2)] for q in c]
    holes = []
    child = tree[outer][2]
    while child >= 0:
        if cv2.contourArea(contours[child]) > 6:
            holes.append(pts(contours[child]))
        child = tree[child][0]
    return pts(contours[outer]), [h for h in holes if len(h) > 2]


def fill_shape(outer: list, holes: list, colour: str) -> dict:
    cx = (min(q[0] for q in outer) + max(q[0] for q in outer)) / 2
    cy = (min(q[1] for q in outer) + max(q[1] for q in outer)) / 2
    return {"kind": "path", "x": round(cx, 2), "y": round(cy, 2), "rot": 0, "sx": 1, "sy": 1, "opacity": 1, "closed": True, "bucket": True,
            "pts": [[round(q[0] - cx, 2), round(q[1] - cy, 2)] for q in outer], "subs": [[[round(q[0] - cx, 2), round(q[1] - cy, 2)] for q in h] for h in holes],
            "fill": colour, "stroke": "", "sw": 0}


def bucket(doc_w: int, doc_h: int, layers: list, frame: int, lib: dict, x: float, y: float, colour: str, gap: str = "small",
           origin=(0.0, 0.0), only=None):
    """Fill the space around (x, y) (stage units, before `origin` is added): (shape or None, what to say)."""
    try:
        import cv2  # noqa: F401
    except ImportError:
        return None, "The paint bucket needs OpenCV (python3-opencv), which isn't installed."
    lines, k = line_mask(doc_w, doc_h, layers, frame, lib, origin, only, GAPS.get(gap, 4))
    region, edge = flood(lines, ((x + origin[0]) * k, (y + origin[1]) * k), GAPS.get(gap, 4), k)
    if region is None or not region.any():
        return None, "That's on a line: click inside the space to colour."
    outer, holes = trace(region, k, origin)
    if len(outer) < 3:
        return None, "There's no room there to colour."
    said = "Filled out to the edges: if that wasn't meant, undo and close bigger gaps." if edge else ""
    return fill_shape(outer, holes, colour), said


def contains(s: dict, x: float, y: float) -> bool:
    inv, ok = ad.shape_matrix(s).inverted()
    return ok and ad.shape_path(s).contains(inv.map(QPointF(x, y)))
