"""Screenshot (apps/qml/Screenshot.qml): pictures of the screen, a window or a part of it. Authenticator reads a code off
the screen through this too.

It never imports huginn_app.
"""
import datetime as dt
import math
import os
import secrets
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QSize, QStandardPaths, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QGuiApplication, QImage, QImageReader

import huginn_dragout
from huginn_app_core import said_place
from huginn_portal_name import said_who

HERE = Path(__file__).resolve().parent


class Capture(QObject):
    """Screenshot: take a picture of the screen, mark it up, save or copy it.
    On Wayland the picture is taken by the desktop portal (the only permitted way); elsewhere Qt grabs the screen."""
    PORTAL = ("org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop", "org.freedesktop.portal.Screenshot")
    GAVE, CANCELLED = 0, 1                                        # the portal's answers; anything else is a failure
    changed = Signal()
    failed = Signal(str)

    def __init__(self, sample: str = ""):
        super().__init__()
        self._image, self._saved, self._busy = sample, "", False
        self._framing, self._frame_next, self._cuts = False, False, 0
        self._tmp = Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp") / f"huginn-capture-{os.getpid()}.png"
        self._rec, self._rec_state, self._rec_path, self._rec_since = None, "", "", 0.0      # "", "asking", "on", "ending"
        self._rec_line.connect(self._rec_said)
        self._live = None
        self._drag_shelf = huginn_dragout.Shelf(self)

    def set_live(self, live) -> None:
        """While recording, the dock's live island shows it (a red bubble, as for any screen sharing) with Stop."""
        self._live = live
        live.action.connect(lambda key, what: self.stopRecording() if key == "recording" and what == "stop" else None)

    # ---------------------------------------------------------------- recording the screen as video
    _rec_line = Signal(str)
    recorded = Signal(str)                                         # a recording was finished: where it is
    recording = Property(str, lambda self: self._rec_state, notify=changed)
    recordedFor = Property(int, lambda self: int(time.time() - self._rec_since) if self._rec_state == "on" else 0, notify=changed)

    @Slot(bool)
    def record(self, sound: bool = True) -> None:
        """Start a video of the screen. The desktop asks which screen or window; nothing is recorded before you pick."""
        if self._rec_state:
            return
        import shutil as sh
        folder = Path(QStandardPaths.writableLocation(QStandardPaths.MoviesLocation) or Path.home() / "Videos") / "Screen Recordings"
        kind = ".mp4" if sh.which("gst-inspect-1.0") and subprocess.run(["gst-inspect-1.0", "x264enc"], capture_output=True).returncode == 0 else ".webm"
        stem, n = dt.datetime.now().strftime("Screen Recording %Y-%m-%d %H.%M.%S"), 1
        while (folder / (stem + ("" if n == 1 else f" {n}") + kind)).exists():      # never the name of a recording that's already there
            n += 1
        self._rec_path = str(folder / (stem + ("" if n == 1 else f" {n}") + kind))
        tool = os.environ.get("HUGINN_SCREENCAST") or str(HERE / "huginn_screencast.py")
        try:
            folder.mkdir(parents=True, exist_ok=True)
            self._rec = subprocess.Popen([sys.executable, tool, self._rec_path] + ([] if sound else ["--no-sound"]), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        except OSError as err:
            self.failed.emit(f"Couldn't start recording: {err.strerror or err}")
            return
        self._rec_state = "asking"
        self.changed.emit()
        proc = self._rec

        def listen():
            for line in proc.stdout:
                self._rec_line.emit(line.strip())
            proc.wait()
            self._rec_line.emit(f"EXIT {proc.returncode}")
        threading.Thread(target=listen, daemon=True).start()

    def _rec_said(self, line: str) -> None:
        if line == "STARTED":
            self._rec_state, self._rec_since = "on", time.time()
            if self._live is not None:
                self._live.report("recording", {"kind": "screen", "title": "Screenshot is recording the screen", "sub": "Since " + time.strftime("%H:%M"),
                                                "glyph": "display", "actions": [{"id": "stop", "label": "Stop and save", "glyph": "stop", "tone": "danger"}]})
        elif line.startswith("ERROR:"):
            self._rec_problem = line[6:].strip()
        elif line.startswith("NOTE:"):
            self.failed.emit(line[5:].strip())
        elif line.startswith("EXIT"):
            if self._live is not None:
                self._live.end("recording")
            was, problem = self._rec_state, getattr(self, "_rec_problem", "")
            self._rec, self._rec_state, self._rec_problem = None, "", ""
            path = Path(self._rec_path)
            if was in ("on", "ending") and path.exists() and path.stat().st_size > 1000:
                self.recorded.emit(str(path))
            else:
                path.unlink(missing_ok=True) if path.exists() else None
                self.failed.emit(problem or "The recording didn't start.")
        self.changed.emit()

    @Slot()
    def stopRecording(self) -> None:
        if self._rec is not None and self._rec_state in ("on", "asking"):
            self._rec_state = "ending"
            try:
                self._rec.send_signal(signal.SIGINT)
            except OSError:
                pass
            self.changed.emit()

    image = Property(str, lambda self: QUrl.fromLocalFile(self._image).toString() if self._image else "", notify=changed)
    saved = Property(str, lambda self: self._saved, notify=changed)
    busy = Property(bool, lambda self: self._busy, notify=changed)
    framing = Property(bool, lambda self: self._framing, notify=changed)   # the screen is frozen, waiting for you to drag a frame

    @Property("QVariantList", notify=changed)
    def pixels(self):
        """The captured picture's size, so the frame can say how big the cut will be."""
        size = QImageReader(self._image).size() if self._image else QSize()
        return [size.width(), size.height()] if size.isValid() else [0, 0]

    @Slot(int)
    def frame(self, delay: int) -> None:
        """Freeze the whole screen, then let the person drag a frame over it (see crop)."""
        self._frame_next = True
        self.take(False, delay)

    @Slot(float, float, float, float)
    def crop(self, x: float, y: float, w: float, h: float) -> None:
        """Keep only the framed part. The frame comes as fractions of the picture, so it works at any scale."""
        picture = QImage(self._image)
        if picture.isNull():
            self._framing = False
            self._done("", "The picture couldn't be opened to cut it.")
            return
        if not all(math.isfinite(v) for v in (x, y, w, h)):     # (a frame of nothing: keep the picture as it is)
            self._framing = False
            return
        left, top = round(max(0.0, min(1.0, x)) * picture.width()), round(max(0.0, min(1.0, y)) * picture.height())
        wide = max(1, min(picture.width() - left, round(w * picture.width())))
        tall = max(1, min(picture.height() - top, round(h * picture.height())))
        self._cuts += 1
        out = self._tmp.with_name(f"{self._tmp.stem}-{self._cuts}.png")     # a new name, so the old picture isn't shown from memory
        self._framing = False
        if picture.copy(left, top, wide, tall).save(str(out)):
            self._done(str(out))
        else:
            self._done("", "The cut picture couldn't be saved.")

    @Property(str, constant=True)
    def folder(self):
        pics = QStandardPaths.writableLocation(QStandardPaths.PicturesLocation) or str(Path.home() / "Pictures")
        return str(Path(pics) / "Screenshots")

    folderName = Property(str, lambda self: said_place(self.folder), constant=True)

    @Slot(result=str)
    def nextPath(self) -> str:
        folder = Path(self.folder)
        folder.mkdir(parents=True, exist_ok=True)
        base = dt.datetime.now().strftime("Screenshot %Y-%m-%d at %H.%M.%S")
        path, n = folder / f"{base}.png", 1
        while path.exists():                                  # (two in one second: the second wrote over the first)
            n += 1
            path = folder / f"{base} ({n}).png"
        return str(path)

    @Slot(bool, int)
    def take(self, choose: bool, delay: int) -> None:
        """choose=False: the whole screen. choose=True: the desktop asks which window or area."""
        self._busy = True
        self.changed.emit()
        QTimer.singleShot(max(0, min(60, delay)) * 1000 + 250, lambda: self._grab(choose))

    def _grab(self, choose: bool) -> None:
        if not (os.environ.get("WAYLAND_DISPLAY") and self._portal(choose)):
            self._without_portal("no session bus")

    def _without_portal(self, why: str) -> None:
        if os.environ.get("WAYLAND_DISPLAY") and self._direct(why):
            return
        screen = QGuiApplication.primaryScreen()
        shot = screen.grabWindow(0) if screen else None
        if shot is None or shot.isNull() or not shot.save(str(self._tmp)):
            self._done("", "The screen couldn't be captured on this system.")
        else:
            self._done(str(self._tmp))

    def _portal(self, choose: bool) -> bool:
        """Ask the desktop portal. The answer comes later, to _portal_said. False when there's no bus to ask on.
        Through GLib, as Picker does: Qt gives the answer's details in a form Python can't read."""
        try:
            from gi.repository import Gio, GLib
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except Exception as err:                                  # noqa: BLE001 (no GLib or no bus: nothing to ask)
            print("screenshot:", err, file=sys.stderr)
            return False
        token = "huginn" + secrets.token_hex(6)
        handle = f"/org/freedesktop/portal/desktop/request/{bus.get_unique_name().lstrip(':').replace('.', '_')}/{token}"
        waiting = []                                              # the subscription, until it's answered

        def stop_waiting() -> bool:
            if not waiting:
                return False
            bus.signal_unsubscribe(waiting.pop())
            return True

        def answered(_bus, _sender, _path, _interface, _signal, params) -> None:
            if stop_waiting():
                self._portal_said(*params.unpack())

        def asked(source, result) -> None:
            try:
                source.call_finish(result)
            except GLib.Error as err:
                if stop_waiting():
                    self._without_portal(err.message)
        waiting.append(bus.signal_subscribe(self.PORTAL[0], "org.freedesktop.portal.Request", "Response", handle, None,
                                            Gio.DBusSignalFlags.NONE, answered))
        options = {"handle_token": GLib.Variant("s", token), "interactive": GLib.Variant("b", choose), "modal": GLib.Variant("b", False)}
        said_who(bus, lambda: bus.call(*self.PORTAL, "Screenshot", GLib.Variant("(sa{sv})", ("", options)), None, Gio.DBusCallFlags.NONE, -1, None, asked))
        return True

    def _direct(self, why: str = "") -> bool:
        """Without the portal (or when it gave nothing): KWin through Huginn's helper. False if that isn't here."""
        import huginn_capture
        if not huginn_capture.helper() or os.environ.get("HUGINN_COMPOSITOR"):
            return False
        problem = huginn_capture.kwin_grab(str(self._tmp))
        if problem:
            huginn_capture.note(f"Screenshot app: portal: {why or 'no answer'}; helper: {problem}")
            self._done("", f"No screenshot was taken: {problem}. (Details in ~/.cache/huginn/screenshot.log)")
        else:
            self._done(str(self._tmp))
        return True

    def _portal_said(self, code: int, results: dict) -> None:
        uri = results.get("uri") if code == self.GAVE else None
        path = QUrl(uri).toLocalFile() if isinstance(uri, str) else ""
        if path:
            self._done(path)
        elif code == self.CANCELLED:
            self._done("")                                        # you cancelled: nothing to say
        elif not self._direct(f"answered {code}"):
            self._done("", "No screenshot was taken.")

    def _done(self, path: str, problem: str = "") -> None:
        self._busy = False
        if path:
            self._image, self._saved = path, ""
            self._framing, self._frame_next = self._frame_next, False
        else:
            self._framing = self._frame_next = False
            if problem:
                self.failed.emit(problem)
        self.changed.emit()

    @Slot(str)
    def wasSaved(self, path: str) -> None:
        self._saved = path
        self.changed.emit()

    # ---------------------------------------------------------------- dragged to another app
    dragShelf = Property(QObject, lambda self: self._drag_shelf, constant=True)

    @Slot(int, str, QImage)
    def dragOut(self, ticket: int, drawn: str, picture: QImage) -> None:
        """Hand over the picture with what's drawn on it. `drawn` says what that is, so it's written once for each change."""
        def write(path: str) -> None:
            if not picture.save(path):
                raise OSError("the picture couldn't be written.")
        self._drag_shelf.put(ticket, self._image + drawn, Path(self.nextPath()).name, write)

    @Slot(int)
    def dragSaved(self, ticket: int) -> None:
        """Hand over the file it was saved as: nothing was drawn on it since."""
        self._drag_shelf.lend(ticket, self._saved)

    @Slot(str)
    def copy(self, path: str) -> None:
        from PySide6.QtGui import QImage
        image = QImage(path)
        if image.isNull():
            self.failed.emit("The picture couldn't be copied.")
        else:
            QGuiApplication.clipboard().setImage(image)

    @Slot()
    def discard(self) -> None:
        self._image, self._saved, self._framing = "", "", False
        self.changed.emit()

    @Slot(str)
    def reveal(self, path: str) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))
