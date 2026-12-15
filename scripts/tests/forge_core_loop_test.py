"""Exercise Forge's event order, worker handoff, timers and Linux watches without Qt or GTK."""
import os
import sys
import tempfile
import threading
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("Run as a regular user.")
sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "apps"))
from forge_core.loop import Event
from forge_core.loop_headless import HeadlessLoop

TIMEOUT_SECONDS = 2
loop = HeadlessLoop()
try:
    seen = []
    event = Event()
    first = event.connect(lambda value: seen.append(("first", value)))
    event.connect(lambda value: seen.append(("second", value)))
    event.emit(1)
    event.disconnect(first)
    event.emit(2)
    assert seen == [("first", 1), ("second", 1), ("second", 2)]

    # A callback can dispose a later subscriber before it is called.
    closing = Event()
    closing.connect(lambda: closing.disconnect(last))
    last = closing.connect(lambda: seen.append("stale"))
    closing.emit()
    assert "stale" not in seen

    owner = threading.get_ident()
    threads = []
    ready = threading.Event()

    def worker():
        ready.wait()
        loop.post(lambda: threads.append(threading.get_ident()))

    thread = threading.Thread(target=worker)
    thread.start()
    loop.later(0, ready.set)
    assert loop.run_until(lambda: bool(threads), TIMEOUT_SECONDS)
    thread.join()
    assert threads == [owner]

    ticks = []

    def tick():
        ticks.append("repeat")
        if len(ticks) == 2:
            repeating.cancel()

    repeating = loop.every(5, tick)
    cancelled = loop.later(0, lambda: ticks.append("cancelled"))
    cancelled.cancel()
    cancelled.cancel()
    assert loop.run_until(lambda: len(ticks) == 2, TIMEOUT_SECONDS)
    loop.later(5, lambda: ticks.append("once"))
    assert loop.run_until(lambda: "once" in ticks, TIMEOUT_SECONDS)
    assert not loop.run_until(lambda: False, 0.02)
    assert ticks == ["repeat", "repeat", "once"]

    reader, writer = os.pipe()
    try:
        received = []
        watch = loop.watch_fd(reader, lambda: received.append(os.read(reader, 1)))
        os.write(writer, b"a")
        assert loop.run_until(lambda: bool(received), TIMEOUT_SECONDS)
        watch.cancel()
        os.write(writer, b"b")
        assert not loop.run_until(lambda: len(received) > 1, 0.02)
        assert received == [b"a"]
    finally:
        os.close(reader)
        os.close(writer)

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "script.gd"
        changes = []
        file_watch = loop.watch_path(path, lambda: changes.append(path.exists()))
        folder_watch = loop.watch_path(folder, lambda: changes.append("folder"))
        path.write_text("first")
        assert loop.run_until(lambda: True in changes and "folder" in changes, TIMEOUT_SECONDS)
        folder_watch.cancel()
        changes.clear()
        path.write_text("edited")
        # Avoid depending on the filesystem clock ticking between writes.
        os.utime(path, (1, 1))
        assert loop.run_until(lambda: changes == [True], TIMEOUT_SECONDS)
        changes.clear()
        replacement = path.with_suffix(".saving")
        replacement.write_text("second")
        os.utime(replacement, (1, 1))
        replacement.replace(path)
        assert loop.run_until(lambda: changes == [True], TIMEOUT_SECONDS)
        path.unlink()
        assert loop.run_until(lambda: changes == [True, False], TIMEOUT_SECONDS)
        file_watch.cancel()
finally:
    loop.close()
print("Events, worker posts, timers, cancellation, pipe and path watches passed.")
