"""Match GTK key timestamps to the frame after the corresponding page batch."""
import time
from collections import deque
from statistics import median

from results import percentile, record

MIN_EVENTS = 300
STAMP_WRAP = 2**32
MAX_OFFSET_MS = 1000
MAX_DELAY_MS = 60_000


class Typing:
    def __init__(self):
        self.keys = []
        self.handled = []
        self.offsets = []
        self.paints = []
        self.pending = deque()
        self.frames = []
        self.page = []
        self.error = ""

    def observe(self, msg):
        kind = msg["type"]
        if kind == "key":
            self.keys.append(msg["stamp"])
            self.handled.append(msg["handled"])
            # Wayland does not specify the epoch of its wrapping millisecond clock.
            self.offsets.append((msg["handled"] * 1000 - msg["stamp"]) % STAMP_WRAP)
            self.pending.append(msg["stamp"])
        elif kind == "timing":
            self.page.extend(msg["ms"])
        elif kind == "frame" and msg["source"]["type"] == "changed":
            # One frame can acknowledge several keys. Never assign later GTK
            # events to a batch that was already in flight from WebKit.
            for start, end, text in msg["source"]["changes"]:
                if start != end or len(text) > len(self.pending):
                    self.error = "The changes did not match individual printable keys."
                    return
                for _ in text:
                    stamp = self.pending.popleft()
                    # The frame clock dates the start of the cycle. Include painting.
                    delay = (msg["end"] * 1000 - stamp) % STAMP_WRAP
                    self.paints.append(dict(end_s=msg["end"], frame_us=msg["frame"],
                                            presentation_us=msg.get("presentation")))
                    if delay > MAX_DELAY_MS:
                        self.error = "The GDK event and frame clocks could not be aligned."
                        return
                    self.frames.append(delay)

    def sample(self):
        if self.pending or len(self.page) != len(self.keys):
            self.error = "GTK keys, page keydowns and changed characters did not match."
        return dict(count=len(self.keys), timestamps_ms=self.keys, handled_s=self.handled, offsets_ms=self.offsets,
                    paints=self.paints, gtk_ms=self.frames, page_ms=self.page, error=self.error)


def assess(report, held, sentence):
    count = held["count"] + sentence["count"]
    stamps = held["timestamps_ms"]
    elapsed = (stamps[-1] - stamps[0]) % STAMP_WRAP if stamps else 0
    rate = 1000 * (len(stamps) - 1) / elapsed if elapsed else 0
    data = dict(held=held, sentence=sentence, repeat_hz=rate, count=count)
    note = f"{count} events ({len(stamps)} held at {rate:.1f}/s, {sentence['count']} typed). "
    reason = held["error"] or sentence["error"]
    offsets = held["offsets_ms"] + sentence["offsets_ms"]
    if any(not 0 <= offset <= MAX_OFFSET_MS for offset in offsets):
        reason = (f"Key and handler clocks could not be aligned. Median offset {median(offsets):.2f} ms, "
                  f"maximum {max(offsets):.2f} ms (limit {MAX_OFFSET_MS} ms).")
    elif count < MIN_EVENTS:
        reason = f"At least {MIN_EVENTS} events required."
    elif not held["count"] or not sentence["count"]:
        reason = "Both the held key and the typed sentence are required."
    if reason:
        record(report, "T3", None, note + reason, **data)
        return
    gtk = held["gtk_ms"] + sentence["gtk_ms"]
    page = held["page_ms"] + sentence["page_ms"]
    p95, p99 = percentile(gtk, .95), percentile(gtk, .99)
    note += f"GTK p95/p99 {p95:.2f}/{p99:.2f} ms. Page {percentile(page, .95):.2f}/{percentile(page, .99):.2f} ms."
    record(report, "T3", p95 <= 16 and p99 <= 33, note, **data)


def typing_test(d, report):
    samples = []
    text = d.ui.copies[d.doc].text
    at = sum(len(line) + 1 for line in text.splitlines()[:2500])
    for prompt in ("Hold x for about 20 seconds and release it.",
                   "Type a sentence normally, without corrections or holding keys."):
        test = Typing()
        d.observer = test.observe
        d.ui.collect = True
        d.position(at, timing=True)
        d.request("snapshot")
        input("T3 — Return to the editor with Alt+Tab. Leave the caret in the middle. " + prompt +
              " Wait for the text, Alt+Tab back here and press Enter. ")
        # Let pending page changes reach a frame before the snapshot barrier.
        time.sleep(.25)
        d.request("snapshot")
        d.ui.collect = False
        d.observer = None
        d.position(at)
        samples.append(test.sample())
    assess(report, *samples)
