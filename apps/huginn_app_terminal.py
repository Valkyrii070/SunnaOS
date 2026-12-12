"""Terminal (apps/qml/Terminal.qml): its tabs, and Shell, one program in a terminal of its own with its screen as rows.
Forge runs its terminal with Shell too.

It never imports huginn_app.
"""
import os
import signal
import time
from pathlib import Path

from PySide6.QtCore import Property, QAbstractListModel, QModelIndex, QObject, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QGuiApplication

# Ctrl with punctuation, as terminals send them (Ctrl+A–Z are worked out)
CTRL_PUNCT = {Qt.Key_BracketRight.value: 0x1D, Qt.Key_Backslash.value: 0x1C, Qt.Key_Underscore.value: 0x1F, Qt.Key_At.value: 0x00,
              Qt.Key_AsciiCircum.value: 0x1E, Qt.Key_BracketLeft.value: 0x1B}


class ShellRows(QAbstractListModel):
    """A terminal's lines for QML's list, changed a row at a time: lines added, gone off the top, or redrawn. (A whole
    new list of thousands of lines, many times a second while a build printed, was what kept the terminal slow.)"""
    LINE = Qt.ItemDataRole.UserRole + 1

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = []

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self._rows):
            return None
        return self._rows[index.row()] if role in (self.LINE, Qt.ItemDataRole.DisplayRole) else None

    def roleNames(self) -> dict:
        return {self.LINE: b"line"}

    def update(self, rows: list, dropped: int = -1, added_at: int = -1, added: int = 0) -> None:
        """The lines are now `rows`. `dropped` lines went off the top and `added` came in at `added_at` (both in terms
        of the old rows, -1 when not known): those are removed and inserted, and what else differs is redrawn."""
        old = self._rows
        if dropped < 0 or added_at < 0 or len(old) - dropped + added != len(rows):
            if len(old) == len(rows):                        # (same length: only the rows that differ)
                self._rows = list(rows)
                self._changed(old, 0)
                return
            self.beginResetModel()
            self._rows = list(rows)
            self.endResetModel()
            return
        if dropped:
            self.beginRemoveRows(QModelIndex(), 0, dropped - 1)
            self._rows = old[dropped:]
            self.endRemoveRows()
        if added:
            at = added_at - dropped
            self.beginInsertRows(QModelIndex(), at, at + added - 1)
            self._rows = self._rows[:at] + rows[at:at + added] + self._rows[at:]
            self.endInsertRows()
        before = self._rows
        self._rows = list(rows)
        self._changed(before, 0)

    def _changed(self, before: list, start: int) -> None:
        rows, first = self._rows, None
        for i in range(start, len(rows)):
            if i >= len(before) or before[i] is not rows[i] and before[i] != rows[i]:
                if first is None:
                    first = i
            elif first is not None:
                self.dataChanged.emit(self.index(first), self.index(i - 1), [self.LINE])
                first = None
        if first is not None:
            self.dataChanged.emit(self.index(first), self.index(len(rows) - 1), [self.LINE])


