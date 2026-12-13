"""Easel, round four: the parts that don't need a window. Layer styles (shadows, glows, outlines, overlays),
the structure of layer groups, smart objects and their filters, the effect brushes (dodge, burn, sponge,
soften, sharpen, smudge) and liquify."""
import json
import math

import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPolygonF, QTransform

try:
    import cv2
except ImportError:                                           # the outlines are made with blurs instead
    cv2 = None

FMT = QImage.Format.Format_ARGB32_Premultiplied


def _arr(img: QImage) -> np.ndarray:
    """A premultiplied ARGB32 image as rows × columns × (B, G, R, A) floats 0..1, a copy."""
    img = img.convertToFormat(FMT)
    w, h = img.width(), img.height()
    a = np.frombuffer(img.constBits(), np.uint8, count=img.bytesPerLine() * h).reshape(h, img.bytesPerLine())[:, :w * 4]
    return a.reshape(h, w, 4).astype(np.float32) / 255.0


def _img(a: np.ndarray, own: bool = False) -> QImage:
    """Floats 0..1 back to a picture. `own`: a is the caller's to spoil (worked in place: the same numbers, without
    three more pictures' worth of memory made and filled)."""
    h, w = a.shape[:2]
    if a.dtype == np.uint8:
        data = np.ascontiguousarray(a)
    elif own:
        a *= 255.0
        a += 0.5
        np.clip(a, 0, 255, out=a)
        data = np.ascontiguousarray(a.astype(np.uint8))
    else:
        data = np.ascontiguousarray(np.clip(a * 255.0 + 0.5, 0, 255).astype(np.uint8))
    return QImage(data.data, w, h, w * 4, FMT).copy()


def _arr8(img: QImage) -> np.ndarray:
    """_arr as bytes (B, G, R, A 0..255), a copy: a quarter of the memory, for what a big picture keeps a while."""
    img = img.convertToFormat(FMT)
    w, h = img.width(), img.height()
    a = np.frombuffer(img.constBits(), np.uint8, count=img.bytesPerLine() * h).reshape(h, img.bytesPerLine())[:, :w * 4]
    return a.reshape(h, w, 4).copy()


def _rgb(colour: str) -> np.ndarray:
    c = QColor(colour or "#000000")
    return np.array([c.blueF(), c.greenF(), c.redF()], np.float32)


# ------------------------------------------------------------------ blurs and outlines
def box_blur(a: np.ndarray, r: int, axis: int) -> np.ndarray:
    """A running mean 2r + 1 wide along one axis (edges repeated)."""
    if r < 1:
        return a
    pad = [(0, 0)] * a.ndim
    pad[axis] = (r + 1, r)
    c = np.cumsum(np.pad(a, pad, mode="edge"), axis=axis, dtype=np.float64)
    n = a.shape[axis]
    hi = np.take(c, np.arange(2 * r + 1, 2 * r + 1 + n), axis=axis)
    lo = np.take(c, np.arange(0, n), axis=axis)
    return ((hi - lo) / (2 * r + 1)).astype(np.float32)


def blur(a: np.ndarray, sigma: float) -> np.ndarray:
    """Very nearly a Gaussian: three box blurs each way."""
    if sigma < 0.4:
        return a
    if cv2 is not None:
        k = int(sigma * 3) * 2 + 1
        return cv2.GaussianBlur(a, (k, k), sigma, borderType=cv2.BORDER_REPLICATE)
    r = max(1, int(round(math.sqrt(12 * sigma * sigma / 3 + 1) / 2)))
    out = a
    for _ in range(3):
        out = box_blur(box_blur(out, r, 0), r, 1)
    return out


def distance_outside(alpha: np.ndarray) -> np.ndarray:
    """How far each pixel is from the shape (0 inside), in pixels."""
    inside = (alpha >= 0.5).astype(np.uint8)
    if cv2 is not None:
        return cv2.distanceTransform(1 - inside, cv2.DIST_L2, 5).astype(np.float32)
    d = np.where(inside > 0, 0.0, 1e6).astype(np.float32)                    # chamfer distance, two passes
    for y in range(d.shape[0]):
        if y:
            d[y] = np.minimum(d[y], d[y - 1] + 1)
    for y in range(d.shape[0] - 2, -1, -1):
        d[y] = np.minimum(d[y], d[y + 1] + 1)
    for x in range(1, d.shape[1]):
        d[:, x] = np.minimum(d[:, x], d[:, x - 1] + 1)
    for x in range(d.shape[1] - 2, -1, -1):
        d[:, x] = np.minimum(d[:, x], d[:, x + 1] + 1)
    return d


def distance_inside(alpha: np.ndarray) -> np.ndarray:
    return distance_outside(1.0 - alpha)


def _shift(a: np.ndarray, dx: float, dy: float) -> np.ndarray:
    """Moved by whole pixels (what goes off the edge is lost; what comes in is empty)."""
    dx, dy = int(round(dx)), int(round(dy))
    out = np.zeros_like(a)
    h, w = a.shape[:2]
    ys, yd = (slice(0, h - dy), slice(dy, h)) if dy >= 0 else (slice(-dy, h), slice(0, h + dy))
    xs, xd = (slice(0, w - dx), slice(dx, w)) if dx >= 0 else (slice(-dx, w), slice(0, w + dx))
    if (ys.stop or h) > (ys.start or 0) and (xs.stop or w) > (xs.start or 0):
        out[yd, xd] = a[ys, xs]
    return out


