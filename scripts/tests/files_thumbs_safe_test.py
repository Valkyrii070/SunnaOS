"""The small pictures of Files and Photos, of files made to do harm. They're drawn as soon as a folder is shown, so each of
these hurt by only lying there: they took gigabytes, never ended, or showed a file of this computer.

Every file is drawn in a program of its own, to measure the memory Qt takes (which Python doesn't see) and to stop it.

    QT_QPA_PLATFORM=offscreen python3 scripts/tests/files_thumbs_safe_test.py .
"""
import base64
import gzip
import json
import os
import resource
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
import zlib
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("run this as an ordinary user")

ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
home = Path(tempfile.mkdtemp(prefix="thumbs-safe-"))
os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "config"), XDG_CACHE_HOME=str(home / "cache"), XDG_DATA_HOME=str(home / "data"),
                  XDG_RUNTIME_DIR=str(home), QT_QPA_PLATFORM="offscreen", DBUS_SESSION_BUS_ADDRESS=f"unix:path={home}/none")
MB = 1 << 20
MOST_GROWTH, LONGEST, ROOM = 200, 20, 6 << 30     # MB a picture may take, seconds, and where the program drawing it is stopped
SVG = 'xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"'
failed = passed = 0

# draws one file and says: MB it took, the picture's width, and the colours at its middle
DRAW = """
import sys
sys.path[:0] = sys.argv[3:]
from PySide6.QtGui import QGuiApplication
app = QGuiApplication([])
import huginn_app_thumbs as thumbs
had = lambda: int(open("/proc/self/status").read().split("VmHWM:")[1].split()[0]) >> 10
provider = getattr(thumbs, sys.argv[1])()
before = had()
image = provider.requestImage(sys.argv[2], None, None)
print(had() - before, image.width(), image.pixelColor(image.width() // 2, image.height() // 2).name())
"""


def check(name, good, extra=""):
    global failed, passed
    print(("ok   " if good else "FAIL ") + name + ("" if good else f"   {extra}"), flush=True)
    passed, failed = passed + bool(good), failed + (not good)


def drawn(path, provider="FileThumb", room=ROOM):
    """(MB taken, width, colour in the middle), or None when it never ended or fell over."""
    try:
        out = subprocess.run([sys.executable, "-c", DRAW, provider, str(path), ROOT + "/apps", ROOT + "/shell"], capture_output=True, text=True,
                             timeout=LONGEST, preexec_fn=(lambda: resource.setrlimit(resource.RLIMIT_AS, (room, room))) if room else None)
        took, width, colour = out.stdout.split()
        return int(took), int(width), colour
    except (subprocess.TimeoutExpired, ValueError):
        return None


def harmless(name, path, shown=None, provider="FileThumb", room=ROOM):
    """`shown`: the colour it still has in the middle; "icon": no picture of it; None: either."""
    got = drawn(path, provider, room)
    right = got is not None and got[0] < MOST_GROWTH and (shown is None or (got[1] == 1 if shown == "icon" else got[1] > 1 and got[2] == shown))
    check(name, right, got or "never ended, or fell over")


def chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def png(w, h, extra=b"", colour=b"\x33\x66\x99") -> bytes:
    rows = zlib.compress((b"\0" + colour * w) * h, 9)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + extra + chunk(b"IDAT", rows) + chunk(b"IEND", b"")


def put(name, data):
    path = home / name
    path.write_bytes(data) if isinstance(data, bytes) else path.write_text(data, encoding="utf-8")
    return path


def zipped(name, parts, lie=0):
    """A zip; `lie`: what every part longer than that claims to unpack to."""
    path = home / name
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for part, data in parts.items():
            z.writestr(part, data)
    if lie:
        raw = path.read_bytes()
        for data in parts.values():
            if len(data) > lie:
                raw = raw.replace(struct.pack("<I", len(data)), struct.pack("<I", lie))
        path.write_bytes(raw)
    return path


