"""Qt socket for the Godot debugger protocol."""
from __future__ import annotations

import time
from collections import deque

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtNetwork import QHostAddress, QTcpServer

from forge_core.godot_link import (
    Hitches, LinkError, MAIN_THREAD, Packed, Unframer, frame, read_error, read_profile_frame, read_tree,
)


class GameLink(QObject):
    """A listening socket on 127.0.0.1 that the game Forge runs connects to (--remote-debug tcp://127.0.0.1:PORT).
    One game at a time: a newer one takes over the line."""
    changed = Signal()                                  # connected or not, its name, watching
    framesChanged = Signal()                            # a few times a second while frames come in (not each frame)
    hitchFound = Signal("QVariantMap")
    errorRaised = Signal("QVariantMap")
    printed = Signal(str)
    treeArrived = Signal("QVariantList")

    def __init__(self, parent=None, budget_ms: float = 1000 / 60):
        super().__init__(parent)
        self._server = QTcpServer(self)
        self._server.newConnection.connect(self._came)
        self._sock, self._unframe, self._signatures = None, Unframer(), {}
        self._thread, self._name, self._pid, self._watch = MAIN_THREAD, "", 0, True
        self.hitches = Hitches(budget_ms)
        self.errors = deque(maxlen=200)
        self._tell = QTimer(self, interval=200, singleShot=True)
        self._tell.timeout.connect(self.framesChanged.emit)
        self._tree_wanted = []
        self._arrived = deque(maxlen=2000)                  # when each frame came: the real frame rate (a frame's own time
                                                            # is the work in it, not the wait for the next one)

    def fps(self) -> int:
        now = time.monotonic()
        return sum(1 for t in self._arrived if now - t <= 1.0) if self._sock is not None else 0

    # ---- the line
    def listen(self) -> int:
        if not self._server.isListening() and not self._server.listen(QHostAddress(QHostAddress.SpecialAddress.LocalHost), 0):
            return 0
        return self._server.serverPort()

    @property
    def port(self) -> int:
        return self._server.serverPort() if self._server.isListening() else 0

    def argument(self) -> str:
        """What a Godot run is given to reach Forge."""
        return f"--remote-debug tcp://127.0.0.1:{self.port}" if self.port else ""

    def close(self) -> None:
        self._drop()
        self._server.close()

    @property
    def connected(self) -> bool:
        return self._sock is not None

    @property
    def name(self) -> str:
        return self._name

    @property
    def pid(self) -> int:
        return self._pid

    def _came(self) -> None:
        while self._server.hasPendingConnections():
            sock = self._server.nextPendingConnection()
            if sock.peerAddress().isLoopback() is False:        # (it listens on 127.0.0.1 only; this is belt and braces)
                sock.abort()
                continue
            self._drop()
            self._sock, self._unframe, self._signatures = sock, Unframer(), {}
            self._name, self._pid, self._thread = "", 0, MAIN_THREAD
            self.hitches.clear()
            self.errors.clear()
            self._arrived.clear()
            self._tree_wanted = []                             # (what the last game was asked never reaches this one)
            self.dropped = 0
            sock.readyRead.connect(lambda s=sock: self._read(s))
            sock.disconnected.connect(lambda s=sock: self._gone(s))
            sock.errorOccurred.connect(lambda _e, s=sock: self._gone(s) if s.state() != s.SocketState.ConnectedState else None)
            self.send("set_skip_breakpoints", [True])          # the game never stops for Forge: see the top of this file
            self.send("set_ignore_error_breaks", [True])
            if self._watch:
                self.send("profiler:servers", [True, [32, False]])
            self.changed.emit()

    def _drop(self) -> None:
        self._tree_wanted = []
        if self._sock is not None:
            s, self._sock = self._sock, None
            s.abort()
            s.deleteLater()

    def _gone(self, sock) -> None:
        if sock is self._sock:
            self._sock = None
            self._tree_wanted = []
            sock.deleteLater()
            self.changed.emit()
            self.framesChanged.emit()

    def send(self, message: str, data: list, thread: int = None) -> bool:
        """True only when the message went into a connection that's still open."""
        if self._sock is None:
            return False
        try:
            blob = frame(message, data, self._thread if thread is None else thread)
        except LinkError:
            return False
        if self._sock.write(blob) != len(blob):
            self._gone(self._sock)
            return False
        return True

    def _read(self, sock) -> None:
        if sock is not self._sock:
            return
        try:
            msgs = self._unframe.feed(bytes(sock.readAll()))
        except LinkError:                                     # something that isn't Godot, or a broken message: let it go
            self._drop()
            self.changed.emit()
            return
        for name, thread, data in msgs:
            try:
                self._handle(name, thread, data)
            except (LinkError, ValueError, TypeError, IndexError, KeyError, AttributeError):
                self.dropped = getattr(self, "dropped", 0) + 1   # (counted, for the panel: a message from a newer Godot, say)
                continue

    def _handle(self, name: str, thread, data: list) -> None:
        if name == "servers:profile_frame":
            self._arrived.append(time.monotonic())
            f = read_profile_frame(data, self._signatures)
            h = self.hitches.add(f)
            if h is not None:
                self.hitchFound.emit(h)
            if not self._tell.isActive():
                self._tell.start()
        elif name == "servers:function_signature":
            self._signatures[int(data[1])] = str(data[0])
        elif name == "error":
            e = read_error(data)
            self.errors.append(e)
            self.errorRaised.emit(e)
        elif name == "output":
            for text in (data[0] if data and isinstance(data[0], list) else []):
                self.printed.emit(str(text).rstrip("\n\0"))
        elif name == "set_pid":
            self._pid = int(data[0])
            if isinstance(thread, int) and thread:
                self._thread = thread
            self.changed.emit()
        elif name == "window:title":
            self._name = str(data[0]).removesuffix(" (DEBUG)")
            self.changed.emit()
        elif name == "debug_enter":                           # (a `breakpoint` in the code, despite all that): carry on
            self.send("continue", [], int(data[3]) if len(data) > 3 and isinstance(data[3], int) else None)
        elif name == "scene:scene_tree":
            tree, wanted, self._tree_wanted = read_tree(data), self._tree_wanted, []
            for fn in wanted:
                fn(tree)
            self.treeArrived.emit(tree)

    # ---- what Forge asks of it
    def watch(self, on: bool) -> None:
        """The script profiler on or off (it costs the game a little while it's on)."""
        self._watch = bool(on)
        self.send("profiler:servers", [self._watch, [32, False]] if self._watch else [False])
        self.changed.emit()

    @property
    def watching(self) -> bool:
        return self._watch

    def reload_scripts(self, paths: list) -> bool:
        return bool(paths) and self.send("reload_scripts", list(paths))

    def reload_files(self, paths: list) -> bool:
        return bool(paths) and self.send("scene:reload_cached_files", [Packed(paths)])

    def tree(self, then) -> bool:
        """The game's scene tree, to `then(tree)` when it comes."""
        if self._sock is None:
            return False
        self._tree_wanted.append(then)
        return self.send("scene:request_scene_tree", [])

    def set_property(self, object_id: int, prop: str, value) -> bool:
        return self.send("scene:set_object_property", [int(object_id), prop, value])