# ------------------------------------------------------------------ layer styles
STYLES = {
    "shadow": {"name": "Drop shadow", "on": False, "colour": "#000000", "opacity": 0.55, "angle": 120.0, "distance": 12.0, "size": 14.0, "spread": 0.0},
    "glow": {"name": "Outer glow", "on": False, "colour": "#FFE48A", "opacity": 0.75, "size": 18.0, "spread": 0.1},
    "stroke": {"name": "Outline", "on": False, "colour": "#14171C", "opacity": 1.0, "width": 4.0, "where": "outside"},
    "inner": {"name": "Inner shadow", "on": False, "colour": "#000000", "opacity": 0.5, "angle": 120.0, "distance": 6.0, "size": 8.0, "blend": "multiply"},
    "innerglow": {"name": "Inner glow", "on": False, "colour": "#FFF4C2", "opacity": 0.75, "size": 10.0, "choke": 0.0, "source": "edge", "blend": "screen"},
    "overlay": {"name": "Colour overlay", "on": False, "colour": "#E5484D", "opacity": 1.0, "blend": "normal"},
    "gradient": {"name": "Gradient overlay", "on": False, "gradient": "sunset", "angle": 90.0, "scale": 1.0, "reverse": False, "opacity": 1.0, "blend": "normal"},
    "bevel": {"name": "Bevel and emboss", "on": False, "kind": "inner", "direction": "up", "depth": 1.0, "size": 8.0, "soften": 1.0, "angle": 120.0,
              "altitude": 30.0, "highlight": "#FFFFFF", "hopacity": 0.75, "hblend": "screen", "shadowc": "#000000", "sopacity": 0.75, "sblend": "multiply"},
    "fill": {"name": "Fill", "on": False, "amount": 1.0},
}
# the choices a style's setting can have (the rest are numbers, colours and switches)
CHOICES = {"where": ("outside", "centre", "inside"), "source": ("edge", "centre"), "kind": ("inner", "outer", "emboss", "pillow"),
           "direction": ("up", "down"), "blend": None, "hblend": None, "sblend": None, "gradient": None}
COLOURS = ("colour", "highlight", "shadowc")
SWITCHES = ("on", "reverse")
# blends a style that sits on the layer can have: worked out against the layer's own pixels (see _atop_blend)
FX_BLENDS = ("normal", "multiply", "screen", "overlay", "soft", "add", "darken", "lighten")
# gradients an overlay can be (Easel's own, as huginn_easel.GRADIENTS has them; "bw" black to white)
FX_GRADIENTS = {"bw": ("Black to White", [(0, "#000000"), (1, "#FFFFFF")]),
                "sunset": ("Sunset", [(0, "#1B1464"), (0.35, "#8E2A8B"), (0.62, "#E8505B"), (0.82, "#F9A03F"), (1, "#FFE9A8")]),
                "sky": ("Sky", [(0, "#0B3C7D"), (0.5, "#3F8FE0"), (0.85, "#BFE1FF"), (1, "#FFFFFF")]),
                "fire": ("Fire", [(0, "#000000"), (0.3, "#7A0A00"), (0.55, "#E8450A"), (0.8, "#FFC21A"), (1, "#FFFFE0")]),
                "chrome": ("Chrome", [(0, "#F4F7FA"), (0.42, "#8D99A6"), (0.5, "#2B3138"), (0.58, "#B9C3CC"), (1, "#FFFFFF")]),
                "gold": ("Gold", [(0, "#5B3A00"), (0.3, "#D9A521"), (0.5, "#FFF3B0"), (0.7, "#D9A521"), (1, "#6B4500")]),
                "spectrum": ("Spectrum", [(0, "#FF0000"), (0.17, "#FFFF00"), (0.33, "#00FF00"), (0.5, "#00FFFF"), (0.67, "#0000FF"), (0.83, "#FF00FF"), (1, "#FF0000")]),
                "aurora": ("Aurora", [(0, "#05101F"), (0.4, "#0E6B5C"), (0.65, "#3DDC97"), (0.85, "#9B5DE5"), (1, "#0B1026")])}
# looks to start from: a few styles together, put on with one click (each replaces the layer's styles)
PRESETS = {
    "soft": ("Soft shadow", {"shadow": {"on": True, "opacity": 0.35, "distance": 8.0, "size": 22.0}}),
    "sticker": ("Sticker", {"stroke": {"on": True, "colour": "#FFFFFF", "width": 10.0, "where": "outside"},
                            "shadow": {"on": True, "opacity": 0.4, "distance": 6.0, "size": 10.0}}),
    "neon": ("Neon", {"glow": {"on": True, "colour": "#3DF2FF", "opacity": 0.9, "size": 26.0, "spread": 0.25},
                      "innerglow": {"on": True, "colour": "#FFFFFF", "opacity": 0.8, "size": 6.0, "blend": "screen"}}),
    "embossed": ("Embossed", {"bevel": {"on": True, "kind": "inner", "size": 10.0, "soften": 2.0, "depth": 1.2},
                              "shadow": {"on": True, "opacity": 0.3, "distance": 4.0, "size": 8.0}}),
    "pressed": ("Pressed in", {"inner": {"on": True, "opacity": 0.6, "distance": 4.0, "size": 6.0},
                               "bevel": {"on": True, "kind": "pillow", "size": 6.0, "depth": 0.8}}),
    "gold": ("Gold letters", {"gradient": {"on": True, "gradient": "gold", "angle": 90.0},
                              "bevel": {"on": True, "kind": "inner", "size": 6.0, "soften": 1.0, "depth": 1.5},
                              "shadow": {"on": True, "opacity": 0.45, "distance": 5.0, "size": 9.0}}),
}


def style_of(layer: dict, key: str) -> dict:
    out = {k: v for k, v in STYLES[key].items() if k != "name"}
    out.update((layer.get("fx") or {}).get(key) or {})
    return out


def has_fx(layer: dict) -> bool:
    return any(((layer.get("fx") or {}).get(k) or {}).get("on") for k in STYLES)


SIZED = {"shadow": ("distance", "size"), "glow": ("size",), "stroke": ("width",), "inner": ("distance", "size"), "innerglow": ("size",),
         "bevel": ("size", "soften")}


def fx_reach(layer: dict) -> int:
    """How far a layer's styles reach past what's painted on it, in pixels (a shadow's distance and blur, a glow,
    an outline, an outer bevel; an inner glow's blur too, which looks that far outside): a window of the styled layer
    only needs that much more of the layer round it to be exact."""
    reach = 0.0
    for key in STYLES:
        st = style_of(layer, key)
        if not st.get("on"):
            continue
        size = float(st.get("size", 0) or 0)
        if key == "bevel":
            reach = max(reach, size * 2.0 + float(st.get("soften", 0) or 0) * 3.0 + 2.0)
            continue
        reach = max(reach, float(st.get("distance", 0) or 0) + 2.0 * size + 3.0 * size * float(st.get("spread", 0) or 0) + float(st.get("width", 0) or 0))
    return int(math.ceil(reach)) + 8


def fx_at(layer: dict, k: int) -> dict:
    """The layer with its styles' distances and sizes at 1/k: for drawing its styles on a 1/k copy of it (what the
    canvas shows of a big picture), which looks the same at that size and costs 1/k² as much."""
    fx = {}
    for key, v in (layer.get("fx") or {}).items():
        v = dict(v or {})
        if key in SIZED:
            full = style_of(layer, key)
            for prop in SIZED[key]:
                v[prop] = float(full[prop]) / k
        fx[key] = v
    return dict(layer, fx=fx)


