"""Animate's document: what's in an animation file, and what any frame of it shows. No window here: the app
(huginn_animate) and its exports (huginn_animate_export) draw with these.

The file is plain JSON (.hanim, "huginn-animate-2"; version 1 files open and are brought up to date):
    {"format", "w", "h", "fps", "bg", "length", "step" (how many frames each new drawing lasts: 1, 2 on twos, 3),
     "layers": [layer…],                                   the scene's timeline, its top layer first
     "symbols": {id: {"name", "length", "layers": [layer…]}}}      the library: drawings with timelines of their own
A layer: {"id", "name", "kind", "visible", "locked", "opacity", "parent" (a folder's id, or ""), and by kind:}
    art      "keys": [key…]
    folder   "open" (its layers show in the timeline); a folder hides, fades and locks everything in it
    sound    "sound": {"file", "start" (the frame it starts on), "volume"}
    camera   "keys": [key…], each with "cam": {"x", "y" (what's in the middle), "zoom", "rot"}: the frame as exported
A key: {"frame", "tween": ""|"motion"|"shape", "ease", "curve": [x1, y1, x2, y2] (for ease "custom"), "label",
        "path": [[x, y]…] (a motion path, stage units), "orient" (turn along the path), "shapes": [shape…]}
    A keyframe lasts until the next one in its layer. A motion tween moves, turns, sizes, fades and recolours
    what's in both keyframes (by id); a shape tween morphs each drawing into the next one's (by id, then in order).
A shape: {"id", "kind", "x", "y" (its middle), "rot" (degrees), "sx", "sy", "opacity", "fill", "stroke", "sw"} and:
    path     "pts" (around its middle); "pw" (the width at each point, 0–1: pen pressure or taper); "c" (from the
             pen: [c1x, c1y, c2x, c2y] for each curve between points); "closed"; "subs" (more closed point lists:
             holes, as a fill bucket leaves round eyes); "smooth": False for straight lines between the points
    rect, ellipse  "w", "h"        line  "dx", "dy" (end minus start)        text  "text", "size"
    symbol   "sym" (its id in the library), "play": "loop"|"once"|"still", "first" (the symbol's frame to start on)
"""
import copy
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPainterPathStroker, QPen, QTransform

FORMAT = "huginn-animate-2"
OLD_FORMATS = ("huginn-animate-1",)
# steady, speed up, slow down, smooth; back up first (anticipation), overshoot and settle, bounce, spring; your own curve
EASES = ("linear", "in", "out", "inout", "anticipate", "back", "bounce", "elastic", "custom")
KINDS = ("path", "rect", "ellipse", "line", "text", "symbol")
LAYER_KINDS = ("art", "folder", "sound", "camera")
PLAYS = ("loop", "once", "still")
MORPH_POINTS = 96
DEEPEST = 6                                     # symbols inside symbols, at most this deep (and never inside themselves)


LONGEST = 100000                                                    # frames: the longest a timeline can be


def new_doc(w: int = 1920, h: int = 1080, fps: int = 24) -> dict:
    return {"format": FORMAT, "w": w, "h": h, "fps": fps, "bg": "#FFFFFF", "length": fps * 2, "step": 1, "symbols": {},
            "layers": [new_layer("L1", "Layer 1")]}


def new_layer(lid: str, name: str, kind: str = "art") -> dict:
    la = {"id": lid, "name": name, "kind": kind, "visible": True, "locked": False, "opacity": 1.0, "parent": ""}
    if kind in ("art", "camera"):
        la["keys"] = [new_key(0)]
    if kind == "camera":
        la["keys"][0]["cam"] = None                                 # (filled in with the stage's middle when made)
    if kind == "folder":
        la["open"] = True
    if kind == "sound":
        la["sound"] = {"file": "", "start": 0, "volume": 1.0}
    return la


def new_key(frame: int, shapes=None) -> dict:
    return {"frame": frame, "tween": "", "ease": "linear", "shapes": shapes if shapes is not None else []}


# ---------------------------------------------------------------------------------------------- reading files safely
def _num(v, lo: float, hi: float, default: float) -> float:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    return default if math.isnan(v) else max(lo, min(hi, v))


def _pts(v, most: int = 20000) -> list:
    out = []
    for q in (v if isinstance(v, list) else [])[:most]:
        if isinstance(q, (list, tuple)) and len(q) >= 2:
            out.append([_num(q[0], -1e6, 1e6, 0), _num(q[1], -1e6, 1e6, 0)])
    return out


_SHAPE_NUMS = {"x": (-1e6, 1e6, 0.0), "y": (-1e6, 1e6, 0.0), "rot": (-36000.0, 36000.0, 0.0), "sx": (-1000.0, 1000.0, 1.0),
               "sy": (-1000.0, 1000.0, 1.0), "opacity": (0.0, 1.0, 1.0), "sw": (0.0, 1000.0, 4.0), "w": (0.0, 1e6, 100.0),
               "h": (0.0, 1e6, 100.0), "dx": (-1e6, 1e6, 0.0), "dy": (-1e6, 1e6, 0.0), "size": (1.0, 4000.0, 64.0)}


