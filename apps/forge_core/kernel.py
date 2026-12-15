"""One persistent notebook interpreter with sequential cell execution."""
import json
import os
from pathlib import Path

from . import APPS_DIR
from .loop import Event
from .process import Process

KERNEL = APPS_DIR / "huginn_nb_kernel.py"


def python_for(folder) -> str:
    """The Python that runs a notebook: the project's own .venv (or venv) when it has one, else python3."""
    folder = Path(folder)
    for base in [folder] + list(folder.parents)[:6]:
        for name in (".venv", "venv"):
            cand = base / name / "bin" / "python"
            if cand.is_file() and os.access(cand, os.X_OK):
                return str(cand)
    return "python3"


class KernelSession:
    """Queue cells on one interpreter. Interrupt keeps its namespace, Stop discards it."""

    def _setup(self, loop, folder, python):
        self.loop = loop
        self._folder, self._python = folder, python or python_for(folder)
        self._proc, self._queue, self._running, self._buf, self._about = None, [], "", b"", {}

    python = property(lambda self: self._python)
    about = property(lambda self: dict(self._about))
    running = property(lambda self: self._running)
    queued = property(lambda self: [q[0] for q in self._queue])
    alive = property(lambda self: self._proc is not None and self._proc.pid is not None and self._proc.returncode is None)

    def _make_process(self):
        return Process(self.loop, lines=False)

    def _start(self):
        proc = self._make_process()
        self._proc, self._buf, self._about = proc, b"", {}
        env = os.environ.copy()
        env.update(PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
        env.pop("QT_QPA_PLATFORM", None)
        proc.stdout_bytes.connect(self._read)
        proc.stderr_bytes.connect(self._read_err)
        proc.finished.connect(lambda code: self._ended(proc, code))
        try:
            proc.start([self._python, "-u", str(KERNEL)], cwd=self._folder, env=env)
        except OSError:
            # Let run() associate the failure with the first cell before reporting it.
            self.loop.post(lambda: self._ended(proc, -1))

    def run(self, cell_id: str, code: str) -> None:
        self._queue.append((cell_id, code))
        if self._proc is None:
            self._start()
        self._next()

    def _next(self) -> None:
        if self._running or not self._queue or self._proc is None:
            return
        cell_id, code = self._queue.pop(0)
        self._running = cell_id
        self._proc.write((json.dumps({"id": cell_id, "code": code}) + "\n").encode("utf-8"))

    def _read(self, data: bytes) -> None:
        self._buf += data
        while b"\n" in self._buf:
            line, self._buf = self._buf.split(b"\n", 1)
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if not isinstance(msg, dict):
                continue
            if msg.get("type") == "ready":
                self._about = msg
                continue
            self.said.emit(msg)
            if msg.get("type") == "done":
                self._running = ""
                if self._queue:
                    self._next()
                else:
                    self.idle.emit()

    def _read_err(self, data: bytes) -> None:
        text = data.decode("utf-8", "replace")
        if text and self._running:                                   # what a child program printed, or Python's own dying words
            self.said.emit({"id": self._running, "type": "stream", "name": "stderr", "text": text})

    def interrupt(self) -> None:
        """Stop the running cell (and drop the ones waiting); the names made so far stay."""
        self._queue = []
        if self.alive and self._running:
            try:
                self._proc.interrupt()
            except OSError:
                pass

    def _ended(self, proc, code):
        if self._proc is not proc:
            return
        self._proc = None
        was, self._running, self._queue = self._running, "", []
        why = (f"{self._python} couldn't be started." if code == -1 and not self._about else
               "The notebook's Python ended while this cell ran (it crashed, or was told to exit)." if was else "")
        if was:
            self.said.emit({"id": was, "type": "error", "ename": "KernelDied", "evalue": why, "traceback": [why]})
            self.said.emit({"id": was, "type": "done", "count": None, "ok": False})
        self.gone.emit(why)

    def stop(self) -> None:
        """End the Python: every name it held is forgotten."""
        proc, self._proc = self._proc, None
        self._queue, self._running, self._about = [], "", {}
        if proc is not None:
            proc.dispose()


class Kernel(KernelSession):
    def __init__(self, loop, folder: str, python: str = ""):
        self.said = Event()
        self.idle = Event()
        self.gone = Event()
        self._setup(loop, folder, python)
