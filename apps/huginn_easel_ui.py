"""Huginn Easel's tools, its history, and the canvas you draw on (see huginn_easel for the document itself).

Every tool works in the document's own pixels: the canvas turns your pointer into those and hands it to Easel, which
keeps all the drawing logic here, in one place, where it can be tested without a screen.
"""
import json
import math
import os
import random
import re
import threading
import time
import uuid
from pathlib import Path

import numpy as np
from PySide6.QtCore import Property, QEvent, QMimeData, QObject, QPointF, QRect, QRectF, Qt, QTimer, Signal, Slot
from PySide6.QtGui import (QBrush, QColor, QCursor, QFontDatabase, QGuiApplication, QImage, QInputDevice, QPainter, QPainterPath, QPen, QPixmap,
                           QPolygonF, QLinearGradient, QRadialGradient, QTransform)
from PySide6.QtQuick import QQuickImageProvider, QQuickPaintedItem

import huginn_easel as ez
import huginn_colour as hcolour
import huginn_colour_panel
from huginn_dragout import Shelf
import huginn_easel_drop as drop
import huginn_easel_more as more

DATA_HOME = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "huginn"
PREFS = DATA_HOME / "easel.json"
RECOVERY = DATA_HOME / "easel-recovery"        # a copy of the open picture every minute and a half while it has unsaved changes
ACTIONS = DATA_HOME / "easel-actions.json"
OPENABLE = (".easel", ".ora", ".psd", ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".gif", ".svg")
PRESETS = [("Screen", 1920, 1080), ("4K screen", 3840, 2160), ("Square post", 1080, 1080), ("Story", 1080, 1920), ("A4 at 300 dpi", 2480, 3508),
           ("Letter at 300 dpi", 2550, 3300), ("App icon", 1024, 1024), ("Banner", 1500, 500), ("Phone wallpaper", 1290, 2796)]
MIP_FROM = 2_000_000           # pictures with at least this many pixels are shown from smaller copies when zoomed out
_HISTORY_POOL = None
_SAVE_POOL = None              # one thread writes Easel's files, one after another: two saves of a file can't overlap


