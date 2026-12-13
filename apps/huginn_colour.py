"""Colour profiles for Huginn's apps (Easel's pictures, Clips' exports): the standard working spaces, the profiles
installed on the computer, and the sums between them, done by Little CMS (Pillow's ImageCms) and Qt's QColorSpace.

Working spaces
    sRGB, Display P3, Adobe RGB (1998), ProPhoto RGB and Rec. 2020 are made here as ICC version 2 profiles
    (colorants and tone curves), so they're the same on every computer and need no files.

Installed profiles
    Printers' and print shops' profiles (CMYK, or a photo printer's RGB) for proofing, and screens' own, from
    /usr/share/color/icc, ~/.local/share/icc and ~/.color/icc. A profile someone adds goes in ~/.local/share/icc.

What a picture's numbers mean is its profile; Huginn's compositor then shows sRGB right on whatever screen it is
(its own colour profile: Settings › Displays). So the canvas is shown by turning the picture into sRGB, or, while
proofing, into how it will print and then into sRGB.
"""
from __future__ import annotations

import hashlib
import io
import math
import os
import struct
from pathlib import Path

D50 = (0.3457, 0.3585)
D65 = (0.3127, 0.3290)

# name, primaries (r, g, b as xy), white, curve ("srgb", or a gamma)
SPACES = {
    "srgb": ("sRGB", ((0.64, 0.33), (0.30, 0.60), (0.15, 0.06)), D65, "srgb"),
    "display-p3": ("Display P3", ((0.680, 0.320), (0.265, 0.690), (0.150, 0.060)), D65, "srgb"),
    "adobe-rgb": ("Adobe RGB (1998)", ((0.64, 0.33), (0.21, 0.71), (0.15, 0.06)), D65, 563 / 256),
    "prophoto": ("ProPhoto RGB", ((0.7347, 0.2653), (0.1596, 0.8404), (0.0366, 0.0001)), D50, 1.8),
    "rec2020": ("Rec. 2020", ((0.708, 0.292), (0.170, 0.797), (0.131, 0.046)), D65, 2.4),
}
SPACE_NOTES = {
    "srgb": "The web, phones and most screens",
    "display-p3": "Wide colour: Apple's screens, phones, the web's wide colour",
    "adobe-rgb": "Photography and print",
    "prophoto": "Every colour a camera catches (edit in 16 bits)",
    "rec2020": "UHD video and HDR",
}
INTENTS = {"perceptual": 0, "relative": 1, "saturation": 2, "absolute": 3}
INTENT_NAMES = [("perceptual", "Perceptual"), ("relative", "Relative"), ("saturation", "Saturation"), ("absolute", "Absolute")]


# ----------------------------------------------------------------------------------------------- the sums
def _xyz(xy):
    x, y = xy
    return (x / y, 1.0, (1 - x - y) / y)


def _mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def _mulv(a, v):
    return [sum(a[i][k] * v[k] for k in range(3)) for i in range(3)]


def _inv(m):
    a, b, c = m[0]
    d, e, f = m[1]
    g, h, i = m[2]
    det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    return [[(e * i - f * h) / det, (c * h - b * i) / det, (b * f - c * e) / det],
            [(f * g - d * i) / det, (a * i - c * g) / det, (c * d - a * f) / det],
            [(d * h - e * g) / det, (b * g - a * h) / det, (a * e - b * d) / det]]


BRADFORD = [[0.8951, 0.2664, -0.1614], [-0.7502, 1.7135, 0.0367], [0.0389, -0.0685, 1.0296]]


def adapt(src, dst):
    s, d = _mulv(BRADFORD, _xyz(src)), _mulv(BRADFORD, _xyz(dst))
    return _mul(_inv(BRADFORD), _mul([[d[0] / s[0], 0, 0], [0, d[1] / s[1], 0], [0, 0, d[2] / s[2]]], BRADFORD))


def to_xyz(prim, white):
    cols = [_xyz(p) for p in prim]
    m = [[cols[j][i] for j in range(3)] for i in range(3)]
    s = _mulv(_inv(m), _xyz(white))
    return [[m[i][j] * s[j] for j in range(3)] for i in range(3)]


# ------------------------------------------------------------------------------------ writing a profile
def _s15(v: float) -> bytes:
    return struct.pack(">i", round(v * 65536))


def _tag_xyz(v) -> bytes:
    return b"XYZ \0\0\0\0" + b"".join(_s15(x) for x in v)


def _tag_curve(curve) -> bytes:
    if curve == "srgb":                                           # sRGB's piecewise curve, 1024 steps
        n = 1024
        vals = []
        for i in range(n):
            x = i / (n - 1)
            vals.append(x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4)
        return b"curv\0\0\0\0" + struct.pack(">I", n) + b"".join(struct.pack(">H", round(v * 65535)) for v in vals)
    return b"curv\0\0\0\0" + struct.pack(">IH", 1, round(curve * 256)) + b"\0\0"


