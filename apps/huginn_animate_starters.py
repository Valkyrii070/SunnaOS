"""Animate's start screen: sizes to start from (each set up for what it's for) and starter scenes that already move,
to open, play and change: a ball bouncing over hills, a title card, a face that blinks (a symbol looping on its own),
and a storyboard (story beats as labels along the timeline, a camera pushing in)."""
import huginn_animate_doc as ad

TEMPLATES = [
    # id, name, what it's for, w, h, fps, drawing step (each new drawing lasts this many frames), onion skin
    {"id": "video", "name": "Video", "about": "16:9 HD, 24 frames a second", "w": 1920, "h": 1080, "fps": 24, "step": 1, "onion": False},
    {"id": "anime", "name": "Anime & Cartoons", "about": "Frame by frame on twos, onion skin on", "w": 1920, "h": 1080, "fps": 24, "step": 2, "onion": True},
    {"id": "square", "name": "Social Square", "about": "1080 × 1080, 30 frames a second", "w": 1080, "h": 1080, "fps": 30, "step": 1, "onion": False},
    {"id": "vertical", "name": "Phone Story", "about": "1080 × 1920, upright", "w": 1080, "h": 1920, "fps": 30, "step": 1, "onion": False},
    {"id": "sprite", "name": "Game Sprite", "about": "512 × 512, 12 frames a second, for sprite sheets", "w": 512, "h": 512, "fps": 12, "step": 1, "onion": True},
    {"id": "story", "name": "Storyboard", "about": "1280 × 720, 12 frames a second, a camera ready", "w": 1280, "h": 720, "fps": 12, "step": 1, "onion": False},
]
STARTERS = [
    {"id": "ball", "name": "Bouncing Ball", "about": "Squash and stretch, easing, a sun rising"},
    {"id": "title", "name": "Title Card", "about": "Words that pop in and settle"},
    {"id": "blink", "name": "Blinking Face", "about": "A symbol that loops on its own"},
    {"id": "board", "name": "Storyboard", "about": "Story beats as labels, a camera pushing in"},
]


def shape(sid: str, kind: str, **kw) -> dict:
    return dict({"id": sid, "kind": kind, "x": 0, "y": 0, "rot": 0, "sx": 1, "sy": 1, "opacity": 1, "fill": "", "stroke": "", "sw": 0}, **kw)


def layer(lid: str, name: str, keys: list, **kw) -> dict:
    return dict({"id": lid, "name": name, "kind": "art", "visible": True, "locked": False, "opacity": 1.0, "parent": "", "keys": keys}, **kw)


def key(frame: int, shapes: list, tween: str = "", ease: str = "linear", **kw) -> dict:
    return dict({"frame": frame, "tween": tween, "ease": ease, "shapes": shapes}, **kw)


def from_template(tid: str) -> dict:
    t = next((t for t in TEMPLATES if t["id"] == tid), TEMPLATES[0])
    doc = ad.new_doc(t["w"], t["h"], t["fps"])
    doc["step"] = t["step"]
    if tid == "story":
        cam = ad.new_layer("C1", "Camera", "camera")
        cam["keys"][0]["cam"] = {"x": t["w"] / 2, "y": t["h"] / 2, "zoom": 1.0, "rot": 0.0}
        doc["layers"].insert(0, cam)
        doc["length"] = t["fps"] * 8
    if tid == "sprite":
        doc["length"] = 12
    return doc


def ball() -> dict:
    """A ball bouncing across, squashing as it lands, over a sun that rises and a line of hills."""
    doc = ad.new_doc(1920, 1080, 24)
    doc["bg"] = "#DFF3FF"
    doc["length"] = 48
    hills = shape("s1", "path", x=960, y=960, fill="#7BC67E", stroke="#4E9A52", sw=6, closed=True,
                  pts=[[-980, 140], [-980, -40], [-640, -150], [-300, -40], [40, -170], [420, -50], [760, -160], [980, -60], [980, 140]])
    sun0 = shape("s2", "ellipse", x=1560, y=760, w=220, h=220, opacity=0.6, fill="#FFC46B")
    sun1 = dict(sun0, y=260, opacity=1, fill="#FFB43B")
    b = shape("s3", "ellipse", w=140, h=140, fill="#7B61FF", stroke="#3B2A9E", sw=6)
    path = [(0, 260, 200, 1, 1), (12, 760, 760, 1.18, 0.78), (24, 1160, 300, 1, 1), (36, 1520, 760, 1.18, 0.78), (47, 1700, 520, 1, 1)]
    title = shape("s4", "text", x=960, y=120, text="Flipbook", size=96, fill="#1B1F24")
    doc["layers"] = [
        layer("L3", "Ball", [key(f, [dict(b, x=x, y=y, sx=sx, sy=sy, rot=f * 15)], "motion", "in" if n % 2 == 0 else "out") for n, (f, x, y, sx, sy) in enumerate(path)]),
        layer("L2", "Sky", [key(0, [sun0, title], "motion", "inout"), key(40, [sun1, title])]),
        layer("L1", "Hills", [key(0, [hills])], locked=True),
    ]
    doc["layers"][0]["keys"][0]["label"] = "Drop"
    doc["layers"][0]["keys"][2]["label"] = "Bounce"
    return doc


