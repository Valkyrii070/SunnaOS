"""Fixed G0 workloads. Save the raw samples alongside each verdict."""
import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path

from colour_check import compare
from results import ROOT, percentile, record
from window import FILES

IDLE_SECONDS = 120
LINE_COUNT = 5000
DOCUMENTS = 20
LISTS = 200
SWITCHES = 100


def launch():
    # Start outside the child interpreter so imports and GTK setup are timed.
    start = time.monotonic()
    output = subprocess.check_output([sys.executable, str(ROOT / "startup.py"), str(start)], text=True, timeout=45)
    for line in output.splitlines():
        if line.startswith("START "):
            return json.loads(line[6:])
    raise RuntimeError("The startup window closed before its first frame")


def startups(report, cold):
    first = launch()
    note = f"Ready {first['ready']:.3f} s, first frame {first['painted']:.3f} s."
    if not cold:
        note += " First launch after boot unconfirmed."
    record(report, "T1", first["painted"] <= 3 if cold else None, note, sample=first)
    warm = [launch() for _ in range(5)]
    median = statistics.median(item["painted"] for item in warm)
    record(report, "T2", median <= 1.5, f"Median {median:.3f} s.", samples=warm)


def script(index):
    sample = (ROOT / FILES[0]).read_text().splitlines()
    lines = [f"# Trial file {index}"]
    for i in range(LINE_COUNT - 1):
        lines.append(sample[i % len(sample)])
    return "\n".join(lines)


def memory_tree():
    # A sandbox launcher can be between Python and the web process. Linux
    # records children on the spawning thread, which may be a GLib worker.
    todo = [os.getpid()]
    rows = {}
    while todo:
        pid = todo.pop()
        if pid in rows:
            continue
        base = Path("/proc") / str(pid)
        for task in (base / "task").iterdir():
            try:
                todo.extend(map(int, (task / "children").read_text().split()))
            except FileNotFoundError:
                continue
        info = dict(line.split(":", 1) for line in (base / "status").read_text().splitlines())
        row = {"name": info["Name"].strip(), "rss_kib": int(info["VmRSS"].split()[0])}
        try:
            for line in (base / "smaps_rollup").read_text().splitlines():
                if line.startswith("Pss:"):
                    row["pss_kib"] = int(line.split()[1])
        except OSError:
            pass
        rows[pid] = row
    return rows


def memory(d, report):
    for i in range(2, DOCUMENTS):
        d.attach(f"extra{i}.gd", script(i), False)
    # The ordered snapshot acknowledges all preceding hidden attaches.
    d.request("snapshot")
    version = d.ui.copies[d.doc].version
    print("T4 — leave the 20 files idle for two minutes.", flush=True)
    time.sleep(IDLE_SECONDS)
    try:
        rows = memory_tree()
    except (OSError, KeyError) as exc:
        record(report, "T4", None, f"Could not read the full process tree ({exc}).")
        return
    if d.request("snapshot")["version"] != version:
        record(report, "T4", None, "Text changed during the idle interval.")
        return
    rss = sum(row["rss_kib"] for row in rows.values()) * 1024 / 1_000_000
    pss = [row["pss_kib"] for row in rows.values() if "pss_kib" in row]
    note = f"RSS {rss:.2f} MB, PSS {sum(pss) * 1024 / 1_000_000:.2f} MB readable for {len(pss)}/{len(rows)} processes."
    complete = any("WebKitWeb" in row["name"] for row in rows.values())
    if not complete:
        note += " Web process missing."
    record(report, "T4", rss <= 350 if complete else None, note, processes=rows)


def completions(d, report):
    times = []
    frames = []
    aligned = True
    for _ in range(LISTS):
        d.send("complete")
        wants = d.wait("wants")
        listed = d.wait("listed", wants["req"])
        frame = d.wait("frame", wants["req"])
        times.append(listed["ms"])
        # Date.now and CLOCK_REALTIME share the Linux epoch. Cross-check
        # against both monotonic clocks to catch wall-clock jumps.
        duration = frame["epoch_ms"] - wants["sent"]
        if duration + 2 < listed["ms"] or abs(duration - (frame["end"] - wants["received"]) * 1000) > 1000:
            aligned = False
        frames.append(duration)
        d.send("dismiss")
    p95 = percentile(frames, .95)
    note = f"{LISTS} lists, wants to GTK paint p95 {p95:.2f} ms. In-page rAF p95 {percentile(times, .95):.2f} ms."
    if not aligned:
        note += " Page and host clocks could not be aligned."
    record(report, "T5", p95 <= 30 if aligned else None, note, page_ms=times, gtk_ms=frames)


def switches(d, report):
    times = [d.switch(FILES[1 - i % 2]) for i in range(SWITCHES)]
    p95 = percentile(times, .95)
    record(report, "T6", p95 <= 50, f"{SWITCHES} switches, p95 {p95:.2f} ms.", samples_ms=times)


def colours(d, report):
    d.send("colours")
    result = compare(d.wait("colours")["spans"])
    diff = result["differences"]
    note = f"{len(diff)} differences against Qt at {result['commit'][:8]}."
    record(report, "T10", result["pass"], note, details=[row["span"] for row in diff], reference=result)