class Shell(QObject):
    """One terminal tab: runs your shell on a pseudo-terminal and draws what it prints.
    The screen logic is the `pyte` library (a VT100/xterm emulator); this class connects it to the shell and to QML.
    Lines are drawn (as rich text) once: a line gone into the history is kept as it was drawn, and of the screen only
    the lines pyte says changed (and the cursor's) are drawn again; `rows` tells QML's list only what changed."""
    changed = Signal()
    closed = Signal()

    ANSI = {"black": "#1E2227", "red": "#FF5F57", "green": "#43D9B8", "brown": "#FFB340", "blue": "#7CC4FF", "magenta": "#A995FF",
            "cyan": "#3DD6B5", "white": "#DCE1E6", "brightblack": "#5C646D", "brightred": "#FF8C82", "brightgreen": "#7CEBD2",
            "brightbrown": "#FFD080", "brightblue": "#A9D8FF", "brightmagenta": "#C9BCFF", "brightcyan": "#8BEBD8", "brightwhite": "#FFFFFF"}
    LIGHT = {"black": "#101317", "red": "#D93A3F", "green": "#0A8071", "brown": "#C46A00", "blue": "#2361AE", "magenta": "#563AD1",
             "cyan": "#0A8071", "white": "#464D57", "brightblack": "#6E767F", "brightwhite": "#101317"}

    def __init__(self, settings, start: Path = None, run: list = None):
        super().__init__()
        self._settings, self._fd, self._pid, self._title = settings, -1, 0, "Terminal"
        run = list(run or [])
        self._run = run[1:] if run[:1] == ["--"] else run      # only a leading separator (every "--" went: grep -- -r changed)
        self._cols, self._rows, self._lines, self._ok = 100, 30, [], True
        try:
            import pyte
            self._pyte = pyte
        except ImportError:
            self._ok = False
            return
        self._screen = pyte.HistoryScreen(self._cols, self._rows, history=3000, ratio=0.5)
        self._stream = pyte.ByteStream(self._screen)
        self._model = ShellRows(self)
        self._hist_src, self._hist_lines, self._live_lines, self._cursor_was, self._busy_until = [], [], [], None, 0.0
        self._paint = QTimer(self)
        self._paint.setSingleShot(True)
        self._paint.setInterval(16)
        self._paint.timeout.connect(self._render)
        settings.changed.connect(lambda: self._render(full=True))
        # What's to be typed for the person once the shell is listening (Code's Run). Written the moment the shell
        # is started, it's thrown away: the shell clears what was typed before its first prompt.
        self._ready, self._waiting = False, []
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.setInterval(180)                     # the prompt has been drawn and nothing more is coming
        self._settle.timeout.connect(self._now_ready)
        QTimer.singleShot(4000, self._now_ready)          # (a shell that prints nothing at all still gets it)
        self._spawn(start)

    def _now_ready(self) -> None:
        if self._ready:
            return
        self._ready = True
        for data in self._waiting:
            self._send(data)
        self._waiting = []

    def type_when_ready(self, data: bytes) -> None:
        """Type this into the shell: now if it's listening, else as soon as its first prompt is up."""
        if getattr(self, "_ready", True):
            self._send(data)
        else:
            self._waiting.append(data)

    def _spawn(self, start) -> None:
        import pty
        shell = os.environ.get("SHELL") or "/bin/bash"
        self._pid, self._fd = pty.fork()
        if self._pid == 0:                                # the child becomes the shell
            try:
                os.chdir(str(start) if start and start.is_dir() else str(Path.home()))
            except OSError:
                pass
            os.environ.update({"TERM": "xterm-256color", "COLORTERM": "truecolor", "TERM_PROGRAM": "huginn-terminal"})
            argv = [shell]
            if self._run:                                 # a command to run (x-terminal-emulator -e …): one string goes to the shell
                argv = ["/bin/sh", "-c", self._run[0]] if len(self._run) == 1 and " " in self._run[0] else self._run
            try:
                os.execvp(argv[0], argv)
            finally:
                os._exit(1)
        from PySide6.QtCore import QSocketNotifier
        self._notifier = QSocketNotifier(self._fd, QSocketNotifier.Read, self)
        self._notifier.activated.connect(self._read)
        self._resize()

    def _resize(self) -> None:
        import fcntl
        import struct
        import termios
        if self._fd >= 0:
            fcntl.ioctl(self._fd, termios.TIOCSWINSZ, struct.pack("HHHH", self._rows, self._cols, 0, 0))

    def _read(self) -> None:
        import select
        chunks, began = [], time.monotonic()
        while True:                                        # all there is now (up to a few milliseconds' worth), fed at once
            try:
                data = os.read(self._fd, 65536)
            except OSError:
                data = b""
            if not data:
                if not chunks:                                # the shell exited
                    self._notifier.setEnabled(False)
                    self.closed.emit()
                    return
                break
            chunks.append(data)
            if len(chunks) >= 64 or time.monotonic() - began > 0.008 or not select.select([self._fd], [], [], 0)[0]:
                break
        self._stream.feed(b"".join(chunks))
        if not self._ready:
            self._settle.start()
        if self._screen.title:
            self._title = plain_title(self._screen.title)
        now = time.monotonic()
        if len(chunks) > 1 or sum(map(len, chunks)) > 4096:   # pouring out: drawn less often, so reading keeps up
            self._busy_until = now + 0.25
        if not self._paint.isActive():
            self._paint.start(50 if now < self._busy_until else 16)

    def _colour(self, name: str, fallback: str) -> str:
        if name == "default":
            return fallback
        if len(name) == 6 and all(c in "0123456789abcdefABCDEF" for c in name):
            return "#" + name
        table = self.ANSI if self._settings.dark else {**self.ANSI, **self.LIGHT}
        return table.get(name, fallback)

    def _line(self, row: dict, cursor: int = -1) -> str:
        """One screen row as rich text: runs of equal style become one <span>."""
        import html
        fg0, out, run, style = ("#ECEFF3" if self._settings.dark else "#101317"), [], [], None

        def flush():
            if run:
                text = html.escape("".join(run)).replace(" ", "&nbsp;")
                out.append(f'<span style="{style}">{text}</span>' if style else text)
                run.clear()
        last = max(row.keys(), default=-1)
        for x in range(max(last, cursor) + 1):
            ch = row.get(x) if x in row else None
            data = ch.data if ch else " "
            fg = self._colour(ch.fg, fg0) if ch else fg0
            bg = self._colour(ch.bg, "") if ch else ""
            if ch and ch.reverse:
                fg, bg = (bg or ("#15181C" if self._settings.dark else "#FFFFFF")), fg
            if x == cursor:
                fg, bg = ("#15181C" if self._settings.dark else "#FFFFFF"), ("#43D9B8" if self._settings.dark else "#0A8071")
            css = (f"color:{fg};" if fg != fg0 else "") + (f"background-color:{bg};" if bg else "") + ("font-weight:bold;" if ch and ch.bold else "") \
                + ("font-style:italic;" if ch and ch.italics else "") + ("text-decoration:underline;" if ch and ch.underscore else "")
            if css != style:
                flush()
                style = css
            run.append(data or " ")
        flush()
        return "".join(out) or "&nbsp;"

    def _render(self, full: bool = False) -> None:
        scr = self._screen
        cursor = scr.cursor
        here = (cursor.x, cursor.y, cursor.hidden)
        # the history: pyte only drops lines from its top and adds them at its end, so what's kept is matched by the
        # line objects themselves and only the new ones are drawn
        src, old_src = list(scr.history.top), self._hist_src
        dropped, added_at, added = -1, -1, 0
        if not full and old_src:
            first = src[0] if src else None
            drop = next((k for k, r in enumerate(old_src) if r is first), len(old_src)) if first is not None else len(old_src)
            kept = len(old_src) - drop
            if kept <= len(src) and all(src[k] is old_src[drop + k] for k in (0, kept // 2, kept - 1) if 0 <= k < kept):
                self._hist_lines = self._hist_lines[drop:] + [self._line(r) for r in src[kept:]]
                dropped, added_at, added = drop, len(old_src), len(src) - kept
            else:
                full = True
        if full or not old_src:
            self._hist_lines = [self._line(r) for r in src]
            dropped = -1
        self._hist_src = src
        # the screen: the lines pyte marked, the cursor's old and new line, or all of it
        live = self._live_lines if not full and len(self._live_lines) == scr.lines else [None] * scr.lines
        redo = set(range(scr.lines)) if full or live is not self._live_lines else set(scr.dirty)
        if self._cursor_was != here:
            for c in (self._cursor_was, here):
                if c is not None:
                    redo.add(c[1])
        live = list(live)
        for y in redo:
            if 0 <= y < scr.lines:
                live[y] = self._line(scr.buffer[y], cursor.x if (y == cursor.y and not cursor.hidden) else -1)
        scr.dirty.clear()
        self._live_lines, self._cursor_was = live, here
        self._lines = self._hist_lines + live
        self._model.update(self._lines, dropped, added_at, added)
        self.changed.emit()

    @Property(str, constant=True)
    def font(self):
        """The theme's monospace font if installed, otherwise the system's fixed-width font (never a proportional one)."""
        from PySide6.QtGui import QFontDatabase
        wanted = "JetBrains Mono"
        return wanted if wanted in QFontDatabase.families() else QFontDatabase.systemFont(QFontDatabase.FixedFont).family()

    available = Property(bool, lambda self: self._ok, constant=True)
    lines = Property("QVariantList", lambda self: self._lines, notify=changed)
    rows = Property(QObject, lambda self: getattr(self, "_model", None), constant=True)
    title = Property(str, lambda self: self._title, notify=changed)
    size = Property(str, lambda self: f"{self._cols} × {self._rows}", notify=changed)

    @Slot(int, int)
    def fit(self, cols: int, rows: int) -> None:
        cols, rows = max(20, min(400, cols)), max(5, min(200, rows))
        if not self._ok or (cols, rows) == (self._cols, self._rows):
            return
        self._cols, self._rows = cols, rows
        self._screen.resize(rows, cols)
        self._resize()
        self._render(full=True)

    def _send(self, data: bytes) -> None:
        if self._fd >= 0 and data:
            try:
                os.write(self._fd, data)
            except OSError:
                pass

    @Slot(int, int, str)
    def key(self, key: int, modifiers: int, text: str) -> None:
        from PySide6.QtCore import Qt
        ctrl = bool(modifiers & Qt.ControlModifier.value)
        special = {Qt.Key_Return.value: b"\r", Qt.Key_Enter.value: b"\r", Qt.Key_Backspace.value: b"\x7f", Qt.Key_Tab.value: b"\t",
                   Qt.Key_Escape.value: b"\x1b", Qt.Key_Up.value: b"\x1b[A", Qt.Key_Down.value: b"\x1b[B", Qt.Key_Right.value: b"\x1b[C",
                   Qt.Key_Left.value: b"\x1b[D", Qt.Key_Home.value: b"\x1b[H", Qt.Key_End.value: b"\x1b[F", Qt.Key_Delete.value: b"\x1b[3~",
                   Qt.Key_PageUp.value: b"\x1b[5~", Qt.Key_PageDown.value: b"\x1b[6~", Qt.Key_Backtab.value: b"\x1b[Z"}
        if key in special:
            self._send(special[key])
        elif ctrl and Qt.Key_A.value <= key <= Qt.Key_Z.value:
            self._send(bytes([key - Qt.Key_A.value + 1]))
        elif ctrl and key in CTRL_PUNCT:                       # Ctrl+] (ssh, telnet), Ctrl+\ (quit), Ctrl+_ , Ctrl+@, Ctrl+^
            self._send(bytes([CTRL_PUNCT[key]]))
        elif text:
            self._send(text.encode("utf-8"))

    BRACKETED = 2004 << 5              # (pyte keeps private modes, DEC ?2004 among them, shifted like this)
    held = ""                          # several lines waiting for "Paste Them" (see paste)

    @Slot()
    def paste(self) -> None:
        """Paste. When the program asks to be told (bracketed paste: bash, zsh and most others do), it is, so nothing
        runs until you press Enter. Otherwise several lines wait for a yes: each would run as it arrived. (Every
        newline ran at once, a command copied from a web page included, whatever it hid.)"""
        text = QGuiApplication.clipboard().text().replace("\r\n", "\n").replace("\r", "\n")
        if not text:
            return
        if self.BRACKETED in self._screen.mode:
            body = text.replace("\x1b[201~", "").replace("\x1b[200~", "")
            self._send(b"\x1b[200~" + body.replace("\n", "\r").encode("utf-8") + b"\x1b[201~")
        elif "\n" in text.rstrip("\n"):
            self.held = text
            self.changed.emit()
        else:
            self._send(text.rstrip("\n").encode("utf-8"))      # one line: in, not run (no Enter of its own)

    def paste_held(self, go: bool) -> None:
        text, self.held = self.held, ""
        if go and text:
            self._send(text.replace("\n", "\r").encode("utf-8"))
        self.changed.emit()

    def _text_rows(self) -> list:
        """Every line as plain text: what has scrolled off the top, then the screen (as `lines` lists them)."""
        scr = self._screen
        return ["".join(row[x].data for x in range(scr.columns)) for row in list(scr.history.top) + [scr.buffer[y] for y in range(scr.lines)]]

    @Slot()
    def copyAll(self) -> None:
        QGuiApplication.clipboard().setText("\n".join(r.rstrip() for r in self._text_rows()).rstrip() + "\n")

    def text_in(self, r0: int, c0: int, r1: int, c1: int) -> str:
        """The text from one cell to another (rows as `lines` counts them; c1 is the last cell taken)."""
        rows = self._text_rows()
        if (r0, c0) > (r1, c1):
            r0, c0, r1, c1 = r1, c1, r0, c0
        r0, r1 = max(0, r0), min(len(rows) - 1, r1)
        if r0 > r1:
            return ""
        if r0 == r1:
            return rows[r0][max(0, c0):c1 + 1].rstrip()
        out = [rows[r0][max(0, c0):].rstrip()] + [r.rstrip() for r in rows[r0 + 1:r1]] + [rows[r1][:c1 + 1].rstrip()]
        return "\n".join(out)

    def word_at(self, r: int, c: int) -> list:
        """The first and last cell of the word (or path, or address) at a cell; [] when there's a space there."""
        rows = self._text_rows()
        if not (0 <= r < len(rows)) or not (0 <= c < len(rows[r])) or rows[r][c].isspace():
            return []
        line = rows[r]

        def part(ch):
            return ch.isalnum() or ch in "_-./~:@%+#=?&"
        if not part(line[c]):
            return [c, c]
        a = b = c
        while a > 0 and part(line[a - 1]):
            a -= 1
        while b + 1 < len(line) and part(line[b + 1]):
            b += 1
        return [a, b]

    def find_rows(self, text: str) -> list:
        """The lines that have these letters (any case), top to bottom."""
        q = (text or "").lower()
        return [i for i, r in enumerate(self._text_rows()) if q in r.lower()] if q else []

    def stop(self) -> None:
        """Closing a tab hangs up on everything started in it, as a real terminal's hang-up does: every process of the
        shell's session (jobs in the background included), not only the shell."""
        if self._pid > 0:
            hup_session(self._pid)


def hup_session(leader: int) -> None:
    """SIGHUP to the shell and every process in its session (the shell is the session's leader)."""
    try:
        os.kill(leader, signal.SIGHUP)
    except OSError:
        pass
    for entry in os.scandir("/proc"):
        if not entry.name.isdigit() or int(entry.name) == leader:
            continue
        try:
            if os.getsid(int(entry.name)) == leader:
                os.kill(int(entry.name), signal.SIGHUP)
        except OSError:
            pass


def plain_title(title: str) -> str:
    """A window title a program set, as plain text: no control or direction-changing characters (a title could be made
    to read as something else), at most 120 characters."""
    import unicodedata
    return "".join(c for c in str(title) if unicodedata.category(c) not in ("Cc", "Cf"))[:120]


class Terminal(QObject):
    """The Terminal app: one Shell per tab. QML talks to this; it passes everything on to the tab in front."""
    changed = Signal()
    closed = Signal()          # the last tab's shell ended: the window closes

    def __init__(self, settings, start: Path = None, run: list = None):
        super().__init__()
        self._settings, self._tabs, self._at, self._size = settings, [], 0, (100, 30)
        self._open(start, run)

    def _open(self, start, run: list = None) -> None:
        tab = Shell(self._settings, start, run)
        tab.fit(*self._size)
        tab.changed.connect(lambda t=tab: self.changed.emit() if t is self._now() else self._names())
        tab.closed.connect(lambda t=tab: self._ended(t))
        self._tabs.append(tab)
        self._at = len(self._tabs) - 1
        self._seen = self._labels()
        self.changed.emit()

    def _now(self) -> "Shell":
        return self._tabs[self._at]

    def _labels(self) -> list:
        return [t.title for t in self._tabs]

    def _names(self) -> None:
        """A tab behind the front one printed something: redraw only if its name changed."""
        if self._labels() != self._seen:
            self._seen = self._labels()
            self.changed.emit()

    def _ended(self, tab) -> None:
        if tab not in self._tabs:
            return
        if len(self._tabs) == 1:              # the last one: Terminal closes (the tab stays for the window to read until it has)
            tab.stop()
            self.closed.emit()
            return
        i = self._tabs.index(tab)
        self._tabs.remove(tab)
        tab.stop()
        tab.deleteLater()
        self._at = min(self._at if i > self._at else max(0, self._at - 1) if i < self._at else i, len(self._tabs) - 1)
        self._seen = self._labels()
        self.changed.emit()

    def _folder(self):
        """Where the front tab's shell is, so a new tab opens beside it."""
        try:
            return Path(os.readlink(f"/proc/{self._now()._pid}/cwd"))
        except OSError:
            return None

    font = Property(str, lambda self: self._now().font, constant=True)
    available = Property(bool, lambda self: self._now()._ok, constant=True)
    lines = Property("QVariantList", lambda self: self._now()._lines, notify=changed)
    rows = Property(QObject, lambda self: getattr(self._now(), "_model", None), notify=changed)
    title = Property(str, lambda self: self._now().title, notify=changed)
    size = Property(str, lambda self: self._now().size, notify=changed)
    current = Property(int, lambda self: self._at, notify=changed)

    @Property("QVariantList", notify=changed)
    def tabs(self):
        out = []
        for t in self._tabs:
            name = t.title.rsplit(":", 1)[-1].strip() or t.title       # "you@pc: ~/Projects" -> "~/Projects"
            out.append(name if len(name) <= 22 else "…" + name[-21:])
        return out

    @Slot()
    def newTab(self) -> None:
        if self._now()._ok and len(self._tabs) < 12:
            self._open(self._folder())

    @Slot(int)
    def select(self, index: int) -> None:
        if 0 <= index < len(self._tabs) and index != self._at:
            self._at = index
            self._now()._render()
            self.changed.emit()

    @Slot(int)
    def step(self, by: int) -> None:
        self.select((self._at + by) % len(self._tabs))

    @Slot(int)
    def closeTab(self, index: int) -> None:
        if 0 <= index < len(self._tabs):
            self._ended(self._tabs[index])

    @Slot(int, int)
    def fit(self, cols: int, rows: int) -> None:
        self._size = (cols, rows)
        for t in self._tabs:
            t.fit(cols, rows)
        self.changed.emit()

    @Slot(int, int, str)
    def key(self, key: int, modifiers: int, text: str) -> None:
        self._now().key(key, modifiers, text)

    @Slot()
    def paste(self) -> None:
        self._now().paste()

    heldLines = Property(int, lambda self: (self._now().held.rstrip("\n").count("\n") + 1) if self._now() and self._now().held else 0, notify=changed)

    @Slot(bool)
    def pasteHeld(self, go: bool) -> None:
        self._now().paste_held(go)

    @Slot()
    def copyAll(self) -> None:
        self._now().copyAll()

    @Slot(int, int, int, int)
    def copyRange(self, r0: int, c0: int, r1: int, c1: int) -> None:
        """Copy what's selected (dragged over with the mouse)."""
        text = self._now().text_in(r0, c0, r1, c1)
        if text:
            QGuiApplication.clipboard().setText(text)

    @Slot(int, int, result="QVariantList")
    def wordAt(self, r: int, c: int) -> list:
        return self._now().word_at(r, c)

    @Slot(str, result="QVariantList")
    def find(self, text: str) -> list:
        return self._now().find_rows(text)

    def stop(self) -> None:
        for t in self._tabs:
            t.stop()
