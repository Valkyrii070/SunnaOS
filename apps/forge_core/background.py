"""Only the operation runs off-loop. The result or exception returns to the caller."""
import threading


def background(loop, operation, callback):
    def work():
        try:
            result = operation()
        except Exception as exc:
            result = exc
        loop.post(lambda: callback(result))

    threading.Thread(target=work, daemon=True).start()
