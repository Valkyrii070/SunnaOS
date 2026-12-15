"""The limits from forge_gtk_plan §4. Keep incomplete runs legible on disk."""
import json
import math
import os
import platform
import subprocess
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ROWS = {
    "T1": ("Cold start", "≤ 3.0 s"),
    "T2": ("Warm start, median of five", "≤ 1.5 s"),
    "T3": ("Key to GTK frame", "p95 ≤ 16 ms and p99 ≤ 33 ms"),
    "T4": ("RSS, 20 files after 120 s", "≤ 350 MB"),
    "T5": ("200-item answer, 200 trials", "p95 ≤ 30 ms"),
    "T6": ("100 state switches", "p95 ≤ 50 ms"),
    "T7": ("Shortcuts", "All six work twice, once per press"),
    "T8": ("Input methods", "All four commit exactly and snapshots match"),
    "T9": ("Orca", "Lines and characters read correctly"),
    "T10": ("GDScript classes", "Only named Godot 4 gaps"),
}
TYPELIBS = {"Gtk": ("4.0", "gir1.2-gtk-4.0"), "Adw": ("1", "gir1.2-adw-1"),
            "WebKit": ("6.0", "gir1.2-webkit-6.0"), "Vte": ("3.91", "gir1.2-vte-3.91")}
PACKAGES = """gir1.2-gtk-4.0 gir1.2-adw-1 libadwaita-1-0 gir1.2-webkit-6.0 gir1.2-vte-3.91 gir1.2-gtksource-5 python3-gi ibus-libpinyin ibus-mozc orca fonts-noto-color-emoji fonts-noto-cjk"""
PREFLIGHT = f""". /etc/os-release; echo "$PRETTY_NAME"; apt-cache policy {PACKAGES} | grep -E '^[a-z0-9]|Installed|Candidate'"""


def preflight():
    check = subprocess.run(["/bin/sh", "-c", PREFLIGHT], capture_output=True, text=True, env=dict(os.environ, LC_ALL="C"))
    missing = []
    lines = [check.stdout.rstrip(), check.stderr.rstrip()]
    if check.returncode:
        missing.append("apt-cache policy output")
    try:
        import gi
    except ImportError:
        missing.append("python3-gi")
    else:
        from importlib import import_module
        for name, (version, package) in TYPELIBS.items():
            try:
                gi.require_version(name, version)
                module = import_module("gi.repository." + name)
                actual = (module.get_major_version(), module.get_minor_version(), module.get_micro_version())
                lines.append(f"{name} {version} loaded ({'.'.join(map(str, actual))})")
                if name == "Adw" and actual < (1, 5, 0):
                    lines.append("Adw.Dialog needs libadwaita 1.5 or newer.")
            except (ImportError, ValueError, OSError) as err:
                missing.append(package)
                lines.append(f"{name} {version}: {err}")
    if missing:
        lines.append("Cannot run the trial. Missing or unavailable: " + ", ".join(missing))
    return "\n".join(filter(None, lines)), missing


def percentile(values, fraction):
    return sorted(values)[math.ceil(len(values) * fraction) - 1]


def new_report():
    development = "microsoft" in platform.release().lower() or bool(os.getenv("WSL_DISTRO_NAME"))
    return {"date": datetime.now().astimezone().isoformat(), "development": development,
            "environment": "WSLg development only — not bench results" if development else "Local trial",
            "kernel": platform.release(), "desktop": os.getenv("XDG_CURRENT_DESKTOP", "unknown"),
            "session": os.getenv("XDG_SESSION_TYPE", "unknown"), "preflight": "",
            "rows": {key: {"name": title, "limit": limit, "status": "unmeasured", "note": "Not reached."}
                     for key, (title, limit) in ROWS.items()}}


def record(report, key, passed, note, **data):
    status = "unmeasured" if passed is None else "pass" if passed else "fail"
    report["rows"][key].update(status=status, note=note, **data)
    print(f"{key} {status} — {note}", flush=True)
    write(report)


def write(report):
    lines = ["# Forge GTK trial", "", "**" + report["environment"] + "**", "", report["date"], "",
             f"Desktop {report['desktop']} / {report['session']} · {report['kernel']}", "",
             "| Test | Limit | Result | Notes |", "|---|---|---|---|"]
    details = []
    for key, row in report["rows"].items():
        note = row["note"].replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {key} {row['name']} | {row['limit']} | {row['status']} | {note} |")
        if row.get("details"):
            details.extend(["", "## " + key, "", *["- " + item for item in row["details"]]])
    if report.get("stop"):
        lines.extend(["", "**" + report["stop"] + "**"])
    lines.extend([*details, "", "## Preflight", "", "~~~", report["preflight"], "~~~", ""])
    for suffix, text in (("json", json.dumps(report, indent=2, ensure_ascii=True) + "\n"), ("md", "\n".join(lines))):
        dest = ROOT / ("trial-results." + suffix)
        temp = dest.with_suffix("." + suffix + ".tmp")
        temp.write_text(text, encoding="utf-8")
        temp.replace(dest)
