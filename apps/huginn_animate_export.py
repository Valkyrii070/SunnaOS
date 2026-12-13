"""Animate's exports, each drawn the same way as the stage (through the camera, when there is one):

    mp4, webm   video through ffmpeg, with the sound layers mixed in
    gif         through ffmpeg (a palette made for it), or Pillow without ffmpeg
    webp, apng  animated pictures for the web (Pillow); they keep see-through backgrounds
    png         a folder of frames
    sheet       a sprite sheet for games: one PNG of every frame in a grid, a JSON file saying where each is (the
                common "frames" hash that Phaser, PixiJS and others read), and a Godot SpriteFrames resource (.tres)
                ready for an AnimatedSprite2D
    svg         an animated SVG (each frame stays vector; browsers play it)

Options: {"bg": False for a see-through background, "scale": 0.25–4, "range": [first, last] frames}."""
import contextlib
import json
import math
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, QSize
from PySide6.QtGui import QImage, QPainter

import huginn_animate_doc as ad
import huginn_store

KINDS = ("mp4", "webm", "gif", "webp", "apng", "png", "sheet", "svg")
VIDEO = ("mp4", "webm")
SOUND_TYPES = ("*.wav", "*.mp3", "*.ogg", "*.oga", "*.opus", "*.flac", "*.m4a", "*.aac")


def frames_of(doc: dict, opts: dict) -> list:
    a, b = (opts.get("range") or [0, doc["length"] - 1])[:2]
    a, b = max(0, min(int(a), doc["length"] - 1)), max(0, min(int(b), doc["length"] - 1))
    return list(range(min(a, b), max(a, b) + 1))


def size_of(doc: dict, opts: dict, even: bool = False):
    k = max(0.05, min(4.0, float(opts.get("scale", 1.0))))
    w, h = max(1, round(doc["w"] * k)), max(1, round(doc["h"] * k))
    if even:
        w, h = w - w % 2 or 2, h - h % 2 or 2
    return w, h, k


def image(doc: dict, frame: int, opts: dict, even: bool = False) -> QImage:
    w, h, k = size_of(doc, opts, even)
    img = ad.frame_image(doc, frame, k, bg=opts.get("bg", True) is not False)
    return img.copy(0, 0, w, h) if (img.width(), img.height()) != (w, h) else img


def _rgba_bytes(img: QImage) -> bytes:
    img = img.convertToFormat(QImage.Format.Format_RGBA8888)
    w, h = img.width(), img.height()
    if img.bytesPerLine() == w * 4:
        return bytes(img.constBits())[: w * h * 4]
    return b"".join(bytes(img.constScanLine(y))[: w * 4] for y in range(h))


def _pil(img: QImage):
    from PIL import Image
    img = img.convertToFormat(QImage.Format.Format_RGBA8888)
    return Image.frombuffer("RGBA", (img.width(), img.height()), _rgba_bytes(img), "raw", "RGBA", 0, 1).copy()


def sounds_in(doc: dict, base: Path = None) -> list:
    """The sound layers that will be heard: (file, start frame, volume)."""
    out = []
    states = ad.layer_states(doc["layers"])                       # (a hidden folder silences the sounds in it, as it hides drawings)
    for la in doc["layers"]:
        snd = la.get("sound") if la.get("kind") == "sound" else None
        shows, op, _locked = states.get(la.get("id"), (la.get("visible", True), 1.0, False))
        if snd and snd.get("file") and shows:
            f = Path(snd["file"])
            if not f.is_absolute() and base is not None:
                f = base / f
            if f.is_file():
                out.append((str(f), snd.get("start", 0), snd.get("volume", 1.0) * op))
    return out


class Cancelled(Exception):
    """Raised by an export's step callback when the export is stopped."""


IN_MEMORY = 2 << 30          # bytes of frames an animated WebP, APNG or GIF may hold while it's made (Pillow keeps them all)


