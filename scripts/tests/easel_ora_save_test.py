"""An OpenRaster file can't take gigabytes of memory or show other files, and a picture Easel couldn't open again never
takes the place of one it could.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/easel_ora_save_test.py .
"""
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

home = Path(tempfile.mkdtemp(prefix="easel-ora-"))
os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "config"), XDG_CACHE_HOME=str(home / "cache"), XDG_DATA_HOME=str(home / "data"),
                  XDG_RUNTIME_DIR=str(home), QT_QPA_PLATFORM="offscreen", DBUS_SESSION_BUS_ADDRESS=f"unix:path={home}/none")
ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
sys.path[:0] = [ROOT + "/apps", ROOT + "/shell"]

from PySide6.QtGui import QGuiApplication, QImage  # noqa: E402
import huginn_easel as ez  # noqa: E402

app = QGuiApplication([])
MB = 1 << 20
failed = passed = 0


def check(name, good, extra=""):
    global failed, passed
    print(("ok   " if good else "FAIL ") + name + ("" if good else f"   {extra}"), flush=True)
    passed, failed = passed + bool(good), failed + (not good)


def chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def png_of(w=32, h=32) -> bytes:
    img = QImage(w, h, QImage.Format.Format_ARGB32)
    img.fill(0xFF336699)
    return ez.png_bytes(img)


def ora(name: str, layers: dict, stack=None, extra="") -> str:
    """An OpenRaster file of 32 × 32 with these pictures as its layers."""
    path = home / name
    rows = "".join(f'<layer name="{part}" src="{part}" x="0" y="0"/>' for part in layers)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("stack.xml", stack or f'<image w="32" h="32"><stack>{rows}</stack>{extra}</image>')
        for part, data in layers.items():
            z.writestr(part, data)
    return str(path)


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


def saved(doc, path) -> str:
    """What's said when it couldn't be saved, or ""."""
    try:
        doc.save_easel(str(path))
        return ""
    except ValueError as err:
        return str(err)


png = png_of()