def data_uri(picture: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(picture).decode()


WORDS = chunk(b"zTXt", b"k\0\0" + zlib.compress(b"A" * 7_000_000, 9)) * 60      # 400 KB that unpack to 420 MB
BLUE = "#336699"
OTHER = "#cc3300"
secret = put("secret.png", png(64, 64, colour=b"\xff\0\0"))

try:
    # ------------------------------------------------------------ pictures
    harmless("a PNG with 420 MB of words packed in it: drawn, without them", put("words.png", png(32, 32, WORDS)), BLUE)
    harmless("…and on the Photos wall", home / "words.png", BLUE, "RoundThumb")
    harmless("a picture 1 pixel wide and 20,000 high: the icon", put("tall.png", png(1, 20_000)), "icon")
    os.mkfifo(home / "pipe.png")
    harmless("a pipe called .png: the icon, and it ends", home / "pipe.png", "icon")
    harmless("…and on the Photos wall", home / "pipe.png", None, "RoundThumb")

    # ------------------------------------------------------------ drawings
    blank = f'<svg {SVG} width="9" height="9">'.encode()
    harmless("a drawing that unpacks to 600 MB: the icon", put("packed.svg", gzip.compress(blank + b" " * (600 * MB) + b"</svg>")), "icon")
    shows = f'<svg {SVG} width="64" height="64"><image width="64" height="64" xlink:href="{secret}"/></svg>'
    harmless("a drawing that shows another file: the icon", put("shows.svg", shows), "icon")
    harmless("…also when it's called .png", put("shows.png", shows), "icon")
    inner = data_uri(png(32, 32, WORDS))
    for name, uri in (("as it is", inner), ("spelled so it isn't seen", inner.replace("data:", "d&#97;ta&#58;"))):
        harmless(f"a picture full of words inside a drawing, its address {name}: drawn, without them",
                 put("inner.svg", f'<svg {SVG} width="64" height="64"><image width="64" height="64" xlink:href="{uri}"/></svg>'), BLUE)

    # ------------------------------------------------------------ documents
    thumb = "Thumbnails/thumbnail.png"
    harmless("a document whose own picture unpacks to 600 MB: the icon", zipped("bomb.odt", {thumb: png(32, 32) + b"\0" * (600 * MB)}), "icon")
    harmless("…and one that claims it's 100 bytes", zipped("lying.odt", {thumb: png(32, 32) + b"\0" * (600 * MB)}, lie=100), "icon")
    harmless("a document whose own picture is full of words: drawn, without them", zipped("words.odt", {thumb: png(32, 32, WORDS)}), BLUE)
    harmless("a document whose own picture is 1 × 20,000: the icon", zipped("tall.odt", {thumb: png(1, 20_000)}), "icon")
    names = zipped("names.odt", {thumb: png(32, 32)})
    with zipfile.ZipFile(names, "a") as z:
        for i in range(150_000):
            z.writestr(f"{i:060}", b"")
    harmless("a document with 150,000 parts: the icon", names, "icon")
    sheet = b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData/></worksheet>' + b" " * (600 * MB)
    for lie in (0, 100):
        harmless("an Excel file that unpacks to 600 MB" + (" and claims 100 bytes" if lie else ""),
                 zipped("bomb.xlsx", {"xl/workbook.xml": sheet, "xl/sharedStrings.xml": b"<sst/>"}, lie=lie), "icon")

    writer = '<html><head><meta name="huginn-writer" content="1"></head><body>'
    harmless("a page with a picture that never ends (/dev/zero): drawn without it", put("zero.html", writer + '<img src="file:///dev/zero"><p>x'))
    big = f'<img src="{{}}" width="700" height="1000">'
    harmless("a page that shows another file: drawn without it", put("shows.html", writer + big.format(secret.as_uri())), "#ffffff")
    harmless("a page that shows its own picture", put("own.html", writer + big.format(data_uri(png(64, 64)))), BLUE)
    harmless("a page with 20 tables inside one another: it ends", put("tables.html", writer + "<table><tr><td>" * 20 + "x" + "</td></tr></table>" * 20))

    harmless("a presentation of 8 million nothings: the icon", put("many.hslides", '{"format":"huginn-slides-2","slides":[{"items":[]}],"x":[' + "{}," * 8_000_000 + "0]}"), "icon")
    harmless("a presentation with 3 million lines: the icon", put("lines.hslides", json.dumps({"slides": [{"title": "a", "body": "\n" * 3_000_000}]})), "icon")
    slide = {"id": "s", "items": [], "bg": {"picture": data_uri(png(32, 32, WORDS))}}
    harmless("a slide whose picture is full of words: drawn, without them", put("words.hslides", json.dumps({"format": "huginn-slides-2", "slides": [slide]})), BLUE)

    # (no limit on the program's room: the PDF reader sets aside far more than it uses)
    page = b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 %d %d]>>endobj\n"
    harmless("a PDF page 1 point wide and 3,000 high: the icon", put("tall.pdf", b"%PDF-1.4\n" + page % (1, 3000) + b"trailer<</Root 1 0 R>>\n"), "icon", room=0)
    harmless("an ordinary PDF page", put("page.pdf", b"%PDF-1.4\n" + page % (300, 400) + b"trailer<</Root 1 0 R>>\n"), "#ffffff", room=0)

    if shutil.which("ffmpeg"):
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=red:s=2x8000:d=1:r=2", "-pix_fmt", "yuv420p", "-c:v", "ffv1", str(home / "tall.mkv")], check=True)
        harmless("a film 2 pixels wide and 8,000 high", home / "tall.mkv")
        (home / "list.mp4").write_text(f"ffconcat version 1.0\nfile {secret.name}\n", encoding="utf-8")
        harmless("a film that's only a list naming another file: the icon", home / "list.mp4", "icon")
    else:
        print("skip the films: no ffmpeg here")

    # ------------------------------------------------------------ ordinary ones still show
    harmless("an ordinary picture", put("plain.png", png(400, 300)), BLUE)
    harmless("…and on the Photos wall", home / "plain.png", BLUE, "RoundThumb")
    entity = f'<!DOCTYPE svg [<!ENTITY st "fill:{OTHER}">]><svg {SVG} width="64" height="64"><rect width="64" height="64" style="&st;"/></svg>'
    harmless("a drawing from Illustrator, with its shorthands", put("illustrator.svg", entity), OTHER)
    folded = "&#10;".join(data_uri(png(64, 64))[i:i + 76] for i in range(0, len(data_uri(png(64, 64))), 76))
    harmless("a drawing from Inkscape, with a picture in it", put("inkscape.svg", f'<svg {SVG} width="64" height="64"><image width="64" height="64" xlink:href="{folded}"/></svg>'), BLUE)
    harmless("a document's own picture", zipped("plain.odt", {thumb: png(256, 200)}), BLUE)
finally:
    shutil.rmtree(home, ignore_errors=True)

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
