"""What an .easel file may unpack to: a small file can't take gigabytes of memory, whatever its zip claims, and real, big
pictures still open just as they were saved.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/easel_limits_test.py .
"""
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import tracemalloc
import zipfile
import zlib
from pathlib import Path
from unittest import mock

if os.geteuid() == 0:
    sys.exit("run this as an ordinary user")

home = Path(tempfile.mkdtemp(prefix="easel-limits-"))
os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "config"), XDG_CACHE_HOME=str(home / "cache"), XDG_DATA_HOME=str(home / "data"),
                  XDG_RUNTIME_DIR=str(home), QT_QPA_PLATFORM="offscreen", DBUS_SESSION_BUS_ADDRESS=f"unix:path={home}/none")
ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
sys.path[:0] = [ROOT + "/apps", ROOT + "/shell"]

import numpy as np  # noqa: E402
from PySide6.QtGui import QColorSpace, QGuiApplication, QImage  # noqa: E402
import huginn_easel as ez  # noqa: E402

app = QGuiApplication([])
MB = 1 << 20
failed = passed = 0


def check(name, good, extra=""):
    global failed, passed
    print(("ok   " if good else "FAIL ") + name + ("" if good else f"   {extra}"), flush=True)
    passed, failed = passed + bool(good), failed + (not good)


def easel(where: str, parts: dict, how=zipfile.ZIP_DEFLATED) -> str:
    path = home / where
    with zipfile.ZipFile(path, "w", how) as z:
        for name, data in parts.items():
            z.writestr(name, data)
    return str(path)


def manifest(**more) -> str:
    return json.dumps({"format": "huginn-easel", "version": 1, "w": 32, "h": 32, "layers": [{"id": "l1", "kind": "pixel", "name": "L1"}], **more})


def chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def opened(path: str):
    """(the picture or None, what was said, the most memory Python took meanwhile in MB)."""
    tracemalloc.start()
    try:
        doc, words = ez.open_any(path), ""
    except (ValueError, OSError) as err:
        doc, words = None, str(err)
    most = tracemalloc.get_traced_memory()[1] / MB
    tracemalloc.stop()
    return doc, words, most


def plain_png() -> bytes:
    img = QImage(32, 32, QImage.Format.Format_ARGB32)
    img.fill(0xFF336699)
    return ez.png_bytes(img)


png = plain_png()