def _shape(s: dict):
    """A shape from a file, made safe to draw: every number a number (a word where a number goes would stop the
    first frame drawing), colours as text, its id as text."""
    if not isinstance(s, dict) or s.get("kind") not in KINDS:
        return None
    s = {k: v for k, v in s.items() if not str(k).startswith("_")}
    for k, (lo, hi, dflt) in _SHAPE_NUMS.items():
        if k in s:
            s[k] = _num(s[k], lo, hi, dflt) if not isinstance(s[k], bool) else dflt
    for k in ("fill", "stroke"):
        if k in s and not isinstance(s[k], str):
            s[k] = ""
    if "text" in s:
        s["text"] = str(s["text"])[:2000]
    if "id" in s:
        s["id"] = str(s["id"])[:40]
    for k in ("closed", "smooth"):
        if k in s:
            s[k] = bool(s[k])
    for k in ("pts", "path"):
        if k in s:
            s[k] = _pts(s[k])
    if "subs" in s:
        s["subs"] = [_pts(x) for x in (s["subs"] if isinstance(s["subs"], list) else [])[:200]]
    if "pw" in s:
        raw = s["pw"] if isinstance(s["pw"], list) else []
        if len(raw) != len(s.get("pts") or []):                       # (widths that don't match the points are dropped)
            del s["pw"]
        else:
            s["pw"] = [_num(w, 0, 4, 1) for w in raw]
    if "c" in s:
        c = [[_num(x, -1e6, 1e6, 0) for x in q[:4]] for q in (s["c"] if isinstance(s["c"], list) else []) if isinstance(q, list) and len(q) >= 4]
        s["c"] = c
    if s["kind"] == "symbol":
        s["sym"] = str(s.get("sym") or "")
        s["play"] = s.get("play") if s.get("play") in PLAYS else "loop"
        s["first"] = int(_num(s.get("first", 0), 0, 100000, 0))
    return s


def _key(k: dict, camera: bool = False) -> dict:
    out = {"frame": max(0, int(_num(k.get("frame", 0), 0, LONGEST - 1, 0))), "tween": k.get("tween") if k.get("tween") in ("motion", "shape") else "",
           "ease": k.get("ease") if k.get("ease") in EASES else "linear",
           "shapes": [x for x in (_shape(s) for s in (k.get("shapes") or [])) if x is not None]}
    if camera:
        out["tween"] = "motion" if out["tween"] else ""
        out["shapes"] = []
        cam = k.get("cam") if isinstance(k.get("cam"), dict) else None
        out["cam"] = None if cam is None else {"x": _num(cam.get("x"), -1e6, 1e6, 0), "y": _num(cam.get("y"), -1e6, 1e6, 0),
                                                "zoom": _num(cam.get("zoom"), 0.05, 20, 1), "rot": _num(cam.get("rot"), -3600, 3600, 0)}
    if out["ease"] == "custom":
        c = k.get("curve") if isinstance(k.get("curve"), list) and len(k.get("curve")) == 4 else [0.25, 0.1, 0.25, 1]
        out["curve"] = [_num(c[0], 0, 1, 0.25), _num(c[1], -1, 2, 0.1), _num(c[2], 0, 1, 0.25), _num(c[3], -1, 2, 1)]
    if k.get("label"):
        out["label"] = str(k["label"])[:60]
    if k.get("path") and not camera:
        p = _pts(k["path"], 4000)
        if len(p) > 1:
            out["path"] = p
            out["orient"] = bool(k.get("orient"))
    return out


def _layers(raw, n0: int = 0, camera_ok: bool = True, notes: list = None) -> list:
    """`notes`, if given, gets a line for each thing that had to be left out (a second camera, a keyframe on a frame
    that already had one), for the window to say."""
    out, have_cam = [], False
    notes = notes if notes is not None else []
    for n, la in enumerate(raw if isinstance(raw, list) else []):
        if not isinstance(la, dict):
            continue
        kind = la.get("kind") if la.get("kind") in LAYER_KINDS else "art"
        if kind == "camera" and (have_cam or not camera_ok):
            notes.append(f"a second camera (“{str(la.get('name') or 'Camera')[:40]}”)" if camera_ok else "a camera inside a symbol")
            continue
        have_cam = have_cam or kind == "camera"
        o = {"id": str(la.get("id") or f"L{n0 + n + 1}"), "name": str(la.get("name") or f"Layer {n0 + n + 1}")[:80], "kind": kind,
             "visible": la.get("visible", True) is not False, "locked": bool(la.get("locked")), "opacity": _num(la.get("opacity", 1), 0, 1, 1),
             "parent": str(la.get("parent") or "")}
        if kind in ("art", "camera"):
            keys = []
            unknown = 0
            for k in sorted([k for k in (la.get("keys") or []) if isinstance(k, dict)], key=lambda k: _num(k.get("frame", 0), 0, LONGEST - 1, 0)):
                if kind != "camera":                          # (drawings of a kind this Flipbook doesn't know: said, not lost quietly)
                    unknown += sum(1 for sh in (k.get("shapes") or []) if not (isinstance(sh, dict) and sh.get("kind") in KINDS))
                k = _key(k, kind == "camera")
                if keys and k["frame"] == keys[-1]["frame"]:
                    notes.append(f"a second keyframe at frame {k['frame'] + 1} on “{o['name']}”")
                    continue
                keys.append(k)
            if not keys or keys[0]["frame"] != 0:
                keys.insert(0, _key({"frame": 0}, kind == "camera"))
            o["keys"] = keys
            if unknown:
                notes.append(f"{unknown} drawing{'s' if unknown != 1 else ''} of a kind this Flipbook doesn't know, on “{o['name']}”")
        elif kind == "folder":
            o["open"] = la.get("open", True) is not False
        else:
            snd = la.get("sound") if isinstance(la.get("sound"), dict) else {}
            o["sound"] = {"file": str(snd.get("file") or ""), "start": int(_num(snd.get("start", 0), 0, 100000, 0)), "volume": _num(snd.get("volume", 1), 0, 2, 1)}
        out.append(o)
    folders = {la["id"] for la in out if la["kind"] == "folder"}
    ids = set()
    for la in out:
        while la["id"] in ids:                                      # (ids are what folders and undo find layers by)
            la["id"] += "x"
        ids.add(la["id"])
        if la["parent"] not in folders or la["parent"] == la["id"] or la["kind"] == "camera":
            la["parent"] = ""
    return out


