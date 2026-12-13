#!/usr/bin/env python3
"""Huginn's look for everyone else's apps: the realm's colours, and dark or light, for Qt apps (Huginn's own Qt
look, qt/: its platform theme and widget style; and a colour scheme for apps from the App Store built on KDE's
libraries) and for GTK apps (Huginn's own GTK 3 theme in the realm's colours, libadwaita's named colours).

The shell calls apply() when it starts and whenever the realm, dark or contrast changes; the colours themselves are
generated from the design tokens at build time (tokens/gen_theme.py) into:

    /usr/share/huginn-os/qt/Huginn<Realm><Mode>.conf           Huginn's Qt look (QT_QPA_PLATFORMTHEME=huginn)
    /usr/share/color-schemes/Huginn<Realm><Mode>.colors
    /usr/share/huginn-os/gtk/Huginn<Realm><Mode>.css           libadwaita (GTK 4)
    /usr/share/huginn-os/gtk/Huginn<Realm><Mode>-gtk3.css      Huginn's GTK 3 theme (/usr/share/themes/Huginn)

Per user it writes ~/.config/huginn/qt.conf (Qt apps' colours, dark or light, icon theme and fonts: open apps
follow it at once), the colour scheme into kdeglobals (for apps built on KDE's libraries, from the App Store),
~/.config/gtk-3.0 and gtk-4.0 (colors.css, a gtk.css that imports it, settings.ini) and GNOME's interface settings,
which GTK reads on Wayland. A gtk.css the user wrote themselves is left alone.

    python3 huginn_look.py                 apply the look from ~/.config/huginn-shell/settings.json
    python3 huginn_look.py aurora --dark   apply a given realm
"""
import argparse
import configparser
import contextlib
import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import huginn_store

CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
STATE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "huginn" / "look"
SHARE = Path(os.environ.get("HUGINN_LOOK_SHARE") or "/usr/share")
MARK = "/* Sunna OS: written by huginn_look.py. Delete this line to keep your own changes. */"

_APPLY_LOCK = threading.Lock()
_FILE_LOCKS_GUARD = threading.Lock()
_FILE_LOCKS = {}


@contextlib.contextmanager
def _lock_file(path: Path):
    """Serialize read-modify-write on `path` both across threads in this process and across processes."""
    real = Path(os.path.realpath(path))
    with _FILE_LOCKS_GUARD:
        tlock = _FILE_LOCKS.get(real)
        if tlock is None:
            tlock = threading.Lock()
            _FILE_LOCKS[real] = tlock
    with tlock, huginn_store.locked(real):
        yield real


def name_for(realm: str, dark: bool) -> str:
    return f"Huginn{realm.title()}{'Dark' if dark else 'Light'}"


