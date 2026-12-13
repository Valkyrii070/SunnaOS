"""Animate: 2D animation for artists and storytellers (cartoons, anime, explainers, game sprites), frame by frame or
tweened, the way Adobe's Animate (Flash) and Toon Boom work, and easy to pick up: a start screen with sizes made for
what you're making and starter scenes that already move, Make It Move (a drawing given a ready-made motion in one
click), and a hint line that says what the tool in hand does.

Drawing: a brush that feels pen pressure (and tapers its ends with a mouse), with smoothing for steady lines; a paint
bucket that colours in spaces closed off by lines, the way cels are coloured (huginn_animate_fill); a pen for curves;
shapes, lines, words; an eyedropper; handles to size each way, turn and flip; zoom and pan.
Time: layers in folders, with opacity; keyframes as dots along each layer; frames chosen in a run to copy, paste,
move, clear, reverse or hold on twos; labels for story beats; sound layers with their waveform, heard as it plays and
mixed into the video; onion skin before and after; New Drawing, which steps on (by ones, twos, threes) and starts
an empty drawing, for frame-by-frame work.
Motion: Move tweens (along a motion path if one's drawn), Morph tweens (one drawing into another), easing from
steady to bounce and spring or a curve of your own; symbols: drawings with timelines of their own, placed as often as
wanted (a blink, a walk); a camera that pans, zooms and turns.
Out: video (MP4, WebM) with the sound, GIF, animated WebP and APNG, PNG frames, sprite sheets for games (with JSON
and a Godot SpriteFrames), animated SVG (huginn_animate_export).

The document and what any frame of it shows: huginn_animate_doc (its docstring has the file format). Saved as you
go, a moment after each change; undo goes back step by step."""
import contextlib
import copy
import hashlib
import itertools
import json
import math
import os
import stat
import threading
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QPointF, QRectF, QSettings, QStandardPaths, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtQuick import QQuickPaintedItem

import huginn_animate_doc as ad
import huginn_animate_export as ax
import huginn_animate_fill as af
import huginn_animate_lipsync as lip
import huginn_animate_starters as starters
import huginn_colour_panel
from huginn_animate_doc import (EASES, FORMAT, bounds, centred, clean, draw_shape, frame_image, hit, key_at, new_doc,  # noqa: F401
                                render, shape_matrix, shape_path, shapes_at, thin)

RECOVERY = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation) or Path.home() / ".local/share") / "huginn" / "flipbook-recovery"


def _stamp(path: str) -> tuple:
    try:
        st = os.stat(path)
        return (st.st_size, st.st_mtime_ns)
    except OSError:
        return (0, 0)