def _last_frame(layers: list) -> int:
    return max([k["frame"] for la in layers for k in la.get("keys", [])] + [0])


def clean(doc: dict, notes: list = None) -> dict:
    """A document as read from a file, made safe to use: sizes and numbers in range, keys in order, shapes it knows
    (an older Animate file comes out as a version 2 one). What had to be left out goes in `notes`, if given."""
    if not isinstance(doc, dict) or doc.get("format") not in (FORMAT,) + OLD_FORMATS:
        raise ValueError("That isn't a Flipbook file.")
    out = {"format": FORMAT, "w": int(_num(doc.get("w", 1920), 16, 8192, 1920)), "h": int(_num(doc.get("h", 1080), 16, 8192, 1080)),
           "fps": int(_num(doc.get("fps", 24), 1, 120, 24)), "bg": str(doc.get("bg") or "#FFFFFF"), "length": int(_num(doc.get("length", 48), 1, LONGEST, 48))}
    if not QColor(out["bg"]).isValid():
        out["bg"] = "#FFFFFF"
    out["step"] = int(_num(doc.get("step", 1), 1, 4, 1))         # (each new drawing lasts this many frames: on ones, twos, threes)
    if not isinstance(doc.get("layers", []), list):
        raise ValueError("That isn't a Flipbook file.")
    out["layers"] = _layers(doc.get("layers"), notes=notes)
    if not any(la["kind"] in ("art", "folder") for la in out["layers"]):
        out["layers"].append(new_layer("L1", "Layer 1"))
    out["symbols"] = {}
    for sid, sym in (doc.get("symbols") if isinstance(doc.get("symbols"), dict) else {}).items():
        if isinstance(sym, dict):
            layers = _layers(sym.get("layers"), camera_ok=False, notes=notes) or [new_layer("L1", "Layer 1")]
            out["symbols"][str(sid)[:40]] = {"name": str(sym.get("name") or "Symbol")[:80], "layers": layers,
                                             "length": max(int(_num(sym.get("length", 1), 1, LONGEST, 1)), _last_frame(layers) + 1)}
    out["length"] = max(out["length"], _last_frame(out["layers"]) + 1)
    # what a newer Flipbook (or another program) put in the file that this one doesn't use is kept as it was, and
    # written back with it (it was dropped on the first save)
    for key, value in doc.items():
        if key not in out and key not in ("layers", "symbols") and isinstance(key, str) and len(key) <= 60:
            out[key] = value
    return out


# ---------------------------------------------------------------------------------------------- easing
def cubic_bezier(x1: float, y1: float, x2: float, y2: float, t: float) -> float:
    """CSS's cubic-bezier(): the curve's height where it is `t` of the way across."""
    def bx(s):
        return 3 * x1 * s * (1 - s) ** 2 + 3 * x2 * s * s * (1 - s) + s ** 3

    def by(s):
        return 3 * y1 * s * (1 - s) ** 2 + 3 * y2 * s * s * (1 - s) + s ** 3
    lo, hi = 0.0, 1.0
    for _ in range(40):                                             # (x grows with s on any curve that's allowed)
        mid = (lo + hi) / 2
        if bx(mid) < t:
            lo = mid
        else:
            hi = mid
    return by((lo + hi) / 2)


def ease(t: float, how: str = "linear", curve=None) -> float:
    t = max(0.0, min(1.0, t))
    c1 = 1.70158
    if how == "in":
        return t * t
    if how == "out":
        return 1 - (1 - t) * (1 - t)
    if how == "inout":
        return 2 * t * t if t < 0.5 else 1 - 2 * (1 - t) * (1 - t)
    if how == "anticipate":                                         # backs up a little, then goes
        return (c1 + 1) * t ** 3 - c1 * t * t
    if how == "back":                                               # goes a little past, then settles
        return 1 + (c1 + 1) * (t - 1) ** 3 + c1 * (t - 1) ** 2
    if how == "bounce":
        n, d = 7.5625, 2.75
        if t < 1 / d:
            return n * t * t
        if t < 2 / d:
            t -= 1.5 / d
            return n * t * t + 0.75
        if t < 2.5 / d:
            t -= 2.25 / d
            return n * t * t + 0.9375
        t -= 2.625 / d
        return n * t * t + 0.984375
    if how == "elastic":
        if t in (0.0, 1.0):
            return t
        return 2 ** (-10 * t) * math.sin((t * 10 - 0.75) * (2 * math.pi / 3)) + 1
    if how == "custom" and isinstance(curve, (list, tuple)) and len(curve) == 4:
        return cubic_bezier(*curve, t)
    return t


