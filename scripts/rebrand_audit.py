#!/usr/bin/env python3
"""Sunna OS rebrand audit and targeted replacement script.

Scans the repository for occurrences of "Huginn" (case-insensitive), classifies
every hit as `user-facing`, `unsure`, or `internal` (plus `skipped` for
user-facing hits in files held back from automatic edits), and with `--apply`
applies only the explicit list of exact user-facing replacements.

Usage:
    python3 scripts/rebrand_audit.py              # report user-facing, skipped, unsure + internal count
    python3 scripts/rebrand_audit.py --all        # list every hit including internal hits
    python3 scripts/rebrand_audit.py --apply      # apply only the explicit user-facing replacements
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SKIP_DIRS = {
    ".git", "__pycache__", ".venv", "out", "work", "vendor", "prebuilt",
    "node_modules", "target",
}
SKIP_PREFIXES = (
    "third_party/smithay/",
    "third_party/libiamf/",
    "third_party/xdg-desktop-portal-wlr/",
    "apps/data/grammars/",
)
BINARY_EXTS = {
    ".png", ".jpg", ".jpeg", ".webp", ".ico", ".woff2", ".ttf", ".otf",
    ".gz", ".xz", ".bin", ".so", ".a", ".onnx", ".qsb", ".wav", ".pgm",
    ".rgba", ".pyc", ".svg",
}

# Files we must not modify automatically (other agents editing them, legal/history records,
# or compositor sources whose hash is pinned by prebuilt/huginn-compositor.for).
DONT_TOUCH = {
    "apps/huginn_code.py",
    "apps/huginn_code_more.py",
    "apps/huginn_lsp_tcp.py",
    "apps/huginn_extra.py",
    "apps/huginn_more.py",
    "apps/qml/Books.qml",
    "apps/huginn_ship.py",
    "apps/huginn_debug.py",
    "apps/huginn_osupdate.py",
    "docs/backlog.md",
    "docs/safety_audit.md",
    "LICENSE.md",
    "TRADEMARK.md",
    "CREDITS.md",
    "AGENTS.md",
}

# Explicit, exact user-facing replacements: {rel_path: [(old, new), ...]}.
# Never a blind global replace: every pair was audited against context.
REPLACEMENTS: dict[str, list[tuple[str, str]]] = {
    "apps/huginn_ai.py": [
        ("<h2>Huginn AI is connected to OpenRouter.</h2>",
         "<h2>Sunna AI is connected to OpenRouter.</h2>"),
    ],
    "apps/huginn_docx.py": [
        ('info.get("by") or "Huginn Writer"',
         'info.get("by") or "Sunna Writer"'),
        ('by = n.get("by") or "Huginn Writer"',
         'by = n.get("by") or "Sunna Writer"'),
        ("<dc:creator>Huginn Writer</dc:creator>",
         "<dc:creator>Sunna Writer</dc:creator>"),
    ],
    "apps/huginn_iamf.py": [
        ('def __init__(self, app: str = "Huginn", parent=None):',
         'def __init__(self, app: str = "Sunna", parent=None):'),
    ],
    "apps/huginn_pptx.py": [
        ('def theme_xml(look: dict, name: str = "Huginn") -> str:',
         'def theme_xml(look: dict, name: str = "Sunna") -> str:'),
    ],
    "apps/huginn_writer.py": [
        ('pdf.setCreator("Huginn Writer")',
         'pdf.setCreator("Sunna Writer")'),
    ],
    "apps/qml/Code.qml": [
        ('"Huginn AI suggests code when you pause, in grey: Tab takes it, Escape drops it."',
         '"Sunna AI suggests code when you pause, in grey: Tab takes it, Escape drops it."'),
    ],
    "apps/qml/Files.qml": [
        ('"A few sentences on what this is and what matters in it, from Huginn AI."',
         '"A few sentences on what this is and what matters in it, from Sunna AI."'),
    ],
    "apps/qml/Installer.qml": [
        ('"Huginn itself: the browser, Files, Mail, Calendar, Notes, Photos, Music, Settings, the App Store and more."',
         '"Sunna itself: the browser, Files, Mail, Calendar, Notes, Photos, Music, Settings, the App Store and more."'),
    ],
    "apps/qml/Store.qml": [
        ('"Each kit starts from Huginn\'s own apps, already here, and adds only what they don\'t do.',
         '"Each kit starts from Sunna\'s own apps, already here, and adds only what they don\'t do.'),
    ],
    "shell/huginn_gametest.py": [
        ('"Frame times come from Huginn\'s own desktop."',
         '"Frame times come from Sunna\'s own desktop."'),
    ],
    "apps/help/code.md": [
        ("Huginn's code editor: your project's files",
         "Sunna's code editor: your project's files"),
    ],
    "apps/help/getting-started.md": [
        ("it fits in fully: Huginn's look and the menus in the top bar",
         "it fits in fully: Sunna's look and the menus in the top bar"),
    ],
    "apps/help/settings.md": [
        ("**Huginn** takes the realm's colours, with a soft glow round it; **Huginn Plain** is the",
         "**Sunna** takes the realm's colours, with a soft glow round it; **Sunna Plain** is the"),
        ("Tab moves from control to control in every Huginn app and in the dock",
         "Tab moves from control to control in every Sunna app and in the dock"),
    ],
    "apps/help/updates.md": [
        ("Every few hours Huginn looks for updates.",
         "Every few hours Sunna OS looks for updates."),
    ],
    "config/overlay/etc/systemd/system/huginn-live-session.service": [
        ("Description=Sign in to Huginn's session on the installation drive",
         "Description=Sign in to Sunna's session on the installation drive"),
    ],
    "config/overlay/etc/systemd/system/huginn-signin-fallback.service": [
        ("Description=A way in when Huginn's sign-in can't start",
         "Description=A way in when Sunna's sign-in can't start"),
    ],
    "config/overlay/etc/systemd/system/huginn-signin.service": [
        ("Description=Huginn sign-in",
         "Description=Sunna sign-in"),
    ],
    "config/overlay/usr/lib/sysusers.d/huginn-signin.conf": [
        ('"Huginn sign-in screen"',
         '"Sunna sign-in screen"'),
    ],
    "config/overlay/usr/libexec/huginn-system-settings": [
        ('comment "Huginn: phone link"',
         'comment "Sunna: phone link"'),
        ('comment "Huginn: Screen Sharing"',
         'comment "Sunna: Screen Sharing"'),
        ('comment "Huginn: finding printers and phones"',
         'comment "Sunna: finding printers and phones"'),
    ],
    "docs/notes.md": [
        ("# Huginn OS in detail",
         "# Sunna OS in detail"),
        ("Everything about how Huginn OS is made and what was tested, section by section, as the work went.",
         "Everything about how Sunna OS is made (called Huginn OS in earlier entries below) and what was tested, section by section, as the work went."),
    ],
    "third_party/lhdc/README.md": [
        ("Huginn OS ships **no LHDC code**",
         "Sunna OS ships **no LHDC code**"),
        ("- `encoder/`: Huginn's own build shims for the encoder:",
         "- `encoder/`: Sunna's own build shims for the encoder:"),
    ],
}

# Known user-facing hits intentionally NOT edited here (DON'T TOUCH list or compositor prebuilt lock).
SKIPPED_USER_FACING: dict[str, list[tuple[str, str]]] = {
    "apps/huginn_extra.py": [
        ('"Hello from Huginn"', "DON'T TOUCH list (other agent editing); phone ping message (also pinned in phone_test.py:411)"),
    ],
    "apps/huginn_more.py": [
        ("Description=Huginn Backup", "DON'T TOUCH list (other agent editing); backup user systemd unit/timer description"),
    ],
    "docs/backlog.md": [
        ("running Huginn OS on the physical test bench", "DON'T TOUCH list (record)"),
    ],
    "compositor/src/dbus.rs": [
        ("Only Huginn's own programs may use", "compositor/ skipped to avoid invalidating prebuilt/huginn-compositor.for hash"),
        ("Only Huginn's Screen Sharing can start sharing.", "compositor/ skipped to avoid invalidating prebuilt/huginn-compositor.for hash"),
        ("Only Huginn's Settings can change a screen.", "compositor/ skipped to avoid invalidating prebuilt/huginn-compositor.for hash"),
        ("Only Huginn's Settings can change a mouse or touchpad.", "compositor/ skipped to avoid invalidating prebuilt/huginn-compositor.for hash"),
        ('"sleep", "Huginn", "The lock screen comes up', "compositor/ skipped to avoid invalidating prebuilt/huginn-compositor.for hash"),
    ],
    "compositor/src/icc.rs": [
        ("which Huginn can't use for a screen yet", "compositor/ skipped to avoid invalidating prebuilt/huginn-compositor.for hash"),
    ],
    "compositor/Cargo.toml": [
        ("Huginn OS's own Wayland compositor", "compositor/ skipped to avoid invalidating prebuilt/huginn-compositor.for hash"),
    ],
}

# Known binary image assets carrying visible "Huginn" / "Huginn OS" text (not editable by text script).
SKIPPED_ASSETS: list[tuple[str, str]] = [
    ("config/overlay/usr/share/sddm/themes/huginn/preview.png",
     "Legacy SDDM theme preview PNG shows 'Huginn OS' and old raven logo (SDDM no longer installed on new images)"),
    ("apps/shots/*.png",
     "26 legacy Phase 1 screenshots (unused by code, not shipped by build.sh/osupdate; AGENTS.md §8.7 forbids committing screenshots)"),
]

# Explicit unsure hits left unchanged for human review: {rel_path: [(substring, reason), ...]}.
UNSURE_HITS: dict[str, list[tuple[str, str]]] = {
    "apps/huginn_vscode.py": [
        ('"huginn.keymap", "Keys", "choice", "Huginn"',
         "keymap option value 'Huginn' is both UI label and stored setting (pinned in code_round8_test.py:286); split label ('Sunna' vs 'Forge') from stored value"),
    ],
    "apps/qml/Code.qml": [
        ('Seg { text: "Huginn"; on: Backend.options.keymap === "Huginn"',
         "UI button label coupled to huginn.keymap='Huginn' setting; decide whether label should be 'Sunna' or 'Forge'"),
    ],
    "apps/huginn_sync.py": [
        ("copy it from Huginn on the other device.",
         "pairing key can come from Settings › Sync on another Sunna OS PC or from the Huginn browser (SetSync.qml:59 names both)"),
        ("Nextcloud/Huginn",
         "demo sync folder path in Settings › Sync preview (may refer to Huginn browser's Bifröst sync folder)"),
    ],
    "apps/huginn_sessiond.py": [
        ("3 updates, including Huginn 1.4.",
         "demo notification text; could refer to the Huginn browser v1.4 or the OS"),
    ],
    "shell/huginn_system.py": [
        ("3 updates, including Huginn 1.4.",
         "demo notification text; could refer to the Huginn browser v1.4 or the OS"),
    ],
    "apps/huginn_mail.py": [
        ("PRODID:-//Huginn//Mail//EN",
         "iCalendar PRODID in outgoing invites/replies (protocol metadata visible in raw .ics files)"),
        ('"User-Agent": "HuginnMail/1.0"', "HTTP User-Agent header"),
    ],
    "apps/huginn_more.py": [
        ('"User-Agent": "HuginnWeather/1.0"', "HTTP User-Agent header (file also on DON'T TOUCH list)"),
    ],
    "apps/huginn_osupdate.py": [
        ('"User-Agent": "Huginn-OS-Update"', "HTTP User-Agent header (file also on DON'T TOUCH list)"),
    ],
    "apps/huginn_accounts.py": [
        ('"User-Agent": "Huginn-OS-Online-Accounts"', "HTTP User-Agent header (dd8bf88 kept user agents; 5679dee updated two with repo URLs)"),
    ],
    "apps/huginn_ai.py": [
        ('"User-Agent": "Huginn-OS"', "HTTP User-Agent header"),
    ],
    "apps/huginn_extensions.py": [
        ('"User-Agent": "HuginnCode/1 (extensions)"', "HTTP User-Agent header"),
    ],
    "apps/huginn_features.py": [
        ('"User-Agent": "Huginn-Code"', "HTTP User-Agent header"),
    ],
    "apps/huginn_gamemode.py": [
        ('"User-Agent": "Huginn-Game-Mode"', "HTTP User-Agent header"),
    ],
    "apps/huginn_games.py": [
        ('"User-Agent": "Huginn-Games"', "HTTP User-Agent header"),
    ],
    "apps/forge_core/godot.py": [
        ('"User-Agent": "Huginn-Godot-Manager"', "HTTP User-Agent header"),
    ],
    "apps/huginn_storefront.py": [
        ('"User-Agent": "Huginn-App-Store"', "HTTP User-Agent header"),
    ],
    "apps/huginn_updates.py": [
        ('"User-Agent": "Huginn-OS-Software-Update"', "HTTP User-Agent header"),
    ],
    "scripts/build.sh": [
        ("die \"Huginn's Qt parts", "developer ISO build script error/warning message"),
        ("die \"Huginn's compositor", "developer ISO build script error/warning message"),
        ("die \"Huginn's pointers", "developer ISO build script error/warning message"),
        ("warn \"Huginn", "developer ISO build script error/warning message"),
        ("warn \"Other apps' icons could not be put on Huginn's glass", "developer ISO build script warning message"),
    ],
}

HUGINN_RE = re.compile(r"huginn", re.IGNORECASE)


def iter_repo_files(root: Path) -> list[str]:
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for fn in sorted(filenames):
            full = Path(dirpath) / fn
            rel = full.relative_to(root).as_posix()
            if rel == "scripts/rebrand_audit.py":
                continue
            if rel.startswith(SKIP_PREFIXES):
                continue
            if full.suffix.lower() in BINARY_EXTS:
                continue
            found.append(rel)
    return found


def classify_line(rel: str, line: str) -> tuple[str, str]:
    """Return (category, note) for a line containing 'huginn'."""
    for old, new in REPLACEMENTS.get(rel, []):
        if old in line:
            return ("user-facing", f"{old!r} -> {new!r}")
    for sub, reason in SKIPPED_USER_FACING.get(rel, []):
        if sub in line:
            return ("skipped", reason)
    for sub, reason in UNSURE_HITS.get(rel, []):
        if sub in line:
            return ("unsure", reason)
    return ("internal", "")


def scan(root: Path) -> dict[str, list[tuple[str, int, str, str]]]:
    buckets: dict[str, list[tuple[str, int, str, str]]] = {
        "user-facing": [],
        "skipped": [],
        "unsure": [],
        "internal": [],
    }
    for rel in iter_repo_files(root):
        path = root / rel
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if not HUGINN_RE.search(text):
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            if not HUGINN_RE.search(line):
                continue
            cat, note = classify_line(rel, line)
            buckets[cat].append((rel, lineno, line.strip(), note))
    return buckets


def apply_replacements(root: Path) -> tuple[int, int]:
    files_changed = 0
    replacements_made = 0
    for rel, pairs in REPLACEMENTS.items():
        if rel in DONT_TOUCH or rel.startswith(".github/workflows/"):
            raise RuntimeError(f"Refusing to edit protected path: {rel}")
        path = root / rel
        if not path.is_file():
            raise FileNotFoundError(f"Expected file not found: {rel}")
        orig = path.read_text(encoding="utf-8")
        updated = orig
        file_hits = 0
        for old, new in pairs:
            count = updated.count(old)
            if count > 0:
                updated = updated.replace(old, new)
                file_hits += count
            elif new in updated:
                continue
            else:
                raise RuntimeError(f"Pattern not found in {rel}: {old!r}")
        if updated != orig:
            path.write_text(updated, encoding="utf-8", newline="\n")
            files_changed += 1
            replacements_made += file_hits
            print(f"UPDATED {rel} ({file_hits} replacement{'s' if file_hits != 1 else ''})")
    return files_changed, replacements_made


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit and apply Sunna OS user-facing rebrand edits.")
    parser.add_argument("--apply", action="store_true", help="Apply explicit user-facing replacements.")
    parser.add_argument("--all", action="store_true", help="Also print every internal hit with file:line.")
    args = parser.parse_args(argv)

    if args.apply:
        files_changed, count = apply_replacements(ROOT)
        print(f"\nApplied {count} replacements across {files_changed} files.")

    buckets = scan(ROOT)
    for cat in ("user-facing", "skipped", "unsure"):
        rows = buckets[cat]
        print(f"\n=== {cat.upper()} ({len(rows)}) ===")
        for rel, ln, text, note in rows:
            print(f"  [{cat}] {rel}:{ln}: {text[:140]}")
            if note:
                print(f"      -> {note}")

    print(f"\n=== SKIPPED BINARY ASSETS ({len(SKIPPED_ASSETS)}) ===")
    for path_desc, reason in SKIPPED_ASSETS:
        print(f"  [skipped-asset] {path_desc}: {reason}")

    internal = buckets["internal"]
    print(f"\n=== INTERNAL ({len(internal)}) ===")
    if args.all:
        for rel, ln, text, _ in internal:
            print(f"  [internal] {rel}:{ln}: {text[:140]}")
    else:
        print("  (pass --all to print every internal file:line hit)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
