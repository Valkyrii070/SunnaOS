"""Run one approved build command and deliver batches of complete output lines."""
import codecs
import os
from pathlib import Path

from .loop import Event
from .process import Process

STOP_GRACE_MS = 3000
MAX_PARTIAL_CHARS = 20_000


class BuildProcess(Process):
    def __init__(self, loop):
        super().__init__(loop, lines=False)
        self.batch = Event()
        self._tail = ""
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.stdout_bytes.connect(self._output)
        # Flush before the builder publishes its verdict, even without a final newline.
        self.finished.connect(self._last_line)

    def run(self, command, cwd, extra_path=()):
        env = os.environ.copy()
        env["PATH"] = os.pathsep.join([env.get("PATH", os.defpath), *extra_path,
                                       str(Path.home() / ".cargo/bin"), str(Path.home() / ".local/bin")])
        env.update(TERM="dumb", CLICOLOR="0", NO_COLOR="1", CARGO_TERM_COLOR="never", FORCE_COLOR="0")
        self.start(["bash", "-c", command], cwd=cwd, env=env, merge_stderr=True)

    def stop(self):
        self.terminate(group=True, grace_ms=STOP_GRACE_MS)

    def _output(self, chunk):
        parts = (self._tail + self._decoder.decode(chunk)).split("\n")
        self._tail = parts.pop()
        # Some tools stream progress forever without ending a line.
        if len(self._tail) > MAX_PARTIAL_CHARS:
            parts.append(self._tail)
            self._tail = ""
        if parts:
            self.batch.emit(parts)

    def _last_line(self, code):
        tail = self._tail + self._decoder.decode(b"", final=True)
        self._tail = ""
        if tail:
            self.batch.emit([tail])