# ---------------------------------------------------------------------------------------------- what a frame shows
def key_index(keys: list, frame: int) -> int:
    at = 0
    for i, k in enumerate(keys):
        if k["frame"] <= frame:
            at = i
        else:
            break
    return at


def key_at(layer: dict, frame: int):
    """The keyframe showing at a frame, and the one after it (or None)."""
    keys = layer["keys"]
    if not keys:                                             # (a layer left with no keyframes shows an empty one, not a crash)
        return {"frame": 0, "tween": "none", "shapes": []}, None
    at = key_index(keys, frame)
    return keys[at], (keys[at + 1] if at + 1 < len(keys) else None)


def _mix_colour(a: str, b: str, t: float) -> str:
    if not a or not b:
        return a if t < 0.5 else b
    ca, cb = QColor(a), QColor(b)
    return QColor(round(ca.red() + (cb.red() - ca.red()) * t), round(ca.green() + (cb.green() - ca.green()) * t),
                  round(ca.blue() + (cb.blue() - ca.blue()) * t)).name()


def _mix(a: dict, b: dict, t: float) -> dict:
    out = dict(a)
    for k in ("x", "y", "sx", "sy", "opacity", "sw", "w", "h", "dx", "dy", "size"):
        if isinstance(a.get(k), (int, float)) and isinstance(b.get(k), (int, float)):
            out[k] = a[k] + (b[k] - a[k]) * t
    if isinstance(a.get("rot"), (int, float)) and isinstance(b.get("rot"), (int, float)):
        out["rot"] = a["rot"] + (b["rot"] - a["rot"]) * t                # (as set: 0 → 360 is a whole turn)
    for k in ("fill", "stroke"):
        out[k] = _mix_colour(a.get(k, ""), b.get(k, ""), t)
    pa, pb = a.get("pts"), b.get("pts")
    if pa and pb and len(pa) == len(pb):
        out["pts"] = [[p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t] for p, q in zip(pa, pb)]
        wa, wb = a.get("pw"), b.get("pw")
        if wa and wb and len(wa) == len(wb) == len(pa):
            out["pw"] = [p + (q - p) * t for p, q in zip(wa, wb)]
    return out


# ---- motion paths
def polyline(pts: list) -> list:
    """A hand-drawn path as the smooth line it's drawn as, in short straight steps."""
    if len(pts) < 2:
        return [list(p) for p in pts]
    path = QPainterPath()
    path.moveTo(*pts[0])
    for i in range(1, len(pts) - 1):
        path.quadTo(pts[i][0], pts[i][1], (pts[i][0] + pts[i + 1][0]) / 2, (pts[i][1] + pts[i + 1][1]) / 2)
    path.lineTo(*pts[-1])
    polys = path.toSubpathPolygons()
    return [[q.x(), q.y()] for q in polys[0]] if polys else [list(p) for p in pts]


def along(line: list, t: float):
    """The point `t` of the way along a polyline (by length), and which way it's heading there (degrees)."""
    if len(line) < 2:
        return (line[0][0], line[0][1], 0.0) if line else (0.0, 0.0, 0.0)
    seg = [math.hypot(line[i + 1][0] - line[i][0], line[i + 1][1] - line[i][1]) for i in range(len(line) - 1)]
    total = sum(seg) or 1.0
    want = max(0.0, min(1.0, t)) * total
    for i, d in enumerate(seg):
        if want <= d or i == len(seg) - 1:
            f = 0 if d == 0 else min(1.0, want / d)
            a, b = line[i], line[i + 1]
            return a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
        want -= d
    return line[-1][0], line[-1][1], 0.0


def _follow(s: dict, a: dict, b: dict, line: list, t: float, orient: bool) -> dict:
    """A shape tweening from a to b along a motion path: on the path, carried by however far off it each end is."""
    x, y, heading = along(line, t)
    _, _, h0 = along(line, 0)
    out = dict(s)
    out["x"] = x + (a["x"] - line[0][0]) * (1 - t) + (b["x"] - line[-1][0]) * t
    out["y"] = y + (a["y"] - line[0][1]) * (1 - t) + (b["y"] - line[-1][1]) * t
    if orient:
        out["rot"] = s.get("rot", 0) + (heading - h0)
    return out


# ---- shape tweens (morphs)
def outline(s: dict):
    """A drawing's outline as points in its own space, and whether it closes on itself (for morphing)."""
    polys = shape_path(s).toSubpathPolygons()
    if not polys:
        return [], False
    poly = max(polys, key=lambda q: q.size())
    pts = [[q.x(), q.y()] for q in poly]
    closed = s["kind"] in ("rect", "ellipse") or bool(s.get("closed"))
    if closed and len(pts) > 2 and pts[0] == pts[-1]:
        pts.pop()
    return pts, closed