try:
    # ------------------------------------------------------------ OpenRaster
    doc, words, most = opened(ora("stack.ora", {"a.png": png}, extra=" " * (300 * MB)))
    check("a list of layers that unpacks to 300 MB: refused, and never unpacked whole", doc is None and "unpacks" in words and most < 100, (words, most))

    doc, words, most = opened(ora("layer.ora", {"a.png": png + b"\0" * (300 * MB)}))
    check("a layer that unpacks to 300 MB: refused, and never unpacked whole", doc is None and "unpacks" in words and most < 100, (words, most))

    lying = Path(ora("lying.ora", {"a.png": png + b"\0" * (300 * MB)}))
    raw, claim = lying.read_bytes(), struct.pack("<I", len(png) + 300 * MB)
    assert raw.count(claim) >= 2
    lying.write_bytes(raw.replace(claim, struct.pack("<I", 100)))
    doc, words, most = opened(str(lying))
    check("a zip that lies about a layer's size: not unpacked whole", most < 100, (words, most))

    doc, words, _ = opened(ora("many.ora", {}, stack='<image w="1" h="1">' + "<stack/>" * 5000 + "</image>"))
    check("thousands of groups: refused", doc is None and "more layers" in words, words)

    same = '<layer src="a.png"/>' * 5
    with mock.patch.object(ez, "LOAD_LIMIT", 4 * 32 * 32 * 4):
        doc, words, _ = opened(ora("again.ora", {"a.png": png}, stack=f'<image w="1" h="1"><stack>{same}</stack></image>'))
    check("one picture used again and again counts each time", doc is None and "unpack to more" in words, words)

    drawing = b'<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"><rect width="32" height="32" fill="red"/></svg>'
    doc, words, _ = opened(ora("drawing.ora", {"a.png": drawing}))
    check("a layer that's a drawing called .png isn't drawn: a damaged layer", doc is not None and len(doc.damaged) == 1
          and doc.layers[0]["image"].pixelColor(4, 4).alpha() == 0, words)

    packed = chunk(b"zTXt", b"k\0\0" + zlib.compress(b"A" * 7_000_000, 9))
    nested = ora("nested.ora", {"a.png": png[:33] + packed * 60 + png[33:]})
    measure = ("import sys; sys.path[:0]=sys.argv[2:]; import huginn_easel as ez; from PySide6.QtGui import QGuiApplication; a=QGuiApplication([]); "
               "m=lambda: int(open('/proc/self/status').read().split('VmHWM:')[1].split()[0])>>10; b=m(); d=ez.open_any(sys.argv[1]); "
               "print(m()-b, d.layers[0]['image'].pixelColor(4,4).name())")
    out = subprocess.run([sys.executable, "-c", measure, nested, ROOT + "/apps", ROOT + "/shell"], capture_output=True, text=True, timeout=120)
    grew, colour = (out.stdout.split() + ["99999", ""])[:2]
    check("words packed inside a layer's PNG aren't unpacked, and the layer is whole", int(grew) < 150 and colour == "#336699", (out.stdout, out.stderr[-300:]))

    doc, words, _ = opened(ora("plain.ora", {"a.png": png, "b.png": png_of(90, 70)}))
    check("an ordinary one opens whole, also a layer bigger than the picture", doc is not None and not doc.damaged and len(doc.layers) == 2
          and all(l["image"].pixelColor(20, 20).name() == "#336699" for l in doc.layers), words)
    doc.save_ora(str(home / "ours.ora"))
    back, words, _ = opened(str(home / "ours.ora"))
    check("…and one Easel made", back is not None and [l["image"] for l in back.layers] == [l["image"] for l in doc.layers], words)

    # ------------------------------------------------------------ saving what couldn't be opened again
    path = home / "mine.easel"
    doc = ez.Document(64, 64, "#336699")
    assert saved(doc, path) == ""
    before = path.read_bytes()

    def refused(name: str, advice: str, **limits):
        with mock.patch.multiple(ez, create=True, **limits):
            words = saved(doc, path)
            # (it must be what opening would refuse, or the person is stopped for nothing)
            doc_path = home / "check.easel"
            with mock.patch.object(ez.Document, "check_opens_again", lambda *_: None, create=True):
                could = saved(doc, doc_path)
            back, _, _ = opened(str(doc_path)) if not could else (None, "", 0)
        whole = back is not None and len(back.layers) == len(doc.layers) and len(back.layers[-1].get("shapes") or []) == len(doc.layers[-1].get("shapes") or [])
        check(f"{name}: said when it's saved, and the old file is as it was", advice in words and "work is still open" in words and path.read_bytes() == before, words)
        check(f"{name}: opening would indeed have refused it, or lost some", not whole)
        check(f"{name}: nothing is left beside it", not [p for p in home.iterdir() if p.name.startswith((".mine", "mine")) and p != path], list(home.iterdir()))

    for i in range(3):
        doc.layers.append(ez.new_layer("pixel", f"L{i}", 64, 64))
    layers = len(doc.layers)
    one = 64 * 64 * 4
    refused("more layers than fit the memory", "Merge some layers", LOAD_LIMIT=layers * one)
    refused("too many layers", "Merge some layers", LAYERS_LIMIT=layers - 1)
    refused("pictures too big for the file", "Merge some layers", PICTURES_LIMIT=10, BESIDES_PICTURES=0)
    with mock.patch.multiple(ez, LOAD_LIMIT=(layers + 1) * one):
        words = saved(doc, home / "edge.easel")
        back, said, _ = opened(str(home / "edge.easel"))
        check("exactly at the limit: saved, and it opens again", words == "" and back is not None and len(back.layers) == layers, (words, said))

    shapes = ez.new_layer("vector", "Drawing", 64, 64)
    shapes["shapes"] = [{"id": f"s{i}", "type": "rect", "x": 1, "y": 1, "w": 9, "h": 9, "fill": "#000000", "stroke": "", "width": 1} for i in range(40)]
    doc.layers.append(shapes)
    refused("more shapes on a layer than are read", "shapes", SHAPES_LIMIT=30)
    refused("a manifest that's too long", "shapes", MANIFEST_LIMIT=2000)

    photo = QImage(64, 64, QImage.Format.Format_ARGB32_Premultiplied)
    photo.fill(0xFFAA5511)
    photo.setText("Notes", os.urandom(10 * MB).hex())
    wordy = ez.Document(64, 64, None)
    wordy.layers[0]["image"] = photo
    words = saved(wordy, home / "wordy.easel")
    back, said, _ = opened(str(home / "wordy.easel"))
    check("a layer that came with 20 MB of words is saved, and opens again", words == "" and back is not None and not back.damaged
          and back.layers[0]["image"].pixelColor(5, 5).name() == "#aa5511", (words, said))
finally:
    shutil.rmtree(home, ignore_errors=True)

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