def read_settings() -> tuple:
    try:
        s = json.loads((CONFIG / "huginn-shell" / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        s = {}
    return s.get("realm", "aurora"), s.get("dark", "true") == "true", s.get("contrast", "false") == "true"


def _write(path: Path, text: str, *, lock: bool = True) -> bool:
    """Write `text` through huginn_store, preserving permissions and following symlinks. Raises OSError on failure."""
    ctx = _lock_file(path) if lock else contextlib.nullcontext(Path(os.path.realpath(path)))
    with ctx as real:
        try:
            if real.exists() and real.read_text(encoding="utf-8") == text:
                return False
        except FileNotFoundError:
            pass
        huginn_store.write_text(path, text, mode=None, preserve_mode=True, follow_symlink=True)
        return True


def _copy_tree(src: Path, dst: Path) -> None:
    """A copy kept up to date (only what's newer is copied), written safely through huginn_store."""
    if not src.exists():
        return
    for f in sorted(src.rglob("*")):
        if f.is_file():
            to = dst / f.relative_to(src)
            if not to.exists() or to.stat().st_mtime < f.stat().st_mtime:
                huginn_store.copy_file(f, to, preserve_mode=True, preserve_times=True, verify=False)


def _ours(path: Path) -> bool:
    """A file Huginn may write: not there yet, or written by Huginn (its first line)."""
    try:
        return not path.exists() or path.read_text(encoding="utf-8").startswith(MARK)
    except OSError:
        return False


def _read_ini_key(path: Path, section: str, key: str, fallback: str = "") -> str:
    """Read one key from an INI/KConfig file without rejecting comments, bare keys or nested KDE groups."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return fallback
    cur = None
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            cur = stripped[1:-1]
        elif cur == section and "=" in line and not stripped.startswith(("#", ";")):
            k, v = line.split("=", 1)
            if k.strip() == key:
                return v.strip()
    return fallback


def _patch_ini_text(existing: str, *, updates: dict = None, replace_sections: dict = None, defaults: dict = None) -> str:
    """Update only Sunna OS's sections/keys in an INI/KConfig text, keeping everything else verbatim: comments, blank
    lines, bare keys before the first section, nested KDE [Group][Subgroup] headers, other sections and other keys."""
    updates = updates or {}
    replace_sections = replace_sections or {}
    defaults = defaults or {}

    blocks = []
    cur_name, cur_lines = None, []
    for line in existing.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if cur_name is not None or cur_lines:
                blocks.append([cur_name, cur_lines])
            cur_name, cur_lines = stripped[1:-1], [line]
        else:
            cur_lines.append(line)
    if cur_name is not None or cur_lines:
        blocks.append([cur_name, cur_lines])

    def _trailing_blanks(lines: list) -> int:
        n = 0
        while len(lines) - n > 1 and not lines[-1 - n].strip():
            n += 1
        return n

    def _append_block(sec_name: str, items: dict) -> None:
        if blocks and blocks[-1][1] and blocks[-1][1][-1].strip():
            blocks[-1][1].append("")
        blocks.append([sec_name, [f"[{sec_name}]"] + [f"{k}={v}" for k, v in items.items()]])

    # 1. Replace full colour-scheme sections in place (leaving untouched sections and comments alone)
    if replace_sections:
        seen_replaced = set()
        kept_blocks = []
        for name, lines in blocks:
            if name in replace_sections:
                if name in seen_replaced:
                    continue
                seen_replaced.add(name)
                trail = _trailing_blanks(lines)
                new_lines = [lines[0]] + [f"{k}={v}" for k, v in replace_sections[name].items()] + ([""] * trail)
                kept_blocks.append([name, new_lines])
            else:
                kept_blocks.append([name, lines])
        blocks = kept_blocks
        for name, items in replace_sections.items():
            if name not in seen_replaced:
                _append_block(name, items)

    # 2. Patch specific keys (updates always set; defaults only set when missing or empty)
    all_secs = list(dict.fromkeys([*updates.keys(), *defaults.keys()]))
    for sec in all_secs:
        upd = dict(updates.get(sec, {}))
        dfl = dict(defaults.get(sec, {}))
        idx = next((i for i, b in enumerate(blocks) if b[0] == sec), -1)
        if idx < 0:
            merged = {**dfl, **upd}
            if merged:
                _append_block(sec, merged)
            continue
        lines = blocks[idx][1]
        out = [lines[0]]
        handled = set()
        for line in lines[1:]:
            stripped = line.strip()
            if not stripped or stripped.startswith(("#", ";")) or "=" not in line:
                out.append(line)
                continue
            raw_k, raw_v = line.split("=", 1)
            k = raw_k.strip()
            if k in upd:
                if k not in handled:
                    out.append(f"{k}={upd[k]}")
                    handled.add(k)
            elif k in dfl:
                if k not in handled:
                    out.append(line if raw_v.strip() else f"{k}={dfl[k]}")
                    handled.add(k)
            else:
                out.append(line)
        missing = [f"{k}={v}" for k, v in upd.items() if k not in handled]
        missing += [f"{k}={v}" for k, v in dfl.items() if k not in handled and k not in upd]
        if missing:
            trail = _trailing_blanks(out)
            pos = len(out) - trail
            out[pos:pos] = missing
        blocks[idx][1] = out

    out_lines = [ln for _name, blines in blocks for ln in blines]
    text = "\n".join(out_lines)
    return (text + "\n") if text else ""


def _ini(path: Path, values: dict, section: str = "Settings") -> bool:
    """Update `values` in `section` of an INI file safely via huginn_store, preserving everything else, mode and links."""
    with _lock_file(path) as real:
        try:
            existing = real.read_text(encoding="utf-8")
        except FileNotFoundError:
            existing = ""
        updated = _patch_ini_text(existing, updates={section: values})
        if updated == existing and real.exists():
            return False
        huginn_store.write_text(path, updated, mode=None, preserve_mode=True, follow_symlink=True)
        return True


QT_FONT = "Inter Variable,10"
KDE_FONTS = {"font": "Inter Variable,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1", "menuFont": "Inter Variable,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1",
             "toolBarFont": "Inter Variable,9,-1,5,400,0,0,0,0,0,0,0,0,0,0,1",
             "smallestReadableFont": "Inter Variable,8,-1,5,400,0,0,0,0,0,0,0,0,0,0,1",
             "fixed": "JetBrains Mono,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1"}
QT_FIXED = "JetBrains Mono,10"
QT_MARK = "; Sunna OS: written by huginn_look.py (Qt apps' look: Sunna's own, qt/). It is written again when the look changes."


def icon_theme() -> str:
    """The icon theme chosen (Settings › Appearance keeps it in kdeglobals' [Icons], which apps built on KDE's
    libraries also read), else the system's, else Huginn's."""
    for f in (CONFIG / "kdeglobals", Path("/etc/xdg/kdeglobals")):
        try:
            in_icons = False
            for line in f.read_text(encoding="utf-8").splitlines():
                t = line.strip()
                if t.startswith("["):
                    in_icons = t == "[Icons]"
                elif in_icons and t.startswith("Theme="):
                    return t.split("=", 1)[1].strip() or "Huginn"
        except OSError:
            continue
    return "Huginn"


def write_qt(realm: str = "", dark=None, icons: str = "") -> bool:
    """Qt apps' look (Huginn's platform theme, qt/theme, reads it and open apps follow it at once): the realm's
    colours in dark or light, the icon theme and Huginn's fonts, in ~/.config/huginn/qt.conf. Menu bars go to the
    top bar unless [Menus] top_bar=false was set there by hand (that stays). True when it changed."""
    if not realm or dark is None:
        mine_realm, mine_dark, _ = read_settings()
        realm, dark = realm or mine_realm, mine_dark if dark is None else dark
    path = CONFIG / "huginn" / "qt.conf"
    colours = ""
    try:
        text = (SHARE / "huginn-os" / "qt" / f"{name_for(realm, dark)}.conf").read_text(encoding="utf-8")
        colours = text[text.index("[Colours]"):].strip() + "\n"
    except (OSError, ValueError):
        pass                                                    # (the theme's own: Aurora dark)
    with _lock_file(path) as real:
        top_bar = "true"
        existing = None
        try:
            existing = real.read_text(encoding="utf-8")
            if "[Menus]" in existing and "top_bar=false" in existing.replace(" ", "").split("[Menus]", 1)[1].split("[", 1)[0]:
                top_bar = "false"
        except FileNotFoundError:
            pass
        text = (f"{QT_MARK}\n[Look]\nscheme={'dark' if dark else 'light'}\nicons={icons or icon_theme()}\n"
                f"font={QT_FONT}\nfixed={QT_FIXED}\n\n[Menus]\ntop_bar={top_bar}\n\n{colours}")
        if existing == text:
            return False
        huginn_store.write_text(path, text, mode=None, preserve_mode=True, follow_symlink=True)
        return True


def _apply_colours(scheme: Path, name: str) -> bool:
    """A KDE colour scheme into ~/.config/kdeglobals, as plasma-apply-colorscheme does: its [Colors:*] groups (and
    the rest it carries) replace those in kdeglobals, keeping every other section, key, comment, permission and link."""
    src = configparser.ConfigParser(strict=False, interpolation=None)
    src.optionxform = str
    src.read_string(scheme.read_text(encoding="utf-8"))
    replace_sections = {}
    for section in src.sections():
        if section == "ColorEffects:Disabled" or section.startswith(("Colors:", "ColorEffects:", "WM")):
            replace_sections[section] = dict(src.items(section))
    kdeglobals = CONFIG / "kdeglobals"
    with _lock_file(kdeglobals) as real:
        try:
            existing = real.read_text(encoding="utf-8")
        except FileNotFoundError:
            existing = ""
        # App Store Qt apps (KDE's Flatpak runtime) see only this file, not /etc/xdg's: Huginn's widget style (put where
        # they find it: build.sh, the org.kde.KStyle.Huginn extension) and Huginn's fonts, unless fonts were chosen here
        updated = _patch_ini_text(
            existing,
            updates={"General": {"ColorScheme": name}, "KDE": {"widgetStyle": "Huginn"}},
            replace_sections=replace_sections,
            defaults={"General": KDE_FONTS},
        )
        if updated == existing and real.exists():
            return False
        huginn_store.write_text(kdeglobals, updated, mode=None, preserve_mode=True, follow_symlink=True)
        return True


def _run(cmd: list) -> None:
    if shutil.which(cmd[0]):
        env = dict(os.environ)
        if not env.get("WAYLAND_DISPLAY") and not env.get("DISPLAY"):
            env["QT_QPA_PLATFORM"] = "offscreen"                 # (KDE's tools want a screen, even with nothing to show)
        try:
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20, env=env)
        except (OSError, subprocess.SubprocessError):
            pass


def _update_default_cursor(want: str, only_if_in) -> bool:
    """Update Inherits= in ~/.icons/default/index.theme safely if it currently points to one of `only_if_in`."""
    default = Path.home() / ".icons" / "default" / "index.theme"
    if not default.exists():
        return False
    with _lock_file(default) as real:
        if not real.exists():
            return False
        existing = real.read_text(encoding="utf-8")
        cur = _read_ini_key(real, "Icon Theme", "Inherits", "")
        if cur not in only_if_in or cur == want:
            return False
        updated = _patch_ini_text(existing, updates={"Icon Theme": {"Inherits": want}})
        if updated == existing:
            return False
        huginn_store.write_text(default, updated, mode=None, preserve_mode=True, follow_symlink=True)
        return True


OLD_POINTERS = ("", "breeze_cursors", "Breeze_Light", "Oxygen_Black", "Oxygen_White", "Oxygen_Blue", "Oxygen_Yellow", "Oxygen_Zion")


def _huginn_pointers() -> None:
    """Huginn's own pointers, once, for anyone still on KDE's (Breeze's were the default, so they count as never
    chosen; Oxygen's only once they're gone): the compositor and Qt read kcminputrc, GTK its settings, X11 apps
    ~/.icons/default. Any other theme chosen in Settings stays."""
    kin = CONFIG / "kcminputrc"
    now = _read_ini_key(kin, "Mouse", "cursorTheme", "")
    if now not in OLD_POINTERS or not (SHARE / "icons" / "Huginn" / "cursors" / "default").exists():
        return
    if now.startswith("Oxygen") and (SHARE / "icons" / now / "cursors").is_dir():
        return                                                  # (still there and never the default: a choice)
    _ini(kin, {"cursorTheme": "Huginn"}, "Mouse")
    for version in ("gtk-3.0", "gtk-4.0"):
        if (CONFIG / version / "settings.ini").exists():
            _ini(CONFIG / version / "settings.ini", {"gtk-cursor-theme-name": "Huginn"})
    _run(["gsettings", "set", "org.gnome.desktop.interface", "cursor-theme", "Huginn"])
    _update_default_cursor("Huginn", {old for old in OLD_POINTERS if old})


POINTER_THEMES = {"aurora": "Huginn", "bifrost": "Huginn-Bifrost", "muspelheim": "Huginn-Muspelheim", "niflheim": "Huginn-Niflheim"}
# the same pointers with an ordinary outline and no glow (Settings › Appearance › Pointer: Huginn Plain)
PLAIN_POINTER_THEMES = {realm: theme + "-Plain" for realm, theme in POINTER_THEMES.items()}


def pointer_theme_for(realm: str, plain: bool = False) -> str:
    """Huginn's pointers in a realm's colours (Aurora's are "Huginn"; plain ones "Huginn-Plain"…), when they're there."""
    for want in ((PLAIN_POINTER_THEMES.get(realm, "Huginn-Plain"), "Huginn-Plain") if plain else ()) + (POINTER_THEMES.get(realm, "Huginn"),):
        if (SHARE / "icons" / want / "cursors" / "default").exists():
            return want
    return "Huginn"


def is_huginn_pointers(theme: str) -> bool:
    return theme == "Huginn" or theme in POINTER_THEMES.values() or theme in PLAIN_POINTER_THEMES.values()


def is_plain_pointers(theme: str) -> bool:
    return theme in PLAIN_POINTER_THEMES.values()


def _realm_pointers(realm: str) -> bool:
    """Huginn's pointers follow the realm: when the pointer theme is Huginn's (any realm's), it becomes this realm's
    (the compositor, Qt, GTK and X11 apps' default), plain ones staying plain. Any other theme chosen in Settings stays.
    True when it changed."""
    kin = CONFIG / "kcminputrc"
    now = _read_ini_key(kin, "Mouse", "cursorTheme", "Huginn") or "Huginn"
    want = pointer_theme_for(realm, is_plain_pointers(now))
    if not is_huginn_pointers(now) or now == want:
        return False
    _ini(kin, {"cursorTheme": want}, "Mouse")
    for version in ("gtk-3.0", "gtk-4.0"):
        if (CONFIG / version / "settings.ini").exists():
            _ini(CONFIG / version / "settings.ini", {"gtk-cursor-theme-name": want})
    _run(["gsettings", "set", "org.gnome.desktop.interface", "cursor-theme", want])
    _update_default_cursor(want, {*POINTER_THEMES.values(), *PLAIN_POINTER_THEMES.values()})
    _run(["gdbus", "call", "--session", "--dest", "org.huginn.Compositor", "--object-path", "/org/huginn/Compositor",
          "--method", "org.huginn.Compositor.ReloadAccess"])          # (Huginn's compositor draws the new ones at once)
    return True


def apply(realm: str, dark: bool, contrast: bool = False, force: bool = False) -> bool:
    """Put the realm's look in place for this user. Serialized across threads and processes so two changes cannot mix.
    Returns False when it was already in place. Raises OSError (and logs to stderr) if saving settings fails."""
    name = name_for(realm, dark)
    stamp = f"{name} contrast={contrast} gtk=huginn qt=huginn kstyle=huginn pointers=huginn"  # (a new part of the look: in place once more)
    with _APPLY_LOCK, huginn_store.locked(STATE.with_name("apply")):
        try:
            changed = write_qt(realm, dark)                             # (each time: cheap, and only written when it changed)
            changed = _realm_pointers(realm) or changed
            if not force:
                try:
                    if STATE.read_text(encoding="utf-8").strip() == stamp:
                        return changed
                except OSError:
                    pass
            if (SHARE / "color-schemes" / f"{name}.colors").exists():
                # (for apps built on KDE's libraries, from the App Store: they read their colours from kdeglobals, and are told
                # it changed the way they listen for it, so the ones open take the new colours at once)
                _apply_colours(SHARE / "color-schemes" / f"{name}.colors", name)
                for kind in ("0", "2"):                                 # the palette; the style
                    _run(["dbus-send", "--session", "--type=signal", "/KGlobalSettings", "org.kde.KGlobalSettings.notifyChange",
                          f"int32:{kind}", "int32:0"])
            # GTK 3: Huginn's own theme (Adwaita's shapes) in the realm's colours; GTK 4: libadwaita's named colours
            _copy_tree(SHARE / "themes" / "Huginn", DATA / "themes" / "Huginn")   # (App Store apps see this copy, not /usr/share)
            gtk = SHARE / "huginn-os" / "gtk"
            three, adw = gtk / f"{name}-gtk3.css", gtk / f"{name}.css"
            theme = "HighContrast" if contrast else "Huginn"
            for version, source, named in (("gtk-3.0", three, theme), ("gtk-4.0", adw, "HighContrast" if contrast else "Default")):
                if not source.exists():
                    continue
                folder = CONFIG / version
                _write(folder / "colors.css", source.read_text(encoding="utf-8"))
                if _ours(folder / "gtk.css"):
                    _write(folder / "gtk.css", f"{MARK}\n@import 'colors.css';\n")
                _ini(folder / "settings.ini", {"gtk-theme-name": named, "gtk-application-prefer-dark-theme": "true" if dark else "false",
                                               "gtk-font-name": "Inter Variable 10"})
            _huginn_pointers()
            _realm_pointers(realm)
            # GTK on Wayland reads GNOME's interface settings (dconf) rather than settings.ini
            iface = "org.gnome.desktop.interface"
            _run(["gsettings", "set", iface, "gtk-theme", theme])
            _run(["gsettings", "set", iface, "color-scheme", "prefer-dark" if dark else "prefer-light"])
            _run(["gsettings", "set", iface, "font-name", "Inter Variable 10"])
            _write(STATE, stamp + "\n")
            return True
        except (OSError, configparser.Error) as err:
            print(f"Sunna OS couldn't save theme settings for {name}: {getattr(err, 'strerror', None) or err}", file=sys.stderr)
            raise


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("realm", nargs="?", help="aurora, bifrost, muspelheim or niflheim (default: the user's)")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dark", action="store_true")
    mode.add_argument("--light", action="store_true")
    ap.add_argument("--force", action="store_true", help="even if it is in place already")
    args = ap.parse_args()
    realm, dark, contrast = read_settings()
    if args.realm:
        realm = args.realm
    if args.dark or args.light:
        dark = args.dark
    try:
        changed = apply(realm, dark, contrast, force=args.force)
    except (OSError, configparser.Error) as err:
        print(f"Couldn't apply {name_for(realm, dark)}: {getattr(err, 'strerror', None) or err}", file=sys.stderr)
        return 1
    print(("Applied " if changed else "Already in place: ") + name_for(realm, dark))
    return 0


if __name__ == "__main__":
    sys.exit(main())
