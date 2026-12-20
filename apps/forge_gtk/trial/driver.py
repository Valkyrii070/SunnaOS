"""Run checks off the GTK thread so terminal input never stalls the editor."""
import queue
import time
from functools import partial

from channel import Copy
from window import GLib, FILES, ROOT, Window

TIMEOUT = 15


class Driver:
    def __init__(self):
        self.ui = Window()
        self.doc = FILES[0]
        self.req = 0
        self.actions = []
        self.ranges = []
        self.events = self.ui.events
        self.observer = None

    def call(self, func, *args, **fields):
        GLib.idle_add(partial(func, *args, **fields))

    def send(self, kind, **fields):
        self.call(self.ui.send, kind, self.doc, **fields)

    def observe(self, msg):
        kind = msg["type"]
        if kind == "error":
            raise RuntimeError(msg["text"])
        if kind == "command":
            self.actions.append(msg["id"])
            if msg.get("flush"):
                self.actions.append("flush")
            print("Action", msg["id"], flush=True)
        elif kind == "flushed" and msg["req"] == 0:
            self.actions.append(f"flushed v{msg['version']}")
        elif kind == "cursors":
            self.ranges = msg["selections"]
        elif kind == "paint":
            self.doc = msg["doc"]
        if self.observer:
            self.observer(msg)

    def wait(self, kind, req=None):
        deadline = time.monotonic() + TIMEOUT
        while True:
            try:
                msg = self.events.get(timeout=max(0, deadline - time.monotonic()))
            except queue.Empty as exc:
                raise TimeoutError("Waiting for " + kind) from exc
            self.observe(msg)
            if msg["type"] != kind:
                continue
            source = msg.get("source", msg)
            if req is None or source.get("req") == req:
                return msg

    def attach(self, name, text, show=True):
        self.req += 1
        self.ui.copies[name] = Copy(text)
        self.call(self.ui.send, "attach", name, text=text, version=1, lang="GDScript",
                  readOnly=False, tabSize=4, indentUnit="\t", show=show, req=self.req)
        if show:
            return self.wait("frame", self.req)

    def switch(self, name):
        self.req += 1
        start = time.monotonic()
        self.call(self.ui.switch, name, self.req)
        return (self.wait("frame", self.req)["end"] - start) * 1000

    def position(self, anchor, head=None, timing=False):
        self.send("position", anchor=anchor, head=anchor if head is None else head, timing=timing)

    def barrier(self):
        # Give key actions from the other process time to arrive, including
        # duplicated actions. Snapshot then serialises any pending edits.
        GLib.timeout_add(250, self.events.put, {"type": "settled"})
        self.wait("settled")

    def request(self, kind):
        self.req += 1
        self.send(kind, req=self.req)
        return self.wait({"flush": "flushed", "snapshot": "snapshotted"}[kind], self.req)

    def start(self, process_start):
        ready = self.wait("ready")["received"]
        first = self.attach(FILES[0], (ROOT / FILES[0]).read_text())
        self.attach(FILES[1], (ROOT / FILES[1]).read_text(), False)
        return dict(ready=ready - process_start, painted=first["end"] - process_start)
