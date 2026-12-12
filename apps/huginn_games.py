"""Games: one shelf for everything you play.

Steam's installed games are read from Steam's own files (nothing is asked of Steam's servers, and this app never
sees a Steam password: signing in stays in Steam's window). Epic, GOG and Amazon games come the same way from
Heroic, the free launcher that signs in to those three shops: its lists are read, and it starts their games. Windows games you add yourself run through Proton
(the one Steam installs) or Wine, each in its own bottle, with a profile per game: which compatibility layer,
launch arguments, environment, the performance overlay, GameMode, how Wine waits on locks, DLL preferences.
Linux games run directly."""
import calendar
from copy import deepcopy
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import threading
import time
import uuid
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot

HERE = Path(__file__).resolve().parent
DATA_HOME = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "huginn"
ID_BASE = 76561197960265728                       # a SteamID64 minus this is the folder name under userdata/
WINDOWS = (".exe", ".msi", ".bat", ".cmd")
# Things Steam installs like games that aren't games.
NOT_GAMES = re.compile(r"^(Proton\b|Steam Linux Runtime|Steamworks Common|SteamVR$|Steam Controller Configs)", re.I)
SYNC = {"": "Automatic", "fsync": "Fsync", "esync": "Esync", "none": "Off"}
LANGS = [("", "Same as the computer"), ("en_US", "English"), ("ja_JP", "Japanese"), ("zh_CN", "Chinese (Simplified)"), ("zh_TW", "Chinese (Traditional)"),
         ("ko_KR", "Korean"), ("ru_RU", "Russian"), ("de_DE", "German"), ("fr_FR", "French"), ("es_ES", "Spanish")]
DEFAULTS = {"runner": "auto", "args": "", "env": "", "overlay": False, "gamemode": False, "sync": "", "dlls": {}, "lang": "", "novideo": False,
            "fps": "", "fsr": False, "proton": ""}
FPS_CAPS = [("", "Off"), ("30", "30"), ("40", "40"), ("60", "60"), ("90", "90"), ("120", "120"), ("144", "144"), ("165", "165"), ("240", "240")]
ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
DLL_NAME = re.compile(r"^[A-Za-z0-9_.\-]{1,40}$")


# ============================================================================================== Steam's files
def read_vdf(text: str) -> dict:
    """Valve's text format ("key" "value" pairs and "key" { ... } blocks) as nested dicts. Broken input gives
    whatever was read up to the break, never an error."""
    tokens = re.findall(r'(//[^\r\n]*)|"((?:[^"\\]|\\.)*)"|([{}])', text)
    root: dict = {}
    stack, key = [root], None
    for comment, word, brace in tokens:
        if comment:
            continue
        if brace == "{":
            if key is None:
                break
            child: dict = {}
            stack[-1][key] = child
            stack.append(child)
            key = None
        elif brace == "}":
            if len(stack) == 1:
                break
            stack.pop()
            key = None
        else:
            word = re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), word)
            if key is None:
                key = word
            else:
                stack[-1][key] = word
                key = None
    return root


def write_vdf(data: dict, depth: int = 0) -> str:
    out, tab = [], "\t" * depth
    for key, value in data.items():
        name = str(key).replace("\\", "\\\\").replace('"', '\\"')
        if isinstance(value, dict):
            out.append(f'{tab}"{name}"\n{tab}{{\n{write_vdf(value, depth + 1)}{tab}}}\n')
        else:
            text = str(value).replace("\\", "\\\\").replace('"', '\\"')
            out.append(f'{tab}"{name}"\t\t"{text}"\n')
    return "".join(out)


_VDF_TOKEN = re.compile(r'(?P<skip>[\s\ufeff]+|//[^\r\n]*)|(?P<word>"(?:[^"\\]|\\.)*")|(?P<brace>[{}])', re.DOTALL)


def _vdf_layout(text: str) -> tuple:
    """Read settings with their source positions, for edits that leave everything else in place."""
    pos = 0

    def tokens():
        nonlocal pos
        while pos < len(text):
            token = _VDF_TOKEN.match(text, pos)
            if token is None:
                raise ValueError("Steam's settings use syntax Games can't safely edit.")
            pos = token.end()
            if token.lastgroup != "skip":
                yield token

    stream = iter(tokens())

    def word(token):
        return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m[1], m[1]), token[0][1:-1])

    def block(depth=0):
        if depth > 64:
            raise ValueError("Steam's settings are nested too deeply to edit.")
        data, fields = {}, {}
        for key in stream:
            if key[0] == "}" and depth:
                return data, fields, key.start()
            value = next(stream, None)
            if key.lastgroup != "word" or value is None or value[0] == "}":
                raise ValueError("Steam's settings are incomplete or unreadable.")
            child = block(depth + 1) if value[0] == "{" else None
            name = word(key)
            data[name] = child[0] if child else word(value)
            fields.setdefault(name, []).append((key.start(), value.start(), pos, child))
        if depth:
            raise ValueError("Steam's settings are missing a closing brace.")
        return data, fields, len(text)

    return block()


def _edit_vdf(text: str, change) -> tuple:
    layout = _vdf_layout(text)
    desired = deepcopy(layout[0])
    result = change(desired)
    edits = []

    def visit(old, new, depth):
        data, fields, end = old
        for k, was in data.items():
            if k in new and was == new[k]:
                continue
            if len(fields[k]) != 1:
                raise ValueError(f"Steam's settings contain several entries named {k}. Games couldn't choose one safely.")
            start, value, end_value, child = fields[k][0]
            if k not in new:
                edits.append((start, end_value, ""))
            elif child and isinstance(new[k], dict):
                visit(child, new[k], depth + 1)
            elif not child and isinstance(new[k], str):
                quoted = '"' + new[k].replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t") + '"'
                edits.append((value, end_value, quoted))
            else:
                raise ValueError(f"Steam's setting {k} has a format Games can't safely change.")
        additions = {k: v for k, v in new.items() if k not in data}
        if additions:
            indent = "\t" * max(0, depth - 1)
            edits.append((end, end, "\n" + write_vdf(additions, depth) + indent))

    visit(layout, desired, 0)
    parts, at = [], 0
    for start, end, content in sorted(edits):
        parts.extend((text[at:start], content))
        at = end
    parts.append(text[at:])
    return "".join(parts), result


def vget(data, *path):
    """Follow keys without minding their case (Steam writes "Software" in one file and "software" in the next)."""
    for want in path:
        if not isinstance(data, dict):
            return None
        hit = next((k for k in data if k.lower() == want.lower()), None)
        if hit is None:
            return None
        data = data[hit]
    return data


def steam_roots(home: Path = None) -> list:
    home = home or Path.home()
    seen, roots = set(), []
    for cand in (home / ".local/share/Steam", home / ".steam/steam", home / ".steam/root", home / ".steam/debian-installation",
                 home / ".var/app/com.valvesoftware.Steam/.local/share/Steam", home / "snap/steam/common/.local/share/Steam"):
        try:
            real = cand.resolve()
        except OSError:
            continue
        if real not in seen and (real / "steamapps").is_dir():
            seen.add(real)
            roots.append(real)
    return roots


def _read(path: Path, limit: int = 40_000_000) -> str:
    try:
        if path.stat().st_size > limit:
            return ""
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def steam_libraries(root: Path) -> list:
    libs = [root]
    folders = vget(read_vdf(_read(root / "steamapps/libraryfolders.vdf")), "libraryfolders") or {}
    for entry in folders.values():
        path = entry.get("path") if isinstance(entry, dict) else entry if isinstance(entry, str) else None
        if path and Path(path).is_dir() and Path(path).resolve() not in [p.resolve() for p in libs]:
            libs.append(Path(path))
    return libs


def steam_art(root: Path, appid: str, kind: str = "library_600x900") -> str:
    """Steam keeps each game's pictures on disk once it has shown them; use those, fetch nothing."""
    cache = root / "appcache/librarycache"
    for cand in (cache / f"{appid}_{kind}.jpg", cache / appid / f"{kind}.jpg"):
        if cand.is_file():
            return str(cand)
    try:
        for cand in sorted((cache / appid).rglob(f"{kind}*.jpg")):
            return str(cand)
    except OSError:
        pass
    return ""


def steam_games(root: Path) -> list:
    games = {}
    for lib in steam_libraries(root):
        try:
            manifests = sorted((lib / "steamapps").glob("appmanifest_*.acf"))
        except OSError:
            continue
        for manifest in manifests:
            state = vget(read_vdf(_read(manifest, 2_000_000)), "AppState") or {}
            appid, name = str(state.get("appid", "")), str(state.get("name", "")).strip()
            if not appid.isdigit() or not name or NOT_GAMES.match(name) or appid in games:
                continue
            folder = lib / "steamapps/common" / str(state.get("installdir", ""))
            try:
                flags = int(state.get("StateFlags", "4"))
            except ValueError:
                flags = 4
            games[appid] = {"id": "steam:" + appid, "appid": appid, "kind": "steam", "name": name, "folder": str(folder),
                            "size": _int(state.get("SizeOnDisk")), "last": _int(state.get("LastPlayed")), "ready": bool(flags & 4),
                            "cover": steam_art(root, appid), "hero": steam_art(root, appid, "library_hero") or steam_art(root, appid, "header")}
    return sorted(games.values(), key=lambda g: g["name"].lower())


