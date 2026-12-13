"""The small pictures Files and Photos draw (image://filethumb, roundthumb and photoedit): made off the window's thread,
and kept for the next time. A document's is its first page, read with Writer's, Sheets' and Slides' own modules.

It never imports huginn_app.
"""
import os
import shutil
import subprocess
import time
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QImage, QImageReader, QPainter, QPainterPath
from PySide6.QtQuick import QQuickImageProvider

from huginn_app_core import VIDEO

OFFICE_THUMBS = {".odt", ".ods", ".odp", ".odg", ".docx", ".xlsx", ".pptx", ".hslides", ".html", ".htm", ".hsheet"}   # documents shown by their first page


class FileThumb(QQuickImageProvider):
    """image://filethumb/<path>?<stamp>: a small rounded picture of an image file for Files, made off the window's
    thread and kept in ~/.cache/huginn/thumbs so a folder of photos opens at once the second time."""
    W, H, R = 128, 108, 22

    def __init__(self):
        super().__init__(QQuickImageProvider.ImageType.Image, QQuickImageProvider.Flag.ForceAsynchronousImageLoading)
        self._cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "huginn" / "thumbs"
        self._last = ("", None)
        try:
            # keep the cache from growing for ever, and from keeping pictures of photos long gone: none not looked at for
            # 30 days (each use touches its file), and past 5000 the oldest half
            cutoff = time.time() - 30 * 86400
            stale_tmp = time.time() - 300
            kept = []
            for f in self._cache.iterdir() if self._cache.is_dir() else ():
                try:
                    if f.name.startswith(".") and ".saving" in f.name:
                        if f.stat().st_mtime < stale_tmp:
                            f.unlink(missing_ok=True)
                        continue
                    if not f.name.endswith(".png"):
                        continue
                    if f.stat().st_mtime < cutoff:
                        f.unlink()
                    else:
                        kept.append(f)
                except OSError:
                    pass
            kept.sort(key=lambda f: f.stat().st_mtime)
            for old in kept[:len(kept) // 2] if len(kept) > 5000 else []:
                old.unlink(missing_ok=True)
        except OSError:
            pass

    def requestImage(self, ident, size, requested):
        import hashlib
        from urllib.parse import unquote
        big = ident.endswith("&big")                             # the Space-bar preview: the whole picture, large, not kept
        name = ident.rsplit("?", 1)[0]
        path = name if os.path.exists(name) else unquote(name)
        none = QImage(1, 1, QImage.Format.Format_ARGB32_Premultiplied)      # "no picture": Files shows the icon instead
        none.fill(Qt.GlobalColor.transparent)
        try:
            st = os.stat(path)
        except OSError:
            return none
        kept = self._cache / (hashlib.sha1(f"{path}|{st.st_mtime_ns}|{st.st_size}".encode()).hexdigest() + ".png")
        if big and self._last[0] == kept.name:
            return self._last[1]                                   # Qt asks twice when the preview opens; don't decode twice
        if kept.exists() and not big:
            try:
                saved = QImage(str(kept)) if kept.stat().st_size > 0 else QImage()
            except OSError:
                saved = QImage()
            if not saved.isNull() and saved.width() > 0 and saved.height() > 0:
                try:
                    os.utime(kept)                             # (in use: kept past the 30 days)
                except OSError:
                    pass
                return saved
        suffix = os.path.splitext(path)[1].lower()
        if suffix == ".pdf":
            picture = self._pdf(path, 1100 if big else self.W * 2)
        elif suffix in OFFICE_THUMBS:
            picture = self._office(path, suffix)
        elif suffix in VIDEO:
            picture = self._video(path, 960 if big else self.W * 2)
        elif big:
            reader = QImageReader(path)
            reader.setAutoTransform(True)
            full = reader.size()
            if not full.isValid() or full.width() * full.height() > 120_000_000:
                return none
            if full.width() > 1400 or full.height() > 1000:
                reader.setScaledSize(full.scaled(QSize(1400, 1000), Qt.AspectRatioMode.KeepAspectRatio))
            picture = reader.read()
        else:
            reader = QImageReader(path)
            reader.setAutoTransform(True)
            full = reader.size()
            if not full.isValid() or full.width() * full.height() > 120_000_000:  # not a picture, or too big to be worth it
                return none
            reader.setScaledSize(full.scaled(QSize(self.W * 2, self.H * 2), Qt.AspectRatioMode.KeepAspectRatioByExpanding))
            picture = reader.read()
        if picture is None or picture.isNull():
            return none
        if big:
            self._last = (kept.name, picture)
            return picture
        out = QImage(self.W, self.H, QImage.Format.Format_ARGB32_Premultiplied)
        out.fill(Qt.GlobalColor.transparent)
        picture = picture.scaled(self.W, self.H, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
        painter = QPainter(out)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        shape = QPainterPath()
        shape.addRoundedRect(0, 0, self.W, self.H, self.R, self.R)
        painter.setClipPath(shape)
        painter.drawImage((self.W - picture.width()) // 2, 0 if suffix in {".pdf"} | OFFICE_THUMBS - {".pptx", ".odp", ".hslides"} else (self.H - picture.height()) // 2, picture)
        if suffix in VIDEO:                                       # a small play mark, so a video isn't taken for a photo
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 150))
            painter.drawEllipse(self.W - 40, self.H - 40, 30, 30)
            mark = QPainterPath()
            mark.moveTo(self.W - 29, self.H - 32)
            mark.lineTo(self.W - 29, self.H - 18)
            mark.lineTo(self.W - 17, self.H - 25)
            mark.closeSubpath()
            painter.setBrush(QColor(255, 255, 255, 235))
            painter.drawPath(mark)
        painter.end()
        try:
            # pictures of your files are yours alone (the cache was readable by every account here)
            import huginn_store
            self._cache.mkdir(mode=0o700, parents=True, exist_ok=True)
            if self._cache.stat().st_mode & 0o077:
                os.chmod(self._cache, 0o700)
            with huginn_store.staged_write(kept, mode=0o600, suffix=".saving.png") as tmp:
                if not out.save(str(tmp), "PNG") or not tmp.is_file() or tmp.stat().st_size == 0 or QImage(str(tmp)).isNull():
                    raise OSError("couldn't write thumbnail")
        except OSError:
            pass
        return out


    def _office(self, path: str, suffix: str):
        """The picture an office file keeps of its first page (OpenDocument always does; Word, Excel and PowerPoint when
        asked, and PowerPoint by default), or for a Slides presentation its first slide, drawn."""
        import zipfile
        if suffix in (".html", ".htm"):                           # only Writer's own (a web page saved from a browser keeps its icon)
            try:
                if os.path.getsize(path) > 4_000_000:
                    return None
                text = Path(path).read_text(encoding="utf-8", errors="replace")
                if 'name="huginn-writer"' not in text[:4000]:
                    return None
                from PySide6.QtCore import QRectF
                from PySide6.QtGui import QTextDocument
                page_w, page_h, margin = 794, 1123, 96               # A4 at 96 dpi, an inch of margin: near enough for a picture
                doc = QTextDocument()
                doc.setHtml(text)
                doc.setTextWidth(page_w - 2 * margin)
                img = QImage(self.W * 2, round(self.W * 2 * page_h / page_w), QImage.Format.Format_RGB32)
                img.fill(Qt.GlobalColor.white)
                painter = QPainter(img)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.scale(img.width() / page_w, img.width() / page_w)
                painter.translate(margin, margin)
                doc.drawContents(painter, QRectF(0, 0, page_w - 2 * margin, page_h - 2 * margin))
                painter.end()
                return img
            except Exception:                                     # noqa: BLE001
                return None
        if suffix in (".hsheet", ".xlsx"):
            grid = self._sheet(path, suffix)
            if grid is not None or suffix == ".hsheet":
                return grid
        if suffix == ".hslides":
            try:
                import json
                import huginn_slides_model as sm
                deck = json.loads(Path(path).read_text(encoding="utf-8"))
                if deck.get("format") != "huginn-slides-2" or not deck.get("slides"):
                    deck = sm.upgrade(deck)
                first = next((sl for sl in deck["slides"] if not sl.get("hidden")), deck["slides"][0])
                w = sm.slide_w(deck.get("size", "16:9"))
                img = QImage(self.W * 2, round(self.W * 2 * sm.SLIDE_H / w), QImage.Format.Format_ARGB32_Premultiplied)
                img.fill(Qt.GlobalColor.white)
                painter = QPainter(img)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.scale(img.width() / w, img.width() / w)
                sm.paint_slide(painter, deck, first)
                painter.end()
                return img
            except Exception:                                     # noqa: BLE001  (no picture: the icon shows)
                return None
        try:
            with zipfile.ZipFile(path) as z:
                names = set(z.namelist())
                inside = next((n for n in ("Thumbnails/thumbnail.png", "docProps/thumbnail.jpeg", "docProps/thumbnail.png") if n in names), None)
                if inside is None:
                    return None
                img = QImage()
                img.loadFromData(z.read(inside))
                return None if img.isNull() else img
        except (OSError, zipfile.BadZipFile, KeyError):
            return None

    def _sheet(self, path: str, suffix: str):
        """The top-left of the sheet in front: column letters, a dozen rows, the values worked out."""
        try:
            if os.path.getsize(path) > 8_000_000:
                return None
            import huginn_sheet_engine as se
            import huginn_sheets as hs
            if suffix == ".hsheet":
                sheets, front = hs.read_hsheet(Path(path).read_text(encoding="utf-8"))
            else:
                import huginn_xlsx
                sheets, _dropped = huginn_xlsx.read(Path(path))
                front = 0
            if not sheets:
                return None
            book = se.Book()
            book.sheets = sheets
            front = max(0, min(front, len(sheets) - 1))
            rows, cols, cw, rh, head = 12, 5, 56, 18, 14
            img = QImage(head + cols * cw, head + rows * rh, QImage.Format.Format_RGB32)
            img.fill(Qt.GlobalColor.white)
            painter = QPainter(img)
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            painter.fillRect(0, 0, img.width(), head, QColor("#EEF1F5"))
            painter.fillRect(0, 0, head, img.height(), QColor("#EEF1F5"))
            painter.setPen(QColor("#DDE2E8"))
            for c in range(cols + 1):
                painter.drawLine(head + c * cw, 0, head + c * cw, img.height())
            for r in range(rows + 1):
                painter.drawLine(0, head + r * rh, img.width(), head + r * rh)
            font = painter.font()
            font.setPixelSize(9)
            painter.setFont(font)
            painter.setPen(QColor("#8A94A3"))
            for c in range(cols):
                painter.drawText(head + c * cw, 0, cw, head, Qt.AlignmentFlag.AlignCenter, se.col_name(c))
            font.setPixelSize(10)
            painter.setFont(font)
            painter.setPen(QColor("#1F2328"))
            for r in range(rows):
                for c in range(cols):
                    if not book.raw(front, r, c):
                        continue
                    try:
                        v = se.scalar(book.value(front, r, c))
                    except Exception:                             # noqa: BLE001
                        v = "#ERR"
                    number = isinstance(v, (int, float)) and not isinstance(v, bool)
                    shown = (f"{v:,.2f}".rstrip("0").rstrip(".") if number else se.text(v))[:14]
                    painter.drawText(head + c * cw + 3, head + r * rh, cw - 6, rh,
                                     (Qt.AlignmentFlag.AlignRight if number else Qt.AlignmentFlag.AlignLeft) | Qt.AlignmentFlag.AlignVCenter, shown)
            painter.end()
            return img
        except Exception:                                         # noqa: BLE001  (no picture: the icon shows)
            return None

    def _pdf(self, path: str, width: int):
        """The first page, on white."""
        try:
            from PySide6.QtPdf import QPdfDocument
        except ImportError:
            return None
        doc = QPdfDocument(None)
        try:
            if doc.load(path) != QPdfDocument.Error.None_ or doc.pageCount() < 1:
                return None
            page = doc.pagePointSize(0)
            if page.width() <= 0 or page.height() <= 0:
                return None
            scale = width / page.width()
            shot = doc.render(0, QSize(int(page.width() * scale), int(page.height() * scale)))
        finally:
            doc.close()
        if shot.isNull():
            return None
        paper = QImage(shot.size(), QImage.Format.Format_RGB32)
        paper.fill(Qt.GlobalColor.white)
        painter = QPainter(paper)
        painter.drawImage(0, 0, shot)
        painter.end()
        return paper

    def _video(self, path: str, width: int):
        """One frame a few seconds in (the very start is so often black), by way of ffmpeg."""
        tool = shutil.which("ffmpeg")
        if not tool:
            return None
        for at in ("3", "0"):
            try:
                done = subprocess.run([tool, "-v", "error", "-nostdin", "-ss", at, "-i", path, "-frames:v", "1", "-vf", f"scale={width}:-2",
                                       "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True, timeout=20)
            except (OSError, subprocess.SubprocessError):
                return None
            if done.returncode == 0 and done.stdout:
                frame = QImage.fromData(done.stdout, "PNG")
                if not frame.isNull():
                    return frame
        return None


class EditView(QQuickImageProvider):
    """image://photoedit/view/<version>/<crop 0 or 1> and image://photoedit/filter/<name>/<version>: the picture being
    edited, as it looks with the edit so far (worked out on a smaller copy)."""

    def __init__(self, photos):
        super().__init__(QQuickImageProvider.ImageType.Image)
        self.photos = photos

    def requestImage(self, ident, size, requested):
        session = self.photos._session
        if session is None:
            return QImage(1, 1, QImage.Format.Format_ARGB32)
        parts = ident.split("/")
        try:
            pic = session.filter_thumb(parts[1]) if parts[0] == "filter" else session.plain() if parts[-1] == "orig" else session.preview(crop=parts[-1] != "0")
        except Exception:                                          # noqa: BLE001  (a picture mid-change: show nothing rather than fall over)
            return QImage(1, 1, QImage.Format.Format_ARGB32)
        pic = pic.convert("RGBA")
        data = pic.tobytes("raw", "RGBA")
        image = QImage(data, pic.width, pic.height, pic.width * 4, QImage.Format.Format_RGBA8888).copy()
        if size is not None:
            size.setWidth(image.width())
            size.setHeight(image.height())
        return image


class RoundThumb(QQuickImageProvider):
    """image://roundthumb/<path>: a picture for the Photos wall, cropped to 4:3 and cut to rounded corners here.
    Doing it in the picture, not with a shader, means it looks the same whichever way the desktop draws."""
    W, H, R = 420, 315, 19

    def __init__(self):
        super().__init__(QQuickImageProvider.ImageType.Image)

    def requestImage(self, ident, size, requested):
        from urllib.parse import unquote
        name = ident.rsplit("?", 1)[0]                   # "?<stamp>" only makes the address new after a rotate
        path = name if os.path.exists(name) else unquote(name)
        reader = QImageReader(path)
        reader.setAutoTransform(True)
        full = reader.size()
        if full.isValid():                               # decode small: these are thumbnails
            reader.setScaledSize(full.scaled(QSize(self.W * 2, self.H * 2), Qt.AspectRatioMode.KeepAspectRatioByExpanding))
        picture = reader.read()
        out = QImage(self.W, self.H, QImage.Format.Format_ARGB32_Premultiplied)
        out.fill(Qt.GlobalColor.transparent)
        if picture.isNull():
            return out
        picture = picture.scaled(self.W, self.H, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
        painter = QPainter(out)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        shape = QPainterPath()
        shape.addRoundedRect(0, 0, self.W, self.H, self.R, self.R)
        painter.setClipPath(shape)
        painter.drawImage((self.W - picture.width()) // 2, (self.H - picture.height()) // 2, picture)
        painter.end()
        return out