def history_budget() -> int:
    """Memory Undo may keep: a quarter of the computer's, between 1 and 4 GB."""
    try:
        with open("/proc/meminfo") as fh:
            total = next(int(l.split()[1]) * 1024 for l in fh if l.startswith("MemTotal:"))
    except (OSError, StopIteration, ValueError):
        total = 8 << 30
    return max(1 << 30, min(4 << 30, total // 4))


VIEW_MARGIN = 0.3              # the canvas's picture reaches this far past the screen on each side (a fraction of what shows),
                               # so a short pan or scroll is drawn from what's there instead of putting the picture together again
PIXEL_TOOLS = ["move", "transform", "select", "ellipsesel", "lasso", "wand", "quick", "subject", "brush", "eraser", "clone", "heal", "dodge", "smudge", "liquify", "fill", "gradient",
               "picker", "text", "crop", "hand", "zoom"]
VECTOR_TOOLS = ["pointer", "nodes", "pen", "rect", "ellipse", "line", "star", "text", "fill", "picker", "hand", "zoom"]
TOOL_NAMES = {"move": "Move", "select": "Rectangle selection", "ellipsesel": "Ellipse selection", "lasso": "Lasso", "wand": "Magic wand", "quick": "Quick selection", "subject": "Select subject",
              "brush": "Brush", "eraser": "Eraser", "fill": "Fill", "gradient": "Gradient", "picker": "Colour picker", "text": "Text", "crop": "Crop",
              "hand": "Hand", "zoom": "Zoom", "pointer": "Select", "pen": "Pen", "rect": "Rectangle", "ellipse": "Ellipse", "line": "Line", "star": "Star",
              "transform": "Free transform", "clone": "Clone", "heal": "Heal", "nodes": "Edit points", "dodge": "Dodge and burn", "smudge": "Smudge",
              "liquify": "Liquify"}
SHIFT, ALT, CTRL = 1, 2, 4
# the single keys that pick each tool (EaselView.keyPressEvent), shown beside their names
TOOL_KEYS = {"move": "V", "pointer": "V", "brush": "B", "eraser": "E", "select": "M", "lasso": "L", "wand": "W", "gradient": "G", "fill": "K", "picker": "I",
             "text": "T", "crop": "C", "hand": "H", "zoom": "Z", "pen": "P", "rect": "U", "ellipse": "O", "clone": "S", "heal": "J", "nodes": "A"}
HANDLES = ["tl", "t", "tr", "r", "br", "b", "bl", "l"]


def _f(value, lo: float, hi: float):
    """A number from the window, made safe: between lo and hi, or None when it isn't a number at all (nothing, text,
    not-a-number, infinity). Every setting that takes a number goes through this."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return max(lo, min(hi, v)) if math.isfinite(v) else None


def _hex(c: QColor) -> str:
    return c.name(QColor.NameFormat.HexArgb) if c.alpha() < 255 else c.name()


def eu_blend_name(b: str) -> str:
    """A style's blend, as the styles sheet names it."""
    return {"normal": "Normal", "multiply": "Multiply", "screen": "Screen", "overlay": "Overlay", "soft": "Soft Light", "add": "Add",
            "darken": "Darken", "lighten": "Lighten"}.get(b, b.title())


def _alpha_box(img: QImage) -> QRect:
    """The smallest rectangle holding everything not see-through in a picture (empty for none)."""
    a = ez.alpha_of(img)
    rows, cols = np.nonzero(a.any(axis=1))[0], np.nonzero(a.any(axis=0))[0]
    if not len(rows):
        return QRect()
    return QRect(int(cols[0]), int(rows[0]), int(cols[-1] - cols[0] + 1), int(rows[-1] - rows[0] + 1))


class Easel(QObject):
    changed = Signal()                      # layers, tools, settings: what the panels show
    painted = Signal()                      # the canvas needs drawing again
    overlaid = Signal()                     # only what's drawn over the picture moved (the brush's outline): no new picture
    # the pointer's place in the picture (the status line): its own signal, so moving the pointer doesn't make every
    # panel read Easel again (the Layers panel rebuilt with its thumbnails on each move was what made painting lag)
    cursorMoved = Signal()
    said = Signal(str, bool)
    editText = Signal(str, float, float)    # the text shape to edit, and where (document pixels)
    kept = Signal(bool)                     # a save has finished: it worked, or it didn't (`said` has said why)
    _call = Signal(object)

    def __init__(self, demo: bool = False, target: str = ""):
        super().__init__()
        self._demo = demo
        self.drag_shelf = Shelf(self, demo)                        # (what's dragged out of the window: huginn_easel_drop)
        self.doc = None
        # proofing (View › Proof Colours): the picture as it will come out on a press, a printer or another screen
        self._proof = {"on": False, "profile": "", "intent": "perceptual", "gamut": False, "paper": False}
        self._installed = None                          # the computer's colour profiles, read when first wanted
        self.tool, self.persona = "brush", "pixel"
        self.fg, self.bg = "#2B6CF0", "#FFFFFF"
        self.brush_key = "round"
        self.brush = dict(ez.BRUSHES["round"])
        self.pressure_mode = "size"                    # what a pen's pressure changes: size, opacity, both or off
        self._pressure = 1.0                           # the pen's pressure now (a mouse is always 1)
        self._stylus = False                           # a drawing tablet's pen has been seen
        self.busy = ""
        self._filled.connect(self._took_fill)
        self._subjected.connect(self._took_subject)
        self.opacity = 1.0                                       # the stroke's own opacity
        self.style = {"fill": "#5B8CFF", "stroke": "#14171C", "width": 0.0, "radius": 0.0, "points": 5, "inner": 0.5, "opacity": 1.0}
        self.text = {"font": "Inter", "size": 72, "weight": 700, "italic": False, "align": "left", "tracking": 0.0, "leading": 1.0}
        self._fprev = None                                       # a filter being tried on the canvas before it's applied
        self.tolerance, self.contiguous, self.gradient_kind, self.gradient_clear = 0.12, True, "linear", False
        self.zoom = 1.0                                          # the view tells Easel, so handles and slack match the screen
        self._undo, self._redo = [], []
        self._compacting = []                                    # steps of history being made into tiles in the background
        self._recording, self._replaying, self._batch = None, False, None      # actions: steps being kept; one playing; a folder's run
        self._actions = self._load_actions()
        self._drag = None
        self._live = None
        self._live_last, self._tweak_until = None, 0.0           # (frames while dragging: _live_frame)
        self._viewport = None                                     # what the canvas shows: (rectangle of the picture, zoom)
        self._picked = []
        self._layer_picked = False                                    # the last thing picked was a layer: Delete takes it away
        self._mask_edit = ""
        self._crop = None
        self._pen = None
        self._hover = None
        self._sel_path = QPainterPath()
        self._xform = None                                       # a free transform in progress
        self._clone_src, self._clone_off, self.heal_spot = None, None, True
        self.gradient_key, self.gradient_reverse = "fgbg", False    # which gradient (ez.GRADIENTS), and whether it runs the other way
        self._quick, self._quick_undo = None, []                 # Quick Mask: the selection as a layer to paint on, and its own undo
        self.smoothing = 0.0                                     # steadies the hand: the brush trails the pointer and evens out wobble
        self.symmetry = ""                                       # mirror painting: "", "x" (left-right), "y" (top-bottom) or "xy"
        self._node_sel = None                                    # (shape id, subpath, node) being edited
        self.retouch, self.retouch_range, self.retouch_strength = "dodge", "mid", 0.35   # round four's brushes
        self.liquify_mode, self.liquify_strength, self.smudge_strength = "push", 0.7, 0.6
        self.snap, self.rulers, self._guide_live = True, False, None
        self._dabs = {}
        self._cursor = ""
        self._call.connect(lambda fn: fn())
        self._saves = []                                         # saves and recovery copies not finished yet, the first being written
        app = QGuiApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.leaving)
        try:
            prefs = json.loads(PREFS.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            prefs = {}
        if not isinstance(prefs, dict):
            prefs = {}
        self._doc_key = uuid.uuid4().hex[:12]                       # this picture's recovery copy, while it's open
        self._autosaver = QTimer(self, interval=90_000)
        self._autosaver.timeout.connect(self._autosave)
        if not demo:
            self._autosaver.start()
        self._recent = [r for r in prefs.get("recent", []) if isinstance(r, str)][:12]
        self.fg, self.bg = prefs.get("fg", self.fg), prefs.get("bg", self.bg)
        self.snap, self.rulers = bool(prefs.get("snap", True)), bool(prefs.get("rulers", False))
        self._range, self._range_kept = None, None                # Select › Colour Range being tried: the wash shown, and the sums kept
        self._load_brushes()
        self._load_gradients()
        self._swatches = prefs.get("swatches") or ["#14171C", "#FFFFFF", "#E5484D", "#F76B15", "#FFC53D", "#30A46C", "#12A594", "#0090FF", "#3E63DD", "#8E4EC6", "#D6409F", "#8D8D8D"]
        self._colours = huginn_colour_panel.Colours(self, demo, lambda seen: _hex(drop.colour_from_screen(self, seen)))
        if demo:
            self._demo_doc()
        elif target and Path(target).is_file():
            self.open(target)

    # ------------------------------------------------------------------ what the panels read
    colours = Property(QObject, lambda self: self._colours, constant=True)
    dragShelf = Property(QObject, lambda self: self.drag_shelf, constant=True)
    hasDoc = Property(bool, lambda self: self.doc is not None, notify=changed)
    docName = Property(str, lambda self: (Path(self.doc.path).name if self.doc and self.doc.path else "Untitled") if self.doc else "", notify=changed)
    docW = Property(int, lambda self: self.doc.w if self.doc else 0, notify=changed)
    docH = Property(int, lambda self: self.doc.h if self.doc else 0, notify=changed)
    # edited since it was saved (or opened): the picture's state isn't the one saved. Undo or Redo back to exactly the saved
    # picture is "saved" again. (Each state of the picture has a number; a step of history keeps the number of the state it holds.)
    # A slider still moving after a save belongs to the step it began before it, so the picture's own number counts too.
    dirty = Property(bool, lambda self: self.doc is not None and (getattr(self, "_sid", 0) != getattr(self, "_saved_sid", 0)
                                                                  or getattr(self.doc, "saved_state", None) not in (None, self.doc.state)), notify=changed)
    saving = Property(bool, lambda self: any(not s["copy"] for s in self._saves), notify=changed)
    toolName = Property(str, lambda self: self.tool, notify=changed)
    personaName = Property(str, lambda self: self.persona, notify=changed)
    tools = Property("QVariantList", lambda self: [{"id": t, "name": TOOL_NAMES[t], "key": TOOL_KEYS.get(t, "")} for t in (PIXEL_TOOLS if self.persona == "pixel" else VECTOR_TOOLS)], notify=changed)
    layerPicked = Property(bool, lambda self: self._layer_picked, notify=changed)
    fgColour = Property(str, lambda self: self.fg, notify=changed)
    bgColour = Property(str, lambda self: self.bg, notify=changed)
    swatches = Property("QVariantList", lambda self: self._swatches, notify=changed)
    brushes = Property("QVariantList", lambda self: [{"id": k, "name": v["name"]} for k, v in ez.BRUSHES.items()], notify=changed)
    gradients = Property("QVariantList", lambda self: [{"id": k, "name": v[0], "mine": k in self._my_gradients} for k, v in ez.GRADIENTS.items()], notify=changed)
    gradientKey = Property(str, lambda self: "fgclear" if self.gradient_clear and self.gradient_key == "fgbg" else self.gradient_key, notify=changed)
    gradientReversed = Property(bool, lambda self: self.gradient_reverse, notify=changed)
    quickMaskOn = Property(bool, lambda self: self._quick is not None, notify=changed)
    brushKey = Property(str, lambda self: self.brush_key, notify=changed)
    brushSize = Property(float, lambda self: self.brush["size"], notify=changed)
    brushHardness = Property(float, lambda self: self.brush["hardness"], notify=changed)
    brushSmoothing = Property(float, lambda self: self.smoothing, notify=changed)
    brushFlow = Property(float, lambda self: self.brush["flow"], notify=changed)
    strokeOpacity = Property(float, lambda self: self.opacity, notify=changed)
    wandTolerance = Property(float, lambda self: self.tolerance, notify=changed)
    contiguousOn = Property(bool, lambda self: self.contiguous, notify=changed)
    gradientKind = Property(str, lambda self: self.gradient_kind, notify=changed)
    gradientClear = Property(bool, lambda self: self.gradient_clear, notify=changed)
    blends = Property("QVariantList", lambda self: [{"id": k, "name": n} for k, n in ez.BLEND_NAMES], constant=True)
    filters = Property("QVariantList", lambda self: [{"id": k, "name": n} for k, n in ez.FILTERS.items()], constant=True)
    adjustments = Property("QVariantList", lambda self: [{"id": k, "name": n} for k, n in ez.ADJUSTMENTS.items()], constant=True)
    presets = Property("QVariantList", lambda self: [{"name": n, "w": w, "h": h} for n, w, h in PRESETS], constant=True)
    recent = Property("QVariantList", lambda self: [{"path": r, "name": Path(r).name, "folder": str(Path(r).parent).replace(str(Path.home()), "~")} for r in self._recent if Path(r).exists()], notify=changed)
    canUndo = Property(bool, lambda self: bool(self._undo), notify=changed)
    colour = Property("QVariantMap", lambda self: self._colour_info(), notify=changed)
    profileChoices = Property("QVariantList", lambda self: self._profile_choices(), notify=changed)
    proofChoices = Property("QVariantList", lambda self: self._proof_choices(), notify=changed)
    proofIntents = Property("QVariantList", lambda self: [{"id": k, "name": n} for k, n in hcolour.INTENT_NAMES], constant=True)
    canRedo = Property(bool, lambda self: bool(self._redo), notify=changed)
    steps = Property("QVariantList", lambda self: [name for name, _ in self._undo[-14:]], notify=changed)
    hasSelection = Property(bool, lambda self: bool(self.doc and self.doc.selection is not None), notify=changed)
    cropping = Property(bool, lambda self: self._crop is not None, notify=changed)
    penActive = Property(bool, lambda self: self._pen is not None, notify=changed)
    maskEditing = Property(bool, lambda self: bool(self._mask_edit), notify=changed)
    cursorText = Property(str, lambda self: self._cursor, notify=cursorMoved)
    shapeStyle = Property("QVariantMap", lambda self: dict(self.style), notify=changed)
    transforming = Property(bool, lambda self: self._xform is not None, notify=changed)
    healSpot = Property(bool, lambda self: self.heal_spot, notify=changed)
    cloneReady = Property(bool, lambda self: self._clone_src is not None, notify=changed)
    nodePicked = Property(bool, lambda self: self._node_sel is not None, notify=changed)

    @Property("QVariantMap", notify=changed)
    def transformInfo(self):
        x = self._xform
        if not x:
            return {}
        return {"w": round(abs(x["sx"]) * 100), "h": round(abs(x["sy"]) * 100), "angle": round(x["rot"] % 360, 1), "distorted": x.get("quad") is not None}
    textStyle = Property("QVariantMap", lambda self: dict(self.text), notify=changed)

    @Property("QVariantList", constant=True)
    def fonts(self):
        fams = QFontDatabase.families()
        first = [f for f in ("Inter", "Noto Serif", "Noto Sans", "JetBrains Mono", "Noto Sans Mono") if f in fams]
        return first + [f for f in fams if f not in first and not f.startswith(".")][:300]

    @Property("QVariantList", notify=changed)
    def layers(self):
        if not self.doc:
            return []
        out = []
        layers = self.doc.layers
        for l in reversed(layers):                                # the panel lists the top layer first
            anc = more.ancestors(layers, l)
            if any(not self.doc.layer(g).get("open", True) for g in anc):
                continue                                          # inside a folded group
            out.append({"id": l["id"], "name": l["name"], "kind": l["kind"], "visible": l["visible"], "locked": l["locked"], "opacity": l["opacity"],
                        "blend": l["blend"], "hasMask": l.get("mask") is not None, "maskOn": l.get("maskOn", True), "active": l["id"] == self.doc.active,
                        "adjust": l.get("adjust", ""), "v": l.get("v", 0) + (sum(x.get("v", 0) for x in self._subtree(l)) if l["kind"] == "group" else 0),
                        "shapes": len(l.get("shapes", [])), "depth": len(anc), "open": l.get("open", True), "fx": more.has_fx(l),
                        "count": len(self._subtree(l)) - 1 if l["kind"] == "group" else 0, "filters": len(l.get("sfilters") or []),
                        "clip": bool(l.get("clip")), "lockAlpha": bool(l.get("lockAlpha"))})
        return out

    @Property("QVariantMap", notify=changed)
    def activeLayer(self):
        if not self.doc:
            return {}
        l = self.doc.layer()
        params = dict(ez.ADJUST_DEFAULTS.get(l.get("adjust", ""), {}))
        params.update(l.get("params") or {})
        if l.get("adjust") == "curves":
            params["curves"] = dict(ez.ADJUST_DEFAULTS["curves"]["curves"], **((l.get("params") or {}).get("curves") or {}))
        return {"id": l["id"], "name": l["name"], "kind": l["kind"], "opacity": l["opacity"], "blend": l["blend"], "locked": l["locked"],
                "hasMask": l.get("mask") is not None, "adjust": l.get("adjust", ""), "params": params,
                "paramList": [{"id": k, "name": n} for k, n in ez.ADJUST_PARAMS.get(l.get("adjust", ""), [])],
                "fx": more.has_fx(l), "inGroup": bool(l.get("group")), "clip": bool(l.get("clip")), "lockAlpha": bool(l.get("lockAlpha")),
                "sfilters": [{"name": ez.FILTERS.get(f["name"], f["name"]), "on": f.get("on", True), "amount": f.get("amount", 0.4)} for f in l.get("sfilters") or []]}

    @Property("QVariantMap", notify=changed)
    def picked(self):
        """The shape (or shapes) picked with the Select tool: what the style bar shows and changes."""
        shapes = self._picked_shapes()
        if not shapes:
            return {"count": 0}
        s = shapes[-1]
        return {"count": len(shapes), "which": " ".join(str(sh.get("id")) for sh in shapes), "type": s["type"], "fill": s.get("fill", ""), "stroke": s.get("stroke", ""), "width": float(s.get("width", 0)),
                "opacity": float(s.get("opacity", 1)), "radius": float(s.get("radius", 0)), "points": int(s.get("points", 5)), "inner": float(s.get("inner", 0.5)),
                "text": s.get("text", ""), "font": s.get("font", ""), "size": float(s.get("size", 0)), "weight": int(s.get("weight", 400)), "rot": float(s.get("rot", 0)),
                "fill2": s.get("fill2", ""), "gangle": float(s.get("gangle", 90)), "gkind": s.get("gkind", "linear"),
                "along": bool(s.get("along")), "pathOffset": float(s.get("pathOffset", 0)),
                "canPath": len(shapes) == 2 and sorted(x["type"] == "text" for x in shapes) == [False, True]}

    def _picked_shapes(self) -> list:
        if not self.doc:
            return []
        out = []
        for l in self.doc.layers:
            for s in l.get("shapes", []):
                if s.get("id") in self._picked:
                    out.append(s)
        return out

    # ------------------------------------------------------------------ documents
    def _demo_doc(self) -> None:
        doc = ez.Document(1600, 1000, "#F4EFE6")
        bg = doc.layers[0]
        p = QPainter(bg["image"])
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        g = QLinearGradient(0, 0, 0, 1000)
        g.setColorAt(0, QColor("#FFD3A5"))
        g.setColorAt(0.55, QColor("#FD6585"))
        g.setColorAt(1, QColor("#3A1C71"))
        p.fillRect(0, 0, 1600, 1000, g)
        p.setBrush(QColor("#FFF4D6"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(1120, 470), 170, 170)
        p.end()
        hills = ez.new_layer("pixel", "Hills", 1600, 1000)
        p = QPainter(hills["image"])
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for colour_, pts in (("#5B2A86", [(0, 700), (300, 560), (650, 690), (1000, 520), (1350, 650), (1600, 580), (1600, 1000), (0, 1000)]),
                             ("#2E1A47", [(0, 820), (380, 700), (760, 840), (1180, 720), (1600, 830), (1600, 1000), (0, 1000)])):
            p.setBrush(QColor(colour_))
            p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))
        p.end()
        doc.layers.append(hills)
        shapes = ez.new_layer("vector", "Title", 1600, 1000)
        shapes["shapes"] = [
            {"id": "s1", "type": "rect", "x": 110, "y": 120, "w": 620, "h": 250, "radius": 36, "fill": "#CCFFFFFF", "stroke": "", "width": 0, "opacity": 1},
            {"id": "s2", "type": "text", "x": 150, "y": 150, "text": "Sunna\nEasel", "font": "Inter", "size": 84, "weight": 800, "fill": "#2E1A47", "opacity": 1},
            {"id": "s3", "type": "star", "x": 600, "y": 160, "w": 90, "h": 90, "points": 5, "inner": 0.45, "fill": "#FD6585", "stroke": "#2E1A47", "width": 4, "opacity": 1},
            {"id": "s4", "type": "path", "subs": [{"nodes": [{"x": 820, "y": 300, "ox": 900, "oy": 180}, {"x": 1000, "y": 260, "ix": 950, "iy": 330, "ox": 1050, "oy": 200},
                                                            {"x": 1180, "y": 240, "ix": 1120, "iy": 160}], "closed": False}], "fill": "", "stroke": "#FFFFFF", "width": 8, "opacity": 0.9}]
        doc.layers.append(shapes)
        warm = ez.new_layer("adjust", "Warmth", 1600, 1000)
        warm["adjust"], warm["params"], warm["opacity"] = "warmth", {"warmth": 0.4}, 0.6
        doc.layers.append(warm)
        doc.active = hills["id"]
        doc.path = str(Path.home() / "Pictures" / "Evening.easel")
        self.doc = doc
        self._picked = ["s3"]

    def _remember(self, path: str) -> None:
        if not path:
            return
        self._recent = [path] + [r for r in self._recent if r != path][:11]
        self._save_prefs()

    # ------------------------------------------------------------------ brushes of your own
    def _load_brushes(self) -> None:
        """Brushes made from pictures are kept as small PNGs beside Easel's settings, and come back each time."""
        if self._demo:
            return
        try:
            files = sorted((PREFS.parent / "easel-brushes").glob("*.png"))[:60]
        except OSError:
            return
        for f in files:
            img = QImage(str(f))
            if img.isNull() or max(img.width(), img.height()) > 256:
                continue
            self._add_brush(ez.alpha_of(img.convertToFormat(ez.FMT)).astype(np.float32) / 255.0, f.stem)

    # ------------------------------------------------------------------ gradients of your own
    def _load_gradients(self) -> None:
        self._my_gradients = {}
        if self._demo:
            return
        try:
            kept = json.loads((PREFS.parent / "easel-gradients.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(kept, dict):
            return
        for key, g in list(kept.items())[:60]:
            try:
                if not (isinstance(key, str) and re.fullmatch(r"mg[0-9a-f]{8}", key)):    # (no ready-made one has a name like that)
                    continue
                stops = [(at, c.name(QColor.NameFormat.HexArgb), mid) for at, c, mid in ez.gradient_stops(g["stops"])]
                name = str(g.get("name") or "My Gradient")[:40]
            except (ValueError, TypeError, KeyError, AttributeError):
                continue
            self._my_gradients[key] = {"name": name, "stops": stops}
            ez.GRADIENTS[key] = (name, stops)

    def _save_gradients(self) -> None:
        if self._demo:
            return
        try:
            PREFS.parent.mkdir(parents=True, exist_ok=True)
            (PREFS.parent / "easel-gradients.json").write_text(json.dumps(self._my_gradients, indent=1), encoding="utf-8")
        except OSError:
            pass

    @Slot(str, result="QVariantList")
    def gradientStops(self, key: str) -> list:
        """A gradient's colours, for the editor: [{at, colour}]. The two made from the colours in hand give those."""
        stops = ez.GRADIENTS.get(key, ("", None))[1]
        if stops is None:
            end = QColor(self.fg) if key == "fgclear" else QColor(self.bg)
            if key == "fgclear":
                end.setAlpha(0)
            stops = [(0.0, QColor(self.fg)), (1.0, end)]
        return [{"at": float(at), "colour": c.name(QColor.NameFormat.HexArgb if c.alpha() < 255 else QColor.NameFormat.HexRgb), "mid": float(mid)}
                for at, c, mid in ez.gradient_stops(stops)]

    @Slot("QVariantList", str, result=str)
    def saveGradient(self, stops: list, key: str = "") -> str:
        """Keep a gradient made in the editor (a new one, or one of your own changed) and take it in hand."""
        try:
            good = [(at, c.name(QColor.NameFormat.HexArgb if c.alpha() < 255 else QColor.NameFormat.HexRgb), mid)
                    for at, c, mid in ez.gradient_stops([(st.get("at"), st.get("colour"), st.get("mid")) for st in stops if isinstance(st, dict)])]
        except (ValueError, TypeError, AttributeError):
            self.said.emit("A gradient needs at least two colours.", True)
            return ""
        if key not in self._my_gradients:
            if len(self._my_gradients) >= 60:
                self.said.emit("That's sixty gradients of your own. Forget one to make room.", True)
                return ""
            key = "mg" + os.urandom(4).hex()
            taken = {g["name"] for g in self._my_gradients.values()}
            name = next(f"My Gradient {i}" for i in range(1, 200) if f"My Gradient {i}" not in taken)
        else:
            name = self._my_gradients[key]["name"]
        self._my_gradients[key] = {"name": name, "stops": good}
        ez.GRADIENTS[key] = (name, good)
        self._save_gradients()
        self.gradient_key, self.gradient_clear = key, False
        self.said.emit(f"{name} is in the gradient list.", False)
        self.changed.emit()
        return key

    @Slot(str)
    def forgetGradient(self, key: str) -> None:
        if key not in self._my_gradients:
            return
        del self._my_gradients[key]
        ez.GRADIENTS.pop(key, None)
        if self.gradient_key == key:
            self.gradient_key = "fgbg"
        self._save_gradients()
        self.changed.emit()

    # ------------------------------------------------------------------ choosing by colour or tone
    ranges = Property("QVariantList", lambda self: [{"id": k, "name": v} for k, v in ez.RANGES.items()], constant=True)

    def _range_alpha(self, kind: str, fuzz: float):
        fuzz = _f(fuzz, 0.0, 1.0)
        if not self.doc or kind not in ez.RANGES or fuzz is None:
            return None
        key = (kind, round(fuzz, 3), self.fg if kind == "colour" else "", id(self.doc), self.doc.version, id(self.doc.selection))
        kept = self._range_kept
        if kept is not None and kept[0] == key:
            return kept[1]
        a = ez.colour_range(ez.image_to_array(self.doc.composite()), kind, self.fg, fuzz)
        if self.doc.selection is not None:                             # inside what's already selected
            a = (a.astype(np.uint16) * self.doc.selection_alpha() // 255).astype(np.uint8)
        self._range_kept = (key, a)
        return a

    def _wash_colour(self) -> str:
        """Pink, unless the picture is pink: then whichever of green, blue and yellow shows best against it."""
        kept = getattr(self, "_wash_kept", None)
        if kept is None or kept[0] != (id(self.doc), self.doc.version):
            kept = ((id(self.doc), self.doc.version), ez.wash_colour(self.doc.composite_small(self.mip())))
            self._wash_kept = kept
        return kept[1]

    washColour = Property(str, lambda self: self._wash_colour() if self.doc else ez.WASHES[0], notify=changed)

    @Slot(str, float)
    def previewRange(self, kind: str, fuzz: float) -> None:
        """Select › Colour Range, while its sheet is open: what would be selected shows as a wash over the picture."""
        a = self._range_alpha(kind, fuzz)
        if a is None:
            return
        wash = ez.alpha_image(a)
        q = QPainter(wash)
        q.setCompositionMode(ez.CM.CompositionMode_SourceIn)
        q.fillRect(wash.rect(), QColor(self._wash_colour()))
        q.end()
        self._range = wash
        self.painted.emit()

    @Slot()
    def endRange(self) -> None:
        if self._range is not None:
            self._range, self._range_kept = None, None
            self.painted.emit()

    @Slot(str, float)
    def selectRange(self, kind: str, fuzz: float) -> None:
        a = self._range_alpha(kind, fuzz)
        if a is None:
            return
        self._range = None
        if not (a > 8).any():
            self._range_kept = None
            self.said.emit("Nothing in the picture is in that range.", True)
            self.painted.emit()
            return
        self._push("Colour range")
        self._range_kept = None
        self.doc.selection = ez.alpha_image(a)
        self._selection_changed()
        self._refresh()

    def _add_brush(self, tip: np.ndarray, key: str) -> str:
        ez.CUSTOM_TIPS[key] = tip
        n = sum(1 for b in ez.BRUSHES.values() if b.get("tip") in ez.CUSTOM_TIPS and b.get("tip") != key) + 1
        ez.BRUSHES[key] = {"name": f"My Brush {n}", "size": float(min(200, max(12, tip.shape[0]))), "hardness": 1.0, "flow": 1.0, "spacing": 0.25, "scatter": 0.0, "tip": key}
        return key

    @Slot()
    def brushFromSelection(self) -> None:
        """Edit › Make a Brush from the Selection: what's selected (or the whole layer) becomes a brush tip. Dark and
        solid paints; light and see-through doesn't."""
        if not self.doc:
            return
        l = self.doc.layer()
        src = l["image"] if l["kind"] == "pixel" else self.doc.composite()
        box = self.doc.selection_box() if self.doc.selection is not None else QRect(0, 0, self.doc.w, self.doc.h)
        box = QRect(box).intersected(QRect(0, 0, self.doc.w, self.doc.h))
        if box.width() < 2 or box.height() < 2:
            self.said.emit("Choose the mark to make a brush from first.", True)
            return
        part = ez.image_to_array(self._clip(src).copy(box) if self.doc.selection is not None else src.copy(box))
        try:
            tip = ez.tip_from_picture(part)
        except ValueError as err:
            self.said.emit(str(err), True)
            return
        key = "my" + os.urandom(4).hex()
        self._add_brush(tip, key)
        if not self._demo:
            try:
                folder = PREFS.parent / "easel-brushes"
                folder.mkdir(parents=True, exist_ok=True)
                ez.alpha_image((tip * 255 + 0.5).astype(np.uint8)).save(str(folder / f"{key}.png"), "PNG")
            except OSError:
                pass
        self.tool = "brush"
        self.setBrushPreset(key)
        self.said.emit(f"“{ez.BRUSHES[key]['name']}” is in Brushes, and in your hand. It's kept for next time.", False)

    @Slot(str)
    def forgetBrush(self, key: str) -> None:
        if key in ez.CUSTOM_TIPS:
            ez.CUSTOM_TIPS.pop(key, None)
            ez.BRUSHES.pop(key, None)
            try:
                (PREFS.parent / "easel-brushes" / f"{key}.png").unlink(missing_ok=True)
            except OSError:
                pass
            if self.brush_key == key:
                self.setBrushPreset("round")
            self._dabs.clear()
            self.changed.emit()

    # ------------------------------------------------------------------ a filter tried on the canvas first
    @Slot(str, float)
    def previewFilter(self, name: str, amount: float) -> None:
        """Show what a filter would do, on the canvas, without doing it: as its slider is dragged."""
        amount = _f(amount, 0.0, 1.0)
        l = self.doc.layer() if self.doc else None
        if amount is None or not l or name not in ez.FILTERS or self._drag is not None or self._xform is not None or self._quick is not None:
            return
        if l["kind"] != "pixel" or l["locked"] or self._mask_edit:
            return
        key = (l["id"], l.get("v", 0), name, round(amount, 3), self.doc.version if self.doc.selection is not None else 0)
        if self._fprev is None or self._fprev[0] != key:
            rgba = ez.image_to_array(l["image"])
            out = ez.filter_array(rgba, name, amount)
            if self.doc.selection is not None:
                a = (self.doc.selection_alpha().astype(np.float32) / 255)[..., None]
                out = (rgba * (1 - a) + out * a + 0.5).astype(np.uint8)
            self._fprev = (key, ez.array_to_image(out))
        img = self._fprev[1]
        self._live = (l["id"], lambda _img, img=img: img)
        self.painted.emit()

    @Slot()
    def endPreview(self) -> None:
        if self._fprev is not None:
            self._fprev = None
            if self._drag is None and self._xform is None:
                self._live = None
            self.painted.emit()

    @Slot(float)
    def refineSelection(self, radius: float) -> None:
        """Select › Refine Edge: fit the selection's edge to the picture, `radius` pixels either side of where it is."""
        radius = _f(radius, 1.0, 120.0)
        if not self.doc or self.doc.selection is None or radius is None:
            return
        l = self.doc.layer()
        src = l["image"] if l["kind"] == "pixel" else self.doc.composite()
        self._push("Refine edge")
        a = ez.refine_edge(self.doc.selection_alpha(), ez.image_to_array(src), radius)
        self.doc.selection = ez.alpha_image(a) if a.any() else None
        self._selection_changed()
        self._refresh()

    def _save_prefs(self) -> None:
        if self._demo:
            return
        try:
            PREFS.parent.mkdir(parents=True, exist_ok=True)
            PREFS.write_text(json.dumps({"recent": self._recent, "fg": self.fg, "bg": self.bg, "swatches": self._swatches, "snap": self.snap,
                                         "rulers": self.rulers}, indent=1), encoding="utf-8")
        except OSError:
            pass

    def _fresh(self) -> None:
        self._drop_drag()
        self._undo, self._redo, self._picked, self._crop, self._pen, self._mask_edit, self._drag = [], [], [], None, None, "", None
        self._compacting = []
        # nothing of the last picture carries into this one: a transform left open, a stroke's preview, the clone
        # source and the point being edited all pointed at its layers (and kept them, and their memory, alive)
        self._xform, self._live, self._clone_src, self._clone_off, self._node_sel, self._hover, self._guide_live = None, None, None, None, None, None, None
        self._last_point = None
        self._quick, self._quick_undo = None, []
        # the last picture's big working buffers go with it (liquify's, Quick Mask's wash, the kept view and histogram)
        self._lq = None
        for name in ("_quick_wash", "_wash_kept", "_last_view", "_hist"):
            if hasattr(self, name):
                setattr(self, name, None)
        self._batch_cancel = False
        self._fprev = None
        self._range, self._range_kept = None, None
        if hasattr(self, "_doc_key"):                                  # the picture before this one went on purpose: so does its copy
            self._forget_recovery()
        self._doc_key, self._auto_sid = uuid.uuid4().hex[:12], None
        self._next_sid = getattr(self, "_next_sid", 0) + 1         # a new or opened picture: as it is, it's "saved"
        self._sid = self._saved_sid = self._next_sid
        self._selection_changed()
        self.changed.emit()
        self.painted.emit()

    @Slot(int, int, str)
    def newDoc(self, w: int, h: int, background: str) -> None:
        w, h = max(1, min(int(w), 16384)), max(1, min(int(h), 16384))
        if w * h > ez.NEW_AREA:                                   # (a brush stroke on it works on whole copies of it)
            k = math.sqrt(ez.NEW_AREA / (w * h))
            w, h = max(1, int(w * k)), max(1, int(h * k))
            self.said.emit(f"A new picture can be up to {ez.NEW_AREA // 1_000_000} megapixels: this one is {w:,} × {h:,}, the same shape.", False)
        self.doc = ez.Document(w, h, None if background == "transparent" else (background or "#FFFFFF"))
        self._fresh()

    @Slot(str)
    def open(self, path: str) -> None:
        path = path.replace("file://", "")
        try:
            doc = ez.open_any(path)
        except (OSError, ValueError, KeyError, zipfile_error()) as err:
            self.said.emit(f"Couldn't open “{Path(path).name}”: {getattr(err, 'strerror', None) or err}", True)
            return
        self.doc = doc
        self._fresh()
        damaged = [l["name"] for l in doc.layers if l["id"] in set(getattr(doc, "damaged", []) or [])]
        if damaged:                                                  # opened, but say so: saving over it would keep the blanks
            self.said.emit(f"Part of “{Path(path).name}” is damaged: {', '.join(damaged[:4])}{' and more' if len(damaged) > 4 else ''} "
                           "couldn't be read and are blank. Save under a new name to keep the original.", True)
        skipped = getattr(doc, "skipped", None) or []
        if skipped:
            self.said.emit(f"{len(skipped)} layer{'s' if len(skipped) != 1 else ''} in “{Path(path).name}” "
                           f"{'aren' if len(skipped) != 1 else 'isn'}'t a picture Easel reads ({', '.join(skipped[:3])}), so {'they were' if len(skipped) != 1 else 'it was'} left out.", True)
        if doc.path:
            self._remember(path)
        else:
            self._opened_from = path
            self._remember(path)

    @Slot(str, result="QVariantList")
    def browse(self, folder: str):
        """A folder's contents for the Open and Save sheets: folders first, then pictures Easel can open."""
        base = Path(folder.replace("file://", "") or str(Path.home() / "Pictures")).expanduser()
        out = []
        try:
            for p in sorted(base.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
                if p.name.startswith("."):
                    continue
                if p.is_dir() or p.suffix.lower() in OPENABLE:
                    out.append({"name": p.name, "path": str(p), "dir": p.is_dir()})
        except OSError:
            pass
        return out[:600]

    @Property(str, constant=True)
    def home(self):
        return str(Path.home())

    @Slot(result=str)
    def suggestedName(self):
        if self.doc and self.doc.path:
            return Path(self.doc.path).stem
        return Path(getattr(self, "_opened_from", "")).stem or "Untitled"

    @Slot(result=str)
    def suggestedFolder(self):
        if self.doc and self.doc.path:
            return str(Path(self.doc.path).parent)
        src = getattr(self, "_opened_from", "")
        return str(Path(src).parent) if src else str(Path.home() / "Pictures")

    @Slot(result=bool)
    def save(self) -> bool:
        """Save the picture where it's kept, in the background (`kept` says how it went). False: it has no place yet."""
        if not self.doc:
            return False
        going = [s["path"] for s in self._saves if s["doc"] is self.doc and not s["copy"]]     # (its first save may still be going)
        path = going[-1] if going else self.doc.path
        if not path:
            return False                                            # the window asks where
        self.keepAs(path)
        return True

    @Slot(str, result=bool)
    def fileExists(self, path: str) -> bool:
        """Whether there's a file of this name already (the save sheet asks before writing over it)."""
        try:
            return Path(str(path).replace("file://", "")).exists()
        except (OSError, ValueError):
            return False

    @Slot(str)
    def keepAs(self, path: str) -> None:
        """Save the picture as `path`, in the background: the window stays free, and `kept` says how it went."""
        if self.doc is None:
            return
        path = path.replace("file://", "")
        if not path.endswith(".easel"):
            path += ".easel"
        if self._demo:
            self.doc.path, self.doc.saved_state, self._saved_sid = path, self.doc.state, getattr(self, "_sid", 0)
            self.said.emit(f"Saved “{Path(path).name}”.", False)
            self.changed.emit()
            self.kept.emit(True)
            return
        if self._drag is not None:
            self._settle()                                           # (Ctrl+S in the middle of a stroke: as far as it got)
        if self._xform is not None:
            self.applyTransform()                                    # (what's on screen is what's saved, as for any other command)
        self._save_later(path)

    @Slot(str, result=bool)
    def saveAs(self, path: str) -> bool:
        """Save the picture as `path` and wait for it (for scripts and tests; the window uses save and keepAs)."""
        if self.doc is None:
            return False
        self.keepAs(path)
        if self._saves:
            last = self._saves[-1]
            self._wait_saves()
            return last["good"]
        return True

    # Saving happens on a thread of its own: packing a big picture takes seconds, and the window stood still for all of
    # them. What's saved is the picture as it was when Save was pressed (Document.still); what's done meanwhile is kept.
    def _save_later(self, path: str, copy: str = "") -> None:
        """Have the picture as it is now written to `path`, after whatever is being written already. `copy`: this is
        the recovery copy of that name, not a save."""
        # one asked for earlier that hasn't begun: this one has all it had, so only one picture is ever kept waiting
        self._saves = [s for s in self._saves if s["future"] is not None or s["doc"] is not self.doc or s["path"] != path]
        self._saves.append({"doc": self.doc, "sid": getattr(self, "_sid", 0), "state": self.doc.state, "still": self.doc.still(), "path": path,
                            "copy": copy, "was": self.doc.path, "good": False, "over": False, "future": None})
        self._start_save()
        self.changed.emit()

    def _start_save(self) -> None:
        global _SAVE_POOL
        if not self._saves or self._saves[0]["future"] is not None:
            return
        if _SAVE_POOL is None:
            from concurrent.futures import ThreadPoolExecutor
            _SAVE_POOL = ThreadPoolExecutor(1, thread_name_prefix="easel-save")
        s = self._saves[0]

        def work():
            still, s["still"] = s["still"], None                     # (let go of as soon as it's written)
            try:
                still.save_easel(s["path"])
                if s["copy"]:
                    about = {"name": Path(s["was"]).name if s["was"] else "Untitled", "was": s["was"] or ""}
                    Path(s["path"]).with_suffix(".json").write_text(json.dumps(about), encoding="utf-8")
                return None
            except Exception as err:                                 # noqa: BLE001  (any failure is said; it isn't marked saved)
                return f"{getattr(err, 'strerror', None) or err}"

        def told(_future):
            try:
                self._call.emit(lambda: self._save_done(s))
            except RuntimeError:                                     # (Easel itself has gone meanwhile)
                pass
        s["future"] = _SAVE_POOL.submit(work)
        s["future"].add_done_callback(told)

    def _save_done(self, s: dict) -> None:
        """On the window's thread, once the file is written (or couldn't be)."""
        if s["over"]:                                                # (it was waited for, and dealt with then)
            return
        err = s["future"].result()
        s["over"], s["good"] = True, err is None
        self._saves.remove(s)
        self._start_save()
        aside = self._batch["kept"] if self._batch is not None else (None,)      # (a folder being worked through: the picture is put by)
        here = s["doc"] is self.doc or s["doc"] is aside[0]
        if s["copy"]:
            if not here or s["copy"] != self._doc_key:                # closed on purpose while it was being written
                self._forget_recovery(s["copy"])
            elif s["good"]:
                self._auto_sid = (s["sid"], s["state"])
            return
        if not s["good"]:
            self.changed.emit()
            self.said.emit(f"Couldn't save: {err}", True)
            self.kept.emit(False)
            return
        s["doc"].path, s["doc"].saved_state = s["path"], s["state"]
        if s["doc"] is self.doc:
            self._saved_sid = s["sid"]                               # (changes made while it was written are still unsaved)
        elif here:
            self._batch["kept"] = (*aside[:4], s["sid"])
        if here:
            self._forget_recovery()                                  # saved: the recovery copy isn't needed
            self._auto_sid = None
        self._remember(s["path"])
        self.changed.emit()
        self.said.emit(f"Saved “{Path(s['path']).name}”.", False)
        self.kept.emit(True)

    def _wait_saves(self) -> None:
        """Wait for everything being written, and deal with how it went."""
        while self._saves:
            s = self._saves[0]
            s["future"].result()
            self._save_done(s)

    @Slot()
    def leaving(self) -> None:
        """Easel is closing: a save still going is finished first."""
        self._wait_saves()

    @Slot(str, int)
    def exportAs(self, path: str, quality: int) -> None:
        if not self.doc:
            return
        quality = max(1, min(100, int(quality)))
        path = path.replace("file://", "")
        if Path(path).suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp", ".svg", ".pdf", ".ora", ".psd", ".tif", ".tiff", ".bmp"):
            path += ".png"
        try:
            self.doc.export_note = ""
            if path.lower().endswith(".ora"):
                self.doc.save_ora(path)
            else:
                self.doc.export(path, quality)
        except (OSError, ValueError) as err:
            self.said.emit(f"Couldn't export: {err}", True)
            return
        kind = Path(path).suffix.upper().lstrip(".")
        extra = (" Shapes stay shapes in it." if kind in ("SVG", "PDF") else " Krita and GIMP open it with its layers." if kind == "ORA"
                 else " Photoshop opens it with its layers (shapes and type as pictures)." if kind == "PSD" else "")
        note = getattr(self.doc, "export_note", "")
        if note and kind in ("SVG", "PDF"):
            extra = " " + note
        elif note and kind in ("ORA", "PSD"):
            extra += " " + note
        self.said.emit(f"Exported “{Path(path).name}”.{extra}", False)

    @Slot()
    def closeDoc(self) -> None:
        self._drop_drag()
        self._forget_recovery()                                     # (closed on purpose: its recovery copy goes)
        self.doc = None
        self._fresh()

    # ------------------------------------------------------------------ the recovery copy
    def _autosave(self) -> None:
        """While the picture has unsaved changes, a copy of it goes in Easel's recovery folder now and then (not over the
        picture's own file): after a crash or a power cut, the start screen offers it back."""
        d = self.doc
        if d is None or self._demo or not self.dirty or self._batch is not None or self._drag is not None or self._xform is not None:
            return
        if getattr(self, "_auto_sid", None) == (self._sid, d.state) or self._saves:   # (nothing new since the last copy; or busy writing: next time)
            return
        self._save_later(str(RECOVERY / f"{self._doc_key}.easel"), self._doc_key)    # (one that can't be made: the picture is untouched)

    def _forget_recovery(self, key: str = None) -> None:
        for ext in (".easel", ".json"):
            try:
                (RECOVERY / f"{key or self._doc_key}{ext}").unlink()
            except OSError:
                pass

    @Property("QVariantList", notify=changed)
    def recoverable(self):
        """Pictures with changes that were never saved, from a time Easel didn't close properly: [{path, name, when}]."""
        if self._demo or self.doc is not None:
            return []
        out = []
        for f in sorted(RECOVERY.glob("*.easel"), key=lambda q: -q.stat().st_mtime) if RECOVERY.is_dir() else []:
            if f.stem == self._doc_key:
                continue
            try:
                info = json.loads(f.with_suffix(".json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                info = {}
            out.append({"path": str(f), "name": str((info if isinstance(info, dict) else {}).get("name") or "Untitled"),
                        "when": time.strftime("%-d %b, %H:%M", time.localtime(f.stat().st_mtime))})
        return out[:6]

    @Slot(str)
    def recover(self, path: str) -> None:
        """Open a recovery copy: it comes back with unsaved changes (Save asks where it goes)."""
        f = Path(path)
        if f.parent != RECOVERY or f.suffix != ".easel":
            return
        try:
            doc = ez.open_any(str(f))
        except (OSError, ValueError, KeyError, zipfile_error()) as err:
            self.said.emit(f"That copy couldn't be opened: {err}", True)
            return
        try:
            info = json.loads(f.with_suffix(".json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            info = {}
        was = (info if isinstance(info, dict) else {}).get("was") or ""
        self.doc = doc
        self._fresh()
        doc.path = None
        self._doc_key = f.stem                                       # (its copy keeps being made in the same place)
        self._saved_sid = -1                                         # unsaved, as it was
        self.changed.emit()
        self.said.emit("Recovered. Save it to keep it" + (f" (it was “{Path(was).name}”)." if was else "."), False)

    @Slot(str)
    def forgetRecovered(self, path: str) -> None:
        f = Path(path)
        if f.parent == RECOVERY and f.suffix == ".easel":
            self._forget_recovery(f.stem)
            self.changed.emit()

    # ------------------------------------------------------------------ history
    def _push(self, name: str) -> None:
        if self._fprev is not None:                                   # (a filter being tried is put away before anything is really done)
            self._fprev, self._live = None, None
        self._range = None                                            # (and so is a colour range being tried)
        if self._quick is not None:                                   # anything else that changes the picture finishes the Quick Mask first
            self.quickMask()
        if self._drag is not None and not getattr(self, "_pointing", False):
            self._settle()                                            # (a command from the keyboard in the middle of a stroke)
        if self._xform is not None:
            self.applyTransform()                                     # a free transform still open is applied first: the next
                                                                      # command (a resize, a merge) must not leave it holding the old picture
        self._trim_history()
        snap = self.doc.snapshot()
        snap["_sid"] = getattr(self, "_sid", 0)                       # the state it holds; the picture becomes a new one
        self._next_sid = getattr(self, "_next_sid", 0) + 1
        self._sid = self._next_sid
        if self._undo:                                                # the step before keeps only what differs from this one
            self._compact_later(self._undo[-1][1], snap)              # (worked out in the background: nothing waits for it)
        self._undo.append((name, snap))
        self._redo.clear()

    def _compact_later(self, old: dict, newer: dict) -> None:
        """A step of history made into tiles in the background (comparing two 48-megapixel layers takes a fifth of a
        second: not something to wait for at the start of every stroke). Both pictures stay as they are meanwhile:
        whatever paints next paints on a copy."""
        global _HISTORY_POOL
        if _HISTORY_POOL is None:
            from concurrent.futures import ThreadPoolExecutor
            _HISTORY_POOL = ThreadPoolExecutor(1, thread_name_prefix="easel-history")
        self._compacting.append(_HISTORY_POOL.submit(ez.compact_snapshot, old, newer))

    def _settle_history(self, all_of_it: bool = True) -> None:
        """Wait for steps still being made into tiles (before history itself is touched). Not `all_of_it`: the newest
        is left to finish in the background (a new stroke waited for it, every time, when it was quick)."""
        pending, self._compacting = self._compacting, []
        for f in pending:
            if not all_of_it and f is pending[-1] and not f.done():
                self._compacting.append(f)
                continue
            try:
                f.result()
            except Exception:                                       # noqa: BLE001 (a step that couldn't be made smaller stays whole)
                pass

    def _trim_history(self) -> None:
        """History goes back up to a hundred steps, as far as its budget of memory allows (counted for real: what
        each step keeps of its own, which is only the tiles it changed for all but the last)."""
        self._settle_history(all_of_it=False)
        budget = history_budget()
        now = {"layers": self.doc.layers, "selection": self.doc.selection} if self.doc else None
        # (the step before the newest may still be being made into tiles against it: it isn't read meanwhile, and the
        # oldest go first anyway)
        busy = len(self._undo) - 2 if self._compacting else -1
        sizes = [0 if k == busy else ez.snapshot_bytes(snap, now if k == len(self._undo) - 1 else None) for k, (_n, snap) in enumerate(self._undo)]
        while len(self._undo) > 100 or (len(self._undo) > 8 and sum(sizes) > budget):
            self._undo.pop(0)
            sizes.pop(0)

    def _unpush(self):
        """The last step taken back off the history (it changed nothing after all, or it's being cancelled): the
        step under it is made whole again. Returns (name, snapshot) of what was taken off."""
        self._settle_history()
        name, snap = self._undo.pop()
        self._sid = snap.get("_sid", self._sid)                       # (the step changed nothing: the state is the one before it)
        if self._undo:
            ez.expand_snapshot(self._undo[-1][1], snap)
        return name, snap

    def _step_back(self) -> None:
        """One step of Undo: the picture as it was, and where it is now kept for Redo."""
        self._settle_history()
        name, snap = self._undo.pop()
        cur = self.doc.snapshot()
        cur["_sid"], self._sid = getattr(self, "_sid", 0), snap.get("_sid", -1)
        if self._redo:
            self._compact_later(self._redo[-1][1], cur)
        self._redo.append((name, cur))
        self.doc.restore(snap)
        if self._undo:
            ez.expand_snapshot(self._undo[-1][1], snap)

    def _step_forward(self) -> None:
        self._settle_history()
        name, snap = self._redo.pop()
        cur = self.doc.snapshot()
        cur["_sid"], self._sid = getattr(self, "_sid", 0), snap.get("_sid", -1)
        if self._undo:
            self._compact_later(self._undo[-1][1], cur)
        self._undo.append((name, cur))
        self.doc.restore(snap)
        if self._redo:
            ez.expand_snapshot(self._redo[-1][1], snap)

    @Property("QVariantList", notify=changed)
    def history(self):
        """Every step that can be undone, then the ones that can be redone: [{name, state}] where state is
        "done", "now" (where the picture is) or "undone"."""
        if not self.doc:
            return []
        rows = [{"name": "Where it began" if len(self._undo) < 60 else "Earliest kept", "state": "done"}]
        rows += [{"name": name, "state": "done"} for name, _ in self._undo]
        rows[-1]["state"] = "now"
        rows += [{"name": name, "state": "undone"} for name, _ in reversed(self._redo)]
        return rows

    @Slot(int)
    def historyTo(self, k: int) -> None:
        """Go back (or forward again) to just after step k of the history (0: where it began)."""
        if not self.doc:
            return
        self._settle()
        if self._xform is not None:
            self.cancelTransform()
        now = len(self._undo)
        for _ in range(max(0, now - k)):
            if not self._undo:
                break
            self._step_back()
        for _ in range(max(0, k - now)):
            if not self._redo:
                break
            self._step_forward()
        self._after_history()

    @Slot()
    def undo(self) -> None:
        if self.doc and self._drag is not None:
            self._settle()
        if self.doc and self._quick is not None:                      # in Quick Mask, Undo takes back the last thing painted on it
            if self._quick_undo:
                self._quick["image"] = self._quick_undo.pop()
                self._quick["v"] = ez.next_v()
                self._refresh()
            return
        if not self._undo or not self.doc:
            return
        if self._pen is not None:
            self.finishPen()
        if self._xform is not None:
            self.cancelTransform()
            return
        self._step_back()
        self._after_history()

    @Slot()
    def redo(self) -> None:
        if self.doc and self._drag is not None:
            self._settle()
        if not self._redo or not self.doc:
            return
        self._step_forward()
        self._after_history()

    def _after_history(self) -> None:
        self._picked = [i for i in self._picked if any(s.get("id") == i for l in self.doc.layers for s in l.get("shapes", []))]
        self._crop, self._drag, self._live = None, None, None
        self._selection_changed()
        self.changed.emit()
        self.painted.emit()

    # ------------------------------------------------------------------ the canvas
    def render(self) -> QImage:
        if not self.doc:
            return QImage()
        d = self._drag
        if d and self._live is not None and d.get("which", "image") == "image" and (d.get("kind") == "brush" or d.get("patch") is not None):
            return self._brush_frame(d)
        return self.doc.composite_small(self.mip(), self._live)

    def setViewport(self, view: QRectF, zoom: float) -> None:
        """The canvas says what it shows (a rectangle of the picture, in its pixels) and how big."""
        if isinstance(view, QRectF) and all(math.isfinite(v) for v in (view.x(), view.y(), view.width(), view.height())):
            self._viewport = (QRectF(view), float(zoom) if isinstance(zoom, (int, float)) and math.isfinite(zoom) and zoom > 0 else self.zoom)

    def frame_rect(self, k: int, margin: bool = True) -> QRect:
        """The part of the picture the canvas's picture covers: what shows, and some way past it on every side (in
        whole k×k blocks). The whole picture when nothing has said what shows."""
        doc = self.doc
        whole = QRect(0, 0, doc.w, doc.h)
        if self._viewport is None:
            return whole
        v = self._viewport[0].intersected(QRectF(whole))
        if v.isEmpty():
            return ez.aligned(QRect(0, 0, 1, 1), k, doc.w, doc.h)
        mx, my = (v.width() * VIEW_MARGIN, v.height() * VIEW_MARGIN) if margin else (1, 1)
        return ez.aligned(v.adjusted(-mx, -my, mx, my).toAlignedRect().intersected(whole), k, doc.w, doc.h)

    def render_view(self, view: QRectF = None, zoom: float = None) -> tuple:
        """What the canvas draws: (picture, the rectangle of the document it covers, k: how many times smaller than
        life it is). Only what shows (and a margin round it) is put together: the cost of a change, a pan or a brush
        frame goes with the screen, not with the picture, so a 50-megapixel picture at 100% keeps up like a small one."""
        if view is not None:
            self.setViewport(view, zoom if zoom else self.zoom)
        if not self.doc:
            return QImage(), QRect(), 1
        k = self.mip()
        f = self.frame_rect(k)
        d = self._drag
        if d and self._live is not None and d.get("which", "image") == "image" and (d.get("kind") == "brush" or d.get("patch") is not None):
            return self._shown(self._brush_frame(d, f, k)), f, k
        if self._live is not None or time.monotonic() < self._tweak_until:
            return self._live_frame(k)
        lv = self._live_last                                           # a slider's last frame, nothing changed since: kept
        if lv is not None and len(lv) > 4 and lv[4] is not None and lv[2] == k:   # (only what shows: a pan past it asks again)
            fl = self.frame_rect(k, margin=False)
            if lv[1] == fl and lv[4] == self._view_key(fl, k):
                return lv[3], fl, k
        self._live_last = None
        key = self._view_key(f, k) if self._live is None else None
        last = getattr(self, "_last_view", None)
        if key is not None and last is not None and last[0] == key:   # nothing that shows has changed: the same picture
            return last[1], f, k
        img = self._shown(self.doc.composite_view(f, k, self._live))
        self._last_view = (key, img) if key is not None else None
        return img, f, k

    def _live_frame(self, k: int) -> tuple:
        """A frame while something is dragged (a layer moved, a transform, a slider): only what shows, not the margin
        round it (2.6 times less to put together; a pan afterwards asks for the rest), and when what changed since the
        last frame is known (a moved layer: where it was and where it is), only that part put together again, into a
        copy of the last frame. The same picture as putting all of it together: each part of the picture is worked out
        from the same part of every layer."""
        doc = self.doc
        f = self.frame_rect(k, margin=False)
        token = (id(self._drag), id(self._xform), id(doc), doc.w, doc.h, self._colour_key())
        last = self._live_last
        key = self._view_key(f, k) if self._live is None else None     # (a slider: nothing new since the last frame, the same)
        if key is not None and last is not None and len(last) > 4 and last[4] == key:
            return last[3], f, k
        changed = self._live_changed()
        if last is not None and last[0] == token and last[1] == f and last[2] == k and changed is not None:
            r = ez.aligned(changed.intersected(f), k, doc.w, doc.h).intersected(f)
            img = last[3]
            if not r.isEmpty():
                img = img.copy()
                patch = self._shown(doc.composite_view(r, k, self._live))
                p = QPainter(img)
                p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
                p.drawImage(QPointF((r.x() - f.x()) / k, (r.y() - f.y()) / k), patch)
                p.end()
        else:
            img = self._shown(doc.composite_view(f, k, self._live))
        self._live_last = (token, QRect(f), k, img, key)
        return img, f, k

    def _live_changed(self):
        """The part of the picture that may look different from the last live frame (None: not known, all of it)."""
        x = self._xform
        if x is not None and self._live is not None and x.get("floating") is not None:      # a free transform: where the
            if "extent" not in x:                                                            # picture was and is drawn
                x["extent"] = _alpha_box(x["floating"])
            if x["extent"].isEmpty():
                return QRect()
            now = self._xform_matrix().mapRect(QRectF(x["extent"])).toAlignedRect().adjusted(-2, -2, 2, 2)
            was = x.get("shown_box")
            x["shown_box"] = now
            return None if was is None else was.united(now)
        d = self._drag
        if not d or d.get("kind") != "move" or "members" in d or d["layer"]["kind"] != "pixel":
            return None
        if "reach" not in d:                                           # styles draw past what a layer holds (a shadow): its
            doc, l = self.doc, d["layer"]                              # own, and a styled group's it's in
            d["reach"] = max([more.fx_reach(l) if more.has_fx(l) else 0]
                             + [more.fx_reach(g) for g in (doc.layer(x) for x in more.ancestors(doc.layers, l)) if g and more.has_fx(g)])
        if "moved_box" not in d:                                       # (what the layer holds, found once a drag)
            d["moved_box"] = _alpha_box(d.get("floating", d["layer"]["image"]))
        ext = d["moved_box"]
        now = (round(d["dx"]), round(d["dy"]))
        was = d.get("shown_at")
        d["shown_at"] = now
        if was is None:
            return None
        if ext.isEmpty():
            return QRect()
        g = d["reach"] + 1
        return ext.translated(*was).united(ext.translated(*now)).adjusted(-g, -g, g, g)

    def tweaking(self) -> None:
        """A slider is being dragged: frames show only what shows until it rests (see _live_frame)."""
        self._tweak_until = time.monotonic() + 0.25

    # -------------------------------------------------------------- colour: the picture's profile, and proofing
    def _shown(self, img):
        """The canvas's picture as the screen gets it: the picture's numbers turned from its profile into sRGB (the
        compositor shows sRGB right on the screen, with the screen's own profile), or while proofing, into how it
        will come out on the proofing device, then sRGB. Colours that device can't make: flat grey (Gamut Warning)."""
        doc = self.doc
        try:
            if self._proof["on"] and self._proof["profile"]:
                t = hcolour.proof_transform(doc.icc or hcolour.standard("srgb"), hcolour.load(self._proof["profile"]),
                                            self._proof["intent"], self._proof["gamut"], self._proof["paper"])
                return hcolour.apply_qimage(img, t)
            if doc.icc:
                return hcolour.to_srgb(img, doc.icc)
        except Exception as err:                                      # noqa: BLE001  (a profile Little CMS can't use)
            if not getattr(self, "_colour_warned", False):
                self._colour_warned = True
                self.said.emit(f"The colour profile couldn't be used, so the picture shows as sRGB ({err}).", True)
        return img

    def _colour_key(self) -> tuple:
        doc = self.doc
        p = self._proof
        return (hash(doc.icc) if doc and doc.icc else 0, p["on"], p["profile"], p["intent"], p["gamut"], p["paper"])

    def _installed_profiles(self) -> list:
        if self._installed is None:
            skip = ("swapped", "bluish", "crayon", "x11", "gamma5", "gamma6", "cineon", "cinelog", "lstar", "itulab", "gray-cie", "ciergb", "cie-rgb")
            self._installed = [p for p in hcolour.installed() if not any(w in (p["name"] + p["id"]).lower().replace(" ", "") for w in skip)]
        return self._installed

    def _colour_info(self) -> dict:
        doc = self.doc
        p = self._proof
        proof_name = next((c["name"] for c in self._proof_choices() if c["id"] == p["profile"]), "") if p["profile"] else ""
        return {"profile": hcolour.name_of(doc.icc) if doc else "", "srgb": not (doc and doc.icc), "bits": 8,
                "proofing": bool(p["on"] and p["profile"]), "proofProfile": p["profile"], "proofName": proof_name,
                "intent": p["intent"], "gamut": p["gamut"], "paper": p["paper"],
                "printProfiles": any(c["space"] == "CMYK" for c in self._installed_profiles())}

    def _profile_choices(self) -> list:
        """Working spaces to assign or convert to: the standard ones, then RGB profiles installed on the computer."""
        out = [{"id": sid, "name": v[0], "note": hcolour.SPACE_NOTES.get(sid, ""), "standard": True} for sid, v in hcolour.SPACES.items()]
        std_names = {v[0].lower() for v in hcolour.SPACES.values()} | {"srgb iec61966-2.1", "compatible with adobe rgb (1998)"}
        for p in self._installed_profiles():
            if p["space"] == "RGB" and p["class"] in ("display", "space", "input") and p["name"].lower() not in std_names:
                out.append({"id": p["id"], "name": p["name"], "note": "Installed", "standard": False})
        return out

    def _proof_choices(self) -> list:
        """What to proof for: print (the CMYK profiles installed: presses, papers), then screens (sRGB, phones'
        Display P3), then other RGB devices installed (photo printers)."""
        inst = self._installed_profiles()
        out = [{"id": p["id"], "name": p["name"], "space": "CMYK", "kind": "Print"} for p in inst if p["space"] == "CMYK"]
        out += [{"id": sid, "name": hcolour.SPACES[sid][0], "space": "RGB", "kind": "Screen"} for sid in ("srgb", "display-p3")]
        out += [{"id": p["id"], "name": p["name"], "space": "RGB", "kind": "Printer"} for p in inst if p["space"] == "RGB" and p["class"] == "output"]
        return out

    @Slot(str, bool)
    def setDocProfile(self, pid: str, convert: bool) -> None:
        """Image › Colour Profile: give the picture another profile. Convert: the colours stay as they look and the
        numbers change (each pixel layer turned into the new profile). Assign: the numbers stay and the look changes
        (for a picture that came without a profile, or with the wrong one)."""
        if not self.doc:
            return
        try:
            new = hcolour.load(pid)
        except (OSError, ValueError) as err:
            self.said.emit(str(err) or "That profile can't be read.", True)
            return
        if hcolour.info(new).get("space") != "RGB":
            self.said.emit("A picture's profile has to be an RGB one.", True)
            return
        new = None if pid == "srgb" else new
        if (new or b"") == (self.doc.icc or b""):
            return
        self._push(("Convert to " if convert else "Assign ") + hcolour.name_of(new))
        if convert:
            src = self.doc.icc or hcolour.standard("srgb")
            dst = new or hcolour.standard("srgb")
            for l in self.doc.layers:
                for key in ("image", "source"):
                    if l.get(key) is not None and l["kind"] in ("pixel", "smart"):
                        l[key] = hcolour.convert_qimage(l[key], src, dst, "relative")
                l["v"] = ez.next_v()
        self.doc.icc = new
        self.doc.touch()
        self._last_view = None
        self.changed.emit()
        self.painted.emit()
        self.said.emit(("Converted to " if convert else "Now ") + hcolour.name_of(new) + ("." if convert else ": the numbers are the same, so the colours look different."), False)

    @Slot(str, "QVariant")
    def setProof(self, key: str, value) -> None:
        """View › Proof Colours and its setup: "on", "profile", "intent", "gamut" (Gamut Warning), "paper" (the
        paper's white and the ink's black)."""
        if key not in self._proof:
            return
        if key == "intent" and value not in hcolour.INTENTS:
            return
        if key == "profile":
            value = str(value or "")
            if value and value not in [c["id"] for c in self._proof_choices()]:
                return
        if key in ("on", "gamut", "paper"):
            value = bool(value)
        self._proof[key] = value
        if key == "on" and value and not self._proof["profile"]:
            choices = self._proof_choices()
            first = next((c for c in choices if c["space"] == "CMYK" and "fogra39" in c["name"].lower().replace(" ", "")), None) or (choices[0] if choices else None)
            self._proof["profile"] = first["id"] if first else ""
        self._last_view = None
        self.changed.emit()
        self.painted.emit()
        if key == "gamut" and value and self._proof["on"] and self.doc:
            try:
                share = hcolour.gamut_share(self.doc.flattened(), self.doc.icc, hcolour.load(self._proof["profile"]), self._proof["intent"])
                self.said.emit("Every colour can be made." if share < 0.005 else f"About {max(1, round(share * 100))}% of the picture can't be made exactly: it shows grey.", False)
            except Exception:                                         # noqa: BLE001
                pass

    @Slot(str)
    def addProfile(self, path: str) -> None:
        """A profile from a print shop or a printer's maker, kept with the computer's (~/.local/share/icc)."""
        try:
            hcolour.add(path)
        except (OSError, ValueError) as err:
            self.said.emit(str(err) or "That profile can't be read.", True)
            return
        self._installed = None
        self.changed.emit()
        self.said.emit("Added. It's in the list now.", False)

    def _view_key(self, f: QRect, k: int) -> tuple:
        """Everything the canvas's picture depends on, for knowing it hasn't changed: each layer's version and how it
        shows, the window and the size."""
        doc = self.doc
        return (id(doc), doc.w, doc.h, f.x(), f.y(), f.width(), f.height(), k, self._colour_key(),
                tuple((l["id"], l.get("v", 0), l["visible"], l["opacity"], l["blend"], l.get("maskOn", True), bool(l.get("clip")), bool(l.get("lockAlpha")),
                       l.get("group"), l.get("adjust"), more.dumps(l.get("fx")), more.dumps(l.get("params")), more.dumps(l.get("sfilters")),
                       l["mask"].cacheKey() if l.get("mask") is not None else 0) for l in doc.layers))

    def mip(self) -> int:
        """How many times smaller than life the canvas's picture can be without anyone seeing: a big picture shown
        at half size or less is put together at half, a quarter or an eighth (see Document.composite_small)."""
        doc = self.doc
        z = self.zoom if isinstance(self.zoom, (int, float)) and self.zoom > 0 else 1.0
        if not doc or doc.w * doc.h < MIP_FROM or z > 0.5:
            return 1
        return 2 if z > 0.25 else 4 if z > 0.125 else 8

    # While a brush stroke goes on, the canvas isn't put together from every layer for each step of the pointer (on a
    # big picture with styles that took long enough to freeze Easel): what's under the layer and what's over it are
    # put together once when the stroke starts, and each frame only the patch the new dabs touched is made again,
    # from those two and the layer with the stroke so far. It holds when everything over the layer is drawn
    # normally (no blend modes or adjustment layers above, no styles on the layer itself); otherwise the whole
    # picture is made as before.
    def _stroke_parts(self, layer: dict, f: QRect = None, k: int = 1):
        import huginn_easel_more as more
        doc = self.doc
        if layer["kind"] != "pixel" or more.has_fx(layer) or more.ancestors(doc.layers, layer):
            return None
        if layer.get("lockAlpha") or any(x.get("clip") for x in doc.layers):
            return None                                           # (clipped layers and locked transparency: put together the long way)
        items = more.tree(doc.layers)
        at = next((i for i, it in enumerate(items) if not isinstance(it, tuple) and it["id"] == layer["id"]), -1)
        if at < 0:
            return None
        above = items[at + 1:]
        for it in above:
            head = it[1] if isinstance(it, tuple) else it
            if head.get("kind") == "adjust" or head.get("blend", "normal") != "normal":
                return None
        if f is None:
            return doc._stack(items[:at]), (doc._stack(above) if above else None)
        return doc.stack_view(items[:at], f, k), (doc.stack_view(above, f, k) if above else None)    # (only the canvas's window)

    def _stroke_patch(self, d: dict, r: QRect) -> QImage:
        """The painted layer inside r, with the stroke so far (before its mask)."""
        doc, layer = self.doc, d["layer"]
        mine = layer["image"].copy(r)
        stroke = d["stroke"].copy(r)
        if doc.selection is not None:
            p = QPainter(stroke)
            p.setCompositionMode(ez.CM.CompositionMode_DestinationIn)
            p.drawImage(0, 0, doc.selection.copy(r))
            p.end()
        p = QPainter(mine)
        p.setOpacity(self.opacity)
        if layer.get("lockAlpha"):                                     # (as _merge does it: only on what's there; the eraser paints the back colour)
            if d["erase"]:
                q = QPainter(stroke)
                q.setCompositionMode(ez.CM.CompositionMode_SourceIn)
                q.fillRect(stroke.rect(), QColor(self.bg))
                q.end()
            p.setCompositionMode(ez.CM.CompositionMode_SourceAtop)
        else:
            p.setCompositionMode(ez.CM.CompositionMode_DestinationOut if d["erase"] else ez.CM.CompositionMode_SourceOver)
        p.drawImage(0, 0, stroke)
        p.end()
        return mine

    def _layer_patch(self, d: dict, r: QRect) -> QImage:
        """The layer being worked on, inside r, as the tool in hand has left it so far. The brush knows how
        (_stroke_patch); the retouching tools say how for themselves (d["patch"]). With that, every one of them draws
        only the patch it touched, through whatever blends and adjustments lie over the layer."""
        fn = d.get("patch")
        return fn(r) if fn is not None else self._stroke_patch(d, r)

    def _clipped_patch(self, stroke: QImage, r: QRect) -> QImage:
        out = stroke.copy(r)
        if self.doc.selection is not None:
            p = QPainter(out)
            p.setCompositionMode(ez.CM.CompositionMode_DestinationIn)
            p.drawImage(0, 0, self.doc.selection.copy(r))
            p.end()
        return out

    def _dodge_patch(self, d: dict, r: QRect) -> QImage:
        out, top = d["base"].copy(r), d["effect"].copy(r)
        p = QPainter(top)
        p.setCompositionMode(ez.CM.CompositionMode_DestinationIn)
        p.drawImage(0, 0, self._clipped_patch(d["stroke"], r))
        p.end()
        p = QPainter(out)
        p.setCompositionMode(ez.CM.CompositionMode_SourceAtop)
        p.drawImage(0, 0, top)
        p.end()
        return out

    def _clone_patch(self, d: dict, r: QRect) -> QImage:
        ox, oy = int(round(d["off"][0])), int(round(d["off"][1]))
        src = d["base"].copy(r.translated(ox, oy))                    # what's being copied from, slid under the brush
        p = QPainter(src)
        p.setCompositionMode(ez.CM.CompositionMode_DestinationIn)
        p.drawImage(0, 0, self._clipped_patch(d["stroke"], r))
        p.end()
        out = d["base"].copy(r)
        p = QPainter(out)
        p.setOpacity(self.opacity)
        p.setCompositionMode(ez.CM.CompositionMode_SourceAtop if d["layer"].get("lockAlpha") else ez.CM.CompositionMode_SourceOver)
        p.drawImage(0, 0, src)
        p.end()
        return out

    def _brush_frame(self, d: dict, f: QRect = None, k: int = None) -> QImage:
        """The canvas's picture while a stroke goes on: made once when it starts, then only the patch the new dabs
        touched is made again. `f` and `k`: the window of the picture the canvas shows and how many times smaller
        (render_view); without them, the whole picture (render)."""
        doc = self.doc
        layer = d["layer"]
        if f is None:
            k, f, whole = self.mip(), QRect(0, 0, doc.w, doc.h), True
        else:
            whole = False
        key = (f.x(), f.y(), f.width(), f.height(), k, whole)
        if "parts" not in d or d.get("fkey") != key:
            first = "parts" not in d
            # with blend modes, adjustment layers, clipping or locked transparency in play the two-halves short cut
            # doesn't hold, but a patch of the picture can still be put together on its own (styles on the painted
            # layer, or on a group it's in, are the one thing that can't)
            d["parts"] = self._stroke_parts(layer) if whole else self._stroke_parts(layer, f, k)
            d["patchy"] = d["parts"] is None and layer["kind"] == "pixel" \
                and not any(more.has_fx(doc.layer(g)) for g in more.ancestors(doc.layers, layer))
            d["reach"] = more.fx_reach(layer) if more.has_fx(layer) else 0    # (a styled layer's dabs change the picture this much further out)
            d["mip"], d["fkey"], d["frect"] = k, key, QRect(f)       # (the frame is kept at the size the canvas shows it)
            last = getattr(self, "_last_view", None)
            if first and not whole and (d["parts"] is not None or d["patchy"]) and last is not None and last[0] == self._view_key(f, k):
                d["frame"] = QImage(last[1])                          # (the stroke's start: what the canvas shows already, and
                if d.get("new") is None:                              # the dabs so far drawn into it as a patch, below)
                    return d["frame"]
            else:
                d["frame"] = doc.composite_small(k, self._live) if whole else doc.composite_view(f, k, self._live)
                d["new"] = None
                return d["frame"]
        if d["parts"] is None and not d.get("patchy"):
            return doc.composite_small(k, self._live) if whole else doc.composite_view(f, k, self._live)
        patch = d.get("new")
        d["new"] = None
        if patch is None:
            return d["frame"]
        grow = d.get("reach", 0)
        r = ez.aligned(patch.toAlignedRect().adjusted(-grow, -grow, grow, grow).intersected(f), k, doc.w, doc.h)    # out to the small frame's own pixels
        if r.isEmpty():
            return d["frame"]
        if d["parts"] is None:
            if whole or k == 1:
                piece = doc.composite_patch(r, (layer["id"], None, lambda rr: self._layer_patch(d, rr)))
                if k > 1:
                    piece = ez.shrink(piece, k)
            else:                                                      # small, from the layers' small copies (as the canvas
                piece = doc.stack_view(more.tree(doc.layers), r, k,    # will be when the stroke is done)
                                       (layer["id"], None, None, None, lambda rr, kk: ez.shrink(self._masked_patch(d, rr), kk)))
        else:
            below, above = d["parts"]
            mine = self._masked_patch(d, r)
            if whole:                                                  # (the whole picture: blended full size, then shrunk)
                piece = below.copy(r)
                if layer["visible"]:
                    ez.blend_onto(piece, mine, layer["blend"], layer["opacity"])
                if above is not None:
                    p = QPainter(piece)
                    p.drawImage(0, 0, above.copy(r))
                    p.end()
                if k > 1:
                    piece = ez.shrink(piece, k)
            else:                                                      # (the canvas's window: blended at its own size, as
                rs = QRect((r.x() - f.x()) // k, (r.y() - f.y()) // k, -(-r.width() // k), -(-r.height() // k))    # the layers' small copies are)
                piece = below.copy(rs)
                if layer["visible"]:
                    ez.blend_onto(piece, ez.shrink(mine, k) if k > 1 else mine, layer["blend"], layer["opacity"])
                if above is not None:
                    p = QPainter(piece)
                    p.drawImage(0, 0, above.copy(rs))
                    p.end()
        p = QPainter(d["frame"])
        p.setCompositionMode(ez.CM.CompositionMode_Source)
        p.drawImage((r.x() - f.x()) // k, (r.y() - f.y()) // k, piece)
        p.end()
        return d["frame"]

    def _masked_patch(self, d: dict, r: QRect) -> QImage:
        """The painted layer inside r with the stroke so far, through its mask."""
        layer = d["layer"]
        mine = self._layer_patch(d, r)
        if layer.get("mask") is not None and layer.get("maskOn", True):
            p = QPainter(mine)
            p.setCompositionMode(ez.CM.CompositionMode_DestinationIn)
            p.drawImage(0, 0, layer["mask"].copy(r))
            p.end()
        return mine

    def overlay(self) -> dict:
        """What the canvas draws over the picture, in document pixels."""
        out = {"selection": self._sel_path, "boxes": [], "handles": None, "pen": None, "crop": self._crop, "line": None, "rect": None, "lasso": None,
               "brush": None, "nodes": []}
        if self._quick is not None:                                    # the mask shows as a wash of colour over what's selected
            kept = getattr(self, "_quick_wash", None)
            if kept is None or kept[0] != (self._quick["v"], id(self._quick["image"])):
                wash = QImage(self._quick["image"])
                q = QPainter(wash)
                q.setCompositionMode(ez.CM.CompositionMode_SourceIn)
                q.fillRect(wash.rect(), QColor(self._wash_colour()))
                q.end()
                kept = ((self._quick["v"], id(self._quick["image"])), wash)
                self._quick_wash = kept
            out["quick"], out["selection"] = kept[1], QPainterPath()
        elif self._range is not None:              # a colour range being tried shows the same way
            out["quick"], out["selection"] = self._range, QPainterPath()
        d = self._drag or {}
        if d.get("kind") in ("select", "ellipsesel") and d.get("rect") is not None:
            out["rect"] = (d["kind"], d["rect"])
        if d.get("kind") == "lasso":
            out["lasso"] = d["points"]
        if d.get("kind") == "gradient" and d.get("end"):
            out["line"] = (d["start"], d["end"])
        if d.get("kind") in ("rubber", "subject") and d.get("rect") is not None:
            out["rect"] = ("select", d["rect"])
        shapes = self._picked_shapes()
        for s in shapes:
            out["boxes"].append(ez.shape_bounds(s))
        if len(shapes) == 1 and self.tool == "pointer":
            out["handles"] = ez.shape_bounds(shapes[0])
        if self._pen is not None:
            out["pen"] = self._pen
            shape = self._pen_shape()
            if shape:
                out["nodes"] = shape["subs"][0]["nodes"]
        elif len(shapes) == 1 and shapes[0]["type"] == "path" and self.tool in ("pointer", "pen", "nodes"):
            out["nodes"] = [n for sub in shapes[0].get("subs", []) for n in sub["nodes"]]
        out["guides"] = [dict(g) for g in self.doc.guides] if self.doc else []
        out["guideLive"] = self._guide_live
        if self._hover is not None and self.tool in ("brush", "eraser", "clone", "heal", "dodge", "smudge", "liquify") and self.doc:
            out["brush"] = (self._hover, self.brush["size"])
        out["xform"] = self._xform_handles() if self._xform else None
        out["mirror"] = None
        if self.symmetry and self.doc and self.tool in ("brush", "eraser"):
            ax, ay = self._mirror_axes()
            out["mirror"] = (ax if "x" in self.symmetry else None, ay if "y" in self.symmetry else None)
        out["source"] = None
        if self.tool in ("clone", "heal") and self._clone_src is not None and not (self.tool == "heal" and self.heal_spot):
            if self._clone_off is not None and self._hover is not None:
                out["source"] = QPointF(self._hover.x() + self._clone_off[0], self._hover.y() + self._clone_off[1])
            else:
                out["source"] = self._clone_src
        out["nodesel"] = None
        if self._node_sel:
            nd = self._node_ref()
            if nd is not None:
                out["nodesel"] = QPointF(nd["x"], nd["y"])
        return out

    def _selection_changed(self) -> None:
        # (worked out again only when the selection itself is a new picture: the same one asked for again is kept)
        key = self.doc.selection.cacheKey() if self.doc and self.doc.selection is not None else None
        if key is not None and key == getattr(self, "_sel_path_key", None):
            return
        self._sel_path_key = key
        self._sel_path = self.doc.selection_path() if key is not None else QPainterPath()

    # ------------------------------------------------------------------ settings the bars change
    @Slot(str)
    def setTool(self, tool: str) -> None:
        if tool not in TOOL_NAMES:
            return
        if self._pen is not None and tool != "pen":
            self.finishPen()
        if self._xform is not None and tool != "transform":
            self.applyTransform()
        if tool != "nodes":
            self._node_sel = None
        if tool != "liquify":                                         # (the liquify brush's copy of the layer isn't kept past it)
            self._lq = None
        self.tool = tool
        self.changed.emit()
        self.painted.emit()

    @Slot(str)
    def setPersona(self, persona: str) -> None:
        if persona not in ("pixel", "vector") or persona == self.persona:
            return
        if self._pen is not None:
            self.finishPen()
        if self._xform is not None:
            self.applyTransform()
        self.persona = persona
        self.tool = "brush" if persona == "pixel" else "pointer"
        if self.doc and persona == "vector" and self.doc.layer()["kind"] != "vector":
            target = next((l for l in reversed(self.doc.layers) if l["kind"] == "vector"), None)
            if target:
                self.doc.active = target["id"]
        self.changed.emit()
        self.painted.emit()

    @Slot(str, str)
    def setColour(self, which: str, value: str) -> None:
        c = QColor(value)
        if not c.isValid():
            return
        value = _hex(c)
        if which == "fg":
            self.fg = value
        elif which == "bg":
            self.bg = value
        self._save_prefs()
        self.changed.emit()

    @Slot()
    def swapColours(self) -> None:
        self.fg, self.bg = self.bg, self.fg
        self.changed.emit()

    @Slot()
    def keepSwatch(self) -> None:
        if self.fg not in self._swatches:
            self._swatches = [self.fg] + self._swatches[:23]
            self._save_prefs()
            self.changed.emit()

    @Slot(str)
    def setBrushPreset(self, key: str) -> None:
        if key in ez.BRUSHES:
            self.brush_key, self.brush = key, dict(ez.BRUSHES[key])
            self.changed.emit()
            self.painted.emit()

    @Slot(str, float)
    def setBrush(self, key: str, value: float) -> None:
        value = _f(value, 0.0, 1000.0)
        if value is None:
            return
        if key == "size":
            self.brush["size"] = max(1.0, min(1000.0, value))
        elif key in ("hardness", "flow"):
            self.brush[key] = max(0.0 if key == "hardness" else 0.01, min(1.0, value))
        elif key == "opacity":
            self.opacity = max(0.01, min(1.0, value))
        elif key == "tolerance":
            self.tolerance = max(0.0, min(1.0, value))
        elif key == "smoothing":
            self.smoothing = max(0.0, min(1.0, value))
        self.changed.emit()
        self.painted.emit()

    @Slot(float)
    def setPressure(self, p: float) -> None:
        """How hard the pen presses, 0..1 (from a drawing tablet). A mouse never calls this."""
        if _f(p, 0.0, 1.0) is None:
            return
        self._pressure = max(0.02, min(1.0, float(p)))
        self._pen_now = True                                          # (this stroke is the pen's)
        if not self._stylus:
            self._stylus = True
            self.changed.emit()

    penSeen = Property(bool, lambda self: self._stylus, notify=changed)
    busyText = Property(str, lambda self: self.busy, notify=changed)
    pressureMode = Property(str, lambda self: self.pressure_mode, notify=changed)
    symmetryMode = Property(str, lambda self: self.symmetry, notify=changed)

    def _mirror_axes(self) -> tuple:
        """Where painting is mirrored: the first guide across (or down) the picture, otherwise its middle."""
        gx = next((g["at"] for g in self.doc.guides if g["axis"] == "x"), self.doc.w / 2)
        gy = next((g["at"] for g in self.doc.guides if g["axis"] == "y"), self.doc.h / 2)
        return gx, gy

    @Slot(str, "QVariant")
    def setOption(self, key: str, value) -> None:
        if key == "pressure" and value in ("size", "opacity", "both", "off"):
            self.pressure_mode = value
        elif key == "contiguous":
            self.contiguous = bool(value)
        elif key == "symmetry" and value in ("", "x", "y", "xy"):
            self.symmetry = value
        elif key == "gradientKind" and value in ("linear", "radial"):
            self.gradient_kind = value
        elif key == "gradientClear":
            self.gradient_clear = bool(value)
            if self.gradient_clear and self.gradient_key != "fgbg":
                self.gradient_key = "fgbg"
        elif key == "gradient" and isinstance(value, str) and value in ez.GRADIENTS:
            self.gradient_key, self.gradient_clear = ("fgbg", True) if value == "fgclear" else (value, False)
        elif key == "gradientReverse":
            self.gradient_reverse = bool(value)
        self.changed.emit()

    @Slot(str, "QVariant")
    def setStyle(self, key: str, value) -> None:
        """A shape setting: changes the picked shapes, and is what the next shape gets."""
        if key in ("fill", "stroke", "fill2"):
            value = "" if not value or not isinstance(value, str) or not QColor(value).isValid() else _hex(QColor(value))
        elif key in ("width", "radius", "opacity", "inner", "rot", "gangle"):
            value = _f(value, *{"width": (0, 2000), "radius": (0, 20000), "opacity": (0, 1), "inner": (0.02, 1)}.get(key, (-36000, 36000)))
            if value is None:
                return
        elif key == "gkind":
            if value not in ("linear", "radial"):
                return
        elif key == "points":
            value = _f(value, 3, 200)
            if value is None:
                return
            value = int(value)
        else:
            return
        if key != "rot":
            self.style[key] = value
        shapes = self._picked_shapes()
        if shapes:
            if not getattr(self, "_style_marked", False):      # a slider's drag: one step (not one for every tick)
                self._push_drag("Shape style", ("style", key, tuple(sh.get("id") for sh in shapes)) if key not in ("fill", "stroke", "fill2", "gkind")
                                else ("style-once", time.monotonic()))
            for s in shapes:
                if key in ("radius",) and s["type"] != "rect" or key in ("points", "inner") and s["type"] != "star":
                    continue
                s[key] = value
            self._touch_shapes(shapes)
        self.changed.emit()

    @Slot()
    def markStyle(self) -> None:
        """A slider for the picked shapes is starting to move: what it does undoes as one step."""
        if self._picked_shapes():
            self._push("Shape style")
            self._style_marked = True

    @Slot()
    def unmarkStyle(self) -> None:
        self._style_marked = False

    @Slot(str, "QVariant")
    def setTextStyle(self, key: str, value) -> None:
        if key not in self.text:
            return
        if key == "font":
            if not isinstance(value, str) or not value.strip():
                return
            value = value[:200]
        elif key in ("size", "weight"):
            value = _f(value, *((1, 4000) if key == "size" else (100, 900)))
            if value is None:
                return
            value = int(value) if key == "weight" else value
        elif key == "italic":
            value = bool(value)
        elif key == "align" and value not in ("left", "center", "right"):
            return
        elif key in ("tracking", "leading"):
            value = _f(value, *((-50.0, 300.0) if key == "tracking" else (0.4, 5.0)))
            if value is None:
                return
        self.text[key] = value
        shapes = [s for s in self._picked_shapes() if s["type"] == "text"]
        if shapes:
            self._push_drag("Text style", ("text", key, tuple(sh.get("id") for sh in shapes)) if key in ("size", "weight", "tracking", "leading")
                            else ("text-once", time.monotonic()))
            for s in shapes:
                s[key] = value
            self._touch_shapes(shapes)
        self.changed.emit()

    def _touch_shapes(self, shapes: list) -> None:
        ids = {s.get("id") for s in shapes}
        for l in self.doc.layers:
            if any(s.get("id") in ids for s in l.get("shapes", [])):
                self.doc.touch(l)
        self.painted.emit()

    # ------------------------------------------------------------------ layers
    def _insert(self, layer: dict, above: str = None) -> None:
        ref = self.doc.layer(above or self.doc.active)
        at = self.doc.index(ref["id"]) if ref else -1
        if ref is not None and ref["kind"] == "group" and ref.get("open", True) and above is None:
            layer["group"] = ref["id"]                                # a new layer on an open group goes in at its top
            at -= 1
        elif ref is not None:
            layer["group"] = ref.get("group")
        self.doc.layers.insert(at + 1 if at >= 0 else len(self.doc.layers), layer)
        self.doc.layers = more.normalize(self.doc.layers)
        self.doc.active = layer["id"]
        self.doc.touch()

    def _count(self, kind: str) -> int:
        return sum(1 for l in self.doc.layers if l["kind"] == kind) + 1

    @Slot(str)
    def addLayer(self, kind: str) -> None:
        if not self.doc or kind not in ("pixel", "vector"):
            return
        self._push("New layer")
        self._insert(ez.new_layer(kind, f"{'Layer' if kind == 'pixel' else 'Shapes'} {self._count(kind)}", self.doc.w, self.doc.h))
        self._refresh()
        self._pick(True)

    @Slot(str)
    def addAdjustment(self, kind: str) -> None:
        self._rec("addAdjustment", kind)
        if not self.doc or kind not in ez.ADJUSTMENTS:
            return
        self._push("New adjustment")
        layer = ez.new_layer("adjust", ez.ADJUSTMENTS[kind], self.doc.w, self.doc.h)
        layer["adjust"], layer["params"] = kind, json.loads(json.dumps(ez.ADJUST_DEFAULTS.get(kind, {})))   # (its own copy of the defaults)
        if kind == "gradmap":                                        # from the two colours in hand: the darker for the shadows
            dark, light = sorted((self.fg, self.bg), key=lambda c: sum(ez.hex_rgb(c)))
            layer["params"].update({"from": dark, "to": light} if dark != light else {})
        if self.doc.selection is not None:
            layer["mask"] = QImage(self.doc.selection)
        self._insert(layer)
        self._refresh()

    @Slot(str, float)
    def setAdjust(self, key: str, value: float) -> None:
        self._rec("setAdjust", key, value)
        l = self.doc.layer() if self.doc else None
        if not l or l["kind"] != "adjust":
            return
        value = _f(value, -100.0, 100.0)
        if value is None or not isinstance(key, str) or not key or len(key) > 40:
            return
        if l.get("params", {}).get(key) == value:
            return
        self._push_drag("Adjustment", ("adjust", l["id"], key))     # (Ctrl+Z takes a slider's drag back)
        l.setdefault("params", {})[key] = value
        self.doc.touch(l)
        self._refresh()

    @Slot(str)
    def gradientColours(self, how: str) -> None:
        """A gradient map's two ends: "mine" takes the two colours in hand (darker for the shadows), "swap" turns it round."""
        l = self.doc.layer() if self.doc else None
        if not l or l.get("adjust") != "gradmap":
            return
        self._push("Gradient map")
        pr = l.setdefault("params", {})
        if how == "swap":
            pr["from"], pr["to"] = pr.get("to", "#F5E6C8"), pr.get("from", "#1A1A2E")
        else:
            pr["from"], pr["to"] = sorted((self.fg, self.bg), key=lambda c: sum(ez.hex_rgb(c)))
        self.doc.touch(l)
        self._refresh()

    @Slot()
    def markLayer(self) -> None:
        """A layer slider is about to move (opacity, an adjustment): one undo step for the whole drag."""
        if self.doc:
            self._push("Layer change")
            self._drag_mark = ("marked", time.monotonic())

    def _push_drag(self, name: str, mark) -> None:
        """One undo step for a slider's whole drag: the first change of `mark` pushes one; more of the same within a
        moment and a half are part of it (whether or not the slider said it was starting with markLayer)."""
        self.tweaking()                                              # (frames show only what shows while it moves)
        last = getattr(self, "_drag_mark", None)
        now = time.monotonic()
        if last and last[0] == "marked" and now - last[1] < 1.5 and not str(mark[0]).endswith("-once"):
            self._drag_mark = (mark, now)                           # (marked for this drag already)
            return
        if not last or last[0] != mark or now - last[1] > 1.5:
            self._push(name)
        self._drag_mark = (mark, now)

    def _pick(self, on: bool) -> None:
        if self._layer_picked != on:
            self._layer_picked = on
            self.changed.emit()

    @Slot(str)
    def pickLayer(self, ident: str) -> None:
        """A layer clicked in the Layers panel: the active one, and the last thing picked (so Delete takes it away)."""
        self.selectLayer(ident)
        self._pick(True)

    @Slot()
    def deleteKey(self) -> None:
        """Delete (or Backspace): the layer, when a layer was the last thing picked; a point being edited; else what's
        inside the selection."""
        if not self.doc:
            return
        if self._layer_picked and not self.transforming and self._pen is None:
            self.deleteLayer()
            self._pick(True)                                          # (the next one down is picked now: Delete again takes it too)
        elif self.tool == "nodes" and self.nodePicked:
            self.deleteNode()
        else:
            self.clearSelection()

    @Slot()
    def newFolder(self) -> None:
        """A new, empty folder (a group) just above the active layer, to put layers in."""
        if not self.doc:
            return
        self._push("New folder")
        l = self.doc.layer()
        g = ez.new_layer("group", f"Folder {self._count('group')}")
        g["group"] = l.get("group") if l["kind"] != "group" or not l.get("open", True) else l["id"]
        items = self._subtree(l)
        at = self.doc.index(items[-1]["id"])
        self.doc.layers.insert(at + 1, g)
        self.doc.layers = more.normalize(self.doc.layers)
        self.doc.active = g["id"]
        self.doc.touch()
        self._refresh()
        self._pick(True)

    @Slot(str)
    def selectLayer(self, ident: str) -> None:
        if self.doc and self.doc.index(ident) >= 0:
            if self._pen is not None:
                self.finishPen()
            self.doc.active = ident
            self._mask_edit = ""
            self._picked = []
            self.changed.emit()
            self.painted.emit()

    @Slot(str, str, "QVariant")
    def setLayer(self, ident: str, key: str, value) -> None:
        self._rec("layer", key, value) if key in ("opacity", "blend", "visible") and self.doc and ident == self.doc.layer()["id"] else None
        l = self.doc.layer(ident) if self.doc else None
        if not l or key not in ("name", "visible", "locked", "opacity", "blend", "maskOn", "clip", "lockAlpha"):
            return
        if key in ("name", "visible", "locked", "blend", "maskOn", "clip", "lockAlpha"):
            self._push("Layer change")
        if key == "opacity":
            value = _f(value, 0.0, 1.0)
            if value is None or value == l.get("opacity"):
                return
            self._push_drag("Layer opacity", ("opacity", l["id"]))
        elif key == "blend":
            if not isinstance(value, str) or value not in ez.BLENDS:
                return
        elif key in ("visible", "locked", "maskOn", "clip", "lockAlpha"):
            value = bool(value)
            if key == "clip" and l["kind"] == "group" or key == "lockAlpha" and l["kind"] != "pixel":
                return
        elif key == "name":
            value = str(value).strip()[:80] or l["name"]
        l[key] = value
        self.doc.touch(l)
        self._refresh()

    @Slot(str, int)
    def moveLayer(self, ident: str, delta: int) -> None:
        """delta +1 moves it up (toward the top of the stack), past the next layer or group beside it. At the top
        (or bottom) of a group it steps out of the group; onto an open group it steps in."""
        l = self.doc.layer(ident) if self.doc else None
        if not l or self.doc.index(ident) < 0:
            return
        delta = 1 if delta > 0 else -1 if delta < 0 else 0
        if not delta:
            return
        sibs = self._siblings(l)
        k = next((i for i, x in enumerate(sibs) if x is l), -1)
        if k < 0:
            return
        items = self._subtree(l)
        if 0 <= k + delta < len(sibs):
            nb = sibs[k + delta]
            self._push("Move layer")
            if nb["kind"] == "group" and nb.get("open", True):    # into the open group next to it, at its near end
                inside = self._siblings_of_group(nb["id"])
                if inside:
                    (self._place_below if delta > 0 else self._place_above)(items, inside[0] if delta > 0 else inside[-1], nb["id"])
                else:
                    items[-1]["group"] = nb["id"]
                    self.doc.layers = more.normalize(self.doc.layers)
            else:
                (self._place_above if delta > 0 else self._place_below)(items, nb, l.get("group"))
        elif l.get("group"):                                       # out of the group, beside it
            g = self.doc.layer(l["group"])
            self._push("Move layer")
            (self._place_above if delta > 0 else self._place_below)(items, g, g.get("group"))
        else:
            return
        self.doc.touch()
        self._refresh()

    def _siblings_of_group(self, gid: str) -> list:
        return [x for x in self.doc.layers if x.get("group") == gid]

    @Slot(str, str)
    def dropLayer(self, ident: str, onto: str) -> None:
        """Drag a layer in the list onto another: it takes that one's place (in its group). Dropped on a group,
        it goes in at the top."""
        l, t = (self.doc.layer(ident), self.doc.layer(onto)) if self.doc else (None, None)
        if not l or not t or l is t or self.doc.index(ident) < 0 or self.doc.index(onto) < 0:
            return
        if l["kind"] == "group" and (t["id"] == l["id"] or l["id"] in more.ancestors(self.doc.layers, t)):
            return                                                 # not into itself
        self._push("Move layer")
        items = self._subtree(l)
        if t["kind"] == "group":
            moving = {x["id"] for x in items}                      # (dropped on its own group: it isn't its own neighbour)
            inside = [x for x in self._siblings_of_group(t["id"]) if x["id"] not in moving]
            if inside:
                self._place_above(items, inside[-1], t["id"])
            else:
                items[-1]["group"] = t["id"]
                self.doc.layers = more.normalize(self.doc.layers)
            t["open"] = True
        else:
            (self._place_above if self.doc.index(ident) < self.doc.index(onto) else self._place_below)(items, t, t.get("group"))
        self.doc.touch()
        self._refresh()

    @Slot()
    def clipLayer(self) -> None:
        """Ctrl+Alt+G: clip the active layer to the one below it (it shows only where that one has something), or let it go."""
        l = self.doc.layer() if self.doc else None
        if not l or l["kind"] == "group":
            return
        if not l.get("clip"):
            sibs = self._siblings(l)
            k = next((i for i, x in enumerate(sibs) if x is l), 0)
            if k == 0 or sibs[k - 1]["kind"] == "adjust" and not sibs[k - 1].get("clip"):
                self.said.emit("There's no layer just below this one to clip it to.", True)
                return
        self.setLayer(l["id"], "clip", not l.get("clip"))

    @Slot()
    def lockTransparency(self) -> None:
        """Lock Transparency: paint only where the active layer already has paint (its see-through parts stay see-through)."""
        l = self.doc.layer() if self.doc else None
        if not l or l["kind"] != "pixel":
            if l:
                self.said.emit("Only pixel layers have see-through parts to lock.", True)
            return
        self.setLayer(l["id"], "lockAlpha", not l.get("lockAlpha"))

    @Slot(float, str)
    def strokeSelection(self, width: float, where: str) -> None:
        """Edit › Outline the Selection: a line of the front colour along the selection's edge, `width` pixels wide,
        "inside", "outside" or centred on it."""
        width = _f(width, 1.0, 200.0)
        target = self._target() if self.doc else None
        if target is None or width is None or self.doc.selection is None:
            if self.doc and self.doc.selection is None:
                self.said.emit("Choose a part of the picture first: the line goes round it.", True)
            return
        layer, which = target
        a = self.doc.selection_alpha().astype(np.float32) / 255.0
        # how far each pixel is from the selection's edge: outside it (positive) and inside it
        out_d, in_d = more.distance_outside(a), more.distance_inside(a)
        if where == "inside":
            cover = np.clip(width - in_d + 1.0, 0.0, 1.0) * (in_d > 0)
        elif where == "outside":
            cover = np.clip(width - out_d + 1.0, 0.0, 1.0) * (out_d > 0)
        else:
            half = width / 2
            cover = np.maximum(np.clip(half - in_d + 1.0, 0.0, 1.0) * (in_d > 0), np.clip(half - out_d + 1.0, 0.0, 1.0) * (out_d > 0))
        if not cover.any():
            return
        self._push("Outline selection")
        c = QColor("#FFFFFF" if which == "mask" else self.fg)
        paint = np.zeros((self.doc.h, self.doc.w, 4), np.uint8)
        paint[..., 0], paint[..., 1], paint[..., 2] = c.red(), c.green(), c.blue()
        paint[..., 3] = (cover * 255 + 0.5).astype(np.uint8)
        img = layer[which].copy()
        p = QPainter(img)
        p.setOpacity(self.opacity)
        if which == "image" and layer.get("lockAlpha"):
            p.setCompositionMode(ez.CM.CompositionMode_SourceAtop)
        p.drawImage(0, 0, ez.array_to_image(paint))
        p.end()
        layer[which] = img
        self.doc.touch(layer)
        self._refresh()

    @Slot()
    def duplicateLayer(self) -> None:
        self._rec("duplicateLayer")
        if not self.doc:
            return
        self._push("Duplicate layer")
        src = self.doc.layer()
        items = self._subtree(src)
        ids = {x["id"]: os.urandom(5).hex() for x in items}
        dups = []
        for x in items:
            dup = ez.copy_layer(x)
            dup["id"] = ids[x["id"]]
            dup["group"] = ids.get(x.get("group"), x.get("group"))
            if dup.get("shapes"):
                for sh in dup["shapes"]:
                    sh["id"] = os.urandom(4).hex()
            dups.append(dup)
        dups[-1]["name"] = src["name"] + " copy"
        at = self.doc.index(items[-1]["id"])
        self.doc.layers[at + 1:at + 1] = dups
        self.doc.layers = more.normalize(self.doc.layers)
        self.doc.active = dups[-1]["id"]
        self.doc.touch()
        self._refresh()

    @Slot()
    def deleteLayer(self) -> None:
        if not self.doc or len(self.doc.layers) <= 1:
            self.said.emit("A picture needs at least one layer.", True)
            return
        items = self._subtree(self.doc.layer())
        if len(items) >= len(self.doc.layers):
            self.said.emit("A picture needs at least one layer.", True)
            return
        self._push("Delete layer" if len(items) == 1 else "Delete group")
        first = self.doc.index(items[0]["id"])
        gone = {x["id"] for x in items}
        self.doc.layers = [x for x in self.doc.layers if x["id"] not in gone]
        self.doc.active = self.doc.layers[max(0, min(first, len(self.doc.layers)) - 1)]["id"]
        self._picked = []
        self.doc.touch()
        self._refresh()

    def _rasterized(self, layer: dict) -> QImage:
        img = self.doc.layer_image(layer)
        return QImage(img) if img is not None else ez.new_image(self.doc.w, self.doc.h)

    @Slot()
    def rasterize(self) -> None:
        l = self.doc.layer() if self.doc else None
        if not l or l["kind"] not in ("vector", "smart", "group"):
            return
        if l["kind"] == "group":                                       # a group becomes one picture, as it shows
            self._push("Merge group")
            img = self.doc.group_image(dict(l, mask=None))
            gone = {x["id"] for x in self._subtree(l) if x is not l}
            self.doc.layers = [x for x in self.doc.layers if x["id"] not in gone]
            l.update(kind="pixel", image=QImage(img))
            l.pop("open", None)
            self.doc.touch(l)
            self._refresh()
            return
        if l["kind"] == "smart":
            self._push("Rasterise")
            img = self.doc.layer_image(dict(l, mask=None))
            for key in ("source", "place", "sfilters"):
                l.pop(key, None)
            l.update(kind="pixel", image=QImage(img))
            self.doc.touch(l)
            self._refresh()
            return
        self._push("Rasterise")
        img = self.doc.layer_image(dict(l, mask=None))
        l.update(kind="pixel", image=QImage(img))
        l.pop("shapes", None)
        self._picked = []
        self.doc.touch(l)
        self._refresh()

    @Slot()
    def mergeDown(self) -> None:
        self._rec("mergeDown")
        if not self.doc:
            return
        i = self.doc.index(self.doc.active)
        if i <= 0:
            self.said.emit("There's no layer below to merge into.", True)
            return
        top, below = self.doc.layers[i], self.doc.layers[i - 1]
        if top["kind"] == "group":
            self.rasterize()
            return
        if top["kind"] == "adjust" or below["kind"] == "adjust":
            self.said.emit("Adjustment layers can't be merged; flatten the picture instead.", True)
            return
        if below["kind"] == "group" or below.get("group") != top.get("group"):
            self.said.emit("The layer below is in another group: move it next to the one to merge with.", True)
            return
        self._push("Merge down")
        base = QImage(self.doc.styled_image(below)) if below["visible"] else ez.new_image(self.doc.w, self.doc.h)
        if below.get("opacity", 1) < 1:
            faded = ez.new_image(self.doc.w, self.doc.h)
            p = QPainter(faded)
            p.setOpacity(below["opacity"])
            p.drawImage(0, 0, base)
            p.end()
            base = faded
        if top["visible"]:
            ez.blend_onto(base, self.doc.styled_image(top), top["blend"], top["opacity"])
        below.update(kind="pixel", image=base, mask=None, opacity=1.0, blend=below["blend"] if below["kind"] == "pixel" else "normal")
        for key in ("shapes", "source", "place", "sfilters", "fx"):
            below.pop(key, None)
        self.doc.layers.pop(i)
        self.doc.active = below["id"]
        self._picked = []
        self.doc.touch(below)
        self._refresh()

    @Slot()
    def flatten(self) -> None:
        self._rec("flatten")
        if not self.doc:
            return
        self._push("Flatten")
        flat = ez.new_layer("pixel", "Background", self.doc.w, self.doc.h)
        flat["image"] = self.doc.composite()
        self.doc.layers = [flat]
        self.doc.active = flat["id"]
        self._picked = []
        self.doc.touch()
        self._refresh()

    @Slot(str)
    def addMask(self, how: str) -> None:
        """how: "reveal" (all white), "hide" (all black) or "selection" (white where chosen)."""
        l = self.doc.layer() if self.doc else None
        if not l or l["kind"] == "adjust" and l.get("mask") is not None:
            return
        self._push("Add mask")
        if how == "selection" and self.doc.selection is not None:
            l["mask"] = QImage(self.doc.selection)
        else:
            l["mask"] = ez.alpha_image(np.full((self.doc.h, self.doc.w), 255 if how != "hide" else 0, np.uint8))
        l["maskOn"] = True
        self._mask_edit = l["id"]
        self.doc.touch(l)
        self._refresh()

    @Slot()
    def deleteMask(self) -> None:
        l = self.doc.layer() if self.doc else None
        if l and l.get("mask") is not None:
            self._push("Delete mask")
            l["mask"] = None
            self._mask_edit = ""
            self.doc.touch(l)
            self._refresh()

    @Slot()
    def applyMask(self) -> None:
        l = self.doc.layer() if self.doc else None
        if not l or l.get("mask") is None or l["kind"] != "pixel":
            return
        self._push("Apply mask")
        l["image"] = self.doc.layer_image(l)
        l["mask"] = None
        self._mask_edit = ""
        self.doc.touch(l)
        self._refresh()

    @Slot(bool)
    def editMask(self, on: bool) -> None:
        l = self.doc.layer() if self.doc else None
        self._mask_edit = l["id"] if on and l and l.get("mask") is not None else ""
        if on and self.tool not in ("brush", "eraser", "fill", "gradient"):
            self.tool = "brush"
        self.changed.emit()

    def _refresh(self) -> None:
        self.changed.emit()
        self.painted.emit()

    # ------------------------------------------------------------------ the selection
    def _combine(self, alpha: np.ndarray, mods: int) -> None:
        """Make a new selection, or add to (Shift), take from (Alt) or keep the overlap with (both) the old one."""
        old = ez.alpha_of(self.doc.selection) if self.doc.selection is not None else None
        if old is not None and mods & SHIFT and mods & ALT:
            alpha = np.minimum(old, alpha)
        elif old is not None and mods & SHIFT:
            alpha = np.maximum(old, alpha)
        elif old is not None and mods & ALT:
            alpha = np.clip(old.astype(np.int16) - alpha, 0, 255).astype(np.uint8)
        elif mods & ALT:
            return
        self.doc.selection = ez.alpha_image(alpha) if alpha.any() else None
        self._selection_changed()

    def _shape_alpha(self, draw) -> np.ndarray:
        img = ez.new_image(self.doc.w, self.doc.h)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#FFFFFF"))
        draw(p)
        p.end()
        return ez.alpha_of(img)

    @Slot()
    def selectAll(self) -> None:
        self._rec("selectAll")
        if self.doc:
            self._push("Select all")
            self.doc.selection = ez.alpha_image(np.full((self.doc.h, self.doc.w), 255, np.uint8))
            self._selection_changed()
            self._refresh()

    @Slot()
    def deselect(self) -> None:
        self._rec("deselect")
        if self.doc and self.doc.selection is not None:
            self._push("Deselect")
            self.doc.selection = None
            self._selection_changed()
            self._refresh()

    @Slot()
    def invertSelection(self) -> None:
        self._rec("invertSelection")
        if not self._has_selection():                            # (nothing chosen: inverting it would choose nothing)
            return
        self._push("Invert selection")
        a = 255 - self.doc.selection_alpha()
        self.doc.selection = ez.alpha_image(a) if a.any() else None
        self._selection_changed()
        self._refresh()

    def _has_selection(self) -> bool:
        """Is part of the picture chosen? If not, the window says so (a Select command that did nothing looked broken)."""
        if not self.doc:
            return False
        if self.doc.selection is None:
            self.said.emit("Choose part of the picture first.", True)
            return False
        return True

    @Slot(float)
    def feather(self, radius: float) -> None:
        self._rec("feather", radius)
        radius = _f(radius, 0.0, 250.0)
        if not self._has_selection() or radius is None or radius <= 0:     # (feather 0 changes nothing: no step)
            return
        from PIL import Image, ImageFilter
        self._push("Feather")
        a = Image.fromarray(self.doc.selection_alpha()).filter(ImageFilter.GaussianBlur(max(0.5, radius)))
        self.doc.selection = ez.alpha_image(np.asarray(a))
        self._selection_changed()
        self._refresh()

    @Slot()
    def quickMask(self) -> None:
        """Q: turn the selection into something you paint. The brush adds to it, the eraser takes away (any brush, any
        size, soft or hard), shown as a wash of colour over the picture. Q again and what's painted is the selection."""
        if not self.doc:
            return
        self._settle()
        if self._quick is None:
            if self._xform is not None:
                self.applyTransform()
            img = QImage(self.doc.selection) if self.doc.selection is not None else ez.new_image(self.doc.w, self.doc.h)
            self._quick = {"id": "quickmask", "name": "Quick Mask", "kind": "pixel", "image": img, "locked": False, "visible": True, "opacity": 1.0,
                           "blend": "normal", "mask": None, "maskOn": True, "v": ez.next_v()}
            self._quick_undo = []
            if self.tool not in ("brush", "eraser", "fill", "gradient"):
                self.tool = "brush"
            self.said.emit("Quick Mask: paint over what you want selected (the eraser takes away). Press Q when you're done.", False)
        else:
            a = ez.alpha_of(self._quick["image"])
            self._quick, self._quick_undo = None, []
            self._push("Quick Mask")
            self.doc.selection = ez.alpha_image(a) if a.any() else None
            self._selection_changed()
        self._refresh()

    @Slot(float)
    def smoothSelection(self, px: float) -> None:
        """Round off the selection's corners and close its pinholes (what the magic wand leaves on a photograph)."""
        px = _f(px, 1.0, 100.0)
        if not self._has_selection() or px is None:
            return
        from PIL import Image, ImageFilter
        self._push("Smooth selection")
        a = np.asarray(Image.fromarray(self.doc.selection_alpha()).filter(ImageFilter.GaussianBlur(px)))
        a = np.where(a > 127, 255, 0).astype(np.uint8)
        self.doc.selection = ez.alpha_image(a) if a.any() else None
        self._selection_changed()
        self._refresh()

    @Slot(float)
    def borderSelection(self, px: float) -> None:
        """Select a band along the selection's edge instead of its inside, `px` wide (half each side of the edge)."""
        px = _f(px, 1.0, 400.0)
        if not self._has_selection() or px is None:
            return
        a = self.doc.selection_alpha().astype(np.float32) / 255.0
        band = (more.distance_outside(a) <= px / 2) & (more.distance_inside(a) <= px / 2)
        if not band.any():
            return
        self._push("Border selection")
        self.doc.selection = ez.alpha_image(band.astype(np.uint8) * 255)
        self._selection_changed()
        self._refresh()

    # --- the quick selection brush: drag over a thing and the selection spreads to its edges
    def _press_quick(self, pt: QPointF, mods: int) -> None:
        l = self.doc.layer()
        source = l["image"] if l["kind"] == "pixel" else self.doc.composite()
        self._push("Quick selection")
        old = ez.alpha_of(self.doc.selection).copy() if self.doc.selection is not None else np.zeros((self.doc.h, self.doc.w), np.uint8)
        self._drag = {"kind": "quick", "rgba": ez.image_to_array(source), "sel": old, "take": bool(mods & ALT), "last": None, "shown": 0.0, "changed": False}
        self._quick_dab(self._drag, pt)
        self._quick_show(self._drag, True)

    def _quick_dab(self, d: dict, pt: QPointF) -> None:
        size = max(6.0, self.brush["size"])
        cx, cy = int(round(pt.x())), int(round(pt.y()))
        if d["last"] is not None and math.hypot(cx - d["last"][0], cy - d["last"][1]) < size / 4:
            return
        d["last"] = (cx, cy)
        h, w = d["sel"].shape
        # how far one dab may spread from where the brush is: never more than 600 pixels (a 1000-pixel brush made a
        # 5000-pixel window, and 400 MB of numbers for every dab)
        reach = int(min(size * 2.5, 600))
        x0, y0, x1, y1 = max(0, cx - reach), max(0, cy - reach), min(w, cx + reach + 1), min(h, cy + reach + 1)
        if x1 <= x0 or y1 <= y0:
            return
        sub = d["rgba"][y0:y1, x0:x1]
        yy, xx = np.ogrid[y0:y1, x0:x1]
        far = (xx - cx) ** 2 + (yy - cy) ** 2
        disc = far <= (size / 2) ** 2
        if not disc.any():
            return
        ref = sub[disc].astype(np.float32).mean(axis=0)                # the colour under the brush
        # (compared in 16-bit whole numbers, a channel at a time: no float copy of the whole window)
        near = int(self.tolerance * 255 + 6)
        alike = np.ones(sub.shape[:2], bool)
        for ch in range(sub.shape[2]):
            alike &= np.abs(sub[..., ch].astype(np.int16) - int(round(float(ref[ch])))) <= near
        sx, sy = min(max(cx, x0), x1 - 1) - x0, min(max(cy, y0), y1 - 1) - y0
        region = (ez.flood(alike | disc, sx, sy) | disc) & (far <= reach ** 2)
        d["sel"][y0:y1, x0:x1][region] = 0 if d["take"] else 255
        d["changed"] = True

    def _quick_show(self, d: dict, now: bool = False) -> None:
        import time as _time
        if not d["changed"] or (not now and _time.monotonic() - d["shown"] < 0.1):
            return                                                     # (the outline is drawn again ten times a second at most)
        d["shown"], d["changed"] = _time.monotonic(), False
        self.doc.selection = ez.alpha_image(d["sel"]) if d["sel"].any() else None
        self._selection_changed()

    def _move_quick(self, pt: QPointF, mods: int) -> None:
        d = self._drag
        lx, ly = d["last"] or (pt.x(), pt.y())
        steps = max(1, int(math.hypot(pt.x() - lx, pt.y() - ly) / max(2.0, self.brush["size"] / 3)))
        for k in range(1, min(steps, 40) + 1):                        # (a fast drag still touches everything it passed over)
            self._quick_dab(d, QPointF(lx + (pt.x() - lx) * k / steps, ly + (pt.y() - ly) * k / steps))
        self._quick_show(d)

    def _release_quick(self, pt: QPointF, mods: int) -> None:
        d = self._drag
        self._quick_dab(d, pt)
        d["changed"] = True
        self._quick_show(d, True)

    @Slot(int)
    def growSelection(self, px: int) -> None:
        """Grow (or with a negative number, shrink) the selection by some pixels."""
        if not self._has_selection() or not px:
            return
        px = max(-25, min(25, int(px)))
        from PIL import Image, ImageFilter
        self._push("Grow selection" if px > 0 else "Shrink selection")
        a = Image.fromarray(self.doc.selection_alpha())
        size = abs(px) * 2 + 1
        a = a.filter(ImageFilter.MaxFilter(min(size, 51)) if px > 0 else ImageFilter.MinFilter(min(size, 51)))
        arr = np.asarray(a)
        self.doc.selection = ez.alpha_image(arr) if arr.any() else None
        self._selection_changed()
        self._refresh()

    # ------------------------------------------------------------------ pixel targets
    def _target(self):
        """(layer, image to paint on, is it the mask). None when the active layer can't be painted."""
        if self._quick is not None and self.tool in ("brush", "eraser"):   # Quick Mask: the brush and eraser paint the selection
            return self._quick, "image"
        l = self.doc.layer()
        if l["locked"]:
            self.said.emit(f"“{l['name']}” is locked.", True)
            return None
        if self._mask_edit == l["id"] and l.get("mask") is not None:
            return l, "mask"
        if l["kind"] == "pixel":
            return l, "image"
        if l["kind"] in ("group", "smart"):
            self.said.emit("Pick a layer in the group to paint on." if l["kind"] == "group" else
                           "A smart object keeps its original: rasterise it (Layer menu) to paint on it.", True)
        return None

    def _clip(self, img: QImage) -> QImage:
        """Keep only the part inside the selection."""
        if self.doc.selection is None or self._quick is not None:
            return img
        out = img.copy()
        p = QPainter(out)
        p.setCompositionMode(ez.CM.CompositionMode_DestinationIn)
        p.drawImage(0, 0, self.doc.selection)
        p.end()
        return out

    def _merge(self, base: QImage, stroke: QImage, erase: bool, opacity: float, mask_mode: bool = False, box: QRect = None) -> QImage:
        """`box`: where the stroke has anything (a brush stroke's bounds): only that much is worked, the rest of the
        picture is copied as it is (a stroke on a 48-megapixel layer: a few hundredths of a second, not most of one)."""
        if box is not None and not box.isEmpty() and box != stroke.rect():
            at = box.topLeft()
            stroke = stroke.copy(box)
            if self.doc.selection is not None and self._quick is None:
                p = QPainter(stroke)
                p.setCompositionMode(ez.CM.CompositionMode_DestinationIn)
                p.drawImage(0, 0, self.doc.selection.copy(box))
                p.end()
            return self._merge_at(base, stroke, erase, opacity, mask_mode, at)
        return self._merge_at(base, self._clip(stroke), erase, opacity, mask_mode, QPointF(0, 0))

    def _merge_at(self, base: QImage, stroke: QImage, erase: bool, opacity: float, mask_mode: bool, at) -> QImage:
        """(_merge, the stroke already cut to the selection, drawn with its top left at `at`)"""
        out = base.copy()
        p = QPainter(out)
        p.setOpacity(opacity)
        if mask_mode:                                                # on a mask, light colours show and dark ones hide
            erase = QColor(self.fg).lightness() < 128 if not erase else True
        l = self.doc.layer() if self.doc else None
        if l and l.get("lockAlpha") and not mask_mode and not self._mask_edit and self._quick is None:
            # transparency locked: paint lands only on what's already there, and rubbing out paints the back colour
            src = stroke
            if erase:
                src = src.copy()
                q = QPainter(src)
                q.setCompositionMode(ez.CM.CompositionMode_SourceIn)
                q.fillRect(src.rect(), QColor(self.bg))
                q.end()
            p.setCompositionMode(ez.CM.CompositionMode_SourceAtop)
            p.drawImage(at, src)
            p.end()
            return out
        p.setCompositionMode(ez.CM.CompositionMode_DestinationOut if erase else ez.CM.CompositionMode_SourceOver)
        p.drawImage(at, stroke)
        p.end()
        return out

    def _dab_image(self, erase: bool) -> QImage:
        c = QColor("#FFFFFF") if (erase or self._mask_edit or self._quick is not None) else QColor(self.fg)
        tip = self.brush.get("tip", "round")
        key = (round(self.brush["size"], 1), round(self.brush["hardness"], 2), c.rgba(), tip)
        img = self._dabs.get(key)
        if img is None:
            if len(self._dabs) > 40:
                self._dabs.clear()
            img = ez.dab(self.brush["size"], self.brush["hardness"], c) if tip == "round" else ez.tip_image(tip, self.brush["size"], self.brush["hardness"], c)
            self._dabs[key] = img
        return img

    def _stamp(self, d: dict, x: float, y: float, pressure: float = None) -> None:
        if d.get("kind") == "brush" and self.symmetry and not d.get("mirrored"):
            size = self.brush["size"]
            scatter = self.brush.get("scatter", 0)
            jx = (random.random() - 0.5) * size * scatter * 2 if scatter else 0
            jy = (random.random() - 0.5) * size * scatter * 2 if scatter else 0
            ax, ay = self._mirror_axes()
            px, py = x + jx, y + jy
            spots = [(px, py)]
            if "x" in self.symmetry:
                spots.append((2 * ax - px, py))
            if "y" in self.symmetry:
                spots.append((px, 2 * ay - py))
            if self.symmetry == "xy":
                spots.append((2 * ax - px, 2 * ay - py))
            d["mirrored"] = True                                 # (each dab once, without its own scatter)
            keep = self.brush.get("scatter", 0)
            self.brush["scatter"] = 0
            try:
                for sx, sy in spots:
                    self._stamp(d, sx, sy, pressure)
            finally:
                self.brush["scatter"] = keep
                d["mirrored"] = False
            return
        img, size = d["dab"], self.brush["size"]
        p = d["painter"]
        scatter = self.brush.get("scatter", 0)
        jx = (random.random() - 0.5) * size * scatter * 2 if scatter else 0
        jy = (random.random() - 0.5) * size * scatter * 2 if scatter else 0
        pr = self._pressure if pressure is None else pressure
        mode = self.pressure_mode if self._stylus and getattr(self, "_pen_now", True) else "off"
        b = self.brush
        k = a = 1.0
        if mode != "off" and pr < 0.999:                     # a pen: lighter pressure, a smaller or fainter dab
            k = max(0.08, pr) if mode in ("size", "both") else 1.0
            a = max(0.05, pr) if mode in ("opacity", "both") else 1.0
        turn = None
        if b.get("follow"):                                  # the tip turns to lie along the stroke
            turn = d.get("heading", 0.0)
        elif "angle" in b:                                   # or is held at one angle, like a pen's nib
            turn = float(b["angle"])
        if b.get("turn"):                                    # each dab turned its own way
            turn = (turn or 0.0) + (random.random() - 0.5) * 360.0 * float(b["turn"])
        if b.get("vary"):                                    # each dab a different size
            k *= 1.0 + (random.random() * 2 - 1) * float(b["vary"])
        if b.get("fade"):                                    # and a different strength
            a *= 1.0 - random.random() * float(b["fade"])
        if turn is not None or k != 1.0 or a != 1.0:
            w, h = img.width() * k, img.height() * k
            p.save()
            p.setOpacity(p.opacity() * a)
            if turn is not None:
                p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                p.translate(x + jx, y + jy)
                p.rotate(turn)
                p.drawImage(QRectF(-w / 2, -h / 2, w, h), img)
            else:
                p.drawImage(QRectF(x + jx - w / 2, y + jy - h / 2, w, h), img)
            p.restore()
        else:
            p.drawImage(QPointF(x + jx - img.width() / 2, y + jy - img.height() / 2), img)
        r = (size / 2 + 2) * (1.0 + float(b.get("vary", 0))) * (1.45 if turn is not None else 1.0) + size * scatter + 2
        dab = QRectF(x - r, y - r, r * 2, r * 2)
        d["box"] = d["box"].united(dab) if d.get("box") else dab
        d["new"] = d["new"].united(dab) if d.get("new") else dab        # drawn since the canvas last showed it

    def _stroke_to(self, d: dict, x: float, y: float) -> None:
        lx, ly = d["last"]
        step = max(0.5, self.brush["size"] * self.brush.get("spacing", 0.12))
        dist = math.hypot(x - lx, y - ly) + d.get("carry", 0)
        n = int(dist // step)
        if n <= 0:
            d["carry"] = dist
            return
        dx, dy = (x - lx), (y - ly)
        length = math.hypot(dx, dy) or 1
        if length > 1.5:
            d["heading"] = math.degrees(math.atan2(dy, dx))     # (which way the stroke is going, for tips that follow it)
        start = step - d.get("carry", 0)
        p0, p1 = d.get("p_last", self._pressure), self._pressure
        for i in range(n):
            t = (start + i * step) / length
            self._stamp(d, lx + dx * t, ly + dy * t, p0 + (p1 - p0) * min(1.0, t))       # pressure eases along the line
        d["carry"] = dist - n * step
        d["last"] = (x, y)
        d["p_last"] = p1

    # ------------------------------------------------------------------ the pointer: press, move, release
    def _drop_drag(self) -> None:
        """Let go of a drag without finishing it (its painter is closed first: a picture can't go while it's being painted)."""
        d, self._drag = self._drag, None
        if d and isinstance(d.get("painter"), QPainter) and d["painter"].isActive():
            d["painter"].end()

    def _settle(self) -> None:
        """Something else is about to happen while a drag is still going (a second press with no release between, Undo
        in the middle of a stroke): the drag is finished where the pointer last was, so nothing is left half-painted."""
        if self._drag is None or getattr(self, "_pointing", False):
            return
        x, y = getattr(self, "_last_at", (0.0, 0.0))
        try:
            self.release(x, y, 0)
        except Exception:
            pass
        if self._drag is not None:
            self._drop_drag()

    def _where(self, x: float, y: float) -> tuple:
        """A pointer position made safe to draw to: a number, and no further off the picture than a few screens (a stroke
        to "infinity" would stamp for ever)."""
        far = 4.0 * max(self.doc.w, self.doc.h) + 4000.0 if self.doc else 4000.0
        x = float(x) if isinstance(x, (int, float)) and math.isfinite(x) else 0.0
        y = float(y) if isinstance(y, (int, float)) and math.isfinite(y) else 0.0
        return max(-far, min(far, x)), max(-far, min(far, y))

    @Slot(float, float, int, int)
    def press(self, x: float, y: float, button: int, mods: int) -> None:
        if not self.doc:
            return
        x, y = self._where(x, y)
        if self._drag is not None:
            self._settle()
        self._last_at = (x, y)
        self._pick(False)                                             # the picture is what's being worked on now
        tool = self.tool
        pt = QPointF(x, y)
        if button == 2 and tool in ("brush", "eraser", "fill", "gradient"):     # (Pick This Colour, from the canvas's menu)
            tool = "picker"
        elif mods & ALT and tool in ("brush", "eraser", "fill"):              # Alt-click picks the colour, like a dropper
            tool, mods = "picker", mods & ~ALT
        handler = getattr(self, f"_press_{tool}", None)
        if handler:
            if tool in ("select", "ellipsesel", "rect", "ellipse", "line", "star", "crop", "gradient"):
                pt = self._snap_point(pt)
            self._pointing = True
            try:
                handler(pt, mods)
            finally:
                self._pointing = False
        self.painted.emit()

    SNAPPING = ("select", "ellipsesel", "shape", "crop", "gradient")

    @Slot(float, float, int)
    def move(self, x: float, y: float, mods: int) -> None:
        if not self.doc or not self._drag:
            return
        x, y = self._where(x, y)
        self._last_at = (x, y)
        handler = getattr(self, f"_move_{self._drag['kind']}", None)
        if handler:
            pt = QPointF(x, y)
            if self._drag["kind"] in self.SNAPPING:
                pt = self._snap_point(pt)
            self._pointing = True
            try:
                handler(pt, mods)
            finally:
                self._pointing = False
            self.painted.emit()

    @Slot(float, float, int)
    def release(self, x: float, y: float, mods: int) -> None:
        if not self.doc or not self._drag:
            return
        x, y = self._where(x, y)
        handler = getattr(self, f"_release_{self._drag['kind']}", None)
        d = self._drag
        if handler:
            self._pointing = True
            try:
                handler(QPointF(x, y), mods)
            finally:
                self._pointing = False
        if self._drag is d:
            self._drop_drag()
        if self._xform is None:                                      # a transform keeps showing until it's applied
            self._live = None
        self._refresh()

    @Slot(float, float)
    def hover(self, x: float, y: float) -> None:
        if not self.doc:
            return
        x, y = self._where(x, y) if math.isfinite(x) and math.isfinite(y) and x >= -9999 else (-10000.0, -10000.0)
        self._hover = QPointF(x, y) if x >= -9999 else None
        inside = 0 <= x < self.doc.w and 0 <= y < self.doc.h
        text = f"{int(x)}, {int(y)} px" if inside else ""
        if text != self._cursor:
            self._cursor = text
            self.cursorMoved.emit()
        if self.tool in ("brush", "eraser", "dodge", "smudge", "liquify"):
            self.overlaid.emit()                                     # the outline follows; the picture hasn't changed

    @Slot(float, float)
    def doubleClick(self, x: float, y: float) -> None:
        x, y = self._where(x, y)
        if self._xform is not None:
            self.applyTransform()
            return
        if self.tool == "nodes" and self._node_sel is not None:
            self.toggleSmooth()
            return
        if self._pen is not None:
            self.finishPen()
            return
        if self.tool in ("pointer", "text"):
            hit = self._shape_at(QPointF(x, y))
            if hit and hit[1]["type"] == "text":
                self._picked = [hit[1]["id"]]
                self.editText.emit(hit[1]["text"], hit[1]["x"], hit[1]["y"])
                self._refresh()
        if self.tool == "crop" and self._crop is not None:
            self.applyCrop()

    # --- painting
    def _press_brush(self, pt: QPointF, mods: int, erase: bool = False) -> None:
        target = self._target()
        if target is None:
            l = self.doc.layer()
            if not l["locked"] and l["kind"] not in ("group", "smart"):
                self.said.emit("Brushes paint on pixel layers. Pick one, or add one with + in Layers.", True)
            return
        layer, which = target
        if layer is self._quick:                                      # (the mask keeps its own steps of undo: the picture isn't changing)
            self._quick_undo.append(QImage(layer["image"]))
            keep = max(2, min(30, (512 << 20) // max(1, layer["image"].sizeInBytes())))   # (at most half a gigabyte of steps)
            del self._quick_undo[:-keep]
        else:
            self._push("Eraser" if erase else "Brush")
        stroke = ez.new_image(self.doc.w, self.doc.h)
        painter = QPainter(stroke)
        painter.setOpacity(self.brush["flow"])
        d = {"kind": "brush", "layer": layer, "which": which, "stroke": stroke, "painter": painter, "erase": erase, "dab": self._dab_image(erase),
             "last": (pt.x(), pt.y()), "carry": 0.0}
        if mods & SHIFT and getattr(self, "_last_point", None):      # Shift: a straight line from the last stroke
            d["last"] = self._last_point
            self._stroke_to(d, pt.x(), pt.y())
        else:
            self._stamp(d, pt.x(), pt.y())
        self._drag = d
        mask_mode = which == "mask"
        self._live = (layer["id"], (lambda img, d=d: self._merge(img, d["stroke"], d["erase"], self.opacity, mask_mode))) if not mask_mode else None
        if mask_mode or layer is self._quick:
            self._live = (layer["id"], lambda img, d=d: img)
        if layer is self._quick:
            self._live = None

    def _press_eraser(self, pt: QPointF, mods: int) -> None:
        self._press_brush(pt, mods, erase=True)

    def _move_brush(self, pt: QPointF, mods: int) -> None:
        d = self._drag
        if self.smoothing > 0.01:                                      # the brush follows a point that trails the pointer
            sx, sy = d.get("steady", d["last"])
            k = 1.0 - 0.93 * self.smoothing
            sx, sy = sx + (pt.x() - sx) * k, sy + (pt.y() - sy) * k
            d["steady"] = (sx, sy)
            self._stroke_to(d, sx, sy)
        else:
            self._stroke_to(d, pt.x(), pt.y())
        if d["which"] == "mask":                                       # show the mask as it is being painted
            d["layer"]["mask"] = self._merge(d.setdefault("mask0", d["layer"]["mask"]), d["stroke"], d["erase"], self.opacity, True)
            self.doc.touch(d["layer"])
        elif d["layer"] is self._quick:                                # and the Quick Mask
            d["layer"]["image"] = self._merge(d.setdefault("base0", d["layer"]["image"]), d["stroke"], d["erase"], self.opacity)
            d["layer"]["v"] = ez.next_v()

    def _release_brush(self, pt: QPointF, mods: int) -> None:
        d = self._drag
        self._stroke_to(d, pt.x(), pt.y())
        d["painter"].end()
        layer = d["layer"]
        box = d["box"].toAlignedRect().adjusted(-2, -2, 2, 2).intersected(QRect(0, 0, self.doc.w, self.doc.h)) if d.get("box") else None
        keep = d["which"] != "mask" and d.get("fkey") is not None and not d["fkey"][5] and (d.get("parts") is not None or d.get("patchy"))
        if keep:                                                      # the stroke's frame brought up to its last dabs: it's the
            self._brush_frame(d, d["frect"], d["mip"])                # finished picture, so the canvas needn't make it again
        if d["which"] == "mask":
            layer["mask"] = self._merge(d.get("mask0", layer["mask"]), d["stroke"], d["erase"], self.opacity, True, box)
        else:
            layer["image"] = self._merge(d.get("base0", layer["image"]), d["stroke"], d["erase"], self.opacity, box=box)
        self._last_point = (pt.x(), pt.y())
        was = layer.get("v", 0)
        self.doc.touch(layer)
        if d["which"] != "mask" and box is not None:                  # its small copies brought up to date where it was painted
            self.doc.mips_follow(layer, was, box)
        if keep:
            self._last_view = (self._view_key(d["frect"], d["mip"]), d["frame"])

    # --- fill and gradient
    def _press_fill(self, pt: QPointF, mods: int) -> None:
        x, y = int(pt.x()), int(pt.y())
        if not (0 <= x < self.doc.w and 0 <= y < self.doc.h):
            return
        l = self.doc.layer()
        if l["kind"] == "vector" and not l["locked"]:                 # on shapes, the bucket paints the shape it lands on
            hit = self._shape_at(pt, l)
            if hit:
                self._push("Fill shape")
                key = "stroke" if mods & ALT else "fill"
                hit[1][key] = self.fg
                self.doc.touch(l)
                self._refresh()
            return
        target = self._target()
        if target is None:
            return
        layer, which = target
        base = layer[which]
        rgba = ez.image_to_array(base)
        ok = ez.similar(rgba, x, y, self.tolerance)
        region = ez.flood(ok, x, y) if self.contiguous else ok
        if self.doc.selection is not None:
            # the selection's soft edge too (its fringe was never filled; _merge fades the fill by the selection)
            region &= self.doc.selection_alpha() > 0
        if not region.any():                                  # (nothing to fill: no empty undo step)
            return
        self._push("Fill")
        paint = ez.new_image(self.doc.w, self.doc.h, "#FFFFFF" if which == "mask" else self.fg)
        p = QPainter(paint)
        p.setCompositionMode(ez.CM.CompositionMode_DestinationIn)
        p.drawImage(0, 0, ez.alpha_image(region.astype(np.uint8) * 255))
        p.end()
        layer[which] = self._merge(base, paint, which == "mask" and QColor(self.fg).lightness() < 128, self.opacity, False)
        self.doc.touch(layer)
        self._refresh()

    def _gradient_image(self, a: QPointF, b: QPointF, quick: bool = False) -> QImage:
        """The gradient over the whole picture. `quick` is for while it's being dragged out: Qt's own, in a hundredth of
        a second on a big picture; what's kept when the button is let go is worked finely, with no steps in it."""
        c0, c1 = QColor(self.fg), QColor(self.bg)
        if self.gradient_clear:
            c1 = QColor(self.fg)
            c1.setAlpha(0)
        stops = ez.GRADIENTS.get(self.gradient_key, ("", None))[1]
        stops = [(0.0, c0), (1.0, c1)] if stops is None or self._quick is not None or self._mask_edit else stops
        if self.gradient_reverse:
            stops = ez.gradient_turned(stops)
        if quick and self.doc.w * self.doc.h > 1_500_000:
            g = QRadialGradient(a, max(1.0, math.hypot(b.x() - a.x(), b.y() - a.y()))) if self.gradient_kind == "radial" else QLinearGradient(a, b)
            for at, c in ez.gradient_plain(stops):
                g.setColorAt(at, c)
            img = ez.new_image(self.doc.w, self.doc.h)
            p = QPainter(img)
            p.fillRect(0, 0, self.doc.w, self.doc.h, QBrush(g))
            p.end()
            return img
        if self.gradient_kind == "radial":
            b = QPointF(a.x() + max(1.0, math.hypot(b.x() - a.x(), b.y() - a.y())), a.y())
        return ez.gradient_image(self.doc.w, self.doc.h, self.gradient_kind, a, b, stops)

    def _press_gradient(self, pt: QPointF, mods: int) -> None:
        target = self._target()
        if target is None:
            return
        self._push("Gradient")
        self._drag = {"kind": "gradient", "start": pt, "end": None, "layer": target[0], "which": target[1]}

    def _move_gradient(self, pt: QPointF, mods: int) -> None:
        d = self._drag
        if mods & SHIFT:                                              # Shift: straight across, down or at 45°
            dx, dy = pt.x() - d["start"].x(), pt.y() - d["start"].y()
            ang = round(math.atan2(dy, dx) / (math.pi / 4)) * (math.pi / 4)
            r = math.hypot(dx, dy)
            pt = QPointF(d["start"].x() + r * math.cos(ang), d["start"].y() + r * math.sin(ang))
        d["end"] = pt
        grad = self._gradient_image(d["start"], pt, True)
        self._live = (d["layer"]["id"], lambda img, g=grad: self._merge(img, g, False, self.opacity))

    def _release_gradient(self, pt: QPointF, mods: int) -> None:
        d = self._drag
        if d.get("end") is None or math.hypot(d["end"].x() - d["start"].x(), d["end"].y() - d["start"].y()) < 2:
            self._unpush()
            return
        layer = d["layer"]
        grad = self._gradient_image(d["start"], d["end"])
        layer[d["which"]] = self._merge(layer[d["which"]], grad, False, self.opacity)
        self.doc.touch(layer)

    def _press_picker(self, pt: QPointF, mods: int) -> None:
        x, y = int(pt.x()), int(pt.y())
        if not (0 <= x < self.doc.w and 0 <= y < self.doc.h):
            return
        c = QColor(self.doc.composite().pixelColor(x, y))
        if c.alpha() == 0:
            return
        c.setAlpha(255)
        self.setColour("bg" if mods & ALT else "fg", c.name())
        picked = self._picked_shapes()
        if picked and self.persona == "vector":
            self.setStyle("fill", c.name())

    # --- choosing an area
    def _press_select(self, pt: QPointF, mods: int) -> None:
        self._drag = {"kind": self.tool if self.tool in ("select", "ellipsesel") else "select", "start": pt, "rect": None, "mods": mods}

    _press_ellipsesel = _press_select

    def _move_select(self, pt: QPointF, mods: int) -> None:
        d = self._drag
        s = d["start"]
        w, h = pt.x() - s.x(), pt.y() - s.y()
        if mods & SHIFT and not d["mods"] & SHIFT:                   # Shift while dragging: a square or circle
            m = max(abs(w), abs(h))
            w, h = math.copysign(m, w or 1), math.copysign(m, h or 1)
        d["rect"] = QRectF(s.x(), s.y(), w, h).normalized()

    _move_ellipsesel = _move_select

    def _release_select(self, pt: QPointF, mods: int) -> None:
        d = self._drag
        rect = d.get("rect")
        if rect is None or rect.width() < 2 or rect.height() < 2:
            if not d["mods"] & (SHIFT | ALT):
                self.deselect()
            return
        self._push("Select")
        ellipse = d["kind"] == "ellipsesel"
        alpha = self._shape_alpha(lambda p: p.drawEllipse(rect) if ellipse else p.fillRect(rect, QColor("#FFFFFF")))
        self._combine(alpha, d["mods"])

    _release_ellipsesel = _release_select

    def _press_lasso(self, pt: QPointF, mods: int) -> None:
        self._drag = {"kind": "lasso", "points": [pt], "mods": mods}

    def _move_lasso(self, pt: QPointF, mods: int) -> None:
        pts = self._drag["points"]
        if math.hypot(pt.x() - pts[-1].x(), pt.y() - pts[-1].y()) >= 1.5:
            pts.append(pt)

    def _release_lasso(self, pt: QPointF, mods: int) -> None:
        pts = self._drag["points"]
        if len(pts) < 3:
            return
        self._push("Lasso")
        poly = QPolygonF(pts)
        self._combine(self._shape_alpha(lambda p: p.drawPolygon(poly)), self._drag["mods"])

    def _press_wand(self, pt: QPointF, mods: int) -> None:
        x, y = int(pt.x()), int(pt.y())
        if not (0 <= x < self.doc.w and 0 <= y < self.doc.h):
            return
        l = self.doc.layer()
        source = l["image"] if l["kind"] == "pixel" else self.doc.composite()
        rgba = ez.image_to_array(source)
        ok = ez.similar(rgba, x, y, self.tolerance)
        region = ez.flood(ok, x, y) if self.contiguous else ok
        self._push("Magic wand")
        self._combine(region.astype(np.uint8) * 255, mods)
        self._refresh()

    # --- Select Subject: click a character or drag a box round it; worked out off the window's thread
    _subjected = Signal(object)

    def _press_subject(self, pt: QPointF, mods: int) -> None:
        self._drag = {"kind": "subject", "start": pt, "rect": None, "mods": mods}

    def _move_subject(self, pt: QPointF, mods: int) -> None:
        s = self._drag["start"]
        if math.hypot(pt.x() - s.x(), pt.y() - s.y()) * max(0.05, self.zoom) >= 8:     # (8 pixels on the screen: a drag, not a click)
            self._drag["rect"] = QRectF(s, pt).normalized()

    def _release_subject(self, pt: QPointF, mods: int) -> None:
        d = self._drag
        r = d.get("rect")
        box = (r.left(), r.top(), r.right(), r.bottom()) if r is not None and r.width() >= 4 and r.height() >= 4 else None
        x, y = d["start"].x(), d["start"].y()
        if box is None and not (0 <= x < self.doc.w and 0 <= y < self.doc.h):
            return
        if ez.cv2 is None:
            self.said.emit("Select Subject needs OpenCV (python3-opencv).", True)
            return
        if self.busy:
            self.said.emit("Still working on the last one.", True)
            return
        l = self.doc.layer()
        rgba = ez.image_to_array(l["image"] if l["kind"] == "pixel" else self.doc.composite())
        self.busy = "Finding the subject…"
        self.changed.emit()
        doc, sid, mods = self.doc, self._sid, d["mods"]

        def work():
            try:
                out = ez.select_subject(rgba, x, y, box)
            except Exception as err:                         # noqa: BLE001  (whatever goes wrong is said, not raised on a thread)
                out = err
            self._subjected.emit((out, doc, sid, mods, box is not None))
        threading.Thread(target=work, daemon=True).start()

    def _took_subject(self, result) -> None:
        out, doc, sid, mods, boxed = result
        self.busy = ""
        if isinstance(out, Exception):
            self.said.emit(f"Couldn't find the subject: {out}", True)
        elif doc is not self.doc or sid != self._sid:              # painted on, undone or another picture since
            self.said.emit("The picture changed while the subject was being found, so it was left out. Try it again.", True)
        elif out is None or not out.any():
            self.said.emit("Couldn't find a subject in that box." if boxed else "Couldn't find a subject there. Try a box round it, or Quick Selection.", True)
        else:
            self._push("Select subject")
            self._combine(out, mods)
            self._refresh()
        self.changed.emit()
        self.painted.emit()

    @Slot()
    def selectSubject(self) -> None:
        """Select › Select Subject: the tool, and how to use it."""
        if self.persona != "pixel":
            self.setPersona("pixel")
        self.setTool("subject")
        self.said.emit("Select Subject: click a character or drag round it. Shift adds, Alt takes away.", False)

    # --- moving a layer (or what's selected on it)
    def _press_move(self, pt: QPointF, mods: int) -> None:
        l = self.doc.layer()
        if l["locked"] or l["kind"] == "adjust":
            return
        k = self.guide_at(pt.x(), pt.y(), 5 / max(0.05, self.zoom)) if self.doc.guides else -1
        if k >= 0:                                                    # the Move tool drags guides too
            self._drag = {"kind": "guide", "k": k, "axis": self.doc.guides[k]["axis"]}
            return
        self._push("Move")
        d = {"kind": "move", "start": pt, "dx": 0.0, "dy": 0.0, "layer": l, "box": self._content_box(l) if self.snap else None}
        if l["kind"] in ("group", "smart"):
            d["members"] = [x for x in self._subtree(l) if x["kind"] in ("pixel", "vector", "smart")]
            d["orig"] = {x["id"]: (QImage(x["image"]) if x["kind"] == "pixel" else json.loads(json.dumps(x.get("shapes") or x.get("place"))))
                         for x in d["members"]}
            self._drag = d
            return
        if l["kind"] == "pixel" and self.doc.selection is not None:   # lift what's selected off the layer
            sel = self.doc.selection
            floating = self._clip(l["image"])
            rest = l["image"].copy()
            p = QPainter(rest)
            p.setCompositionMode(ez.CM.CompositionMode_DestinationOut)
            p.drawImage(0, 0, sel)
            p.end()
            d.update(floating=floating, rest=rest, sel=QImage(sel))
        self._drag = d

    def _move_move(self, pt: QPointF, mods: int) -> None:
        d = self._drag
        d["dx"], d["dy"] = pt.x() - d["start"].x(), pt.y() - d["start"].y()
        if mods & SHIFT:
            if abs(d["dx"]) > abs(d["dy"]):
                d["dy"] = 0
            else:
                d["dx"] = 0
        elif d.get("box") is not None and "floating" not in d:
            d["dx"], d["dy"] = self._snap_box(d["box"], d["dx"], d["dy"])
        l = d["layer"]
        if "members" in d:                                            # a group (everything in it) or a smart object
            for x in d["members"]:
                o = d["orig"][x["id"]]
                if x["kind"] == "pixel":
                    out = ez.new_image(self.doc.w, self.doc.h)
                    p = QPainter(out)
                    p.drawImage(QPointF(round(d["dx"]), round(d["dy"])), o)
                    p.end()
                    x["image"] = out
                elif x["kind"] == "smart":
                    x["place"] = more.place_moved(o, lambda a, b: (a + d["dx"], b + d["dy"]))
                else:
                    x["shapes"] = json.loads(json.dumps(o))
                    for sh in x["shapes"]:
                        ez.move_shape(sh, d["dx"], d["dy"])
                self.doc.touch(x)
            return
        if l["kind"] == "pixel":
            self._live = (l["id"], lambda img, d=d: self._shifted(d), lambda r, d=d: self._shifted_window(d, r), lambda k, d=d: self._shifted_small(d, k),
                          None, lambda r, k, d=d: self._shifted_styled(d, r, k))
        else:
            if "shapes0" not in d:
                d["shapes0"] = json.loads(json.dumps(l["shapes"]))
            l["shapes"] = json.loads(json.dumps(d["shapes0"]))
            for s in l["shapes"]:
                ez.move_shape(s, d["dx"], d["dy"])
            self.doc.touch(l)

    def _move_guide(self, pt: QPointF, mods: int) -> None:
        d = self._drag
        d["at"] = pt.x() if d["axis"] == "x" else pt.y()
        self.set_guide_live((d["axis"], d["at"], d["k"]))

    def _release_guide(self, pt: QPointF, mods: int) -> None:
        d = self._drag
        at = pt.x() if d["axis"] == "x" else pt.y()
        size = self.doc.w if d["axis"] == "x" else self.doc.h
        if at < -4 or at > size + 4:                                  # dragged off the picture: gone
            self.removeGuide(d["k"])
        elif "at" in d:
            self.moveGuide(d["k"], at)
        self._guide_live = None

    def _shifted(self, d: dict) -> QImage:
        l = d["layer"]
        out = d["rest"].copy() if "rest" in d else ez.new_image(self.doc.w, self.doc.h)
        p = QPainter(out)
        p.drawImage(QPointF(round(d["dx"]), round(d["dy"])), d.get("floating", l["image"]))   # (whole pixels, as Move always lands)
        p.end()
        return out

    def _small_of(self, d: dict, name: str, img: QImage, k: int) -> QImage:
        """A 1/k-size copy of a picture a drag keeps using (made once for the drag)."""
        kept = d.setdefault("small", {})
        if (name, k) not in kept:
            w, h = max(1, -(-img.width() // k)), max(1, -(-img.height() // k))
            kept[(name, k)] = img.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation).convertToFormat(ez.FMT)
        return kept[(name, k)]

    def _shifted_window(self, d: dict, r: QRect) -> QImage:
        """_shifted, only the window r of it (what the canvas shows at full size)."""
        out = d["rest"].copy(r) if "rest" in d else ez.new_image(r.width(), r.height())
        p = QPainter(out)
        p.drawImage(QPointF(round(d["dx"]) - r.x(), round(d["dy"]) - r.y()), d.get("floating", d["layer"]["image"]))
        p.end()
        return out

    def _shifted_styled(self, d: dict, r: QRect, k: int):
        """A styled layer being moved, the window r of it as it shows (styles and all), or None when it has to be
        worked out afresh. Styles move with what they're on: when the whole layer moves, has no mask, and what it holds
        and as far as its styles reach stays inside the picture, it's the picture styled once (only the part it holds)
        and slid across, the same as styling the moved layer each step (only at full size: the small copies are slid
        by fractions of a pixel)."""
        l = d["layer"]
        if k != 1 or "rest" in d or "floating" in d or (l.get("mask") is not None and l.get("maskOn", True)):
            return None
        reach = more.fx_reach(l)
        if "moved_box" not in d:
            d["moved_box"] = _alpha_box(l["image"])
        if d["moved_box"].isEmpty():
            return ez.new_image(r.width(), r.height())
        whole = QRect(0, 0, self.doc.w, self.doc.h)
        around = d["moved_box"].adjusted(-reach, -reach, reach, reach)
        dx, dy = round(d["dx"]), round(d["dy"])
        if not whole.contains(around) or not whole.contains(around.translated(dx, dy)):
            return None
        if d.get("styled") is None:
            d["styled"] = more.render_fx(l["image"].copy(around), l)
        out = ez.new_image(r.width(), r.height())
        p = QPainter(out)
        p.drawImage(QPointF(around.x() + dx - r.x(), around.y() + dy - r.y()), d["styled"])
        p.end()
        return out

    def _shifted_small(self, d: dict, k: int) -> QImage:
        """_shifted at 1/k size, for the canvas when it shows the picture smaller than life: the layer's small copy is
        slid across, instead of the whole layer being moved and then shrunk for every step of the pointer."""
        l = d["layer"]
        sw, sh = self.doc.small_size(k)
        out = self._small_of(d, "rest", d["rest"], k).copy() if "rest" in d else ez.new_image(sw, sh)
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(QPointF(d["dx"] / k, d["dy"] / k), self._small_of(d, "floating", d.get("floating", l["image"]), k))
        p.end()
        return out

    def _release_move(self, pt: QPointF, mods: int) -> None:
        d = self._drag
        if abs(d["dx"]) < 0.5 and abs(d["dy"]) < 0.5:
            # (the group's layers and shapes were moved as it was dragged: they go back as they were, or the undo
            # step taken away would leave a change nothing could undo)
            for x in d.get("members") or []:
                o = d["orig"][x["id"]]
                if x["kind"] == "pixel":
                    x["image"] = o
                elif x["kind"] == "smart":
                    x["place"] = o
                else:
                    x["shapes"] = json.loads(json.dumps(o))
                self.doc.touch(x)
            if "shapes0" in d:
                d["layer"]["shapes"] = json.loads(json.dumps(d["shapes0"]))
                self.doc.touch(d["layer"])
            self._live = None
            self._unpush()
            self._refresh()
            return
        if "members" in d:
            for x in d["members"]:
                self.doc.touch(x)
            self.doc.touch(d["layer"])
            return
        l = d["layer"]
        if l["kind"] == "pixel":
            l["image"] = self._shifted(d)
            if "sel" in d:                                             # the selection travels with what it held
                moved = ez.new_image(self.doc.w, self.doc.h)
                p = QPainter(moved)
                p.drawImage(QPointF(d["dx"], d["dy"]), d["sel"])
                p.end()
                self.doc.selection = moved
                self._selection_changed()
        self.doc.touch(l)

    # --- cropping the canvas
    def _press_crop(self, pt: QPointF, mods: int) -> None:
        self._drag = {"kind": "crop", "start": pt}
        self._crop = QRectF(pt, pt)

    def _move_crop(self, pt: QPointF, mods: int) -> None:
        s = self._drag["start"]
        r = QRectF(s, pt).normalized()
        self._crop = r.intersected(QRectF(0, 0, self.doc.w, self.doc.h))

    def _release_crop(self, pt: QPointF, mods: int) -> None:
        if self._crop is None or self._crop.width() < 4 or self._crop.height() < 4:
            self._crop = None
        self.changed.emit()

    @Slot()
    def applyCrop(self) -> None:
        rect = self._crop
        if rect is None:
            if self.doc and self.doc.selection is not None:
                b = self.doc.selection_box()
                rect = QRectF(b)
            else:
                return
        self._crop = None
        self._resize_canvas(QRect(int(round(rect.x())), int(round(rect.y())), max(1, int(round(rect.width()))), max(1, int(round(rect.height())))), "Crop")

    @Slot()
    def cancelCrop(self) -> None:
        self._crop = None
        self._refresh()

    def _resize_canvas(self, rect: QRect, name: str) -> None:
        """Make the canvas this rectangle of the old one (it may reach outside it, to add room)."""
        self._push(name)
        w, h = rect.width(), rect.height()
        for l in self.doc.layers:
            for key in ("image", "mask"):
                img = l.get(key)
                if img is None:
                    continue
                out = ez.new_image(w, h, "#FFFFFF" if key == "mask" else None)
                p = QPainter(out)
                p.setCompositionMode(ez.CM.CompositionMode_Source)
                p.drawImage(-rect.x(), -rect.y(), img)
                p.end()
                l[key] = out
            for s in l.get("shapes", []):
                ez.move_shape(s, -rect.x(), -rect.y())
            if l.get("place"):
                l["place"] = more.place_moved(l["place"], lambda a, b: (a - rect.x(), b - rect.y()))
            l["v"] = ez.next_v()
        for g in self.doc.guides:
            g["at"] -= rect.x() if g["axis"] == "x" else rect.y()
        self.doc.w, self.doc.h = w, h
        self.doc.selection = None
        self._selection_changed()
        self.doc.touch()
        self._refresh()

    @Slot(int, int, str)
    def canvasSize(self, w: int, h: int, anchor: str) -> None:
        """anchor: one of tl t tr l c r bl b br: where the old picture sits on the new canvas."""
        self._rec("canvas", int(w), int(h), anchor)
        if not self.doc or w < 1 or h < 1:
            return
        w, h = min(int(w), ez.SIDE_LIMIT), min(int(h), ez.SIDE_LIMIT)
        anchor = anchor if anchor in ("tl", "t", "tr", "l", "c", "r", "bl", "b", "br") else "c"
        ax = {"l": 0, "c": 0.5, "r": 1}[anchor[-1] if anchor[-1] in "lr" else "c"] if anchor != "c" else 0.5
        ay = {"t": 0, "b": 1}.get(anchor[0], 0.5) if anchor not in ("l", "r", "c") else 0.5
        x, y = int(round((self.doc.w - w) * ax)), int(round((self.doc.h - h) * ay))
        self._resize_canvas(QRect(x, y, int(w), int(h)), "Canvas size")

    @Slot(int, int)
    def imageSize(self, w: int, h: int) -> None:
        """Scale everything: pixels are resampled, shapes simply grow."""
        self._rec("resize", int(w), int(h), bool(self.doc) and abs(int(w) / max(1, int(h)) - self.doc.w / self.doc.h) < 0.01)
        if not self.doc or w < 1 or h < 1:
            return
        w, h = min(int(w), ez.SIDE_LIMIT), min(int(h), ez.SIDE_LIMIT)
        if (w, h) == (self.doc.w, self.doc.h):
            return
        self._push("Image size")
        sx, sy = w / self.doc.w, h / self.doc.h
        for l in self.doc.layers:
            for key in ("image", "mask"):
                if l.get(key) is not None:
                    l[key] = l[key].scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
            for s in l.get("shapes", []):
                ez.scale_shape(s, QRectF(0, 0, self.doc.w, self.doc.h), QRectF(0, 0, w, h))
                if s.get("width"):
                    s["width"] = s["width"] * (sx + sy) / 2
            if l.get("place"):
                pl = l["place"]
                pl.update(cx=pl["cx"] * sx, cy=pl["cy"] * sy, sx=pl["sx"] * sx, sy=pl["sy"] * sy)
                if pl.get("quad"):
                    pl["quad"] = [[a * sx, b * sy] for a, b in pl["quad"]]
            l["v"] = ez.next_v()
        for g in self.doc.guides:
            g["at"] *= sx if g["axis"] == "x" else sy
        self.doc.w, self.doc.h = int(w), int(h)
        self.doc.selection = None
        self._selection_changed()
        self.doc.touch()
        self._refresh()

    @Slot(str)
    def transformCanvas(self, how: str) -> None:
        """how: "cw", "ccw", "180", "fliph", "flipv"."""
        self._rec("turn", how)
        if not self.doc or how not in ("cw", "ccw", "180", "fliph", "flipv"):
            return
        self._push({"cw": "Rotate right", "ccw": "Rotate left", "180": "Rotate 180°", "fliph": "Flip across", "flipv": "Flip upside down"}[how])
        w, h = self.doc.w, self.doc.h
        t = {"cw": QTransform(0, 1, -1, 0, h, 0), "ccw": QTransform(0, -1, 1, 0, 0, w), "180": QTransform(-1, 0, 0, -1, w, h),
             "fliph": QTransform(-1, 0, 0, 1, w, 0), "flipv": QTransform(1, 0, 0, -1, 0, h)}[how]
        nw, nh = (h, w) if how in ("cw", "ccw") else (w, h)
        for l in self.doc.layers:
            for key in ("image", "mask"):
                if l.get(key) is not None:
                    out = ez.new_image(nw, nh)
                    p = QPainter(out)
                    p.setTransform(t)
                    p.drawImage(0, 0, l[key])
                    p.end()
                    l[key] = out
            new = []
            for s in l.get("shapes", []):
                path = ez.shape_path(s)
                mapped = t.map(path)
                keep = {k: s[k] for k in ("id", "fill", "stroke", "width", "opacity", "fill2", "gkind", "gangle", "hidden", "dash", "name") if k in s}   # (its gradient, dash and hidden state go with it)
                if s["type"] == "text" and how in ("cw", "ccw", "180"):
                    c = t.map(path.boundingRect().center())
                    s2 = dict(s)
                    s2["rot"] = (s.get("rot", 0) + {"cw": 90, "ccw": -90, "180": 180}[how]) % 360
                    box = ez.raw_path(dict(s, rot=0)).boundingRect()
                    ez.move_shape(s2, c.x() - box.center().x(), c.y() - box.center().y())
                    new.append(s2)
                else:
                    new.append({**keep, "type": "path", "subs": ez.path_to_subs(mapped) if s["type"] != "line" else
                                [{"nodes": [{"x": t.map(QPointF(s["x1"], s["y1"])).x(), "y": t.map(QPointF(s["x1"], s["y1"])).y()},
                                            {"x": t.map(QPointF(s["x2"], s["y2"])).x(), "y": t.map(QPointF(s["x2"], s["y2"])).y()}], "closed": False}]})
            if "shapes" in l:
                l["shapes"] = new
            if l.get("place"):
                pl = l["place"]
                c = t.map(QPointF(pl["cx"], pl["cy"]))
                pl["cx"], pl["cy"] = c.x(), c.y()
                if pl.get("quad"):
                    pl["quad"] = [[t.map(QPointF(a, b)).x(), t.map(QPointF(a, b)).y()] for a, b in pl["quad"]]
                if how in ("cw", "ccw", "180"):
                    pl["rot"] = (pl.get("rot", 0) + {"cw": 90, "ccw": -90, "180": 180}[how]) % 360
                else:
                    pl["flipx" if how == "fliph" else "flipy"] = not pl.get("flipx" if how == "fliph" else "flipy")
                    pl["rot"] = -pl.get("rot", 0) % 360
            l["v"] = ez.next_v()
        self.doc.guides = []
        self.doc.w, self.doc.h = nw, nh
        self.doc.selection = None
        self._selection_changed()
        self.doc.touch()
        self._refresh()

    @Slot()
    def trim(self) -> None:
        """Cut away the transparent edges."""
        self._rec("trim")
        if not self.doc:
            return
        a = ez.alpha_of(self.doc.composite())
        ys, xs = np.nonzero(a > 4)
        if not len(xs):
            return
        self._resize_canvas(QRect(int(xs.min()), int(ys.min()), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)), "Trim")

    # ------------------------------------------------------------------ editing what's selected
    @Slot()
    def fillSelection(self) -> None:
        self._rec("fillSelection")
        target = self._target() if self.doc else None
        if target is None:
            return
        layer, which = target
        self._push("Fill")
        layer[which] = self._merge(layer[which], ez.new_image(self.doc.w, self.doc.h, "#FFFFFF" if which == "mask" else self.fg), False, self.opacity)
        self.doc.touch(layer)
        self._refresh()

    _filled = Signal(object)

    @Slot()
    def fillAware(self) -> None:
        """Fill the selection with what's around it (content-aware fill): a person, a wire or a blemish disappears and
        the background carries on through. Runs in the background; undo puts it back."""
        target = self._target() if self.doc else None
        if target is None or self.doc.selection is None:
            self.said.emit("Choose the part to fill first, on a pixel layer.", True)
            return
        layer, which = target
        if which == "mask":
            return
        hole = ez.alpha_of(self.doc.selection) > 96
        if not hole.any():
            return
        if hole.mean() > 0.6:
            self.said.emit("Choose a smaller part: the fill needs enough of the picture around it to learn from.", True)
            return
        rgba = ez.image_to_array(layer[which])
        self._push("Fill with surroundings")
        self.busy = "Filling from the surroundings…"
        self.changed.emit()
        lid, doc, sid = layer["id"], self.doc, self._sid             # what it fills: this picture, as it is now

        def work():
            try:
                out = ez.content_fill(rgba, hole)
            except Exception as err:                         # noqa: BLE001
                out = err
            self._filled.emit((lid, which, out, doc, sid))
        threading.Thread(target=work, daemon=True).start()

    def _took_fill(self, result) -> None:
        lid, which, out, doc, sid = result
        self.busy = ""
        if isinstance(out, Exception):
            self.said.emit(f"Couldn't fill it: {out}", True)
        elif doc is not self.doc or sid != self._sid:              # painted on, undone or another picture since: not over that
            self.said.emit("The picture changed while it was being filled, so the fill was left out. Try it again.", True)
        else:
            layer = self.doc.layer(lid) if self.doc else None
            if layer is not None:
                layer[which] = ez.array_to_image(out)
                self.doc.touch(layer)
                self._refresh()
        self.changed.emit()
        self.painted.emit()

    @Slot()
    def textOnPath(self) -> None:
        """Pick some type and a line or shape: the type follows it."""
        picked = self._picked_shapes()
        texts = [s for s in picked if s["type"] == "text"]
        guides = [s for s in picked if s["type"] != "text"]
        if len(texts) != 1 or len(guides) != 1:
            self.said.emit("Pick one piece of type and one line or shape (Shift-click both).", True)
            return
        path = ez.shape_path(guides[0])
        pts = []
        for poly in path.toSubpathPolygons():
            pts += [[round(q.x(), 2), round(q.y(), 2)] for q in poly]
            break
        if len(pts) < 2:
            return
        self._push("Type on a path")
        texts[0]["along"] = pts
        texts[0].setdefault("pathOffset", 0.0)
        if guides[0].get("stroke") and float(guides[0].get("width") or 0) > 0:      # sit just clear of a drawn line
            texts[0].setdefault("pathLift", round(float(guides[0]["width"]) / 2 + 4, 1))
        self.doc.touch(self.doc.layer())
        self._refresh()
        self.changed.emit()

    @Slot()
    def textOffPath(self) -> None:
        picked = [s for s in self._picked_shapes() if s["type"] == "text" and s.get("along")]
        if not picked:
            return
        self._push("Type off its path")
        for s_ in picked:
            s_.pop("along", None)
        self.doc.touch(self.doc.layer())
        self._refresh()
        self.changed.emit()

    @Slot(float)
    def setPathOffset(self, v: float) -> None:
        if _f(v, 0.0, 1.0) is None:
            return
        picked = [s for s in self._picked_shapes() if s["type"] == "text" and s.get("along")]
        for s_ in picked:
            s_["pathOffset"] = max(0.0, min(1.0, float(v)))
        if picked:
            self.doc.touch(self.doc.layer())
            self._refresh()
            self.changed.emit()

    @Slot()
    def clearSelection(self) -> None:
        """Delete: rub out what's selected on a pixel layer, or the picked shapes."""
        if not self.doc:
            return
        if self._picked_shapes():
            self.deleteShapes()
            return
        target = self._target()
        if target is None or self.doc.selection is None:
            return
        layer, which = target
        self._push("Delete")
        layer[which] = self._merge(layer[which], ez.new_image(self.doc.w, self.doc.h, "#FFFFFF"), True, 1.0)
        self.doc.touch(layer)
        self._refresh()

    @Slot(bool)
    def layerFromSelection(self, cut: bool) -> None:
        l = self.doc.layer() if self.doc else None
        if not l or l["kind"] != "pixel" or self.doc.selection is None:
            self.said.emit("Choose part of a pixel layer first.", True)
            return
        self._push("Cut to new layer" if cut else "Copy to new layer")
        part = self._clip(l["image"])
        if cut:
            l["image"] = self._merge(l["image"], ez.new_image(self.doc.w, self.doc.h, "#FFFFFF"), True, 1.0)
            self.doc.touch(l)
        layer = ez.new_layer("pixel", f"Layer {self._count('pixel')}", self.doc.w, self.doc.h)
        layer["image"] = part
        self._insert(layer)
        self._refresh()

    @Slot(str, float)
    def applyFilter(self, name: str, amount: float) -> None:
        self._rec("filter", name, amount)
        amount = _f(amount, 0.0, 1.0)
        if amount is None:
            return
        l = self.doc.layer() if self.doc else None
        if l and l["kind"] == "smart" and name in ez.FILTERS and not l["locked"]:
            self._push(ez.FILTERS[name])                               # a smart filter: kept, and can be changed or taken away
            l.setdefault("sfilters", []).append({"name": name, "amount": max(0.0, min(1.0, float(amount))), "on": True})
            self.doc.touch(l)
            self._refresh()
            return
        target = self._target() if self.doc else None
        if target is None or name not in ez.FILTERS:
            if self.doc and self.doc.layer()["kind"] == "vector":
                self.said.emit("Filters work on pixels. Rasterise the layer first (Layer menu).", True)
            return
        layer, which = target
        self._push(ez.FILTERS[name])
        rgba = ez.image_to_array(layer[which])
        out = ez.filter_array(rgba, name, max(0.0, min(1.0, amount)))
        if self.doc.selection is not None:                            # only inside the selection
            a = (self.doc.selection_alpha().astype(np.float32) / 255)[..., None]
            out = (rgba * (1 - a) + out * a + 0.5).astype(np.uint8)
        layer[which] = ez.array_to_image(out)
        self.doc.touch(layer)
        self._refresh()

    # ------------------------------------------------------------------ actions: what you did, played again (and over a folder)
    def _rec(self, name: str, *args) -> None:
        """Keep a step while recording (not while an action plays). A slider's run of the same setting is one step."""
        if self._recording is None or self._replaying:
            return
        args = [a if isinstance(a, (str, bool)) or a is None else (int(a) if isinstance(a, int) else float(a)) for a in args]
        last = self._recording[-1] if self._recording else None
        if last and last[0] == name and name in ("setAdjust", "layer", "feather") and (name == "feather" or last[1][0] == args[0]):
            self._recording[-1] = [name, args]
        else:
            self._recording.append([name, args])

    def _load_actions(self) -> list:
        try:
            raw = json.loads(ACTIONS.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = []
        return [a for a in (more.clean_action(x) for x in (raw if isinstance(raw, list) else [])) if a][:200]

    def _save_actions(self) -> None:
        try:
            import huginn_store
            huginn_store.write_json(ACTIONS, self._actions, mode=None, indent=1)
        except OSError as err:
            self.said.emit(f"Couldn't keep the actions: {err.strerror or err}", True)

    @Property(bool, notify=changed)
    def recording(self):
        return self._recording is not None

    @Property("QVariantList", notify=changed)
    def actions(self):
        return [{"index": i, "name": a["name"], "count": len(a["steps"]), "steps": [more.describe_step(st) for st in a["steps"]][:12]}
                for i, a in enumerate(self._actions)]

    @Slot()
    def startRecording(self) -> None:
        self._recording = []
        self.changed.emit()
        self.said.emit("Recording: filters, sizes, turns, selections, adjustments and layer changes are kept from now.", False)

    @Slot(str)
    def stopRecording(self, name: str) -> None:
        steps, self._recording = self._recording or [], None
        self.changed.emit()
        a = more.clean_action({"name": (name or "").strip() or f"Action {len(self._actions) + 1}", "steps": steps})
        if not a:
            self.said.emit("Nothing that can be played again was done, so nothing was kept.", True)
            return
        self._actions = [x for x in self._actions if x["name"] != a["name"]] + [a]
        self._save_actions()
        self.changed.emit()
        self.said.emit(f"Kept “{a['name']}”: {len(a['steps'])} steps.", False)

    @Slot(int)
    def deleteAction(self, index: int) -> None:
        if 0 <= index < len(self._actions):
            del self._actions[index]
            self._save_actions()
            self.changed.emit()

    def _play(self, steps: list) -> int:
        """Each step on the open picture, as if chosen from the menus; one that doesn't apply here is passed over."""
        run = 0
        self._replaying = True
        try:
            for name, args in steps:
                if not self.doc:
                    break
                try:
                    if name == "resize":
                        w, h, keep = (list(args) + [0, 0, False])[:3]
                        self.imageSize(int(w), max(1, round(self.doc.h * int(w) / self.doc.w)) if keep else int(h))
                    elif name == "layer":
                        self.setLayer(self.doc.layer()["id"], str(args[0]), args[1])
                    elif name == "filter":
                        self.applyFilter(str(args[0]), float(args[1]))
                    elif name == "canvas":
                        self.canvasSize(int(args[0]), int(args[1]), str(args[2]))
                    elif name == "turn":
                        self.transformCanvas(str(args[0]))
                    elif name == "feather":
                        self.feather(float(args[0]))
                    elif name == "addAdjustment":
                        self.addAdjustment(str(args[0]))
                    elif name == "setAdjust":
                        self.setAdjust(str(args[0]), float(args[1]))
                    else:
                        getattr(self, name)()
                    run += 1
                except (IndexError, TypeError, ValueError, KeyError):
                    continue
        finally:
            self._replaying = False
        return run

    @Slot(int)
    def playAction(self, index: int) -> None:
        if not self.doc or not 0 <= index < len(self._actions):
            return
        a = self._actions[index]
        n = self._play(a["steps"])
        self.said.emit(f"Played “{a['name']}”" + ("." if n == len(a["steps"]) else f": {n} of {len(a['steps'])} steps applied here."), False)

    @Slot(int, str)
    def batch(self, index: int, folder: str) -> None:
        """An action played on every picture in a folder, one at a time (the window stays free), each result exported
        beside them in "Edited by Easel" in its own format (PNG for ones Easel can't write back)."""
        folder = Path((folder or "").replace("file://", "")).expanduser()
        if not 0 <= index < len(self._actions) or not folder.is_dir() or self._batch is not None:
            return
        files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in OPENABLE and p.suffix.lower() not in (".easel", ".svg"))
        if not files:
            self.said.emit("There are no pictures in that folder.", True)
            return
        out = folder / "Edited by Easel"
        self._batch = {"steps": self._actions[index]["steps"], "name": self._actions[index]["name"], "files": files, "out": out, "done": 0, "failed": [],
                       "kept": (self.doc, self._undo, self._redo, getattr(self, "_sid", 0), getattr(self, "_saved_sid", 0))}
        self.changed.emit()
        QTimer.singleShot(0, self._batch_next)

    @Property("QVariantMap", notify=changed)
    def batchState(self):
        b = self._batch
        return {"on": b is not None, "done": b["done"] if b else 0, "of": len(b["files"]) if b else 0}

    def _batch_next(self) -> None:
        b = self._batch
        if b is None:
            return
        if not b["files"] or getattr(self, "_batch_cancel", False):     # done (or stopped): the picture that was open, as it was
            self.doc, self._undo, self._redo, self._sid, self._saved_sid = b["kept"]
            self._batch, self._batch_cancel = None, False
            if b["files"]:
                b["failed"] += [f"{len(b['files'])} not done (stopped)"]
            self.changed.emit()
            self.painted.emit()
            bad = f" {len(b['failed'])} couldn't be done: {', '.join(b['failed'][:3])}{'…' if len(b['failed']) > 3 else ''}." if b["failed"] else ""
            self.said.emit(f"“{b['name']}” done on {b['done']} pictures, in “{b['out'].name}”.{bad}", bool(b["failed"]))
            return
        src = b["files"].pop(0)
        try:
            self.doc, self._undo, self._redo = ez.open_any(str(src)), [], []
            self._play(b["steps"])
            b["out"].mkdir(exist_ok=True)
            ext = src.suffix.lower() if src.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp", ".psd", ".ora") else ".png"
            target = b["out"] / (src.stem + ext)
            if ext == ".ora":
                self.doc.save_ora(str(target))
            else:
                self.doc.export(str(target), 92)
            b["done"] += 1
        except Exception:                                           # noqa: BLE001  (any picture that goes wrong is named; the rest go on)
            b["failed"].append(src.name)
        self.changed.emit()
        QTimer.singleShot(0, self._batch_next)

    @Slot()
    def cancelBatch(self) -> None:
        """Stop working through the folder after the picture in hand (what's done stays done)."""
        if self._batch is not None:
            self._batch_cancel = True

    # ------------------------------------------------------------------ several photos made into one
    @Property("QVariantList", constant=True)
    def merges(self):
        return [{"id": k, "name": v} for k, v in more.MERGES.items()]

    @Slot(str, "QVariantList")
    def mergePhotos(self, how: str, paths) -> None:
        """Panorama, exposures or a focus stack from the photos chosen: a new picture, the result on one layer."""
        paths = [str(p).replace("file://", "") for p in (paths or []) if isinstance(p, str)][: more.MERGE_LIMIT + 1]
        pictures = []
        for p in paths:
            img = QImage(p)
            if img.isNull():
                self.said.emit(f"“{Path(p).name}” couldn't be read.", True)
                return
            if img.width() * img.height() > 60_000_000:
                self.said.emit(f"“{Path(p).name}” is too big to merge (60 megapixels at most).", True)
                return
            pictures.append(ez.image_to_array(img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)))
        try:
            out = more.merge_photos(how, pictures)
        except ValueError as err:
            self.said.emit(str(err), True)
            return
        except Exception as err:                                      # noqa: BLE001  (OpenCV's own errors)
            self.said.emit(f"The photos couldn't be merged: {str(err).splitlines()[0][:160]}", True)
            return
        h, w = out.shape[:2]
        if max(w, h) > ez.SIDE_LIMIT:
            self.said.emit("The merged picture is too big for Easel.", True)
            return
        doc = ez.Document(w, h, None)
        doc.layers[0]["image"] = ez.array_to_image(out)
        doc.layers[0]["name"] = more.MERGES[how]
        self.doc = doc
        self._fresh()
        self.said.emit(f"{more.MERGES[how]} made from {len(pictures)} photos.", False)

    # ------------------------------------------------------------------ the clipboard
    @Slot(bool)
    def copy(self, cut: bool = False) -> None:
        if not self.doc:
            return
        shapes = self._picked_shapes()
        cb = QGuiApplication.clipboard()
        if shapes:
            data = QMimeData()
            data.setData("application/x-huginn-easel-shapes", json.dumps(shapes).encode())
            data.setText(f"{len(shapes)} shape{'s' if len(shapes) > 1 else ''} from Easel")
            cb.setMimeData(data)
            if cut:
                self.deleteShapes()
            return
        l = self.doc.layer()
        source = self.doc.layer_image(l) if l["kind"] != "adjust" else self.doc.composite()
        box = self.doc.selection_box()
        if box.isEmpty():
            return
        img = self._clip(source).copy(box)
        self._copied_at = (box.x(), box.y())
        cb.setImage(img)
        if cut and l["kind"] == "pixel" and self.doc.selection is not None:
            self.clearSelection()

    @Slot()
    def paste(self) -> None:
        if not self.doc:
            return
        cb = QGuiApplication.clipboard()
        data = cb.mimeData()
        if data is not None and data.hasFormat("application/x-huginn-easel-shapes"):
            try:
                shapes = json.loads(bytes(data.data("application/x-huginn-easel-shapes")).decode())
            except ValueError:
                return
            self._push("Paste")
            l = self.doc.layer()
            if l["kind"] != "vector":
                l = ez.new_layer("vector", f"Shapes {self._count('vector')}", self.doc.w, self.doc.h)
                self._insert(l)
            for s in shapes:
                s["id"] = os.urandom(4).hex()
                ez.move_shape(s, 20, 20)
                l["shapes"].append(s)
            self._picked = [s["id"] for s in shapes]
            self.doc.touch(l)
            self._refresh()
            return
        img = cb.image()
        files = [u.toLocalFile() for u in data.urls() if u.isLocalFile()] if img.isNull() and data is not None else []
        if files:                                                     # copied in Files: the same as dropping them
            drop.add_pictures(self, files)
            return
        if img.isNull():
            self.said.emit("There's no picture to paste.", True)
            return
        self._push("Paste")
        layer = ez.new_layer("pixel", "Pasted", self.doc.w, self.doc.h)
        x, y = getattr(self, "_copied_at", ((self.doc.w - img.width()) // 2, (self.doc.h - img.height()) // 2))
        p = QPainter(layer["image"])
        p.drawImage(int(x), int(y), img.convertToFormat(ez.FMT))
        p.end()
        self._insert(layer)
        self._copied_at = ((self.doc.w - img.width()) // 2, (self.doc.h - img.height()) // 2)
        self._refresh()

    # ------------------------------------------------------------------ shapes
    def _vector_target(self, name: str = "Shapes") -> dict:
        l = self.doc.layer()
        if l["kind"] == "vector" and not l["locked"]:
            return l
        layer = ez.new_layer("vector", f"{name} {self._count('vector')}", self.doc.w, self.doc.h)
        self._insert(layer)
        return layer

    def _shape_at(self, pt: QPointF, layer: dict = None):
        """The topmost shape under the pointer: (layer, shape) or None."""
        layers = [layer] if layer else [l for l in reversed(self.doc.layers) if l["kind"] == "vector" and l["visible"] and not l["locked"]]
        slack = 4 / max(0.05, self.zoom)
        for l in layers:
            for s in reversed(l.get("shapes", [])):
                if not s.get("hidden") and ez.hits(s, pt, slack):
                    return l, s
        return None

    def _new_shape(self, kind: str, pt: QPointF) -> dict:
        st = self.style
        s = {"id": os.urandom(4).hex(), "type": kind, "fill": st["fill"] if kind != "line" else "", "stroke": st["stroke"] if (st["width"] > 0 or kind == "line") else "",
             "width": st["width"] if kind != "line" else max(2.0, st["width"]), "opacity": st["opacity"]}
        if kind == "line":
            s.update(x1=pt.x(), y1=pt.y(), x2=pt.x(), y2=pt.y())
            if not s["stroke"]:
                s["stroke"] = st["fill"] or "#14171C"
        else:
            s.update(x=pt.x(), y=pt.y(), w=0, h=0)
        if kind == "rect":
            s["radius"] = st["radius"]
        if kind == "star":
            s.update(points=st["points"], inner=st["inner"])
        return s

    def _press_shape(self, pt: QPointF, mods: int) -> None:
        self._push(TOOL_NAMES[self.tool])
        layer = self._vector_target()
        s = self._new_shape(self.tool, pt)
        layer["shapes"].append(s)
        self._picked = [s["id"]]
        self._drag = {"kind": "shape", "start": pt, "shape": s, "layer": layer}

    _press_rect = _press_ellipse = _press_line = _press_star = _press_shape

    def _move_shape(self, pt: QPointF, mods: int) -> None:
        d = self._drag
        s, st = d["shape"], d["start"]
        w, h = pt.x() - st.x(), pt.y() - st.y()
        if s["type"] == "line":
            if mods & SHIFT:
                ang = round(math.atan2(h, w) / (math.pi / 4)) * (math.pi / 4)
                r = math.hypot(w, h)
                w, h = r * math.cos(ang), r * math.sin(ang)
            s["x2"], s["y2"] = st.x() + w, st.y() + h
        else:
            if mods & SHIFT:
                m = max(abs(w), abs(h))
                w, h = math.copysign(m, w or 1), math.copysign(m, h or 1)
            if mods & ALT:                                           # Alt: draw from the middle
                s.update(x=st.x() - abs(w), y=st.y() - abs(h), w=abs(w) * 2, h=abs(h) * 2)
            else:
                r = QRectF(st.x(), st.y(), w, h).normalized()
                s.update(x=r.x(), y=r.y(), w=r.width(), h=r.height())
        self.doc.touch(d["layer"])

    def _release_shape(self, pt: QPointF, mods: int) -> None:
        d = self._drag
        s = d["shape"]
        small = (math.hypot(s["x2"] - s["x1"], s["y2"] - s["y1"]) < 3) if s["type"] == "line" else (abs(s["w"]) < 3 and abs(s["h"]) < 3)
        if small:                                                    # a click: a shape of a sensible size, there
            size = 160 / max(0.2, self.zoom) ** 0.5
            if s["type"] == "line":
                s["x2"], s["y2"] = s["x1"] + size, s["y1"]
            else:
                s.update(w=size, h=size)
        self.doc.touch(d["layer"])

    def _press_pointer(self, pt: QPointF, mods: int) -> None:
        shapes = self._picked_shapes()
        slack = 7 / max(0.05, self.zoom)
        if len(shapes) == 1:                                         # a handle of the picked shape?
            box = ez.shape_bounds(shapes[0])
            for name, hp in self._handle_points(box, slack).items():
                if abs(pt.x() - hp.x()) <= slack and abs(pt.y() - hp.y()) <= slack:
                    self._push("Resize" if name != "rot" else "Rotate")
                    layer = next(l for l in self.doc.layers if shapes[0] in l.get("shapes", []))
                    self._drag = {"kind": "handle", "handle": name, "shape": shapes[0], "box": box, "orig": json.loads(json.dumps(shapes[0])),
                                  "layer": layer, "start": pt}
                    return
        hit = self._shape_at(pt)
        if hit:
            layer, s = hit
            if mods & SHIFT:
                self._picked = [i for i in self._picked if i != s["id"]] if s["id"] in self._picked else self._picked + [s["id"]]
            elif s["id"] not in self._picked:
                self._picked = [s["id"]]
            self.doc.active = layer["id"]
            self._push("Move shape")
            picked = self._picked_shapes()
            self._drag = {"kind": "drag", "start": pt, "orig": {x["id"]: json.loads(json.dumps(x)) for x in picked}, "moved": False}
            self.changed.emit()
            return
        if not mods & SHIFT:
            self._picked = []
        self._drag = {"kind": "rubber", "start": pt, "rect": None}
        self.changed.emit()

    def _handle_points(self, box: QRectF, slack: float) -> dict:
        c = box.center()
        pts = {"tl": box.topLeft(), "t": QPointF(c.x(), box.top()), "tr": box.topRight(), "r": QPointF(box.right(), c.y()),
               "br": box.bottomRight(), "b": QPointF(c.x(), box.bottom()), "bl": box.bottomLeft(), "l": QPointF(box.left(), c.y())}
        pts["rot"] = QPointF(c.x(), box.top() - 28 / max(0.05, self.zoom))
        return pts

    def _move_drag(self, pt: QPointF, mods: int) -> None:
        d = self._drag
        dx, dy = pt.x() - d["start"].x(), pt.y() - d["start"].y()
        if mods & SHIFT:
            if abs(dx) > abs(dy):
                dy = 0
            else:
                dx = 0
        if self.snap and not mods & SHIFT:
            if "box" not in d:
                boxes = [ez.shape_bounds(o) for o in d["orig"].values()]
                d["box"] = boxes[0] if boxes else None
                for b in boxes[1:]:
                    d["box"] = d["box"].united(b)
            dx, dy = self._snap_box(d["box"], dx, dy)
        d["moved"] = d["moved"] or abs(dx) + abs(dy) > 0.5
        for s in self._picked_shapes():
            o = d["orig"].get(s["id"])
            if o is None:
                continue
            s.clear()
            s.update(json.loads(json.dumps(o)))
            ez.move_shape(s, dx, dy)
        self._touch_shapes(self._picked_shapes())

    def _release_drag(self, pt: QPointF, mods: int) -> None:
        if not self._drag.get("moved"):
            self._unpush()

    def _move_handle(self, pt: QPointF, mods: int) -> None:
        d = self._drag
        s, box, h = d["shape"], d["box"], d["handle"]
        s.clear()
        s.update(json.loads(json.dumps(d["orig"])))
        if h == "rot":
            c = box.center()
            ang = math.degrees(math.atan2(pt.y() - c.y(), pt.x() - c.x())) + 90
            if mods & SHIFT:
                ang = round(ang / 15) * 15
            s["rot"] = (d["orig"].get("rot", 0) + ang) % 360 if s["type"] != "path" else ang % 360
            if s["type"] in ("path", "line"):                       # turn the points themselves
                s.pop("rot", None)
                t = QTransform().translate(c.x(), c.y()).rotate(ang).translate(-c.x(), -c.y())
                if s["type"] == "line":
                    a, b = t.map(QPointF(s["x1"], s["y1"])), t.map(QPointF(s["x2"], s["y2"]))
                    s.update(x1=a.x(), y1=a.y(), x2=b.x(), y2=b.y())
                else:
                    for sub in s["subs"]:
                        for nd in sub["nodes"]:
                            for kx, ky in (("x", "y"), ("ix", "iy"), ("ox", "oy")):
                                if kx in nd:
                                    q = t.map(QPointF(nd[kx], nd[ky]))
                                    nd[kx], nd[ky] = q.x(), q.y()
        else:
            l, t_, r, b = box.left(), box.top(), box.right(), box.bottom()
            if "l" in h:
                l = min(pt.x(), r - 1)
            if "r" in h:
                r = max(pt.x(), l + 1)
            if h.startswith("t"):
                t_ = min(pt.y(), b - 1)
            if h.startswith("b"):
                b = max(pt.y(), t_ + 1)
            if mods & SHIFT and len(h) == 2:                         # keep the shape's proportions
                k = max((r - l) / box.width(), (b - t_) / box.height())
                nw, nh = box.width() * k, box.height() * k
                if "l" in h:
                    l = r - nw
                else:
                    r = l + nw
                if h.startswith("t"):
                    t_ = b - nh
                else:
                    b = t_ + nh
            inner = ez.raw_path(dict(s, rot=0)).boundingRect()
            pad = (box.width() - inner.width()) / 2 if box.width() > inner.width() else 0
            ez.scale_shape(s, inner, QRectF(l + pad, t_ + pad, max(1, r - l - pad * 2), max(1, b - t_ - pad * 2)))
        self.doc.touch(d["layer"])
        self.changed.emit()

    def _release_handle(self, pt: QPointF, mods: int) -> None:
        pass

    def _move_rubber(self, pt: QPointF, mods: int) -> None:
        self._drag["rect"] = QRectF(self._drag["start"], pt).normalized()

    def _release_rubber(self, pt: QPointF, mods: int) -> None:
        r = self._drag.get("rect")
        if r is None or r.width() < 3 or r.height() < 3:
            return
        inside = [s["id"] for l in self.doc.layers if l["kind"] == "vector" and l["visible"] and not l["locked"] for s in l["shapes"] if r.contains(ez.shape_bounds(s))]
        self._picked = list(dict.fromkeys(self._picked + inside))

    @Slot()
    def deleteShapes(self) -> None:
        if not self._picked_shapes():
            return
        self._push("Delete shapes")
        for l in self.doc.layers:
            if "shapes" in l:
                before = len(l["shapes"])
                l["shapes"] = [s for s in l["shapes"] if s.get("id") not in self._picked]
                if len(l["shapes"]) != before:
                    self.doc.touch(l)
        self._picked = []
        self._refresh()

    @Slot(str)
    def arrange(self, how: str) -> None:
        """front, forward, backward, back: the picked shape's place among the shapes on its layer."""
        shapes = self._picked_shapes()
        if not shapes:
            return
        self._push("Arrange")
        for l in self.doc.layers:
            items = l.get("shapes")
            if not items:
                continue
            mine = [s for s in items if s.get("id") in self._picked]
            if not mine:
                continue
            rest = [s for s in items if s.get("id") not in self._picked]
            if how == "front":
                l["shapes"] = rest + mine
            elif how == "back":
                l["shapes"] = mine + rest
            else:
                for s in (mine if how == "backward" else reversed(mine)):
                    i = l["shapes"].index(s)
                    j = max(0, i - 1) if how == "backward" else min(len(l["shapes"]) - 1, i + 1)
                    l["shapes"].insert(j, l["shapes"].pop(i))
            self.doc.touch(l)
        self._refresh()

    @Slot(str)
    def align(self, edge: str) -> None:
        """left, hcenter, right, top, vcenter, bottom: to each other (2 or more) or to the canvas (one)."""
        shapes = self._picked_shapes()
        if not shapes:
            return
        self._push("Align")
        boxes = [ez.shape_bounds(s) for s in shapes]
        ref = QRectF(0, 0, self.doc.w, self.doc.h)
        if len(shapes) > 1:
            ref = boxes[0]
            for b in boxes[1:]:
                ref = ref.united(b)
        for s, b in zip(shapes, boxes):
            dx = {"left": ref.left() - b.left(), "hcenter": ref.center().x() - b.center().x(), "right": ref.right() - b.right()}.get(edge, 0)
            dy = {"top": ref.top() - b.top(), "vcenter": ref.center().y() - b.center().y(), "bottom": ref.bottom() - b.bottom()}.get(edge, 0)
            ez.move_shape(s, dx, dy)
        self._touch_shapes(shapes)
        self._refresh()

    @Slot(str)
    def combine(self, how: str) -> None:
        """union, subtract (the others from the bottom one), intersect, exclude: the picked shapes become one."""
        shapes = self._picked_shapes()
        if len(shapes) < 2:
            self.said.emit("Pick two or more shapes to combine (Shift-click adds to the picked ones).", True)
            return
        self._push({"union": "Unite", "subtract": "Subtract", "intersect": "Intersect", "exclude": "Exclude"}.get(how, "Combine"))
        layer = next(l for l in self.doc.layers if shapes[0] in l.get("shapes", []))
        order = [s for s in layer["shapes"] if s in shapes] + [s for s in shapes if s not in layer["shapes"]]
        result = ez.shape_path(order[0])
        for s in order[1:]:
            other = ez.shape_path(s)
            result = {"union": result.united, "subtract": result.subtracted, "intersect": result.intersected}.get(how, result.united)(other) if how != "exclude" \
                else result.united(other).subtracted(result.intersected(other))
        base = order[0]
        new = {"id": os.urandom(4).hex(), "type": "path", "subs": ez.path_to_subs(result.simplified()), "fill": base.get("fill", ""), "stroke": base.get("stroke", ""),
               "width": base.get("width", 0), "opacity": base.get("opacity", 1)}
        at = layer["shapes"].index(base)
        for l in self.doc.layers:
            if "shapes" in l:
                l["shapes"] = [s for s in l["shapes"] if s not in shapes]
                self.doc.touch(l)
        layer["shapes"].insert(min(at, len(layer["shapes"])), new)
        self._picked = [new["id"]]
        self._refresh()

    # --- the pen
    def _pen_shape(self):
        if self._pen is None:
            return None
        l = self.doc.layer(self._pen["layer"])
        return next((s for s in l.get("shapes", []) if s.get("id") == self._pen["id"]), None)

    def _press_pen(self, pt: QPointF, mods: int) -> None:
        shape = self._pen_shape()
        slack = 8 / max(0.05, self.zoom)
        if shape is None:
            self._push("Pen")
            layer = self._vector_target("Shapes")
            st = self.style
            shape = {"id": os.urandom(4).hex(), "type": "path", "subs": [{"nodes": [], "closed": False}], "fill": "", "stroke": st["stroke"] or "#14171C",
                     "width": max(2.0, st["width"]), "opacity": st["opacity"], "drawing": True}
            layer["shapes"].append(shape)
            self._pen = {"layer": layer["id"], "id": shape["id"]}
            self._picked = [shape["id"]]
        nodes = shape["subs"][0]["nodes"]
        if len(nodes) >= 2 and abs(pt.x() - nodes[0]["x"]) <= slack and abs(pt.y() - nodes[0]["y"]) <= slack:
            shape["subs"][0]["closed"] = True                        # back at the start: the shape closes
            if not shape.get("fill"):
                shape["fill"] = self.style["fill"]
            self.finishPen()
            return
        nodes.append({"x": pt.x(), "y": pt.y()})
        self._drag = {"kind": "pen", "node": nodes[-1], "start": pt}
        self.doc.touch(self.doc.layer(self._pen["layer"]))
        self.changed.emit()

    def _move_pen(self, pt: QPointF, mods: int) -> None:
        """Dragging after a click pulls out the curve's handles (mirrored either side of the point)."""
        if self._pen is None:                                         # (the path was finished from the keyboard in mid-drag)
            self._drop_drag()
            return
        nd = self._drag["node"]
        dx, dy = pt.x() - nd["x"], pt.y() - nd["y"]
        if math.hypot(dx, dy) < 1:
            return
        nd["ox"], nd["oy"] = nd["x"] + dx, nd["y"] + dy
        nd["ix"], nd["iy"] = nd["x"] - dx, nd["y"] - dy
        self.doc.touch(self.doc.layer(self._pen["layer"]))

    def _release_pen(self, pt: QPointF, mods: int) -> None:
        self._drag = None

    @Slot()
    def finishPen(self) -> None:
        shape = self._pen_shape()
        if shape is None:
            self._pen = None
            return
        shape.pop("drawing", None)
        layer = self.doc.layer(self._pen["layer"])
        if len(shape["subs"][0]["nodes"]) < 2:
            layer["shapes"] = [s for s in layer["shapes"] if s is not shape]
            self._picked = []
        self._pen = None
        self.doc.touch(layer)
        self._refresh()

    # --- text
    def _press_text(self, pt: QPointF, mods: int) -> None:
        hit = self._shape_at(pt)
        if hit and hit[1]["type"] == "text":
            self._picked = [hit[1]["id"]]
            self.doc.active = hit[0]["id"]
            self.editText.emit(hit[1]["text"], hit[1]["x"], hit[1]["y"])
            self._refresh()
            return
        self._push("Text")
        layer = self._vector_target("Text")
        s = {"id": os.urandom(4).hex(), "type": "text", "x": pt.x(), "y": pt.y(), "text": "", "fill": self.fg, "stroke": "", "width": 0, "opacity": 1.0, **self.text}
        layer["shapes"].append(s)
        self._picked = [s["id"]]
        self.doc.touch(layer)
        self._refresh()
        self.editText.emit("", pt.x(), pt.y())

    @Slot(str)
    def setText(self, text: str) -> None:
        shapes = [s for s in self._picked_shapes() if s["type"] == "text"]
        if shapes:
            shapes[-1]["text"] = text
            self._touch_shapes(shapes)

    @Slot()
    def doneText(self) -> None:
        """Leaving the text box: an empty text shape goes away."""
        for l in self.doc.layers if self.doc else []:
            if "shapes" in l:
                before = len(l["shapes"])
                l["shapes"] = [s for s in l["shapes"] if not (s["type"] == "text" and not s.get("text", "").strip())]
                if len(l["shapes"]) != before:
                    self._picked = [i for i in self._picked if any(s["id"] == i for s in l["shapes"])]
                    self.doc.touch(l)
        self._refresh()

    @Slot()
    def escape(self) -> None:
        if self._quick is not None:
            self.quickMask()
        elif self._xform is not None:
            self.cancelTransform()
        elif self._node_sel is not None:
            self._node_sel = None
            self._refresh()
        elif self._pen is not None:
            self.finishPen()
        elif self._crop is not None:
            self.cancelCrop()
        elif self._picked:
            self._picked = []
            self._refresh()
        elif self.doc and self.doc.selection is not None:
            self.deselect()

    @Slot(float, float)
    def nudge(self, dx: float, dy: float) -> None:
        """Arrow keys: move the picked shapes (or the layer) a pixel; with Shift, ten."""
        dx, dy = _f(dx, -10000.0, 10000.0), _f(dy, -10000.0, 10000.0)
        if not self.doc or dx is None or dy is None or (not dx and not dy):
            return
        shapes = self._picked_shapes()
        self._push("Nudge")
        if shapes:
            for s in shapes:
                ez.move_shape(s, dx, dy)
            self._touch_shapes(shapes)
        else:
            self._drag = None
            self._press_move(QPointF(-1e7, -1e7), 0)            # (far from any guide: this moves the layer, never a guide)
            if self._drag and self._drag.get("kind") != "move":
                self._drop_drag()
            if self._drag:
                self._unpush()
                self._drag["dx"], self._drag["dy"] = dx, dy
                self._release_move(QPointF(dx, dy), 0)
            self._drag = None
        self._refresh()

    # ------------------------------------------------------------------ free transform (pixels)
    def _xform_matrix(self, visual: bool = False) -> QTransform:
        x = self._xform
        if x.get("quad") is not None and not visual:             # distorted: the layer's corners go to four free points
            return more.quad_matrix(x["floating"].width(), x["floating"].height(), x["quad"])
        t = QTransform().translate(x["cx"], x["cy"]).rotate(x["rot"])
        if visual:
            return t
        w, h = x["floating"].width(), x["floating"].height()
        return t.scale(x["sx"] * (-1 if x["flipx"] else 1), x["sy"] * (-1 if x["flipy"] else 1)).translate(-w / 2, -h / 2)

    def _xform_handles(self) -> dict:
        x = self._xform
        if x.get("quad") is not None:
            q = [QPointF(a, b) for a, b in x["quad"]]
            pts = {"tl": q[0], "tr": q[1], "br": q[2], "bl": q[3]}
            for name, a, b in (("t", 0, 1), ("r", 1, 2), ("b", 2, 3), ("l", 3, 0)):
                pts[name] = (q[a] + q[b]) / 2
            mid = sum(q, QPointF(0, 0)) / 4
            out = pts["t"] - mid
            n = math.hypot(out.x(), out.y()) or 1.0
            pts["rot"] = pts["t"] + out / n * (28 / max(0.05, self.zoom))
            return pts
        hw, hh = x["floating"].width() * x["sx"] / 2, x["floating"].height() * x["sy"] / 2
        t = self._xform_matrix(True)
        pts = {name: t.map(QPointF(sx * hw, sy * hh)) for name, sx, sy in
               (("tl", -1, -1), ("t", 0, -1), ("tr", 1, -1), ("r", 1, 0), ("br", 1, 1), ("b", 0, 1), ("bl", -1, 1), ("l", -1, 0))}
        pts["rot"] = t.map(QPointF(0, -hh - 28 / max(0.05, self.zoom)))
        return pts

    def _xform_image(self) -> QImage:
        x = self._xform
        out = x["rest"].copy()
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setTransform(self._xform_matrix())
        p.drawImage(0, 0, x["floating"])
        p.end()
        return out

    def _xform_window(self, r: QRect) -> QImage:
        """_xform_image, only the window r of it."""
        x = self._xform
        out = x["rest"].copy(r)
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setTransform(self._xform_matrix() * QTransform.fromTranslate(-r.x(), -r.y()))
        p.drawImage(0, 0, x["floating"])
        p.end()
        return out

    def _xform_small(self, k: int) -> QImage:
        """_xform_image at 1/k size: the same picture drawn through the same matrix, straight onto a small canvas."""
        x = self._xform
        out = self._small_of(x, "rest", x["rest"], k).copy()
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setTransform(self._xform_matrix() * QTransform.fromScale(1.0 / k, 1.0 / k))
        p.drawImage(0, 0, x["floating"])
        p.end()
        return out

    def _begin_transform(self) -> bool:
        l = self.doc.layer()
        if l["kind"] == "smart" and not l["locked"]:
            self._push("Transform")
            pl = l["place"]
            self._xform = {"layer": l, "floating": l["source"], "rest": ez.new_image(self.doc.w, self.doc.h), "smart": True, "sel": None,
                           "cx": pl["cx"], "cy": pl["cy"], "sx": pl["sx"], "sy": pl["sy"], "rot": pl.get("rot", 0.0),
                           "flipx": bool(pl.get("flipx")), "flipy": bool(pl.get("flipy")),
                           "quad": [list(c) for c in pl["quad"]] if pl.get("quad") else None}
            self._live = (l["id"], lambda img: self._xform_image(), lambda r: self._xform_window(r), lambda k: self._xform_small(k))
            self.changed.emit()
            return True
        if l["kind"] != "pixel" or l["locked"]:
            self.said.emit("Free transform works on pixel layers; shapes have their own handles with Select.", True)
            return False
        sel = self.doc.selection
        floating = self._clip(l["image"]) if sel is not None else QImage(l["image"])
        a = ez.alpha_of(floating)
        ys, xs = np.nonzero(a > 0)
        if not len(xs):
            self.said.emit("There's nothing there to transform.", True)
            return False
        self._push("Transform")
        box = QRect(int(xs.min()), int(ys.min()), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1))
        rest = l["image"].copy()
        p = QPainter(rest)
        p.setCompositionMode(ez.CM.CompositionMode_DestinationOut if sel is not None else ez.CM.CompositionMode_Clear)
        if sel is not None:
            p.drawImage(0, 0, sel)
        else:
            p.fillRect(rest.rect(), Qt.GlobalColor.transparent)
        p.end()
        self._xform = {"layer": l, "floating": floating.copy(box), "rest": rest, "box": box, "cx": box.x() + box.width() / 2, "cy": box.y() + box.height() / 2,
                       "sx": 1.0, "sy": 1.0, "rot": 0.0, "flipx": False, "flipy": False, "sel": QImage(sel).copy(box) if sel is not None else None}
        self._live = (l["id"], lambda img: self._xform_image(), lambda r: self._xform_window(r), lambda k: self._xform_small(k))
        self.changed.emit()
        return True

    @Slot()
    def startTransform(self) -> None:
        """Ctrl+T: free transform the active pixel layer (or what's selected on it)."""
        if not self.doc:
            return
        if self.tool != "transform":
            self.tool = "transform"
        if self._xform is None:
            self._begin_transform()
        self._refresh()

    @Slot()
    def applyTransform(self) -> None:
        x = self._xform
        if x is None:
            return
        if x.get("smart"):
            x["layer"]["place"] = {k: x[k] for k in ("cx", "cy", "sx", "sy", "rot", "flipx", "flipy")}
            if x.get("quad") is not None:
                x["layer"]["place"]["quad"] = [list(c) for c in x["quad"]]
            self._xform, self._live = None, None
            self.doc.touch(x["layer"])
            self._refresh()
            return
        x["layer"]["image"] = self._xform_image()
        mask = x["layer"].get("mask")
        if mask is not None and x["sel"] is None and not mask.isNull():
            # the whole layer moved: its mask moves with it (it stayed put, and the picture slid under it); where the
            # mask didn't reach, it's what its edge was
            moved = QImage(mask.size(), mask.format())
            moved.fill(QColor(mask.pixel(0, 0)))
            p = QPainter(moved)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            b = x.get("box") or QRect(0, 0, 0, 0)
            p.setTransform(QTransform().translate(-b.x(), -b.y()) * self._xform_matrix())   # (the matrix is the cut-out box's)
            p.drawImage(0, 0, mask)
            p.end()
            x["layer"]["mask"] = moved
        if x["sel"] is not None:                                     # the selection keeps its new shape too
            moved = ez.new_image(self.doc.w, self.doc.h)
            p = QPainter(moved)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.setTransform(self._xform_matrix())
            p.drawImage(0, 0, x["sel"])
            p.end()
            self.doc.selection = moved
            self._selection_changed()
        self._xform, self._live = None, None
        self.doc.touch(x["layer"])
        self._refresh()

    @Slot()
    def cancelTransform(self) -> None:
        if self._xform is None:
            return
        self._xform, self._live = None, None
        if self._undo:
            _, snap = self._unpush()
            self.doc.restore(snap)
            self._selection_changed()
        self._refresh()

    @Slot(str)
    def flipTransform(self, axis: str) -> None:
        if self._xform is not None:
            if self._xform.get("quad") is not None:
                self._xform["quad"] = more.flip_quad(self._xform["quad"], axis)
            else:
                self._xform["flipx" if axis == "x" else "flipy"] ^= True
            self._refresh()

    @Slot()
    def straightenTransform(self) -> None:
        """Drop a distortion: back to a box (where it was moved, sized, turned and flipped)."""
        if self._xform is not None and self._xform.get("quad") is not None:
            self._xform["quad"] = None
            self._refresh()

    @Slot(float, float, float)
    def setTransform(self, wpercent: float, hpercent: float, angle: float) -> None:
        wpercent, hpercent, angle = _f(wpercent, 1.0, 10000.0), _f(hpercent, 1.0, 10000.0), _f(angle, -36000.0, 36000.0)
        if self._xform is not None and None not in (wpercent, hpercent, angle):
            self._xform.update(sx=max(0.01, wpercent / 100), sy=max(0.01, hpercent / 100), rot=angle % 360, quad=None)
            self._refresh()

    def _box_quad(self) -> list:
        """The four points the floating picture's own corners are at now (top left, top right, bottom right, bottom left)."""
        x = self._xform
        m = self._xform_matrix()
        w, h = x["floating"].width(), x["floating"].height()
        return [[m.map(QPointF(a, b)).x(), m.map(QPointF(a, b)).y()] for a, b in ((0, 0), (w, 0), (w, h), (0, h))]

    def _press_transform(self, pt: QPointF, mods: int) -> None:
        if self._xform is None and not self._begin_transform():
            return
        x = self._xform
        slack = 8 / max(0.05, self.zoom)
        handles = self._xform_handles()
        which = next((n for n, hp in handles.items() if abs(pt.x() - hp.x()) <= slack and abs(pt.y() - hp.y()) <= slack), None)
        if which is None:
            poly = QPolygonF([handles[k] for k in ("tl", "tr", "br", "bl")])
            which = "move" if poly.containsPoint(pt, Qt.FillRule.OddEvenFill) else "rot"
        if mods & CTRL and which not in ("move", "rot") and x.get("quad") is None:
            x["quad"] = self._box_quad()                         # Ctrl on a handle: distort (Ctrl+Shift on a corner: perspective)
            handles = self._xform_handles()
        if x.get("quad") is not None and which not in ("move", "rot"):   # (which corner is which, now the points are free)
            which = min(("tl", "tr", "br", "bl", "t", "r", "b", "l"), key=lambda n: (handles[n].x() - pt.x()) ** 2 + (handles[n].y() - pt.y()) ** 2)
        self._drag = {"kind": "xform", "what": which, "start": pt, "orig": {k: x[k] for k in ("cx", "cy", "sx", "sy", "rot")},
                      "quad": [list(c) for c in x["quad"]] if x.get("quad") is not None else None}

    def _move_xform(self, pt: QPointF, mods: int) -> None:
        if self._xform is None:                                       # (applied or cancelled from the keyboard in mid-drag)
            self._drop_drag()
            return
        d, x = self._drag, self._xform
        o = d["orig"]
        w, h = x["floating"].width(), x["floating"].height()
        if d.get("quad") is not None:
            x["quad"] = more.drag_quad(d["quad"], d["what"], pt.x() - d["start"].x(), pt.y() - d["start"].y(), (d["start"].x(), d["start"].y()),
                                     (pt.x(), pt.y()), perspective=bool(mods & CTRL and mods & SHIFT), steps=bool(mods & SHIFT))
            self.changed.emit()
            return
        if d["what"] == "move":
            dx, dy = pt.x() - d["start"].x(), pt.y() - d["start"].y()
            if self.snap and not mods & SHIFT:
                bw, bh = abs(w * o["sx"]), abs(h * o["sy"])
                dx, dy = self._snap_box(QRectF(o["cx"] - bw / 2, o["cy"] - bh / 2, bw, bh), dx, dy)
            x["cx"], x["cy"] = o["cx"] + dx, o["cy"] + dy
        elif d["what"] == "rot":
            a0 = math.atan2(d["start"].y() - o["cy"], d["start"].x() - o["cx"])
            a1 = math.atan2(pt.y() - o["cy"], pt.x() - o["cx"])
            ang = o["rot"] + math.degrees(a1 - a0)
            x["rot"] = round(ang / 15) * 15 if mods & SHIFT else ang
        else:
            signs = {"tl": (-1, -1), "t": (0, -1), "tr": (1, -1), "r": (1, 0), "br": (1, 1), "b": (0, 1), "bl": (-1, 1), "l": (-1, 0)}[d["what"]]
            frame = QTransform().translate(o["cx"], o["cy"]).rotate(o["rot"])
            inv, _ = frame.inverted()
            lp = inv.map(pt)
            W0, H0 = w * o["sx"], h * o["sy"]
            centred = bool(mods & ALT)
            fixed = QPointF(0, 0) if centred else QPointF(-signs[0] * W0 / 2, -signs[1] * H0 / 2)
            k = 2 if centred else 1
            nw = max(1.0, (lp.x() - fixed.x()) * signs[0] * k) if signs[0] else W0
            nh = max(1.0, (lp.y() - fixed.y()) * signs[1] * k) if signs[1] else H0
            if signs[0] and signs[1] and not mods & SHIFT:           # corners keep the proportions (Shift lets go)
                f = max(nw / W0, nh / H0)
                nw, nh = W0 * f, H0 * f
            c = QPointF(0 if centred or not signs[0] else fixed.x() + signs[0] * nw / 2, 0 if centred or not signs[1] else fixed.y() + signs[1] * nh / 2)
            wc = frame.map(c)
            x.update(cx=wc.x(), cy=wc.y(), sx=nw / w, sy=nh / h)
        self.changed.emit()

    def _release_xform(self, pt: QPointF, mods: int) -> None:
        if self._xform is None:                                       # (applied or cancelled from the keyboard in mid-drag)
            self._drop_drag()
            return
        pass

    # ------------------------------------------------------------------ clone and heal
    @Slot(bool)
    def setHealSpot(self, on: bool) -> None:
        self.heal_spot = bool(on)
        self.changed.emit()

    def _press_clone(self, pt: QPointF, mods: int, heal: bool = False) -> None:
        if mods & ALT:
            self._clone_src, self._clone_off = pt, None
            self.said.emit("Copying from here. Now paint where it should go.", False)
            self._refresh()
            return
        spot = heal and self.heal_spot
        if self._clone_src is None and not spot:
            self.said.emit("Alt-click where to copy from first.", True)
            return
        target = self._target()
        if target is None:
            return
        layer, which = target
        self._push("Heal" if heal else "Clone")
        if spot:
            off = (self.brush["size"] * 1.6, 0.0)
        else:
            if self._clone_off is None:
                self._clone_off = (self._clone_src.x() - pt.x(), self._clone_src.y() - pt.y())
            off = self._clone_off
        # (whole pixels: the source half a pixel away looks the same, and only a whole-pixel offset can be drawn patch
        # by patch; a fractional one, as an Alt-click nearly always gives, worked out the whole picture every frame)
        off = (float(round(off[0])), float(round(off[1])))
        stroke = ez.new_image(self.doc.w, self.doc.h)
        painter = QPainter(stroke)
        painter.setOpacity(self.brush["flow"])
        d = {"kind": "clone", "heal": heal, "spot": spot, "layer": layer, "which": which, "base": QImage(layer[which]), "off": off,
             "stroke": stroke, "painter": painter, "dab": self._dab_image(True), "last": (pt.x(), pt.y()), "carry": 0.0, "erase": False}
        if which == "image" and all(float(v).is_integer() for v in off):
            d["patch"] = lambda r, d=d: self._clone_patch(d, r)
        self._stamp(d, pt.x(), pt.y())
        self._drag = d
        self._live = (layer["id"], lambda img, d=d: self._clone_result(d, False))

    def _press_heal(self, pt: QPointF, mods: int) -> None:
        self._press_clone(pt, mods, heal=True)

    def _move_clone(self, pt: QPointF, mods: int) -> None:
        self._stroke_to(self._drag, pt.x(), pt.y())

    def _shifted_base(self, d: dict, off) -> QImage:
        src = ez.new_image(self.doc.w, self.doc.h)
        p = QPainter(src)
        p.drawImage(QPointF(-off[0], -off[1]), d["base"])
        p.end()
        return src

    def _clone_result(self, d: dict, final: bool) -> QImage:
        off = d["off"]
        if final and d["spot"] and d.get("box") is not None:         # spot healing: find the best nearby patch to borrow
            box = d["box"]
            rgba = ez.image_to_array(d["base"])
            sx, sy = ez.best_spot_source(rgba, box.center().x(), box.center().y(), max(box.width(), box.height()))
            off = (sx - box.center().x(), sy - box.center().y())
        src = self._shifted_base(d, off)
        if final and d["heal"] and d.get("box") is not None:
            pad = int(self.brush["size"])
            r = d["box"].toAlignedRect().adjusted(-pad, -pad, pad, pad).intersected(QRect(0, 0, self.doc.w, self.doc.h))
            if r.width() > 2 and r.height() > 2:
                dst = ez.image_to_array(d["base"].copy(r)).astype(np.float32)
                sa = ez.image_to_array(src.copy(r)).astype(np.float32)
                healed = ez.heal_patch(dst, sa, self.brush["size"] / 3)
                healed[..., 3] = np.maximum(dst[..., 3], sa[..., 3])
                p = QPainter(src)
                p.setCompositionMode(ez.CM.CompositionMode_Source)
                p.drawImage(r.topLeft(), ez.array_to_image((healed + 0.5).astype(np.uint8)))
                p.end()
        p = QPainter(src)
        p.setCompositionMode(ez.CM.CompositionMode_DestinationIn)
        p.drawImage(0, 0, d["stroke"])
        p.end()
        return self._merge(d["base"] if final else d["base"], src, False, self.opacity)

    def _release_clone(self, pt: QPointF, mods: int) -> None:
        d = self._drag
        self._stroke_to(d, pt.x(), pt.y())
        d["painter"].end()
        d["layer"][d["which"]] = self._clone_result(d, True)
        self.doc.touch(d["layer"])

    # ------------------------------------------------------------------ editing points
    def _node_ref(self):
        if not self._node_sel:
            return None
        sid, si, ni = self._node_sel
        shape = next((s for l in self.doc.layers for s in l.get("shapes", []) if s.get("id") == sid), None)
        try:
            return shape["subs"][si]["nodes"][ni]
        except (TypeError, KeyError, IndexError):
            return None

    def _as_path(self, s: dict) -> bool:
        """Rectangles, ellipses, stars and lines become paths the first time their points are edited."""
        if s["type"] == "path":
            return True
        if s["type"] == "text":
            self.said.emit("Text is edited as text. To change its letters' shapes, use Arrange › Convert to Outlines first.", True)
            return False
        subs = ez.path_to_subs(ez.shape_path(s))
        if s["type"] == "line":
            subs = [{"nodes": [{"x": s["x1"], "y": s["y1"]}, {"x": s["x2"], "y": s["y2"]}], "closed": False}]
        for k in ("x", "y", "w", "h", "radius", "rot", "points", "inner", "x1", "y1", "x2", "y2"):
            s.pop(k, None)
        s.update(type="path", subs=subs)
        return True

    def _press_nodes(self, pt: QPointF, mods: int) -> None:
        slack = 7 / max(0.05, self.zoom)
        shapes = self._picked_shapes()
        s = shapes[0] if len(shapes) == 1 else None
        if s is not None and s["type"] == "path":
            for si, sub in enumerate(s["subs"]):                     # a handle first, then a point
                for ni, nd in enumerate(sub["nodes"]):
                    for side in ("i", "o"):
                        if f"{side}x" in nd and math.hypot(pt.x() - nd[f"{side}x"], pt.y() - nd[f"{side}y"]) <= slack:
                            self._push("Edit points")
                            self._node_sel = (s["id"], si, ni)
                            self._drag = {"kind": "nodehandle", "side": side, "shape": s, "start": pt}
                            return
            for si, sub in enumerate(s["subs"]):
                for ni, nd in enumerate(sub["nodes"]):
                    if math.hypot(pt.x() - nd["x"], pt.y() - nd["y"]) <= slack:
                        self._push("Edit points")
                        self._node_sel = (s["id"], si, ni)
                        self._drag = {"kind": "node", "shape": s, "start": pt, "orig": dict(nd)}
                        self.changed.emit()
                        return
            hit = self._segment_at(s, pt, slack)
            if hit is not None:                                      # a click on the line adds a point there
                self._push("Add point")
                si, ni, t = hit
                self._split(s, si, ni, t)
                self._node_sel = (s["id"], si, ni + 1)
                self._touch_shapes([s])
                self._refresh()
                return
        hit = self._shape_at(pt)
        if hit:
            if hit[1]["type"] != "path":
                self._push("Edit points")
                if not self._as_path(hit[1]):
                    self._unpush()
                    return
                self._touch_shapes([hit[1]])
            self._picked = [hit[1]["id"]]
            self.doc.active = hit[0]["id"]
            self._node_sel = None
        else:
            self._picked, self._node_sel = [], None
        self._refresh()

    def _segment_at(self, s: dict, pt: QPointF, slack: float):
        best = None
        for si, sub in enumerate(s["subs"]):
            nodes = sub["nodes"]
            pairs = list(range(len(nodes) - 1)) + ([len(nodes) - 1] if sub.get("closed") and len(nodes) > 1 else [])
            for ni in pairs:
                a, b = nodes[ni], nodes[(ni + 1) % len(nodes)]
                for k in range(1, 40):
                    t = k / 40
                    q = self._bez(a, b, t)
                    dist = math.hypot(q[0] - pt.x(), q[1] - pt.y())
                    if dist <= slack and (best is None or dist < best[0]):
                        best = (dist, si, ni, t)
        return best[1:] if best else None

    @staticmethod
    def _bez(a: dict, b: dict, t: float):
        p0 = (a["x"], a["y"])
        p1 = (a.get("ox", a["x"]), a.get("oy", a["y"]))
        p2 = (b.get("ix", b["x"]), b.get("iy", b["y"]))
        p3 = (b["x"], b["y"])
        u = 1 - t
        return tuple(u ** 3 * p0[i] + 3 * u * u * t * p1[i] + 3 * u * t * t * p2[i] + t ** 3 * p3[i] for i in (0, 1))

    def _split(self, s: dict, si: int, ni: int, t: float) -> None:
        """Split the curve after point ni at t (de Casteljau), so the shape doesn't change."""
        nodes = s["subs"][si]["nodes"]
        a, b = nodes[ni], nodes[(ni + 1) % len(nodes)]
        p0, p1 = (a["x"], a["y"]), (a.get("ox", a["x"]), a.get("oy", a["y"]))
        p2, p3 = (b.get("ix", b["x"]), b.get("iy", b["y"])), (b["x"], b["y"])

        def lerp(m, n):
            return (m[0] + (n[0] - m[0]) * t, m[1] + (n[1] - m[1]) * t)
        q0, q1, q2 = lerp(p0, p1), lerp(p1, p2), lerp(p2, p3)
        r0, r1 = lerp(q0, q1), lerp(q1, q2)
        m = lerp(r0, r1)
        curved = "ox" in a or "ix" in b
        new = {"x": m[0], "y": m[1]}
        if curved:
            a["ox"], a["oy"] = q0
            new.update(ix=r0[0], iy=r0[1], ox=r1[0], oy=r1[1])
            b["ix"], b["iy"] = q2
        nodes.insert(ni + 1, new)

    def _move_node(self, pt: QPointF, mods: int) -> None:
        d = self._drag
        nd, o = self._node_ref(), d["orig"]
        if nd is None:
            return
        dx, dy = pt.x() - d["start"].x(), pt.y() - d["start"].y()
        for kx, ky in (("x", "y"), ("ix", "iy"), ("ox", "oy")):
            if kx in o:
                nd[kx], nd[ky] = o[kx] + dx, o[ky] + dy
        self._touch_shapes([d["shape"]])

    def _move_nodehandle(self, pt: QPointF, mods: int) -> None:
        d = self._drag
        nd = self._node_ref()
        if nd is None:
            return
        side, other = d["side"], "o" if d["side"] == "i" else "i"
        nd[f"{side}x"], nd[f"{side}y"] = pt.x(), pt.y()
        if not mods & ALT and not nd.get("corner") and f"{other}x" in nd:   # smooth points keep their handles in line
            length = math.hypot(nd[f"{other}x"] - nd["x"], nd[f"{other}y"] - nd["y"])
            vx, vy = nd["x"] - pt.x(), nd["y"] - pt.y()
            n = math.hypot(vx, vy) or 1
            nd[f"{other}x"], nd[f"{other}y"] = nd["x"] + vx / n * length, nd["y"] + vy / n * length
        if mods & ALT:
            nd["corner"] = True
        self._touch_shapes([d["shape"]])

    def _release_node(self, pt: QPointF, mods: int) -> None:
        pass

    _release_nodehandle = _release_node

    @Slot()
    def deleteNode(self) -> None:
        if not self._node_sel:
            return
        sid, si, ni = self._node_sel
        s = next((x for x in self._picked_shapes() if x["id"] == sid), None)
        if s is None or len(s["subs"][si]["nodes"]) <= 2:
            self.said.emit("A path needs at least two points.", True)
            return
        self._push("Delete point")
        s["subs"][si]["nodes"].pop(ni)
        self._node_sel = None
        self._touch_shapes([s])
        self._refresh()

    @Slot()
    def toggleSmooth(self) -> None:
        """A smooth point gets handles in line; a corner point loses them."""
        nd = self._node_ref()
        if nd is None:
            return
        sid, si, ni = self._node_sel
        s = next(x for x in self._picked_shapes() if x["id"] == sid)
        self._push("Point type")
        if "ix" in nd or "ox" in nd:
            for k in ("ix", "iy", "ox", "oy", "corner"):
                nd.pop(k, None)
        else:
            nodes = s["subs"][si]["nodes"]
            prev, nxt = nodes[(ni - 1) % len(nodes)], nodes[(ni + 1) % len(nodes)]
            vx, vy = nxt["x"] - prev["x"], nxt["y"] - prev["y"]
            n = math.hypot(vx, vy) or 1
            k = min(math.hypot(nxt["x"] - nd["x"], nxt["y"] - nd["y"]), math.hypot(prev["x"] - nd["x"], prev["y"] - nd["y"])) / 3
            nd.update(ix=nd["x"] - vx / n * k, iy=nd["y"] - vy / n * k, ox=nd["x"] + vx / n * k, oy=nd["y"] + vy / n * k)
            nd.pop("corner", None)
        self._touch_shapes([s])
        self._refresh()

    @Slot()
    def outline(self) -> None:
        """Convert to Outlines: text (and any shape) becomes a path whose points can be edited."""
        shapes = self._picked_shapes()
        if not shapes:
            return
        self._push("Convert to outlines")
        for s in shapes:
            path = ez.shape_path(s)
            for k in [k for k in s if k not in ("id", "fill", "stroke", "width", "opacity", "fill2", "gangle", "gkind")]:
                s.pop(k)
            s.update(type="path", subs=ez.path_to_subs(path))
        self._touch_shapes(shapes)
        self._refresh()

    # ------------------------------------------------------------------ curves
    @Slot(str, "QVariantList")
    def setCurve(self, channel: str, points) -> None:
        """One channel's curve (rgb, r, g or b) on a Curves adjustment layer: points as [x, y], both 0..1."""
        l = self.doc.layer() if self.doc else None
        if not l or l.get("adjust") != "curves" or channel not in ("rgb", "r", "g", "b"):
            return
        points = points.toVariant() if hasattr(points, "toVariant") else points
        pts = []
        for p in points if isinstance(points, (list, tuple)) else []:
            try:                                          # (a point that isn't two numbers is passed over)
                p = list(p) if not isinstance(p, dict) else [p.get("x", 0), p.get("y", 0)]
                x, y = float(p[0]), float(p[1])
            except (TypeError, ValueError, IndexError):
                continue
            if math.isfinite(x) and math.isfinite(y):
                pts.append([max(0.0, min(1.0, x)), max(0.0, min(1.0, y))])
        if len(pts) < 2:
            return
        pts.sort()
        # a new dict of curves each time (never changed in place: the undo step holds the one from before)
        params = l.setdefault("params", {})
        curves = json.loads(json.dumps(params.get("curves") or ez.ADJUST_DEFAULTS["curves"]["curves"]))
        curves[channel] = pts
        params["curves"] = curves
        self.doc.touch(l)
        self._refresh()

    @Slot(str, str, result="QVariantList")
    def histogram(self, channel: str, stage: str):
        """64 bars for the tone histogram behind Curves and above an adjustment's sliders. channel: "rgb" (lightness),
        "r", "g" or "b". stage "in": what the active adjustment layer is given (the layers below it); "out": the picture
        as it now is. Kept until the picture changes, so a slider being dragged asks as often as it likes."""
        if not self.doc:
            return []
        l = self.doc.layer()
        upto = self.doc.index(l["id"]) if stage == "in" and l and l["kind"] == "adjust" else None
        key = (id(self.doc), self.doc.version, upto)
        kept = getattr(self, "_hist", None)
        if kept is None or kept[0] != key:
            try:
                kept = (key, self.doc.histogram(upto))
            except Exception:                                          # noqa: BLE001  (a picture mid-change: no bars this time)
                return []
            self._hist = kept
        return kept[1].get({"rgb": "l"}.get(channel, channel), kept[1]["l"])

    @Slot(str, result="QVariantList")
    def curveSamples(self, channel: str):
        """64 points along the curve, for drawing it."""
        l = self.doc.layer() if self.doc else None
        pts = ((l.get("params") or {}).get("curves") or ez.ADJUST_DEFAULTS["curves"]["curves"]).get(channel) if l else None
        lut = ez.curve_lut(pts or [[0, 0], [1, 1]])
        return [float(lut[int(i * 255 / 63)]) for i in range(64)]


    # ================================================================== round four
    # ------------------------------------------------------------------ layer groups
    def _siblings(self, layer: dict) -> list:
        g = layer.get("group")
        return [l for l in self.doc.layers if l.get("group") == g]

    def _subtree(self, layer: dict) -> list:
        """A layer, or a group with everything in it, in list order."""
        if layer["kind"] != "group":
            return [layer]
        a, b = more.span(self.doc.layers, layer["id"])
        return self.doc.layers[a:b + 1]

    def _place_above(self, items: list, ref: dict, group) -> None:
        """Take items out and put them just above ref (a layer, or a whole group), in `group`."""
        ids = {l["id"] for l in items}
        rest = [l for l in self.doc.layers if l["id"] not in ids]
        top = more.span(rest, ref["id"])[1] if ref["kind"] == "group" else next(i for i, l in enumerate(rest) if l["id"] == ref["id"])
        items[-1]["group"] = group
        self.doc.layers = more.normalize(rest[:top + 1] + items + rest[top + 1:])

    def _place_below(self, items: list, ref: dict, group) -> None:
        ids = {l["id"] for l in items}
        rest = [l for l in self.doc.layers if l["id"] not in ids]
        first = more.span(rest, ref["id"])[0] if ref["kind"] == "group" else next(i for i, l in enumerate(rest) if l["id"] == ref["id"])
        items[-1]["group"] = group
        self.doc.layers = more.normalize(rest[:first] + items + rest[first:])

    @Slot()
    def groupLayer(self) -> None:
        """Ctrl+G: put the active layer (or group) in a new group of its own, where it was."""
        if not self.doc:
            return
        l = self.doc.layer()
        self._push("Group")
        g = ez.new_layer("group", f"Folder {self._count('group')}")
        g["group"] = l.get("group")
        items = self._subtree(l)
        at = self.doc.index(items[-1]["id"])
        self.doc.layers.insert(at + 1, g)
        l["group"] = g["id"]
        self.doc.layers = more.normalize(self.doc.layers)
        self.doc.active = g["id"]
        self.doc.touch()
        self._refresh()

    @Slot()
    def ungroup(self) -> None:
        """Ctrl+Shift+G: the group goes; what was in it stays where it was."""
        l = self.doc.layer() if self.doc else None
        if not l or l["kind"] != "group":
            return
        if len(self.doc.layers) <= 1:                              # an empty group that is all there is
            self.said.emit("A picture needs at least one layer.", True)
            return
        self._push("Ungroup")
        for x in self.doc.layers:
            if x.get("group") == l["id"]:
                x["group"] = l.get("group")
        kids = [x for x in self._subtree(l) if x is not l]
        self.doc.layers = more.normalize([x for x in self.doc.layers if x is not l])
        self.doc.active = kids[-1]["id"] if kids else self.doc.layers[-1]["id"]
        self.doc.touch()
        self._refresh()

    @Slot(str)
    def toggleOpen(self, ident: str) -> None:
        l = self.doc.layer(ident) if self.doc else None
        if l and l["kind"] == "group":
            l["open"] = not l.get("open", True)
            self.changed.emit()

    # ------------------------------------------------------------------ layer styles
    @Slot()
    def markFx(self) -> None:
        if self.doc:
            self._push("Layer style")

    @Slot(str, str, "QVariant")
    def setFx(self, key: str, prop: str, value) -> None:
        """One setting of one style of the active layer (call markFx first for one undo step per change)."""
        l = self.doc.layer() if self.doc else None
        if not l or key not in more.STYLES or l["kind"] == "adjust":
            return
        if hasattr(value, "toVariant"):
            value = value.toVariant()
        cur = more.STYLES[key]
        if prop not in cur or prop == "name":
            return
        if prop in more.COLOURS:
            if not isinstance(value, str) or not QColor(value).isValid():
                return
            value = _hex(QColor(value))
        elif prop in more.SWITCHES:
            value = bool(value)
        elif prop in more.CHOICES:
            allowed = more.FX_BLENDS if prop.endswith("blend") else tuple(more.FX_GRADIENTS) if prop == "gradient" else more.CHOICES[prop]
            if value not in allowed:
                return
        else:
            value = _f(value, -3600.0, 3600.0)
            if value is None:
                return
        import time as _time
        mark = (l["id"], key, prop)
        last = getattr(self, "_fx_mark", None)
        if not last or last[0] != mark or _time.monotonic() - last[1] > 1.5 or prop in more.SWITCHES + more.COLOURS + tuple(more.CHOICES):
            self._push("Layer style")                               # one undo step for a whole drag of one slider
        self._fx_mark = (mark, _time.monotonic())
        fx = l.setdefault("fx", {})
        st = fx.setdefault(key, {})
        st[prop] = value
        if prop != "on" and not st.get("on"):
            st["on"] = True                                     # changing a style's setting turns it on
        self.doc.touch(l)
        self._refresh()

    @Slot()
    def clearFx(self) -> None:
        l = self.doc.layer() if self.doc else None
        if l and l.get("fx"):
            self._push("Clear styles")
            l.pop("fx", None)
            self.doc.touch(l)
            self._refresh()

    @Slot()
    def copyStyle(self) -> None:
        """Copy Layer Style: the active layer's styles, to put on others (Paste Layer Style)."""
        l = self.doc.layer() if self.doc else None
        if not l or not more.has_fx(l):
            self.said.emit("This layer has no style to copy.", True)
            return
        self._fx_copied = json.loads(json.dumps(l.get("fx") or {}))
        self.said.emit("Copied the layer's style.", False)
        self._refresh()

    @Slot()
    def pasteStyle(self) -> None:
        """Paste Layer Style: the copied styles on the active layer, in place of its own."""
        fx = getattr(self, "_fx_copied", None)
        l = self.doc.layer() if self.doc else None
        if not fx or not l or l["kind"] == "adjust":
            return
        self._push("Paste layer style")
        l["fx"] = json.loads(json.dumps(fx))
        self.doc.touch(l)
        self._refresh()

    @Slot(str)
    def applyStylePreset(self, key: str) -> None:
        """A look to start from (more.PRESETS): its styles in place of the layer's."""
        l = self.doc.layer() if self.doc else None
        if not l or l["kind"] == "adjust" or key not in more.PRESETS:
            return
        self._push("Layer style")
        l["fx"] = json.loads(json.dumps(more.PRESETS[key][1]))
        self.doc.touch(l)
        self._refresh()

    styleCopied = Property(bool, lambda self: bool(getattr(self, "_fx_copied", None)), notify=changed)
    stylePresets = Property("QVariantList", lambda self: [{"id": k, "name": v[0]} for k, v in more.PRESETS.items()], constant=True)
    fxBlends = Property("QVariantList", lambda self: [[b, eu_blend_name(b)] for b in more.FX_BLENDS], constant=True)
    fxGradients = Property("QVariantList", lambda self: [{"id": k, "name": v[0], "stops": [[t, c] for t, c in v[1]]} for k, v in more.FX_GRADIENTS.items()],
                           constant=True)

    @Property("QVariantMap", notify=changed)
    def styles(self):
        if not self.doc:
            return {}
        l = self.doc.layer()
        return {k: dict(more.style_of(l, k), name=v["name"]) for k, v in more.STYLES.items()}

    # ------------------------------------------------------------------ smart objects
    @Slot()
    def convertToSmart(self) -> None:
        """The active pixel or shape layer becomes a smart object: its pixels kept as they are, so it can be made
        smaller and bigger again, turned and filtered without losing anything."""
        l = self.doc.layer() if self.doc else None
        if not l or l["kind"] not in ("pixel", "vector"):
            self.said.emit("Pixel and shape layers can become smart objects.", True)
            return
        img = self.doc.layer_image(dict(l, mask=None))
        a = ez.alpha_of(img)
        ys, xs = np.nonzero(a > 0)
        if not len(xs):
            self.said.emit("There's nothing on that layer yet.", True)
            return
        self._push("Smart object")
        box = QRect(int(xs.min()), int(ys.min()), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1))
        src = img.copy(box)
        l.pop("image", None)
        l.pop("shapes", None)
        l.update(kind="smart", source=src, place=more.smart_place(src, box.x(), box.y()), sfilters=[])
        self._picked = []
        self.doc.touch(l)
        self._refresh()

    @Slot(str)
    def placeFile(self, path: str) -> None:
        """Bring a picture in as a smart object, fitted inside the canvas."""
        if not self.doc:
            return
        try:                                                         # read as Open reads it: any file Easel opens, checked the same way
            img = ez.open_any(path.replace("file://", "")).flattened()
        except (OSError, ValueError) as err:
            self.said.emit(f"Couldn't place “{Path(path).name}”: {getattr(err, 'strerror', None) or err}", True)
            return
        drop.place(self, [(Path(path).stem, img.convertToFormat(ez.FMT))])

    @Slot("QStringList")
    def addPictures(self, paths: list) -> None:
        """Files dropped on the picture that's open: a layer each."""
        drop.add_pictures(self, list(paths))

    @Slot(int)
    def dragOut(self, ticket: int) -> None:
        drop.drag_out(self, ticket)

    @Slot()
    def copyWhole(self) -> None:
        drop.copy_whole(self)

    @Slot(str)
    def openDropped(self, path: str) -> None:
        drop.open_dropped(self, path)

    @Slot(int)
    def toggleSmartFilter(self, k: int) -> None:
        l = self.doc.layer() if self.doc else None
        if l and l["kind"] == "smart" and 0 <= k < len(l.get("sfilters") or []):
            self._push("Smart filter")
            l["sfilters"][k]["on"] = not l["sfilters"][k].get("on", True)
            self.doc.touch(l)
            self._refresh()

    @Slot(int)
    def removeSmartFilter(self, k: int) -> None:
        l = self.doc.layer() if self.doc else None
        if l and l["kind"] == "smart" and 0 <= k < len(l.get("sfilters") or []):
            self._push("Remove filter")
            l["sfilters"].pop(k)
            self.doc.touch(l)
            self._refresh()

    @Slot(int, float)
    def setSmartFilter(self, k: int, amount: float) -> None:
        l = self.doc.layer() if self.doc else None
        if l and l["kind"] == "smart" and 0 <= k < len(l.get("sfilters") or []) and _f(amount, 0.0, 1.0) is not None:
            self._push_drag("Smart filter", ("sfilter", l["id"], k))
            l["sfilters"][k]["amount"] = max(0.0, min(1.0, float(amount)))
            self.doc.touch(l)
            self._refresh()

    # ------------------------------------------------------------------ the effect brushes and liquify
    @Slot(str, "QVariant")
    def setRetouch(self, key: str, value) -> None:
        if key in ("strength", "liquifyStrength", "smudge"):
            value = _f(value, 0.0, 1.0)
            if value is None:
                return
        elif not isinstance(value, str):
            return
        if key == "mode" and value in ("dodge", "burn", "sponge", "soften", "sharpen"):
            self.retouch = value
        elif key == "range" and value in ("shadows", "mid", "highlights"):
            self.retouch_range = value
        elif key == "strength":
            self.retouch_strength = max(0.02, min(1.0, float(value)))
        elif key == "liquify" and value in more.LIQUIFY:
            self.liquify_mode = value
        elif key == "liquifyStrength":
            self.liquify_strength = max(0.05, min(1.0, float(value)))
        elif key == "smudge":
            self.smudge_strength = max(0.05, min(1.0, float(value)))
        self.changed.emit()

    def _pixels_target(self, what: str):
        target = self._target()
        if target is None or target[1] != "image":
            l = self.doc.layer()
            if not l["locked"] and l["kind"] not in ("group", "smart"):
                self.said.emit(f"The {what} works on pixel layers. Pick one (or rasterise this one).", True)
            return None
        return target[0]

    def _press_dodge(self, pt: QPointF, mods: int) -> None:
        layer = self._pixels_target(TOOL_NAMES["dodge"].lower())
        if layer is None:
            return
        self._push({"dodge": "Dodge", "burn": "Burn", "sponge": "Sponge", "soften": "Soften", "sharpen": "Sharpen"}[self.retouch])
        stroke = ez.new_image(self.doc.w, self.doc.h)
        painter = QPainter(stroke)
        painter.setOpacity(self.brush["flow"])
        base = layer["image"]
        effect = more.effect_of(base, self.retouch, self.retouch_strength, self.retouch_range)
        d = {"kind": "dodge", "layer": layer, "which": "image", "stroke": stroke, "painter": painter, "erase": False, "dab": self._dab_image(True),
             "last": (pt.x(), pt.y()), "carry": 0.0, "base": base, "effect": effect}
        d["patch"] = lambda r, d=d: self._dodge_patch(d, r)
        self._stamp(d, pt.x(), pt.y())
        self._drag = d
        self._live = (layer["id"], lambda img, d=d: self._retouched(d))

    def _retouched(self, d: dict) -> QImage:
        out = d["base"].copy()
        top = d["effect"].copy()
        p = QPainter(top)
        p.setCompositionMode(ez.CM.CompositionMode_DestinationIn)
        p.drawImage(0, 0, self._clip(d["stroke"]))
        p.end()
        p = QPainter(out)
        p.setCompositionMode(ez.CM.CompositionMode_SourceAtop)
        p.drawImage(0, 0, top)
        p.end()
        return out

    def _move_dodge(self, pt: QPointF, mods: int) -> None:
        self._stroke_to(self._drag, pt.x(), pt.y())

    def _release_dodge(self, pt: QPointF, mods: int) -> None:
        d = self._drag
        self._stroke_to(d, pt.x(), pt.y())
        d["painter"].end()
        d["layer"]["image"] = more.blend_by(d["base"], d["effect"], d["stroke"], self.doc.selection)
        self.doc.touch(d["layer"])

    def _press_smudge(self, pt: QPointF, mods: int) -> None:
        layer = self._pixels_target("smudge brush")
        if layer is None:
            return
        self._push("Smudge")
        arr = more._arr(layer["image"])
        sel = (self.doc.selection_alpha().astype(np.float32) / 255) if self.doc.selection is not None else None
        d = {"kind": "smudge", "layer": layer, "arr": arr, "spot": more.soft_spot(self.brush["size"] / 2, self.brush["hardness"]), "carried": None,
             "last": (pt.x(), pt.y()), "sel": sel, "img": layer["image"]}
        d["carried"] = more.smudge_dab(arr, None, pt.x(), pt.y(), d["spot"], self.smudge_strength, sel)
        d["which"] = "image"
        d["patch"] = lambda r, d=d: more._img(d["arr"][r.y():r.y() + r.height(), r.x():r.x() + r.width()])
        d["new"] = QRectF(pt.x(), pt.y(), 0, 0).adjusted(-self.brush["size"], -self.brush["size"], self.brush["size"], self.brush["size"])
        self._drag = d
        self._live = (layer["id"], lambda img, d=d: more._img(d["arr"]))    # (the whole layer, only when the whole picture is asked for)

    def _move_smudge(self, pt: QPointF, mods: int) -> None:
        d = self._drag
        lx, ly = d["last"]
        step = max(1.0, self.brush["size"] * 0.08)
        dist = math.hypot(pt.x() - lx, pt.y() - ly)
        n = int(dist // step)
        for i in range(1, n + 1):
            t = i * step / dist
            d["carried"] = more.smudge_dab(d["arr"], d["carried"], lx + (pt.x() - lx) * t, ly + (pt.y() - ly) * t, d["spot"], self.smudge_strength, d["sel"])
        if n:
            pad = self.brush["size"] / 2 + 3
            touched = QRectF(QPointF(lx, ly), QPointF(pt.x(), pt.y())).normalized().adjusted(-pad, -pad, pad, pad)
            d["new"] = d["new"].united(touched) if d.get("new") is not None else touched
            d["last"] = (lx + (pt.x() - lx) * n * step / dist, ly + (pt.y() - ly) * n * step / dist)


    def _release_smudge(self, pt: QPointF, mods: int) -> None:
        self._move_smudge(pt, mods)
        d = self._drag
        d["layer"]["image"] = more._img(d["arr"])
        self.doc.touch(d["layer"])

    def _press_liquify(self, pt: QPointF, mods: int) -> None:
        layer = self._pixels_target("liquify brush")
        if layer is None:
            return
        self._push("Liquify")
        # (kept as bytes: 4 a pixel, not 16 — a 48-megapixel layer held nearly 2 GB while being liquified)
        src = more._arr8(layer["image"])
        lq = getattr(self, "_lq", None)
        if not lq or lq["layer"] is not layer or lq["shape"] != src.shape[:2] or lq.get("v") != layer.get("v"):
            lq = {"layer": layer, "src": src, "dx": np.zeros(src.shape[:2], np.float32), "dy": np.zeros(src.shape[:2], np.float32), "shape": src.shape[:2]}
            self._lq = lq                                           # strokes one after another warp the same original: restore can go all the way back
        d = {"kind": "liquify", "layer": layer, "lq": lq, "out": lq.get("out", src.copy()), "last": (pt.x(), pt.y()), "img": layer["image"],
             "sel": self.doc.selection_alpha() if self.doc.selection is not None else None}
        d["which"], d["new"] = "image", None
        d["patch"] = lambda r, d=d: more._img(d["out"][r.y():r.y() + r.height(), r.x():r.x() + r.width()])
        self._drag = d
        self._liquify_at(d, pt.x(), pt.y(), 0.0, 0.0)
        self._live = (layer["id"], lambda img, d=d: more._img(d["out"]))    # (the whole layer, only when the whole picture is asked for)

    def _liquify_at(self, d: dict, x: float, y: float, vx: float, vy: float) -> None:
        lq = d["lq"]
        r = max(2.0, self.brush["size"] / 2)
        if self.liquify_mode == "push" and abs(vx) + abs(vy) < 1e-6:
            return
        box = more.liquify_step(lq["dx"], lq["dy"], self.liquify_mode, x, y, vx, vy, r, self.liquify_strength)
        if box is None:
            return
        x0, y0, x1, y1 = box                                       # what moved can pull from a little further
        pad = int(r)
        box = (max(0, x0 - pad), max(0, y0 - pad), min(lq["shape"][1], x1 + pad), min(lq["shape"][0], y1 + pad))
        more.warp_region(lq["src"], lq["dx"], lq["dy"], box, d["out"])
        if d["sel"] is not None:
            bx0, by0, bx1, by1 = box
            a = d["sel"][by0:by1, bx0:bx1, None].astype(np.float32) / 255
            d["out"][by0:by1, bx0:bx1] = np.clip(lq["src"][by0:by1, bx0:bx1] * (1 - a) + d["out"][by0:by1, bx0:bx1] * a + 0.5, 0, 255)
        touched = QRectF(box[0], box[1], box[2] - box[0], box[3] - box[1])
        d["new"] = d["new"].united(touched) if d.get("new") is not None else touched

    def _move_liquify(self, pt: QPointF, mods: int) -> None:
        d = self._drag
        lx, ly = d["last"]
        step = max(1.0, self.brush["size"] * 0.1)
        dist = math.hypot(pt.x() - lx, pt.y() - ly)
        n = max(1, int(dist // step)) if self.liquify_mode == "push" else 1
        if self.liquify_mode == "push" and dist < 0.5:
            return
        for i in range(1, n + 1):
            t = i / n
            x, y = lx + (pt.x() - lx) * t, ly + (pt.y() - ly) * t
            self._liquify_at(d, x, y, (pt.x() - lx) / n, (pt.y() - ly) / n)
        d["last"] = (pt.x(), pt.y())

    def _release_liquify(self, pt: QPointF, mods: int) -> None:
        d = self._drag
        if self.liquify_mode != "push":
            self._liquify_at(d, pt.x(), pt.y(), 0, 0)
        d["layer"]["image"] = more._img(d["out"])
        self.doc.touch(d["layer"])
        d["lq"]["out"], d["lq"]["v"] = d["out"], d["layer"].get("v")

    # ------------------------------------------------------------------ guides, rulers and snapping
    @Slot(str, float)
    def addGuide(self, axis: str, at: float) -> None:
        at = _f(at, -100000.0, 100000.0)
        if not self.doc or axis not in ("x", "y") or at is None:
            return
        self._push("Guide")
        self.doc.guides.append({"axis": axis, "at": round(float(at), 1)})
        self._guide_live = None
        self._refresh()

    @Slot(int, float)
    def moveGuide(self, k: int, at: float) -> None:
        at = _f(at, -100000.0, 100000.0)
        if self.doc and 0 <= k < len(self.doc.guides) and at is not None:
            self._push("Move guide")
            self.doc.guides[k]["at"] = round(float(at), 1)
            self._guide_live = None
            self._refresh()

    @Slot(int)
    def removeGuide(self, k: int) -> None:
        if self.doc and 0 <= k < len(self.doc.guides):
            self._push("Remove guide")
            self.doc.guides.pop(k)
            self._guide_live = None
            self._refresh()

    @Slot()
    def clearGuides(self) -> None:
        if self.doc and self.doc.guides:
            self._push("Clear guides")
            self.doc.guides = []
            self._refresh()

    def guide_at(self, x: float, y: float, slack: float) -> int:
        best, bd = -1, slack
        for k, g in enumerate(self.doc.guides if self.doc else []):
            d = abs((x if g["axis"] == "x" else y) - g["at"])
            if d <= bd:
                best, bd = k, d
        return best

    def set_guide_live(self, live) -> None:
        self._guide_live = live
        self.painted.emit()

    @Slot(bool)
    def setSnap(self, on: bool) -> None:
        self.snap = bool(on)
        self._save_prefs()
        self.changed.emit()

    rulersToggled = Signal()

    @Slot(bool)
    def setRulers(self, on: bool) -> None:
        self.rulers = bool(on)
        self._save_prefs()
        self.changed.emit()
        self.rulersToggled.emit()
        self.painted.emit()

    def _snap_targets(self) -> tuple:
        xs = [0.0, self.doc.w / 2, float(self.doc.w)] + [g["at"] for g in self.doc.guides if g["axis"] == "x"]
        ys = [0.0, self.doc.h / 2, float(self.doc.h)] + [g["at"] for g in self.doc.guides if g["axis"] == "y"]
        return xs, ys

    def _snap_point(self, pt: QPointF) -> QPointF:
        if not self.snap or not self.doc:
            return pt
        xs, ys = self._snap_targets()
        within = 7 / max(0.05, self.zoom)
        return QPointF(more.snap_value(pt.x(), xs, within)[0], more.snap_value(pt.y(), ys, within)[0])

    def _snap_box(self, box: QRectF, dx: float, dy: float) -> tuple:
        """A moving box's delta, nudged so an edge or its middle lands on a guide or the canvas's edges and middle."""
        if not self.snap or box is None or box.isEmpty():
            return dx, dy
        xs, ys = self._snap_targets()
        within = 7 / max(0.05, self.zoom)
        sx, sy = more.snap_box(box.x() + dx, box.y() + dy, box.width(), box.height(), xs, ys, within)
        return dx + sx, dy + sy

    def _content_box(self, layer: dict) -> QRectF:
        img = self.doc.layer_image(dict(layer, mask=None)) if layer["kind"] != "adjust" else None
        if img is None:
            return QRectF()
        a = ez.alpha_of(img)
        ys, xs = np.nonzero(a > 0)
        if not len(xs):
            return QRectF()
        return QRectF(float(xs.min()), float(ys.min()), float(xs.max() - xs.min() + 1), float(ys.max() - ys.min() + 1))

    guides = Property("QVariantList", lambda self: [dict(g) for g in self.doc.guides] if self.doc else [], notify=changed)
    snapOn = Property(bool, lambda self: self.snap, notify=changed)
    rulersOn = Property(bool, lambda self: self.rulers, notify=changed)
    retouchMode = Property(str, lambda self: self.retouch, notify=changed)
    retouchRange = Property(str, lambda self: self.retouch_range, notify=changed)
    retouchStrength = Property(float, lambda self: self.retouch_strength, notify=changed)
    liquifyMode = Property(str, lambda self: self.liquify_mode, notify=changed)
    liquifyStrength = Property(float, lambda self: self.liquify_strength, notify=changed)
    smudgeStrength = Property(float, lambda self: self.smudge_strength, notify=changed)
    liquifyModes = Property("QVariantList", lambda self: [[k, v] for k, v in more.LIQUIFY.items()], constant=True)


def zipfile_error():
    import zipfile
    return zipfile.BadZipFile


# ------------------------------------------------------------------------------------------- pictures for the panels
class EaselThumbs(QQuickImageProvider):
    """image://easel/layer/<id>/<version>: a small picture of one layer, for the Layers panel."""

    def __init__(self, easel: Easel):
        super().__init__(QQuickImageProvider.ImageType.Image)
        self.easel = easel

    def requestImage(self, ident, size, requested):
        doc = self.easel.doc
        parts = ident.split("/")
        side = 96
        out = QImage(side, side, ez.FMT)
        out.fill(Qt.GlobalColor.transparent)
        if doc is None or len(parts) < 2:
            return out
        layer = doc.layer(parts[1]) if parts[0] in ("layer", "mask") else None
        if layer is None or doc.index(parts[1]) < 0:
            return out
        if parts[0] == "mask" and layer.get("mask") is not None:
            img = ez.array_to_image(np.repeat(ez.alpha_of(layer["mask"])[..., None], 4, axis=2) | np.array([0, 0, 0, 255], np.uint8))
        elif layer["kind"] == "adjust":
            return out
        else:
            img = doc.layer_image(dict(layer, mask=None))
        thumb = img.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        p = QPainter(out)
        x, y = (side - thumb.width()) // 2, (side - thumb.height()) // 2
        tile = 8
        for ty in range(0, thumb.height(), tile):                    # a checkerboard where it's see-through
            for tx in range(0, thumb.width(), tile):
                p.fillRect(x + tx, y + ty, tile, tile, QColor("#DADDE3") if (tx // tile + ty // tile) % 2 else QColor("#F5F6F8"))
        p.drawImage(x, y, thumb)
        p.end()
        return out


# ------------------------------------------------------------------------------------------- the canvas
class EaselView(QQuickPaintedItem):
    """Draws the picture (zoomed and panned), the checkerboard behind it, and what tools show over it; turns the
    pointer into document pixels for Easel."""
    zoomChanged = Signal()
    backendChanged = Signal()
    menuWanted = Signal(float, float, bool)                          # a right click: where (in the view), and whether a colour could be picked there

    def __init__(self, parent=None):
        super().__init__(parent)
        self._easel = None
        self._zoom, self._ox, self._oy = 1.0, 0.0, 0.0
        self._pads = (0.0, 0.0, 0.0, 0.0)                         # room the islands take: left, top, right, bottom
        self._img = QImage()
        self._frame = None                                         # (the rectangle of the picture self._img covers, k)
        self._fitted = False
        self._pan = None
        self._space = False
        self._ants = 0
        self.setAcceptedMouseButtons(Qt.MouseButton.LeftButton | Qt.MouseButton.RightButton | Qt.MouseButton.MiddleButton)
        self.setAcceptHoverEvents(True)
        self.setActiveFocusOnTab(True)
        self._tick = QTimer(self)
        self._tick.setInterval(160)
        self._tick.timeout.connect(self._march)
        self._tile = self._checker()
        self.widthChanged.connect(self._refit)
        self.heightChanged.connect(self._refit)

    @staticmethod
    def _checker() -> QPixmap:
        pm = QPixmap(16, 16)
        pm.fill(QColor("#F5F6F8"))
        p = QPainter(pm)
        p.fillRect(0, 0, 8, 8, QColor("#DADDE3"))
        p.fillRect(8, 8, 8, 8, QColor("#DADDE3"))
        p.end()
        return pm

    def _get_backend(self):
        return self._easel

    def _set_backend(self, easel):
        if easel is self._easel:
            return
        self._easel = easel
        if easel is not None:
            easel.painted.connect(self._repaint)
            easel.overlaid.connect(self._outline_moved)
            easel.changed.connect(self._changed)
            easel.rulersToggled.connect(lambda: self.fit() if not getattr(self, "_user_zoom", False) else self._all())
        self._fitted = False
        self._repaint()
        self.backendChanged.emit()

    backend = Property(QObject, _get_backend, _set_backend, notify=backendChanged)

    @Slot(float, float, float, float)
    def setPads(self, left: float, top: float, right: float, bottom: float):
        """Where the islands sit, so fitting the picture keeps it clear of them."""
        left, top, right, bottom = (max(0.0, min(4000.0, float(v))) if isinstance(v, (int, float)) and math.isfinite(v) else 0.0 for v in (left, top, right, bottom))
        if (left, top, right, bottom) != self._pads:
            self._pads = (left, top, right, bottom)
            if not getattr(self, "_user_zoom", False):
                self._fitted = False
                if not self._img.isNull():
                    self.fit()
    zoom = Property(float, lambda self: self._zoom, notify=zoomChanged)

    def _changed(self):
        doc = self._easel.doc if self._easel else None
        key = (id(doc), doc.w if doc else 0, doc.h if doc else 0)
        if key != getattr(self, "_doc_key", None):
            self._doc_key = key
            self._fitted = False
            self._repaint()
        if self._easel and self._easel.doc and self._easel.doc.selection is not None:
            if not self._tick.isActive():
                self._tick.start()
        else:
            self._tick.stop()

    def _march(self):
        self._ants = (self._ants + 1) % 8
        self._all()

    def _repaint(self):
        """The picture changed. It's made again when the canvas is next drawn, once a frame however many times it
        changed in between (a fast pointer gives several moves a frame)."""
        self._stale = True
        if self._img.isNull() or not self._fitted:
            self._fresh()
            if not self._fitted and not self._img.isNull():
                self.fit()
        # a brush stroke: only the patch its new dabs touched is drawn again (with the brush's outline), not the
        # whole canvas, so painting on a big picture keeps up with the pointer
        d = self._easel._drag if self._easel else None
        if d and (d.get("kind") == "brush" or d.get("patch") is not None) and (d.get("parts") is not None or d.get("patchy")) and d.get("new") is not None and self._fitted:
            self.update(self._on_canvas(d["new"]).united(self._outline_rect()))
            return
        self._all()

    def _all(self) -> None:
        """Draw the whole canvas again. Said with its rectangle: a bare update() only asks for the item to be looked
        at, and after a part of it was drawn (the brush's outline following the pointer) the rest was left as it was,
        so Undo from the keyboard showed nothing until the pointer crossed the picture."""
        self.update(QRect(0, 0, max(1, int(math.ceil(self.width()))), max(1, int(math.ceil(self.height())))))

    def _on_canvas(self, r: QRectF) -> QRect:
        """A rectangle of the picture (its pixels) where it shows on the canvas, with a pixel's slack."""
        z = self._zoom
        return QRectF(self._ox + r.x() * z, self._oy + r.y() * z, r.width() * z, r.height() * z).toAlignedRect().adjusted(-2, -2, 2, 2)

    def _outline_rect(self) -> QRect:
        """Where the brush's outline is now (empty when it isn't showing)."""
        e = self._easel
        if not e or not e.doc or e._hover is None or e.tool not in ("brush", "eraser", "clone", "heal", "dodge", "smudge", "liquify"):
            return QRect()
        r = max(1.5, e.brush["size"] * self._zoom / 2) + 3
        x, y = self._ox + e._hover.x() * self._zoom, self._oy + e._hover.y() * self._zoom
        return QRectF(x - r, y - r, r * 2, r * 2).toAlignedRect()

    def _outline_moved(self):
        """Only the brush's outline moved: where it was and where it is are drawn again."""
        now = self._outline_rect()
        was = getattr(self, "_outline_was", QRect())
        self._outline_was = now
        area = now.united(was) if not was.isEmpty() else now
        if area.isEmpty():
            self._all()
        else:
            self.update(area)

    def _visible(self) -> QRectF:
        """The part of the picture on the canvas now, in the picture's pixels."""
        z = max(1e-6, self._zoom)
        return QRectF(-self._ox / z, -self._oy / z, self.width() / z, self.height() / z)

    def _fresh(self):
        """The canvas's picture made again: only the window that shows (and a margin), at the size it shows."""
        self._stale = False
        e = self._easel
        if not e or not e.doc:
            self._img, self._frame = QImage(), None
            return
        self._img, rect, k = e.render_view(self._visible(), self._zoom)
        self._frame = (QRect(rect), k)

    def _covered(self) -> bool:
        """Does the picture in hand still cover what shows, at the sharpness it needs? (A pan inside the margin, or a
        zoom that doesn't cross a sharpness step, is drawn from it as it is.)"""
        e = self._easel
        fr = getattr(self, "_frame", None)
        if fr is None or not e or not e.doc:
            return False
        rect, k = fr
        if k != e.mip():
            return False
        v = self._visible().intersected(QRectF(0, 0, e.doc.w, e.doc.h))
        return v.isEmpty() or QRectF(rect).adjusted(-0.5, -0.5, 0.5, 0.5).contains(v)

    def _refit(self):
        if not self._fitted_by_user():
            self._fitted = False
            if not self._img.isNull():
                self.fit()

    def _fitted_by_user(self) -> bool:
        return getattr(self, "_user_zoom", False)

    @Slot()
    def fit(self):
        if not self._easel or not self._easel.doc or self.width() < 10:
            return
        doc = self._easel.doc
        l, t, r, b = self._pads
        if self._easel.rulers:                                        # room for the rulers too
            l, t = l + self.RULER, t + self.RULER
        room_w, room_h = max(50, self.width() - l - r - 40), max(50, self.height() - t - b - 40)
        z = min(room_w / doc.w, room_h / doc.h, 1.0 if max(doc.w, doc.h) > 400 else 4.0)
        self._set_zoom(max(0.02, z), center=False)
        self._ox = l + 20 + (room_w - doc.w * self._zoom) / 2
        self._oy = t + 20 + (room_h - doc.h * self._zoom) / 2
        self._all()
        self._fitted = True
        self._user_zoom = False

    @Slot(float)
    def setZoom(self, z: float):
        self._user_zoom = True
        self._set_zoom(z, center=False, around=QPointF(self.width() / 2, self.height() / 2))

    @Slot()
    def actualSize(self):
        self.setZoom(1.0)

    def _keep(self) -> None:
        """The picture never leaves the canvas altogether: however far it's scrolled or dragged, a strip of it stays
        in sight (it could be wheeled away into nowhere, with only Fit to bring it back)."""
        doc = self._easel.doc if self._easel else None
        if doc is None:
            return
        z, w, h = self._zoom, max(1.0, self.width()), max(1.0, self.height())
        strip = 48.0
        if not (math.isfinite(self._ox) and math.isfinite(self._oy)):
            self._ox, self._oy = (w - doc.w * z) / 2, (h - doc.h * z) / 2
        self._ox = max(min(strip, w / 2) - doc.w * z, min(w - min(strip, w / 2), self._ox))
        self._oy = max(min(strip, h / 2) - doc.h * z, min(h - min(strip, h / 2), self._oy))

    def _set_zoom(self, z: float, center: bool = False, around: QPointF = None):
        if not isinstance(z, (int, float)) or not math.isfinite(z) or not self._easel or not self._easel.doc:
            return
        if around is not None and not (math.isfinite(around.x()) and math.isfinite(around.y())):
            around = QPointF(self.width() / 2, self.height() / 2)
        z = max(0.02, min(64.0, float(z)))
        doc = self._easel.doc
        if center:
            self._ox = (self.width() - doc.w * z) / 2
            self._oy = (self.height() - doc.h * z) / 2
        elif around is not None:
            dx, dy = (around.x() - self._ox) / self._zoom, (around.y() - self._oy) / self._zoom
            self._ox, self._oy = around.x() - dx * z, around.y() - dy * z
        self._zoom = z
        self._keep()
        if self._easel:
            was = self._easel.mip()
            self._easel.zoom = z
            if self._easel.mip() != was:                              # zoomed far enough to need a sharper (or coarser) picture
                self._stale = True
        self.zoomChanged.emit()
        self._all()

    def _doc_point(self, pos) -> QPointF:
        return QPointF((pos.x() - self._ox) / self._zoom, (pos.y() - self._oy) / self._zoom)

    @Slot(bool)
    def setSpace(self, down: bool):
        self._space = down
        self.setCursor(QCursor(Qt.CursorShape.OpenHandCursor if down else self._tool_cursor()))

    def _tool_cursor(self):
        tool = self._easel.tool if self._easel else ""
        return {"hand": Qt.CursorShape.OpenHandCursor, "move": Qt.CursorShape.SizeAllCursor, "text": Qt.CursorShape.IBeamCursor,
                "pointer": Qt.CursorShape.ArrowCursor, "nodes": Qt.CursorShape.ArrowCursor, "transform": Qt.CursorShape.SizeAllCursor}.get(tool, Qt.CursorShape.CrossCursor)

    @staticmethod
    def _mods(event) -> int:
        m = event.modifiers()
        return (SHIFT if m & Qt.KeyboardModifier.ShiftModifier else 0) | (ALT if m & Qt.KeyboardModifier.AltModifier else 0) | (CTRL if m & Qt.KeyboardModifier.ControlModifier else 0)

    def event(self, ev):
        """A drawing tablet: its pressure goes to the brush; the pen draws like the mouse does."""
        t = ev.type()
        if t in (QEvent.Type.TabletPress, QEvent.Type.TabletMove, QEvent.Type.TabletRelease) and self._easel:
            self._easel.setPressure(ev.pressure() if t != QEvent.Type.TabletRelease else 1.0)
            pt = self._doc_point(ev.position())
            if t == QEvent.Type.TabletPress:
                self.forceActiveFocus()
                self._easel.press(pt.x(), pt.y(), 2 if ev.button() == Qt.MouseButton.RightButton else 1, self._mods(ev))
            elif t == QEvent.Type.TabletMove:
                self._easel.move(pt.x(), pt.y(), self._mods(ev))
                self._easel.hover(pt.x(), pt.y())
            else:
                self._easel.release(pt.x(), pt.y(), self._mods(ev))
            ev.accept()
            return True
        return super().event(ev)

    def mousePressEvent(self, event):
        self.forceActiveFocus()
        e = self._easel
        if not e or not e.doc:
            return
        try:                                                          # a mouse (not a pen): full strength, whatever the pen last pressed
            kind = event.pointingDevice().type()
        except (AttributeError, RuntimeError):
            kind = None
        if kind not in (QInputDevice.DeviceType.Stylus, QInputDevice.DeviceType.Airbrush):
            e._pressure, e._pen_now = 1.0, False
        tool = e.tool
        if event.button() == Qt.MouseButton.MiddleButton or self._space or tool == "hand":
            self._pan = (event.position(), self._ox, self._oy)
            self.setCursor(QCursor(Qt.CursorShape.ClosedHandCursor))
            return
        if tool == "zoom":
            self._user_zoom = True
            self._set_zoom(self._zoom * (0.5 if self._mods(event) & ALT or event.button() == Qt.MouseButton.RightButton else 2.0), around=event.position())
            return
        axis = self._in_ruler(event.position())
        if axis and event.button() == Qt.MouseButton.LeftButton:     # pull a guide out of the ruler
            self._ruler_drag = axis
            return
        pt = self._doc_point(event.position())
        if event.button() == Qt.MouseButton.RightButton:              # the canvas's menu: new layers, the colour here…
            self._menu_at = (pt.x(), pt.y())
            self.menuWanted.emit(event.position().x(), event.position().y(), tool in ("brush", "eraser", "fill", "gradient", "picker"))
            return
        e.press(pt.x(), pt.y(), 1, self._mods(event))

    @Slot()
    def pickColourAtMenu(self) -> None:
        """The canvas menu's Pick This Colour: the colour where it was right-clicked."""
        e, at = self._easel, getattr(self, "_menu_at", None)
        if e and e.doc and at:
            e.press(at[0], at[1], 2, 0)
            e.release(at[0], at[1], 0) if hasattr(e, "release") else None

    def mouseMoveEvent(self, event):
        if getattr(self, "_ruler_drag", ""):
            pt = self._doc_point(event.position())
            self._easel.set_guide_live((self._ruler_drag, pt.x() if self._ruler_drag == "x" else pt.y(), None))
            return
        if self._pan is not None:
            start, ox, oy = self._pan
            self._ox, self._oy = ox + event.position().x() - start.x(), oy + event.position().y() - start.y()
            self._keep()
            self._all()
            return
        if self._easel:
            pt = self._doc_point(event.position())
            self._easel.move(pt.x(), pt.y(), self._mods(event))
            self._easel.hover(pt.x(), pt.y())

    def mouseReleaseEvent(self, event):
        if getattr(self, "_ruler_drag", ""):
            axis, self._ruler_drag = self._ruler_drag, ""
            if self._in_ruler(event.position()):
                self._easel.set_guide_live(None)                      # let go over the ruler: no guide
            else:
                pt = self._doc_point(event.position())
                self._easel.addGuide(axis, pt.x() if axis == "x" else pt.y())
            return
        if self._pan is not None:
            self._pan = None
            self.setCursor(QCursor(Qt.CursorShape.OpenHandCursor if self._space or (self._easel and self._easel.tool == "hand") else self._tool_cursor()))
            return
        if event.button() == Qt.MouseButton.RightButton and (not self._easel or self._easel.tool != "zoom"):
            return                                                    # (a right click opened the menu: nothing was pressed)
        if self._easel:
            pt = self._doc_point(event.position())
            self._easel.release(pt.x(), pt.y(), self._mods(event))

    def mouseDoubleClickEvent(self, event):
        if self._easel:
            pt = self._doc_point(event.position())
            self._easel.doubleClick(pt.x(), pt.y())

    def hoverMoveEvent(self, event):
        if self._easel:
            pt = self._doc_point(event.position())
            self._easel.hover(pt.x(), pt.y())
            self.setCursor(QCursor(Qt.CursorShape.OpenHandCursor if self._space else self._tool_cursor()))

    def hoverLeaveEvent(self, event):
        if self._easel:
            self._easel.hover(-1e6, -1e6)

    def wheelEvent(self, event):
        if not self._easel or not self._easel.doc:
            return
        d = event.angleDelta()
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._user_zoom = True
            self._set_zoom(self._zoom * (1.15 if d.y() > 0 else 1 / 1.15), around=event.position())
        else:
            dx, dy = (d.y(), d.x()) if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else (d.x(), d.y())
            self._ox += max(-4000, min(4000, dx)) / 2
            self._oy += max(-4000, min(4000, dy)) / 2
            self._keep()
            self._all()

    KEYS = {Qt.Key.Key_B: "brush", Qt.Key.Key_E: "eraser", Qt.Key.Key_M: "select", Qt.Key.Key_L: "lasso", Qt.Key.Key_W: "wand", Qt.Key.Key_G: "gradient",
            Qt.Key.Key_K: "fill", Qt.Key.Key_I: "picker", Qt.Key.Key_T: "text", Qt.Key.Key_C: "crop", Qt.Key.Key_H: "hand", Qt.Key.Key_Z: "zoom",
            Qt.Key.Key_P: "pen", Qt.Key.Key_U: "rect", Qt.Key.Key_O: "ellipse", Qt.Key.Key_S: "clone", Qt.Key.Key_J: "heal", Qt.Key.Key_A: "nodes"}

    def keyPressEvent(self, event):
        """Single keys for tools (only while the canvas has the keyboard, so typing in a box is never taken)."""
        e = self._easel
        if not e or not e.doc or event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier):
            event.ignore()
            return
        k = event.key()
        if k == Qt.Key.Key_Space and not event.isAutoRepeat():
            self.setSpace(True)
        elif k == Qt.Key.Key_V:
            e.setTool("move" if e.persona == "pixel" else "pointer")
        elif k in self.KEYS and self.KEYS[k] in (PIXEL_TOOLS if e.persona == "pixel" else VECTOR_TOOLS):
            e.setTool(self.KEYS[k])
        elif k == Qt.Key.Key_Q:
            e.quickMask()
        elif k == Qt.Key.Key_X:
            e.swapColours()
        elif k == Qt.Key.Key_D:
            e.setColour("fg", "#000000")
            e.setColour("bg", "#FFFFFF")
        elif k == Qt.Key.Key_BracketLeft:
            e.setBrush("size", e.brush["size"] / 1.25)
        elif k == Qt.Key.Key_BracketRight:
            e.setBrush("size", e.brush["size"] * 1.25)
        elif k in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            e.deleteKey()
        elif k == Qt.Key.Key_Escape:
            e.escape()
        elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if e.transforming:
                e.applyTransform()
            elif e.penActive:
                e.finishPen()
            elif e.cropping:
                e.applyCrop()
        elif k in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down):
            step = 10 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
            e.nudge({Qt.Key.Key_Left: -step, Qt.Key.Key_Right: step}.get(k, 0), {Qt.Key.Key_Up: -step, Qt.Key.Key_Down: step}.get(k, 0))
        elif Qt.Key.Key_0 <= k <= Qt.Key.Key_9 and e.tool in ("brush", "eraser"):
            n = k - Qt.Key.Key_0
            e.setBrush("opacity", 1.0 if n == 0 else n / 10)
        else:
            event.ignore()
            return
        event.accept()

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self.setSpace(False)
        event.ignore()

    # -------------------------------------------------------------- drawing
    def paint(self, p: QPainter):
        e = self._easel
        if e and e.doc:
            self._keep()                                              # (the canvas may have been resized since)
            e.setViewport(self._visible(), self._zoom)
        if getattr(self, "_stale", False) or not self._covered():
            self._fresh()
        if not e or not e.doc or self._img.isNull():
            return
        doc = e.doc
        z = self._zoom
        target = QRectF(self._ox, self._oy, doc.w * z, doc.h * z)
        rect, k = self._frame
        p.save()
        p.fillRect(target.adjusted(2, 4, 2, 4), QColor(0, 0, 0, 50))  # a soft shadow under the canvas
        p.setBrushOrigin(target.topLeft())
        p.fillRect(target, QBrush(self._tile))
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, z < 2)
        # the window it has, where it goes (its last k×k blocks can run past the picture's edge: only the picture's part)
        p.drawImage(QRectF(self._ox + rect.x() * z, self._oy + rect.y() * z, rect.width() * z, rect.height() * z), self._img,
                    QRectF(0, 0, rect.width() / k, rect.height() / k))
        p.restore()
        if z >= 10:                                                   # the pixel grid, close up
            p.save()
            p.setPen(QPen(QColor(128, 128, 128, 70), 0))
            vis = target.intersected(QRectF(0, 0, self.width(), self.height()))
            x0 = int((vis.left() - self._ox) / z)
            x1 = int((vis.right() - self._ox) / z) + 1
            y0 = int((vis.top() - self._oy) / z)
            y1 = int((vis.bottom() - self._oy) / z) + 1
            for x in range(x0, x1 + 1):
                p.drawLine(QPointF(self._ox + x * z, vis.top()), QPointF(self._ox + x * z, vis.bottom()))
            for y in range(y0, y1 + 1):
                p.drawLine(QPointF(vis.left(), self._oy + y * z), QPointF(vis.right(), self._oy + y * z))
            p.restore()
        ov = e.overlay()
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = QTransform().translate(self._ox, self._oy).scale(z, z)

        def ants(path: QPainterPath):
            mapped = t.map(path)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor("#FFFFFF"), 1))
            p.drawPath(mapped)
            pen = QPen(QColor("#000000"), 1)
            pen.setDashPattern([4, 4])
            pen.setDashOffset(self._ants)
            p.setPen(pen)
            p.drawPath(mapped)
        if ov.get("quick") is not None:
            p.save()
            p.setOpacity(0.45)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, z < 2)
            p.drawImage(target, ov["quick"])
            p.restore()
        if not ov["selection"].isEmpty():
            ants(ov["selection"])
        if ov["rect"] is not None:
            kind, r = ov["rect"]
            path = QPainterPath()
            path.addEllipse(r) if kind == "ellipsesel" else path.addRect(r)
            ants(path)
        if ov["lasso"]:
            path = QPainterPath()
            path.addPolygon(QPolygonF(ov["lasso"]))
            ants(path)
        if ov["line"] is not None:
            a, b = t.map(ov["line"][0]), t.map(ov["line"][1])
            p.setPen(QPen(QColor("#FFFFFF"), 3))
            p.drawLine(a, b)
            p.setPen(QPen(QColor("#2B6CF0"), 1.5))
            p.drawLine(a, b)
            for q in (a, b):
                p.setBrush(QColor("#FFFFFF"))
                p.drawEllipse(q, 4, 4)
        accent = QColor("#2B9DF0")
        for box in ov["boxes"]:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(accent, 1))
            p.drawRect(t.mapRect(box))
        if ov["handles"] is not None and e.tool == "pointer":
            box = t.mapRect(ov["handles"])
            c = box.center()
            pts = [box.topLeft(), QPointF(c.x(), box.top()), box.topRight(), QPointF(box.right(), c.y()), box.bottomRight(),
                   QPointF(c.x(), box.bottom()), box.bottomLeft(), QPointF(box.left(), c.y())]
            p.setPen(QPen(accent, 1))
            p.drawLine(QPointF(c.x(), box.top()), QPointF(c.x(), box.top() - 28))
            p.setBrush(QColor("#FFFFFF"))
            for q in pts:
                p.drawRect(QRectF(q.x() - 4, q.y() - 4, 8, 8))
            p.drawEllipse(QPointF(c.x(), box.top() - 28), 5, 5)
        for nd in ov["nodes"]:
            q = t.map(QPointF(nd["x"], nd["y"]))
            p.setPen(QPen(accent, 1))
            for hx, hy in (("ix", "iy"), ("ox", "oy")):
                if hx in nd:
                    hq = t.map(QPointF(nd[hx], nd[hy]))
                    p.drawLine(q, hq)
                    p.setBrush(accent)
                    p.drawEllipse(hq, 3, 3)
            p.setBrush(QColor("#FFFFFF"))
            p.drawRect(QRectF(q.x() - 3.5, q.y() - 3.5, 7, 7))
        if ov["crop"] is not None:
            r = t.mapRect(ov["crop"])
            outside = QPainterPath()
            outside.addRect(QRectF(self._ox, self._oy, doc.w * z, doc.h * z))
            inner = QPainterPath()
            inner.addRect(r)
            p.fillPath(outside.subtracted(inner), QColor(0, 0, 0, 130))
            p.setPen(QPen(QColor("#FFFFFF"), 1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(r)
            p.setPen(QPen(QColor(255, 255, 255, 90), 1))
            for i in (1, 2):
                p.drawLine(QPointF(r.left() + r.width() * i / 3, r.top()), QPointF(r.left() + r.width() * i / 3, r.bottom()))
                p.drawLine(QPointF(r.left(), r.top() + r.height() * i / 3), QPointF(r.right(), r.top() + r.height() * i / 3))
        if ov.get("mirror"):                                          # where painting is mirrored
            mx, my = ov["mirror"]
            pen = QPen(QColor(255, 255, 255, 150), 1)
            pen.setDashPattern([2, 4])
            p.setPen(pen)
            if mx is not None:
                p.drawLine(t.map(QPointF(mx, 0)), t.map(QPointF(mx, doc.h)))
            if my is not None:
                p.drawLine(t.map(QPointF(0, my)), t.map(QPointF(doc.w, my)))
        if ov.get("xform"):
            hp = {k: t.map(v) for k, v in ov["xform"].items()}
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(accent, 1.5))
            p.drawPolygon(QPolygonF([hp[k] for k in ("tl", "tr", "br", "bl")]))
            p.drawLine(hp["t"], hp["rot"])
            p.setBrush(QColor("#FFFFFF"))
            for k in HANDLES:
                p.drawRect(QRectF(hp[k].x() - 4, hp[k].y() - 4, 8, 8))
            p.drawEllipse(hp["rot"], 5, 5)
        if ov.get("source") is not None:
            q = t.map(ov["source"])
            p.setBrush(Qt.BrushStyle.NoBrush)
            for col, w in ((QColor(0, 0, 0, 170), 3), (QColor("#FFFFFF"), 1.2)):
                p.setPen(QPen(col, w))
                p.drawLine(QPointF(q.x() - 9, q.y()), QPointF(q.x() + 9, q.y()))
                p.drawLine(QPointF(q.x(), q.y() - 9), QPointF(q.x(), q.y() + 9))
        if ov.get("nodesel") is not None:
            q = t.map(ov["nodesel"])
            p.setPen(QPen(accent, 1))
            p.setBrush(accent)
            p.drawRect(QRectF(q.x() - 4.5, q.y() - 4.5, 9, 9))
        if ov["brush"] is not None:
            pt, size = ov["brush"]
            q = t.map(pt)
            r = max(1.5, size * z / 2)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(0, 0, 0, 160), 1))
            p.drawEllipse(q, r, r)
            p.setPen(QPen(QColor(255, 255, 255, 200), 1))
            p.drawEllipse(q, r + 1, r + 1)
        self._paint_guides(p, ov, z)
        p.restore()
        if e.rulers:
            self._paint_rulers(p, z)

    RULER = 20

    def _paint_guides(self, p: QPainter, ov: dict, z: float) -> None:
        live = ov.get("guideLive")
        guides = [g for k, g in enumerate(ov.get("guides") or []) if not (live and live[2] == k)]
        if live:
            guides.append({"axis": live[0], "at": live[1], "live": True})
        for g in guides:
            pen = QPen(QColor("#00C8E8"), 1)
            if g.get("live"):
                pen.setDashPattern([5, 3])
            p.setPen(pen)
            left, top, right, bottom = self._pads                      # across the free area, not under the islands
            if g["axis"] == "x":
                x = self._ox + g["at"] * z
                p.drawLine(QPointF(x, top), QPointF(x, self.height() - bottom))
            else:
                y = self._oy + g["at"] * z
                p.drawLine(QPointF(left, y), QPointF(self.width() - right, y))

    def _ruler_step(self, z: float) -> float:
        for step in (1, 2, 5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000):
            if step * z >= 60:
                return step
        return 10000

    def _paint_rulers(self, p: QPainter, z: float) -> None:
        """Along the top and left of the canvas's free area (clear of the islands): pixels, numbered."""
        left, top, right, bottom = self._pads
        R = self.RULER
        p.save()
        dark = QColor(20, 22, 27, 215)
        p.fillRect(QRectF(left, top, self.width() - left - right, R), dark)
        p.fillRect(QRectF(left, top, R, self.height() - top - bottom), dark)
        step = self._ruler_step(z)
        f = p.font()
        f.setPixelSize(9)
        p.setFont(f)
        p.setPen(QPen(QColor(200, 205, 215), 1))
        x_from, x_to = (left + R - self._ox) / z, (self.width() - right - self._ox) / z
        k = math.floor(x_from / step) * step
        while k <= x_to:
            sx = self._ox + k * z
            if sx >= left + R:
                p.drawLine(QPointF(sx, top + R - 7), QPointF(sx, top + R))
                p.drawText(QPointF(sx + 3, top + 10), str(int(k)))
            for sub in range(1, 5):
                tx = sx + sub * step * z / 5
                if left + R <= tx <= self.width() - right:
                    p.drawLine(QPointF(tx, top + R - 3), QPointF(tx, top + R))
            k += step
        y_from, y_to = (top + R - self._oy) / z, (self.height() - bottom - self._oy) / z
        k = math.floor(y_from / step) * step
        while k <= y_to:
            sy = self._oy + k * z
            if sy >= top + R:
                p.drawLine(QPointF(left + R - 7, sy), QPointF(left + R, sy))
                p.save()
                p.translate(left + 10, sy + 3)
                p.rotate(90)
                p.drawText(QPointF(0, 0), str(int(k)))
                p.restore()
            for sub in range(1, 5):
                ty = sy + sub * step * z / 5
                if top + R <= ty <= self.height() - bottom:
                    p.drawLine(QPointF(left + R - 3, ty), QPointF(left + R, ty))
            k += step
        hv = self._easel._hover if self._easel else None
        if hv is not None:                                            # where the pointer is, on both rulers
            p.setPen(QPen(QColor("#00C8E8"), 1))
            p.drawLine(QPointF(self._ox + hv.x() * z, top), QPointF(self._ox + hv.x() * z, top + R))
            p.drawLine(QPointF(left, self._oy + hv.y() * z), QPointF(left + R, self._oy + hv.y() * z))
        p.restore()

    def _in_ruler(self, pos) -> str:
        """"y" over the top ruler (a guide across), "x" over the left one, "" elsewhere."""
        e = self._easel
        if not e or not e.rulers:
            return ""
        left, top, right, bottom = self._pads
        if top <= pos.y() < top + self.RULER and pos.x() >= left:
            return "y"
        if left <= pos.x() < left + self.RULER and pos.y() >= top:
            return "x"
        return ""