def _claim_file(folder: Path, stem: str, suffix: str) -> Path:
    """Atomically claim a unique file path with O_CREAT|O_EXCL so two windows can never take the same untitled name."""
    folder.mkdir(parents=True, exist_ok=True)
    n = 1
    while True:
        candidate = folder / (f"{stem}{suffix}" if n == 1 else f"{stem} {n}{suffix}")
        try:
            fd = os.open(str(candidate), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
            return candidate
        except FileExistsError:
            n += 1


def _try_open_lock(path: Path) -> tuple:
    """Non-blocking exclusive flock on hidden `.name.lock` beside `path`: ('ok', fd), ('busy', -1), or ('unsupported', -1)."""
    lock_path = path.with_name(f".{path.name}.lock")
    try:
        import fcntl
        fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    except (ImportError, OSError):
        return ("unsupported", -1)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return ("ok", fd)
    except BlockingIOError:
        os.close(fd)
        return ("busy", -1)
    except OSError:
        os.close(fd)
        return ("unsupported", -1)


def _local(path: str) -> str:
    """A file as QML gives it: a file:// URL decoded (spaces and all), anything else as it is."""
    path = path or ""
    return QUrl(path).toLocalFile() if path.startswith("file:") else path


TOOLS = {"select": "V", "brush": "B", "bucket": "K", "pen": "P", "rect": "R", "ellipse": "O", "line": "N", "text": "T", "eraser": "E",
         "picker": "I", "path": "M", "camera": "C", "hand": "H"}
DRAWS = ("brush", "bucket", "pen", "rect", "ellipse", "line", "text", "eraser", "path")
HINTS = {
    "select": "Click a drawing to choose it. Drag it to move; the corners size it, the sides stretch it, the knob turns it. Shift adds to the choice; double-click a symbol to go inside.",
    "brush": "Draw. A pen tablet's pressure thickens the line; Smoothing steadies a shaky hand. Alt-click takes a colour.",
    "bucket": "Click inside a space closed off by lines to colour it in (it goes under the lines). Click colour that's in to change it.",
    "pen": "Click for corners, drag for curves. Click the first point to close the shape, or press Enter to leave it open. Esc stops.",
    "rect": "Drag to draw a rectangle. Shift makes it square.",
    "ellipse": "Drag to draw an ellipse. Shift makes it round.",
    "line": "Drag to draw a straight line.",
    "text": "Click where the words go, type them, then press Enter.",
    "eraser": "Click or drag over a drawing to erase it.",
    "picker": "Click anything to take its colour for the fill. Shift-click takes it for the line.",
    "path": "Draw the way it should travel: the tween from this keyframe to the next follows it.",
    "camera": "Drag to move the camera, scroll to zoom it, Shift-drag to turn it. Each change makes a camera keyframe here.",
    "hand": "Drag to look around the stage. Ctrl and the scroll wheel zoom; Fit shows it all.",
}
PRESETS = [
    {"id": "fadein", "name": "Fade In", "about": "Appears gently"},
    {"id": "fadeout", "name": "Fade Out", "about": "Disappears gently"},
    {"id": "pop", "name": "Pop In", "about": "Grows in, overshoots, settles"},
    {"id": "slidein", "name": "Slide In", "about": "Arrives from the left"},
    {"id": "drop", "name": "Drop and Bounce", "about": "Falls in and bounces"},
    {"id": "squash", "name": "Hop", "about": "Squashes, jumps, stretches, lands"},
    {"id": "float", "name": "Float", "about": "Bobs up and down"},
    {"id": "pulse", "name": "Pulse", "about": "Swells and settles"},
    {"id": "spin", "name": "Spin", "about": "One whole turn"},
    {"id": "shake", "name": "Shake", "about": "A quick shudder"},
]
TIPS = 4                                                         # (how many first-run tips there are)
BEFORE, AFTER = QColor("#4C8DFF"), QColor("#FF9F43")             # onion skin: blue before, orange after (told apart without red and green)


def _strip(shapes: list) -> list:
    return [{k: v for k, v in s.items() if not k.startswith("_")} for s in copy.deepcopy(shapes)]


# ---------------------------------------------------------------------------------------------- the app
class Animate(QObject):
    changed = Signal()                                    # the document, the choice, the settings
    moved = Signal()                                      # the frame (and playing)
    painted = Signal()                                    # the stage needs drawing again
    said = Signal(str, bool)
    textAsked = Signal(str)                             # a text double-clicked on the stage: its words, to type again

    def __init__(self, demo: bool = False, target: str = ""):
        super().__init__()
        self._colours = huginn_colour_panel.Colours(self, demo)
        self._demo = demo
        self._doc = new_doc()
        self._path = None
        self._dirty = False
        self._frame, self._layer = 0, 0
        self._sym, self._scene_at = "", (0, 0)            # the symbol being edited ("" the scene), and where the scene was
        self._outer = []                                   # the symbols (and where in them) an inner one was entered from
        self._tool = "brush"
        self._fill, self._stroke, self._sw = "#43D9B8", "#1B1F24", 6.0
        self._smooth, self._taper, self._gap, self._fill_all = 3, True, "small", True
        self._sel = []
        self._range = None                                # frames chosen in a run: (layer index, first, last)
        self._clip = None                                 # frames copied: {"len", "keys"}
        self._lock_fd, self._opened_elsewhere, self._seen = -1, False, None
        self._opened_count = 0
        self._onion, self._before, self._after = False, 2, 2
        self._loop = True
        self._cam_view = False
        self._undo, self._redo = [], []
        self._next = 1
        self._play = QTimer(self)
        self._play.setTimerType(Qt.TimerType.PreciseTimer)
        self._play.timeout.connect(self._tick)
        self._autosave = QTimer(self, singleShot=True, interval=4000)      # saved as you go, a moment after each change
        self._autosave.timeout.connect(self.save)
        self._export = None                                # (kind, fraction) while exporting
        self._export_opts = {"bg": True, "scale": 1.0, "range": "all"}
        self._exportStep.connect(self._export_step)
        self._exported.connect(self._export_done)
        self._peaks = {}                                   # a sound file's loudness per frame, once read: {(file, fps): [...]}
        self._peak_stamp = {}                              # each file's size and time when its outline was read
        self._peaksReady.connect(self._peaks_ready)
        self._players = {}
        self._pics = {}                                    # symbols' pictures for the library: {id: (what it was made from, url)}
        self._lip = {"sound": "", "style": "", "map": {}, "busy": False}     # lip sync: the sound layer, cartoon|anime ("" by the mouth), shape → frame
        self._lipReady.connect(self._lip_ready)
        self._settings = QSettings("Huginn", "Animate")
        self._start = not demo and not (target and Path(target).is_file())
        self._tip = TIPS if demo else int(self._settings.value("tips", 0) or 0)
        if demo:
            self._doc = demo_doc()
            self._next = 100
            self._tool = "select"
        elif target and Path(target).is_file():
            self.open(target)

    # ------------------------------------------------------------------ the timeline being worked on
    doc = property(lambda self: self._doc)

    def _tl(self) -> dict:
        return self._doc["symbols"][self._sym] if self._sym and self._sym in self._doc.get("symbols", {}) else self._doc

    def _layers(self) -> list:
        return self._tl()["layers"]

    def _cur(self) -> dict:
        L = self._layers()
        self._layer = max(0, min(self._layer, len(L) - 1))
        return L[self._layer]

    def origin(self):
        """Where (0, 0) is on the stage: its middle inside a symbol (a symbol is drawn around its own middle)."""
        return (self._doc["w"] / 2, self._doc["h"] / 2) if self._sym else (0.0, 0.0)

    def lib(self) -> dict:
        return self._doc.get("symbols") or {}

    # ------------------------------------------------------------------ what the window reads
    frame = Property(int, lambda self: self._frame, notify=moved)
    playing = Property(bool, lambda self: self._play.isActive(), notify=moved)
    length = Property(int, lambda self: self._tl()["length"], notify=changed)
    sceneLength = Property(int, lambda self: self._doc["length"], notify=changed)
    fps = Property(int, lambda self: self._doc["fps"], notify=changed)
    step = Property(int, lambda self: self._doc.get("step", 1), notify=changed)
    stageW = Property(int, lambda self: self._doc["w"], notify=changed)
    stageH = Property(int, lambda self: self._doc["h"], notify=changed)
    background = Property(str, lambda self: self._doc["bg"], notify=changed)
    layer = Property(int, lambda self: self._layer, notify=changed)
    tool = Property(str, lambda self: self._tool, notify=changed)
    fill = Property(str, lambda self: self._fill, notify=changed)
    stroke = Property(str, lambda self: self._stroke, notify=changed)
    strokeWidth = Property(float, lambda self: self._sw, notify=changed)
    smoothing = Property(int, lambda self: self._smooth, notify=changed)
    taper = Property(bool, lambda self: self._taper, notify=changed)
    gap = Property(str, lambda self: self._gap, notify=changed)
    fillAll = Property(bool, lambda self: self._fill_all, notify=changed)
    onion = Property(bool, lambda self: self._onion, notify=changed)
    onionBefore = Property(int, lambda self: self._before, notify=changed)
    onionAfter = Property(int, lambda self: self._after, notify=changed)
    loop = Property(bool, lambda self: self._loop, notify=changed)
    camView = Property(bool, lambda self: self._cam_view, notify=changed)
    hasCamera = Property(bool, lambda self: ad.camera_layer(self._doc) is not None, notify=changed)
    camZoom = Property(float, lambda self: self.cam_here()["zoom"], notify=moved)
    selection = Property("QVariantList", lambda self: list(self._sel), notify=changed)
    canUndo = Property(bool, lambda self: bool(self._undo), notify=changed)
    canRedo = Property(bool, lambda self: bool(self._redo), notify=changed)
    opened = Property(int, lambda self: self._opened_count, notify=changed)     # another number: another animation is open
    title = Property(str, lambda self: (self._path.stem if self._path else "Untitled Animation"), notify=changed)
    openedElsewhere = Property(bool, lambda self: self._opened_elsewhere, notify=changed)
    exporting = Property(float, lambda self: self._export[1] if self._export else -1.0, notify=changed)
    exportOptions = Property("QVariantMap", lambda self: dict(self._export_opts), notify=changed)
    toolKeys = Property("QVariantMap", lambda self: dict(TOOLS), constant=True)
    eases = Property("QVariantList", lambda self: list(EASES), constant=True)
    presets = Property("QVariantList", lambda self: [dict(p) for p in PRESETS], constant=True)
    templates = Property("QVariantList", lambda self: [dict(t) for t in starters.TEMPLATES], constant=True)
    starterScenes = Property("QVariantList", lambda self: [dict(s) for s in starters.STARTERS], constant=True)
    showStart = Property(bool, lambda self: self._start, notify=changed)
    tipStep = Property(int, lambda self: self._tip, notify=changed)
    tips = Property(int, lambda self: TIPS, constant=True)
    hint = Property(str, lambda self: self._hint(), notify=changed)
    editing = Property("QVariantMap", lambda self: ({"sym": self._sym, "name": self._doc["symbols"][self._sym]["name"]} if self._sym else {}), notify=changed)

    def _range_view(self) -> dict:
        if not self._range:
            return {}
        i, a, b = self._range
        return {"layer": i, "from": a, "to": b}
    frameRange = Property("QVariantMap", _range_view, notify=changed)

    def _layers_view(self) -> list:
        L = self._layers()
        states = ad.layer_states(L)
        by = {la["id"]: la for la in L}
        out = []
        for i, la in enumerate(L):
            # every folder it's in, however deep (as layer_states walks them: the timeline stopped at 8 and the picture
            # didn't), each once (a ring of folders can't hold it up); indented no more than 8 steps
            depth, shown, p, seen = 0, True, la.get("parent", ""), set()
            while p and p in by and p not in seen:
                seen.add(p)
                depth += 1
                shown = shown and by[p].get("open", True)
                p = by[p].get("parent", "")
            depth = min(depth, 8)
            row = {"id": la["id"], "name": la["name"], "kind": la["kind"], "visible": la["visible"], "locked": la["locked"],
                   "opacity": la.get("opacity", 1.0), "current": i == self._layer, "depth": depth, "shown": shown, "open": la.get("open", True),
                   "dim": not states[la["id"]][0], "keys": [], "parent": la.get("parent", "")}
            for n, k in enumerate(la.get("keys", [])):
                end = la["keys"][n + 1]["frame"] - 1 if n + 1 < len(la["keys"]) else self._tl()["length"] - 1
                row["keys"].append({"frame": k["frame"], "end": max(k["frame"], end), "empty": not k["shapes"] and la["kind"] != "camera",
                                    "tween": k["tween"] if n + 1 < len(la["keys"]) else "", "ease": k.get("ease", "linear"),
                                    "label": k.get("label", ""), "path": bool(k.get("path"))})
            if la["kind"] == "sound":
                snd = la["sound"]
                row["sound"] = {"file": Path(snd["file"]).name, "start": snd["start"], "volume": snd["volume"]}
                row["peaks"] = self._peaks.get((snd["file"], self._doc["fps"]), [])
            out.append(row)
        return out
    layers = Property("QVariantList", _layers_view, notify=changed)

    def _here(self) -> dict:
        """The keyframe showing here in this layer; what the timeline's menu and the motion island act on."""
        la = self._cur()
        if la["kind"] not in ("art", "camera"):
            return {"kind": la["kind"], "isKey": False, "tween": "", "canTween": False, "first": False, "label": "", "ease": "linear"}
        k, nxt = key_at(la, self._frame)
        return {"kind": la["kind"], "isKey": k["frame"] == self._frame, "keyFrame": k["frame"], "tween": k["tween"] if nxt is not None else "",
                "ease": k.get("ease", "linear"), "curve": k.get("curve") or [0.25, 0.1, 0.25, 1.0], "label": k.get("label", ""),
                "canTween": nxt is not None, "first": k["frame"] == 0, "hasPath": bool(k.get("path")), "orient": bool(k.get("orient")),
                "nextFrame": nxt["frame"] if nxt is not None else -1, "empty": not k["shapes"]}
    here = Property("QVariantMap", _here, notify=moved)

    def _chosen_view(self) -> dict:
        ch = self.chosen_shapes()
        if not ch:
            return {}
        if len(ch) > 1:
            return {"count": len(ch), "kind": "many"}
        s = ch[0]
        out = {"count": 1, "kind": s["kind"], "opacity": s.get("opacity", 1.0), "flipX": s.get("sx", 1) < 0, "flipY": s.get("sy", 1) < 0}
        if s["kind"] == "symbol":
            sym = self.lib().get(s.get("sym"), {})
            out.update(sym=s.get("sym", ""), symName=sym.get("name", "?"), play=s.get("play", "loop"), first=s.get("first", 0), symLength=sym.get("length", 1))
        if s["kind"] == "text":
            out.update(text=s.get("text", ""), size=s.get("size", 72))
        return out
    chosen = Property("QVariantMap", _chosen_view, notify=changed)

    def _symbols_view(self) -> list:
        uses = {}
        for tl in [self._doc] + list(self.lib().values()):
            for la in tl["layers"]:
                for k in la.get("keys", []):
                    for s in k["shapes"]:
                        if s["kind"] == "symbol":
                            uses[s.get("sym")] = uses.get(s.get("sym"), 0) + 1
        return [{"id": sid, "name": sym["name"], "length": sym["length"], "uses": uses.get(sid, 0), "pic": self._symbol_pic(sid)}
                for sid, sym in self.lib().items()]
    symbols = Property("QVariantList", _symbols_view, notify=changed)

    # ------------------------------------------------------------------ lip sync
    def _mouth(self):
        """The mouth to lip-sync: the symbol chosen on this layer, or the only one on it. (layer index, shape) or (None, None)."""
        la = self._cur()
        if self._sym or la["kind"] != "art":
            return None, None
        here = [s for s in self._shapes_here() if s["kind"] == "symbol" and s.get("sym") in self.lib()]
        chosen = [s for s in here if s["id"] in self._sel]
        pick = chosen[0] if len(chosen) == 1 else here[0] if len(here) == 1 else None
        return (self._layer, pick) if pick else (None, None)

    def _sound_layers(self) -> list:
        return [la for la in self._doc["layers"] if la["kind"] == "sound" and la["sound"]["file"]]

    def _lip_style(self, sym: dict) -> str:
        art = next((x for x in sym["layers"] if x["kind"] == "art"), None)     # (its first drawing layer: a folder has no keys)
        return self._lip["style"] or lip.style_for(len(art["keys"]) if art else 0)

    def _lip_labels(self, sym: dict) -> list:
        """A mouth symbol's drawings: (frame, label) for each keyframe of its first drawing layer."""
        la = next((x for x in sym["layers"] if x["kind"] == "art"), None)
        return [(k["frame"], k.get("label", "")) for k in la["keys"]] if la else []

    def _lip_map(self, sym: dict, style: str) -> dict:
        auto = lip.mapping(self._lip_labels(sym), style)
        mine = {k: v for k, v in self._lip["map"].items() if k in auto}
        return dict(auto, **mine)

    def _lip_view(self) -> dict:
        sounds = [{"id": la["id"], "name": la["name"], "start": la["sound"]["start"]} for la in self._sound_layers()]
        if self._lip["sound"] not in [x["id"] for x in sounds]:
            self._lip["sound"] = sounds[0]["id"] if sounds else ""
        out = {"sounds": sounds, "sound": self._lip["sound"], "mouth": {}, "map": [], "style": self._lip["style"], "busy": self._lip["busy"],
               "inSymbol": bool(self._sym)}
        _, m = self._mouth()
        if m is not None:
            sym = self.lib()[m["sym"]]
            style = self._lip_style(sym)
            labels = self._lip_labels(sym)
            mapping = self._lip_map(sym, style)
            out["mouth"] = {"sym": m["sym"], "name": sym["name"], "drawings": len(labels), "length": sym["length"]}
            out["style"] = style
            names = dict(labels)
            out["map"] = [{"shape": sh, "name": lip.NAMES[sh], "says": lip.SAYS[sh], "frame": mapping[sh], "label": names.get(mapping[sh], ""),
                           "pic": self._symbol_pic(m["sym"], mapping[sh], 56)} for sh in (lip.CARTOON if style == "cartoon" else lip.ANIME)]
        out["ready"] = bool(sounds) and bool(out["mouth"]) and not self._sym and not self._lip["busy"]
        return out
    lipInfo = Property("QVariantMap", _lip_view, notify=changed)

    @Slot(str)
    def setLipSound(self, lid: str) -> None:
        self._lip["sound"] = lid
        self.changed.emit()

    @Slot(str)
    def setLipStyle(self, style: str) -> None:
        if style in ("", "cartoon", "anime"):
            self._lip["style"], self._lip["map"] = style, {}
            self.changed.emit()

    @Slot(str, int)
    def setLipFrame(self, shape: str, frame: int) -> None:
        """Which of the mouth's frames shows a shape (its keyframes, stepped through)."""
        _, m = self._mouth()
        if m is None:
            return
        frames = [f for f, _ in self._lip_labels(self.lib()[m["sym"]])]
        if frames:
            self._lip["map"][shape] = frames[max(0, min(len(frames) - 1, int(frame)))] if frame not in frames else frame
            self.changed.emit()

    @Slot(str, int)
    def stepLipFrame(self, shape: str, by: int) -> None:
        _, m = self._mouth()
        if m is None:
            return
        sym = self.lib()[m["sym"]]
        frames = [f for f, _ in self._lip_labels(sym)]
        if not frames:                                              # a mouth with no drawings: nothing to step through
            return
        now = self._lip_map(sym, self._lip_style(sym)).get(shape, frames[0])
        i = frames.index(now) if now in frames else 0
        self._lip["map"][shape] = frames[(i + int(by)) % len(frames)]
        self.changed.emit()

    @Slot(str)
    def makeMouths(self, style: str) -> None:
        """A ready-made set of mouths as a symbol, one drawing a frame, each labelled with its shape, placed on a layer
        of its own and chosen: to lip-sync straight away, and to redraw as your character's."""
        if style not in ("cartoon", "anime"):
            return
        if self._sym:
            self.said.emit("Lip sync works on the scene's timeline: leave the symbol first.", True)
            return
        self._keep()
        keys = []
        for n, (shape, drawings) in enumerate(lip.mouth_drawings(style)):
            for d in drawings:
                d["id"] = self._sid()
            keys.append(dict(ad.new_key(n, drawings), label=lip.NAMES[shape]))
        n = 1
        while f"y{n}" in self.lib():
            n += 1
        sid = f"y{n}"
        names = {sym["name"] for sym in self.lib().values()}
        name = "Mouth" if "Mouth" not in names else next(f"Mouth {m}" for m in itertools.count(2) if f"Mouth {m}" not in names)
        self._doc.setdefault("symbols", {})[sid] = {"name": name, "length": len(keys), "layers": [dict(ad.new_layer("L1", "Mouths"), keys=keys)]}
        la = ad.new_layer(self._lid(), name)
        inst = {"id": self._sid(), "kind": "symbol", "sym": sid, "x": self._doc["w"] / 2, "y": self._doc["h"] * 0.62, "rot": 0, "sx": 1, "sy": 1,
                "opacity": 1, "play": "still", "first": 0}
        la["keys"] = [ad.new_key(0, [inst])]
        self._layer = next((i for i, x in enumerate(self._layers()) if x["kind"] == "art"), 0)
        self._insert_layer(la)
        self._sel, self._tool = [inst["id"]], "select"
        self._lip["style"], self._lip["map"] = style, {}
        self._done()
        self.said.emit(f"Made “{name}”: {len(keys)} mouths, labelled. Move it onto your character's face, redraw them inside (double-click) as you like, then Lip Sync.", False)

    _lipReady = Signal("QVariantList", str, str)

    @Slot()
    def lipSync(self) -> None:
        """The mouth changed in time with the sound, from where the sound starts: keyframes on the mouth's layer."""
        if self._lip["busy"]:
            return
        view = self._lip_view()
        if self._sym:
            self.said.emit("Lip sync works on the scene's timeline: leave the symbol first.", True)
            return
        if not view["sounds"]:
            self.said.emit("Add the line of dialogue as a sound first (the music note at the timeline's top left).", True)
            return
        if not view["mouth"]:
            self.said.emit("Choose the mouth on the stage (a symbol whose frames are mouth shapes), or make a set of mouths.", True)
            return
        la = next(x for x in self._sound_layers() if x["id"] == self._lip["sound"])
        if not ax.shutil.which("ffmpeg"):
            self.said.emit("Lip sync reads the sound with ffmpeg, which isn't installed.", True)
            return
        li0, m0 = self._mouth()                                     # the mouth and its layer now: the ones rewritten when it's ready
        target = (self._layers()[li0]["id"], m0["id"]) if m0 is not None else None
        self._lip["busy"] = True
        self.changed.emit()
        path, fps, style = self._sound_file(la), self._doc["fps"], view["style"]
        hold = max(2, self._doc.get("step", 1)) if fps >= 18 else 1

        def work():
            samples = lip.read(path)
            if samples is None or not len(samples):
                self._lipReady.emit([], "", "Couldn't read that sound.")
                return
            self._lip_target = target
            if len(samples) >= lip.LONGEST_LINE * lip.RATE - lip.RATE:
                self._lip_long = True                                # (said when it's done: only its first 20 minutes)
            self._lipReady.emit(lip.shapes(lip.measure(samples, fps), style, hold), la["id"], "")
        threading.Thread(target=work, daemon=True).start()

    def _lip_ready(self, shapes: list, sound_id: str, problem: str) -> None:
        self._lip["busy"] = False
        if getattr(self, "_lip_long", False):
            self._lip_long = False
            self.said.emit("That sound is longer than 20 minutes: its first 20 are lip-synced. Split it for the rest.", False)
        if problem or not shapes:
            self.said.emit(problem or "There was nothing to lip-sync in that sound.", True)
            self.changed.emit()
            return
        # the mouth chosen when lip sync began, wherever the timeline is now (not whatever is chosen meanwhile)
        target = getattr(self, "_lip_target", None)
        li = next((i for i, x in enumerate(self._layers()) if target and x["id"] == target[0]), None) if not self._sym else None
        m = None
        if li is not None:
            m = next((s_ for k in self._layers()[li]["keys"] for s_ in k["shapes"] if s_["id"] == target[1] and s_.get("kind") == "symbol"), None)
        snd = next((x for x in self._sound_layers() if x["id"] == sound_id), None)
        if m is None or snd is None or m.get("sym") not in self.lib():
            self.said.emit("The mouth or the sound isn't there any more.", True)
            self.changed.emit()
            return
        sym = self.lib()[m["sym"]]
        mapping = self._lip_map(sym, self._lip_style(sym))
        self._keep()
        li = self._own_layer(li, m["id"])
        la = self._layers()[li]
        before = copy.deepcopy(la)
        start = snd["sound"]["start"]
        end = start + len(shapes) - 1
        changes = 0
        self._doc["length"] = max(self._doc["length"], end + 2)    # (room for the mouth to go back as it was after the line)
        kept = {k["frame"]: k for k in la["keys"] if start <= k["frame"] <= end + 1}   # what those keyframes said besides the mouth
        la["keys"] = [k for k in la["keys"] if not (start <= k["frame"] <= end + 1)]
        for i, sh in enumerate(shapes + [None]):
            f = start + i
            if sh is not None and i and sh == shapes[i - 1]:
                continue
            k0, _ = key_at(before, f)
            if sh is None:                                       # after the line: as it was
                if f >= self._doc["length"]:
                    break
                new = {"frame": f, "tween": k0["tween"], "ease": k0.get("ease", "linear"), "shapes": _strip(shapes_at(before, f))}
            else:
                drawn = _strip(shapes_at(before, f))
                for s in drawn:
                    if s["id"] == m["id"]:
                        s["play"], s["first"] = "still", int(mapping.get(sh, 0))
                new = {"frame": f, "tween": "motion" if k0.get("tween") == "motion" else "", "ease": "linear", "shapes": drawn}
                changes += 1
            old = kept.get(f)
            if old is not None:                                    # a story beat's label, a motion path: kept on the new keyframe
                for extra in ("label", "path", "orient", "curve"):
                    if extra in old:
                        new[extra] = copy.deepcopy(old[extra])
                if old.get("ease") == "custom" and "curve" in old:
                    new["ease"] = "custom"
            la["keys"].append(new)
        la["keys"].sort(key=lambda k: k["frame"])
        if la["keys"][0]["frame"] != 0:
            la["keys"].insert(0, ad.new_key(0, _strip(shapes_at(before, 0))))
        self._tidy(la)
        self._layer, self._sel = li, [m["id"]]
        self._done()
        self.said.emit(f"Lip-synced {len(shapes) / self._doc['fps']:.1f} s of “{snd['name']}”: {changes} mouth changes on “{la['name']}”. "
                       "Change any of them in the timeline (or the mouth's drawings inside it).", False)

    def _own_layer(self, li: int, iid: str) -> int:
        """The mouth on a layer of its own (lip sync rewrites that layer's keyframes): if it shares one, it's moved
        to a new one just above, keeping how it moved; the other drawings stay where they were."""
        L = self._layers()
        la = L[li]
        if not any(s["id"] != iid for k in la["keys"] for s in k["shapes"]):
            return li
        new = ad.new_layer(self._lid(), "Mouth")
        new["parent"] = la.get("parent", "")
        keys = []
        for k in la["keys"]:
            nk = {"frame": k["frame"], "tween": k["tween"], "ease": k.get("ease", "linear"), "shapes": [copy.deepcopy(s) for s in k["shapes"] if s["id"] == iid]}
            for extra in ("curve", "path", "orient", "label"):
                if extra in k:
                    nk[extra] = copy.deepcopy(k[extra])
            keys.append(nk)
            k["shapes"] = [s for s in k["shapes"] if s["id"] != iid]
        new["keys"] = keys
        L.insert(li, new)
        self.said.emit("The mouth was moved to a layer of its own (“Mouth”), so the rest of that layer isn't touched.", False)
        return li

    def _symbol_pic(self, sid: str, frame: int = 0, size: int = 96) -> str:
        """A symbol's picture for the library (a small PNG in the cache, made again when the symbol changes)."""
        made = json.dumps(self.lib().get(sid), sort_keys=True) + f"@{frame}:{size}"
        have = self._pics.get((sid, frame, size))
        if have and have[0] == made:
            return have[1]
        folder = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation) or Path.home() / ".cache") / "huginn-animate-symbols"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            out = folder / (hashlib.sha1(made.encode()).hexdigest()[:20] + ".png")
            if not out.exists():
                ad.symbol_image(self._doc, sid, size, frame).save(str(out))
                self._prune_pics(folder)
            url = QUrl.fromLocalFile(str(out)).toString()
        except OSError:
            url = ""
        self._pics[(sid, frame, size)] = (made, url)
        return url

    @staticmethod
    def _prune_pics(folder: Path, keep: int = 400) -> None:
        """The library's pictures, a new one each time a symbol changes: only the newest few hundred are kept (the
        folder grew for ever)."""
        try:
            pics = sorted(folder.glob("*.png"), key=lambda q: q.stat().st_mtime, reverse=True)
        except OSError:
            return
        for old in pics[keep:]:
            old.unlink(missing_ok=True)

    def _recent(self) -> list:
        raw = self._settings.value("recent", []) or []
        raw = [raw] if isinstance(raw, str) else list(raw)
        return [{"path": p, "name": Path(p).stem, "folder": str(Path(p).parent)} for p in raw if Path(p).is_file()][:8]
    recent = Property("QVariantList", _recent, notify=changed)

    def _hint(self) -> str:
        la = self._cur()
        if self._cam_view:
            return "Seeing through the camera, as it'll be exported. Switch Camera View off to draw."
        if self._sym:
            name = self._doc["symbols"][self._sym]["name"]
            lead = f"Inside “{name}”: its own timeline, which plays wherever it's placed. "
        else:
            lead = ""
        if la["kind"] == "sound":
            return lead + "A sound layer: drag its start along the timeline; put labels where the words land."
        if la["kind"] == "folder":
            return lead + "A folder: it hides, fades and locks the layers in it. Pick a layer inside to draw."
        if la["kind"] == "camera" and self._tool != "camera":
            return lead + "The camera layer: pick the camera tool to move it, or a drawing layer to draw."
        return lead + HINTS.get(self._tool, "")

    # ------------------------------------------------------------------ undo, and every change
    UNDO_BYTES = 64 << 20                                 # history kept back to 200 steps, or this much, whichever comes first

    def _keep(self) -> None:
        self._undo.append(json.dumps(self._doc))
        del self._undo[:-200]
        # (a big animation, 200 whole copies, was hundreds of megabytes: the oldest go once it's past the budget,
        # always leaving the last few)
        total = sum(len(u) for u in self._undo)
        while len(self._undo) > 5 and total > self.UNDO_BYTES:
            total -= len(self._undo.pop(0))
        self._redo.clear()

    def _done(self, repaint: bool = True) -> None:
        self._dirty = True
        self._autosave.start()
        self.changed.emit()
        self.moved.emit()
        if repaint:
            self.painted.emit()

    def _after_restore(self) -> None:
        if self._sym and self._sym not in self.lib():
            self._sym, self._outer = "", []
        self._layer = min(self._layer, len(self._layers()) - 1)
        self._frame = min(self._frame, self._tl()["length"] - 1)
        self._sel, self._range = [], None
        self._done()

    @Slot()
    def undo(self) -> None:
        if self._undo:
            self._redo.append(json.dumps(self._doc))
            self._doc = json.loads(self._undo.pop())
            self._after_restore()

    @Slot()
    def redo(self) -> None:
        if self._redo:
            self._undo.append(json.dumps(self._doc))
            self._doc = json.loads(self._redo.pop())
            self._after_restore()

    def _sid(self) -> str:
        self._next += 1
        return f"s{self._next}"

    def _lid(self, prefix: str = "L") -> str:
        have = {la["id"] for tl in [self._doc] + list(self.lib().values()) for la in tl["layers"]}
        n = 1
        while f"{prefix}{n}" in have:
            n += 1
        return f"{prefix}{n}"

    # ------------------------------------------------------------------ moving through time
    @Slot(int)
    def goTo(self, frame: int) -> None:
        frame = max(0, min(self._tl()["length"] - 1, int(frame)))
        if frame != self._frame:
            self._frame = frame
            here = {s["id"] for s in self._shapes_here()}
            self._sel = [i for i in self._sel if i in here]
            self.moved.emit()
            self.painted.emit()
            if self._play.isActive():
                self._sound_play()

    @Slot(int)
    def pickLayer(self, i: int) -> None:
        if 0 <= i < len(self._layers()) and i != self._layer:
            self._layer, self._sel = i, []
            if self._layers()[i]["kind"] == "camera" and self._tool in DRAWS:
                self._tool = "camera"
            self.changed.emit()
            self.moved.emit()
            self.painted.emit()

    @Slot()
    def togglePlay(self) -> None:
        if self._play.isActive():
            self._play.stop()
            self._sound_stop()
        else:
            if self._frame >= self._tl()["length"] - 1:
                self._frame = 0
            self._sel = []
            self._play.start(max(5, round(1000 / self._doc["fps"])))
            self._sound_play()
        self.changed.emit()
        self.moved.emit()
        self.painted.emit()

    def _tick(self) -> None:
        if self._frame + 1 >= self._tl()["length"]:
            if not self._loop:
                self._play.stop()
                self._sound_stop()
                self.changed.emit()
                self.moved.emit()
                return
            self._frame = 0
            self._sound_play()
        else:
            self._frame += 1
        self.moved.emit()
        self.painted.emit()

    @Slot(bool)
    def setLoop(self, on: bool) -> None:
        self._loop = bool(on)
        self.changed.emit()

    @Slot(bool)
    def setOnion(self, on: bool) -> None:
        self._onion = bool(on)
        self.changed.emit()
        self.painted.emit()

    @Slot(int, int)
    def setOnionRange(self, before: int, after: int) -> None:
        self._before, self._after = max(0, min(6, int(before))), max(0, min(6, int(after)))
        self.changed.emit()
        self.painted.emit()

    @Slot(bool)
    def setCamView(self, on: bool) -> None:
        self._cam_view = bool(on) and ad.camera_layer(self._doc) is not None and not self._sym
        self.changed.emit()
        self.painted.emit()

    # ------------------------------------------------------------------ sound as it plays
    def _sound_play(self) -> None:
        if self._demo or self._sym:
            return
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
        except ImportError:
            return
        self._sound_gen = getattr(self, "_sound_gen", 0) + 1          # this start's own number (one waiting from before won't start)
        states = ad.layer_states(self._doc["layers"])                # (in a hidden folder: not heard, as in the export)
        for la in self._doc["layers"]:
            shows, op, _locked = states.get(la["id"], (la["visible"], 1.0, False))
            if la["kind"] != "sound" or not la["sound"]["file"] or not shows:
                continue
            p = self._players.get(la["id"])
            if p is None:
                out = QAudioOutput(self)
                p = QMediaPlayer(self)
                p.setAudioOutput(out)
                p.setSource(QUrl.fromLocalFile(self._sound_file(la)))
                self._players[la["id"]] = p
            p.audioOutput().setVolume(min(1.0, la["sound"]["volume"] * op))
            at = (self._frame - la["sound"]["start"]) / self._doc["fps"]
            if at >= 0:
                p.setPosition(int(at * 1000))
                p.play()
            else:                                               # (it starts later: it waits that long, if playing still goes on from here)
                p.stop()
                gen = getattr(self, "_sound_gen", 0)
                QTimer.singleShot(int(-at * 1000), lambda p=p, gen=gen: p.play() if self._play.isActive() and gen == self._sound_gen else None)

    def _sound_stop(self) -> None:
        self._sound_gen = getattr(self, "_sound_gen", 0) + 1          # (a sound waiting to start doesn't, after a stop or a seek)
        for p in self._players.values():
            p.stop()

    # ------------------------------------------------------------------ keyframes and frames
    def _make_key(self, la: dict, f: int) -> dict:
        """A layer's keyframe at a frame, made from what that frame shows if there isn't one."""
        k, _ = key_at(la, f)
        if k["frame"] == f:
            return k
        new = {"frame": f, "tween": k["tween"], "ease": k.get("ease", "linear"), "shapes": _strip(shapes_at(la, f))}
        if k.get("curve"):
            new["curve"] = list(k["curve"])
        if la["kind"] == "camera":
            new["cam"] = ad.cam_at(self._doc, f) or {"x": self._doc["w"] / 2, "y": self._doc["h"] / 2, "zoom": 1.0, "rot": 0.0}
        la["keys"].append(new)
        la["keys"].sort(key=lambda x: x["frame"])
        return new

    def _key_here(self, make: bool = True):
        """This layer's keyframe at this frame; with make, one is made from what the frame shows when there isn't."""
        la = self._cur()
        if la["kind"] not in ("art", "camera"):
            return None
        k, _ = key_at(la, self._frame)
        if k["frame"] == self._frame:
            return k
        return self._make_key(la, self._frame) if make else None

    def _shapes_here(self) -> list:
        la = self._cur()
        return shapes_at(la, self._frame) if la["kind"] == "art" else []

    def _keyed(self) -> bool:
        if self._cur()["kind"] not in ("art", "camera"):
            self.said.emit("Pick a drawing layer for that (this one's a " + self._cur()["kind"] + ").", True)
            return False
        return True

    @Slot()
    def insertKeyframe(self) -> None:
        """F6: a keyframe here, holding what the frame shows."""
        if self._keyed() and self._key_here(make=False) is None:
            self._keep()
            self._key_here()
            self._fit_length()
            self._done()

    @Slot()
    def insertBlankKeyframe(self) -> None:
        """F7: an empty keyframe here."""
        if not self._keyed():
            return
        la = self._cur()
        k = self._key_here(make=False)
        self._keep()
        if k is None:
            la["keys"].append(ad.new_key(self._frame))
            la["keys"].sort(key=lambda x: x["frame"])
        elif la["kind"] == "art":
            k["shapes"] = []
        self._sel = []
        self._fit_length()
        self._done()

    @Slot()
    def newDrawing(self) -> None:
        """Frame by frame: on by the drawing step (one, two or three frames) to an empty drawing, the last one showing
        faintly behind it."""
        if not self._keyed() or self._cur()["kind"] != "art":
            return
        k, _ = key_at(self._cur(), self._frame)
        target = self._frame + self._doc.get("step", 1) if k["shapes"] or k["frame"] != self._frame else self._frame
        self._tl()["length"] = max(self._tl()["length"], target + 1)
        self._frame = target
        self.insertBlankKeyframe()
        if not self._onion:
            self._onion = True
            self.changed.emit()
        self.painted.emit()

    @Slot(int)
    def setStep(self, n: int) -> None:
        n = max(1, min(4, int(n)))
        if n != self._doc.get("step", 1):
            self._keep()
            self._doc["step"] = n
            self._done(False)

    @Slot()
    def insertFrame(self) -> None:
        """F5: one more frame here in this layer (what comes after moves along); the animation grows if it must."""
        if not self._keyed():
            return
        self._keep()
        la = self._cur()
        for k in la["keys"]:
            if k["frame"] > self._frame:
                k["frame"] += 1
        self._tl()["length"] = max(self._tl()["length"], max(k["frame"] for k in la["keys"]) + 1, self._frame + 2)
        self._done()

    @Slot()
    def removeFrame(self) -> None:
        """Shift+F5: this frame out of this layer (a keyframe on it goes, unless it's the first)."""
        if not self._keyed():
            return
        la = self._cur()
        self._keep()
        la["keys"] = [k for k in la["keys"] if k["frame"] != self._frame or k["frame"] == 0]
        for k in la["keys"]:
            if k["frame"] > self._frame:
                k["frame"] -= 1
        self._done()

    @Slot()
    def clearKeyframe(self) -> None:
        """This keyframe goes (the one before carries on over its frames); the first one is emptied instead."""
        k = self._key_here(make=False)
        if k is None:
            return
        la = self._cur()
        self._keep()
        if k["frame"] == 0:
            k["shapes"] = []
        else:
            la["keys"].remove(k)
        self._sel = []
        self._done()

    @Slot(bool)
    def setTween(self, on: bool) -> None:
        self.setTweenKind("motion" if on else "")

    @Slot(str)
    def setTweenKind(self, kind: str) -> None:
        """Move (a motion tween: what's in both keyframes moves, turns, sizes, fades between them) or Morph (a shape
        tween: each drawing becomes the next keyframe's), from this keyframe to the next; "" for none."""
        if kind not in ("", "motion", "shape") or not self._keyed():
            return
        la = self._cur()
        k, nxt = key_at(la, self._frame)
        if kind and nxt is None:
            self.said.emit("A tween needs a keyframe after this one: go further along, change something there (or press F6), then come back.", True)
            return
        if kind == "shape" and la["kind"] == "camera":
            return
        self._keep()
        k["tween"] = kind
        self._done()

    @Slot(str)
    def setEase(self, how: str) -> None:
        if how in EASES and self._keyed():
            k, _ = key_at(self._cur(), self._frame)
            if k.get("ease") == how:
                return
            self._keep()
            k["ease"] = how
            if how == "custom" and not k.get("curve"):
                k["curve"] = [0.25, 0.1, 0.25, 1.0]
            self._done()

    @Slot(float, float, float, float)
    def setCurve(self, x1: float, y1: float, x2: float, y2: float) -> None:
        """Your own easing: a curve from slow to fast (or past and back), as CSS's cubic-bezier()."""
        if self._keyed():
            k, _ = key_at(self._cur(), self._frame)
            self._keep()
            k["ease"] = "custom"
            k["curve"] = [max(0.0, min(1.0, x1)), max(-1.0, min(2.0, y1)), max(0.0, min(1.0, x2)), max(-1.0, min(2.0, y2))]
            self._done()

    @Slot(str)
    def setLabel(self, text: str) -> None:
        """A name on this frame (a story beat, a line of dialogue, where a sound lands); "" takes it away."""
        if not self._keyed():
            return
        self._keep()
        k = self._key_here()
        text = str(text).strip()[:60]
        if text:
            k["label"] = text
        else:
            k.pop("label", None)
        self._fit_length()
        self._done(False)

    @Slot(int)
    def setLength(self, n: int) -> None:
        tl = self._tl()
        last = max([k["frame"] for la in tl["layers"] for k in la.get("keys", [])] + [0])
        n = max(last + 1, min(ad.LONGEST, int(n)))
        if n != tl["length"]:
            self._keep()
            tl["length"] = n
            self._frame = min(self._frame, n - 1)
            self._done()

    @Slot(int)
    def setFps(self, fps: int) -> None:
        fps = max(1, min(120, int(fps)))
        if fps != self._doc["fps"]:
            self._keep()
            self._doc["fps"] = fps
            if self._play.isActive():
                self._play.setInterval(max(5, round(1000 / fps)))
            self._done(False)
            self._read_sounds()

    @Slot(str)
    def setBackground(self, colour: str) -> None:
        if QColor(colour).isValid():
            self._keep()
            self._doc["bg"] = QColor(colour).name()
            self._done()

    def _fit_length(self) -> None:
        self._tl()["length"] = max(self._tl()["length"], self._frame + 1)

    # ------------------------------------------------------------------ a run of frames
    @Slot(int, int, int)
    def selectFrames(self, layer: int, a: int, b: int) -> None:
        """Choose frames in a row, from a to b, in one layer (-1: none)."""
        if layer < 0 or not (0 <= layer < len(self._layers())):
            self._range = None
        else:
            n = self._tl()["length"]
            a, b = max(0, min(n - 1, int(a))), max(0, min(n - 1, int(b)))
            self._range = (layer, min(a, b), max(a, b))
            self._layer = layer
        self.changed.emit()

    def _run(self):
        """The chosen run of frames (layer, first, last), or this frame in this layer."""
        if self._range and self._range[0] < len(self._layers()):
            return self._range
        return (self._layer, self._frame, self._frame)

    @staticmethod
    def _tidy(la: dict) -> None:
        """Keyframes that only repeat the one before (no tween between, no label, no path) go: what frame operations
        leave behind when what's after a run turns out to be the same."""
        keys = la.get("keys", [])
        out = keys[:1]
        for k in keys[1:]:
            prev = out[-1]
            if (prev.get("tween") == "" and not k.get("label") and not k.get("path") and k.get("tween") == prev.get("tween")
                    and k["shapes"] == prev["shapes"] and k.get("cam") == prev.get("cam")):
                continue
            out.append(k)
        la["keys"] = out

    def _cut_at(self, la: dict, f: int) -> None:
        """A keyframe at f holding what f shows (so what's after a change stays as it was)."""
        if f < self._tl()["length"] and f > 0 and la["kind"] in ("art", "camera"):
            self._make_key(la, f)

    @Slot()
    def copyFrames(self) -> None:
        i, a, b = self._run()
        la = self._layers()[i]
        if la["kind"] not in ("art", "camera"):
            return
        keys = []
        k0, _ = key_at(la, a)
        first = copy.deepcopy(k0)
        first["frame"], first["shapes"] = 0, _strip(shapes_at(la, a))
        keys.append(first)
        for k in la["keys"]:
            if a < k["frame"] <= b:
                c = copy.deepcopy(k)
                c["frame"] -= a
                keys.append(c)
        self._clip = {"len": b - a + 1, "keys": keys, "kind": la["kind"]}
        self.said.emit(f"Copied {b - a + 1} frame{'s' if b > a else ''}: go where they should go and paste.", False)
        self.changed.emit()

    @Slot()
    def pasteFrames(self) -> None:
        """What's copied goes in here, pushing what's after along."""
        if not self._clip or not self._keyed():
            return
        la = self._cur()
        if la["kind"] != self._clip["kind"]:
            self.said.emit("Those frames are from a " + self._clip["kind"] + " layer: paste them into one like it.", True)
            return
        if self._locked(camera=True):
            return
        if self._sym:                                               # (never a symbol inside itself, pasted or placed)
            syms = {s_.get("sym") for k in self._clip["keys"] for s_ in k.get("shapes", []) if s_.get("kind") == "symbol"}
            if any(sid in self.lib() and self._sym in ad.symbol_ids(self._doc, sid) for sid in syms):
                self.said.emit("A symbol can't go inside itself.", True)
                return
        self._keep()
        f, n = self._frame, self._clip["len"]
        self._cut_at(la, f)
        for k in la["keys"]:
            if k["frame"] >= f:
                k["frame"] += n
        ids = {}
        for k in copy.deepcopy(self._clip["keys"]):
            for s in k["shapes"]:
                s["id"] = ids.setdefault(s["id"], self._sid())
            k["frame"] += f
            la["keys"] = [x for x in la["keys"] if x["frame"] != k["frame"]] + [k]
        la["keys"].sort(key=lambda x: x["frame"])
        self._tl()["length"] = max(self._tl()["length"], la["keys"][-1]["frame"] + 1, f + n)
        self._range = (self._layer, f, f + n - 1)
        self._tidy(la)
        self._done()

    @Slot()
    def clearFrames(self) -> None:
        """The chosen frames emptied (what's after them stays)."""
        i, a, b = self._run()
        la = self._layers()[i]
        if la["kind"] != "art" or self._locked(layer=la):
            return
        self._keep()
        self._cut_at(la, b + 1)
        la["keys"] = [k for k in la["keys"] if not (a <= k["frame"] <= b)]
        la["keys"].append(ad.new_key(a))
        la["keys"].sort(key=lambda x: x["frame"])
        if la["keys"][0]["frame"] != 0:
            la["keys"].insert(0, ad.new_key(0))
        self._sel = []
        self._tidy(la)
        self._done()

    @Slot()
    def removeFrames(self) -> None:
        """The chosen frames taken out; what's after closes up."""
        i, a, b = self._run()
        la = self._layers()[i]
        if la["kind"] not in ("art", "camera") or self._locked(layer=la, camera=True):
            return
        self._keep()
        self._cut_at(la, b + 1)
        n = b - a + 1
        la["keys"] = [k for k in la["keys"] if not (a <= k["frame"] <= b)]
        for k in la["keys"]:
            if k["frame"] > b:
                k["frame"] -= n
        if not la["keys"] or la["keys"][0]["frame"] != 0:
            la["keys"].insert(0, ad.new_key(0) if la["kind"] == "art" else dict(ad.new_key(0), cam=ad.cam_at(self._doc, 0)))
        self._range = None
        self._tidy(la)
        self._done()

    @Slot()
    def reverseFrames(self) -> None:
        """The chosen frames played backwards (each drawing keeps how long it lasts)."""
        i, a, b = self._run()
        la = self._layers()[i]
        if la["kind"] not in ("art", "camera") or b <= a or self._locked(layer=la, camera=True):
            return
        self._keep()
        self._make_key(la, a)
        self._cut_at(la, b + 1)
        inside = [k for k in la["keys"] if a <= k["frame"] <= b]
        spans = [(k, k["frame"], (inside[n + 1]["frame"] - 1) if n + 1 < len(inside) else b) for n, k in enumerate(inside)]
        for k, s, e in spans:
            k["frame"] = a + b - e
            k["tween"] = ""                                         # (a tween backwards would run into the wrong keyframe)
        la["keys"].sort(key=lambda x: x["frame"])
        self._tidy(la)
        self._done()

    @Slot(int)
    def holdFrames(self, n: int) -> None:
        """Each drawing in the chosen frames lasts n frames (on ones, twos, threes); what's after moves to make room."""
        i, a, b = self._run()
        la = self._layers()[i]
        n = max(1, min(12, int(n)))
        if la["kind"] != "art" or self._locked(layer=la):
            return
        self._keep()
        self._make_key(la, a)
        self._cut_at(la, b + 1)
        inside = [k for k in la["keys"] if a <= k["frame"] <= b]
        after = [k for k in la["keys"] if k["frame"] > b]
        shift = len(inside) * n - (b - a + 1)
        for m, k in enumerate(inside):
            k["frame"] = a + m * n
        for k in after:
            k["frame"] += shift
        la["keys"].sort(key=lambda x: x["frame"])
        self._tl()["length"] = max(1, self._tl()["length"] + shift, la["keys"][-1]["frame"] + 1)
        self._range = (i, a, a + len(inside) * n - 1)
        self._tidy(la)
        self._done()

    @Slot(int, bool)
    def moveFrames(self, by: int, keep_copy: bool = False) -> None:
        """The chosen run's keyframes moved along by `by` frames (with keep_copy, a copy moves and they stay)."""
        i, a, b = self._run()
        la = self._layers()[i]
        by = int(by)
        if by == 0 or la["kind"] not in ("art", "camera") or self._locked(layer=la, camera=True):
            return
        if a + by < 0:
            by = -a
        by = min(by, ad.LONGEST - 1 - b)                            # (never past the longest a timeline can be)
        if by == 0:
            return
        self._keep()
        self._make_key(la, a)
        moving = [k for k in la["keys"] if a <= k["frame"] <= b]
        if keep_copy:
            moving = copy.deepcopy(moving)
            ids = {}
            for k in moving:
                for s in k["shapes"]:
                    s["id"] = ids.setdefault(s["id"], self._sid())
        else:
            la["keys"] = [k for k in la["keys"] if not (a <= k["frame"] <= b)]
        for k in moving:
            k["frame"] += by
        targets = {k["frame"] for k in moving}
        lost = sorted(k["frame"] for k in la["keys"] if k["frame"] in targets and (k.get("shapes") or k.get("cam")) and not any(k is m for m in moving))
        la["keys"] = [k for k in la["keys"] if k["frame"] not in targets] + moving
        if lost:                                                    # (said: a keyframe's drawings went, and how to get them back)
            self.said.emit(f"Moved onto the keyframe{'s' if len(lost) > 1 else ''} at frame {', '.join(str(f + 1) for f in lost[:4])}: "
                           f"{'their' if len(lost) > 1 else 'its'} drawings were replaced. Undo brings them back.", False)
        la["keys"].sort(key=lambda x: x["frame"])
        if la["keys"][0]["frame"] != 0:
            la["keys"].insert(0, ad.new_key(0) if la["kind"] == "art" else dict(ad.new_key(0), cam=ad.cam_at(self._doc, 0)))
        self._tl()["length"] = max(self._tl()["length"], la["keys"][-1]["frame"] + 1, b + by + 1)
        self._range = (i, a + by, b + by)
        self._frame = max(0, min(self._tl()["length"] - 1, self._frame + by))
        self._tidy(la)
        self._done()

    # ------------------------------------------------------------------ layers
    def _insert_layer(self, la: dict) -> None:
        cur = self._cur() if self._layers() else None
        if cur is not None and cur.get("parent") and la["kind"] != "camera":
            la["parent"] = cur["parent"]
        if cur is not None and cur["kind"] == "folder" and la["kind"] != "camera":
            la["parent"] = cur["id"]
            self._layers().insert(self._layer + 1, la)
            self._layer += 1
        else:
            self._layers().insert(self._layer, la)

    @Slot()
    def addLayer(self) -> None:
        self._keep()
        lid = self._lid()
        self._insert_layer(ad.new_layer(lid, f"Layer {lid[1:]}"))
        self._sel = []
        self._done()

    @Slot()
    def addFolder(self) -> None:
        """A folder, with this layer in it."""
        self._keep()
        L = self._layers()
        cur = self._cur()
        f = ad.new_layer(self._lid("F"), "Folder", "folder")
        f["name"] = f"Folder {f['id'][1:]}"
        f["parent"] = cur.get("parent", "")
        at = self._layer
        L.insert(at, f)
        if cur["kind"] != "camera":
            cur["parent"] = f["id"]
        self._layer = at
        self._done()

    @Slot()
    def deleteLayer(self) -> None:
        L = self._layers()
        la = self._cur()
        gone = {la["id"]}
        if la["kind"] == "folder":                                  # (a folder goes with what's in it)
            grew = True
            while grew:
                more = {x["id"] for x in L if x.get("parent") in gone} - gone
                grew = bool(more)
                gone |= more
        if not any(x["kind"] in ("art",) and x["id"] not in gone for x in L):
            self.said.emit("An animation keeps at least one drawing layer.", True)
            return
        self._keep()
        self._tl()["layers"] = [x for x in L if x["id"] not in gone]
        for lid in gone:                                            # (a deleted sound's player goes with it)
            p = self._players.pop(lid, None)
            if p is not None:
                p.stop()
        self._layer = min(self._layer, len(self._layers()) - 1)
        self._sel, self._range = [], None
        if la["kind"] == "camera":
            self._cam_view = False
        self._done()
        if len(gone) > 1:                                           # a folder and what was in it: said, with the way back
            self.said.emit(f"Deleted the folder “{la['name']}” and the {len(gone) - 1} layer{'s' if len(gone) > 2 else ''} in it. Undo brings them back.", False)

    @Slot()
    def duplicateLayer(self) -> None:
        la = self._cur()
        if la["kind"] in ("camera", "folder"):
            self.said.emit("Folders and the camera aren't duplicated: pick a drawing or sound layer.", True)
            return
        self._keep()
        la = copy.deepcopy(la)
        la["id"], la["name"] = self._lid(), la["name"] + " copy"
        mapping = {}
        for k in la.get("keys", []):
            for s in k["shapes"]:
                s["id"] = mapping.setdefault(s["id"], self._sid())
        self._layers().insert(self._layer, la)
        self._done()

    @Slot(int, int)
    def moveLayer(self, i: int, to: int) -> None:
        L = self._layers()
        if 0 <= i < len(L) and 0 <= to < len(L) and i != to:
            self._keep()
            la = L.pop(i)
            L.insert(to, la)
            if la["kind"] != "folder":                              # (it joins the folder it lands in, or leaves it)
                near = L[to - 1] if to > 0 else None
                la["parent"] = (near["id"] if near is not None and near["kind"] == "folder" and near.get("open", True)
                                else near.get("parent", "") if near is not None else "") if la["kind"] != "camera" else ""
            self._layer = to
            self._done()

    @Slot(int)
    def nudgeLayer(self, by: int) -> None:
        self.moveLayer(self._layer, max(0, min(len(self._layers()) - 1, self._layer + int(by))))

    @Slot(int, str, "QVariant")
    def setLayer(self, i: int, key: str, value) -> None:
        L = self._layers()
        if 0 <= i < len(L) and key in ("name", "visible", "locked", "opacity", "open"):
            la = L[i]
            if key == "open" and la["kind"] != "folder":
                return
            try:                                                    # (worked out first: a bad value isn't an undo step)
                new = (str(value).strip()[:80] or la[key]) if key == "name" else max(0.0, min(1.0, float(value))) if key == "opacity" else bool(value)
            except (TypeError, ValueError):
                return
            if new == la.get(key):                                  # (nor is a change to what it already was)
                return
            self._keep()
            la[key] = new
            if key in ("visible", "locked") and i == self._layer:
                self._sel = []
            if la["kind"] == "camera" and key == "visible" and not value:
                self._cam_view = False
            self._done()

    @Slot(int)
    def leaveFolder(self, i: int) -> None:
        L = self._layers()
        if 0 <= i < len(L) and L[i].get("parent"):
            self._keep()
            by = {x["id"]: x for x in L}
            L[i]["parent"] = by[L[i]["parent"]].get("parent", "") if L[i]["parent"] in by else ""
            self._done()

    # ------------------------------------------------------------------ sound
    @Slot(str)
    def addSound(self, path: str) -> None:
        """A sound on a layer of its own, starting here: heard as it plays, mixed into exported video."""
        path = _local(path)
        if self._sym:
            self.said.emit("Sound goes on the scene's timeline: leave the symbol first.", True)
            return
        if not Path(path).is_file():
            self.said.emit("That sound isn't there.", True)
            return
        self._keep()
        la = ad.new_layer(self._lid("S"), Path(path).stem[:60], "sound")
        full = Path(path).resolve()
        here = self._path.parent.resolve() if self._path else None
        # (a sound in the animation's folder, or under it, is kept by its place from there: the folder can move, sounds
        # and all; one elsewhere by its full path)
        try:
            name = str(full.relative_to(here)) if here is not None else str(full)
        except ValueError:
            name = str(full)
        la["sound"] = {"file": name, "start": self._frame, "volume": 1.0}
        self._insert_layer(la)
        self._done()
        self._read_sounds()
        self.said.emit("Its waveform runs along the timeline: put labels where the words land, and draw mouths to match.", False)

    @Slot(int, str, "QVariant")
    def setSound(self, i: int, key: str, value) -> None:
        L = self._layers()
        if 0 <= i < len(L) and L[i]["kind"] == "sound" and key in ("start", "volume"):
            try:
                new = max(0, min(100000, int(value))) if key == "start" else max(0.0, min(2.0, float(value)))
            except (TypeError, ValueError, OverflowError):
                return
            if new == L[i]["sound"][key]:
                return
            self._keep()
            if key == "volume" and new > 1.0 >= L[i]["sound"]["volume"]:
                self.said.emit("Louder than full plays at full here; the export has it as loud as you set.", False)
            L[i]["sound"][key] = new
            self._done(False)
            p = self._players.pop(L[i]["id"], None)                 # (only this sound starts afresh; the others play on)
            if p is not None:
                p.stop()

    _peaksReady = Signal(str, int, "QVariantList")

    def _read_sounds(self) -> None:
        fps = self._doc["fps"]
        for la in self._doc["layers"]:
            if la["kind"] == "sound" and la["sound"]["file"] and (la["sound"]["file"], fps) in self._peaks \
                    and self._peak_stamp.get(la["sound"]["file"]) != _stamp(self._sound_file(la)):
                self._peaks.pop((la["sound"]["file"], fps), None)    # (the file changed since its outline was drawn)
            if la["kind"] == "sound" and la["sound"]["file"] and (la["sound"]["file"], fps) not in self._peaks:
                f, full = la["sound"]["file"], self._sound_file(la)
                self._peak_stamp[f] = _stamp(full)
                self._peaks[(f, fps)] = []
                threading.Thread(target=lambda f=f, full=full: self._peaksReady.emit(f, fps, ax.waveform(full, fps)), daemon=True).start()

    def _sound_file(self, la: dict) -> str:
        """Where a sound layer's file is: kept by its place from the animation's folder when it's beside it."""
        f = la["sound"]["file"]
        if f and not Path(f).is_absolute() and self._path is not None:
            return str(self._path.parent / f)
        return f

    def _peaks_ready(self, f: str, fps: int, peaks: list) -> None:
        self._peaks[(f, fps)] = list(peaks)
        self.changed.emit()

    # ------------------------------------------------------------------ the camera
    @Slot()
    def addCamera(self) -> None:
        """A camera over the scene: what it frames is what's exported (pan, zoom and turn it, tween it like a drawing)."""
        if self._sym:
            self.said.emit("The camera is the scene's: leave the symbol first.", True)
            return
        cam = ad.camera_layer(self._doc)
        if cam is None:
            self._keep()
            cam = ad.new_layer(self._lid("C"), "Camera", "camera")
            cam["keys"][0]["cam"] = {"x": self._doc["w"] / 2, "y": self._doc["h"] / 2, "zoom": 1.0, "rot": 0.0}
            self._doc["layers"].insert(0, cam)
            self._done()
        self._layer = self._doc["layers"].index(cam)
        self._tool = "camera"
        self._sel = []
        self.changed.emit()
        self.moved.emit()
        self.painted.emit()

    def cam_here(self) -> dict:
        return ad.cam_at(self._doc, self._frame) or {"x": self._doc["w"] / 2, "y": self._doc["h"] / 2, "zoom": 1.0, "rot": 0.0}

    def cam_begin(self, coalesce: bool = False) -> bool:
        """The camera about to change: one undo step for it (with `coalesce`, wheel turns close together are one).
        A locked camera changes nothing, not even which layer is chosen."""
        cam = ad.camera_layer(self._doc)
        if cam is None or self._sym:
            return False
        if cam["locked"]:
            self.said.emit("The camera is locked: unlock it to move it.", True)
            return False
        self._layer = self._doc["layers"].index(cam)
        now = time.monotonic()
        if not (coalesce and getattr(self, "_cam_wheel", None) == (self._frame, len(self._undo)) and now - getattr(self, "_cam_wheel_t", 0) < 0.8):
            self._keep()
            self._make_key(cam, self._frame)
        self._cam_wheel, self._cam_wheel_t = (self._frame, len(self._undo)), now
        self._fit_length()
        return True

    def cam_set(self, cam: dict) -> None:
        la = ad.camera_layer(self._doc)
        if la is not None:
            k = self._make_key(la, self._frame)
            k["cam"] = {"x": cam["x"], "y": cam["y"], "zoom": max(0.05, min(20.0, cam["zoom"])), "rot": cam["rot"]}
            self.painted.emit()

    def cam_end(self) -> None:
        self._done()

    @Slot(str, float)
    def setCam(self, key: str, value: float) -> None:
        """The camera here, one setting at a time: x, y, zoom, rot (and "reset")."""
        if key not in ("x", "y", "zoom", "rot", "reset") or not self.cam_begin():
            return
        cam = self.cam_here()
        if key == "reset":
            cam = {"x": self._doc["w"] / 2, "y": self._doc["h"] / 2, "zoom": 1.0, "rot": 0.0}
        else:
            cam[key] = float(value)
        self.cam_set(cam)
        self.cam_end()

    # ------------------------------------------------------------------ tools and colours
    @Slot(str)
    def setTool(self, tool: str) -> None:
        if tool not in TOOLS:
            return
        if tool == "camera" and (self._sym or ad.camera_layer(self._doc) is None):
            if self._sym:
                self.said.emit("The camera is the scene's: leave the symbol first.", True)
                return
            self.addCamera()
            return
        self._tool = tool
        if tool not in ("select",):
            self._sel = []
        if tool == "camera":
            self._layer = self._doc["layers"].index(ad.camera_layer(self._doc))
        elif tool in DRAWS and self._cur()["kind"] == "camera":
            art = next((i for i, la in enumerate(self._layers()) if la["kind"] == "art"), self._layer)
            self._layer = art
        self.changed.emit()
        self.moved.emit()
        self.painted.emit()

    colours = Property(QObject, lambda self: self._colours, constant=True)

    @Slot(str, str)
    def setColour(self, which: str, colour: str) -> None:
        """Fill or stroke: for what's drawn next, and what's chosen ("" for none)."""
        if colour and not QColor(colour).isValid():
            return
        colour = QColor(colour).name() if colour else ""
        if which == "fill":
            self._fill = colour
        elif which == "stroke":
            self._stroke = colour
        else:
            return
        if self._sel:
            self._edit(lambda s: s.__setitem__(which, colour) if s["kind"] != "symbol" else None)
        self.changed.emit()

    @Slot(float)
    def setStrokeWidth(self, w: float) -> None:
        self._sw = max(0.5, min(200.0, float(w)))
        if self._sel:
            self._edit(lambda s: s.__setitem__("sw", self._sw) if s["kind"] != "symbol" else None)
        self.changed.emit()

    @Slot(int)
    def setSmoothing(self, n: int) -> None:
        self._smooth = max(0, min(10, int(n)))
        self.changed.emit()

    @Slot(bool)
    def setTaper(self, on: bool) -> None:
        self._taper = bool(on)
        self.changed.emit()

    @Slot(str)
    def setGap(self, gap: str) -> None:
        if gap in af.GAPS:
            self._gap = gap
            self.changed.emit()

    @Slot(bool)
    def setFillAll(self, on: bool) -> None:
        self._fill_all = bool(on)
        self.changed.emit()

    def _locked(self, layer: dict = None, camera: bool = False) -> bool:
        la = layer or self._cur()
        if la["kind"] in ("folder", "sound") or (la["kind"] == "camera" and not camera):
            self.said.emit(f"“{la['name']}” is a {la['kind']} layer: pick a drawing layer to draw on.", True)
            return True
        shows, _, locked = ad.layer_states(self._layers())[la["id"]]
        if locked or not shows:
            self.said.emit(f"“{la['name']}” is {'locked' if locked else 'hidden'}: unlock or show it (and its folder) to change it.", True)
            return True
        if self._cam_view:
            self.said.emit("Switch Camera View off to draw.", True)
            return True
        return False

    def _edit(self, fn, ids=None) -> None:
        """Change the chosen shapes (on a keyframe here, made if there isn't one)."""
        if self._locked():
            return
        self._keep()
        k = self._key_here()
        ids = set(ids if ids is not None else self._sel)
        for s in k["shapes"]:
            if s["id"] in ids:
                fn(s)
        self._fit_length()
        self._done()

    # ------------------------------------------------------------------ drawing
    def add_shape(self, shape: dict, behind: bool = False) -> str:
        if self._locked():
            return ""
        self._keep()
        k = self._key_here()
        shape = dict({"rot": 0, "sx": 1, "sy": 1, "opacity": 1}, **shape)
        for key, (lo, hi, dflt) in ad._SHAPE_NUMS.items():          # (a point off the page, NaN, can't be drawn: as a file would be)
            if key in shape:
                shape[key] = ad._num(shape[key], lo, hi, dflt)
        shape["id"] = self._sid()
        if behind:
            k["shapes"].insert(0, shape)
        else:
            k["shapes"].append(shape)
        self._fit_length()
        self._done()
        return shape["id"]

    def stroke_done(self, pts: list, widths: list = None) -> str:
        if widths is not None and len(widths) == len(pts):
            pts, widths = thin(pts, 2.5, widths)
        else:
            pts, widths = thin(pts), None
        if len(pts) < 1:
            return ""
        rel, cx, cy = centred(pts)
        shape = {"kind": "path", "x": cx, "y": cy, "pts": rel, "fill": "", "stroke": self._stroke or self._fill or "#000000", "sw": self._sw}
        if widths and any(abs(w - 1) > 0.02 for w in widths):
            shape["pw"] = [round(w, 3) for w in widths]
        return self.add_shape(shape)

    def pen_done(self, pts: list, handles: list, closed: bool) -> str:
        """The pen's shape: points, and the two handles of each curve between them (stage units)."""
        if len(pts) < 2:
            return ""
        xs = [q[0] for q in pts] + [h[0] for h in handles] + [h[2] for h in handles]
        ys = [q[1] for q in pts] + [h[1] for h in handles] + [h[3] for h in handles]
        cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        shape = {"kind": "path", "x": cx, "y": cy, "closed": bool(closed), "pts": [[round(q[0] - cx, 2), round(q[1] - cy, 2)] for q in pts],
                 "c": [[round(h[0] - cx, 2), round(h[1] - cy, 2), round(h[2] - cx, 2), round(h[3] - cy, 2)] for h in handles],
                 "fill": self._fill if closed else "", "stroke": self._stroke or ("" if closed else "#000000"), "sw": self._sw if self._stroke or not closed else 0}
        return self.add_shape(shape)

    def box_done(self, kind: str, x0: float, y0: float, x1: float, y1: float) -> str:
        if kind == "line":
            if math.hypot(x1 - x0, y1 - y0) < 2:
                return ""
            return self.add_shape({"kind": "line", "x": (x0 + x1) / 2, "y": (y0 + y1) / 2, "dx": x1 - x0, "dy": y1 - y0, "fill": "",
                                   "stroke": self._stroke or self._fill or "#000000", "sw": self._sw})
        w, h = abs(x1 - x0), abs(y1 - y0)
        if w < 2 or h < 2:
            return ""
        return self.add_shape({"kind": kind, "x": (x0 + x1) / 2, "y": (y0 + y1) / 2, "w": w, "h": h, "fill": self._fill,
                               "stroke": self._stroke if self._sw > 0 else "", "sw": self._sw})

    @Slot(float, float, str, float)
    def addText(self, x: float, y: float, text: str, size: float = 72) -> None:
        if text.strip():
            iid = self.add_shape({"kind": "text", "x": x, "y": y, "text": text[:2000], "size": max(6.0, min(1000.0, size)), "fill": self._fill or self._stroke or "#000000",
                                  "stroke": "", "sw": 0})
            if iid:
                self._sel = [iid]
                self._tool = "select"
                self.changed.emit()

    def bucket_at(self, x: float, y: float) -> None:
        """Colour in the space around (x, y); on colour already put in, change it."""
        if self._locked():
            return
        colour = self._fill or self._stroke or "#000000"
        for s in reversed(self._shapes_here()):
            if s.get("bucket") and af.contains(s, x, y):
                if s.get("fill") != colour:
                    self._edit(lambda t: t.__setitem__("fill", colour), [s["id"]])
                return
        la = self._cur()
        layers = self._layers() if self._fill_all else [la]
        shape, said = af.bucket(self._doc["w"], self._doc["h"], layers, self._frame, self.lib(), x, y, colour, self._gap, self.origin())
        if said:
            self.said.emit(said, shape is None)
        if shape is not None:
            self.add_shape(shape, behind=True)

    def colour_at(self, x: float, y: float) -> str:
        """The colour showing at a point of the stage (stage units)."""
        img = QImage(1, 1, QImage.Format.Format_ARGB32)
        img.fill(QColor(self._doc["bg"]))
        p = QPainter(img)
        p.translate(-x - self.origin()[0], -y - self.origin()[1])
        if self._sym:
            p.translate(*self.origin())
            ad.render_layers(self._layers(), self._frame, p, self.lib())
        else:
            render(self._doc, self._frame, p, bg=False, camera=False)
        p.end()
        return QColor(img.pixel(0, 0)).name()

    def pick_at(self, x: float, y: float, which: str = "fill") -> None:
        c = self.colour_at(x, y)
        if which == "stroke":
            self._stroke = c
        else:
            self._fill = c
        self.changed.emit()

    def shape_under(self, x: float, y: float, slack: float = 6):
        la = self._cur()
        if la["kind"] != "art":
            return None
        shows, _, locked = ad.layer_states(self._layers())[la["id"]]
        if locked or not shows:
            return None
        for s in reversed(self._shapes_here()):
            if hit(s, x, y, slack, self.lib()):
                return s
        return None

    def choose(self, ids: list) -> None:
        self._sel = list(ids)
        self.changed.emit()
        self.painted.emit()

    def move_by(self, ids: list, dx: float, dy: float, keep: bool = True) -> None:
        if keep:
            self._edit(lambda s: (s.__setitem__("x", s["x"] + dx), s.__setitem__("y", s["y"] + dy)), ids)
        else:
            k = self._key_here()
            for s in k["shapes"]:
                if s["id"] in ids:
                    s["x"] += dx
                    s["y"] += dy
            self.painted.emit()

    def set_props(self, sid: str, props: dict) -> None:
        """(a drag on a handle, live: kept at its start)"""
        k = self._key_here()
        for s in k["shapes"]:
            if s["id"] == sid:
                s.update(props)
        self.painted.emit()

    def begin_drag(self) -> bool:
        if self._locked():
            return False
        self._keep()
        self._key_here()
        self._fit_length()
        return True

    def end_drag(self) -> None:
        self._done()

    def erase_at(self, x: float, y: float, slack: float = 10) -> None:
        s = self.shape_under(x, y, slack)
        if s is not None and not self._locked():
            self._keep()
            k = self._key_here()
            k["shapes"] = [t for t in k["shapes"] if t["id"] != s["id"]]
            self._sel = [i for i in self._sel if i != s["id"]]
            self._done()

    @Slot()
    def deleteChosen(self) -> None:
        if self._sel and not self._locked():
            self._keep()
            k = self._key_here()
            k["shapes"] = [s for s in k["shapes"] if s["id"] not in self._sel]
            self._sel = []
            self._done()

    @Slot()
    def duplicateChosen(self) -> None:
        if self._sel and not self._locked():
            self._keep()
            k = self._key_here()
            new = []
            for s in [s for s in k["shapes"] if s["id"] in self._sel]:
                c = copy.deepcopy(s)
                c["id"] = self._sid()
                c["x"] += 24
                c["y"] += 24
                k["shapes"].append(c)
                new.append(c["id"])
            self._sel = new
            self._done()

    @Slot(str)
    def arrange(self, how: str) -> None:
        """front, back: within this keyframe."""
        if self._sel and how in ("front", "back") and not self._locked():
            self._keep()
            k = self._key_here()
            chosen = [s for s in k["shapes"] if s["id"] in self._sel]
            rest = [s for s in k["shapes"] if s["id"] not in self._sel]
            k["shapes"] = rest + chosen if how == "front" else chosen + rest
            self._done()

    @Slot(str)
    def flip(self, which: str) -> None:
        """Mirror what's chosen side to side ("h") or upside down ("v")."""
        if which in ("h", "v"):
            key = "sx" if which == "h" else "sy"
            self._edit(lambda s: s.__setitem__(key, -s.get(key, 1)))

    @Slot(str, "QVariant")
    def setChosenText(self, key: str, value) -> None:
        """A chosen text's words ("text") or size ("size", points): it can be changed after it's put down (it was 72
        points for good, its words only by typing it again)."""
        if key == "size":
            try:
                v = max(6.0, min(1000.0, float(value)))
            except (TypeError, ValueError):
                return
            self._edit(lambda s: s.__setitem__("size", v) if s["kind"] == "text" else None)
        elif key == "text" and str(value).strip():
            v = str(value)[:2000]
            self._edit(lambda s: s.__setitem__("text", v) if s["kind"] == "text" else None)

    @Slot(float)
    def setChosenOpacity(self, value: float) -> None:
        v = max(0.0, min(1.0, float(value)))
        self._edit(lambda s: s.__setitem__("opacity", v))

    @Slot()
    def selectAll(self) -> None:
        if self._tool != "select":
            self._tool = "select"
        self.choose([s["id"] for s in self._shapes_here()])

    def chosen_shapes(self) -> list:
        return [s for s in self._shapes_here() if s["id"] in self._sel]

    # ------------------------------------------------------------------ motion paths
    def set_motion_path(self, pts: list) -> None:
        if self._locked():
            return
        la = self._cur()
        k, nxt = key_at(la, self._frame)
        if nxt is None:
            self.said.emit("A path needs somewhere to go: make a keyframe further along first (move the drawing there), then draw the path here.", True)
            return
        pts = thin(pts, 4.0)
        if len(pts) < 2:
            return
        self._keep()
        k["tween"] = "motion"
        k["path"] = [[round(q[0], 1), round(q[1], 1)] for q in pts]
        k.setdefault("orient", False)
        self._done()
        self.said.emit("It follows the path now. Turn Along Path makes it face the way it's going.", False)

    @Slot()
    def clearPath(self) -> None:
        if self._keyed():
            k, _ = key_at(self._cur(), self._frame)
            if k.get("path"):
                self._keep()
                k.pop("path", None)
                k.pop("orient", None)
                self._done()

    @Slot(bool)
    def setOrient(self, on: bool) -> None:
        if self._keyed():
            k, _ = key_at(self._cur(), self._frame)
            if k.get("path"):
                self._keep()
                k["orient"] = bool(on)
                self._done()

    # ------------------------------------------------------------------ symbols
    @Slot()
    def makeSymbol(self) -> None:
        """F8: what's chosen (or all of this layer here) becomes a symbol in the library, and an instance of it takes
        its place. Inside, it gets a timeline of its own."""
        if self._locked():
            return
        ids = list(self._sel) or [s["id"] for s in self._shapes_here()]
        if not ids:
            self.said.emit("Choose the drawings to make into a symbol first.", True)
            return
        self._keep()
        k = self._key_here()
        picked = [s for s in k["shapes"] if s["id"] in ids]
        r = QRectF()
        for s in picked:
            b = bounds(s, self.lib())
            r = b if r.isEmpty() else r.united(b)
        cx, cy = round(r.center().x(), 2), round(r.center().y(), 2)
        inner = []
        for s in _strip(picked):
            s["x"], s["y"] = s["x"] - cx, s["y"] - cy
            inner.append(s)
        n = 1
        while f"y{n}" in self.lib():
            n += 1
        sid = f"y{n}"
        names = {sym["name"] for sym in self.lib().values()}
        m = len(self.lib()) + 1
        while f"Symbol {m}" in names:
            m += 1
        self._doc.setdefault("symbols", {})[sid] = {"name": f"Symbol {m}", "length": 1, "layers": [dict(ad.new_layer("L1", "Layer 1"), keys=[ad.new_key(0, inner)])]}
        inst = {"id": self._sid(), "kind": "symbol", "sym": sid, "x": cx, "y": cy, "rot": 0, "sx": 1, "sy": 1, "opacity": 1, "play": "loop", "first": 0}
        at = min(k["shapes"].index(s) for s in picked)
        k["shapes"] = [s for s in k["shapes"] if s["id"] not in ids]
        k["shapes"].insert(at, inst)
        self._sel = [inst["id"]]
        self._tool = "select"
        self._done()
        self.said.emit(f"Made “Symbol {m}”. Double-click it to give it a timeline of its own: a blink, a walk, a wave.", False)

    @Slot(str)
    def editSymbol(self, sid: str) -> None:
        if sid == self._sym and sid:
            self.said.emit("That's the symbol you're in already.", False)
            return
        if sid in self.lib():
            self._play.stop()
            self._sound_stop()
            # where each level was, so leaving an inner symbol goes back to the one it's in (it went to the scene)
            self._outer = getattr(self, "_outer", [])
            self._outer.append((self._sym, self._frame, self._layer))
            if not self._sym:
                self._scene_at = (self._frame, self._layer)
            self._sym, self._frame, self._layer, self._sel, self._range = sid, 0, 0, [], None
            self._cam_view = False
            if self._tool == "camera":
                self._tool = "select"
            self.changed.emit()
            self.moved.emit()
            self.painted.emit()

    @Slot()
    def leaveSymbol(self) -> None:
        if self._sym:
            self._play.stop()
            outer = getattr(self, "_outer", [])
            back = outer.pop() if outer else ("", *self._scene_at)
            if back[0] and back[0] not in self.lib():         # (the one it was in has gone meanwhile: the scene)
                back, outer[:] = ("", *self._scene_at), []
            self._sym = back[0]
            self._frame, self._layer = back[1], back[2]
            self._frame = min(self._frame, self._tl()["length"] - 1)
            self._layer = min(self._layer, len(self._layers()) - 1)
            self._sel, self._range = [], None
            self.changed.emit()
            self.moved.emit()
            self.painted.emit()

    @Slot(str)
    def placeSymbol(self, sid: str) -> None:
        """An instance of a symbol in the middle of the stage, on this layer here."""
        if sid not in self.lib():
            return
        if self._sym and self._sym in ad.symbol_ids(self._doc, sid):
            self.said.emit("A symbol can't go inside itself.", True)
            return
        x, y = (0.0, 0.0) if self._sym else (self._doc["w"] / 2, self._doc["h"] / 2)
        iid = self.add_shape({"kind": "symbol", "sym": sid, "x": x, "y": y, "play": "loop", "first": 0})
        if iid:
            self._sel, self._tool = [iid], "select"
            self.changed.emit()
            self.painted.emit()

    @Slot(str, str)
    def renameSymbol(self, sid: str, name: str) -> None:
        if sid in self.lib() and name.strip():
            self._keep()
            self._doc["symbols"][sid]["name"] = name.strip()[:80]
            self._done(False)

    @Slot(str)
    def duplicateSymbol(self, sid: str) -> None:
        if sid in self.lib():
            self._keep()
            n = 1
            while f"y{n}" in self.lib():
                n += 1
            sym = copy.deepcopy(self.lib()[sid])
            sym["name"] += " copy"
            self._doc["symbols"][f"y{n}"] = sym
            self._done(False)

    @Slot(str)
    def deleteSymbol(self, sid: str) -> None:
        """A symbol out of the library, and every instance of it with it."""
        if sid not in self.lib():
            return
        self._keep()
        name = self._doc["symbols"][sid].get("name", "Symbol")
        used = sum(1 for tl in [self._doc] + list(self.lib().values()) for la in tl["layers"] for k in la.get("keys", [])
                   for s in k["shapes"] if s["kind"] == "symbol" and s.get("sym") == sid)
        del self._doc["symbols"][sid]
        if used:
            self.said.emit(f"Deleted “{name}” and the {used} place{'s' if used != 1 else ''} it was used. Undo brings it back.", False)
        for tl in [self._doc] + list(self.lib().values()):
            for la in tl["layers"]:
                for k in la.get("keys", []):
                    k["shapes"] = [s for s in k["shapes"] if not (s["kind"] == "symbol" and s.get("sym") == sid)]
        if self._sym == sid:
            self._sym, self._outer = "", []
            self._frame, self._layer = self._scene_at
        self._after_restore()

    @Slot(str, "QVariant")
    def setInstance(self, key: str, value) -> None:
        """How a chosen symbol plays: "play" loop | once | still, and "first", the frame of its own it starts on."""
        if key == "play" and value in ad.PLAYS:
            self._edit(lambda s: s.__setitem__("play", value) if s["kind"] == "symbol" else None)
        elif key == "first":                                        # (inside the symbol's own length: never wrapped round)
            def first(s):
                if s["kind"] == "symbol":
                    n = (self.lib().get(s.get("sym")) or {}).get("length", 1)
                    s["first"] = max(0, min(int(n) - 1, int(value)))
            self._edit(first)

    # ------------------------------------------------------------------ Make It Move
    @Slot(str)
    def makeItMove(self, pid: str) -> None:
        """A ready-made motion for what's chosen (or everything on this layer here), starting here: keyframes and
        tweens made, ready to play and change."""
        moves = self._moves()
        if pid not in moves or self._locked():
            return
        la = self._cur()
        ids = list(self._sel) or [s["id"] for s in self._shapes_here()]
        if not ids:
            self.said.emit("Draw something first (or choose it), then pick how it should move.", True)
            return
        f0, fps = self._frame, self._doc["fps"]
        length, poses = moves[pid](fps)
        self._keep()
        orig = {s["id"]: copy.deepcopy(s) for s in _strip(shapes_at(la, f0)) if s["id"] in ids}
        frames = []
        for at, how, change in poses:
            f = f0 + round(at * length)
            k = self._make_key(la, f)
            for s in k["shapes"]:
                if s["id"] in orig:
                    o = orig[s["id"]]
                    s.update({key: o[key] for key in ("x", "y", "sx", "sy", "rot", "opacity") if key in o})   # (each pose from how it was)
                    s.update(change(o, self._doc))
            k["tween"], k["ease"] = ("motion", how) if at < 1 else ("", "linear")
            frames.append(f)
        self._tl()["length"] = max(self._tl()["length"], max(frames) + 1)
        self._done()
        name = next(p["name"] for p in PRESETS if p["id"] == pid)
        self.said.emit(f"{name}: {round(length / fps, 1)} s from here. Press Enter to watch; change any keyframe to make it your own.", False)

    @staticmethod
    def _moves() -> dict:
        """Each motion: (how many frames, [(how far in 0–1, the easing from there, what changes)])."""
        same = lambda s, d: {}                                           # noqa: E731
        return {
            "fadein": lambda fps: (fps, [(0, "out", lambda s, d: {"opacity": 0}), (1, "", same)]),
            "fadeout": lambda fps: (fps, [(0, "in", same), (1, "", lambda s, d: {"opacity": 0})]),
            "pop": lambda fps: (round(fps * 0.6), [(0, "out", lambda s, d: {"sx": s["sx"] * 0.15, "sy": s["sy"] * 0.15, "opacity": 0}),
                                                   (0.65, "inout", lambda s, d: {"sx": s["sx"] * 1.12, "sy": s["sy"] * 1.12}), (1, "", same)]),
            "slidein": lambda fps: (fps, [(0, "back", lambda s, d: {"x": s["x"] - d["w"] * 0.6, "opacity": 0}), (1, "", same)]),
            "drop": lambda fps: (round(fps * 1.2), [(0, "bounce", lambda s, d: {"y": s["y"] - d["h"] * 0.6}), (1, "", same)]),
            "squash": lambda fps: (fps, [(0, "out", same), (0.2, "out", lambda s, d: {"sx": s["sx"] * 1.18, "sy": s["sy"] * 0.82, "y": s["y"] + 8}),
                                         (0.5, "in", lambda s, d: {"sx": s["sx"] * 0.9, "sy": s["sy"] * 1.14, "y": s["y"] - d["h"] * 0.18}),
                                         (0.8, "out", lambda s, d: {"sx": s["sx"] * 1.2, "sy": s["sy"] * 0.8, "y": s["y"] + 8}), (1, "", same)]),
            "float": lambda fps: (fps * 2, [(0, "inout", same), (0.5, "inout", lambda s, d: {"y": s["y"] - 30}), (1, "", same)]),
            "pulse": lambda fps: (fps, [(0, "inout", same), (0.5, "inout", lambda s, d: {"sx": s["sx"] * 1.15, "sy": s["sy"] * 1.15}), (1, "", same)]),
            "spin": lambda fps: (fps, [(0, "inout", same), (1, "", lambda s, d: {"rot": s.get("rot", 0) + 360})]),
            "shake": lambda fps: (max(6, fps // 2), [(i / 6, "linear", (lambda o: lambda s, d: {"x": s["x"] + o})(o))
                                                     for i, o in enumerate([0, -14, 12, -9, 6, -3])] + [(1, "", same)]),
        }

    # ------------------------------------------------------------------ the start screen and tips
    def _fresh(self, doc: dict) -> bool:
        """Another animation in place of the open one: the open one saved first. If it can't be (a full disk, a
        folder that can't be written), a copy goes beside Flipbook's own files and that's said; if even that can't
        be written, the open one stays open and nothing is replaced."""
        if not self._keep_safe():
            return False
        self._play.stop()
        self._sound_stop()
        self._players.clear()
        self._release_lock()
        self._opened_elsewhere, self._seen = False, None
        self._doc, self._path, self._dirty = doc, None, False
        self._opened_count += 1
        self._frame, self._layer, self._sel, self._range, self._undo, self._redo = 0, 0, [], None, [], []
        self._sym, self._cam_view = "", False
        self._clip = None                                           # (frames copied from the last animation don't paste into this one)
        if isinstance(getattr(self, "_lip", None), dict):           # nor does its lip sync's sound and mapping carry over
            self._lip.update(sound="", map={})
        self._layer = next((i for i, la in enumerate(doc["layers"]) if la["kind"] == "art"), 0)
        ids = [int(s["id"][1:]) for tl in [doc] + list(doc.get("symbols", {}).values()) for la in tl["layers"] for k in la.get("keys", [])
               for s in k["shapes"] if str(s.get("id", ""))[1:].isdigit()]
        self._next = max(ids + [0]) + 1
        self._start = False
        self.changed.emit()
        self.moved.emit()
        self.painted.emit()
        self._read_sounds()
        return True

    def _keep_safe(self) -> bool:
        """Saved, or (when saving fails) kept as a private recovery copy, or False: then nothing must replace it."""
        if self.save():
            return True
        import huginn_store
        name = (self._path.stem if self._path else "Untitled Animation") + time.strftime(" (unsaved %Y-%m-%d %H.%M)")
        folders = [RECOVERY]
        rt = os.environ.get("XDG_RUNTIME_DIR")
        if rt:
            folders.append(Path(rt) / "huginn-flipbook-recovery")
        for folder in folders:
            claimed = None
            try:
                folder.mkdir(mode=0o700, parents=True, exist_ok=True)
                with contextlib.suppress(OSError):
                    if folder.stat().st_mode & 0o077:
                        os.chmod(folder, 0o700)
                claimed = _claim_file(folder, name, ".hanim")
                huginn_store.write_json(claimed, self._doc, mode=0o600)
                # Keep _dirty True until the real document file is saved.
                self.said.emit(f"It couldn't be saved where it was, so a copy is kept: {claimed}", True)
                return True
            except OSError:
                if claimed is not None:
                    claimed.unlink(missing_ok=True)
                continue
        self.said.emit("The animation couldn't be saved anywhere, so it stays open: free some space and save it.", True)
        return False

    @Slot()
    def newDoc(self) -> None:
        self._fresh(new_doc())

    @Slot(str)
    def startFrom(self, tid: str) -> None:
        """A new animation from one of the start screen's sizes."""
        t = next((t for t in starters.TEMPLATES if t["id"] == tid), starters.TEMPLATES[0])
        self._fresh(starters.from_template(tid))
        self._onion = t["onion"]
        self._tool = "brush"
        self.changed.emit()

    @Slot(str)
    def openStarter(self, sid: str) -> None:
        """A starter scene, as a new animation (saved as you change it, under its own name)."""
        self._fresh(starters.starter(sid))
        self._tool = "select"
        self.changed.emit()

    @Slot()
    def showStartScreen(self) -> None:
        self._start = True
        self.changed.emit()

    @Slot()
    def closeStart(self) -> None:
        self._start = False
        self.changed.emit()

    @Slot()
    def nextTip(self) -> None:
        self._tip = min(TIPS, self._tip + 1)
        if not self._demo:
            self._settings.setValue("tips", self._tip)
        self.changed.emit()

    @Slot()
    def skipTips(self) -> None:
        self._tip = TIPS
        if not self._demo:
            self._settings.setValue("tips", self._tip)
        self.changed.emit()

    @Slot()
    def showTips(self) -> None:
        self._tip = 0
        self.changed.emit()

    def _remember(self) -> None:
        if self._path is None or self._demo:
            return
        raw = self._settings.value("recent", []) or []
        raw = [raw] if isinstance(raw, str) else list(raw)
        p = str(self._path)
        self._settings.setValue("recent", [p] + [x for x in raw if x != p][:11])

    # ------------------------------------------------------------------ files
    def _docs_dir(self) -> Path:
        d = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation) or str(Path.home() / "Documents")
        return Path(d)

    def _release_lock(self) -> None:
        if self._lock_fd >= 0:
            try:
                os.close(self._lock_fd)
            except OSError:
                pass
            self._lock_fd = -1

    def _take_lock(self, path: Path) -> str:
        self._release_lock()
        if self._demo or path is None:
            return "unsupported"
        status, fd = _try_open_lock(path)
        if status == "ok":
            self._lock_fd = fd
        return status

    def __del__(self):
        if getattr(self, "_lock_fd", -1) >= 0:
            try:
                os.close(self._lock_fd)
            except OSError:
                pass
            self._lock_fd = -1

    @Slot(str)
    def open(self, path: str) -> None:
        path = _local(path)
        try:
            if Path(path).stat().st_size > (256 << 20):
                raise ValueError("it's far bigger than an animation file")
            notes = []
            doc = clean(json.loads(Path(path).read_text(encoding="utf-8")), notes)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError, RecursionError) as err:
            self.said.emit(f"Couldn't open it: {getattr(err, 'strerror', None) or err}", True)
            return
        if not self._fresh(doc):
            return
        self._path = Path(path)
        self._seen = _stamp(str(self._path))
        if self._take_lock(self._path) == "busy":
            self._opened_elsewhere = True
            self.said.emit(
                f"“{self._path.stem}” is already open in another window. "
                "Saving here will keep your edits in a separate copy so the other window's work isn't overwritten.",
                True,
            )
        elif notes:                                                 # (said before anything is saved over it)
            self.said.emit(f"Opened, but Flipbook left out {notes[0]}" + (f" and {len(notes) - 1} more like it" if len(notes) > 1 else "")
                           + ". Saving keeps it without them: Save As keeps the original.", True)
        self._remember()
        self.changed.emit()

    @Slot(result=bool)
    def save(self) -> bool:
        """Saved (True), or said why not (False). Nothing to save is saved."""
        if self._demo or not self._dirty:
            return True
        claimed = None
        try:
            import huginn_store
            if self._path is None:
                claimed = _claim_file(self._docs_dir(), "Untitled Animation", ".hanim")
                huginn_store.write_json(claimed, self._doc, mode=None)
                self._path = claimed
                claimed = None
                self._opened_elsewhere = False
                self._take_lock(self._path)
            else:
                if self._opened_elsewhere and self._take_lock(self._path) != "busy":
                    if self._seen is None or _stamp(str(self._path)) == self._seen:
                        self._opened_elsewhere = False
                changed_on_disk = self._seen is not None and self._path.exists() and _stamp(str(self._path)) != self._seen
                if self._opened_elsewhere or changed_on_disk:
                    folder = self._path.parent if os.access(self._path.parent, os.W_OK) else self._docs_dir()
                    old_name = self._path.name
                    claimed = _claim_file(folder, f"{self._path.stem} (my changes)", self._path.suffix or ".hanim")
                    huginn_store.write_json(claimed, self._doc, mode=None)
                    self._path = claimed
                    claimed = None
                    self._opened_elsewhere = False
                    self._take_lock(self._path)
                    self.said.emit(
                        f"“{old_name}” is open or was changed in another window. Your version is saved beside it as "
                        f"“{self._path.name}”; the original is untouched.",
                        True,
                    )
                else:
                    huginn_store.write_json(self._path, self._doc, mode=None)
            self._seen = _stamp(str(self._path))
            self._dirty = False
            self._remember()
        except OSError as err:
            if claimed is not None:
                claimed.unlink(missing_ok=True)
            self.said.emit(f"Couldn't save: {err.strerror or err}", True)
            self.changed.emit()
            return False
        self.changed.emit()
        return True

    @Slot(str)
    def rename(self, name: str) -> None:
        """A name for the animation: its file takes it (in the same folder; never over another file)."""
        asked = str(name).strip()
        name = "".join(ch for ch in asked if ch not in '/\\\0:*?"<>|')[:120].strip()
        if not name and asked:                                  # (only characters a file name can't have: said, not ignored)
            self.said.emit("A file can't be called that: / \\ : * ? \" < > | can't be in its name.", True)
            return
        if not name or self._demo:
            return
        self._dirty = True
        if not self.save() or self._path is None:
            return
        new = self._path.with_name(name + ".hanim")
        if new == self._path:
            return
        if new.exists():
            self.said.emit(f"There's already an animation called “{name}” there.", True)
            return
        old = self._path
        self._release_lock()
        try:
            old.rename(new)
            self._path = new
            self._take_lock(new)
            self._seen = _stamp(str(new))
            self._remember()
        except OSError as err:
            self._take_lock(old)
            self.said.emit(f"Couldn't rename it: {err.strerror or err}", True)
        self.changed.emit()

    @Slot(str, result=bool)
    @Slot(str, bool, result=bool)
    def saveAs(self, path: str, replace: bool = False) -> bool:
        """A copy somewhere else, which is then the file being worked on: only once it's written (a folder that
        can't be written leaves the animation where it was). `replace`: the person was asked about this very file and
        said Replace. Without it, a file that's there is left alone and the copy gets the next free name."""
        path = _local(path)
        if not path.endswith(".hanim"):
            path, replace = path + ".hanim", False                  # (another name than the one asked about)
        target = Path(path)
        existed = False
        # Paths from the Save window (replace=True) must never recreate a vanished folder or silently write
        # "<name> 2.hanim" when the chosen target has since become a folder, link, pipe, or device.
        if replace:
            if not target.parent.is_dir():
                self.said.emit("That folder isn't there any more. Choose another one.", True)
                return False
            try:
                lst = os.lstat(target)
            except FileNotFoundError:
                lst = None
            except OSError as err:
                self.said.emit(f"Couldn't save it there: {err.strerror or err}", True)
                return False
            if lst is not None:
                if not stat.S_ISREG(lst.st_mode):
                    self.said.emit("That isn't a regular file any more, so nothing was saved. Choose another name.", True)
                    return False
                existed = True
        lock_status, lock_fd = "held", -1
        if replace and existed and not (target == self._path and self._lock_fd >= 0):
            lock_status, lock_fd = _try_open_lock(target)
            if lock_status == "busy":
                self.said.emit(f"“{target.stem}” is open in another window, so it wasn't replaced. Close it there, or choose another name.", True)
                return False
        # sounds named from the old folder are named from the new one (or in full): they still play from there
        moved = copy.deepcopy(self._doc)
        for la in moved["layers"]:
            if la.get("kind") == "sound" and la["sound"].get("file"):
                full = Path(self._sound_file(la)).resolve()
                try:
                    la["sound"]["file"] = str(full.relative_to(target.parent.resolve()))
                except (ValueError, OSError):
                    la["sound"]["file"] = str(full)
        claimed = None
        try:
            import huginn_store
            if target != self._path and not replace:
                claimed = _claim_file(target.parent, target.stem, target.suffix or ".hanim")
                target = claimed
            huginn_store.write_json(target, moved, mode=None)
            claimed = None
        except OSError as err:
            if claimed is not None:
                claimed.unlink(missing_ok=True)
            if lock_fd >= 0:
                os.close(lock_fd)
            self.said.emit(f"Couldn't save it there: {err.strerror or err}", True)
            return False
        self._doc = moved
        self._path, self._dirty = target, False
        self._opened_elsewhere = False
        if lock_fd >= 0:                                            # the replaced file's lock is this window's already
            self._release_lock()
            self._lock_fd = lock_fd
        else:
            self._take_lock(target)
        self._seen = _stamp(str(target))
        self._remember()
        self.changed.emit()
        return True

    # ------------------------------------------------------------------ exporting
    @Slot(str, "QVariant")
    def setExportOption(self, key: str, value) -> None:
        """bg (False: see-through), scale (0.25–4), range ("all" | "chosen": the frames chosen in the timeline)."""
        if key == "bg":
            self._export_opts["bg"] = bool(value)
        elif key == "scale":
            self._export_opts["scale"] = max(0.25, min(4.0, float(value)))
        elif key == "range" and value in ("all", "chosen"):
            self._export_opts["range"] = value
        self.changed.emit()

    @Slot(str, str)
    def exportTo(self, kind: str, path: str) -> None:
        """One of huginn_animate_export's kinds, in the background."""
        path = _local(path)
        if kind not in ax.KINDS:
            return
        if self._export:                                            # (one at a time: said, not a click that does nothing)
            self.said.emit("An export is already being made: wait for it, or stop it.", True)
            return
        if kind in ax.VIDEO and not ax.shutil.which("ffmpeg"):
            self.said.emit("Exporting video needs ffmpeg, which isn't installed.", True)
            return
        doc = copy.deepcopy(self._doc)
        base0 = self._path.parent if self._path else None
        lost = [la["name"] for la in doc["layers"] if kind in ax.VIDEO and la.get("kind") == "sound" and la.get("sound", {}).get("file")
                and not ((base0 / la["sound"]["file"]) if base0 is not None and not Path(la["sound"]["file"]).is_absolute() else Path(la["sound"]["file"])).is_file()]
        self._export_lost = lost                                    # (a sound whose file has moved is left out: said when it's done)
        opts = {"bg": self._export_opts["bg"], "scale": self._export_opts["scale"]}
        if self._export_opts["range"] == "chosen" and self._range and not self._sym:
            opts["range"] = [self._range[1], self._range[2]]
        self._export = (kind, 0.0)
        self._export_cancel = False
        self.changed.emit()
        base = self._path.parent if self._path else None
        threading.Thread(target=self._export_work, args=(doc, kind, Path(path), opts, base), daemon=True).start()

    _exported = Signal(str, str)
    _exportStep = Signal(float)

    def _export_work(self, doc: dict, kind: str, out: Path, opts: dict, base) -> None:
        def step(f):
            if getattr(self, "_export_cancel", False):
                raise ax.Cancelled()
            self._exportStep.emit(f)
        try:
            self._exported.emit(ax.export(doc, kind, out, opts, step, base), "")
        except ax.Cancelled:
            self._exported.emit(str(out), "stopped")
        except Exception as err:                                    # noqa: BLE001
            self._exported.emit(str(out), str(getattr(err, "strerror", None) or err))

    @Slot()
    def cancelExport(self) -> None:
        """Stop the export being made (what it had written is taken away)."""
        if self._export:
            self._export_cancel = True

    def _export_step(self, f: float) -> None:
        if self._export and f - self._export[1] >= 0.02:
            self._export = (self._export[0], f)
            self.changed.emit()

    def _export_done(self, where: str, problem: str) -> None:
        kind = self._export[0] if self._export else ""
        self._export = None
        if problem == "stopped":
            self.said.emit("The export was stopped.", False)
        elif problem:
            self.said.emit(f"Couldn't export: {problem}", True)
        elif kind == "sheet":
            self.said.emit(f"Sprite sheet in {Path(where).parent}: the PNG, a JSON of where each frame is, and a Godot SpriteFrames (.tres).", False)
        else:
            lost = getattr(self, "_export_lost", [])
            self.said.emit(f"Exported to {where}" + (f", without {', '.join('“' + n + '”' for n in lost[:3])}: "
                                                     f"{'its file isn' if len(lost) == 1 else 'their files aren'}'t where {'it' if len(lost) == 1 else 'they'} were" if lost else ""), bool(lost))
        self.changed.emit()

    @Slot(str, result=str)
    def suggestedExport(self, kind: str) -> str:
        """Where an export goes: videos in Videos, the rest in Pictures, named after the animation, never over another."""
        where = QStandardPaths.StandardLocation.MoviesLocation if kind in ax.VIDEO else QStandardPaths.StandardLocation.PicturesLocation
        folder = Path(QStandardPaths.writableLocation(where) or Path.home())
        name = self._path.stem if self._path else "Untitled Animation"
        ext = {"png": "", "sheet": ".png", "apng": ".png", "webp": ".webp", "svg": ".svg"}.get(kind, "." + kind)
        tail = {"png": " frames", "sheet": " sprite sheet", "apng": " animated"}.get(kind, "")
        def free(out: Path) -> bool:                                # (a sprite sheet's .json and .tres count too)
            return not out.exists() and (kind != "sheet" or not (out.with_suffix(".json").exists() or out.with_suffix(".tres").exists()))
        for n in range(1, 1000):
            stem = (name if n == 1 else f"{name} {n}") + tail
            out = folder / (stem + ext)
            if free(out):
                return str(out)
        return str(folder / f"{name}{tail} {time.strftime('%Y-%m-%d %H.%M.%S')}{ext}")   # never the first one again

    @Slot(result=bool)
    def leaving(self) -> bool:
        """The window closing: the animation saved first (or a copy kept). False keeps the window open."""
        self._play.stop()
        self._sound_stop()
        ok = self._keep_safe()
        if ok:
            self._release_lock()
        return ok