def _int(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def steam_accounts(root: Path, names: dict = None) -> list:
    """Who has signed in to Steam on this computer, with what each has played here. `names` maps appid -> name."""
    users = vget(read_vdf(_read(root / "config/loginusers.vdf")), "users") or {}
    out = []
    for steamid, user in users.items():
        if not steamid.isdigit() or not isinstance(user, dict):
            continue
        played = account_playtime(root, steamid)
        minutes = sum(m for m, _ in played.values())
        top = max(played.items(), key=lambda kv: kv[1][0], default=None)
        avatar = root / "config/avatarcache" / f"{steamid}.png"
        out.append({"id": steamid, "login": str(vget(user, "AccountName") or ""), "name": str(vget(user, "PersonaName") or vget(user, "AccountName") or steamid),
                    "active": str(vget(user, "MostRecent") or "0") == "1", "remembered": str(vget(user, "RememberPassword") or "0") == "1",
                    "seen": _int(vget(user, "Timestamp")), "games": sum(1 for m, _ in played.values() if m > 0), "minutes": minutes,
                    "top": (names or {}).get(top[0], "") if top and top[1][0] > 0 else "", "avatar": str(avatar) if avatar.is_file() else ""})
    return sorted(out, key=lambda a: (not a["active"], -a["seen"]))


def account_playtime(root: Path, steamid: str) -> dict:
    """appid -> (minutes played, last played) for one account, from the notes Steam keeps for it on this computer."""
    try:
        folder = root / "userdata" / str(int(steamid) - ID_BASE) / "config/localconfig.vdf"
    except ValueError:
        return {}
    apps = vget(read_vdf(_read(folder)), "UserLocalConfigStore", "Software", "Valve", "Steam", "apps") or {}
    return {appid: (_int(vget(a, "Playtime")), _int(vget(a, "LastPlayed"))) for appid, a in apps.items() if isinstance(a, dict) and appid.isdigit()}


def switch_account(root: Path, steamid: str, home: Path = None) -> str:
    """Make `steamid` the account Steam signs in with next time it starts. Steam must be closed. Returns the
    account's login name. Only Steam's own "who was here last" notes change; passwords are never touched."""
    def select(data):
        users = vget(data, "users")
        if not isinstance(users, dict) or steamid not in users:
            raise ValueError("Steam doesn't know that account on this computer.")
        login = str(vget(users[steamid], "AccountName") or "")
        if not login:
            raise ValueError("That account has no login name saved.")
        for sid, user in users.items():
            if isinstance(user, dict):
                _vset(user, "MostRecent", "1" if sid == steamid else "0")
                if sid == steamid:
                    _vset(user, "AllowAutoLogin", "1")
        return login

    with _steam_settings_lock(root):
        login = _change_steam_vdf(root / "config/loginusers.vdf", select)
        for registry in dict.fromkeys(((home or Path.home()) / ".steam/registry.vdf", root.parent / "registry.vdf")):
            if not registry.is_file():
                continue

            def select_registry(data):
                blocks = [data]
                while blocks:
                    block = blocks.pop()
                    key = next((k for k in block if k.lower() == "autologinuser"), None)
                    if key is not None:
                        _vset(block, "AutoLoginUser", login)
                        return
                    blocks.extend(value for value in reversed(tuple(block.values())) if isinstance(value, dict))

            _change_steam_vdf(registry, select_registry, limit=5_000_000, keep_backup=False)
        return login


class SteamOpen(RuntimeError):
    """Steam can still write to the settings files."""


def _require_steam_closed() -> None:
    if steam_running(strict=True):
        raise SteamOpen("Steam is open. Close it before applying these settings.")


def _steam_settings_lock(root: Path):
    import huginn_store
    return huginn_store.locked(root.resolve() / "config/.huginn-settings", wait=0)


class UnreadableSteamSettings(ValueError):
    """Steam's existing settings could not be read or safely edited."""


def _change_steam_vdf(path: Path, change, *, limit=40_000_000, keep_backup=True):
    import huginn_store

    _require_steam_closed()
    try:
        path = path.resolve()
        with path.open("rb") as source:
            original = source.read(limit + 1)
        if not original.strip() or len(original) > limit:
            raise ValueError("The file is empty or too large.")
        new, result = _edit_vdf(original.decode("utf-8", "surrogateescape"), change)
    except (OSError, ValueError) as err:
        raise UnreadableSteamSettings(f"Games couldn't safely read or edit Steam's {path.name}. {err}") from err
    data = new.encode("utf-8", "surrogateescape")
    if data == original:
        return result
    backup = path.with_name(path.name + ".before-huginn")
    if keep_backup and not backup.exists():
        try:
            huginn_store.copy_file(path, backup, preserve_mode=True, preserve_times=True, overwrite=False)
        except FileExistsError:
            pass
    with huginn_store.staged_write(path, mode=None, preserve_mode=True) as staged:
        with staged.open("wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        with path.open("rb") as source:
            if source.read(limit + 1) != original:
                raise OSError(f"Steam's {path.name} changed on disk. Try applying the settings again.")
        _require_steam_closed()
    return result


def _vset(block: dict, key: str, value: str) -> None:
    hit = next((k for k in block if k.lower() == key.lower()), key)
    block[hit] = value


def find_protons(roots: list) -> list:
    """Every Proton on this computer: the ones Steam installed, and ones dropped into compatibilitytools.d."""
    found = {}
    for root in roots:
        places = [lib / "steamapps/common" for lib in steam_libraries(root)] + [root / "compatibilitytools.d"]
        for place in places:
            try:
                folders = sorted(place.iterdir())
            except OSError:
                continue
            for folder in folders:
                if (folder / "proton").is_file() and re.search(r"proton", folder.name, re.I) and str(folder) not in found:
                    found[str(folder)] = {"id": "proton:" + str(folder), "name": folder.name.replace("_", " "), "path": str(folder), "rank": _version_rank(folder.name)}
    return sorted(found.values(), key=lambda p: p["rank"], reverse=True)


def _version_rank(name: str) -> tuple:
    numbers = tuple(int(n) for n in re.findall(r"\d+", name)[:3])
    special = 1 if re.search(r"experimental", name, re.I) else 0          # Experimental is newer than any numbered one
    return (0 if re.search(r"hotfix|beta", name, re.I) else 1, special, numbers)


# ============================================================================================== Heroic's files
# Heroic is one launcher for three shops. Inside it, Epic is "legendary", GOG is "gog" and Amazon is "nile".
SHOPS = {"epic": ("Epic", "legendary"), "gog": ("GOG", "gog"), "amazon": ("Amazon", "nile")}
LAUNCHED = ("steam",) + tuple(SHOPS)             # kinds another launcher starts and keeps the settings of


def heroic_homes(home: Path = None) -> list:
    home = home or Path.home()
    config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
    out = []
    for p in (config / "heroic", home / ".config/heroic", home / ".var/app/com.heroicgameslauncher.hgl/config/heroic"):
        if p.is_dir() and p not in out:
            out.append(p)
    return out


def _json(path: Path):
    try:
        return json.loads(_read(path, 60_000_000) or "null")
    except ValueError:
        return None


def _bytes(value) -> int:
    """Heroic writes a size as a number in one file and as "12.4 GiB" in another."""
    if isinstance(value, (int, float)):
        return int(value)
    m = re.match(r"\s*([\d.]+)\s*([KMGT]?)i?B?\s*$", str(value or ""), re.I)
    try:
        return int(float(m.group(1)) * 1024 ** " KMGT".index(m.group(2).upper() or " ")) if m else 0
    except ValueError:
        return 0


def _stamp(value) -> int:
    """A time Heroic wrote (2026-11-13T18:20:00.000Z) as seconds since 1970; 0 if it can't be read."""
    try:
        return int(calendar.timegm(time.strptime(str(value)[:19], "%Y-%m-%dT%H:%M:%S")))
    except (ValueError, OverflowError):
        return 0


def heroic_games(cfg: Path) -> list:
    """What Heroic has installed from Epic, GOG and Amazon, with the names, covers and play time it keeps."""
    known = {}                                                    # (shop, app) -> the shop's own entry for it
    for shop, name, key in (("epic", "legendary_library.json", "library"), ("gog", "gog_library.json", "games"), ("amazon", "nile_library.json", "library")):
        data = _json(cfg / "store_cache" / name)
        for entry in (data.get(key) if isinstance(data, dict) else None) or []:
            if isinstance(entry, dict) and entry.get("app_name"):
                known[(shop, str(entry["app_name"]))] = entry
    played = _json(cfg / "store" / "timestamp.json")
    played = played if isinstance(played, dict) else {}
    found = []
    epic = _json(cfg / "legendaryConfig/legendary/installed.json")
    for app, e in (epic.items() if isinstance(epic, dict) else []):
        if isinstance(e, dict) and not e.get("is_dlc"):
            found.append(("epic", str(app), e.get("title"), e.get("install_path"), e.get("install_size")))
    gog = _json(cfg / "gog_store/installed.json")
    for e in (gog.get("installed") if isinstance(gog, dict) else None) or []:
        if isinstance(e, dict) and e.get("appName") and not e.get("is_dlc"):
            found.append(("gog", str(e["appName"]), None, e.get("install_path"), e.get("install_size")))
    amazon = _json(cfg / "nile_config/nile/installed.json")
    for e in (amazon if isinstance(amazon, list) else []):
        if isinstance(e, dict) and e.get("id"):
            found.append(("amazon", str(e["id"]), None, e.get("path"), e.get("size")))
    games = []
    for shop, app, title, folder, size in found:
        entry = known.get((shop, app), {})
        name = str(title or entry.get("title") or (Path(str(folder)).name if folder else "") or app).strip()
        times = played.get(app) if isinstance(played.get(app), dict) else {}
        games.append({"id": f"{shop}:{app}", "appid": app, "kind": shop, "name": name, "folder": str(folder or ""), "size": _bytes(size),
                      "last": _stamp(times.get("lastPlayed")), "minutes": _int(times.get("totalPlayed")), "ready": True,
                      "cover": heroic_art(cfg, entry.get("art_square") or entry.get("art_cover")), "hero": heroic_art(cfg, entry.get("art_cover") or entry.get("art_background"))})
    return sorted(games, key=lambda g: g["name"].lower())


def heroic_art(cfg: Path, url) -> str:
    """A picture Heroic has already saved on this computer (it names each by a fingerprint of its address).
    Nothing is fetched: a game Heroic hasn't shown yet simply has no cover here."""
    if not url or not isinstance(url, str):
        return ""
    cand = cfg / "images-cache" / hashlib.sha256(url.encode()).hexdigest()
    return str(cand) if cand.is_file() else ""


# ============================================================================================== starting a game
def parse_env(text: str) -> dict:
    """NAME=value lines (or separated by spaces, with quotes) -> {NAME: value}. Lines that aren't that are skipped."""
    out = {}
    for line in str(text or "").splitlines():
        try:
            parts = shlex.split(line, comments=True)
        except ValueError:
            continue
        for part in parts:
            name, eq, value = part.partition("=")
            if eq and ENV_NAME.match(name):
                out[name] = value
    return out


def split_args(text: str) -> list:
    try:
        return shlex.split(str(text or ""))
    except ValueError:
        return str(text or "").split()


def dll_overrides(dlls: dict, novideo: bool) -> str:
    parts = []
    for name, how in sorted((n.lower().removesuffix(".dll"), h) for n, h in (dlls or {}).items()):
        if DLL_NAME.match(name) and how in ("native", "builtin"):
            parts.append(f"{name}={'n,b' if how == 'native' else 'b'}")
    if novideo:
        parts.append("winegstreamer=d")
    return ";".join(parts)


def pick_runner(game: dict, protons: list, have: dict) -> dict:
    """What will actually run this game: {"kind": native|proton|wine|none, "name", "path"}."""
    want = game.get("runner") or "auto"
    windows = str(game.get("exe", "")).lower().endswith(WINDOWS)
    if want == "native" or (want == "auto" and not windows):
        return {"kind": "native", "name": "Runs directly", "path": ""}
    if want.startswith("proton:"):
        hit = next((p for p in protons if p["id"] == want), None)
        if hit:
            return {"kind": "proton", "name": hit["name"], "path": hit["path"]}
    if want == "wine" and have.get("wine"):
        return {"kind": "wine", "name": "Wine", "path": have["wine"]}
    if protons and want != "wine":
        return {"kind": "proton", "name": protons[0]["name"], "path": protons[0]["path"]}
    if have.get("wine"):
        return {"kind": "wine", "name": "Wine", "path": have["wine"]}
    return {"kind": "none", "name": "Nothing to run it with", "path": ""}


def build_launch(game: dict, protons: list, have: dict, steam_root: str = "", screen: tuple = None) -> dict:
    """The command, the extra environment and the folder a game of yours starts with. Pure: runs nothing.
    `screen`: the size of the screen it will fill, for FSR through gamescope (a Linux game)."""
    runner = pick_runner(game, protons, have)
    if runner["kind"] == "none":
        raise ValueError("This is a Windows game, and neither Proton (it comes with Steam) nor Wine is installed.")
    exe = str(game.get("exe", ""))
    env = {}
    wrap = []
    if game.get("gamemode") and have.get("gamemoderun"):
        wrap.append(have["gamemoderun"])
    hud = mangohud_config(game) if runner["kind"] == "native" else ""
    if (game.get("overlay") or hud) and have.get("mangohud"):
        wrap.append(have["mangohud"])
    if hud and have.get("mangohud"):
        env["MANGOHUD_CONFIG"] = hud
    sync = game.get("sync") or ""
    if runner["kind"] == "native":
        argv = gamescope_fsr(game, screen, have.get("gamescope", "")) + wrap + [exe]
    else:
        prefix = str(game.get("prefix") or DATA_HOME / "games" / "bottles" / str(game.get("id", "game")))
        overrides = dll_overrides(game.get("dlls"), bool(game.get("novideo")))
        if overrides:
            env["WINEDLLOVERRIDES"] = overrides
        if game.get("lang"):
            env["LC_ALL"] = f"{game['lang']}.UTF-8"
        env.update(perf_env(game, True))
        if runner["kind"] == "proton":
            if sync == "esync":
                env["PROTON_NO_FSYNC"] = "1"
            elif sync == "none":
                env["PROTON_NO_FSYNC"] = env["PROTON_NO_ESYNC"] = "1"
            if have.get("umu-run"):
                env.update({"WINEPREFIX": prefix, "GAMEID": "umu-default", "PROTONPATH": runner["path"]})
                argv = wrap + [have["umu-run"], exe]
            else:
                env.update({"STEAM_COMPAT_DATA_PATH": prefix, "STEAM_COMPAT_CLIENT_INSTALL_PATH": steam_root or str(Path.home() / ".steam/steam")})
                argv = wrap + [os.path.join(runner["path"], "proton"), "run", exe]
        else:
            env["WINEPREFIX"] = prefix
            if sync == "esync":
                env["WINEESYNC"] = "1"
            elif sync == "fsync":
                env["WINEFSYNC"] = "1"
            argv = wrap + [runner["path"], exe]
    env.update(parse_env(game.get("env")))                       # what you typed wins over what the switches set
    return {"argv": argv + split_args(game.get("args")), "env": env, "cwd": os.path.dirname(exe) or None, "runner": runner,
            "prefix": env.get("WINEPREFIX") or env.get("STEAM_COMPAT_DATA_PATH") or ""}


def steam_launch_options(profile: dict, have: dict = None, flatpak: bool = False) -> str:
    """The line to paste into a Steam game's Launch Options so Steam starts it with this profile. Steam from Flathub
    runs games in its sandbox, where the system's mangohud and gamemoderun aren't: there the overlay is MANGOHUD=1
    (the Flatpak MangoHud layer, which the App Store adds with Steam), and GameMode comes by itself (the compositor
    asks for it while a game fills the screen), so a line never names a command the game would fail to start on."""
    have = have if have is not None else {"mangohud": "mangohud", "gamemoderun": "gamemoderun"}
    env = {}
    overrides = dll_overrides(profile.get("dlls"), bool(profile.get("novideo")))
    if overrides:
        env["WINEDLLOVERRIDES"] = overrides
    if profile.get("lang"):
        env["LC_ALL"] = f"{profile['lang']}.UTF-8"
    if profile.get("sync") == "esync":
        env["PROTON_NO_FSYNC"] = "1"
    elif profile.get("sync") == "none":
        env["PROTON_NO_FSYNC"] = env["PROTON_NO_ESYNC"] = "1"
    if flatpak and profile.get("overlay"):
        env["MANGOHUD"] = "1"
    env.update(parse_env(profile.get("env")))
    words = [f"{k}={shlex.quote(v)}" for k, v in env.items()]
    if not flatpak and profile.get("gamemode") and have.get("gamemoderun"):
        words.append("gamemoderun")
    if not flatpak and profile.get("overlay") and have.get("mangohud"):
        words.append("mangohud")
    args = split_args(profile.get("args"))
    if not words and not args:
        return ""
    return " ".join(words + ["%command%"] + [shlex.quote(a) for a in args])


# ============================================================================================== a game's speed settings
# A frame-rate cap and FSR (AMD's upscaling: the game draws fewer pixels, sharpened up to the screen). For a Windows
# game Proton and Wine do both themselves (DXVK and VKD3D cap the frames; GE-Proton's fullscreen FSR upscales when
# the game is set to a lower resolution than the screen). For a Linux game MangoHud caps the frames and gamescope
# upscales: it draws the game at two thirds of the screen's size and sharpens it up to the screen.
def perf_env(profile: dict, windows: bool) -> dict:
    env = {}
    fps = str(profile.get("fps") or "")
    if windows:
        if fps.isdigit():
            env["DXVK_FRAME_RATE"] = env["VKD3D_FRAME_RATE"] = fps
        if profile.get("fsr"):
            env["WINE_FULLSCREEN_FSR"] = "1"
            env["WINE_FULLSCREEN_FSR_STRENGTH"] = "2"
    return env


def mangohud_config(profile: dict) -> str:
    """MANGOHUD_CONFIG for a Linux game: its cap, and hidden when only the cap is wanted ("" for nothing)."""
    fps = str(profile.get("fps") or "")
    if not fps.isdigit():
        return ""
    return f"fps_limit={fps}" + ("" if profile.get("overlay") else ",no_display")


def gamescope_fsr(profile: dict, screen: tuple, gamescope: str) -> list:
    """gamescope's words that draw a Linux game at two thirds of the screen and upscale it with FSR ([] for none)."""
    if not profile.get("fsr") or not gamescope or not screen or not screen[0] or not screen[1]:
        return []
    w, h = int(screen[0]), int(screen[1])
    rw, rh = (round(w / 1.5) // 2) * 2, (round(h / 1.5) // 2) * 2
    return [gamescope, "-f", "-F", "fsr", "-W", str(w), "-H", str(h), "-w", str(rw), "-h", str(rh), "--"]


# ============================================================================================== Steam games, set up once
# A Steam game takes Huginn's settings through its Launch Options: once set up, they read `<folder>/huginn-game
# %command%`, and that small script starts the game with whatever Games says for it now (`<folder>/<appid>.sh`). So a
# change in Games applies the next time it starts, with Steam open or not; only that one Launch Options line, and the
# game's Proton, are Steam's own files, which Steam rewrites from memory when it closes, so they're written only while
# it's closed. Steam from Flathub only sees its own folder, so there the script lives in it.
WRAPPER = """#!/bin/sh
# Sunna OS: starts a Steam game with what Games set for it (a frame-rate cap, FSR, GameMode, the overlay, its
# variables and arguments). Steam runs this from the game's Launch Options; each game's settings are in <appid>.sh
# beside it, written by Games. Delete this game's line in Steam's Launch Options to stop.
here=$(dirname "$0")
id=${SteamAppId:-${STEAM_COMPAT_APP_ID:-0}}
HUGINN_WRAP=
[ -f "$here/$id.sh" ] && . "$here/$id.sh"
exec $HUGINN_WRAP "$@"
"""


def steam_side(flatpak: bool, home: Path = None) -> Path:
    home = home or Path.home()
    return home / ".var/app/com.valvesoftware.Steam/data/huginn" if flatpak else DATA_HOME / "games" / "steam"


def steam_game_script(profile: dict, have: dict, flatpak: bool, screen: tuple = None) -> str:
    """The `<appid>.sh` huginn-game reads: shell lines setting the environment and HUGINN_WRAP (what runs the game)."""
    q = shlex.quote
    common, wrap = {}, []
    overrides = dll_overrides(profile.get("dlls"), bool(profile.get("novideo")))
    if overrides:
        common["WINEDLLOVERRIDES"] = overrides
    if profile.get("lang"):
        common["LC_ALL"] = f"{profile['lang']}.UTF-8"
    if profile.get("sync") == "esync":
        common["PROTON_NO_FSYNC"] = "1"
    elif profile.get("sync") == "none":
        common["PROTON_NO_FSYNC"] = common["PROTON_NO_ESYNC"] = "1"
    if not flatpak and profile.get("gamemode") and have.get("gamemoderun"):
        wrap.append(have["gamemoderun"])
    hud = mangohud_config(profile)
    lines = ["# Made by Sunna's Valhalla for this game. Change it there: it's written again each time."]
    env = dict(common, **parse_env(profile.get("env")))
    if env:
        lines.append("export " + " ".join(f"{k}={q(v)}" for k, v in env.items()))
    lines.append("HUGINN_WRAP=" + q(" ".join(wrap)))
    win = perf_env(profile, True)
    lines.append('if [ -n "$STEAM_COMPAT_DATA_PATH" ]; then      # a Windows game, through Proton')
    if win:
        lines.append("  export " + " ".join(f"{k}={q(v)}" for k, v in win.items()))
    if profile.get("overlay"):
        lines.append("  export MANGOHUD=1" if flatpak else f"  HUGINN_WRAP=\"$HUGINN_WRAP {have.get('mangohud') or 'mangohud'}\"")
    lines.append("  :")
    lines.append("else                                          # a Linux game")
    if hud:
        lines.append(f"  export MANGOHUD_CONFIG={q(hud)}")
    if profile.get("overlay") or hud:
        lines.append("  export MANGOHUD=1" if flatpak else f"  HUGINN_WRAP=\"$HUGINN_WRAP {have.get('mangohud') or 'mangohud'}\"")
    scope = [] if flatpak else gamescope_fsr(profile, screen, have.get("gamescope", ""))
    if scope:
        lines.append(f"  HUGINN_WRAP=\"{' '.join(scope)} $HUGINN_WRAP\"")
    lines.append("  :")
    lines.append("fi")
    args = split_args(profile.get("args"))
    if args:
        lines.append('set -- "$@" ' + " ".join(q(a) for a in args))
    return "\n".join(lines) + "\n"


def write_steam_side(folder: Path, appid: str, script: str) -> Path:
    """The wrapper and this game's settings, in `folder`. Returns the wrapper's path."""
    folder.mkdir(parents=True, exist_ok=True)
    wrapper = folder / "huginn-game"
    if not wrapper.exists() or wrapper.read_text(errors="replace") != WRAPPER:
        wrapper.write_text(WRAPPER)
    wrapper.chmod(0o755)
    import huginn_store
    huginn_store.write_text(folder / f"{appid}.sh", script, mode=None)
    return wrapper


def _block(data: dict, *path) -> dict:
    """The block at `path`, made where it's missing; keys matched without minding their case."""
    for want in path:
        hit = next((k for k in data if k.lower() == want.lower()), None)
        if hit is None or not isinstance(data[hit], dict):
            data[hit or want] = {}
            hit = hit or want
        data = data[hit]
    return data


def with_wrapper(options: str, wrapper: str) -> str:
    """A game's Launch Options with Huginn's wrapper put in front of %command%; what was there stays."""
    word = shlex.quote(wrapper) if any(c in wrapper for c in " '\"") else wrapper
    options = (options or "").strip()
    if wrapper in options:
        return options
    if "%command%" in options:
        return options.replace("%command%", f"{word} %command%", 1)
    return f"{word} %command%" + (f" {options}" if options else "")


def local_configs(root: Path) -> list:
    try:
        return sorted(p for p in (root / "userdata").glob("*/config/localconfig.vdf") if p.is_file())
    except OSError:
        return []


def launch_options(root: Path) -> dict:
    """Each game's Launch Options (appid -> text), from every account's settings on this computer."""
    out = {}
    for path in local_configs(root):
        apps = vget(read_vdf(_read(path)), "UserLocalConfigStore", "Software", "Valve", "Steam", "apps")
        if isinstance(apps, dict):
            for appid, block in apps.items():
                if isinstance(block, dict):
                    text = vget(block, "LaunchOptions")
                    if isinstance(text, str) and text and appid not in out:
                        out[appid] = text
    return out


def hook_games(root: Path, appids: list, wrapper: str) -> int:
    """Put Huginn's wrapper into these games' Launch Options, for every account. Steam must be closed. Returns how
    many settings files changed; each is kept as it was first, beside it (.before-huginn)."""
    def update(data):
        if not isinstance(vget(data, "UserLocalConfigStore"), dict):
            raise ValueError("Steam's account settings are missing.")
        apps = _block(data, "UserLocalConfigStore", "Software", "Valve", "Steam", "apps")
        dirty = False
        for appid in appids:
            game = _block(apps, str(appid))
            old = vget(game, "LaunchOptions") or ""
            new = with_wrapper(old if isinstance(old, str) else "", wrapper)
            if new != old:
                _vset(game, "LaunchOptions", new)
                dirty = True
        return dirty

    if not appids:
        return 0
    with _steam_settings_lock(root):
        changed, usable = 0, False
        for path in local_configs(root):
            try:
                changed += _change_steam_vdf(path, update)
            except UnreadableSteamSettings:
                continue
            usable = True
        if not usable:
            raise ValueError("Games couldn't read Steam's launch settings for any account. Sign in to Steam and try again.")
        return changed


def steam_tool_name(folder: Path) -> str:
    """The name Steam knows a Proton by (CompatToolMapping): a downloaded one says it in compatibilitytool.vdf;
    Valve's are proton_experimental, proton_hotfix, proton_9 (9.0), proton_63 (6.3)…"""
    tools = vget(read_vdf(_read(folder / "compatibilitytool.vdf", 200_000)), "compatibilitytools", "compat_tools")
    if isinstance(tools, dict) and tools:
        return next(iter(tools))
    name = folder.name.lower()
    if "experimental" in name:
        return "proton_experimental"
    if "hotfix" in name:
        return "proton_hotfix"
    m = re.search(r"(\d+)\.(\d+)", name)
    if m:
        return f"proton_{m.group(1)}" if m.group(2) == "0" else f"proton_{m.group(1)}{m.group(2)}"
    return re.sub(r"[^a-z0-9]+", "_", name).strip("_")


def compat_tools(root: Path) -> dict:
    """Which Proton each game is set to in Steam (appid -> name)."""
    mapping = vget(read_vdf(_read(root / "config/config.vdf", 20_000_000)), "InstallConfigStore", "Software", "Valve", "Steam", "CompatToolMapping")
    out = {}
    if isinstance(mapping, dict):
        for appid, block in mapping.items():
            name = vget(block, "name") if isinstance(block, dict) else None
            if isinstance(name, str) and name and appid != "0":
                out[appid] = name
    return out


def set_compat_tools(root: Path, wants: dict) -> bool:
    """Set games' Protons in Steam (appid -> name; "" = Steam's own choice). Steam must be closed."""
    def update(data):
        mapping = _block(data, "InstallConfigStore", "Software", "Valve", "Steam", "CompatToolMapping")
        for appid, name in wants.items():
            appid = str(appid)
            if appid == "0":
                continue
            record = mapping.get(appid)
            if not name:
                mapping.pop(appid, None)
            elif record is None:
                mapping[appid] = {"name": name, "config": "", "priority": "250"}
            elif isinstance(record, dict):
                _vset(record, "name", name)
            else:
                raise ValueError(f"Steam's compatibility settings for {appid} can't be edited safely.")
        return True

    with _steam_settings_lock(root):
        return _change_steam_vdf(root / "config/config.vdf", update, limit=20_000_000)


# ============================================================================================== GE-Proton
# GloriousEggroll's Proton build: newer Wine, DXVK and VKD3D than Valve's, and fixes for games stock Proton struggles
# with. Each release on GitHub is GE-ProtonX-Y.tar.gz with GE-ProtonX-Y.sha512sum beside it; it goes into Steam's
# compatibilitytools.d (Steam lists it after a restart, in a game's Properties › Compatibility), where Games' own
# Windows games find it too (find_protons).
GE_LATEST = "https://api.github.com/repos/GloriousEggroll/proton-ge-custom/releases/latest"
GE_NAME = re.compile(r"^GE-Proton\d+-\d+$")


def _get(url: str, timeout: float = 30):
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "Huginn-Games", "Accept": "application/vnd.github+json, */*"})
    return urllib.request.urlopen(req, timeout=timeout)                 # noqa: S310  (https, the address is ours)


def ge_latest(url: str = GE_LATEST) -> dict:
    """The newest GE-Proton: {"tag", "tar" (its address), "size", "name", "sum" (the .sha512sum's address)}."""
    data = json.loads(_get(url, 20).read().decode("utf-8"))
    tag = str(data.get("tag_name") or "")
    if not GE_NAME.match(tag):
        raise ValueError("GitHub didn't give a GE-Proton release.")
    assets = {a.get("name", ""): a for a in data.get("assets") or [] if isinstance(a, dict)}
    tar, total = assets.get(f"{tag}.tar.gz"), assets.get(f"{tag}.sha512sum")
    if not tar or not total:
        raise ValueError(f"{tag} has no archive with a checksum.")
    return {"tag": tag, "tar": tar.get("browser_download_url", ""), "size": int(tar.get("size") or 0), "name": f"{tag}.tar.gz",
            "sum": total.get("browser_download_url", "")}


def ge_installed(folder: Path) -> list:
    """The GE-Protons in a compatibilitytools.d, newest first."""
    try:
        names = [p.name for p in folder.iterdir() if p.is_dir() and GE_NAME.match(p.name)]
    except OSError:
        return []
    return sorted(names, key=lambda n: tuple(int(x) for x in re.findall(r"\d+", n)), reverse=True)


def ge_install(rel: dict, folder: Path, progress=None) -> str:
    """Download a GE-Proton release, check it against its SHA-512, and unpack it into `folder`. Returns its name.
    Nothing is left half-unpacked: it's unpacked beside, then moved into place."""
    import tarfile
    tag = rel["tag"]
    if not GE_NAME.match(tag):
        raise ValueError("That isn't a GE-Proton release.")
    folder.mkdir(parents=True, exist_ok=True)
    line = _get(rel["sum"], 20).read().decode("utf-8", "replace").split()
    expect = line[0].lower() if line else ""
    if not re.fullmatch(r"[0-9a-f]{128}", expect):
        raise ValueError("Its checksum couldn't be read, so it wasn't installed.")
    part = folder / f".{tag}.tar.gz.part"
    h, got = hashlib.sha512(), 0
    try:
        with _get(rel["tar"], 60) as resp, open(part, "wb") as out:
            total = int(resp.headers.get("Content-Length") or rel.get("size") or 0)
            most = min(2 * 1024 ** 3, int(rel.get("size") or 0) or 2 * 1024 ** 3)     # GitHub's size for it, at most 2 GB (G-1)
            while True:
                chunk = resp.read(1 << 20)
                if not chunk:
                    break
                if got + len(chunk) > most:
                    raise ValueError("The download is larger than the release says, so it wasn't installed.")
                out.write(chunk)
                h.update(chunk)
                got += len(chunk)
                if progress:
                    progress(got, total)
        if h.hexdigest() != expect:
            raise ValueError("The download didn't match its checksum, so it wasn't installed. Try again.")
        staging = folder / f".{tag}.unpacking"
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir()
        with tarfile.open(part, "r:gz") as t:
            names = t.getnames()
            if not names or any(not (n == tag or n.startswith(tag + "/")) for n in names):
                raise ValueError("The archive isn't laid out as a GE-Proton release.")
            t.extractall(staging, filter="data")
        if not (staging / tag / "proton").exists():
            raise ValueError("The archive has no Proton in it.")
        dest = folder / tag
        if dest.exists():
            shutil.rmtree(dest)
        (staging / tag).rename(dest)
        return tag
    finally:
        part.unlink(missing_ok=True)
        shutil.rmtree(folder / f".{tag}.unpacking", ignore_errors=True)


def hours_words(minutes: float) -> str:
    if minutes <= 0:
        return "Not played yet"
    if minutes < 60:
        return f"{int(minutes)} min"
    hours = minutes / 60
    return f"{hours:.1f} hours" if hours < 10 else f"{int(round(hours)):,} hours"


def ago_words(stamp: int, now: float = None) -> str:
    if not stamp:
        return ""
    days = int(((now or time.time()) - stamp) // 86400)
    if days <= 0:
        return "Today"
    if days == 1:
        return "Yesterday"
    if days < 14:
        return f"{days} days ago"
    if days < 70:
        return f"{days // 7} weeks ago"
    return time.strftime("%b %Y", time.localtime(stamp))


def size_words(size: int) -> str:
    if size <= 0:
        return ""
    return f"{size / 1e9:.1f} GB" if size >= 1e9 else f"{max(1, round(size / 1e6))} MB"


def game_name(path: str) -> str:
    """A name to start with for a game you add: its folder's name when the program is called game.exe or launcher.exe."""
    p = Path(path)
    stem = p.stem
    if stem.lower() in ("game", "launcher", "start", "play", "run", "setup", "bin", "main") or len(stem) < 3:
        parent = p.parent.name if p.parent.name.lower() not in ("bin", "binaries", "win64", "win32", "x64", "x86") else p.parent.parent.name
        stem = parent or stem
    words = re.sub(r"([a-z])([A-Z])", r"\1 \2", re.sub(r"[_\-.]+", " ", stem)).split()
    return " ".join(words)[:80] or "Game"


# ============================================================================================== the app
class Games(QObject):
    changed = Signal()
    said = Signal(str, bool)
    _back = Signal(object)
    TOOLS = ("steam", "heroic", "wine", "mangohud", "gamemoderun", "umu-run", "flatpak", "gamescope")

    def __init__(self, demo: bool = False, target=None):
        super().__init__()
        self._testing = None
        self._back.connect(lambda fn: fn())
        self._demo, self._file = demo, DATA_HOME / "games.json"
        self._own, self._profiles, self._steam, self._accounts, self._protons, self._heroic, self._hhomes = [], {}, [], [], [], [], []
        self._roots, self._have, self._picked, self._filter, self._query, self._busy = [], {}, "", "all", "", ""
        self._running, self._listing, self._folder = {}, [], str(Path.home())
        self._opts, self._compat = {}, {}                    # Steam's: each game's Launch Options, and its Proton
        self._steam_apply_requested = False
        self._steam_wait_announced = False
        if demo:
            self._demo_fill()
            return
        self._load()
        self.refresh()
        self._watch = QTimer(self)
        self._watch.setInterval(2000)
        self._watch.timeout.connect(self._tick)
        self._watch.start()
        if target and Path(str(target)).is_file():
            QTimer.singleShot(0, lambda: self.addGame(str(target)))

    def _get_testing(self):
        """Testing: test runs, bug reports and Windows builds through Proton (huginn_gametesting.py), made when the
        Testing page is first shown."""
        if self._testing is None:
            import huginn_gametesting
            self._testing = huginn_gametesting.Testing(self._demo, self)
        return self._testing

    testing = Property(QObject, _get_testing, constant=True)

    def _testing_on(self) -> bool:
        """Whether Valhalla shows its Testing page: Settings › Desktop › Game testing tools (automatic: for someone
        who makes games here; huginn_frametimes.testing_on). A player who doesn't sees only their games."""
        if self._demo:
            return True
        try:
            conf = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "huginn-shell/settings.json"
            setting = str(json.loads(conf.read_text(encoding="utf-8")).get("gameTesting", "auto"))
        except (OSError, ValueError, AttributeError):
            setting = "auto"
        import huginn_frametimes
        return huginn_frametimes.testing_on(setting)

    testingOn = Property(bool, _testing_on, notify=changed)

    # ---- what's kept
    def _load(self) -> None:
        try:
            data = json.loads(self._file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        self._own = [g for g in data.get("games", []) if isinstance(g, dict) and g.get("id") and g.get("exe")]
        self._profiles = {k: v for k, v in (data.get("steam") or {}).items() if isinstance(v, dict)}

    def _keep(self) -> bool:
        if self._demo:
            return True
        try:
            import huginn_store
            huginn_store.write_json(self._file, {"games": self._own, "steam": self._profiles}, mode=None, indent=1)
        except OSError as err:
            self.said.emit(f"Couldn't save your games: {err.strerror or err}", True)
            return False
        return True

    def _demo_fill(self) -> None:
        now = time.time()
        names = [("Hollow Fjord", 3120, 0, 9.4e9), ("Ironwake", 845, 2, 61e9), ("Starlane Drifters", 96, 5, 3.1e9), ("Thornfield Tactics", 2210, 9, 18e9),
                 ("Lanternfall", 0, 0, 1.2e9), ("Ember & Ash", 410, 30, 24e9), ("Glacier Run", 55, 44, 800e6)]
        self._steam = [{"id": f"steam:{1000 + i}", "appid": str(1000 + i), "kind": "steam", "name": n, "folder": "", "size": int(s), "last": int(now - d * 86400) if m else 0,
                        "ready": True, "cover": "", "hero": "", "minutes": m} for i, (n, m, d, s) in enumerate(names)]
        self._own = [dict(DEFAULTS, id="own1", name="Skyward Atelier", exe="/home/you/Games/Skyward Atelier/Atelier.exe", played=5400 * 60, last=int(now - 86400), added=int(now), overlay=True,
                          dlls={"dinput8": "native"}, lang="ja_JP"),
                     dict(DEFAULTS, id="own2", name="Pixel Harbor", exe="/home/you/Games/pixel-harbor/harbor.x86_64", played=320 * 60, last=int(now - 12 * 86400), added=int(now))]
        self._accounts = [{"id": "1", "login": "ravenkeeper", "name": "Ravenkeeper", "active": True, "remembered": True, "seen": int(now), "games": 6, "minutes": 6736, "top": "Hollow Fjord", "avatar": ""},
                          {"id": "2", "login": "muninn_alt", "name": "Muninn", "active": False, "remembered": True, "seen": int(now - 9 * 86400), "games": 3, "minutes": 1290, "top": "Ironwake", "avatar": ""}]
        self._protons = [{"id": "proton:/p/exp", "name": "Proton - Experimental", "path": "/p/exp", "rank": ()}, {"id": "proton:/p/9", "name": "Proton 9.0", "path": "/p/9", "rank": ()}]
        self._have = {"steam": "steam", "heroic": "heroic", "wine": "wine", "mangohud": "mangohud", "gamemoderun": "gamemoderun"}
        self._heroic = [{"id": f"{k}:d{i}", "appid": f"d{i}", "kind": k, "name": n, "folder": "", "size": int(s), "last": int(now - d * 86400), "minutes": m, "ready": True, "cover": "", "hero": ""}
                        for i, (k, n, m, d, s) in enumerate([("epic", "Cinder Circuit", 1480, 1, 44e9), ("epic", "Marrow Deep", 210, 20, 7e9), ("gog", "Old Kings' Road", 2890, 3, 12e9),
                                                             ("gog", "Tinker's Almanac", 35, 60, 600e6), ("amazon", "Saltwind", 120, 8, 5e9)])]
        self._profiles = {"1000": {"fps": "60", "fsr": True, "gamemode": True}, "1001": {"fps": "120", "proton": "GE-Proton10-25"}}
        self._opts = {"1000": f"{steam_side(False) / 'huginn-game'} %command%"}
        self._compat = {"1001": "proton_experimental"}
        self._hhomes = [Path("/demo")]
        self._roots = [Path("/demo")]
        self._picked = "own1"
        self._running = {}

    def bg(self, work, then=None) -> None:
        def go():
            try:
                result = work()
            except Exception as err:
                result = err
            if then:
                self._back.emit(lambda: then(result))
        threading.Thread(target=go, daemon=True).start()

    # ---- looking around
    @Slot()
    def refresh(self) -> None:
        if self._demo:
            return

        def look():
            roots = steam_roots()
            have = {tool: shutil.which(tool) or "" for tool in self.TOOLS}
            games, accounts = [], []
            for root in roots[:1]:
                games = steam_games(root)
                accounts = steam_accounts(root, {g["appid"]: g["name"] for g in games})
                active = next((a for a in accounts if a["active"]), None)
                played = account_playtime(root, active["id"]) if active else {}
                for g in games:
                    g["minutes"], last = played.get(g["appid"], (0, 0))
                    g["last"] = max(g["last"], last)
            homes = heroic_homes()
            heroic, seen = [], set()
            for cfg in homes:
                for g in heroic_games(cfg):
                    if g["id"] not in seen:
                        seen.add(g["id"])
                        heroic.append(g)
            opts, compat = (launch_options(roots[0]), compat_tools(roots[0])) if roots else ({}, {})
            return roots, have, games, accounts, find_protons(roots), heroic, homes, opts, compat

        def done(result):
            if isinstance(result, Exception):
                self.said.emit(f"Couldn't read the launchers' files: {result}", True)
                return
            self._roots, self._have, self._steam, self._accounts, self._protons, self._heroic, self._hhomes, self._opts, self._compat = result
            if not self._find(self._picked):
                self._picked = ""
            self.changed.emit()
        self.bg(look, done)

    def _find(self, ident: str):
        return next((g for g in self._own + self._steam + self._heroic if g["id"] == ident), None)

    def _profile(self, game: dict) -> dict:
        if game.get("kind") == "steam":
            return dict(DEFAULTS, **self._profiles.get(game["appid"], {}))
        if game.get("kind") in SHOPS:
            return dict(DEFAULTS)
        return dict(DEFAULTS, **{k: game[k] for k in DEFAULTS if k in game})

    def _face(self, g: dict) -> dict:
        kind = g.get("kind") if g.get("kind") in LAUNCHED else "own"
        steam = kind != "own"                                     # "someone else starts it": Steam, or Heroic for the three shops
        minutes = g.get("minutes", 0) if steam else g.get("played", 0) / 60
        runner = None if steam else pick_runner(g, self._protons, self._have)
        return {"id": g["id"], "kind": kind, "shop": {"steam": "Steam", "own": "Yours"}.get(kind) or SHOPS[kind][0], "via": "" if kind == "own" else "Steam" if kind == "steam" else "Heroic", "name": g["name"], "cover": _url(g.get("cover", "")), "hero": _url(g.get("hero", "")),
                "hours": hours_words(minutes), "minutes": minutes, "last": ago_words(g.get("last", 0)), "stamp": g.get("last", 0), "size": size_words(g.get("size", 0)),
                "ready": g.get("ready", True) if steam else (self._demo or os.path.isfile(g["exe"])), "running": g["id"] in self._running,
                "where": g.get("folder", "") if steam else g["exe"], "runnerName": ("Steam" if kind == "steam" else "Heroic") if steam else runner["name"], "canRun": steam or runner["kind"] != "none",
                "windows": (not steam) and str(g["exe"]).lower().endswith(WINDOWS)}

    def _all(self) -> list:
        faces = [self._face(g) for g in self._own + self._steam + self._heroic]
        return sorted(faces, key=lambda f: (-f["stamp"], f["name"].lower()))

    def _get_games(self) -> list:
        words = self._query.lower().split()
        out = []
        for f in self._all():
            if self._filter == "running" and not f["running"] or self._filter not in ("all", "running") and f["kind"] != self._filter:
                continue
            if all(w in f["name"].lower() for w in words):
                out.append(f)
        return out

    def _get_current(self) -> dict:
        g = self._find(self._picked)
        if not g:
            return {}
        face = self._face(g)
        profile = self._profile(g)
        face.update(profile)
        face["dllList"] = [{"name": k, "how": v} for k, v in sorted((profile.get("dlls") or {}).items())]
        face["line"] = steam_launch_options(profile, self._have, self._steam_flatpak()) if face["kind"] == "steam" else ""
        if face["kind"] == "steam":
            face.update(self._steam_state(g))
        face["prefix"] = "" if face["kind"] != "own" else str(g.get("prefix") or DATA_HOME / "games" / "bottles" / g["id"])
        return face

    # ---- Steam games: Huginn's settings through Launch Options (set up once) and Proton
    def _custom(self, appid: str) -> bool:
        stored = self._profiles.get(appid, {})
        return any(k != "proton" and stored.get(k, DEFAULTS[k]) != DEFAULTS[k] for k in DEFAULTS)

    def _steam_state(self, g: dict) -> dict:
        appid, stored = g["appid"], self._profiles.get(g["appid"], {})
        now = self._compat.get(appid, "")
        want = stored["proton"] if "proton" in stored else now
        hooked = "huginn-game" in self._opts.get(appid, "")
        return {"proton": want, "protonNow": now, "hooked": hooked,
                "needsHook": self._custom(appid) and not hooked, "needsProton": "proton" in stored and stored["proton"] != now}

    def _pending(self) -> tuple:
        hooks = [g["appid"] for g in self._steam if self._custom(g["appid"]) and "huginn-game" not in self._opts.get(g["appid"], "")]
        protons = {g["appid"]: self._profiles[g["appid"]]["proton"] for g in self._steam
                   if "proton" in self._profiles.get(g["appid"], {}) and self._profiles[g["appid"]]["proton"] != self._compat.get(g["appid"], "")}
        return hooks, protons

    def _screen(self) -> tuple:
        from PySide6.QtGui import QGuiApplication
        scr = QGuiApplication.primaryScreen() if QGuiApplication.instance() else None
        if not scr:
            return None
        ratio = scr.devicePixelRatio() or 1
        return (round(scr.size().width() * ratio), round(scr.size().height() * ratio))

    def _write_side(self, g: dict) -> Path:
        """This Steam game's settings for huginn-game (written any time; Steam reads them when the game starts)."""
        flat = self._steam_flatpak()
        script = steam_game_script(self._profile(g), self._have, flat, self._screen())
        return write_steam_side(steam_side(flat), g["appid"], script)

    def _finish_steam_change(self, after=None) -> None:
        requested = self._steam_apply_requested
        self._steam_apply_requested = False
        hooks, protons = self._pending()
        if not hooks and not protons:
            self._steam_wait_announced = False
        elif requested:
            self._apply_steam(quiet=True, after=after)
            return
        if after:
            after(True)

    def _apply_steam(self, quiet: bool = False, after=None) -> None:
        """What's waiting for Steam to be closed: Huginn's line in Launch Options, and Protons. Asks only if Steam
        is open (it would put its own copy back when it closes)."""
        if self._demo or not self._roots or self._busy:
            return
        hooks, protons = self._pending()
        if not hooks and not protons:
            return
        root, wrapper = self._roots[0], str(steam_side(self._steam_flatpak()) / "huginn-game")
        self._busy = "steam-apply"
        self.changed.emit()

        def work():
            _require_steam_closed()
            hook_games(root, hooks, wrapper)
            if protons:
                set_compat_tools(root, protons)
            return launch_options(root), compat_tools(root)
        def done(result):
            self._busy = ""
            if isinstance(result, Exception):
                self._steam_apply_requested = False
                if isinstance(result, SteamOpen):
                    if not self._steam_wait_announced:
                        self._steam_wait_announced = True
                        self.said.emit("Your changes are saved in Games. Use Close Steam and Set Up to apply them.", False)
                else:
                    self.said.emit(f"Couldn't set this up in Steam. {result}", True)
                self.changed.emit()
                if after:
                    after(False)
                return
            self._opts, self._compat = result
            if not quiet:
                self.said.emit("Set up in Steam. These settings apply each time it starts.", False)
            self.changed.emit()
            self._finish_steam_change(after)
        self.bg(work, done)

    @Slot()
    def setUpInSteam(self) -> None:
        """Close Steam, write what's waiting, and start Steam again (in the background, as it was)."""
        if self._demo or not self._roots or self._busy:
            return
        cmd = self._steam_cmd()
        hooks, protons = self._pending()
        if not cmd or (not hooks and not protons):
            return
        root, wrapper = self._roots[0], str(steam_side(self._steam_flatpak()) / "huginn-game")
        try:
            for game in self._steam:
                if game["appid"] in hooks:
                    self._write_side(game)
        except OSError as err:
            self.said.emit(f"Couldn't save the game's settings for Steam. {err}", True)
            return
        self._busy = "steam-setup"
        self.changed.emit()

        def work():
            was = steam_running(strict=True)
            if was:
                subprocess.run(cmd + ["-shutdown"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
                for _ in range(60):
                    if not steam_running(strict=True):
                        break
                    time.sleep(0.5)
                else:
                    raise RuntimeError("Steam didn't close. Close it yourself and try again.")
                time.sleep(1)                                        # (it writes its files on the way out)
            hook_games(root, hooks, wrapper)
            if protons:
                set_compat_tools(root, protons)
            return was, launch_options(root), compat_tools(root)

        def done(result):
            self._busy = ""
            if isinstance(result, Exception):
                self._steam_apply_requested = False
                self.said.emit(str(result) if isinstance(result, RuntimeError) else f"Couldn't set this up in Steam: {result}", True)
                self.changed.emit()
                return
            was, self._opts, self._compat = result
            self.changed.emit()

            def finish(applied):
                if was:
                    self._steam_do("-silent")
                if applied:
                    self.said.emit("Set up in Steam. " + ("It's starting again. " if was else "") + "These settings apply each time the game starts.", False)

            self._finish_steam_change(finish)
        self.bg(work, done)

    def _steam_flatpak(self) -> bool:
        """Steam is Flathub's (its folder is in ~/.var/app), and the system has no Steam of its own."""
        return not self._have.get("steam") and any(".var/app/com.valvesoftware.Steam" in str(r) for r in self._roots)

    def _get_featured(self) -> dict:
        faces = self._all()
        running = [f for f in faces if f["running"]]
        return (running or faces or [{}])[0]

    def _get_accounts(self) -> list:
        return [dict(a, hours=hours_words(a["minutes"]), avatar=_url(a["avatar"]), seenWords=ago_words(a["seen"])) for a in self._accounts]

    def _get_runners(self) -> list:
        out = [{"id": "auto", "name": "Automatic"}] + [{"id": p["id"], "name": p["name"]} for p in self._protons]
        if self._have.get("wine"):
            out.append({"id": "wine", "name": "Wine"})
        return out + [{"id": "native", "name": "Run directly (a Linux game)"}]

    def _get_summary(self) -> dict:
        faces = self._all()
        minutes = sum(f["minutes"] for f in faces)
        count = lambda kind: sum(1 for g in self._heroic if g["kind"] == kind)
        return {"games": len(faces), "steam": len(self._steam), "epic": count("epic"), "gog": count("gog"), "amazon": count("amazon"), "own": len(self._own),
                "hours": hours_words(minutes) if minutes else "0 hours", "running": len(self._running)}

    def _get_shelves(self) -> list:
        """The rail: every place games come from, with how many are here. A shop with none still shows, greyed."""
        s = self._get_summary()
        return [{"id": "all", "name": "Everything", "count": s["games"], "ink": ""}, {"id": "steam", "name": "Steam", "count": s["steam"], "ink": "#66C0F4"},
                {"id": "epic", "name": "Epic", "count": s["epic"], "ink": "#C9CDD4"}, {"id": "gog", "name": "GOG", "count": s["gog"], "ink": "#B46BFF"},
                {"id": "amazon", "name": "Amazon", "count": s["amazon"], "ink": "#FF9F1C"}, {"id": "own", "name": "Yours", "count": s["own"], "ink": "#4ADE80"}]

    games = Property("QVariantList", _get_games, notify=changed)
    current = Property("QVariantMap", _get_current, notify=changed)
    featured = Property("QVariantMap", _get_featured, notify=changed)
    accounts = Property("QVariantList", _get_accounts, notify=changed)
    runners = Property("QVariantList", _get_runners, notify=changed)
    summary = Property("QVariantMap", _get_summary, notify=changed)
    shelves = Property("QVariantList", _get_shelves, notify=changed)
    heroicFound = Property(bool, lambda self: bool(self._hhomes), notify=changed)
    heroicInstalled = Property(bool, lambda self: bool(self._hhomes) or bool(self._have.get("heroic")), notify=changed)
    picked = Property(str, lambda self: self._picked, notify=changed)
    filter = Property(str, lambda self: self._filter, notify=changed)
    busy = Property(str, lambda self: self._busy, notify=changed)
    steamFound = Property(bool, lambda self: bool(self._roots), notify=changed)

    # ---- GE-Proton (the Proton-GE sheet)
    geChanged = Signal()

    def _ge_folder(self):
        return Path(self._roots[0]) / "compatibilitytools.d" if self._roots else None

    def _ge_view(self) -> dict:
        folder = self._ge_folder()
        st = getattr(self, "_ge", None) or {"latest": "", "busy": "", "fraction": 0.0, "error": ""}
        have = ge_installed(folder) if folder else []
        if self._demo:
            have = st.get("demoHave", ["GE-Proton10-20"])
        return {"steam": bool(folder) or self._demo, "installed": have, "latest": st["latest"], "busy": st["busy"], "fraction": st["fraction"],
                "error": st["error"], "upToDate": bool(st["latest"]) and st["latest"] in have}
    ge = Property("QVariantMap", _ge_view, notify=geChanged)

    def _ge_set(self, **kw) -> None:
        self._ge = dict(getattr(self, "_ge", None) or {"latest": "", "busy": "", "fraction": 0.0, "error": ""}, **kw)
        self.geChanged.emit()

    @Slot()
    def geCheck(self) -> None:
        """What the newest GE-Proton is (asked of GitHub)."""
        if self._demo:
            self._ge_set(latest="GE-Proton10-25", release={"tag": "GE-Proton10-25"})
            return
        self._ge_set(busy="checking", error="")

        def done(result):
            if isinstance(result, Exception):
                self._ge_set(busy="", error=f"Couldn't ask GitHub for the newest GE-Proton: {getattr(result, 'reason', result)}")
            else:
                self._ge_set(busy="", latest=result["tag"], release=result)
        self.bg(ge_latest, done)

    @Slot()
    def geInstall(self) -> None:
        """Download the newest GE-Proton into Steam's compatibilitytools.d (about 500 MB)."""
        rel, folder = (getattr(self, "_ge", None) or {}).get("release"), self._ge_folder()
        if self._demo:
            self._ge_set(demoHave=["GE-Proton10-25", "GE-Proton10-20"])
            self.said.emit("GE-Proton10-25 is installed. Restart Steam, then choose it in a game's Properties › Compatibility.", False)
            return
        if not rel or not folder or (getattr(self, "_ge", None) or {}).get("busy"):
            return
        self._ge_set(busy="downloading", fraction=0.0, error="")
        last = [0.0]

        def progress(got, total):
            f = got / total if total else 0.0
            if f - last[0] >= 0.01:
                last[0] = f
                self._back.emit(lambda: self._ge_set(fraction=f))

        def done(result):
            if isinstance(result, Exception):
                self._ge_set(busy="", error=str(result) if isinstance(result, ValueError) else f"The download stopped: {getattr(result, 'reason', result)}")
                return
            self._ge_set(busy="", fraction=1.0)
            self.said.emit(f"{result} is installed. Restart Steam, then choose it in a game's Properties › Compatibility.", False)
            self.refresh()
        self.bg(lambda: ge_install(rel, folder, progress), done)

    @Slot(str)
    def geRemove(self, name: str) -> None:
        folder = self._ge_folder()
        if not GE_NAME.match(name):
            return
        if self._demo:
            self._ge_set(demoHave=[n for n in self._ge_view()["installed"] if n != name])
            return
        if folder and (folder / name).is_dir():
            shutil.rmtree(folder / name, ignore_errors=True)
            self.geChanged.emit()
            self.said.emit(f"{name} is gone. Games set to use it go back to Steam's own Proton.", False)
            self.refresh()
    steamInstalled = Property(bool, lambda self: bool(self._roots) or bool(self._have.get("steam")), notify=changed)
    # Game Mode (huginn-game-session): Steam's big-screen interface in gamescope in the desktop's place
    gameModeReady = Property(bool, lambda self: bool(shutil.which("gamescope", path=os.environ.get("PATH", "") + ":/usr/games")) and not self._demo_mode(), notify=changed)

    def _demo_mode(self) -> bool:
        return bool(getattr(self, "_demo", False))

    @Slot()
    def gameMode(self) -> None:
        """Switch to Game Mode: the session daemon ends the desktop and huginn-session starts Game Mode."""
        try:
            subprocess.Popen(["gdbus", "call", "--session", "-d", "org.huginn.Session", "-o", "/org/huginn/Session",
                              "-m", "org.huginn.Session.Do", "gamemode"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            self.said.emit("Game Mode couldn't be started from here.", True)
    tools = Property("QVariantMap", lambda self: {"mangohud": bool(self._have.get("mangohud")), "gamemode": bool(self._have.get("gamemoderun")), "wine": bool(self._have.get("wine")),
                                                  "proton": len(self._protons), "umu": bool(self._have.get("umu-run")),
                                                  "gamescope": bool(self._have.get("gamescope")), "steamFlatpak": self._steam_flatpak()}, notify=changed)
    syncs = Property("QVariantList", lambda self: [{"id": k, "name": v} for k, v in SYNC.items()], constant=True)
    fpsCaps = Property("QVariantList", lambda self: [{"id": k, "name": v} for k, v in FPS_CAPS], constant=True)
    steamTools = Property("QVariantList", lambda self: self._get_steamTools(), notify=changed)
    steamOpen = Property(bool, lambda self: not self._demo and steam_running(), notify=changed)
    langs = Property("QVariantList", lambda self: [{"id": k, "name": v} for k, v in LANGS], constant=True)
    listing = Property("QVariantList", lambda self: self._listing, notify=changed)
    folder = Property(str, lambda self: self._folder, notify=changed)

    @Slot(str)
    def choose(self, ident: str) -> None:
        self._picked = ident if self._find(ident) else ""
        self.changed.emit()

    @Slot(str)
    def setFilter(self, name: str) -> None:
        self._filter = name if name in ("all", "steam", "epic", "gog", "amazon", "own", "running") else "all"
        self.changed.emit()

    @Slot(str)
    def search(self, text: str) -> None:
        self._query = text
        self.changed.emit()

    # ---- your own games
    @Slot(str)
    def browse(self, path: str) -> None:
        """Folders, and files that could be a game, in `path` (for the Add a Game sheet)."""
        folder = Path(path or Path.home()).expanduser()
        if not folder.is_dir():
            folder = Path.home()
        rows = []
        try:
            entries = sorted(folder.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError:
            entries = []
        for entry in entries:
            if entry.name.startswith("."):
                continue
            try:
                if entry.is_dir():
                    rows.append({"name": entry.name, "path": str(entry), "dir": True})
                elif entry.suffix.lower() in WINDOWS[:1] or entry.suffix.lower() in (".appimage", ".x86_64", ".sh") or (entry.suffix == "" and os.access(entry, os.X_OK)):
                    rows.append({"name": entry.name, "path": str(entry), "dir": False})
            except OSError:
                continue
            if len(rows) >= 400:
                break
        self._folder, self._listing = str(folder), rows
        self.changed.emit()

    @Slot()
    def browseUp(self) -> None:
        self.browse(str(Path(self._folder).parent))

    @Slot(str)
    def addGame(self, path: str) -> None:
        path = QUrl(path).toLocalFile() if path.startswith("file:") else path
        if self._demo:
            return
        if not os.path.isfile(path):
            self.said.emit("That isn't a file.", True)
            return
        path = os.path.abspath(path)
        if any(g["exe"] == path for g in self._own):
            self._picked = next(g["id"] for g in self._own if g["exe"] == path)
            self.said.emit("That game is already here.", False)
            self.changed.emit()
            return
        game = dict(DEFAULTS, id=uuid.uuid4().hex[:12], name=game_name(path), exe=path, played=0, last=0, added=int(time.time()), dlls={})
        self._own.append(game)
        self._picked = game["id"]
        self._keep()
        self.changed.emit()
        runner = pick_runner(game, self._protons, self._have)
        self.said.emit(f"Added {game['name']}." if runner["kind"] != "none" else f"Added {game['name']}. It's a Windows game: it needs Steam (for Proton) or Wine to run.", runner["kind"] == "none")

    @Slot(str)
    def removeGame(self, ident: str) -> None:
        """Takes one of your own games off the shelf. Its files, saves and bottle stay where they are."""
        if ident in self._running:
            self.said.emit("Stop the game first.", True)
            return
        before = len(self._own)
        self._own = [g for g in self._own if g["id"] != ident]
        if len(self._own) != before:
            if self._picked == ident:
                self._picked = ""
            self._keep()
            self.changed.emit()

    @Slot(str, str)
    def rename(self, ident: str, name: str) -> None:
        g = self._find(ident)
        name = " ".join(name.split())[:80]
        if g and g.get("kind") not in LAUNCHED and name:
            g["name"] = name
            self._keep()
            self.changed.emit()

    @Slot(str, str, "QVariant")
    def setOption(self, ident: str, key: str, value) -> None:
        g = self._find(ident)
        if not g or key not in DEFAULTS or key == "dlls" or g.get("kind") in SHOPS:
            return
        if key == "proton" and g.get("kind") != "steam":
            return
        if isinstance(DEFAULTS[key], bool):
            value = bool(value)
        else:
            value = str(value)[:4000]
            if key == "sync" and value not in SYNC or key == "lang" and value not in dict(LANGS) or key == "fps" and value not in dict(FPS_CAPS):
                return
            if key == "runner" and value not in [r["id"] for r in self._get_runners()]:
                return
            if key == "proton" and value not in [t["id"] for t in self._get_steamTools()]:
                return
        profile = self._store(g)
        before = dict(profile)
        profile[key] = value
        if self._keep():
            self._changed_steam(g)
        elif g.get("kind") == "steam":
            profile.clear()
            profile.update(before)
        self.changed.emit()

    def _changed_steam(self, g: dict) -> None:
        """A Steam game's settings changed: its huginn-game settings now; Steam's own files when Steam is closed."""
        if g.get("kind") != "steam" or self._demo:
            return
        try:
            self._write_side(g)
        except OSError as err:
            self.said.emit(f"Couldn't save the game's settings for Steam: {err.strerror or err}", True)
            return
        if self._busy:
            self._steam_apply_requested = True
        else:
            self._apply_steam()

    def _get_steamTools(self) -> list:
        """The Protons a Steam game can be set to: Steam's own choice, then each one on this computer."""
        out, seen = [{"id": "", "name": "Steam's choice"}], {""}
        for p in self._protons:
            if self._demo:
                name = p["name"].replace(" ", "_").lower()
            else:
                cache = self.__dict__.setdefault("_tool_names", {})
                name = cache.get(p["path"]) or cache.setdefault(p["path"], steam_tool_name(Path(p["path"])))
            if name not in seen:
                seen.add(name)
                out.append({"id": name, "name": p["name"]})
        if self._demo:
            out.append({"id": "GE-Proton10-25", "name": "GE-Proton10-25"})
        return out

    def _store(self, g: dict) -> dict:
        return self._profiles.setdefault(g["appid"], {}) if g.get("kind") == "steam" else g

    @Slot(str, str, str)
    def setDll(self, ident: str, name: str, how: str) -> None:
        """how: native (the game's own copy first), builtin (Wine's), or "" to forget the preference."""
        g = self._find(ident)
        name = name.strip().lower().removesuffix(".dll")
        if g and g.get("kind") in SHOPS:
            return
        if not g or not DLL_NAME.match(name):
            if g:
                self.said.emit("A DLL's name is letters, digits, dots and dashes, like dinput8.", True)
            return
        store = self._store(g)
        before = dict(store)
        dlls = dict(store.get("dlls") or {})
        if how in ("native", "builtin"):
            dlls[name] = how
        else:
            dlls.pop(name, None)
        store["dlls"] = dlls
        if self._keep():
            self._changed_steam(g)
        elif g.get("kind") == "steam":
            store.clear()
            store.update(before)
        self.changed.emit()

    # ---- playing
    @Slot(str)
    def play(self, ident: str) -> None:
        g = self._find(ident)
        if not g or self._demo:
            return
        if ident in self._running:
            self.said.emit(f"{g['name']} is already running.", False)
            return
        if g.get("kind") == "steam":
            if self._steam_do(f"steam://rungameid/{g['appid']}"):
                self.said.emit(f"Asked Steam to start {g['name']}.", False)
            return
        if g.get("kind") in SHOPS:
            if self._heroic_do("--no-gui", f"heroic://launch/{SHOPS[g['kind']][1]}/{g['appid']}"):
                self.said.emit(f"Asked Heroic to start {g['name']}.", False)
            return
        if not os.path.isfile(g["exe"]):
            self.said.emit("The game's file isn't there any more. Was it moved, or on a drive that isn't plugged in?", True)
            return
        try:
            plan = build_launch(g, self._protons, self._have, str(self._roots[0]) if self._roots else "", self._screen())
            if plan["prefix"]:
                os.makedirs(plan["prefix"], exist_ok=True)
            logs = DATA_HOME / "games" / "logs"
            logs.mkdir(parents=True, exist_ok=True)
            if plan["runner"]["kind"] == "native" and not os.access(g["exe"], os.X_OK):
                os.chmod(g["exe"], os.stat(g["exe"]).st_mode | 0o100)             # a downloaded Linux game often isn't marked runnable
            with open(logs / f"{g['id']}.log", "wb") as log:
                proc = subprocess.Popen(plan["argv"], cwd=plan["cwd"], env=dict(os.environ, **plan["env"]), stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        except (OSError, ValueError) as err:
            self.said.emit(f"Couldn't start {g['name']}: {getattr(err, 'strerror', None) or err}", True)
            return
        self._running[ident] = {"proc": proc, "since": time.time()}
        g["last"] = int(time.time())
        self._keep()
        self.changed.emit()

    def _tick(self) -> None:
        ended = [ident for ident, run in self._running.items() if run["proc"].poll() is not None]
        for ident in ended:
            run = self._running.pop(ident)
            g = self._find(ident)
            took = time.time() - run["since"]
            if g:
                g["played"] = g.get("played", 0) + int(took)
                g["last"] = int(time.time())
                if run["proc"].returncode not in (0, None) and took < 8 and not run.get("stopped"):
                    self.said.emit(f"{g['name']} stopped straight away. Its log is in {DATA_HOME / 'games' / 'logs'}; another compatibility layer in its profile may help.", True)
        if ended:
            self._keep()
            self.changed.emit()

    @Slot(str)
    def stop(self, ident: str) -> None:
        run = self._running.get(ident)
        if not run:
            return
        run["stopped"] = True
        try:
            os.killpg(run["proc"].pid, signal.SIGTERM)
        except (OSError, ProcessLookupError):
            pass
        QTimer.singleShot(5000, lambda: self._force(ident, run))

    def _force(self, ident: str, run: dict) -> None:
        if self._running.get(ident) is run and run["proc"].poll() is None:
            try:
                os.killpg(run["proc"].pid, signal.SIGKILL)
            except (OSError, ProcessLookupError):
                pass

    def leaving(self) -> None:
        """The window is closing. Games keep running; note the time played so far so it isn't lost."""
        for ident, run in self._running.items():
            g = self._find(ident)
            if g:
                g["played"] = g.get("played", 0) + int(time.time() - run["since"])
        if self._running:
            self._keep()

    # ---- Steam itself
    def _steam_cmd(self) -> list:
        if self._have.get("steam"):
            return [self._have["steam"]]
        if self._have.get("flatpak") and any("com.valvesoftware.Steam" in str(r) for r in self._roots):
            return [self._have["flatpak"], "run", "com.valvesoftware.Steam"]
        return []

    def _steam_do(self, *words) -> bool:
        cmd = self._steam_cmd()
        if not cmd:
            self.said.emit("Steam isn't installed. Get it from the App Store.", True)
            return False
        try:
            subprocess.Popen(cmd + list(words), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            return True
        except OSError as err:
            self.said.emit(f"Couldn't start Steam: {err.strerror or err}", True)
            return False

    @Slot()
    def openSteam(self) -> None:
        self._steam_do()

    def _heroic_do(self, *words) -> bool:
        if self._have.get("heroic"):
            cmd = [self._have["heroic"]]
        elif self._have.get("flatpak") and any("com.heroicgameslauncher.hgl" in str(h) for h in self._hhomes):
            cmd = [self._have["flatpak"], "run", "com.heroicgameslauncher.hgl"]
        else:
            self.said.emit("Heroic isn't installed. Get it from the App Store.", True)
            return False
        try:
            subprocess.Popen(cmd + list(words), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            return True
        except OSError as err:
            self.said.emit(f"Couldn't start Heroic: {err.strerror or err}", True)
            return False

    @Slot()
    def openHeroic(self) -> None:
        self._heroic_do()

    @Slot()
    def getHeroic(self) -> None:
        self._open_app("store", "heroic")

    @Slot(str)
    def steamProperties(self, ident: str) -> None:
        g = self._find(ident)
        if g and g.get("kind") == "steam":
            self._steam_do(f"steam://gameproperties/{g['appid']}")

    @Slot()
    def getSteam(self) -> None:
        self._open_app("store", "steam")

    def _open_app(self, *words) -> None:
        import sys
        try:
            subprocess.Popen([sys.executable, str(HERE / "huginn_app.py"), *words], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as err:
            self.said.emit(f"Couldn't open it: {err.strerror or err}", True)

    @Slot(str)
    def showFolder(self, ident: str) -> None:
        g = self._find(ident)
        if not g:
            return
        folder = g.get("folder") if g.get("kind") in LAUNCHED else os.path.dirname(g["exe"])
        if folder and os.path.isdir(folder):
            self._open_app("files", folder)
        else:
            self.said.emit("That folder isn't there.", True)

    @Slot(str)
    def copyLine(self, ident: str) -> None:
        from PySide6.QtGui import QGuiApplication
        line = self._get_current().get("line", "") if ident == self._picked else ""
        if line:
            QGuiApplication.clipboard().setText(line)
            self.said.emit("Copied. Paste it into the game's Launch Options in Steam.", False)

    @Slot(str)
    def switchAccount(self, steamid: str) -> None:
        """Close Steam, tell it which account was last here, and start it again. If Steam doesn't remember that
        account's password it asks for it in its own window; this app never sees it."""
        account = next((a for a in self._accounts if a["id"] == steamid), None)
        if self._demo or not account or not self._roots or self._busy:
            return
        if account["active"]:
            self.said.emit(f"Steam is already set to {account['name']}.", False)
            return
        if not self._steam_cmd():
            self.said.emit("Steam isn't installed.", True)
            return
        root, cmd = self._roots[0], self._steam_cmd()
        self._busy = "switching"
        self.changed.emit()

        def work():
            if steam_running(strict=True):
                subprocess.run(cmd + ["-shutdown"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
                for _ in range(40):
                    if not steam_running(strict=True):
                        break
                    time.sleep(0.5)
                else:
                    raise RuntimeError("Steam didn't close. Close it yourself and try again.")
            return switch_account(root, steamid)

        def done(result):
            self._busy = ""
            if isinstance(result, Exception):
                self._steam_apply_requested = False
                self.said.emit(str(result) if isinstance(result, (ValueError, RuntimeError)) else f"Couldn't switch: {result}", True)
                self.changed.emit()
                return
            def finish(_applied):
                self._steam_do()
                self.said.emit(f"Steam is starting as {account['name']}." + ("" if account["remembered"] else " It may ask for the password."), False)
                self.refresh()

            self._finish_steam_change(finish)
        self.bg(work, done)


def steam_running(*, strict=False) -> bool:
    try:
        result = subprocess.run(["pgrep", "-x", "steam"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        if result.returncode not in (0, 1):
            raise OSError("Couldn't check if Steam is running.")
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError) as err:
        if strict:
            raise RuntimeError("Games couldn't verify that Steam is closed.") from err
        return False


def _url(path: str) -> str:
    return QUrl.fromLocalFile(path).toString() if path else ""