def _flat(alpha: np.ndarray, colour: str, opacity: float) -> np.ndarray:
    """A plain colour with this coverage, premultiplied."""
    out = np.empty(alpha.shape + (4,), np.float32)
    a = out[..., 3]
    np.multiply(alpha, opacity, out=a)
    np.clip(a, 0, 1, out=a)
    np.multiply(_rgb(colour)[None, None, :], a[..., None], out=out[..., :3])
    return out


def _over(top: np.ndarray, under: np.ndarray) -> np.ndarray:
    """top over under (premultiplied). An under of None is nothing: top itself."""
    if under is None:
        return top
    if top is None:
        return under
    out = under * (1.0 - top[..., 3:4])
    out += top
    return out


def _atop(top: np.ndarray, base: np.ndarray, cover: np.ndarray = None) -> np.ndarray:
    """top drawn only where base is, base's coverage kept. `cover`: the layer's shape when its own pixels are faded
    (Fill below 100%): what's drawn on it still covers the whole shape."""
    ab = base[..., 3:4] if cover is None else cover[..., None]
    return top * ab + base * (1.0 - top[..., 3:4])


def _mix(mode: str, cb: np.ndarray, cs: np.ndarray) -> np.ndarray:
    """A separable blend of a colour cs onto cb (both straight, 0..1), as W3C's compositing defines them."""
    if mode == "multiply":
        return cb * cs
    if mode == "screen":
        return cb + cs - cb * cs
    if mode == "overlay":
        return np.where(cb <= 0.5, 2 * cb * cs, 1 - 2 * (1 - cb) * (1 - cs))
    if mode == "soft":
        d = np.where(cb <= 0.25, ((16 * cb - 12) * cb + 4) * cb, np.sqrt(np.maximum(cb, 0)))
        return np.where(cs <= 0.5, cb - (1 - 2 * cs) * cb * (1 - cb), cb + (2 * cs - 1) * (d - cb))
    if mode == "add":
        return np.minimum(1.0, cb + cs)
    if mode == "darken":
        return np.minimum(cb, cs)
    if mode == "lighten":
        return np.maximum(cb, cs)
    return cs


def _atop_blend(top: np.ndarray, base: np.ndarray, mode: str, cover: np.ndarray = None) -> np.ndarray:
    """_atop with a blend: the style's colour mixed with the layer's own pixels under it (multiply darkens what's
    there, screen lightens it…), then drawn only where the layer is. Normal is _atop itself, to the last bit."""
    if mode not in FX_BLENDS or mode == "normal":
        return _atop(top, base, cover)
    ts, tb = top[..., 3:4], base[..., 3:4]
    shape = tb if cover is None else cover[..., None]
    cs = np.where(ts > 0, top[..., :3] / np.maximum(ts, 1e-6), 0)
    cb = np.where(tb > 0, base[..., :3] / np.maximum(tb, 1e-6), 0)
    there = np.clip(np.where(shape > 0, tb / np.maximum(shape, 1e-6), 0), 0, 1)     # how much of the layer's own is under it
    mixed = (1 - there) * cs + there * _mix(mode, cb, cs)
    out = np.empty_like(base)
    out[..., :3] = mixed * ts * shape + base[..., :3] * (1 - ts)
    out[..., 3:4] = ts * shape + tb * (1 - ts)
    return out


def _gradient_lut(key: str, reverse: bool) -> np.ndarray:
    """A gradient as 256 premultiplied-ready BGR colours (0..1)."""
    stops = FX_GRADIENTS.get(key, FX_GRADIENTS["bw"])[1]
    t = np.linspace(0, 1, 256)
    xs = [s[0] for s in stops]
    cols = [QColor(s[1]) for s in stops]
    out = np.stack([np.interp(t, xs, [c.blueF() for c in cols]), np.interp(t, xs, [c.greenF() for c in cols]),
                    np.interp(t, xs, [c.redF() for c in cols])], axis=1).astype(np.float32)
    return out[::-1].copy() if reverse else out


def _heights(alpha: np.ndarray, kind: str, size: float) -> tuple:
    """A bevel's surface from the shape: (height inside, height outside), each 0..1 (None where the kind has none).
    Inner: rises from the edge inward over `size`; outer: from the edge outward; emboss: both, one slope; pillow:
    both rising away from the edge, so the edge is pressed in."""
    size = max(0.5, size)
    smooth = lambda h: h * h * (3 - 2 * h)                    # noqa: E731  (a smooth shoulder, not a chisel)
    inside = smooth(np.clip(distance_inside(alpha) / size, 0, 1)) if kind in ("inner", "emboss", "pillow") else None
    outside = None
    if kind in ("outer", "emboss", "pillow"):
        d = np.clip(distance_outside(alpha) / size, 0, 1)
        outside = smooth(d) if kind == "pillow" else smooth(1 - d)
    return inside, outside


def _bevel_light(alpha: np.ndarray, st: dict) -> tuple:
    """A bevel's light and shade (each 0..1 per pixel): the surface's slope against a light from `angle` at
    `altitude`, as Photoshop lights its bevels."""
    kind, size = st["kind"], float(st["size"])
    inside, outside = _heights(alpha, kind, size)
    a = alpha
    if kind == "emboss":
        h = np.where(a >= 0.5, 0.5 + 0.5 * inside, 0.5 * outside)
    elif kind == "pillow":
        h = np.where(a >= 0.5, inside, outside)
    elif kind == "outer":
        h = np.where(a >= 0.5, 1.0, outside)
    else:
        h = inside
    h = h.astype(np.float32)
    if float(st.get("soften", 0) or 0) > 0:
        h = blur(h, float(st["soften"]))
    if st.get("direction") == "down":
        h = -h
    s = float(st.get("depth", 1.0)) * max(0.5, size)
    gy, gx = np.gradient(h)
    nx, ny, nz = -gx * s, -gy * s, np.ones_like(h)
    norm = np.sqrt(nx * nx + ny * ny + nz * nz)
    th, al = math.radians(float(st.get("angle", 120))), math.radians(max(1.0, min(90.0, float(st.get("altitude", 30)))))
    lx, ly, lz = math.cos(th) * math.cos(al), -math.sin(th) * math.cos(al), math.sin(al)     # (y runs down the picture)
    shade = (nx * lx + ny * ly + nz * lz) / norm
    flat = lz
    light = np.clip((shade - flat) / max(1e-3, 1 - flat), 0, 1)
    dark = np.clip((flat - shade) / max(1e-3, flat), 0, 1)
    return light, dark