# ---------------------------------------------------------------------------------------------- the stage
class AnimStage(QQuickPaintedItem):
    """The stage, in the view: fitted, zoomed and panned; the frame (the frames around it faint when onion skin is
    on, blue before and orange after); the camera's frame; a tween's motion path; what's chosen with its handles; and
    the tools as they draw."""
    backendChanged = Signal()
    viewChanged = Signal()
    textWanted = Signal(float, float, float, float)                # (view x, y; stage x, y): where a text tool click wants words

    def __init__(self, parent=None):
        super().__init__(parent)
        self._app = None
        self._drag = None
        self._pen = None                                           # the pen's shape so far: {"pts", "h" (out handles), "i" (in handles)}
        self._hover = None
        self._zoom, self._ox, self._oy = 1.0, 0.0, 0.0             # (on top of fitting the view)
        self._space = False
        self.setAcceptedMouseButtons(Qt.MouseButton.LeftButton | Qt.MouseButton.MiddleButton)
        self.setAcceptHoverEvents(True)
        self.setAntialiasing(True)
        self.setActiveFocusOnTab(True)
        self.widthChanged.connect(self.update)
        self.heightChanged.connect(self.update)

    def _get_backend(self):
        return self._app

    def _set_backend(self, app):
        if app is self._app:
            return
        self._app = app
        if app is not None:
            app.painted.connect(self.update)
        self.backendChanged.emit()
        self.update()

    backend = Property(QObject, _get_backend, _set_backend, notify=backendChanged)
    zoom = Property(float, lambda self: self._zoom, notify=viewChanged)

    def _base(self):
        doc = self._app.doc
        pad = 24
        return max(0.01, min((self.width() - 2 * pad) / doc["w"], (self.height() - 2 * pad) / doc["h"]))

    def _fit(self):
        doc = self._app.doc
        k = self._base() * self._zoom
        return k, (self.width() - doc["w"] * k) / 2 + self._ox, (self.height() - doc["h"] * k) / 2 + self._oy

    def to_stage(self, x: float, y: float):
        """A point in the view, in the units shapes are in (stage units; inside a symbol, around its middle)."""
        k, ox, oy = self._fit()
        o = self._app.origin()
        return (x - ox) / k - o[0], (y - oy) / k - o[1]

    def _zoom_to(self, z: float, around=None) -> None:
        z = max(0.1, min(16.0, z))
        if around is None:
            around = QPointF(self.width() / 2, self.height() / 2)
        k0, ox0, oy0 = self._fit()
        sx, sy = (around.x() - ox0) / k0, (around.y() - oy0) / k0
        self._zoom = z
        k1, ox1, oy1 = self._fit()
        self._ox += around.x() - (ox1 + sx * k1)
        self._oy += around.y() - (oy1 + sy * k1)
        self.viewChanged.emit()
        self.update()

    @Slot()
    def zoomIn(self) -> None:
        self._zoom_to(self._zoom * 1.25)

    @Slot()
    def zoomOut(self) -> None:
        self._zoom_to(self._zoom / 1.25)

    @Slot()
    def fitView(self) -> None:
        self._zoom, self._ox, self._oy = 1.0, 0.0, 0.0
        self.viewChanged.emit()
        self.update()

    @Slot()
    def actualSize(self) -> None:
        if self._app is not None:
            self._zoom_to(1.0 / self._base())

    # ---- drawing it
    def paint(self, p: QPainter) -> None:
        if self._app is None:
            return
        a = self._app
        doc = a.doc
        k, ox, oy = self._fit()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(ox, oy)
        p.scale(k, k)
        p.fillRect(QRectF(4 / k, 6 / k, doc["w"], doc["h"]), QColor(0, 0, 0, 60))       # its shadow
        p.fillRect(QRectF(0, 0, doc["w"], doc["h"]), QColor(doc["bg"]))
        p.save()
        p.setClipRect(QRectF(0, 0, doc["w"], doc["h"]))
        o = a.origin()
        if a._sym:
            p.translate(*o)
            layers, lib = a._layers(), a.lib()
            if a.onion and not a.playing:
                self._onion(p, layers, lib, a)
            ad.render_layers(layers, a.frame, p, lib)
        else:
            if a.onion and not a.playing and not a.camView:
                self._onion(p, doc["layers"], a.lib(), a)
            render(doc, a.frame, p, bg=False, camera=a.camView)
        p.restore()
        if a._sym:                                                  # a symbol's middle
            pen = QPen(QColor("#7B61FF"), 1.5 / k)
            p.setPen(pen)
            p.drawLine(QPointF(o[0] - 14 / k, o[1]), QPointF(o[0] + 14 / k, o[1]))
            p.drawLine(QPointF(o[0], o[1] - 14 / k), QPointF(o[0], o[1] + 14 / k))
        if a.playing:
            return
        if not a._sym and not a.camView and ad.camera_layer(doc) is not None and ad.camera_layer(doc)["visible"]:
            self._camera_frame(p, a, k)
        p.save()
        p.translate(*o)
        self._path_overlay(p, a, k)
        self._chosen(p, a, k)
        self._drawing(p, a, k)
        p.restore()

    def _onion(self, p: QPainter, layers: list, lib: dict, a) -> None:
        states = ad.layer_states(layers)
        for d in list(range(-a.onionBefore, 0)) + list(range(1, a.onionAfter + 1)):
            f = a.frame + d
            if 0 <= f < a.length:
                tint = BEFORE if d < 0 else AFTER
                alpha = 0.32 * (1 - (abs(d) - 1) / max(1, max(a.onionBefore, a.onionAfter) + 1))
                for la in reversed(layers):
                    if la["kind"] == "art" and states[la["id"]][0]:
                        for s in shapes_at(la, f):
                            draw_shape(p, s, tint, alpha, lib)

    def _camera_frame(self, p: QPainter, a, k: float) -> None:
        doc = a.doc
        cam = a.cam_here()
        inv, _ = ad.cam_transform(doc, cam).inverted()
        poly = inv.map(QRectF(0, 0, doc["w"], doc["h"]))
        pen = QPen(QColor("#E5484D"), 2.5 / k, Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPolygon(poly)
        p.setPen(QColor("#E5484D"))
        f = p.font()
        f.setPixelSize(max(1, round(13 / k)))
        p.setFont(f)
        p.drawText(poly.at(0) + QPointF(8 / k, 18 / k), "Camera")

    def _path_overlay(self, p: QPainter, a, k: float) -> None:
        la = a._cur()
        if la["kind"] != "art":
            return
        kk, nxt = key_at(la, a.frame)
        if kk.get("path") and nxt is not None and kk.get("tween") == "motion":
            line = ad.polyline(kk["path"])
            pen = QPen(QColor("#7B61FF"), 2.5 / k, Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            path = QPainterPath()
            path.moveTo(*line[0])
            for q in line[1:]:
                path.lineTo(*q)
            p.drawPath(path)
            p.setBrush(QBrush(QColor("#7B61FF")))
            for q in (line[0], line[-1]):
                p.drawEllipse(QPointF(*q), 6 / k, 6 / k)

    def _box(self, s: dict, k: float, lib: dict) -> QRectF:
        if s["kind"] == "symbol":
            sym = lib.get(s.get("sym"))
            r = ad.timeline_bounds(sym["layers"], ad.symbol_frame(sym, s), lib) if sym else QRectF(-20, -20, 40, 40)
            if r.isEmpty():
                r = QRectF(-20, -20, 40, 40)
        else:
            r = shape_path(s).boundingRect()
        sc = max(1e-6, (abs(s.get("sx", 1)) + abs(s.get("sy", 1))) / 2)
        m = 4 / (k * sc)
        return r.adjusted(-m, -m, m, m)

    def _handles(self, s: dict, k: float, lib: dict) -> dict:
        r = self._box(s, k, lib)
        m = shape_matrix(s)
        c = r.center()
        out = {"tl": m.map(r.topLeft()), "tr": m.map(r.topRight()), "br": m.map(r.bottomRight()), "bl": m.map(r.bottomLeft()),
               "l": m.map(QPointF(r.left(), c.y())), "r": m.map(QPointF(r.right(), c.y())), "t": m.map(QPointF(c.x(), r.top())), "b": m.map(QPointF(c.x(), r.bottom()))}
        top, centre = out["t"], m.map(c)
        v = QPointF(top.x() - centre.x(), top.y() - centre.y())
        n = math.hypot(v.x(), v.y()) or 1
        out["knob"] = QPointF(top.x() + v.x() / n * 28 / k, top.y() + v.y() / n * 28 / k)
        out["poly"] = m.map(r)
        return out

    def _knob(self, s: dict, k: float) -> QPointF:
        """Where a chosen shape's turning knob is."""
        return self._handles(s, k, self._app.lib())["knob"]

    def _chosen(self, p: QPainter, a, k: float) -> None:
        handle = 9 / k
        lib = a.lib()
        for s in a.chosen_shapes():
            h = self._handles(s, k, lib)
            pen = QPen(QColor("#2F81F7"), 1.5 / k)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPolygon(h["poly"])
            p.drawLine(h["t"], h["knob"])
            p.setBrush(QBrush(QColor("#FFFFFF")))
            for name in ("tl", "tr", "br", "bl"):
                q = h[name]
                p.drawRect(QRectF(q.x() - handle / 2, q.y() - handle / 2, handle, handle))
            for name in ("l", "r", "t", "b"):
                q = h[name]
                p.drawEllipse(q, handle / 2.6, handle / 2.6)
            p.drawEllipse(h["knob"], handle / 1.6, handle / 1.6)

    def _drawing(self, p: QPainter, a, k: float) -> None:
        d = self._drag
        if d and d["kind"] in ("rect", "ellipse", "line"):
            p.setPen(QPen(QColor("#2F81F7"), 1.5 / k, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            x0, y0, x1, y1 = d["from"][0], d["from"][1], d["to"][0], d["to"][1]
            if d["kind"] == "line":
                p.drawLine(QPointF(x0, y0), QPointF(x1, y1))
            elif d["kind"] == "ellipse":
                p.drawEllipse(QRectF(QPointF(x0, y0), QPointF(x1, y1)).normalized())
            else:
                p.drawRect(QRectF(QPointF(x0, y0), QPointF(x1, y1)).normalized())
        if d and d["kind"] in ("brush", "path") and len(d["pts"]) > 1:
            if d["kind"] == "brush" and d.get("w"):
                p.fillPath(ad.stroke_outline(d["pts"], d["w"], a.strokeWidth), QColor(a.stroke or a.fill or "#000000"))
            else:
                pen = QPen(QColor(a.stroke or a.fill or "#000000") if d["kind"] == "brush" else QColor("#7B61FF"), a.strokeWidth if d["kind"] == "brush" else 3 / k)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                if d["kind"] == "path":
                    pen.setStyle(Qt.PenStyle.DashLine)
                p.setPen(pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                path = QPainterPath()
                path.moveTo(*d["pts"][0])
                for q in d["pts"][1:]:
                    path.lineTo(*q)
                p.drawPath(path)
        pen_ = self._pen
        if pen_ and pen_["pts"]:
            path = self._pen_path(pen_, self._hover)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(a.stroke or "#2F81F7"), max(1.5 / k, a.strokeWidth)))
            p.drawPath(path)
            p.setPen(QPen(QColor("#2F81F7"), 1.2 / k))
            for i, q in enumerate(pen_["pts"]):
                for hnd in (pen_["h"][i], pen_["i"][i]):
                    if hnd != q:
                        p.drawLine(QPointF(*q), QPointF(*hnd))
                        p.drawEllipse(QPointF(*hnd), 3.5 / k, 3.5 / k)
                p.setBrush(QBrush(QColor("#FFFFFF" if i else "#2F81F7")))
                p.drawRect(QRectF(q[0] - 4 / k, q[1] - 4 / k, 8 / k, 8 / k))
                p.setBrush(Qt.BrushStyle.NoBrush)

    @staticmethod
    def _pen_path(pen_: dict, hover=None, closed: bool = False) -> QPainterPath:
        pts, hs, ins = pen_["pts"], pen_["h"], pen_["i"]
        path = QPainterPath()
        path.moveTo(*pts[0])
        for i in range(1, len(pts)):
            path.cubicTo(QPointF(*hs[i - 1]), QPointF(*ins[i]), QPointF(*pts[i]))
        if closed:
            path.cubicTo(QPointF(*hs[-1]), QPointF(*ins[0]), QPointF(*pts[0]))
        elif hover is not None:
            path.cubicTo(QPointF(*hs[-1]), QPointF(*hover), QPointF(*hover))
        return path

    def _handle_at(self, x: float, y: float):
        """A chosen shape's knob, corner or side under the pointer: ("turn"|"size"|"sizex"|"sizey", shape)."""
        k, _, _ = self._fit()
        near = 10 / k
        lib = self._app.lib()
        for s in self._app.chosen_shapes():
            h = self._handles(s, k, lib)
            if math.hypot(h["knob"].x() - x, h["knob"].y() - y) <= near:
                return "turn", s
            for name, what in (("tl", "size"), ("tr", "size"), ("br", "size"), ("bl", "size"), ("l", "sizex"), ("r", "sizex"), ("t", "sizey"), ("b", "sizey")):
                q = h[name]
                if math.hypot(q.x() - x, q.y() - y) <= near:
                    return what, s
        return None, None

    # ---- the pointer
    def _pressure(self, e) -> float:
        """A pen tablet's pressure (0–1), or None for a mouse."""
        try:
            from PySide6.QtGui import QInputDevice
            dev = e.pointingDevice()
            if dev is not None and dev.type() in (QInputDevice.DeviceType.Stylus, QInputDevice.DeviceType.Airbrush):
                pts = e.points()
                if pts:
                    return max(0.05, min(1.0, pts[0].pressure()))
        except (AttributeError, RuntimeError):
            pass
        return None

    def mousePressEvent(self, e) -> None:
        if self._app is None or self._app.playing:
            e.ignore()
            return
        self.forceActiveFocus()
        a = self._app
        if e.button() == Qt.MouseButton.MiddleButton or self._space or a.tool == "hand":
            self._drag = {"kind": "pan", "from": (e.position().x(), e.position().y()), "o": (self._ox, self._oy)}
            return
        x, y = self.to_stage(e.position().x(), e.position().y())
        tool = a.tool
        mods = e.modifiers()
        if mods & Qt.KeyboardModifier.AltModifier and tool in ("brush", "bucket", "pen", "rect", "ellipse"):
            a.pick_at(x, y, "stroke" if tool == "brush" else "fill")
            return
        if tool == "camera":
            if a.cam_begin():
                self._drag = {"kind": "cam", "from": self.to_stage_raw(e.position()), "cam": dict(a.cam_here()), "turn": bool(mods & Qt.KeyboardModifier.ShiftModifier)}
            return
        if a.camView and tool != "select":
            a._locked()
            return
        if tool == "select":
            what, s = self._handle_at(x, y)
            if s is not None:
                if a.begin_drag():
                    self._drag = {"kind": what, "id": s["id"], "start": dict(s), "from": (x, y)}
                return
            s = a.shape_under(x, y)
            if s is None:
                a.choose([])
                self._drag = None
                return
            if mods & Qt.KeyboardModifier.ShiftModifier:
                a.choose([i for i in a.selection if i != s["id"]] if s["id"] in a.selection else a.selection + [s["id"]])
            elif s["id"] not in a.selection:
                a.choose([s["id"]])
            if a.begin_drag():
                self._drag = {"kind": "move", "ids": list(a.selection), "from": (x, y), "last": (x, y), "moved": False}
        elif tool in ("brush", "path"):
            pr = self._pressure(e)
            self._drag = {"kind": tool, "pts": [[round(x, 2), round(y, 2)]], "raw": (x, y), "w": [pr] if (pr is not None and tool == "brush") else None,
                          "pressure": pr is not None}
        elif tool in ("rect", "ellipse", "line"):
            self._drag = {"kind": tool, "from": (x, y), "to": (x, y)}
        elif tool == "eraser":
            a.erase_at(x, y)
            self._drag = {"kind": "erase"}
        elif tool == "text":
            self.textWanted.emit(e.position().x(), e.position().y(), x, y)
        elif tool == "bucket":
            a.bucket_at(x, y)
        elif tool == "picker":
            a.pick_at(x, y, "stroke" if mods & Qt.KeyboardModifier.ShiftModifier else "fill")
        elif tool == "pen":
            pen_ = self._pen
            if pen_ and len(pen_["pts"]) > 2:
                k, _, _ = self._fit()
                q0 = pen_["pts"][0]
                if math.hypot(q0[0] - x, q0[1] - y) <= 10 / k:            # back at the start: closed
                    self._finish_pen(closed=True)
                    return
            if pen_ is None:
                self._pen = pen_ = {"pts": [], "h": [], "i": []}
            pen_["pts"].append([x, y])
            pen_["h"].append([x, y])
            pen_["i"].append([x, y])
            self._drag = {"kind": "pennode"}
        self.update()

    def to_stage_raw(self, pos) -> tuple:
        """A point in plain stage units (the camera works there, never inside a symbol)."""
        k, ox, oy = self._fit()
        return (pos.x() - ox) / k, (pos.y() - oy) / k

    def mouseMoveEvent(self, e) -> None:
        d = self._drag
        if not d or self._app is None:
            return
        a = self._app
        if d["kind"] == "pan":
            self._ox = d["o"][0] + e.position().x() - d["from"][0]
            self._oy = d["o"][1] + e.position().y() - d["from"][1]
            self.viewChanged.emit()
            self.update()
            return
        x, y = self.to_stage(e.position().x(), e.position().y())
        if d["kind"] in ("brush", "path"):
            s = a.smoothing * 0.085 if d["kind"] == "brush" else 0.5    # (steadier: each point drawn part of the way to the pointer)
            last = d["pts"][-1]
            nx, ny = last[0] + (x - last[0]) * (1 - s), last[1] + (y - last[1]) * (1 - s)
            d["pts"].append([round(nx, 2), round(ny, 2)])
            if d.get("w") is not None:
                d["w"].append(self._pressure(e) or d["w"][-1])
        elif d["kind"] in ("rect", "ellipse", "line"):
            if e.modifiers() & Qt.KeyboardModifier.ShiftModifier and d["kind"] != "line":
                side = max(abs(x - d["from"][0]), abs(y - d["from"][1]))
                x, y = d["from"][0] + math.copysign(side, x - d["from"][0]), d["from"][1] + math.copysign(side, y - d["from"][1])
            d["to"] = (x, y)
        elif d["kind"] == "move":
            dx, dy = x - d["last"][0], y - d["last"][1]
            d["last"], d["moved"] = (x, y), True
            a.move_by(d["ids"], dx, dy, keep=False)
        elif d["kind"] == "erase":
            a.erase_at(x, y)
        elif d["kind"] == "turn":
            s0 = d["start"]
            a0 = math.degrees(math.atan2(d["from"][1] - s0["y"], d["from"][0] - s0["x"]))
            a1 = math.degrees(math.atan2(y - s0["y"], x - s0["x"]))
            rot = s0.get("rot", 0) + (a1 - a0)
            if e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                rot = round(rot / 15) * 15
            a.set_props(d["id"], {"rot": round(rot, 2)})
        elif d["kind"] == "size":
            s0 = d["start"]
            d0 = math.hypot(d["from"][0] - s0["x"], d["from"][1] - s0["y"]) or 1
            f = max(0.02, math.hypot(x - s0["x"], y - s0["y"]) / d0)
            a.set_props(d["id"], {"sx": round(s0.get("sx", 1) * f, 4), "sy": round(s0.get("sy", 1) * f, 4)})
        elif d["kind"] in ("sizex", "sizey"):
            s0 = d["start"]
            ang = math.radians(s0.get("rot", 0))                        # (along the shape's own sideways or upright)
            ax_, ay_ = (math.cos(ang), math.sin(ang)) if d["kind"] == "sizex" else (-math.sin(ang), math.cos(ang))
            d0 = (d["from"][0] - s0["x"]) * ax_ + (d["from"][1] - s0["y"]) * ay_
            d1 = (x - s0["x"]) * ax_ + (y - s0["y"]) * ay_
            f = d1 / d0 if abs(d0) > 1e-6 else 1.0
            f = math.copysign(max(0.02, abs(f)), f)
            key = "sx" if d["kind"] == "sizex" else "sy"
            a.set_props(d["id"], {key: round(s0.get(key, 1) * f, 4)})
        elif d["kind"] == "pennode":
            pen_ = self._pen
            q = pen_["pts"][-1]
            pen_["h"][-1] = [x, y]
            pen_["i"][-1] = [2 * q[0] - x, 2 * q[1] - y]                  # (the handle mirrored behind: a smooth point)
        elif d["kind"] == "cam":
            sx, sy = self.to_stage_raw(e.position())
            c0 = d["cam"]
            if d["turn"]:
                a0 = math.degrees(math.atan2(d["from"][1] - c0["y"], d["from"][0] - c0["x"]))
                a1 = math.degrees(math.atan2(sy - c0["y"], sx - c0["x"]))
                a.cam_set(dict(c0, rot=c0["rot"] + a1 - a0))
            else:
                a.cam_set(dict(c0, x=c0["x"] + (sx - d["from"][0]), y=c0["y"] + (sy - d["from"][1])))
        self.update()

    def hoverMoveEvent(self, e) -> None:
        if self._pen and self._app is not None:
            self._hover = list(self.to_stage(e.position().x(), e.position().y()))
            self.update()

    def mouseReleaseEvent(self, e) -> None:
        d, self._drag = self._drag, None
        if not d or self._app is None:
            return
        a = self._app
        if d["kind"] in ("brush", "path"):                           # (smoothing lags behind: the line ends where the pointer lifted)
            x, y = self.to_stage(e.position().x(), e.position().y())
            if math.hypot(x - d["pts"][-1][0], y - d["pts"][-1][1]) > 0.5:
                d["pts"].append([round(x, 2), round(y, 2)])
                if d.get("w") is not None:
                    d["w"].append(d["w"][-1])
        if d["kind"] == "brush":
            w = d.get("w")
            if w is None and a.taper and len(d["pts"]) > 4:              # a mouse line: thin at both ends, like a brush lifted
                n = len(d["pts"])
                m = max(2.0, min(10.0, n / 3))
                w = [min(1.0, (i + 1) / m, (n - i) / m) ** 0.7 for i in range(n)]
            if a.stroke_done(d["pts"], w):
                a.painted.emit()
        elif d["kind"] == "path":
            a.set_motion_path(d["pts"])
        elif d["kind"] in ("rect", "ellipse", "line"):
            a.box_done(d["kind"], d["from"][0], d["from"][1], d["to"][0], d["to"][1])
        elif d["kind"] in ("move", "turn", "size", "sizex", "sizey"):
            if d["kind"] != "move" or d["moved"]:
                a.end_drag()
            elif a._undo:
                a._undo.pop()                                        # (a click that didn't move anything changed nothing)
        elif d["kind"] == "cam":
            a.cam_end()
        self.update()

    def mouseDoubleClickEvent(self, e) -> None:
        a = self._app
        if a is None:
            return
        if a.tool == "pen" and self._pen:
            # the double-click's second press put a point down where the first did: it isn't a point of the path
            # (it left a doubled point, a little hook, at the end)
            pts = self._pen.get("pts") or []
            if len(pts) >= 2:
                q0, q1 = pts[-1], pts[-2]
                if math.hypot(q0[0] - q1[0], q0[1] - q1[1]) < 4.0 / max(1e-6, self._base() * self._zoom):
                    for key in ("pts", "h", "i"):
                        if self._pen.get(key):
                            self._pen[key].pop()
            self._finish_pen(closed=False)
            return
        if a.tool == "select":
            x, y = self.to_stage(e.position().x(), e.position().y())
            s = a.shape_under(x, y)
            if s is not None and s["kind"] == "symbol":
                a.editSymbol(s.get("sym", ""))
                return
            if s is not None and s["kind"] == "text":                  # (double-click a text: its words, to type again)
                a.textAsked.emit(s.get("text", ""))
                return
        self.mousePressEvent(e)

    def _finish_pen(self, closed: bool) -> None:
        pen_, self._pen, self._hover = self._pen, None, None
        if not pen_ or len(pen_["pts"]) < 2:
            self.update()
            return
        pts, hs, ins = pen_["pts"], pen_["h"], pen_["i"]
        n = len(pts)
        handles = [[hs[i][0], hs[i][1], ins[i + 1][0], ins[i + 1][1]] for i in range(n - 1)]
        if closed:
            handles.append([hs[-1][0], hs[-1][1], ins[0][0], ins[0][1]])
        self._app.pen_done(pts, handles, closed)
        self.update()

    def wheelEvent(self, e) -> None:
        if self._app is None:
            return
        d = e.angleDelta()
        a = self._app
        if a.tool == "camera" and not e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if a.cam_begin(coalesce=True):                            # (a turn of the wheel is one undo step, not one a notch)
                c = a.cam_here()
                a.cam_set(dict(c, zoom=c["zoom"] * (1.08 if d.y() > 0 else 1 / 1.08)))
                a.cam_end()
            return
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._zoom_to(self._zoom * (1.15 if d.y() > 0 else 1 / 1.15), e.position())
        else:
            dx, dy = (d.y(), d.x()) if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else (d.x(), d.y())
            self._ox += max(-4000, min(4000, dx)) / 2
            self._oy += max(-4000, min(4000, dy)) / 2
            self.viewChanged.emit()
            self.update()

    def keyPressEvent(self, e) -> None:
        a = self._app
        if a is None:
            return
        key, mods = e.key(), e.modifiers()
        if key == Qt.Key.Key_Space and not e.isAutoRepeat():
            self._space = True
            e.accept()
            return
        if self._pen and key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape):
            if key == Qt.Key.Key_Escape:
                self._pen = None
                self.update()
            else:
                self._finish_pen(closed=False)
            e.accept()
            return
        if mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier):
            e.ignore()
            return
        step = 10 if mods & Qt.KeyboardModifier.ShiftModifier else 1
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and a.selection:
            a.deleteChosen()
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down) and a.selection:
            dx = {Qt.Key.Key_Left: -step, Qt.Key.Key_Right: step}.get(key, 0)
            dy = {Qt.Key.Key_Up: -step, Qt.Key.Key_Down: step}.get(key, 0)
            a.move_by(a.selection, dx, dy)
        else:
            letter = e.text().upper()
            tool = next((t for t, k in TOOLS.items() if k == letter), None)
            if tool and not mods:
                a.setTool(tool)
            else:
                e.ignore()
                return
        e.accept()

    def keyReleaseEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Space and not e.isAutoRepeat():
            self._space = False
            e.accept()
            return
        e.ignore()

    def focusOutEvent(self, e) -> None:
        """The keyboard gone elsewhere (another window, a text box): Space can't be held down here any more."""
        self._space = False
        super().focusOutEvent(e)


# ---------------------------------------------------------------------------------------------- the demo
def demo_doc() -> dict:
    """The bouncing ball (huginn_animate_starters): a ball bouncing across, squashing as it lands, over a sun that
    rises and a line of hills."""
    return starters.starter("ball")
