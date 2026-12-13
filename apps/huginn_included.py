"""Huginn OS's included apps that a person may leave out: the Installer's Apps step offers them, the install engine
leaves them out, Software Update keeps them out, and the App Store brings one back.

Leaving an app out:
  - its launcher goes: an entry of the same name in /usr/local/share/applications that says Hidden (the XDG way of
    deleting a system app's entry; that folder comes before /usr/share, and updates never touch it), so it isn't in
    the launcher, search, the dock or "Open with";
  - the packages only it uses are removed (a package two apps use goes only when both are left out), and Software
    Update doesn't bring them back;
  - which apps were left out is kept in /etc/huginn/left-out.json.
The apps' own code stays: it's in the same files as the others' (huginn_app.py and friends) and weighs little.

Bringing one back (the App Store's "Add back", as root through huginn-system-settings): its packages are installed
first (that needs the internet), then its launcher returns.

    huginn_included.py add KEY        (root) bring one back
    huginn_included.py list           what's left out, one key a line
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

LEFT_OUT = "etc/huginn/left-out.json"                   # (paths are below a root: "/" or the disk being installed)
OVERRIDES = "usr/local/share/applications"
MARK = "X-Huginn-Left-Out"

# The groups the Installer shows: (key, name, what it is, [(app key, name, [launchers besides huginn-<key>])]).
# What isn't here is part of Huginn itself (Files, Settings, the browser, Mail, Calendar, Photos, Music, the App
# Store…) and always comes.
GROUPS = [
    ("studio", "Pro Studio", "For making things: pictures, code, films, music and animation.",
     [("easel", "Easel", []), ("code", "Forge", []), ("clips", "Clips", []), ("tempo", "Tempo", []), ("animate", "Flipbook", []),
      ("godot", "Godot Manager", [])]),
    ("office", "Office", "Documents, spreadsheets and presentations that open Word, Excel and PowerPoint files.",
     [("writer", "Writer", []), ("sheets", "Sheets", []), ("slides", "Slides", [])]),
    ("games", "Valhalla", "Your Steam, Epic, GOG and Amazon games in one place, with Game Mode for full speed.",
     [("games", "Valhalla", ["gamemode"])]),
    ("more", "More apps", "Handy for some, not needed by everyone.",
     [("weather", "Weather", []), ("maps", "Maps", []), ("podcasts", "Podcasts", []), ("books", "Books", []), ("feeds", "Feeds", []),
      ("money", "Money", []), ("messages", "Messages", []), ("phone", "Bifrost", []), ("authenticator", "Authenticator", []),
      ("recorder", "Voice Recorder", []), ("characters", "Characters", []), ("fonts", "Fonts", []), ("shortcuts", "Shortcuts", []),
      ("machines", "Hangar", [])]),
]
APPS = {key: (name, launchers) for _g, _n, _l, apps in GROUPS for key, name, launchers in apps}

# The packages in the image that only some of these apps use: package -> the apps that use it. A package is removed
# only when every app that uses it is left out. (Steam, gamescope and MangoHud are Valhalla's and also Forge's: its
# game testing runs Windows builds through Steam's Proton and records frame times with MangoHud.)
_GAME = ("games", "code")
PACKAGES = {
    "steam-installer": _GAME, "libvulkan1:i386": _GAME, "mesa-vulkan-drivers:i386": _GAME, "libgl1-mesa-dri:i386": _GAME,
    "steam-devices": _GAME, "gamescope": _GAME, "mangohud": _GAME, "mangoapp": _GAME, "gamemode": _GAME,
    "melt": ("clips",), "python3-mlt": ("clips",), "libmlt-data": ("clips",), "frei0r-plugins": ("clips",),
    "python3-scipy": ("tempo",), "fluidsynth": ("tempo",), "fluid-soundfont-gm": ("tempo",), "python3-lilv": ("tempo",),
    "lv2-dev": ("tempo",), "lsp-plugins-lv2": ("tempo",), "calf-plugins": ("tempo",), "x42-plugins": ("tempo",),
    "dragonfly-reverb-lv2": ("tempo",), "avldrums.lv2": ("tempo",), "setbfree": ("tempo",),
    "qemu-system-x86": ("machines",), "qemu-utils": ("machines",), "ovmf": ("machines",), "swtpm": ("machines",), "swtpm-tools": ("machines",),
    "python3-pylsp": ("code",), "python3-autopep8": ("code",), "python3-debugpy": ("code",), "python3-pytest": ("code",),
    "qt6-shader-baker": ("code",),
}


def clean(keys) -> list:
    """Only keys that are apps here, each once, in the groups' order."""
    want = {k for k in keys or [] if isinstance(k, str)}
    return [k for k in APPS if k in want]


def launchers(key: str) -> list:
    """The .desktop names an app has (huginn-games.desktop and huginn-gamemode.desktop for Valhalla)."""
    return [f"huginn-{k}.desktop" for k in [key] + APPS.get(key, ("", []))[1]]


def packages_out(keys) -> list:
    """The packages to take away when these apps are left out: those every user of which is among them."""
    out = set(clean(keys))
    return [p for p, users in PACKAGES.items() if set(users) <= out]