try:
    # ------------------------------------------------------------ hostile
    doc, words, most = opened(easel("manifest.easel", {"manifest.json": manifest(pad="x" * (300 * MB)), "layers/l1.png": png}))
    check("a manifest that unpacks to 300 MB: refused, and never unpacked whole", doc is None and "unpacks" in words and most < 150, (words, most))

    # the same, in a zip that says it's 100 bytes: what it claims used to be all that was looked at
    long = manifest(pad="x" * (300 * MB))
    lying = Path(easel("lying.easel", {"manifest.json": long, "layers/l1.png": png}))
    raw = lying.read_bytes()
    claim = struct.pack("<I", len(long))
    assert raw.count(claim) >= 2
    lying.write_bytes(raw.replace(claim, struct.pack("<I", 100)))
    doc, words, most = opened(str(lying))
    check("a zip that lies about a part's size: refused, and not unpacked whole", doc is None and bool(words) and most < 150, (words, most))

    doc, words, most = opened(easel("text.easel", {"manifest.json": manifest(), "layers/l1.png": png[:33] + chunk(b"tEXt", b"k\0" + b"A" * (200 * MB)) + png[33:]}))
    check("a small layer with 200 MB of words: refused, and never unpacked whole", doc is None and "unpacks" in words and most < 100, (words, most))

    for how, name in ((zipfile.ZIP_BZIP2, "bzip2"), (zipfile.ZIP_LZMA, "lzma")):
        doc, words, _ = opened(easel(f"{name}.easel", {"manifest.json": manifest(), "layers/l1.png": png}, how))
        check(f"packed with {name}, which can't be stopped half way: refused", doc is None and "packed" in words, words)

    with mock.patch.object(ez, "PICTURES_LIMIT", 3 * len(png), create=True):
        layers = [{"id": f"l{i}", "kind": "pixel", "name": "L"} for i in range(4)]
        doc, words, _ = opened(easel("many.easel", {"manifest.json": manifest(layers=layers), **{f"layers/l{i}.png": png for i in range(4)}}))
        check("the layers together have a limit too", doc is None and "unpacks" in words, words)

    # words packed inside the PNG: 2 MB of file took the picture's reader over a gigabyte. In a program of its own, to
    # measure what Qt and libpng take, which Python doesn't see
    packed = chunk(b"zTXt", b"k\0\0" + zlib.compress(b"A" * 7_000_000, 9))
    nested = easel("nested.easel", {"manifest.json": manifest(), "layers/l1.png": png[:33] + packed * 60 + png[33:]})
    # (VmHWM: the most this program itself has had. getrusage's figure starts at what the program that started it had)
    measure = ("import sys; sys.path[:0]=sys.argv[2:]; import huginn_easel as ez; from PySide6.QtGui import QGuiApplication; a=QGuiApplication([]); "
               "m=lambda: int(open('/proc/self/status').read().split('VmHWM:')[1].split()[0])>>10; b=m(); d=ez.open_any(sys.argv[1]); "
               "print(m()-b, d.layers[0]['image'].pixelColor(4,4).name())")
    out = subprocess.run([sys.executable, "-c", measure, nested, ROOT + "/apps", ROOT + "/shell"], capture_output=True, text=True, timeout=120)
    grew, colour = (out.stdout.split() + ["99999", ""])[:2]
    check("words packed inside a layer's PNG aren't unpacked, and the layer is whole", int(grew) < 150 and colour == "#336699", (out.stdout, out.stderr[-300:]))

    chopped = png[:33] + chunk(b"tEXt", b"") * 40_000 + png[33:]
    doc, words, _ = opened(easel("chopped.easel", {"manifest.json": manifest(), "layers/l1.png": chopped}))
    check("a PNG chopped into endless pieces: a damaged layer", doc is not None and doc.damaged == ["l1"], words)

    # ------------------------------------------------------------ real, and big
    # pixels that can't be packed at all: the biggest PNG a layer this size can be
    noise = np.random.default_rng(1).integers(0, 256, (3000, 4000, 4), np.uint8)
    noise[..., 3] = 255
    big = ez.Document(4000, 3000, None)
    big.layers[0]["image"] = ez.array_to_image(noise)
    mask = ez.new_image(4000, 3000, "#FFFFFF")
    big.layers[0]["mask"] = mask
    path = home / "noise.easel"
    big.save_easel(str(path))
    with zipfile.ZipFile(path) as z:
        size = z.getinfo(f"layers/{big.layers[0]['id']}.png").file_size
    back, words, _ = opened(str(path))
    check(f"12 megapixels of pure noise ({size / MB:.0f} MB packed) open just as saved",
          back is not None and not back.damaged and back.layers[0]["image"] == big.layers[0]["image"] and back.layers[0]["mask"] is not None, words)

    deep_px = np.random.default_rng(2).integers(0, 65536, (400, 600, 4), np.uint16)
    deep_px[..., 3] = 65535
    deep = QImage(deep_px.tobytes(), 600, 400, 600 * 8, QImage.Format.Format_RGBA64).copy()
    check("16 bits a colour fits the limit", len(ez.png_bytes(deep)) <= getattr(ez, "png_limit", lambda w, h: 0)(600, 400) - 17 * MB, len(ez.png_bytes(deep)))

    # a drawing with 100,000 curved points
    node = {"x": 123.45678901234567, "y": 234.56789012345678, "ix": 1.2345678901234567, "iy": 2.345678901234567, "ox": 3.456789012345678, "oy": 4.567890123456789}
    drawing = ez.Document(800, 600, "#FFFFFF")
    layer = ez.new_layer("vector", "Drawing", 800, 600)
    layer["shapes"] = [{"id": f"s{i}", "type": "path", "fill": "#000000", "stroke": "", "width": 1, "subs": [{"closed": True, "nodes": [dict(node) for _ in range(1000)]}]}
                       for i in range(100)]
    drawing.layers.append(layer)
    path = home / "drawing.easel"
    drawing.save_easel(str(path))
    with zipfile.ZipFile(path) as z:
        size = z.getinfo("manifest.json").file_size
    back, words, _ = opened(str(path))
    check(f"a drawing with 100,000 curved points ({size / MB:.0f} MB of manifest) opens whole",
          back is not None and sum(len(s["subs"][0]["nodes"]) for s in back.layers[1]["shapes"]) == 100_000, words)

    # a photo that came with words and a colour profile of its own
    photo = QImage(64, 48, QImage.Format.Format_ARGB32)
    photo.fill(0xFFAA5511)
    photo.setText("Description", "Sunna " * 50_000)
    photo.setColorSpace(QColorSpace(QColorSpace.NamedColorSpace.AdobeRgb))
    doc, words, _ = opened(easel("photo.easel", {"manifest.json": manifest(w=64, h=48), "layers/l1.png": ez.png_bytes(photo)}))
    check("a layer with ordinary words and a profile opens as it was", doc is not None and not doc.damaged
          and doc.layers[0]["image"].pixelColor(5, 5).name() == "#aa5511", words)
    check("a PNG without words is handed on untouched", hasattr(ez, "without_words") and ez.without_words(png) is png)
finally:
    shutil.rmtree(home, ignore_errors=True)

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