def _tag_text(kind: bytes, text: str) -> bytes:
    raw = text.encode("ascii", "replace")
    if kind == b"desc":
        return b"desc\0\0\0\0" + struct.pack(">I", len(raw) + 1) + raw + b"\0" + b"\0" * 12 + b"\0" * 67
    return b"text\0\0\0\0" + raw + b"\0"


def make_profile(name: str, prim, white, curve) -> bytes:
    """An ICC version 2 RGB display profile: colorants adapted to D50, tone curves, a white point and a
    chromatic adaptation tag, as Photoshop and Little CMS expect."""
    m = _mul(adapt(white, D50), to_xyz(prim, white))
    chad = adapt(white, D50)
    tags = [(b"desc", _tag_text(b"desc", name)), (b"cprt", _tag_text(b"text", "No copyright, use freely")),
            (b"wtpt", _tag_xyz((0.9642, 1.0, 0.8249))),
            (b"rXYZ", _tag_xyz([m[0][0], m[1][0], m[2][0]])), (b"gXYZ", _tag_xyz([m[0][1], m[1][1], m[2][1]])),
            (b"bXYZ", _tag_xyz([m[0][2], m[1][2], m[2][2]])),
            (b"chad", b"sf32\0\0\0\0" + b"".join(_s15(chad[i][j]) for i in range(3) for j in range(3)))]
    curv = _tag_curve(curve)
    tags += [(b"rTRC", curv), (b"gTRC", curv), (b"bTRC", curv)]
    table, body = b"", b""
    at = 128 + 4 + 12 * len(tags)
    shared = {}
    for sig, data in tags:
        if data in shared:                                        # the three curves share one copy
            off = shared[data]
        else:
            off = at + len(body)
            shared[data] = off
            body += data + b"\0" * (-len(data) % 4)
        table += sig + struct.pack(">II", off, len(data))
    out = bytearray(128)
    out[4:8] = b"lcms"
    out[8:12] = bytes([2, 0x10, 0, 0])                            # version 2.1
    out[12:16], out[16:20], out[20:24] = b"mntr", b"RGB ", b"XYZ "
    out[24:36] = struct.pack(">HHHHHH", 2026, 1, 1, 0, 0, 0)
    out[36:40] = b"acsp"
    out[68:80] = _s15(0.9642) + _s15(1.0) + _s15(0.8249)          # the connection space's white
    data = bytes(out) + struct.pack(">I", len(tags)) + table + body
    return struct.pack(">I", len(data)) + data[4:]


_STD_CACHE = {}


def standard(sid: str) -> bytes:
    """A standard working space's profile."""
    if sid not in _STD_CACHE:
        name, prim, white, curve = SPACES[sid]
        _STD_CACHE[sid] = make_profile(name, prim, white, curve)
    return _STD_CACHE[sid]


# ------------------------------------------------------------------------------------- reading profiles
def info(icc: bytes) -> dict:
    """A profile's name, colour space ('RGB', 'CMYK', 'GRAY'…) and class ('display', 'output', 'input'…)."""
    if not icc or len(icc) < 132 or icc[36:40] != b"acsp":
        return {}
    space = icc[16:20].decode("latin-1").strip()
    cls = {b"mntr": "display", b"prtr": "output", b"scnr": "input", b"spac": "space", b"link": "link", b"abst": "abstract"}.get(icc[12:16], "")
    name = ""
    try:
        from PIL import ImageCms
        name = ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(io.BytesIO(icc))).strip()
    except Exception:                                              # noqa: BLE001
        pass
    return {"name": name or "Unnamed profile", "space": space, "class": cls}


def name_of(icc) -> str:
    """What to call a picture's profile (None: sRGB)."""
    if not icc:
        return "sRGB"
    for sid in SPACES:
        if icc == standard(sid):
            return SPACES[sid][0]
    return info(icc).get("name", "Colour profile")


def same_as_srgb(icc) -> bool:
    return not icc or icc == standard("srgb") or info(icc).get("name", "").lower().startswith("srgb")


PROFILE_DIRS = [Path("/usr/share/color/icc"), Path.home() / ".local/share/icc", Path.home() / ".color/icc"]


def installed(dirs=None) -> list:
    """Profiles on the computer: [{"id": path, "name", "space", "class"}], RGB and CMYK and gray, sorted by name."""
    seen, out = set(), []
    for d in dirs or PROFILE_DIRS:
        if not d.is_dir():
            continue
        for p in sorted(d.rglob("*")):
            if p.suffix.lower() not in (".icc", ".icm") or not p.is_file() or p.stat().st_size > 16 << 20:
                continue
            try:
                head = p.read_bytes()
            except OSError:
                continue
            i = info(head)
            key = (i.get("name"), i.get("space"))
            if not i or key in seen or i.get("class") in ("link", "abstract"):
                continue
            seen.add(key)
            out.append({"id": str(p), **i})
    return sorted(out, key=lambda x: x["name"].lower())


def load(pid: str) -> bytes:
    """A profile by id: a standard space's name, or a file's path."""
    if pid in SPACES:
        return standard(pid)
    data = Path(pid).read_bytes()
    if not info(data):
        raise ValueError("That isn't an ICC colour profile.")
    return data