def _box_of(alpha: np.ndarray):
    """The rows and columns that hold anything: (y0, y1, x0, x1), or None for an empty picture."""
    rows = np.flatnonzero(alpha.any(axis=1))
    if not len(rows):
        return None
    cols = np.flatnonzero(alpha.any(axis=0))
    return int(rows[0]), int(rows[-1]) + 1, int(cols[0]), int(cols[-1]) + 1


def render_fx(img: QImage, layer: dict, at=(0, 0, 1), box=None) -> QImage:
    """A layer's picture with its styles, as Photoshop stacks them: under it the drop shadow, the outer glow, the
    outside of a bevel and an outside outline; then its own pixels (faded by Fill), and on them, only where it is, a
    gradient overlay, a colour overlay, an inner glow, an inner shadow, an inside outline and the bevel's light and
    shade (each with its blend, against the layer's own pixels). Worked out only round what the layer holds (and as
    far as the styles reach): a styled line of text on a big picture costs the text's size, not the picture's.
    `at` (x, y, k): where this picture sits in the document and how many times smaller it is (a window, a small copy);
    `box` (x, y, w, h): the layer's whole content in the document, which a gradient overlay spans (None: this
    picture's own)."""
    if not has_fx(layer):
        return img
    full = _arr(img)
    alpha_all = full[..., 3]
    found = _box_of(alpha_all > 0)
    if found is None:
        return img
    m = fx_reach(layer)
    h, w = alpha_all.shape
    y0, y1, x0, x1 = max(0, found[0] - m), min(h, found[1] + m), max(0, found[2] - m), min(w, found[3] + m)
    whole = (y0, y1, x0, x1) == (0, h, 0, w)
    base = full if whole else full[y0:y1, x0:x1].copy()
    out = _styled(base, layer, (at[0] + x0 * at[2], at[1] + y0 * at[2], at[2]),
                  box if box is not None else (at[0] + found[2] * at[2], at[1] + found[0] * at[2], (found[3] - found[2]) * at[2], (found[1] - found[0]) * at[2]))
    if whole:
        return _img(out, own=True)
    canvas = np.zeros_like(full)
    canvas[y0:y1, x0:x1] = out
    return _img(canvas, own=True)


def _styled(base: np.ndarray, layer: dict, at: tuple, box: tuple) -> np.ndarray:
    alpha = base[..., 3]
    shape = None
    out = base
    under = None                                              # (nothing under it yet: no all-clear picture to put things on)
    s = style_of(layer, "shadow")
    if s["on"]:
        a = alpha
        if s["spread"] > 0:
            a = np.clip(blur(alpha, max(0.5, s["size"] * s["spread"])) * (1 + 4 * s["spread"]), 0, 1)
        ang = math.radians(s["angle"])
        a = _shift(a, -math.cos(ang) * s["distance"], math.sin(ang) * s["distance"])     # the light comes from the angle
        under = _over(under, _flat(blur(a, s["size"] / 2), s["colour"], s["opacity"]))
    g = style_of(layer, "glow")
    if g["on"]:
        a = np.clip(blur(alpha, g["size"] / 2) * (1 + 6 * g["spread"]), 0, 1)
        under = _over(_flat(a, g["colour"], g["opacity"]), under)
    b = style_of(layer, "bevel")
    if b["on"]:
        light, dark = _bevel_light(alpha, b)
        if b["kind"] != "inner":                              # its outside part lies under the layer, past its edge
            out_side = np.clip(1.0 - alpha, 0, 1)
            under = _over(_flat(dark * out_side, b["shadowc"], b["sopacity"]), under)
            under = _over(_flat(light * out_side, b["highlight"], b["hopacity"]), under)
    st = style_of(layer, "stroke")
    w = max(0.0, float(st["width"]))
    fill = style_of(layer, "fill")
    faded = fill["on"] and float(fill["amount"]) < 1
    if st["on"] and w > 0 and st["where"] in ("outside", "centre"):
        reach = w if st["where"] == "outside" else w / 2
        a = np.clip(reach + 1.0 - distance_outside(alpha), 0, 1)              # distances are between pixel centres; the edge is half a pixel in
        if faded:                                             # (the layer's own pixels don't cover what's under them: only the ring)
            a = np.clip(a - alpha, 0, 1)
        else:
            a = np.maximum(a, alpha) if st["where"] == "outside" else a
        under = _over(_flat(a, st["colour"], st["opacity"]), under)
    if faded:                                                 # its own pixels faded; what's drawn on it still covers the shape
        shape = alpha.copy()
        out = base * max(0.0, float(fill["amount"]))
    gr = style_of(layer, "gradient")
    if gr["on"]:
        ox, oy, k = at
        hh, ww = alpha.shape
        bx, by, bw, bh = box
        ph = math.radians(float(gr["angle"]))
        dx, dy = math.cos(ph), -math.sin(ph)                  # (90°: from the bottom up)
        span = max(1.0, (abs(bw * dx) + abs(bh * dy)) * max(0.05, float(gr["scale"])))
        xs = ox + (np.arange(ww, dtype=np.float32) + 0.5) * k - (bx + bw / 2)
        ys = oy + (np.arange(hh, dtype=np.float32) + 0.5) * k - (by + bh / 2)
        t = np.clip((xs[None, :] * dx + ys[:, None] * dy) / span + 0.5, 0, 1)
        lut = _gradient_lut(gr["gradient"], bool(gr["reverse"]))
        a = np.full(alpha.shape, max(0.0, min(1.0, float(gr["opacity"]))), np.float32)
        top = np.empty(alpha.shape + (4,), np.float32)
        top[..., :3] = lut[(t * 255 + 0.5).astype(np.int32)] * a[..., None]
        top[..., 3] = a
        out = _atop_blend(top, out, gr["blend"], shape)
    o = style_of(layer, "overlay")
    if o["on"]:
        top = _flat(np.ones_like(alpha), o["colour"], o["opacity"])
        out = _atop(top, out, shape) if o.get("blend", "normal") == "normal" else _atop_blend(top, out, o["blend"], shape)
    ig = style_of(layer, "innerglow")
    if ig["on"]:
        e = np.clip(blur(np.clip(1.0 - alpha, 0, 1), ig["size"] / 2) * (1 + 6 * float(ig["choke"])), 0, 1)
        out = _atop_blend(_flat(e if ig["source"] == "edge" else 1.0 - e, ig["colour"], ig["opacity"]), out, ig["blend"], shape)
    n = style_of(layer, "inner")
    if n["on"]:
        ang = math.radians(n["angle"])
        hole = 1.0 - _shift(alpha, -math.cos(ang) * n["distance"], math.sin(ang) * n["distance"])   # beyond the edge counts as outside
        a = blur(hole, n["size"] / 2)
        top = _flat(a, n["colour"], n["opacity"])
        out = _atop(top, out, shape) if n.get("blend", "multiply") in ("normal", "multiply") and n["colour"].upper() == "#000000" \
            else _atop_blend(top, out, n["blend"], shape)     # (black: multiply is the same as normal, and stays as it was)
    if st["on"] and w > 0 and st["where"] in ("inside", "centre"):
        reach = w if st["where"] == "inside" else w / 2
        a = np.clip(reach + 1.0 - distance_inside(alpha), 0, 1)
        out = _atop(_flat(a, st["colour"], st["opacity"]), out, shape)
    if b["on"] and b["kind"] != "outer":
        inside = np.clip(alpha, 0, 1)
        out = _atop_blend(_flat(dark * inside, b["shadowc"], b["sopacity"]), out, b["sblend"], shape)
        out = _atop_blend(_flat(light * inside, b["highlight"], b["hopacity"]), out, b["hblend"], shape)
    return _over(out, under)


