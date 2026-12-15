"""Single-use Linux child processes. All callbacks, including exit, run on the owning loop."""
import os
import select
import signal
import subprocess
import threading
import time

from .loop import Event, Loop

CHUNK_BYTES = 64 * 1024
FALLBACK_POLL_MS = 25
INHERITED_PIPE_MS = 500
REAP_TIMEOUT_SECONDS = 0.1


class Process:
    """Emit started(), stdout_bytes(data), line(stream, text), then finished(returncode).

    Pass lines=False for framed protocols. Negative return codes name the signal.
    start raises OSError on launch failure. Both pipes are drained even without listeners.
    """

    def __init__(self, loop: Loop, *, lines=True):
        self.loop = loop
        self.started = Event()
        self.stdout_bytes = Event()
        self.stderr_bytes = Event()
        self.line = Event()
        self.finished = Event()
        self.returncode = None
        self._child = None
        self._readers = {}
        self._partial = {"stdout": bytearray(), "stderr": bytearray()} if lines else {}
        self._pending = bytearray()
        self._writer = None
        self._closing = False
        self._deadline = None
        self._drain = None
        self._exit_watch = None
        self._pidfd = None

    @property
    def pid(self):
        return self._child.pid if self._child else None

    def processId(self):
        """Keep the PID accessor used by the existing build and notebook callers."""
        return self.pid if self.returncode is None else 0

    def start(self, argv, *, cwd=None, env=None, merge_stderr=False):
        if self._child is not None:
            raise RuntimeError("Use a new Process for each command.")
        # A private session lets Stop reach a task's children without touching Forge's own group.
        # Build diagnostics and Git progress need the order in which the tool wrote them.
        stderr = subprocess.STDOUT if merge_stderr else subprocess.PIPE
        child = subprocess.Popen(argv, cwd=cwd, env=env, start_new_session=True, bufsize=0,
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr)
        self._child = child
        try:
            os.set_blocking(child.stdin.fileno(), False)
            for name, pipe in (("stdout", child.stdout), ("stderr", child.stderr)):
                if pipe is None:
                    continue
                fd = pipe.fileno()
                os.set_blocking(fd, False)
                self._readers[name] = self.loop.watch_fd(fd, lambda stream=name: self._read(stream))
            # EOF alone is insufficient. A helper can close both outputs and carry on running.
            try:
                self._pidfd = os.pidfd_open(child.pid)
            except (AttributeError, OSError):
                # Older kernels or restricted environments may not provide pidfds.
                self._exit_watch = self.loop.every(FALLBACK_POLL_MS, self._check_exit)
            else:
                self._exit_watch = self.loop.watch_fd(self._pidfd, self._check_exit)
        except Exception:
            self._stop_watching_exit()
            for watch in self._readers.values():
                watch.cancel()
            child.kill()
            self._reap_killed()
            child.stdin.close()
            child.stdout.close()
            if child.stderr is not None:
                child.stderr.close()
            raise
        self.started.emit()

    def write(self, data: bytes) -> bool:
        if self._closing or self._child is None:
            return False
        self._pending.extend(data)
        if self._writer is None and self._pending:
            self._flush()
        return True

    def _flush(self):
        # Never wait on a helper that is producing output or has stopped reading.
        fd = self._child.stdin.fileno()
        try:
            sent = os.write(fd, self._pending[:CHUNK_BYTES])
            del self._pending[:sent]
        except BlockingIOError:
            pass
        except BrokenPipeError:
            self._discard_input()
            return
        if self._pending:
            if self._writer is None:
                self._writer = self.loop.watch_fd(fd, self._flush, writable=True)
        else:
            if self._writer:
                self._writer.cancel()
                self._writer = None
            if self._closing:
                self._child.stdin.close()

    def close_stdin(self):
        """Deliver queued input before sending EOF."""
        self._closing = True
        if not self._pending:
            self._child.stdin.close()

    @property
    def pending_input(self):
        return bool(self._pending)

    def drain_until(self, done, timeout: float):
        """Bounded shutdown only. Drive this child's pipes without dispatching unrelated UI events."""
        deadline = time.monotonic() + timeout
        while not done() and self.returncode is None and self._child is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            poller = select.poll()
            streams = {}
            for name in self._readers:
                fd = getattr(self._child, name).fileno()
                streams[fd] = name
                poller.register(fd, select.POLLIN)
            if self._writer:
                poller.register(self._child.stdin.fileno(), select.POLLOUT)
            if not streams and not self._writer:
                break
            for fd, _ in poller.poll(int(remaining * 1000) + 1):
                if fd in streams:
                    self._read(streams[fd])
                elif self._writer:
                    self._flush()
                if done() or self.returncode is not None:
                    break

    def _discard_input(self):
        self._pending.clear()
        if self._writer:
            self._writer.cancel()
            self._writer = None
        self.close_stdin()

    def _read(self, name):
        # One chunk per turn leaves other descriptors and the UI time to run.
        pipe = getattr(self._child, name)
        try:
            data = os.read(pipe.fileno(), CHUNK_BYTES)
        except BlockingIOError:
            return
        if not data:
            self._close_output(name)
            self._check_exit()
            return
        if name == "stdout":
            self.stdout_bytes.emit(data)
        else:
            self.stderr_bytes.emit(data)
        if self._partial:
            partial = self._partial[name]
            pieces = data.split(b"\n")
            partial.extend(pieces[0])
            if len(pieces) > 1:
                self._line(name, partial)
                for piece in pieces[1:-1]:
                    self._line(name, piece)
                self._partial[name] = bytearray(pieces[-1])

    def _line(self, name, data):
        self.line.emit(name, data.removesuffix(b"\r").decode("utf-8", "replace"))

    def _close_output(self, name):
        self._readers.pop(name).cancel()
        getattr(self._child, name).close()
        if self._partial.get(name):
            self._line(name, self._partial.pop(name))

    def _end_drain(self):
        # A detached grandchild can keep a pipe open indefinitely after our child exits.
        for name in list(self._readers):
            self._close_output(name)
        self._check_exit()

    def _stop_watching_exit(self):
        if self._exit_watch is not None:
            self._exit_watch.cancel()
            self._exit_watch = None
        if self._pidfd is not None:
            os.close(self._pidfd)
            self._pidfd = None

    def _check_exit(self):
        if self.returncode is not None:
            return
        code = self._child.poll()  # Popen owns waitpid(WNOHANG) and caches the decoded status.
        if code is None:
            return
        # An exited pidfd stays readable, including while we drain the last pipe bytes.
        self._stop_watching_exit()
        self._discard_input()
        if self._readers:
            if self._drain is None:
                self._drain = self.loop.later(INHERITED_PIPE_MS, self._end_drain)
            return
        self.returncode = code
        if self._deadline:
            self._deadline.cancel()
        if self._drain:
            self._drain.cancel()
        self.finished.emit(code)

    def dispose(self):
        """Last resort when the event loop itself is going away. No further callbacks."""
        child = self._child
        if child is None or self.returncode is not None:
            return
        self.kill(group=True)
        self._stop_watching_exit()
        for handle in (self._deadline, self._drain):
            if handle:
                handle.cancel()
        self._discard_input()
        self._partial.clear()
        for name in list(self._readers):
            self._close_output(name)
        self._reap_killed()

    def _reap_killed(self):
        try:
            self.returncode = self._child.wait(timeout=REAP_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            # A task stuck in kernel I/O may take time even after SIGKILL.
            threading.Thread(target=self._child.wait, daemon=True).start()

    def _signal(self, sig, group):
        child = self._child
        if child is None or child.poll() is not None:
            return
        try:
            if group:
                os.killpg(child.pid, sig)
            else:
                child.send_signal(sig)
        except ProcessLookupError:
            pass  # Exited between the check and the signal.

    def interrupt(self):
        """Raise KeyboardInterrupt in the interpreter without ending the session."""
        self._signal(signal.SIGINT, False)

    def kill(self, *, group=False):
        self._signal(signal.SIGKILL, group)

    def terminate(self, *, group=False, grace_ms=None):
        """Optionally escalate if the helper ignores the request to stop."""
        self._signal(signal.SIGTERM, group)
        if grace_ms is not None and self.returncode is None:
            if self._deadline:
                self._deadline.cancel()
            self._deadline = self.loop.later(grace_ms, lambda: self.kill(group=group))