def resample(pts: list, n: int, closed: bool) -> list:
    """n points evenly spaced along a line (round a closed one)."""
    if not pts:
        return []
    if len(pts) == 1:
        return [list(pts[0]) for _ in range(n)]
    ring = pts + [pts[0]] if closed else pts
    line = ring
    out = []
    for i in range(n):
        x, y, _ = along(line, i / (n if closed else max(1, n - 1)))
        out.append([x, y])
    return out


def _line_up(a: list, b: list, closed: bool) -> list:
    """b's points turned (and if need be reversed) so each sits nearest the matching point of a: a morph that
    doesn't twist."""
    if not closed or not a or len(a) != len(b):
        return b
    best, best_d = b, float("inf")
    n = len(b)
    step = max(1, n // 48)
    for cand in (b, b[::-1]):
        for shift in range(0, n, step):
            d = 0.0
            for i in range(0, n, 2):
                q = cand[(i + shift) % n]
                d += (a[i][0] - q[0]) ** 2 + (a[i][1] - q[1]) ** 2
                if d >= best_d:
                    break
            if d < best_d:
                best_d, best = d, cand[shift:] + cand[:shift]
    return best


def _morph(a: dict, b: dict, t: float) -> dict:
    if "text" in (a["kind"], b["kind"]) or "symbol" in (a["kind"], b["kind"]):
        return _mix(a, b, t) if a["kind"] == b["kind"] else (a if t < 0.5 else b)
    pa, ca = outline(a)
    pb, cb = outline(b)
    if not pa or not pb:
        return a if t < 0.5 else b
    ra = resample(pa, MORPH_POINTS, ca)
    rb = _line_up(ra, resample(pb, MORPH_POINTS, cb), ca and cb)
    out = _mix(dict(a, kind="path"), dict(b, kind="path"), t)
    for k in ("w", "h", "dx", "dy", "c", "subs", "pw", "text", "size"):
        out.pop(k, None)
    out["pts"] = [[p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t] for p, q in zip(ra, rb)]
    out["closed"] = (ca if t < 0.5 else cb)
    out["smooth"] = False
    if not out["closed"] or a["kind"] == "line":                  # (an open line has no inside to fill)
        out["fill"] = out.get("fill", "") if out["closed"] else ""
    return out


def _morph_all(sa: list, sb: list, t: float) -> list:
    """Each drawing in a keyframe morphed into its partner in the next: the same one if it's there, otherwise the
    next one in order. Any left over fade away (or in)."""
    later = {s["id"]: s for s in sb}
    pairs, left_a = [], []
    used = set()
    for s in sa:
        if s["id"] in later:
            pairs.append((s, later[s["id"]]))
            used.add(s["id"])
        else:
            left_a.append(s)
    left_b = [s for s in sb if s["id"] not in used]
    while left_a and left_b:
        pairs.append((left_a.pop(0), left_b.pop(0)))
    out = [_morph(x, y, t) for x, y in pairs]
    out += [dict(s, opacity=s.get("opacity", 1) * (1 - t)) for s in left_a]
    out += [dict(s, opacity=s.get("opacity", 1) * t) for s in left_b]
    return out


def shapes_at(layer: dict, frame: int) -> list:
    """What a layer shows at a frame: its keyframe's shapes, tweened toward the next keyframe's where it tweens
    (along its motion path, if it has one). A symbol comes with "_t": how long it has been showing, which is how far
    into its own timeline it is."""
    keys = layer.get("keys") or []
    if not keys:
        return []
    i = key_index(keys, frame)
    k, nxt = keys[i], (keys[i + 1] if i + 1 < len(keys) else None)
    out = k["shapes"]
    if nxt is not None and frame > k["frame"] and k.get("tween") in ("motion", "shape"):
        t = ease((frame - k["frame"]) / max(1, nxt["frame"] - k["frame"]), k.get("ease", "linear"), k.get("curve"))
        if k["tween"] == "shape":
            out = _morph_all(k["shapes"], nxt["shapes"], t)
        else:
            later = {s["id"]: s for s in nxt["shapes"]}
            line = polyline(k["path"]) if k.get("path") and len(k["path"]) > 1 else None
            mixed = []
            for s in k["shapes"]:
                b = later.get(s["id"])
                if b is None or b["kind"] != s["kind"]:
                    mixed.append(s)
                    continue
                m = _mix(s, b, t)
                mixed.append(_follow(m, s, b, line, t, k.get("orient", False)) if line else m)
            out = mixed
    if any(s["kind"] == "symbol" for s in out):
        timed = []
        for s in out:
            if s["kind"] == "symbol":
                start = k["frame"]
                for j in range(i - 1, -1, -1):                          # back through the keyframes it's been in
                    if any(x["id"] == s["id"] for x in keys[j]["shapes"]):
                        start = keys[j]["frame"]
                    else:
                        break
                s = dict(s, _t=frame - start)
            timed.append(s)
        out = timed
    return out


def symbol_frame(sym: dict, s: dict) -> int:
    """Which of a symbol's own frames an instance of it shows."""
    n = max(1, sym.get("length", 1))
    first = int(s.get("first", 0)) % n
    t = int(s.get("_t", 0))
    play = s.get("play", "loop")
    if play == "still":
        return first
    if play == "once":
        return min(n - 1, first + t)
    return (first + t) % n


# ---- folders
def layer_states(layers: list) -> dict:
    """Each layer as its folders leave it: {id: (shows, opacity, locked)}."""
    by_id = {la["id"]: la for la in layers}
    out = {}
    for la in layers:
        shows, op, locked = la.get("visible", True), la.get("opacity", 1.0), la.get("locked", False)
        p, seen = la.get("parent", ""), set()
        while p and p in by_id and p not in seen:
            seen.add(p)
            f = by_id[p]
            shows = shows and f.get("visible", True)
            op *= f.get("opacity", 1.0)
            locked = locked or f.get("locked", False)
            p = f.get("parent", "")
        out[la["id"]] = (shows, op, locked)
    return out


# ---- the camera
def camera_layer(doc: dict):
    return next((la for la in doc.get("layers", []) if la.get("kind") == "camera"), None)


def cam_at(doc: dict, frame: int):
    """Where the camera is at a frame ({x, y, zoom, rot}), or None: no camera (or it's switched off), the whole stage."""
    la = camera_layer(doc)
    if la is None or not la.get("visible", True):
        return None
    k, nxt = key_at(la, frame)
    a = k.get("cam") or {"x": doc["w"] / 2, "y": doc["h"] / 2, "zoom": 1.0, "rot": 0.0}
    if nxt is None or frame <= k["frame"] or k.get("tween") != "motion" or not nxt.get("cam"):
        return dict(a)
    b = nxt["cam"]
    t = ease((frame - k["frame"]) / max(1, nxt["frame"] - k["frame"]), k.get("ease", "linear"), k.get("curve"))
    return {"x": a["x"] + (b["x"] - a["x"]) * t, "y": a["y"] + (b["y"] - a["y"]) * t, "rot": a["rot"] + (b["rot"] - a["rot"]) * t,
            "zoom": max(0.05, a["zoom"] or 1.0) * (max(0.05, b["zoom"] or 1.0) / max(0.05, a["zoom"] or 1.0)) ** t}   # (an even pace; never by 0)


def cam_transform(doc: dict, cam: dict) -> QTransform:
    """Stage units to the camera's frame."""
    t = QTransform()
    t.translate(doc["w"] / 2, doc["h"] / 2)
    t.scale(cam["zoom"], cam["zoom"])
    t.rotate(-cam["rot"])
    t.translate(-cam["x"], -cam["y"])
    return t


# ---------------------------------------------------------------------------------------------- drawing
def _smooth_into(path: QPainterPath, pts: list, closed: bool, smooth: bool = True) -> None:
    if not pts:
        return
    if not smooth or len(pts) < 3:
        path.moveTo(*pts[0])
        for q in pts[1:]:
            path.lineTo(*q)
        if len(pts) == 1:
            path.lineTo(pts[0][0] + 0.01, pts[0][1])
        if closed:
            path.closeSubpath()
        return
    if closed:                                                     # through the middles all the way round
        n = len(pts)
        mid = [((pts[i][0] + pts[(i + 1) % n][0]) / 2, (pts[i][1] + pts[(i + 1) % n][1]) / 2) for i in range(n)]
        path.moveTo(*mid[-1])
        for i in range(n):
            path.quadTo(pts[i][0], pts[i][1], *mid[i])
        path.closeSubpath()
        return
    path.moveTo(*pts[0])
    for i in range(1, len(pts) - 1):
        path.quadTo(pts[i][0], pts[i][1], (pts[i][0] + pts[i + 1][0]) / 2, (pts[i][1] + pts[i + 1][1]) / 2)
    path.lineTo(*pts[-1])


def shape_path(s: dict) -> QPainterPath:
    """A shape's outline in its own space (around its middle)."""
    p = QPainterPath()
    kind = s["kind"]
    if kind == "rect":
        w, h = s.get("w", 0), s.get("h", 0)
        p.addRect(QRectF(-w / 2, -h / 2, w, h))
    elif kind == "ellipse":
        w, h = s.get("w", 0), s.get("h", 0)
        p.addEllipse(QRectF(-w / 2, -h / 2, w, h))
    elif kind == "line":
        dx, dy = s.get("dx", 0), s.get("dy", 0)
        p.moveTo(-dx / 2, -dy / 2)
        p.lineTo(dx / 2, dy / 2)
    elif kind == "path":
        pts = s.get("pts") or []
        closed = bool(s.get("closed"))
        c = s.get("c")
        if pts and c:                                              # the pen's curves
            p.moveTo(*pts[0])
            n = len(pts) if closed else len(pts) - 1
            for i in range(n):
                q = pts[(i + 1) % len(pts)]
                h = c[i] if i < len(c) else [pts[i][0], pts[i][1], q[0], q[1]]
                p.cubicTo(h[0], h[1], h[2], h[3], q[0], q[1])
            if closed:
                p.closeSubpath()
        elif pts and len(pts) == 1 and not closed:
            p.moveTo(*pts[0])
            p.lineTo(pts[0][0] + 0.01, pts[0][1])
        else:
            _smooth_into(p, pts, closed, s.get("smooth", True) is not False)
        for sub in s.get("subs") or []:
            _smooth_into(p, sub, True, s.get("smooth", True) is not False)
        if s.get("subs"):
            p.setFillRule(Qt.FillRule.OddEvenFill)
    elif kind == "text":
        f = QFont("Inter")
        f.setPixelSize(max(1, int(s.get("size", 64))))
        p.addText(0, 0, f, s.get("text", ""))
        r = p.boundingRect()
        p.translate(-r.center().x(), -r.center().y())
    return p


def stroke_outline(pts: list, pw: list, width: float) -> QPainterPath:
    """A stroke whose width changes along it (pressure, taper) as one filled outline with round ends."""
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.WindingFill)
    n = len(pts)
    if n == 0:
        return path
    half = [max(0.04, (pw[i] if i < len(pw) else 1.0)) * width / 2 for i in range(n)]
    if n == 1:
        path.addEllipse(QPointF(*pts[0]), half[0], half[0])
        return path
    left, right = [], []
    for i in range(n):
        a, b = pts[max(0, i - 1)], pts[min(n - 1, i + 1)]
        tx, ty = b[0] - a[0], b[1] - a[1]
        d = math.hypot(tx, ty) or 1.0
        nx, ny = -ty / d, tx / d
        left.append((pts[i][0] + nx * half[i], pts[i][1] + ny * half[i]))
        right.append((pts[i][0] - nx * half[i], pts[i][1] - ny * half[i]))

    def cap(centre, frm, h, steps=7):
        ang = math.atan2(frm[1] - centre[1], frm[0] - centre[0])
        return [(centre[0] + math.cos(ang - math.pi * j / steps) * h, centre[1] + math.sin(ang - math.pi * j / steps) * h) for j in range(1, steps)]
    ring = left + cap(pts[-1], left[-1], half[-1]) + right[::-1] + cap(pts[0], right[0], half[0])
    m = len(ring)
    mids = [((ring[i][0] + ring[(i + 1) % m][0]) / 2, (ring[i][1] + ring[(i + 1) % m][1]) / 2) for i in range(m)]
    path.moveTo(*mids[-1])
    for i in range(m):
        path.quadTo(ring[i][0], ring[i][1], *mids[i])
    path.closeSubpath()
    return path


