"""Run the same process contract on Linux selectors and Qt."""
from importlib.util import find_spec
import os
import signal
import sys
import tempfile
import threading
import time
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
from forge_core.loop_headless import HeadlessLoop
from forge_core.process import Process

TIMEOUT = 8
LARGE = 2 * 1024 * 1024


def drive_qt(cond, timeout):
    until = time.monotonic() + timeout
    while not cond() and time.monotonic() < until:
        app.processEvents()
        time.sleep(0.001)
    return cond()


def exercise(loop, drive):
    owner = threading.get_ident()
    seen = []
    worker = threading.Thread(target=lambda: loop.post(lambda: seen.append(threading.get_ident())))
    worker.start()
    worker.join()
    assert not seen and drive(lambda: bool(seen), TIMEOUT) and seen == [owner]
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "watched"
        watch = loop.watch_path(file, lambda: seen.append(file.read_text()))
        file.write_text("first")
        assert drive(lambda: "first" in seen, TIMEOUT)
        replacement = file.with_suffix(".tmp")
        replacement.write_text("second")
        replacement.replace(file)
        assert drive(lambda: "second" in seen, TIMEOUT)
        file.write_text("third")
        assert drive(lambda: "third" in seen, TIMEOUT)
        watch.cancel()
        watch.cancel()

    def start(script, *, lines=True):
        process = Process(loop, lines=lines)
        process.started.connect(lambda: seen.append("started"))
        process.line.connect(lambda stream, text: seen.append((stream, text)))
        process.finished.connect(lambda code: seen.append(("exit", code)))
        seen.clear()
        process.start([sys.executable, "-u", "-c", script])
        return process

    p = start(r"""
import os, sys
os.write(1, b'a\xc3')
os.write(2, b'bad\r\nlast')
sys.stdin.buffer.read(1)
os.write(1, b'\xa9\n\nend')
sys.exit(17)
""")
    assert drive(lambda: ("stderr", "bad") in seen, TIMEOUT)
    assert p.write(b"x")
    assert drive(lambda: p.returncode is not None, TIMEOUT)
    assert seen[0] == "started" and seen[-1] == ("exit", 17)
    assert [s for stream, s in seen[1:-1] if stream == "stdout"] == ["a\u00e9", "", "end"]
    assert ("stderr", "last") in seen and not p.write(b"late")

    p = start("import sys; sys.stdout.buffer.write(b'x' * 2097152); sys.stdout.buffer.write(sys.stdin.buffer.read())", lines=False)
    output = bytearray()
    p.stdout_bytes.connect(output.extend)
    assert p.write(b"y" * LARGE)
    p.close_stdin()
    assert drive(lambda: p.returncode is not None, TIMEOUT)
    assert output == b"x" * LARGE + b"y" * LARGE and seen == ["started", ("exit", 0)]

    p = start("import os,signal; signal.signal(signal.SIGTERM, signal.SIG_IGN); print('ready'); os.close(1); os.close(2); signal.pause()")
    assert drive(lambda: ("stdout", "ready") in seen, TIMEOUT)
    p.terminate(grace_ms=50)
    assert drive(lambda: p.returncode is not None, TIMEOUT)
    assert seen[-1] == ("exit", -signal.SIGKILL)
    p.kill()

    p = start("import os,signal; pid=os.fork(); print(pid); signal.pause()")
    try:
        assert drive(lambda: len(seen) == 3, TIMEOUT)
        child = max(int(value) for stream, value in seen[1:])
        assert os.getpgid(child) == p.pid != os.getpgrp()
        p.kill(group=True)
        assert drive(lambda: p.returncode is not None, TIMEOUT)
        assert p.returncode == -signal.SIGKILL
        status = Path(f"/proc/{child}/stat")

        def child_exited():
            # The runner can reap the child between opening its proc file and
            # reading it. Linux reports ENOENT on open or ESRCH on read.
            try:
                return status.read_text().split()[2] == "Z"
            except (FileNotFoundError, ProcessLookupError):
                return True

        assert drive(child_exited, TIMEOUT)
    finally:
        p.kill(group=True)

    p = start("import signal; signal.pause()")
    p.kill()
    assert drive(lambda: p.returncode is not None, TIMEOUT)
    assert seen == ["started", ("exit", -signal.SIGKILL)]
    p = start("import signal; signal.pause()")
    p.dispose()
    p.dispose()
    assert p.returncode == -signal.SIGKILL and seen == ["started"]
    print(type(loop).__name__, "passed process, pipe, cancellation and thread checks.")


headless = HeadlessLoop()
try:
    exercise(headless, headless.run_until)
finally:
    headless.close()
# The system-Python job always exercises the selector loop. The regular
# promotion suite also compares Qt when the window toolkit is installed.
if find_spec("PySide6") is None:
    print("Skipping the QtLoop comparison because PySide6 is not installed.")
else:
    from PySide6.QtCore import QCoreApplication
    from forge_qml.qt_loop import QtLoop

    app = QCoreApplication([])
    exercise(QtLoop(), drive_qt)