def title() -> dict:
    doc = ad.new_doc(1920, 1080, 24)
    doc["bg"] = "#1B1F24"
    doc["length"] = 72
    big = shape("t1", "text", x=960, y=500, text="Once upon a time", size=140, fill="#FFC46B")
    small = shape("t2", "text", x=960, y=660, text="a story by you", size=56, fill="#E9ECF0")
    glow = shape("t3", "ellipse", x=960, y=520, w=1300, h=520, fill="#7B61FF", opacity=0.18)
    doc["layers"] = [
        layer("L3", "Title", [key(0, [dict(big, sx=0.2, sy=0.2, opacity=0)], "motion", "back"), key(14, [dict(big, sx=1.08, sy=1.08)], "motion", "inout"),
                              key(20, [big])]),
        layer("L2", "Byline", [key(0, []), key(22, [dict(small, opacity=0, y=700)], "motion", "out"), key(40, [small])]),
        layer("L1", "Glow", [key(0, [dict(glow, sx=0.6, sy=0.6, opacity=0)], "motion", "out"), key(30, [glow])]),
    ]
    return doc


def blink() -> dict:
    """A face whose eyes are a symbol: open for most of two seconds, then a quick blink, over and over, on its own."""
    doc = ad.new_doc(1920, 1080, 24)
    doc["bg"] = "#FFF4E6"
    doc["length"] = 96
    eye = shape("e1", "ellipse", x=-110, y=0, w=60, h=90, fill="#1B1F24")
    eye2 = dict(eye, id="e2", x=110)
    shut = shape("e3", "path", x=-110, y=10, pts=[[-34, 0], [0, 14], [34, 0]], stroke="#1B1F24", sw=10)
    shut2 = dict(shut, id="e4", x=110)
    doc["symbols"] = {"eyes": {"name": "Eyes", "length": 48, "layers": [
        layer("E1", "Eyes", [key(0, [eye, eye2]), key(42, [shut, shut2]), key(45, [eye, eye2])])]}}
    head = shape("h1", "ellipse", x=960, y=560, w=620, h=660, fill="#FFD9A8", stroke="#7A4A1C", sw=10)
    cheek = shape("h2", "ellipse", x=760, y=680, w=110, h=60, fill="#FF8A80", opacity=0.6)
    cheek2 = dict(cheek, id="h3", x=1160)
    mouth = shape("h4", "path", x=960, y=760, pts=[[-80, -10], [0, 40], [80, -10]], stroke="#7A4A1C", sw=12)
    eyes = shape("i1", "symbol", x=960, y=520, sym="eyes", play="loop", first=0)
    doc["layers"] = [
        layer("L3", "Eyes", [key(0, [eyes])]),
        layer("L2", "Face", [key(0, [cheek, cheek2, mouth])]),
        layer("L1", "Head", [key(0, [head], "motion", "inout"), key(48, [dict(head, rot=-3)], "motion", "inout"), key(95, [head])]),
    ]
    return doc


def board() -> dict:
    """Four story beats, two seconds each, named on the timeline; a camera easing in on each."""
    doc = ad.new_doc(1280, 720, 12)
    doc["length"] = 96
    beats = [("Opening", "#DFF3FF", "A quiet village."), ("The problem", "#FFE3E3", "Something goes missing."),
             ("The chase", "#FFF4CC", "Over the rooftops!"), ("Home again", "#E3F5E1", "All is well.")]
    keys = []
    for n, (name, colour, line) in enumerate(beats):
        panel = shape(f"p{n}", "rect", x=640, y=360, w=1280, h=720, fill=colour)
        words = shape(f"w{n}", "text", x=640, y=600, text=line, size=54, fill="#1B1F24")
        num = shape(f"n{n}", "text", x=640, y=300, text=str(n + 1), size=220, fill="#1B1F24", opacity=0.15)
        keys.append(key(n * 24, [panel, num, words], label=name))
    cam = ad.new_layer("C1", "Camera", "camera")
    cam["keys"] = []
    for n in range(4):
        cam["keys"].append({"frame": n * 24, "tween": "motion", "ease": "inout", "shapes": [], "cam": {"x": 640, "y": 360, "zoom": 1.0, "rot": 0.0}})
        cam["keys"].append({"frame": n * 24 + 22, "tween": "", "ease": "linear", "shapes": [], "cam": {"x": 640, "y": 380, "zoom": 1.12, "rot": 0.0}})
    doc["layers"] = [cam, layer("L1", "Panels", keys)]
    return doc


def starter(sid: str) -> dict:
    return ad.clean({"ball": ball, "title": title, "blink": blink, "board": board}.get(sid, ball)())
