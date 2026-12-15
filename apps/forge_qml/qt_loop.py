"""Drive Forge's core services on the Qt application thread."""
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QObject, QSocketNotifier, Qt, QTimer, Signal, Slot

from forge_core.loop import Callback


class _Handle:
    def __init__(self, source, fn):
        self.source = source
        # PySide keeps only a weak reference to bound methods. Unclaimed timers must still fire.
        source.handle = self
        self.fn = fn

    def fire(self, *_):
        if self.fn is not None:
            self.fn()

    def once(self):
        fn = self.fn
        self.cancel()
        if fn is not None:
            fn()

    def cancel(self):
        source = self.source
        if source is None:
            return
        self.source = self.fn = None
        # deleteLater alone could leave a notifier live as the fd is reused.
        if isinstance(source, QSocketNotifier):
            source.setEnabled(False)
        elif isinstance(source, QTimer):
            source.stop()
        source.handle = None
        source.deleteLater()


class QtLoop(QObject):
    _posted = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._posted.connect(self._deliver, Qt.QueuedConnection)

    @Slot(object)
    def _deliver(self, fn):
        fn()

    def post(self, fn: Callback):
        self._posted.emit(fn)

    def later(self, ms: int, fn: Callback):
        if ms < 0:
            raise ValueError("A delay cannot be negative.")
        timer = QTimer(self, singleShot=True)
        handle = _Handle(timer, fn)
        timer.timeout.connect(handle.once)
        timer.start(ms)
        return handle

    def every(self, ms: int, fn: Callback):
        if ms <= 0:
            raise ValueError("A repeating interval must be positive.")
        timer = QTimer(self)
        handle = _Handle(timer, fn)
        timer.timeout.connect(handle.fire)
        timer.start(ms)
        return handle

    def watch_fd(self, fd: int, fn: Callback, *, writable=False):
        mode = QSocketNotifier.Write if writable else QSocketNotifier.Read
        notifier = QSocketNotifier(fd, mode, self)
        handle = _Handle(notifier, fn)
        notifier.activated.connect(handle.fire)
        return handle

    def watch_path(self, path: str | Path, fn: Callback):
        path = Path(path).absolute()
        watcher = QFileSystemWatcher(self)
        handle = _Handle(watcher, fn)

        def arm():
            # Atomic replacement drops Qt's watch. Follow the nearest existing
            # parent while the path is absent, then switch back to the path.
            target = path
            while not watcher.addPath(str(target)):
                if target == target.parent:
                    raise OSError(f"Cannot watch {path}")
                target = target.parent
            return target

        watched = arm()

        def changed(_):
            nonlocal watched
            if handle.source is None:
                return
            previous = watched
            if str(watched) not in watcher.files() + watcher.directories():
                watched = arm()
            elif watched != path:
                watcher.removePath(str(watched))
                watched = arm()
            if previous == path or watched == path:
                handle.fire()

        watcher.fileChanged.connect(changed)
        watcher.directoryChanged.connect(changed)
        return handle