# ------------------------------------------------------------------ layer groups (in a flat list, bottom first)
def ancestors(layers: list, layer: dict) -> list:
    """The groups a layer is in, innermost first."""
    by_id = {l["id"]: l for l in layers}
    out, g = [], layer.get("group")
    while g and g in by_id and len(out) < 64:
        out.append(g)
        g = by_id[g].get("group")
    return out


def tree(layers: list) -> list:
    """The layers as nested lists: a layer, or ("group", header, [what's inside]), bottom first. Membership comes
    from each layer's "group"; order from where they are in the list (a group's place is its header's)."""
    by_id = {l["id"]: l for l in layers}
    kids = {}
    for l in layers:
        g = l.get("group")
        kids.setdefault(g if g in by_id and by_id[g]["kind"] == "group" else None, []).append(l)

    def build(gid, seen):
        out = []
        for l in kids.get(gid, []):
            if l["kind"] == "group":
                if l["id"] in seen:
                    continue
                out.append(("group", l, build(l["id"], seen | {l["id"]})))
            else:
                out.append(l)
        return out
    return build(None, frozenset())


def flatten_tree(items: list) -> list:
    out = []
    for it in items:
        if isinstance(it, tuple):
            out += flatten_tree(it[2])
            out.append(it[1])
        else:
            out.append(it)
    return out


def break_cycles(layers: list) -> None:
    """Groups inside each other in a ring (A in B, B in A: only a damaged or made-up file does that) can't be drawn:
    the ring is cut where it's found, the group there taken out to the top, so every layer in it is kept."""
    by_id = {l["id"]: l for l in layers}
    for l in layers:
        seen, g = [l["id"]], l.get("group")
        while g and g in by_id:
            if g in seen:                                     # round again: the layer that closed the ring leaves its group
                by_id[seen[-1]]["group"] = None
                break
            seen.append(g)
            g = by_id[g].get("group")


def normalize(layers: list) -> list:
    """The list put back in order: each group's insides just below its header, together. Every layer comes out."""
    by_id = {l["id"]: l for l in layers}
    for l in layers:                                          # a layer in a group that's gone is in no group
        if l.get("group") and (l["group"] not in by_id or by_id[l["group"]]["kind"] != "group"):
            l["group"] = None
    break_cycles(layers)
    out = flatten_tree(tree(layers))
    if len(out) != len(layers):                               # (anything still left out: kept, at the top level)
        got = {id(l) for l in out}
        for l in layers:
            if id(l) not in got:
                l["group"] = None
        out = flatten_tree(tree(layers))
    return out


def span(layers: list, gid: str) -> tuple:
    """(first, header) indices: a group's insides are layers[first:header]."""
    k = next((i for i, l in enumerate(layers) if l["id"] == gid), -1)
    if k < 0:
        return -1, -1
    first = k
    while first > 0 and gid in ancestors(layers, layers[first - 1]):
        first -= 1
    return first, k


def depth(layers: list, layer: dict) -> int:
    return len(ancestors(layers, layer))


# ------------------------------------------------------------------ smart objects
def smart_place(src: QImage, box_x: float, box_y: float) -> dict:
    return {"cx": box_x + src.width() / 2, "cy": box_y + src.height() / 2, "sx": 1.0, "sy": 1.0, "rot": 0.0, "flipx": False, "flipy": False}


def place_matrix(place: dict, w: int, h: int) -> QTransform:
    if place.get("quad"):
        return quad_matrix(w, h, place["quad"])
    return (QTransform().translate(place["cx"], place["cy"]).rotate(place.get("rot", 0))
            .scale(place["sx"] * (-1 if place.get("flipx") else 1), place["sy"] * (-1 if place.get("flipy") else 1)).translate(-w / 2, -h / 2))


def smart_render(layer: dict, w: int, h: int, filter_array=None) -> QImage:
    """A smart object as it shows: its original, placed (every transform drawn from the original), then its
    filters in order."""
    src = layer["source"]
    out = QImage(w, h, FMT)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setTransform(place_matrix(layer["place"], src.width(), src.height()))
    p.drawImage(0, 0, src)
    p.end()
    filters = [f for f in layer.get("sfilters") or [] if f.get("on", True)]
    if filters and filter_array is not None:
        from huginn_easel import array_to_image, image_to_array
        arr = image_to_array(out)
        for f in filters:
            arr = filter_array(arr, f["name"], float(f.get("amount", 0.4)))
        out = array_to_image(arr)
    return out


# ------------------------------------------------------------------ the effect brushes
def _luma(bgr: np.ndarray) -> np.ndarray:
    return bgr[..., 2] * 0.2126 + bgr[..., 1] * 0.7152 + bgr[..., 0] * 0.0722


