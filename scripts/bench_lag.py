#!/usr/bin/env python3
"""Why is the desktop slow on this computer? Run on the test PC, signed in to the desktop, from Terminal.

    python3 bench_lag.py                     measure, and write bench-lag-<compositor>.txt in the home folder
    python3 bench_lag.py --try before-wave   then sign out and in: the compositor without 13 December's four changes
    python3 bench_lag.py --try dec9          the same, with the compositor of the 9 December ISO
    python3 bench_lag.py --try current       back to the installed one (restarting the computer does this too)

It sends nothing anywhere: the report is a text file to read and copy by hand. It changes nothing on the disk of the
system either: --try lays the other compositor over the installed one with a bind mount, which is gone after a restart.
So a compositor that doesn't start can never leave the computer without a desktop.

The other compositors are the ready-built ones Software Update shipped at the time, from this repository's history, each
checked against the sum written down here before it is used (they run with the person's whole desktop in their hands).
"""
import argparse
import hashlib
import json
import lzma
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

INSTALLED = Path("/usr/bin/huginn-compositor")
KEPT = Path("/var/cache/huginn-bench")                    # root's, so nothing else can change one after it was checked
FROM = "https://raw.githubusercontent.com/Valkyrii070/SunnaOS/{commit}/prebuilt/huginn-compositor.xz"
# name: (the commit that shipped it, the SHA-256 of the program once unpacked, from prebuilt/huginn-compositor.for)
OTHERS = {
    "before-wave": ("c2e45246a5a62984078f9ca0aa22a069083fe2f8", "66aabeff09208bcb61eb8a61a4a854d270b6875cb0fef822cbf0c85306cfcfee"),
    "dec9": ("5bea0f608b3ac7e129eb003a36c3064e74736827", "e25e755ee31c8bea67ebd4d99d0cdda6fa55d615da58915d42c4c4a5e1cf9a49"),
}
QUIET_SECONDS = 15                                        # hands off: what runs by itself
MOVING_SECONDS = 20                                       # a window dragged about: how evenly frames come


def said(command: list, timeout: int = 20) -> str:
    """What a command prints, or why there's nothing: a missing tool must not end the report."""
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as err:
        return f"({command[0]}: {err})"
    return (done.stdout + done.stderr).strip() or "(nothing)"


def lines_with(text: str, words: str, most: int = 25) -> str:
    """The last lines of a text that have any of these words (a regular expression). The compositor's lists of every
    extension a driver has run to pages and are left out."""
    found = [line[:300] for line in text.splitlines() if re.search(words, line, re.I) and "Supported " not in line]
    return "\n".join(found[-most:]) or "(none)"


def read(path) -> str:
    try:
        return Path(path).read_text(errors="replace").strip()
    except OSError as err:
        return f"({err.strerror})"