def shape_matrix(s: dict) -> QTransform:
    t = QTransform()
    t.translate(s.get("x", 0), s.get("y", 0))
    t.rotate(s.get("rot", 0))
    t.scale(s.get("sx", 1) or 1e-6, s.get("sy", 1) or 1e-6)
    return t


def draw_shape(p: QPainter, s: dict, tint: QColor = None, alpha: float = 1.0, lib: dict = None, depth: int = 0) -> None:
    p.save()
    p.setTransform(shape_matrix(s), True)
    p.setOpacity(p.opacity() * max(0.0, min(1.0, s.get("opacity", 1))) * alpha)
    if s["kind"] == "symbol":
        sym = (lib or {}).get(s.get("sym"))
        if sym is not None and depth < DEEPEST:
            render_layers(sym["layers"], symbol_frame(sym, s), p, lib, depth + 1, tint=tint)
        p.restore()
        return
    path = shape_path(s)
    fill, stroke = s.get("fill", ""), s.get("stroke", "")
    if tint is not None:
        fill, stroke = (tint.name() if fill else ""), (tint.name() if stroke else "")
    if s["kind"] == "text":
        fill, stroke = fill or stroke or "#000000", ""
    if fill and s["kind"] not in ("line",):
        p.fillPath(path, QColor(fill))
    if stroke and s.get("sw", 0) > 0:
        if s["kind"] == "path" and s.get("pw") and not s.get("c"):
            p.fillPath(stroke_outline(s.get("pts") or [], s["pw"], s.get("sw", 4)), QColor(stroke))
        else:
            pen = QPen(QColor(stroke), s.get("sw", 4))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            pen.setCosmetic(False)
            p.strokePath(path, pen)
    p.restore()