def effect_of(base: QImage, tool: str, strength: float, rng: str = "mid") -> QImage:
    """What the effect brushes paint toward: the whole layer brightened (dodge), darkened (burn), its colour
    taken away (sponge), softened or sharpened. rng: shadows, mid or highlights, as Photoshop's range."""
    a = _arr(base)
    alpha = a[..., 3:4]
    col = np.where(alpha > 1e-4, a[..., :3] / np.maximum(alpha, 1e-4), 0.0)             # straight colour
    k = max(0.0, min(1.0, strength))
    if tool in ("dodge", "burn"):
        lum = _luma(col)[..., None]
        weight = {"shadows": (1 - lum) ** 2, "highlights": lum ** 2}.get(rng, 1 - (2 * lum - 1) ** 2) * 0.8 + 0.2
        if tool == "dodge":
            col = col + (1 - col) * k * weight
        else:
            col = col * (1 - k * weight)
    elif tool == "sponge":
        lum = _luma(col)[..., None]
        col = col + (lum - col) * k
    elif tool == "soften":
        b = blur(a, 1.0 + 6 * k)
        return _img(b)
    elif tool == "sharpen":
        b = blur(a, 1.5)
        s = np.clip(a + (a - b) * (0.6 + 2.4 * k), 0, None)
        s[..., :3] = np.minimum(s[..., :3], s[..., 3:4])
        s[..., 3] = a[..., 3]
        return _img(s)
    col = np.clip(col, 0, 1)
    return _img(np.concatenate([col * alpha, alpha], axis=2))


def blend_by(base: QImage, effect: QImage, cover: QImage, selection: QImage = None) -> QImage:
    """base where the stroke didn't reach, the effect where it did, in between at its edges (coverage is the
    stroke's alpha, times the selection's)."""
    b, e, c = _arr(base), _arr(effect), _arr(cover)[..., 3:4]
    if selection is not None:
        c = c * _arr(selection)[..., 3:4]
    return _img(b + (e - b) * c)


def soft_spot(r: float, hardness: float) -> np.ndarray:
    """A round brush's strength, 1 in the middle to 0 at the edge, (2r + 1)² pixels."""
    n = int(math.ceil(r))
    yy, xx = np.mgrid[-n:n + 1, -n:n + 1].astype(np.float32)
    d = np.sqrt(xx * xx + yy * yy) / max(0.5, r)
    h = max(0.0, min(0.95, hardness))
    return np.clip((1 - d) / max(1e-3, 1 - h), 0, 1) ** 1.5


def smudge_dab(arr: np.ndarray, carried, x: float, y: float, spot: np.ndarray, strength: float, sel: np.ndarray = None):
    """Smudge at (x, y): the paint carried from the last dab is laid down here (as strongly as `strength` and the
    spot say), and what's here then is carried on. -> what's carried now."""
    n = spot.shape[0] // 2
    xi, yi = int(round(x)), int(round(y))
    h, w = arr.shape[:2]
    y0, y1, x0, x1 = yi - n, yi + n + 1, xi - n, xi + n + 1
    cy0, cy1, cx0, cx1 = max(0, y0), min(h, y1), max(0, x0), min(w, x1)
    if cy0 >= cy1 or cx0 >= cx1:
        return carried
    patch = arr[cy0:cy1, cx0:cx1]
    m = spot[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0, None] * strength
    if sel is not None:
        m = m * sel[cy0:cy1, cx0:cx1, None]
    if carried is None or carried.shape != (2 * n + 1, 2 * n + 1, 4):
        full = np.zeros((2 * n + 1, 2 * n + 1, 4), np.float32)
        full[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0] = patch
        return full
    c = carried[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0]
    patch[...] = patch + (c - patch) * m
    out = carried.copy()
    out[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0] = patch
    return out


# ------------------------------------------------------------------ liquify
LIQUIFY = {"push": "Push", "bloat": "Bloat", "pucker": "Pucker", "twirl": "Twirl", "restore": "Restore"}


def liquify_step(dx: np.ndarray, dy: np.ndarray, mode: str, cx: float, cy: float, vx: float, vy: float, r: float, k: float) -> tuple:
    """Change the displacement field in the brush's circle. The picture shows, at each pixel p, what the
    original had at p - D(p). -> the box changed (x0, y0, x1, y1)."""
    h, w = dx.shape
    n = int(math.ceil(r))
    x0, x1, y0, y1 = max(0, int(cx) - n), min(w, int(cx) + n + 2), max(0, int(cy) - n), min(h, int(cy) + n + 2)
    if x0 >= x1 or y0 >= y1:
        return None
    yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
    rx, ry = xx - cx, yy - cy
    d2 = (rx * rx + ry * ry) / (r * r)
    f = np.clip(1 - d2, 0, 1) ** 2 * k
    sx, sy = dx[y0:y1, x0:x1], dy[y0:y1, x0:x1]
    if mode == "push":
        # what was a step back along the stroke comes here: the field at p - v·f, plus v·f
        bx, by = _bilinear_field(dx, xx - vx * f, yy - vy * f), _bilinear_field(dy, xx - vx * f, yy - vy * f)
        sx[...], sy[...] = bx + vx * f, by + vy * f
    elif mode in ("bloat", "pucker"):
        s = (0.06 if mode == "bloat" else -0.06) * f
        sx += rx * s
        sy += ry * s
    elif mode == "twirl":
        a = 0.05 * f
        sx += -ry * a
        sy += rx * a
    elif mode == "restore":
        sx *= (1 - 0.35 * f)
        sy *= (1 - 0.35 * f)
    return x0, y0, x1, y1