def sum_of(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def running_compositor() -> str:
    """Which compositor this desktop runs on: the process's own program, not the file that's there now (after --try
    and before signing out the two differ)."""
    pids = said(["pgrep", "-u", str(os.getuid()), "-x", "huginn-composit"]).split()       # (names are cut at 15 letters)
    found = sum_of(Path(f"/proc/{pids[0]}/exe")) if pids and pids[0].isdigit() else ""
    if not found:
        return "unknown"
    return next((name for name, (_, right) in OTHERS.items() if right == found), "current")


# ---------------------------------------------------------------- measuring
def processor_times() -> dict:
    """Processor time used so far, in ticks: {pid: (what it is, ticks)}."""
    out = {}
    for folder in Path("/proc").glob("[0-9]*"):
        try:
            # the name is in brackets and may hold spaces; user and system time are the 12th and 13th fields after it
            after = (folder / "stat").read_text().rsplit(")", 1)[1].split()
            words = (folder / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace").strip()
            out[folder.name] = (words[:90] or f"[{(folder / 'comm').read_text().strip()}]", int(after[11]) + int(after[12]))
        except (OSError, IndexError, ValueError):
            continue                                      # it ended while being read
    return out


def busiest(before: dict, after: dict, seconds: float) -> str:
    ticks = os.sysconf("SC_CLK_TCK")
    used = sorted(((now - before.get(pid, ("", 0))[1], what) for pid, (what, now) in after.items()), reverse=True)
    rows = [f"{100 * n / ticks / seconds:6.1f} %  {what}" for n, what in used[:12] if n > 0]
    return "share of ONE processor core (100 % = one core full)\n" + "\n".join(rows)


def frames() -> list:
    """The compositor's own frame times over the last second (compositor/src/frames.rs: FrameStats)."""
    got = said(["busctl", "--user", "--json=short", "call", "org.huginn.Compositor", "/org/huginn/Compositor",
                "org.huginn.Compositor", "FrameStats"], 5)
    try:
        return json.loads(json.loads(got)["data"][0])
    except (ValueError, KeyError, IndexError, TypeError):
        return [{"error": got[:200]}]


def watch(seconds: int) -> str:
    """Frame times and the busiest programs over some seconds."""
    before, start, rows = processor_times(), time.monotonic(), []
    for _ in range(seconds):
        time.sleep(1)
        rows += [json.dumps(row) for row in frames()]
    return busiest(before, processor_times(), time.monotonic() - start) + "\n\nframes, second by second\n" + "\n".join(rows)


# ---------------------------------------------------------------- the report
def about_drawing() -> list:
    log = read(Path.home() / ".local/share/huginn/session.log")               # (apps/huginn_signind.py: session_log)
    # eglinfo says the same again for every way of reaching the screen: each thing once
    egl = "\n".join(dict.fromkeys(line.strip() for line in said(["eglinfo", "-B"]).splitlines()))
    cards = [f"{card.name}: driver {os.path.basename(os.path.realpath(card / 'device/driver'))}" for card in sorted(Path("/sys/class/drm").glob("card[0-9]"))]
    return [
        ("How the computer was started (nomodeset here = no graphics driver at all)", read("/proc/cmdline")),
        ("Graphics cards and their drivers", "\n".join(cards) + "\n" + lines_with(said(["lspci", "-nnk"]), "VGA|3D contr|Display contr|in use: (amd|i915|xe|nv|nouv)")),
        ("How hard and how fast the card works (AMD says so here; right after the window was dragged)",
         "\n".join(f"{path}: {read(path)}" for card in sorted(Path("/sys/class/drm").glob("card[0-9]"))
                   for path in (card / "device/gpu_busy_percent", card / "device/power_dpm_force_performance_level", card / "device/pp_dpm_sclk")
                   if path.exists()) or "(it doesn't say)"),
        ("What draws (llvmpipe or softpipe here = drawn by the processor)", lines_with(egl, "renderer|version string")),
        ("Fences (none here = the compositor has to wait for every frame)", lines_with(said(["eglinfo"]), "native_fence", 1)),
        ("The compositor's own words", lines_with(log, "primary gpu|software|error|warn|fence|failed|too slow", 40)),
    ]


def about_the_rest() -> list:
    settings = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "huginn-shell/settings.json"
    try:
        chosen = json.loads(settings.read_text())
        look = {k: chosen.get(k, "(as it comes)") for k in ("wallpaper", "liveWallpaper", "glass", "reduceTransparency", "reduceMotion", "uiScale")}
    except (OSError, ValueError) as err:
        look = f"({err})"
    policy = Path("/sys/devices/system/cpu/cpufreq/policy0")
    return [
        ("Which build", read("/usr/share/huginn-os/SOURCE") + "\n" + said(["uname", "-r"])),
        ("Looks that cost drawing", str(look)),
        ("Still being set up after installing?", read("/var/lib/huginn/first-start.status.json")
         + "\n" + said(["systemctl", "is-active", "huginn-first-start.service"])),
        ("Processor speed", f"{read(policy / 'scaling_driver')}, {read(policy / 'scaling_governor')}, now {read(policy / 'scaling_cur_freq')} kHz of "
                            f"{read(policy / 'cpuinfo_max_freq')} kHz, power profile: {said(['powerprofilesctl', 'get'])}"),
        ("Memory", said(["free", "-m"])),
        ("Waiting for processor, memory or disk (some avg10 above 10 = held up)",
         "\n".join(f"{what}: {read('/proc/pressure/' + what)}" for what in ("cpu", "memory", "io"))),
        ("Services that failed", said(["systemctl", "--failed", "--no-legend"]) + "\n" + said(["systemctl", "--user", "--failed", "--no-legend"])),
        ("The kernel about graphics", lines_with(said(["journalctl", "-k", "-b", "--no-pager"]), "amdgpu|i915|nouveau|nvidia| xe |drm|firmware", 40)),
    ]


def report() -> None:
    name = running_compositor()
    print(f"Compositor in use: {name}\n\nPart 1 of 2: hands off the mouse and keyboard for {QUIET_SECONDS} seconds.", flush=True)
    time.sleep(2)
    quiet = watch(QUIET_SECONDS)
    print(f"Part 2 of 2: now drag this window round and round, without stopping, for {MOVING_SECONDS} seconds.", flush=True)
    time.sleep(2)
    moving = watch(MOVING_SECONDS)
    print("Thank you. Writing it down…", flush=True)
    parts = [("Compositor in use", name)] + about_drawing() + [("Hands off", quiet), ("A window being dragged", moving)] + about_the_rest()
    target = Path.home() / f"bench-lag-{name}.txt"
    target.write_text("\n\n".join(f"===== {title}\n{text}" for title, text in parts) + "\n")
    print(f"Written: {target}")


# ---------------------------------------------------------------- another compositor, until the next restart
def lay_over(name: str) -> None:
    """As root: the installed compositor back, then (unless "current") the other one over it."""
    while subprocess.run(["findmnt", "-n", str(INSTALLED)], capture_output=True).returncode == 0:
        subprocess.run(["umount", "-l", str(INSTALLED)], check=True)          # -l: this desktop still runs from it
    if name == "current":
        print("The installed compositor is back. Sign out and in to use it.")
        return
    commit, right = OTHERS[name]
    KEPT.mkdir(mode=0o755, parents=True, exist_ok=True)
    program = KEPT / name
    if sum_of(program) != right:
        with urllib.request.urlopen(FROM.format(commit=commit), timeout=120) as answer:            # noqa: S310 (https, written above)
            blob = lzma.decompress(answer.read())
        if hashlib.sha256(blob).hexdigest() != right:
            sys.exit("What was downloaded isn't the compositor it should be. Nothing was changed.")
        program.write_bytes(blob)
        program.chmod(0o755)
    subprocess.run(["mount", "--bind", str(program), str(INSTALLED)], check=True)
    print(f"Ready: sign out and in, and the desktop runs on “{name}”. Restarting the computer brings the installed one back.")


def main() -> None:
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("--try", dest="name", choices=[*OTHERS, "current"], help="another compositor, until the next restart")
    name = ask.parse_args().name
    if not name:
        if os.geteuid() == 0:
            sys.exit("Run this without sudo: it measures your own desktop.")
        report()
    elif os.geteuid() == 0:
        lay_over(name)
    else:
        os.execvp("sudo", ["sudo", sys.executable, os.path.abspath(__file__), "--try", name])


if __name__ == "__main__":
    main()