def render_layers(layers: list, frame: int, p: QPainter, lib: dict = None, depth: int = 0, tint: QColor = None, alpha: float = 1.0,
                  only=None) -> None:
    """A timeline's layers at a frame, bottom first (the first layer is on top, as in a timeline)."""
    states = layer_states(layers)
    for la in reversed(layers):
        if la.get("kind", "art") != "art" or (only is not None and la["id"] not in only):
            continue
        shows, op, _ = states[la["id"]]
        if shows and op > 0:
            for s in shapes_at(la, frame):
                draw_shape(p, s, tint, alpha * op, lib, depth)


def render(doc: dict, frame: int, p: QPainter, bg: bool = True, camera: bool = True) -> None:
    """A frame as it will be seen, into a painter set up in stage units (through the camera, when there is one)."""
    if bg:
        p.fillRect(QRectF(0, 0, doc["w"], doc["h"]), QColor(doc.get("bg") or "#FFFFFF"))
    p.save()
    cam = cam_at(doc, frame) if camera else None
    if cam is not None:
        p.setTransform(cam_transform(doc, cam), True)
    render_layers(doc["layers"], frame, p, doc.get("symbols") or {})
    p.restore()


def frame_image(doc: dict, frame: int, scale: float = 1.0, bg: bool = True, camera: bool = True) -> QImage:
    img = QImage(max(1, round(doc["w"] * scale)), max(1, round(doc["h"] * scale)), QImage.Format.Format_RGBA8888)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    p.scale(scale, scale)
    render(doc, frame, p, bg=bg, camera=camera)
    p.end()
    return img


