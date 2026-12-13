#!/usr/bin/env python3
"""Every name QML asks the theme for exists (Theme.t.<name>). QML says nothing about a name that isn't there: the
binding is undefined, so a background turns white or a font falls back. Two pages had done that for months.

The names come from the theme itself (huginn_shell.Theme), as an app has it and as the shell has it, in light and in
dark, with and without high contrast, Reduce Transparency and Reduce Motion: a name must be there in all of them.
Usage: theme_names_test.py <repo root>   (not as root)"""
import os
import re
import sys
import tempfile
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("not as root")
SRC = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
home = tempfile.mkdtemp(prefix="theme-names-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/c", XDG_DATA_HOME=home + "/d", XDG_STATE_HOME=home + "/s", XDG_CACHE_HOME=home + "/k",
                  QT_QPA_PLATFORM="offscreen")
sys.path.insert(0, str(SRC / "shell"))
from PySide6.QtCore import QCoreApplication  # noqa: E402

import huginn_shell  # noqa: E402

qt = QCoreApplication([])
EASE = ("contrast", "reduceTransparency", "reduceMotion")


def names(app: str) -> set:
    """What the theme has whatever the settings."""
    every = []
    for dark in (False, True):
        for on in ((), *((e,) for e in EASE), EASE):
            _tokens, settings, theme = huginn_shell.make_theme(dark, not dark, "", persist=False, app=app)
            for e in on:
                settings.override(e, "true")
            settings.changed.emit()
            assert all(theme.values[e] for e, k in zip(("contrast", "solid", "still"), EASE, strict=True) if k in on), "the settings reached the theme"
            every.append(set(theme.values))
    return set.intersection(*every)


def asked(folder: Path):
    """(file, line number, name) of every Theme.t.<name> in a folder's QML, comments left out."""
    for f in sorted(folder.glob("*.qml")):
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            for name in re.findall(r"\bTheme\.t\.(\w+)", re.sub(r"(^|\s)//.*", "", line)):
                yield f.relative_to(SRC), n, name


bad, seen = [], 0
for folder, app in ((SRC / "apps/qml", "files"), (SRC / "shell/qml", "")):
    have = names(app)
    for f, n, name in asked(folder):
        seen += 1
        if name not in have:
            bad.append(f"{f}:{n}: Theme.t.{name} doesn't exist")
assert seen > 3000, f"the QML was read ({seen} names)"
assert not bad, "\n" + "\n".join(bad)
print(f"ok   all {seen} uses of Theme.t in the apps' and the shell's QML name something the theme has")
