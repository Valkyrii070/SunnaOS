"""Core callbacks run on the loop thread. Workers hand results back with Loop.post."""
from collections.abc import Callable
from pathlib import Path
from threading import get_ident
from typing import Protocol

Callback = Callable[[], None]


class Event:
    """An ordered subscription list. Create and use it on the frontend thread."""

    def __init__(self):
        self._owner = get_ident()
        self._listeners = {}

    def _check_thread(self):
        if get_ident() != self._owner:
            raise RuntimeError("Use Loop.post to deliver events from another thread.")

    def connect(self, fn: Callable) -> object:
        self._check_thread()
        handle = object()
        self._listeners[handle] = fn
        return handle

    def disconnect(self, handle: object) -> None:
        self._check_thread()
        self._listeners.pop(handle, None)

    def emit(self, *args) -> None:
        self._check_thread()
        # A listener may unsubscribe another listener. New ones wait for the next emission.
        for handle in tuple(self._listeners):
            fn = self._listeners.get(handle)
            if fn is not None:
                fn(*args)


class Handle(Protocol):
    def cancel(self) -> None:
        """Stop future callbacks. Repeated cancellation is harmless."""
        ...


class Loop(Protocol):
    """Only post is thread-safe. Timer delays are in milliseconds."""

    def post(self, fn: Callback) -> None: ...
    def later(self, ms: int, fn: Callback) -> Handle: ...
    def every(self, ms: int, fn: Callback) -> Handle: ...
    def watch_fd(self, fd: int, fn: Callback, *, writable: bool = False) -> Handle: ...
    def watch_path(self, path: str | Path, fn: Callback) -> Handle: ...