def symbol_image(doc: dict, sid: str, size: int = 96, frame: int = 0) -> QImage:
    """A symbol's picture for the library: its first frame (or another), fitted into a square."""
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    sym = (doc.get("symbols") or {}).get(sid)
    if sym is None:
        return img
    r = timeline_bounds(sym["layers"], frame, doc.get("symbols") or {})
    if r.isEmpty():
        return img
    k = min((size - 8) / max(1.0, r.width()), (size - 8) / max(1.0, r.height()))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(size / 2, size / 2)
    p.scale(k, k)
    p.translate(-r.center().x(), -r.center().y())
    render_layers(sym["layers"], frame, p, doc.get("symbols") or {})
    p.end()
    return img


# ---------------------------------------------------------------------------------------------- finding things
def timeline_bounds(layers: list, frame: int, lib: dict, depth: int = 0) -> QRectF:
    r = QRectF()
    states = layer_states(layers)
    for la in layers:
        if la.get("kind", "art") == "art" and states[la["id"]][0]:
            for s in shapes_at(la, frame):
                b = bounds(s, lib, depth)
                r = b if r.isEmpty() else r.united(b)
    return r


def bounds(s: dict, lib: dict = None, depth: int = 0) -> QRectF:
    if s["kind"] == "symbol":
        sym = (lib or {}).get(s.get("sym"))
        if sym is None or depth >= DEEPEST:
            return shape_matrix(s).mapRect(QRectF(-20, -20, 40, 40))
        inner = timeline_bounds(sym["layers"], symbol_frame(sym, s), lib, depth + 1)
        return shape_matrix(s).mapRect(inner if not inner.isEmpty() else QRectF(-20, -20, 40, 40))
    if s["kind"] == "path" and s.get("pw") and s.get("stroke") and not s.get("c"):
        path = stroke_outline(s.get("pts") or [], s["pw"], s.get("sw", 4)).united(shape_path(s)) if s.get("fill") else \
            stroke_outline(s.get("pts") or [], s["pw"], s.get("sw", 4))
        return shape_matrix(s).map(path).boundingRect()
    path = shape_path(s)
    if s.get("stroke") and s.get("sw", 0) > 0:
        stroker = QPainterPathStroker()
        stroker.setWidth(s["sw"])
        path = path.united(stroker.createStroke(path))
    return shape_matrix(s).map(path).boundingRect()


def hit(s: dict, x: float, y: float, slack: float = 6, lib: dict = None) -> bool:
    """Whether a point (in the units the shape is in) is on a shape: inside a filled one, or near its line."""
    if s["kind"] == "symbol":
        return bounds(s, lib).adjusted(-slack, -slack, slack, slack).contains(QPointF(x, y))
    inv, ok = shape_matrix(s).inverted()
    if not ok:
        return False
    lp = inv.map(QPointF(x, y))
    path = shape_path(s)
    if (s.get("fill") or s["kind"] == "text") and s["kind"] != "line" and path.contains(lp):
        return True
    scale = max(1e-6, (abs(s.get("sx", 1)) + abs(s.get("sy", 1))) / 2)
    stroker = QPainterPathStroker()
    stroker.setWidth(max(s.get("sw", 2), 2) + 2 * slack / scale)
    if s["kind"] == "path" and s.get("pw") and not s.get("c"):
        outline_ = stroke_outline(s.get("pts") or [], s["pw"], s.get("sw", 4))
        stroker.setWidth(2 * slack / scale)
        return outline_.contains(lp) or stroker.createStroke(outline_).contains(lp)
    return stroker.createStroke(path).contains(lp)


def centred(pts: list):
    """A stroke's points around their middle, and where that middle is."""
    xs, ys = [q[0] for q in pts], [q[1] for q in pts]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    return [[round(q[0] - cx, 2), round(q[1] - cy, 2)] for q in pts], cx, cy


def thin(pts: list, step: float = 2.5, widths: list = None):
    """Fewer points along a hand-drawn stroke: no two closer than `step` (and their widths with them, if given)."""
    out, ws = [], []
    for i, q in enumerate(pts):
        if not out or math.hypot(q[0] - out[-1][0], q[1] - out[-1][1]) >= step:
            out.append(q)
            if widths is not None:
                ws.append(widths[i])
    if pts and out[-1] != pts[-1]:
        out.append(pts[-1])
        if widths is not None:
            ws.append(widths[-1])
    return (out, ws) if widths is not None else out


def symbol_ids(doc: dict, sid: str, seen=None) -> set:
    """Every symbol a symbol has in it, all the way down (so one is never put inside itself)."""
    seen = set() if seen is None else seen
    sym = (doc.get("symbols") or {}).get(sid)
    if sym is None or sid in seen:
        return seen
    seen.add(sid)
    for la in sym["layers"]:
        for k in la.get("keys", []):
            for s in k["shapes"]:
                if s["kind"] == "symbol":
                    symbol_ids(doc, s.get("sym"), seen)
    return seen


def copy_doc(doc: dict) -> dict:
    return copy.deepcopy(doc)