def export(doc: dict, kind: str, out: Path, opts: dict = None, step=lambda f: None, base: Path = None) -> str:
    """Write an export; what was written (a file or a folder). Raises OSError with a plain reason if it can't, and
    Cancelled (from `step`) when it's stopped."""
    opts = dict(opts or {})
    frames = frames_of(doc, opts)
    out = Path(out)
    if kind == "png":
        existed = out.exists()
        out.parent.mkdir(parents=True, exist_ok=True)
        with huginn_store.locked(out.parent / f".{out.name}", wait=10.0):
            out.mkdir(parents=True, exist_ok=True)
            names = set()
            try:
                with contextlib.ExitStack() as stack:
                    for n, f in enumerate(frames):
                        name = out / f"frame-{n + 1:05d}.png"
                        names.add(name.name)
                        tmp = stack.enter_context(huginn_store.staged_write(name, mode=None, preserve_mode=True, suffix=".saving.png"))
                        if not image(doc, f, opts).save(str(tmp), "PNG") or not tmp.is_file() or tmp.stat().st_size == 0:
                            raise OSError(f"{name.name} couldn't be written")
                        step((n + 1) / len(frames))
            except BaseException:
                if not existed:
                    with contextlib.suppress(OSError):
                        out.rmdir()
                raise
            for old in out.glob("frame-*.png"):
                if old.name not in names:
                    old.unlink(missing_ok=True)
        return str(out)
    if kind in ("webp", "apng") or (kind == "gif" and not shutil.which("ffmpeg")):
        w, h, _ = size_of(doc, opts)
        if len(frames) * w * h * 4 > IN_MEMORY:
            raise OSError(f"{len(frames)} frames at {w} × {h} is too much to make as one {kind.upper()}: export a video or PNG frames, "
                          "choose a smaller size, or export a chosen stretch")
        pics = []
        for n, f in enumerate(frames):
            pics.append(_pil(image(doc, f, opts)))
            step((n + 1) / len(frames) * 0.9)
        ms = max(10, round(1000 / doc["fps"]))
        with huginn_store.staged_write(out, mode=None, preserve_mode=True, suffix=f".saving{out.suffix or '.' + kind}") as tmp:
            if kind == "webp":
                pics[0].save(str(tmp), "WEBP", save_all=True, append_images=pics[1:], duration=ms, loop=0, quality=92, method=4)
            elif kind == "apng":
                pics[0].save(str(tmp), "PNG", save_all=True, append_images=pics[1:], duration=ms, loop=0, disposal=1, blend=0)
            else:
                pics[0].save(str(tmp), "GIF", save_all=True, append_images=pics[1:], duration=ms, loop=0, disposal=2)
            if not tmp.is_file() or tmp.stat().st_size == 0:
                raise OSError(f"{out.name} couldn't be written")
        step(1.0)
        return str(out)
    if kind == "sheet":
        return sprite_sheet(doc, out, opts, frames, step)
    if kind == "svg":
        return svg(doc, out, opts, frames, step)
    if kind in VIDEO + ("gif",):
        return video(doc, kind, out, opts, frames, step, base)
    raise OSError(f"Flipbook can't export {kind}.")