def add(path: str) -> str:
    """Keep a profile someone chose (from a print shop, a printer's maker) in ~/.local/share/icc: its new path."""
    data = Path(path).read_bytes()
    if not info(data):
        raise ValueError("That isn't an ICC colour profile.")
    dest = Path.home() / ".local/share/icc"
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / Path(path).name
    if target.exists() and target.read_bytes() != data:
        target = dest / f"{Path(path).stem}-{hashlib.sha1(data).hexdigest()[:6]}{Path(path).suffix}"
    target.write_bytes(data)
    return str(target)


# ------------------------------------------------------------------------------------------ transforms
_TRANSFORMS = {}


def _profile(icc: bytes):
    from PIL import ImageCms
    return ImageCms.ImageCmsProfile(io.BytesIO(icc))


def _key(*parts) -> str:
    h = hashlib.sha1()
    for p in parts:
        h.update(p if isinstance(p, bytes) else repr(p).encode())
    return h.hexdigest()


def transform(src: bytes, dst: bytes, intent: str = "perceptual"):
    """A kept transform from one RGB profile to another, on RGBA pixels (alpha carried through)."""
    from PIL import ImageCms
    k = _key(b"t", src, dst, intent)
    if k not in _TRANSFORMS:
        _TRANSFORMS[k] = ImageCms.buildTransform(_profile(src), _profile(dst), "RGBA", "RGBA",
                                                  renderingIntent=INTENTS.get(intent, 0))
    return _TRANSFORMS[k]


def proof_transform(src: bytes, proof: bytes, intent: str = "perceptual", gamut: bool = False, paper: bool = False):
    """Soft proofing: `src` as it will come out on the device `proof` describes (a press, a printer, another
    screen), shown in sRGB. `gamut`: colours it can't reproduce shown flat grey. `paper`: the paper's own white and
    the ink's black kept (absolute colorimetric) instead of mapped to the screen's."""
    from PIL import ImageCms
    k = _key(b"p", src, proof, intent, gamut, paper)
    if k not in _TRANSFORMS:
        flags = ImageCms.Flags.SOFTPROOFING | (ImageCms.Flags.GAMUTCHECK if gamut else 0)
        _TRANSFORMS[k] = ImageCms.buildProofTransform(
            _profile(src), _profile(standard("srgb")), _profile(proof), "RGBA", "RGBA",
            renderingIntent=INTENTS.get(intent, 0),
            proofRenderingIntent=3 if paper else 1, flags=flags)
    return _TRANSFORMS[k]


def apply_qimage(img, t):
    """A transform on a QImage (any ARGB format): a new QImage, premultiplied ARGB32 as Easel keeps them."""
    from PIL import Image
    from PySide6.QtGui import QImage
    if img.isNull() or img.width() == 0 or img.height() == 0:
        return img
    src = img.convertToFormat(QImage.Format.Format_RGBA8888)
    w, h = src.width(), src.height()
    raw = bytes(src.constBits())[: src.bytesPerLine() * h]
    pil = Image.frombuffer("RGBA", (w, h), raw, "raw", "RGBA", src.bytesPerLine(), 1)
    out = t.apply(pil)
    data = out.tobytes()
    res = QImage(data, w, h, w * 4, QImage.Format.Format_RGBA8888).copy()
    return res.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)


def to_srgb(img, icc: bytes):
    """A picture in `icc`'s colours, as sRGB (for the screen: the compositor takes it from there)."""
    if same_as_srgb(icc):
        return img
    return apply_qimage(img, transform(icc, standard("srgb"), "relative"))


def convert_qimage(img, src: bytes, dst: bytes, intent: str = "perceptual"):
    """A layer's pixels from one profile into another (Image › Colour Profile › Convert)."""
    return apply_qimage(img, transform(src or standard("srgb"), dst or standard("srgb"), intent))


def gamut_share(img, src: bytes, proof: bytes, intent: str = "perceptual", sample: int = 256) -> float:
    """How much of a picture (0..1) the device can't reproduce, from a small copy: for words like "3% of the
    picture won't print"."""
    from PySide6.QtCore import Qt
    small = img.scaled(sample, sample, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation)
    plain = apply_qimage(small, proof_transform(src or standard("srgb"), proof, intent, False))
    warned = apply_qimage(small, proof_transform(src or standard("srgb"), proof, intent, True))
    a, b = bytes(plain.constBits()), bytes(warned.constBits())
    n = len(a) // 4
    if n == 0:
        return 0.0
    diff = sum(1 for i in range(0, len(a), 4) if a[i:i + 3] != b[i:i + 3])
    return diff / n


def delta_e(a, b) -> float:
    """CIE76 ΔE between two Lab colours (tests)."""
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def system_has_print_profiles(dirs=None) -> bool:
    return any(p["space"] == "CMYK" for p in installed(dirs))


if __name__ == "__main__":                                        # a list of what's installed
    for p in installed():
        print(f"{p['space']:5} {p['class']:8} {p['name']}  ({p['id']})")
    print(os.linesep.join(f"standard: {v[0]}" for v in SPACES.values()))
