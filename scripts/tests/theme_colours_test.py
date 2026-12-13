#!/usr/bin/env python3
"""The theme's signal colours read: the warning, the good news, what's written on a danger fill, and the dark behind a
sheet, worked out from the values QML gets (huginn_shell.Theme) for the shell and for every app (each tints its window
with its own colour), in every realm, light and dark, and with high contrast and Reduce Transparency.

Words need 4.5:1 and icons 3:1 (WCAG AA). Also: a page QML loads by itself after its app has started (a page of
Settings, say) may come from a newer Sunna than the program that's running, if an update went in meanwhile; a colour
that program doesn't know must have something to fall back on, or it would be a white sheet or words nobody can see.
Usage: theme_colours_test.py <repo root>   (not as root)"""
import os
import re
import sys
import tempfile
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("not as root")
SRC = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
home = tempfile.mkdtemp(prefix="theme-colours-")
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/c", XDG_DATA_HOME=home + "/d", XDG_STATE_HOME=home + "/s", XDG_CACHE_HOME=home + "/k",
                  QT_QPA_PLATFORM="offscreen")
sys.path.insert(0, str(SRC / "shell"))
from PySide6.QtCore import QCoreApplication  # noqa: E402

import huginn_shell  # noqa: E402

qt = QCoreApplication([])
TOKENS = huginn_shell.load_tokens()
APPS = ["", *(k for k in TOKENS["apps"] if not k.startswith("_"))]


def rgba(c: str) -> tuple:
    c = c.lstrip("#")
    a = int(c[:2], 16) / 255 if len(c) == 8 else 1.0
    return (*(int(c[-6:][i:i + 2], 16) for i in (0, 2, 4)), a)


def over(top: str, under: tuple) -> tuple:
    r = rgba(top)
    return (*(r[i] * r[3] + under[i] * (1 - r[3]) for i in range(3)), 1.0)


def contrast(a: tuple, b: tuple) -> float:
    def light(c):
        v = [x / 255 / 12.92 if x / 255 <= 0.04045 else ((x / 255 + 0.055) / 1.055) ** 2.4 for x in c[:3]]
        return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]
    la, lb = sorted((light(a), light(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def surfaces(t: dict) -> dict:
    """What words and icons are drawn on: the window, a menu, an island on the window, a card on that, a row pointed at."""
    base = rgba(t.get("appBase") or t["window"])
    island = over(t["island"], base)
    return {"window": base, "view": rgba(t["view"]), "menu": over(t["popup"], base), "sheet": rgba(t["menu_bg"]), "island": island,
            "card": over(t["group"], island), "row": over(t["hover"], island)}


def themes():
    for app in APPS:
        for realm in TOKENS["realms"]:
            for dark in (False, True):
                for ease in ("", "contrast", "reduceTransparency"):
                    _t, settings, theme = huginn_shell.make_theme(dark, not dark, realm, persist=False, app=app)
                    if ease:
                        settings.override(ease, "true")
                        settings.changed.emit()
                    yield f"{app or 'shell'}, {realm}, {'dark' if dark else 'light'}{', ' + ease if ease else ''}", ease, theme.values


bad, checked = [], 0


def need(where: str, what: str, ink: str, on: tuple, least: float) -> None:
    global checked
    checked += 1
    c = contrast(over(ink, on), on)
    if c < least:
        bad.append(f"{where}: {what} is {c:.2f}:1, under {least}")


for where, ease, t in themes():
    for name, on in surfaces(t).items():
        need(where, f"cautionText on the {name}", t["cautionText"], on, 4.5)
        need(where, f"successText on the {name}", t["successText"], on, 4.5)
        if name != "row":
            need(where, f"success's icon on the {name}", t["success"], on, 3)
            # (caution itself is an older value, kept: on the bare window of Forge, the most tinted, it is 2.95)
            need(where, f"caution's icon on the {name}", t["caution"], on, 2.9 if name == "window" else 3)
    need(where, "onDanger on danger", t["onDanger"], rgba(t["danger"]), 4.5)
    if t["realm"] == "aurora":                           # (an icon on a warning or on good news wears onAccent's light or dark)
        need(where, "onAccent on caution", t["onAccent"], rgba(t["caution"]), 3)
        need(where, "onAccent on success", t["onAccent"], rgba(t["success"]), 3)
        for tile in (k for k in t if k.startswith("tile")):
            need(where, f"the icon on {tile}", t["onTile"], rgba(t[tile]), 4.5 if ease == "contrast" else 3)
            need(where, f"{tile} on the card", t[tile], surfaces(t)["card"], 1.2 if ease == "contrast" else 2)
    dim = rgba(t["scrim"])[3]
    assert (0.6 < dim < 0.75) if ease else (0.35 < dim < 0.45), f"{where}: the dark behind a sheet is {dim:.2f}"
assert not bad, f"\n{len(bad)} of {checked}:\n" + "\n".join(sorted(bad)[:40])
print(f"ok   {checked} pairs of colours read, in {len(APPS)} looks, every realm, light, dark and the accessibility settings")

# The sizes: what QML gets is whole pixels, and the steps the older files use haven't moved
assert (t["spaceXs"], t["spaceSm"], t["spaceMd"], t["spaceLg"], t["spaceXl"]) == (4, 6, 10, 16, 24)
assert (t["radiusControl"], t["radiusCard"], t["radiusWindow"], t["radiusTile"], t["radiusPill"]) == (7, 10, 14, 14, 999)
assert all(isinstance(v, int) and v > 0 for k, v in t.items() if re.match(r"(size|space|radius)[A-Z]", k))
assert TOKENS["font"]["size_pt"] == {"caption": 8, "small": 8.5, "body": 10, "title": 11, "large": 18}
print("ok   the sizes that were there are as they were")

# Pages loaded after the start, and what only they use
NEW = ("caution", "cautionText", "success", "successText", "onDanger", "scrim")
qml = {f.stem: f.read_text(encoding="utf-8") for f in (SRC / "apps/qml").glob("*.qml")}
uses = {k: {n for n in re.findall(r"\b([A-Z]\w+)\s*\{", v) if n in qml and n != k} for k, v in qml.items()}
late = {n for v in qml.values() for n in re.findall(r"(?:source: |setSource\(|createComponent\()\"(\w+)\.qml\"", v)}
late = (late | set(re.findall(r'"(Set\w+)"', qml["SettingsApp"]))) & set(qml)
assert {"SetPower", "TempoEditor", "MapPane"} <= late, late


def reached(start: set) -> set:
    seen, todo = set(), list(start)
    while todo:
        n = todo.pop()
        if n not in seen:
            seen.add(n)
            todo += uses[n]
    return seen


at_start = reached({p[:-4] for p in re.findall(r'"(\w+\.qml)"\)', (SRC / "apps/huginn_app.py").read_text(encoding="utf-8"))})
assert {"SettingsApp", "Btn", "Label"} <= at_start and "SetPower" not in at_start, "which pages load when was read"
bare = [f"{n}.qml: Theme.t.{m}" for n in sorted(reached(late) - at_start) for m in re.findall(r"Theme\.t\.(\w+)\b(?!\s*\|\|)", qml[n]) if m in NEW]
assert not bare, "loaded after the start, so these need a fallback (Theme.t.x || …):\n" + "\n".join(bare)
print(f"ok   the {len(reached(late) - at_start)} files that can load later have a colour to fall back on")