def video(doc: dict, kind: str, out: Path, opts: dict, frames: list, step, base: Path = None) -> str:
    if not shutil.which("ffmpeg"):
        raise OSError("exporting video needs ffmpeg, which isn't installed")
    w, h, _ = size_of(doc, opts, even=kind in VIDEO)
    fps = doc["fps"]
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-"]
    sounds = sounds_in(doc, base) if kind in VIDEO else []
    first = frames[0]
    mix = []
    for n, (f, start, vol) in enumerate(sounds):
        lead = (start - first) / fps                              # (a sound that began before the first frame is cut in)
        if lead < 0:
            cmd += ["-ss", f"{-lead:.3f}"]
        cmd += ["-i", f]
        ms = max(0, round(lead * 1000))
        mix.append(f"[{n + 1}:a]adelay={ms}|{ms},volume={vol:.3f}[a{n}]")
    codec = {"mp4": ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", "-preset", "veryfast", "-movflags", "+faststart"],
             "webm": ["-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-b:v", "0", "-crf", "30", "-row-mt", "1"],
             "gif": ["-filter_complex", "[0:v]split[a][b];[a]palettegen=reserve_transparent=1[p];[b][p]paletteuse=dither=sierra2_4a", "-loop", "0"]}[kind]
    if mix:
        chain = ";".join(mix) + ";" + "".join(f"[a{n}]" for n in range(len(mix))) + f"amix=inputs={len(mix)}:normalize=0:duration=longest[aout]"
        codec = codec + ["-filter_complex", chain, "-map", "0:v", "-map", "[aout]", "-c:a", "aac" if kind == "mp4" else "libopus", "-b:a", "192k"]
        codec += ["-t", f"{len(frames) / fps:.3f}"]
    codec += ["-frames:v", str(len(frames))]
    out.parent.mkdir(parents=True, exist_ok=True)
    target_mode = huginn_store._target_mode(out, None, True, False)
    fd, part_str = tempfile.mkstemp(dir=str(out.parent), prefix=f".{out.stem}.", suffix=f".part{out.suffix or '.' + kind}")
    os.close(fd)
    part = Path(part_str)                                         # unique part beside target, keeping ending for ffmpeg
    proc = subprocess.Popen(cmd + codec + [str(part)], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    said = []                                                     # (ffmpeg's complaints read as they come: it never waits on them)
    reader = threading.Thread(target=lambda: said.append(proc.stderr.read()), daemon=True)
    reader.start()
    try:
        try:
            for n, f in enumerate(frames):
                proc.stdin.write(_rgba_bytes(image(doc, f, opts, even=kind in VIDEO)))
                step((n + 1) / len(frames) * 0.95)
            proc.stdin.close()
        except BrokenPipeError:
            pass
        code = proc.wait()
        reader.join(5)
        err = b"".join(said).decode(errors="replace").strip()
        if code != 0 or not part.is_file() or part.stat().st_size == 0:
            raise OSError(err.splitlines()[-1] if err else f"ffmpeg stopped ({code})")
        sfd = os.open(str(part), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            huginn_store._set_mode(sfd, target_mode)
            os.fsync(sfd)
        finally:
            os.close(sfd)
        os.replace(part, out)
        huginn_store._fsync_dir(out.parent)
    except BaseException:                                         # a frame that couldn't be drawn, a stop: no ffmpeg left behind
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        try:                                                      # (its pipe let go of now, not when it's collected)
            proc.stdin.close()
        except OSError:
            pass
        part.unlink(missing_ok=True)
        raise
    step(1.0)
    return str(out)


def _godot_res(png: Path) -> str:
    """The sheet's path as Godot finds it: from the project it's in (project.godot further up), or beside the .tres."""
    for up in png.parents:
        if (up / "project.godot").is_file():
            return _tres_text("res://" + png.relative_to(up).as_posix())
    return _tres_text(png.name)


def _tres_text(s: str) -> str:
    """A path as it goes inside a .tres's quotes: a quote, backslash or line break in a folder's name would end the
    string there (and the resource wouldn't load)."""
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "")


def sprite_sheet(doc: dict, out: Path, opts: dict, frames: list, step) -> str:
    """out is the PNG; beside it, the same name .json and .tres."""
    opts = dict({"bg": False}, **opts)                             # (game sprites see through, unless asked)
    w, h, _ = size_of(doc, opts)
    n = len(frames)
    cols = max(1, math.ceil(math.sqrt(n * h / max(1, w))))         # (as near a square sheet as the frames make)
    cols = min(cols, n)
    rows = math.ceil(n / cols)
    if cols * w > 16384 or rows * h > 16384:                       # (game engines don't load textures past 16384 a side)
        raise OSError(f"{n} frames at {w} × {h} make a sheet {cols * w} × {rows * h}: more than a texture can be. "
                      "Choose a smaller size, or export a chosen stretch")
    sheet = QImage(cols * w, rows * h, QImage.Format.Format_RGBA8888)
    sheet.fill(0)
    p = QPainter(sheet)
    rects = []
    for i, f in enumerate(frames):
        x, y = (i % cols) * w, (i // cols) * h
        p.drawImage(x, y, image(doc, f, opts))
        rects.append((x, y))
        step((i + 1) / n * 0.9)
    p.end()
    out = out.with_suffix(".png")
    stem = out.stem
    ms = round(1000 / doc["fps"])
    meta = {"frames": {f"{stem}_{i:04d}": {"frame": {"x": x, "y": y, "w": w, "h": h}, "rotated": False, "trimmed": False,
                                           "spriteSourceSize": {"x": 0, "y": 0, "w": w, "h": h}, "sourceSize": {"w": w, "h": h}, "duration": ms}
                       for i, (x, y) in enumerate(rects)},
            "meta": {"app": "Sunna OS Flipbook", "image": out.name, "format": "RGBA8888", "size": {"w": cols * w, "h": rows * h}, "scale": "1",
                     "frameTags": [{"name": stem, "from": 0, "to": n - 1, "direction": "forward"}], "fps": doc["fps"]}}
    res = _godot_res(out).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")   # (a quote in a folder's name can't end the string)
    lines = [f'[gd_resource type="SpriteFrames" load_steps={n + 2} format=3]', "", f'[ext_resource type="Texture2D" path="{res}" id="1_sheet"]', ""]
    for i, (x, y) in enumerate(rects):
        lines += [f'[sub_resource type="AtlasTexture" id="AtlasTexture_{i}"]', 'atlas = ExtResource("1_sheet")', f"region = Rect2({x}, {y}, {w}, {h})", ""]
    frames_tres = ", ".join('{\n"duration": 1.0,\n"texture": SubResource("AtlasTexture_%d")\n}' % i for i in range(n))
    name = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in stem.lower()) or "default"
    lines += ["[resource]", 'animations = [{\n"frames": [' + frames_tres + '],\n"loop": true,\n"name": &"' + name + '",\n"speed": ' + f"{float(doc['fps'])}" + "\n}]", ""]
    json_text = json.dumps(meta, indent=1)
    tres_text = "\n".join(lines)
    # Stage the PNG, JSON and .tres together before replacing any of them so a failure never mixes files from two runs.
    with huginn_store.locked(out, wait=10.0), contextlib.ExitStack() as stack:
        tmp_png = stack.enter_context(huginn_store.staged_write(out, mode=None, preserve_mode=True, suffix=".saving.png"))
        tmp_json = stack.enter_context(huginn_store.staged_write(out.with_suffix(".json"), mode=None, preserve_mode=True, suffix=".saving.json"))
        tmp_tres = stack.enter_context(huginn_store.staged_write(out.with_suffix(".tres"), mode=None, preserve_mode=True, suffix=".saving.tres"))
        if not sheet.save(str(tmp_png), "PNG") or not tmp_png.is_file() or tmp_png.stat().st_size == 0:
            raise OSError(f"couldn't write {out}")
        tmp_json.write_text(json_text, encoding="utf-8")
        tmp_tres.write_text(tres_text, encoding="utf-8")
        if tmp_json.stat().st_size == 0 or tmp_tres.stat().st_size == 0:
            raise OSError(f"couldn't write {out}")
    step(1.0)
    return str(out)


def svg(doc: dict, out: Path, opts: dict, frames: list, step) -> str:
    """Every frame drawn as SVG (shapes stay shapes), shown one after another by the SVG's own animation."""
    from PySide6.QtSvg import QSvgGenerator
    w, h, k = size_of(doc, opts)
    n = len(frames)
    dur = n / doc["fps"]
    # written to the file a frame at a time (every frame's drawing was held, then joined, then written), through a
    # unique part file beside the target, flushed to disk before taking the name
    out.parent.mkdir(parents=True, exist_ok=True)
    target_mode = huginn_store._target_mode(out, None, True, False)
    fd, part_str = tempfile.mkstemp(dir=str(out.parent), prefix=f".{out.stem}.", suffix=f".part{out.suffix or '.svg'}")
    part = Path(part_str)
    fh = None
    try:
        huginn_store._set_mode(fd, target_mode)
        fh = os.fdopen(fd, "w", encoding="utf-8")
        fd = -1
        fh.write(f'<?xml version="1.0" encoding="UTF-8"?>\n<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
                 f'width="{w}" height="{h}" viewBox="0 0 {w} {h}">\n<title>{_esc(out.stem)}</title>\n')
        _svg_frames(doc, fh, frames, opts, w, h, k, dur, step, QSvgGenerator)
        fh.write("</svg>\n")
        fh.flush()
        os.fsync(fh.fileno())
        fh.close()
        fh = None
        if not part.is_file() or part.stat().st_size == 0:
            raise OSError(f"couldn't write {out}")
        os.replace(part, out)
        huginn_store._fsync_dir(out.parent)
    except BaseException:
        if fh is not None:
            fh.close()
        elif fd >= 0:
            os.close(fd)
        part.unlink(missing_ok=True)
        raise
    step(1.0)
    return str(out)


def _svg_frames(doc, fh, frames, opts, w, h, k, dur, step, QSvgGenerator) -> None:
    n = len(frames)
    for i, f in enumerate(frames):
        data = QByteArray()
        buf = QBuffer(data)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        gen = QSvgGenerator()
        gen.setOutputDevice(buf)
        gen.setSize(QSize(w, h))
        gen.setViewBox(QRectF(0, 0, w, h))
        p = QPainter(gen)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(k, k)
        ad.render(doc, f, p, bg=opts.get("bg", True) is not False)
        p.end()
        buf.close()
        text = bytes(data).decode("utf-8", errors="replace")
        start, end = text.find(">", text.find("<svg")) + 1, text.rfind("</svg>")
        body = text[start:end]
        for tag in ("<title>", "<desc>"):                              # (the generator's own title and description)
            a = body.find(tag)
            if a >= 0:
                body = body[:a] + body[body.find("</" + tag[1:], a) + len(tag) + 1:]
        anim = ""
        if n > 1:                                   # (shown from i/n to (i+1)/n of the way through, hidden otherwise)
            a, b = i / n, (i + 1) / n
            if i == 0:
                vals, keys = "inline;none", f"0;{b:.6f}"
            elif i == n - 1:
                vals, keys = "none;inline", f"0;{a:.6f}"
            else:
                vals, keys = "none;inline;none", f"0;{a:.6f};{b:.6f}"
            anim = f'<animate attributeName="display" values="{vals}" keyTimes="{keys}" dur="{dur:.4f}s" calcMode="discrete" repeatCount="indefinite"/>'
        fh.write(f'<g display="{"inline" if i == 0 else "none"}">{anim}{body}</g>\n')
        step((i + 1) / n * 0.95)


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def waveform(path: str, fps: int, most_frames: int = 200000) -> list:
    """A sound's loudness at each frame (0–1, the loudest frame 1), for drawing it along the timeline; [] if it can't
    be read. ffmpeg reads it (any kind it knows) as 8 kHz mono."""
    if not shutil.which("ffmpeg") or not os.path.isfile(path):
        return []
    try:
        # (only as much as the timeline can show: an hour-long recording was read whole into memory for it)
        most_s = min(4 * 3600, most_frames / max(1, fps))
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-t", f"{most_s:.3f}", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                             capture_output=True, timeout=120).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    import array
    a = array.array("h")
    a.frombytes(raw[: len(raw) - len(raw) % 2])
    per = max(1, round(8000 / fps))
    out = []
    for i in range(0, min(len(a), per * most_frames), per):
        chunk = a[i:i + per]
        out.append(max(abs(min(chunk)), abs(max(chunk))) if chunk else 0)
    top = max(out) if out else 0
    return [round(v / top, 3) for v in out] if top else [0.0 for _ in out]