def _bilinear_field(f: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    h, w = f.shape
    xs = np.clip(xs, 0, w - 1.001)
    ys = np.clip(ys, 0, h - 1.001)
    x0, y0 = xs.astype(np.int32), ys.astype(np.int32)
    tx, ty = xs - x0, ys - y0
    return (f[y0, x0] * (1 - tx) * (1 - ty) + f[y0, x0 + 1] * tx * (1 - ty) + f[y0 + 1, x0] * (1 - tx) * ty + f[y0 + 1, x0 + 1] * tx * ty)


def warp_region(src: np.ndarray, dx: np.ndarray, dy: np.ndarray, box: tuple, out: np.ndarray) -> None:
    """out[box] = the original sampled at p - D(p), smoothly (bilinear); outside the picture is empty."""
    x0, y0, x1, y1 = box
    yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
    sx, sy = xx - dx[y0:y1, x0:x1], yy - dy[y0:y1, x0:x1]
    h, w = src.shape[:2]
    inside = (sx >= 0) & (sx <= w - 1) & (sy >= 0) & (sy <= h - 1)
    sx, sy = np.clip(sx, 0, w - 1.001), np.clip(sy, 0, h - 1.001)
    ix, iy = sx.astype(np.int32), sy.astype(np.int32)
    tx, ty = (sx - ix)[..., None], (sy - iy)[..., None]
    v = (src[iy, ix] * (1 - tx) * (1 - ty) + src[iy, ix + 1] * tx * (1 - ty) + src[iy + 1, ix] * (1 - tx) * ty + src[iy + 1, ix + 1] * tx * ty)
    if out.dtype == np.uint8:                                # (bytes in and out: rounded, not cut down)
        v = np.clip(v + 0.5, 0, 255)
    out[y0:y1, x0:x1] = np.where(inside[..., None], v, 0.0)


# ------------------------------------------------------------------ guides and snapping
def snap_value(v: float, targets: list, within: float) -> tuple:
    """The nearest target within reach: (value, snapped?)."""
    best = min(targets, key=lambda t: abs(t - v), default=None)
    if best is not None and abs(best - v) <= within:
        return best, True
    return v, False


def snap_box(x: float, y: float, w: float, h: float, xs: list, ys: list, within: float) -> tuple:
    """Move a box so its nearest edge or middle lands on a guide (or the canvas's edges and middle): -> (dx, dy)."""
    def one(lo, size, targets):
        best = None
        for edge in (lo, lo + size / 2, lo + size):
            t, ok = snap_value(edge, targets, within)
            if ok and (best is None or abs(t - edge) < abs(best)):
                best = t - edge
        return best or 0.0
    return one(x, w, xs), one(y, h, ys)


def dumps(o) -> str:
    return json.dumps(o, sort_keys=True)


# ------------------------------------------------------------------ distort and perspective (free transform)
def quad_matrix(w: float, h: float, quad: list) -> QTransform:
    """The projective map that takes a w × h picture's corners (top left, top right, bottom right, bottom left) to
    four points. A quad that folds over on itself has none: then the box the points span stands in."""
    src = QPolygonF([QPointF(0, 0), QPointF(w, 0), QPointF(w, h), QPointF(0, h)])
    dst = QPolygonF([QPointF(a, b) for a, b in quad])
    t = QTransform()
    if QTransform.quadToQuad(src, dst, t):
        return t
    r = dst.boundingRect()
    return QTransform().translate(r.x(), r.y()).scale(max(r.width(), 1) / max(w, 1), max(r.height(), 1) / max(h, 1))


QUAD_SIDES = {"t": (0, 1), "r": (1, 2), "b": (2, 3), "l": (3, 0)}
QUAD_CORNERS = {"tl": 0, "tr": 1, "br": 2, "bl": 3}


def drag_quad(quad: list, what: str, dx: float, dy: float, start=(0.0, 0.0), now=(0.0, 0.0), perspective: bool = False, steps: bool = False) -> list:
    """A distortion being dragged, from where it was when the drag began: the inside moves it all, outside turns it
    round its middle (Shift: in 15° steps), a corner goes where it's dragged (with perspective, the corner across
    the same edge moves the mirror way, so the edge narrows or widens evenly), and an edge's two corners move
    together (skew)."""
    q = [list(c) for c in quad]
    if what == "move":
        return [[a + dx, b + dy] for a, b in q]
    if what == "rot":
        cx, cy = sum(a for a, _ in q) / 4, sum(b for _, b in q) / 4
        ang = math.atan2(now[1] - cy, now[0] - cx) - math.atan2(start[1] - cy, start[0] - cx)
        if steps:
            ang = math.radians(round(math.degrees(ang) / 15) * 15)
        c, s_ = math.cos(ang), math.sin(ang)
        return [[cx + (a - cx) * c - (b - cy) * s_, cy + (a - cx) * s_ + (b - cy) * c] for a, b in q]
    if what in QUAD_CORNERS:
        k = QUAD_CORNERS[what]
        q[k] = [q[k][0] + dx, q[k][1] + dy]
        if perspective:
            # the corner across the top or bottom edge, moved the mirror way along that edge and the same way across it
            other = {0: 1, 1: 0, 2: 3, 3: 2}[k]
            ex, ey = quad[other][0] - quad[k][0], quad[other][1] - quad[k][1]
            n = math.hypot(ex, ey) or 1.0
            ux, uy = ex / n, ey / n
            along = dx * ux + dy * uy
            across_x, across_y = dx - along * ux, dy - along * uy
            q[other] = [quad[other][0] - along * ux + across_x, quad[other][1] - along * uy + across_y]
        return q
    if what in QUAD_SIDES:
        for k in QUAD_SIDES[what]:
            q[k] = [q[k][0] + dx, q[k][1] + dy]
    return q


def flip_quad(quad: list, axis: str) -> list:
    """Mirror a distortion in place: the picture's left and right corners trade places (or its top and bottom)."""
    tl, tr, br, bl = quad
    return [list(tr), list(tl), list(bl), list(br)] if axis == "x" else [list(bl), list(br), list(tr), list(tl)]


def place_moved(place: dict, fn) -> dict:
    """A smart object's placing with its middle (and a distortion's corners) taken through fn(x, y) → (x, y)."""
    out = dict(place)
    out["cx"], out["cy"] = fn(place["cx"], place["cy"])
    if place.get("quad"):
        out["quad"] = [list(fn(a, b)) for a, b in place["quad"]]
    return out


# ------------------------------------------------------------------------------------------------ merging photos
MERGES = {"panorama": "Panorama", "exposures": "Exposures (HDR)", "focus": "Focus stack"}
MERGE_LIMIT = 24                     # photos at once


def _bgr(rgba: np.ndarray) -> np.ndarray:
    return np.ascontiguousarray(rgba[..., 2::-1])


def _rgba(bgr: np.ndarray, alpha: np.ndarray = None) -> np.ndarray:
    h, w = bgr.shape[:2]
    out = np.empty((h, w, 4), np.uint8)
    out[..., :3] = bgr[..., ::-1]
    out[..., 3] = 255 if alpha is None else alpha
    return out


def _same_size(frames: list) -> list:
    """Every frame at the first one's size (a camera's burst is; a phone's turned shot isn't)."""
    import cv2
    h, w = frames[0].shape[:2]
    return [f if f.shape[:2] == (h, w) else cv2.resize(f, (w, h), interpolation=cv2.INTER_AREA) for f in frames]


def _aligned(frames: list) -> list:
    """Hand-held frames lined up with the first: a small shift and turn found by ECC (which doesn't mind one frame being
    darker or blurrier than another, as brackets are), on smaller copies, then applied at full size. A frame that can't
    be lined up, or would need a big move (not the same scene), is left as it is."""
    import cv2
    h, w = frames[0].shape[:2]
    k = min(1.0, 800 / max(w, h))
    small = lambda f: cv2.GaussianBlur(cv2.resize(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), (max(1, int(w * k)), max(1, int(h * k))),
                                                  interpolation=cv2.INTER_AREA), (5, 5), 0).astype(np.float32)   # noqa: E731
    base = small(frames[0])
    out = [frames[0]]
    for f in frames[1:]:
        m = np.eye(2, 3, dtype=np.float32)
        try:
            _cc, m = cv2.findTransformECC(base, small(f), m, cv2.MOTION_EUCLIDEAN,
                                          (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 200, 1e-5), None, 5)
        except cv2.error:
            out.append(f)
            continue
        m[:, 2] /= k                                                   # (the shift back at full size)
        if abs(m[0, 2]) > w * 0.1 or abs(m[1, 2]) > h * 0.1 or abs(m[0, 1]) > 0.1:
            out.append(f)
            continue
        out.append(cv2.warpAffine(f, m, (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE))
    return out


def merge_photos(how: str, pictures: list) -> np.ndarray:
    """Several photos made into one (RGBA arrays in, one out):
    panorama   overlapping shots stitched into one wide picture (OpenCV's stitcher); what no photo covered is clear
    exposures  the same scene shot darker and lighter, blended so shadows and highlights both keep detail (exposure
               fusion, Mertens: no tone mapping to tune)
    focus      the same scene focused near to far, each part taken from the photo where it's sharpest
    ValueError says why when it can't (too few photos, nothing in common)."""
    import cv2
    if how not in MERGES:
        raise ValueError("That isn't a way to merge photos.")
    if len(pictures) < 2:
        raise ValueError("Choose two photos or more.")
    if len(pictures) > MERGE_LIMIT:
        raise ValueError(f"That's more than {MERGE_LIMIT} photos: merge them in parts.")
    frames = [_bgr(p) for p in pictures]
    if how == "panorama":
        stitcher = cv2.Stitcher_create(cv2.Stitcher_PANORAMA)
        status, pano = stitcher.stitch(frames)
        if status != cv2.Stitcher_OK or pano is None:
            raise ValueError({cv2.Stitcher_ERR_NEED_MORE_IMGS: "These photos don't overlap enough to join: shoot with about a third in common.",
                              cv2.Stitcher_ERR_HOMOGRAPHY_EST_FAIL: "The photos couldn't be lined up with each other.",
                              cv2.Stitcher_ERR_CAMERA_PARAMS_ADJUST_FAIL: "The photos couldn't be lined up with each other."}.get(status, "The photos couldn't be joined."))
        covered = (pano.max(axis=2) > 0).astype(np.uint8) * 255      # (what no photo reached is black: made clear)
        covered = cv2.morphologyEx(covered, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        return _rgba(pano, covered)
    frames = _aligned(_same_size(frames))
    if how == "exposures":
        fused = cv2.createMergeMertens().process(frames)              # (8-bit in: it scales them itself)
        return _rgba(np.clip(fused * 255 + 0.5, 0, 255).astype(np.uint8))
    # focus: how sharp each photo is around each pixel (the Laplacian's size, spread a little), each pixel taken from the
    # sharpest, blended softly where two are about as sharp so the seams don't show
    sharp = []
    for f in frames:
        g = cv2.GaussianBlur(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), (3, 3), 0)
        lap = np.abs(cv2.Laplacian(g, cv2.CV_32F, ksize=3))
        sharp.append(cv2.GaussianBlur(lap, (0, 0), 4))
    s = np.stack(sharp)
    w8 = np.power(s / (s.max(axis=0, keepdims=True) + 1e-6), 8)    # the sharpest dominates; near-ties share
    w8 /= w8.sum(axis=0, keepdims=True) + 1e-6
    out = np.zeros(frames[0].shape, np.float32)
    for f, wt in zip(frames, w8):
        out += f.astype(np.float32) * wt[..., None]
    return _rgba(np.clip(out + 0.5, 0, 255).astype(np.uint8))


# ------------------------------------------------------------------------------------------------ actions
# What can be recorded and played again: commands on the whole picture or the layer in front, with no pointer in them.
# Each step: [name, [arguments]]. "resize" keeps the shape of the picture it's played on when it was recorded that way.
ACTION_STEPS = {"filter": "Filter", "resize": "Image size", "canvas": "Canvas size", "turn": "Rotate or flip", "trim": "Trim edges",
                "flatten": "Flatten", "selectAll": "Select all", "deselect": "Deselect", "invertSelection": "Invert the selection",
                "feather": "Feather", "fillSelection": "Fill with colour", "duplicateLayer": "Duplicate the layer", "mergeDown": "Merge down",
                "addAdjustment": "New adjustment", "setAdjust": "Adjust", "layer": "Layer change"}


def clean_action(a) -> dict:
    """An action as kept in easel-actions.json, made safe: a name and known steps with plain arguments, or None."""
    if not isinstance(a, dict) or not isinstance(a.get("name"), str) or not isinstance(a.get("steps"), list):
        return None
    steps = []
    for s in a["steps"][:500]:
        if (isinstance(s, list) and len(s) == 2 and s[0] in ACTION_STEPS and isinstance(s[1], list)
                and all(isinstance(x, (str, int, float, bool)) and not (isinstance(x, float) and not math.isfinite(x)) for x in s[1])):
            steps.append([s[0], list(s[1])[:4]])
    name = a["name"].strip()[:60]
    return {"name": name, "steps": steps} if name and steps else None


def describe_step(step: list) -> str:
    name, args = step
    label = ACTION_STEPS.get(name, name)
    if name == "filter" and args:
        return f"{label}: {args[0]}"
    if name == "resize" and len(args) >= 3:
        return f"{label}: {args[0]} wide" + (", in proportion" if args[2] else f" × {args[1]}")
    if name in ("canvas",) and len(args) >= 2:
        return f"{label}: {args[0]} × {args[1]}"
    if name in ("turn", "addAdjustment") and args:
        return f"{label}: {args[0]}"
    if name in ("setAdjust", "layer") and len(args) >= 2:
        return f"{label}: {args[0]} {args[1]}"
    return label