def packages_for(key: str) -> list:
    """The packages an app needs back (those it uses)."""
    return [p for p, users in PACKAGES.items() if key in users]


def left_out(root="/") -> list:
    """What was left out on this system ([] when nothing was, or the file can't be read)."""
    try:
        data = json.loads((Path(root) / LEFT_OUT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return clean(data.get("apps") if isinstance(data, dict) else [])


def kept_out_packages(root="/") -> set:
    """For Software Update: packages not to bring back."""
    return set(packages_out(left_out(root)))


def save(root, keys) -> None:
    import huginn_store
    keys = clean(keys)
    path = Path(root) / LEFT_OUT
    if not keys:
        path.unlink(missing_ok=True)
        return
    huginn_store.write_json(path, {"apps": keys}, mode=0o644, indent=1, trailing_newline=True)


def hidden_entry(key: str) -> str:
    name = APPS.get(key, (key,))[0]
    return ("[Desktop Entry]\n# Left out when Sunna OS was installed (the App Store can add it back). The entry of the same\n"
            "# name in /usr/share/applications is hidden by this one.\n"
            f"Type=Application\nName={name}\nExec=true\nHidden=true\nNoDisplay=true\n{MARK}={key}\n")


def hide(root, keys) -> None:
    """Hide these apps' launchers on the system at root."""
    import huginn_store
    for key in clean(keys):
        for name in launchers(key):
            huginn_store.write_text(Path(root) / OVERRIDES / name, hidden_entry(key), mode=0o644)


def show(root, key: str) -> None:
    """Take away the entries that hide an app (only those this module wrote)."""
    for name in launchers(key):
        f = Path(root) / OVERRIDES / name
        try:
            if not f.is_symlink() and f"{MARK}={key}" in f.read_text(encoding="utf-8", errors="replace"):
                f.unlink()
        except OSError:
            pass


def is_hidden(root, key: str) -> bool:
    f = Path(root) / OVERRIDES / launchers(key)[0]
    try:
        return f"{MARK}={key}" in f.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False


# ------------------------------------------------------------------------------------------------ removing packages
def removable(keys, simulate) -> list:
    """The packages to remove for these apps that are safe to remove: `simulate(packages)` says which packages apt
    would remove (`apt-get -s purge`) and whether it could; one whose removal would take anything else with it
    (another package depends on it) stays. `simulate` returns (ok, [names removed])."""
    want = packages_out(keys)
    installed_ok, gone = simulate(want)
    if installed_ok and set(gone) <= set(want):
        return [p for p in want if p in gone or p.split(":")[0] in gone]
    keep = []
    for p in want:                                          # one at a time: which one pulls something else away
        ok, gone = simulate([p])
        if ok and gone and set(gone) <= set(want):
            keep.append(p)
    return keep


def removed_by(text: str) -> list:
    """The packages `apt-get -s purge` says it would remove ("Purg name [version]" / "Remv name [version]")."""
    out = []
    for line in text.splitlines():
        m = re.match(r"(?:Purg|Remv) (\S+)", line)
        if m:
            out.append(m.group(1))
    return out


# ------------------------------------------------------------------------------------------------ bringing one back
def add(key: str, runner=None, root="/", log=print) -> int:
    """Bring a left-out app back (as root): its packages, then its launcher. 0 when it's back."""
    if key not in APPS:
        log(f"huginn-included: not an app that can be left out: {key}")
        return 2
    run = runner or (lambda argv, timeout=3600: subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                                                                env=dict(os.environ, DEBIAN_FRONTEND="noninteractive", LC_ALL="C.UTF-8")))
    need = packages_for(key)
    if need:
        if any(p.endswith(":i386") for p in need):
            r = run(["dpkg", "--print-foreign-architectures"], 60)
            if "i386" not in (r.stdout or "").split():
                if run(["dpkg", "--add-architecture", "i386"], 60).returncode != 0:
                    log("The 32-bit architecture (for Steam) couldn't be added.")
                    return 1
        run(["apt-get", "update"], 900)
        r = run(["apt-get", "install", "-y", "--no-install-recommends"] + need, 3600)
        if r.returncode != 0:
            said = ((r.stderr or "") + (r.stdout or "")).strip().splitlines()
            log("Its packages couldn't be installed" + (f": {said[-1][:200]}" if said else "") + ". Is this computer online?")
            return 1
    show(root, key)
    save(root, [k for k in left_out(root) if k != key])
    run(["update-desktop-database", "-q", str(Path(root) / OVERRIDES)], 120)
    log(f"{APPS[key][0]} is back.")
    return 0


def main(argv) -> int:
    if len(argv) == 2 and argv[0] == "add" and re.fullmatch(r"[a-z]+", argv[1]):
        if os.geteuid() != 0:
            print("huginn-included: add needs root", file=sys.stderr)
            return 2
        return add(argv[1])
    if argv == ["list"]:
        print("\n".join(left_out()))
        return 0
    print("usage: huginn_included.py add KEY | list", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
