"""Debug Adapter Protocol sessions over a private helper's standard streams."""
import json
import re

from .loop import Event, Loop
from .process import Process

HEADER_LIMIT = 8192
MESSAGE_LIMIT = 64 * 1024 * 1024
DISCONNECT_SECONDS = 1.0
FLUSH_SECONDS = 0.3


class DapSession:
    """Transport shared by headless clients and the Qt signal adapter."""

    def _start(self, loop: Loop, argv: list, cwd: str):
        self._buf = bytearray()
        self._seq = 1
        self._waiting = {}
        self._closing = False
        self._closed = False
        self.proc = Process(loop, lines=False)
        self.proc.stdout_bytes.connect(self._feed)
        self.proc.finished.connect(self._went)
        try:
            self.proc.start(argv, cwd=cwd)
        except OSError:
            # The debugger connects gone immediately after construction.
            loop.post(self._went)

    def request(self, command: str, args: dict = None, then=None) -> int:
        seq = self._seq
        self._seq += 1
        msg = {"seq": seq, "type": "request", "command": command}
        if args is not None:
            msg["arguments"] = args
        if then:
            self._waiting[seq] = then
        body = json.dumps(msg).encode("utf-8")
        self.proc.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
        return seq

    def _feed(self, data: bytes):
        self._buf.extend(data)
        while not self._closed:
            end = self._buf.find(b"\r\n\r\n")
            if end < 0 and len(self._buf) <= HEADER_LIMIT:
                return
            if not 0 <= end <= HEADER_LIMIT:
                self.proc.kill()
                return
            match = re.search(rb"^Content-Length:[ \t]*([0-9]{1,9})[ \t]*\r?$", self._buf[:end], re.I | re.M)
            if not match or int(match[1]) > MESSAGE_LIMIT:
                self.proc.kill()
                return
            start = end + 4
            stop = start + int(match[1])
            if len(self._buf) < stop:
                return
            body = self._buf[start:stop]
            del self._buf[:stop]
            try:
                msg = json.loads(body)
            except (ValueError, RecursionError):
                continue
            if not isinstance(msg, dict):
                continue
            if msg.get("type") == "response" and isinstance(msg.get("request_seq"), int):
                then = self._waiting.pop(msg["request_seq"], None)
                if then:
                    then(msg.get("body") or {}, None if msg.get("success") else (msg.get("message") or "failed"))
            elif self._closing:
                continue  # Late events from the old game must not reach another session.
            elif msg.get("type") == "event":
                payload = msg.get("body") or {}
                if isinstance(msg.get("event"), str) and isinstance(payload, dict):
                    self.event.emit(msg["event"], payload)
            elif msg.get("type") == "request" and msg.get("command") == "runInTerminal":
                self._reply(msg, {})  # We always ask for the internal console.

    def _reply(self, req: dict, body: dict) -> None:
        msg = {"seq": self._seq, "type": "response", "request_seq": req.get("seq"), "success": True, "command": req.get("command"), "body": body}
        self._seq += 1
        data = json.dumps(msg).encode("utf-8")
        self.proc.write(b"Content-Length: %d\r\n\r\n" % len(data) + data)

    def _went(self, code=None):
        if not self._closed and not self._closing:
            self._closed = True
            self._waiting.clear()
            self.gone.emit()

    def disconnect_adapter(self, terminate: bool, *, godot: bool) -> bool:
        # Flushing the pipe only reaches our bridge. Killing it before Godot replies
        # can strand a paused game. During this wait dispatch only the disconnect reply.
        self._closing = True
        self._waiting.clear()
        replies = []
        self.request("disconnect", {"terminateDebuggee": terminate}, lambda body, error: replies.append(error))
        if godot:
            self.proc.drain_until(lambda: bool(replies), DISCONNECT_SECONDS)
            return replies == [None]
        self.proc.drain_until(lambda: not self.proc.pending_input, FLUSH_SECONDS)
        return not self.proc.pending_input

    def stop(self):
        self._closed = True
        self._waiting.clear()
        self.proc.dispose()


class DapClient(DapSession):
    def __init__(self, loop: Loop, argv: list, cwd: str):
        self.event = Event()
        self.gone = Event()
        self._start(loop, argv, cwd)
