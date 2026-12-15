"""A Linux event loop for exercising Forge services without a window."""
import heapq
import itertools
import selectors
import socket
import threading
import time
from collections.abc import Callable
from pathlib import Path

from .loop import Callback

PATH_POLL_MS = 50
MS_PER_SECOND = 1000


class _Handle:
    def __init__(self, fn: Callback, cleanup: Callback | None = None):
        self.fn = fn
        self.cleanup = cleanup

    def cancel(self) -> None:
        self.fn = None
        if self.cleanup is not None:
            self.cleanup()
            self.cleanup = None


class HeadlessLoop:
    """Drive with run_until on the creating thread. Close after workers finish posting."""

    def __init__(self):
        self._owner = threading.get_ident()
        self._selector = selectors.DefaultSelector()
        self._reader, self._writer = socket.socketpair()
        self._reader.setblocking(False)
        self._writer.setblocking(False)
        self._lock = threading.Lock()
        self._posted = []
        self._timers = []
        self._order = itertools.count()
        self.watch_fd(self._reader.fileno(), self._deliver)

    def close(self) -> None:
        self._selector.close()
        self._reader.close()
        self._writer.close()
        self._timers.clear()
        self._posted.clear()

    def post(self, fn: Callback) -> None:
        # One wakeup per batch keeps workers from filling the socket while the loop is busy.
        with self._lock:
            if not self._posted:
                self._writer.send(b"x")
            self._posted.append(fn)

    def _deliver(self) -> None:
        with self._lock:
            self._reader.recv(1)
            batch, self._posted = self._posted, []
        for fn in batch:
            fn()

    def watch_fd(self, fd: int, fn: Callback, *, writable: bool = False) -> _Handle:
        """One watcher per descriptor. The caller owns the fd and cancels before closing it."""
        handle = _Handle(fn, lambda: self._selector.unregister(fd))
        mode = selectors.EVENT_WRITE if writable else selectors.EVENT_READ
        self._selector.register(fd, mode, handle)
        return handle

    def watch_path(self, path: str | Path, fn: Callback) -> _Handle:
        path = Path(path)

        def stamp():
            try:
                info = path.stat()
            except OSError:
                return None
            # Atomic saves can replace a file without changing its timestamp.
            return info.st_ino, info.st_mtime_ns

        previous = stamp()

        def poll():
            nonlocal previous
            current = stamp()
            if current != previous:
                previous = current
                fn()

        return self.every(PATH_POLL_MS, poll)

    def _schedule(self, ms: int, handle: _Handle, repeat: bool) -> None:
        deadline = time.monotonic() + ms / MS_PER_SECOND
        # Sequence numbers preserve registration order when deadlines are equal.
        heapq.heappush(self._timers, (deadline, next(self._order), handle, ms if repeat else None))

    def later(self, ms: int, fn: Callback) -> _Handle:
        if ms < 0:
            raise ValueError("A delay cannot be negative.")
        handle = _Handle(fn)
        self._schedule(ms, handle, False)
        return handle

    def every(self, ms: int, fn: Callback) -> _Handle:
        if ms <= 0:
            raise ValueError("A repeating interval must be positive.")
        handle = _Handle(fn)
        self._schedule(ms, handle, True)
        return handle

    def run_until(self, cond: Callable[[], bool], timeout: float) -> bool:
        """Return whether cond became true within timeout seconds."""
        if threading.get_ident() != self._owner:
            raise RuntimeError("Drive the loop from its creating thread.")
        end = time.monotonic() + timeout
        while not cond():
            now = time.monotonic()
            if now >= end:
                return False
            while self._timers and self._timers[0][2].fn is None:
                heapq.heappop(self._timers)
            wake = min(end, self._timers[0][0]) if self._timers else end
            for key, _ in self._selector.select(max(0, wake - now)):
                handle = key.data
                if handle.fn is not None:
                    handle.fn()
            # One timer per turn so a chain of immediate callbacks cannot starve readers.
            if self._timers and self._timers[0][0] <= time.monotonic():
                _, _, handle, interval = heapq.heappop(self._timers)
                if handle.fn is not None:
                    handle.fn()
                    if interval is not None and handle.fn is not None:
                        self._schedule(interval, handle, True)
        return True
