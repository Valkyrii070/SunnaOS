"""Shipping a game from Forge: its builds uploaded to itch.io (butler) and Steam (SteamPipe, through steamcmd).

Where each build goes is the project's, kept in .huginn-ship.json beside it so the whole team ships the same way:

    {"version": "",                                     (else read from the project: Godot's config/version,
                                                         Unreal's ProjectVersion, package.json, Cargo.toml)
     "exclude": ["*.pdb", "*.debug"],                   (left out of every upload)
     "itch": {"project": "studio/atelier",
              "channels": [{"folder": "build/windows", "channel": "windows"}, {"folder": "build/linux", "channel": "linux"}]},
     "steam": {"app": "1234560", "branch": "beta",
               "depots": [{"folder": "build/windows", "depot": "1234561"}, {"folder": "build/linux", "depot": "1234562"}]}}

Who signs in is each person's own (~/.config/huginn/ship.json: the Steam account that uploads, where butler and
steamcmd are). Signing in happens in Forge's terminal, typed by you: `butler login` finishes in the browser;
`steamcmd +login NAME` asks for the password and the Steam Guard code once, and Steam remembers it after that.

    huginn_ship.py push ROOT --to itch|steam|all [--check]     upload (or, with --check, only say what would go)
    huginn_ship.py notes ROOT                                  the patch notes: commits since the last release

Before anything goes up, each folder is looked over: there, not empty, holding a program for its platform, nothing
that shouldn't ship (debug symbols, steam_appid.txt in a Steam build, a .git folder). Steam's build is described in
an app build script written here (inline depots, Desc, SetLive for a branch: the default branch is only set live on
Steamworks' site); butler pushes with --userversion and --if-changed. Each release is kept (version, commit, notes,
what went where and its build number) in ~/.local/share/huginn/ship/, and can be tagged in Git.

Neither tool is in Huginn OS: Get butler fetches it from itch.io's own server (broth), Get steamcmd Valve's from
Valve's; Ubuntu's steamcmd package, or the one in a Steamworks SDK you have, are found too.
"""
from __future__ import annotations

import fnmatch
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

CONFIG_NAME = ".huginn-ship.json"
USER = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "huginn" / "ship.json"
DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "huginn" / "ship"
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "huginn" / "ship"
TOOLS = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "huginn" / "tools"
BUTLER_VERSION = "15.24.0"
BUTLER_URL = f"https://broth.itch.zone/butler/linux-amd64/{BUTLER_VERSION}/archive/default"
# https://broth.itch.zone/butler/linux-amd64/15.24.0/archive/default (2026-12-11)
# hash computed on download; vendor publishes no checksum
BUTLER_SHA256 = "bee1d708b5ed3dc7efcda3b5416ad5ca87a04d7e5fb6ebada510f3ba0cba3b69"
# Valve's 2018-01-05 Linux bootstrap archive has no versioned URL. The digest pins its exact bytes.
# https://steamcdn-a.akamaihd.net/client/installer/steamcmd_linux.tar.gz (2026-12-11)
# hash computed on download; vendor publishes no checksum for this bootstrap tarball
STEAMCMD_URL = "https://steamcdn-a.akamaihd.net/client/installer/steamcmd_linux.tar.gz"
STEAMCMD_SHA256 = "cebf0046bfd08cf45da6bc094ae47aa39ebf4155e5ede41373b579b8f1071e7c"
_DOWNLOAD_HOSTS = frozenset((
    "broth.itch.zone", "itchio-mirror.cb031a832f44726753d6267436f3b414.r2.cloudflarestorage.com",
    "steamcdn-a.akamaihd.net", "github.com", "release-assets.githubusercontent.com",
))
_MAX_DOWNLOAD = 400 * 2**20
EXCLUDE = ["*.pdb", "*.debug", "*.dSYM", ".DS_Store", "Thumbs.db", "desktop.ini"]
PLATFORMS = {"windows": ("windows", "win"), "linux": ("linux",), "mac": ("mac", "osx"), "android": ("android",), "web": ("html", "html5", "web")}


# ------------------------------------------------------------------------------------------- what's kept
def load_project(root) -> dict:
    try:
        got = json.loads((Path(root) / CONFIG_NAME).read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def save_project(root, cfg: dict) -> None:
    import huginn_store
    huginn_store.write_json(Path(root) / CONFIG_NAME, cfg, mode=None, indent=1, trailing_newline=True)


def load_user() -> dict:
    try:
        got = json.loads(USER.read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def save_user(cfg: dict) -> None:
    USER.parent.mkdir(parents=True, exist_ok=True)
    USER.write_text(json.dumps(cfg, indent=1), encoding="utf-8")


def project_key(root) -> str:
    import hashlib
    r = str(Path(root).resolve())
    return f"{re.sub(r'[^a-z0-9]+', '-', Path(r).name.lower()).strip('-') or 'game'}-{hashlib.sha1(r.encode('utf-8', 'replace')).hexdigest()[:8]}"


def history(root) -> list:
    try:
        rows = json.loads((DATA / f"{project_key(root)}.json").read_text(encoding="utf-8"))
        return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
    except (OSError, ValueError):
        return []


def record(root, entry: dict) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    p = DATA / f"{project_key(root)}.json"
    rows = (history(root) + [entry])[-200:]
    import huginn_store
    huginn_store.write_json(p, rows, mode=None, indent=1)


def next_release(root) -> dict:
    """The version and patch notes typed in Forge's Ship sheet for the next release ({} when there are none)."""
    try:
        got = json.loads((DATA / f"{project_key(root)}-next.json").read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def save_next(root, version: str, notes: str, tag: bool = False) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / f"{project_key(root)}-next.json").write_text(json.dumps({"version": version, "notes": notes, "tag": tag}, indent=1), encoding="utf-8")


# ------------------------------------------------------------------------------------------- the project
def detect_version(root) -> str:
    root = Path(root)
    import configparser
    try:
        text = (root / "project.godot").read_text(encoding="utf-8", errors="replace")
        m = re.search(r'^config/version\s*=\s*"([^"]+)"', text, re.M)
        if m:
            return m.group(1)
    except OSError:
        pass
    ini = root / "Config/DefaultGame.ini"
    if ini.is_file():
        cp = configparser.ConfigParser(strict=False, interpolation=None)
        try:
            cp.read(ini, encoding="utf-8")
            v = cp.get("/Script/EngineSettings.GeneralProjectSettings", "ProjectVersion", fallback="")
            if v:
                return v
        except configparser.Error:
            pass
    try:
        v = json.loads((root / "package.json").read_text(encoding="utf-8")).get("version")
        if isinstance(v, str) and v:
            return v
    except (OSError, ValueError, AttributeError):
        pass
    try:
        m = re.search(r'^\[package\][^\[]*?^version\s*=\s*"([^"]+)"', (root / "Cargo.toml").read_text(encoding="utf-8"), re.M | re.S)
        if m:
            return m.group(1)
    except OSError:
        pass
    return ""


def _git(root, *args) -> str:
    try:
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=20)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def default_notes(root, limit: int = 40) -> str:
    """What changed since the last release (its commit, else the last tag): a line a commit, merges left out."""
    last = next((h.get("commit") for h in reversed(history(root)) if h.get("commit") and not h.get("check")
                 and all(r.get("ok") for r in h.get("results") or [{}])), "")
    if last and _git(root, "cat-file", "-t", last) != "commit":          # (a release from a history that's since been rewritten)
        last = ""
    last = last or _git(root, "describe", "--tags", "--abbrev=0")
    span = [f"{last}..HEAD"] if last else []
    subjects = _git(root, "log", "--no-merges", "--format=%s", f"-{limit}", *span)
    return "\n".join(f"- {s}" for s in subjects.splitlines() if s.strip())


def suggestions(root) -> list:
    """Folders that look like builds: [{"folder" (relative), "platform", "from"}]."""
    import huginn_protontest as pt
    root = Path(root)
    out, seen = [], set()

    def add(folder: Path, platform: str, where: str):
        try:
            rel = str(folder.resolve().relative_to(root.resolve()))
        except ValueError:
            rel = str(folder)
        if rel not in seen and rel != ".":
            seen.add(rel)
            out.append({"folder": rel, "platform": platform, "from": where, "there": folder.is_dir()})
    import configparser
    cp = configparser.ConfigParser(strict=False, interpolation=None)
    try:
        cp.read(root / "export_presets.cfg", encoding="utf-8")
    except (configparser.Error, OSError):
        pass
    for sec in cp.sections():
        if re.fullmatch(r"preset\.\d+", sec):
            plat = cp.get(sec, "platform", fallback="").strip('"').lower()
            path = cp.get(sec, "export_path", fallback="").strip('"').replace("res://", "")
            if path:
                kind = "windows" if plat.startswith("windows") else "linux" if plat.startswith(("linux", "x11")) else "mac" if plat.startswith("mac") \
                    else "web" if plat.startswith("web") or plat.startswith("html") else "android" if plat.startswith("android") else ""
                if kind:
                    add(root / os.path.dirname(path), kind, f"Godot: {cp.get(sec, 'name', fallback='').strip(chr(34))}")
    for base in ("Packaged", "Saved/StagedBuilds", "Builds", "build", "builds", "export", "dist"):
        d = root / base
        if not d.is_dir():
            continue
        for sub in sorted(d.iterdir()):
            if sub.is_dir():
                name = sub.name.lower()
                kind = next((k for k, words in PLATFORMS.items() if any(name.startswith(w) or name.endswith(w) for w in words + (k,))), "")
                if kind:
                    add(sub, kind, "Unreal" if base in ("Packaged", "Saved/StagedBuilds") else f"in {base}/")
    for b in pt.windows_builds(root):
        add(Path(b["exe"]).parent, "windows", b["from"])
    return out


# ------------------------------------------------------------------------------------------- looking a build over
def _is_elf(p: Path) -> bool:
    try:
        with open(p, "rb") as f:
            return f.read(4) == b"\x7fELF"
    except OSError:
        return False


def look_over(folder: Path, platform: str, steam: bool = False, exclude: list = (), budget: int = 200000) -> dict:
    """{"files", "bytes", "problems": [(level, text)]} for one folder about to go up."""
    out = {"files": 0, "bytes": 0, "problems": []}
    folder = Path(folder)
    if not folder.is_dir():
        out["problems"].append(("error", f"{folder} isn't there. Export or package the build first."))
        return out
    exes, debug, appid, gitdir, big = [], [], False, False, []
    for dirpath, dirnames, filenames in os.walk(folder):
        if ".git" in dirnames:
            gitdir = True
            dirnames.remove(".git")
        for name in filenames:
            budget -= 1
            if budget <= 0:
                break
            p = Path(dirpath) / name
            rel = str(p.relative_to(folder))
            if any(fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(rel, pat) for pat in exclude):
                if name.endswith((".pdb", ".debug")):
                    debug.append(rel)
                continue
            try:
                size = p.stat().st_size
            except OSError:
                continue
            out["files"] += 1
            out["bytes"] += size
            if name.lower() == "steam_appid.txt":
                appid = True
            if name.lower().endswith(".exe") or (platform == "linux" and os.access(p, os.X_OK) and _is_elf(p)) or name.endswith(".app") or ".app/" in rel:
                exes.append(rel)
            if size > 4 * 2**30:
                big.append(rel)
    if out["files"] == 0:
        out["problems"].append(("error", f"{folder.name} is empty. Export or package the build first."))
        return out
    if platform == "windows" and not any(e.lower().endswith(".exe") for e in exes):
        out["problems"].append(("error", f"There's no .exe in {folder.name}: is it the Windows build?"))
    if platform == "linux" and not any(not e.lower().endswith(".exe") for e in exes):
        out["problems"].append(("warning", f"No Linux program in {folder.name} (an executable ELF file): is it the Linux build?"))
    if steam and appid:
        out["problems"].append(("warning", "steam_appid.txt is in the build. It's for running outside Steam while developing; leave it out of what ships."))
    if gitdir:
        out["problems"].append(("warning", "A .git folder is in the build: it's left out."))
    if debug:
        out["problems"].append(("note", f"{len(debug)} debug file" + ("" if len(debug) == 1 else "s") + " (.pdb, .debug) left out."))
    for b in big[:3]:
        out["problems"].append(("note", f"{b} is over 4 GB: uploads take a while; Steam and itch.io both only send what changed after the first."))
    return out


def size_words(n: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} GB"


def platform_of(name: str) -> str:
    low = (name or "").lower()
    return next((k for k, words in PLATFORMS.items() if any(re.search(rf"(^|[-_]){w}($|[-_])", low) for w in words)), "")


# ------------------------------------------------------------------------------------------- Steam's script
def vdf_quote(text: str) -> str:
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'


def app_build(app: str, depots: list, root: Path, desc: str, output: Path, branch: str = "", preview: bool = False, exclude: list = ()) -> str:
    """Steam's app build script, its depots inline (partner.steamgames.com/doc/sdk/uploading)."""
    q = vdf_quote
    lines = ['"AppBuild"', "{", f"\t\"AppID\" {q(app)}", f"\t\"Desc\" {q(desc[:200])}", f"\t\"ContentRoot\" {q(str(root))}", f"\t\"BuildOutput\" {q(str(output))}"]
    if preview:
        lines.append('\t"Preview" "1"')
    if branch and branch.lower() != "default":
        lines.append(f"\t\"SetLive\" {q(branch)}")
    lines += ['\t"Depots"', "\t{"]
    for d in depots:
        lines += [f"\t\t{q(d['depot'])}", "\t\t{", f"\t\t\t\"ContentRoot\" {q(str((Path(root) / d['folder']).resolve()))}",
                  '\t\t\t"FileMapping"', "\t\t\t{", '\t\t\t\t"LocalPath" "*"', '\t\t\t\t"DepotPath" "."', '\t\t\t\t"Recursive" "1"', "\t\t\t}"]
        for pat in list(exclude) + [".git"]:
            lines.append(f"\t\t\t\"FileExclusion\" {q(pat)}")
        lines.append("\t\t}")
    lines += ["\t}", "}"]
    return "\n".join(lines) + "\n"


STEAM_HINTS = [
    (r"Login Failure: Account Logon Denied|Two-factor|Steam Guard|set_steam_guard_code", "Steam wants the Steam Guard code: sign in again from the Ship sheet (Forge's terminal asks for it)."),
    (r"Login Failure: Invalid Password|Invalid Password", "Steam didn't take the password: sign in again from the Ship sheet."),
    (r"Not logged on|password required|Cached credentials not found", "Nobody is signed in to steamcmd here yet: Sign In on the Ship sheet first."),
    (r"Rate Limit Exceeded", "Steam has had too many sign-in attempts from here: wait a while before trying again."),
    (r"Failed to get application info|check login and subscription", "Steam doesn't let this account build that app: check the app ID, and that the account has Edit App Metadata and Publish rights in Steamworks."),
    (r"status = 6|DepotBuild for .* failed", "A depot couldn't be built: usually a folder that isn't there, or a depot ID that isn't the app's."),
    (r"Failed to set live|SetLive", "The build went up but wasn't set live on the branch: set it live in Steamworks (Builds)."),
]
ITCH_HINTS = [
    (r"not logged in|please run .butler login|Authentication required", "butler isn't signed in here: Sign In on the Ship sheet first."),
    (r"invalid api key|api key.*(invalid|revoked)", "The itch.io key butler has was refused: sign in again from the Ship sheet."),
    (r"(game|page|project) not found|404", "itch.io has no project by that name for this account: check it reads user/game, as in the page's address."),
    (r"permission|forbidden|403", "This itch.io account can't upload to that project: is it the owner, or an admin of it?"),
]


def hints(text: str, table: list) -> list:
    out = []
    for pattern, hint in table:
        if re.search(pattern, text, re.I) and hint not in out:
            out.append(hint)
    return out


# ------------------------------------------------------------------------------------------- the tools
def _which(name: str) -> str:
    return shutil.which(name) or shutil.which(name, path="/usr/games") or ""


def find_butler(user: dict = None) -> str:
    from huginn_store import replace_directory

    user = load_user() if user is None else user
    try:
        replace_directory(TOOLS / "butler")
    except OSError:
        pass
    for cand in [user.get("butler", ""), _which("butler"), str(TOOLS / "butler" / "butler")] + \
            sorted((str(p) for p in (Path.home() / ".config/itch/broth/butler/versions").glob("*/butler")), reverse=True):
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return ""


def find_steamcmd(user: dict = None) -> str:
    from huginn_store import replace_directory

    user = load_user() if user is None else user
    try:
        replace_directory(TOOLS / "steamcmd")
    except OSError:
        pass
    sdk = user.get("steamworksSdk", "")
    for cand in [user.get("steamcmd", ""), (str(Path(sdk) / "tools/ContentBuilder/builder_linux/steamcmd.sh") if sdk else ""), _which("steamcmd"),
                 str(TOOLS / "steamcmd" / "steamcmd.sh"), str(Path.home() / "Steam/steamcmd.sh")]:
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return ""


def itch_signed_in(home: Path = None) -> bool:
    return (Path(home or Path.home()) / ".config/itch/butler_creds").is_file()


def steam_signed_in(steamcmd: str, login: str, home: Path = None) -> bool:
    """Whether steamcmd remembers this account (its config.vdf lists it): then it signs in without asking."""
    if not login:
        return False
    home = Path(home or Path.home())
    places = [home / "Steam/config/config.vdf", home / ".steam/steam/config/config.vdf", home / ".local/share/Steam/config/config.vdf",
              home / ".steam/steamcmd/config/config.vdf"]
    if steamcmd:
        places.insert(0, Path(steamcmd).resolve().parent / "config/config.vdf")
    for p in places:
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if re.search(r'"Accounts"\s*\{[^{}]*"' + re.escape(login) + r'"', text, re.I | re.S) or re.search(r'"ConnectCache"', text) and login.lower() in text.lower():
            return True
    return False


def _safe_name(name: str) -> bool:
    return not (name.startswith("/") or ".." in Path(name).parts)


def get_butler(url: str = BUTLER_URL, dest: Path = None, fetch=None, *, sha256: str = BUTLER_SHA256) -> str:
    """Install itch.io's verified Butler archive and return its pinned version."""
    from huginn_store import _set_mode, replace_directory

    dest = Path(dest or TOOLS / "butler")
    replace_directory(dest, wait=5)
    data = _verified_download(url, sha256, "Butler", fetch)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(data)) as z, tempfile.TemporaryDirectory(prefix=f".{dest.name}.unpacking-", dir=dest.parent) as work:
        names = z.namelist()
        if "butler" not in names or not all(_safe_name(n) for n in names):
            raise OSError("what came isn't butler")
        part = Path(work) / "tool"
        part.mkdir()
        z.extractall(part)
        for n in names:
            if not n.endswith("/"):
                with (part / n).open("rb") as file:
                    _set_mode(file.fileno(), 0o755)
        replace_directory(dest, part, wait=5)
    return f"v{BUTLER_VERSION}"


def get_steamcmd(url: str = STEAMCMD_URL, dest: Path = None, fetch=None, *, sha256: str = STEAMCMD_SHA256) -> str:
    """Valve's steamcmd, unpacked into Huginn's tools folder (it fetches the rest of itself the first time it runs,
    in Forge's terminal when you sign in). Returns where it is, or raises OSError."""
    from huginn_store import _set_mode, replace_directory

    dest = Path(dest or TOOLS / "steamcmd")
    replace_directory(dest, wait=5)
    data = _verified_download(url, sha256, "SteamCMD", fetch)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as t, tempfile.TemporaryDirectory(prefix=f".{dest.name}.unpacking-", dir=dest.parent) as work:
        members = t.getmembers()
        if not any(m.name.lstrip("./") == "steamcmd.sh" for m in members) or not all(_safe_name(m.name) for m in members):
            raise OSError("what came isn't steamcmd")
        part = Path(work) / "tool"
        part.mkdir()
        t.extractall(part, filter="data")
        script = part / "steamcmd.sh"
        if not script.is_file():
            raise OSError("what came isn't steamcmd")
        with script.open("rb") as file:
            _set_mode(file.fileno(), 0o755)
        replace_directory(dest, part, wait=5)
    return str(dest / "steamcmd.sh")


def _check_download_url(url: str) -> None:
    try:
        parsed = urlsplit(url)
        if (parsed.scheme == "https" and parsed.hostname in _DOWNLOAD_HOSTS
                and parsed.port in (None, 443) and parsed.username is None):
            return
    except ValueError:
        pass
    raise OSError("Tool downloads must use HTTPS on an approved download server.")


class _ToolRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check_download_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch(url: str) -> bytes:
    _check_download_url(url)
    with urllib.request.build_opener(_ToolRedirect()).open(url, timeout=120) as response:
        data = response.read(_MAX_DOWNLOAD + 1)
    if len(data) > _MAX_DOWNLOAD:
        raise OSError("The tool download is too large.")
    return data


def _verified_download(url: str, expected: str, name: str, fetch=None) -> bytes:
    data = (fetch or _fetch)(url)
    if hashlib.sha256(data).hexdigest() != expected:
        raise OSError(f"The {name} download couldn't be verified.")
    return data


# ------------------------------------------------------------------------------------------- shipping
def plan(root, cfg: dict, to: str) -> list:
    """What goes where: [{"to", "folder", "platform", "target"}] for the destinations asked for."""
    out = []
    if to in ("itch", "all") and (cfg.get("itch") or {}).get("project"):
        for ch in cfg["itch"].get("channels") or []:
            out.append({"to": "itch", "folder": ch.get("folder", ""), "platform": platform_of(ch.get("channel", "")), "target": f"{cfg['itch']['project']}:{ch.get('channel', '')}"})
    if to in ("steam", "all") and (cfg.get("steam") or {}).get("app"):
        for d in cfg["steam"].get("depots") or []:
            plat = d.get("platform") or platform_of(d.get("folder", "")) or platform_of(Path(d.get("folder", "")).name)
            out.append({"to": "steam", "folder": d.get("folder", ""), "platform": plat, "target": f"depot {d.get('depot', '')}"})
    return out


def _stream(argv: list, say, env: dict = None, cwd: str = None, stop=None) -> tuple:
    p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env, cwd=cwd, start_new_session=True)
    text = []
    for raw in iter(p.stdout.readline, b""):
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        text.append(line)
        say(line)
        if stop is not None and stop.is_set():
            p.terminate()
    p.wait()
    return p.returncode, "\n".join(text)


def push(root, to: str = "all", check: bool = False, say=print, version: str = "", notes: str = "", user: dict = None, now: float = None, stop=None) -> dict:
    root = Path(root).resolve()
    cfg = load_project(root)
    user = load_user() if user is None else user
    nxt = next_release(root)
    version = version or nxt.get("version") or cfg.get("version") or detect_version(root) or time.strftime("%Y.%m.%d", time.localtime(now or time.time()))
    notes = notes or nxt.get("notes") or default_notes(root)
    exclude = list(dict.fromkeys(cfg.get("exclude") or EXCLUDE))
    entry = {"when": int(now or time.time()), "version": version, "commit": _git(root, "rev-parse", "HEAD"), "notes": notes, "check": check, "results": []}
    goes = plan(root, cfg, to)
    if not goes:
        say("Nothing is set up to ship there yet: open Ship… in Forge's Build panel and say where the builds go.")
        entry["results"].append({"to": to, "ok": False, "words": "Nothing set up"})
        return entry
    say(("Checking what would ship" if check else "Shipping") + f" {root.name} {version}")
    bad = False
    for g in goes:
        seen = look_over(root / g["folder"], g["platform"], g["to"] == "steam", exclude)
        say(f"  {g['folder']} → {'itch.io ' + g['target'] if g['to'] == 'itch' else 'Steam ' + g['target']}: {seen['files']} files, {size_words(seen['bytes'])}")
        for level, text in seen["problems"]:
            say(f"    {'✗' if level == 'error' else '!' if level == 'warning' else '·'} {text}")
            bad = bad or level == "error"
    if bad:
        say("Nothing went up: put right what's marked ✗ first.")
        entry["results"].append({"to": to, "ok": False, "words": "A build wasn't ready"})
        if not check:
            record(root, entry)
        return entry
    if any(g["to"] == "itch" for g in goes):
        entry["results"] += _push_itch(root, cfg, [g for g in goes if g["to"] == "itch"], version, exclude, check, say, user, stop)
    if any(g["to"] == "steam" for g in goes):
        entry["results"].append(_push_steam(root, cfg, version, notes, exclude, check, say, user, stop))
    ok = all(r["ok"] for r in entry["results"])
    say("")
    for r in entry["results"]:
        say(("✓ " if r["ok"] else "✗ ") + r["words"])
        for h in r.get("hints") or []:
            say("    " + h)
    if not check:
        record(root, entry)
        if ok:
            try:
                (DATA / f"{project_key(root)}-next.json").unlink()
            except OSError:
                pass
            if nxt.get("tag") and entry["commit"]:
                tag = "v" + version.lstrip("v")
                done = subprocess.run(["git", "-C", str(root), "tag", "-a", tag, "-m", f"{root.name} {version}\n\n{notes}"], capture_output=True, text=True)
                say(f"Tagged {tag} in Git." if done.returncode == 0 else f"It wasn't tagged in Git: {(done.stderr or '').strip()[:160]}")
    return entry


def _push_itch(root, cfg, goes, version, exclude, check, say, user, stop) -> list:
    butler = find_butler(user)
    if not butler:
        return [{"to": "itch", "ok": False, "words": "itch.io: butler isn't here", "hints": ["Get it from the Ship sheet (Get butler)."]}]
    out = []
    for g in goes:
        argv = [butler, "push", str(root / g["folder"]), g["target"], "--userversion", version, "--if-changed"]
        for pat in exclude:
            argv += ["--ignore", pat]
        if check:
            argv.append("--dry-run")
        say(f"$ butler push {g['folder']} {g['target']} --userversion {version}" + (" --dry-run" if check else ""))
        code, text = _stream(argv, say, stop=stop)
        build = next((m for m in (re.search(r"#(\d{4,})|build\D{0,6}(\d{4,})", ln, re.I) for ln in text.splitlines()
                                  if re.search(r"processing|created|new build", ln, re.I) and not re.search(r"last build|previous", ln, re.I)) if m), None)
        same = re.search(r"(no changes|unchanged|identical|skipping)", text, re.I) and "--if-changed" in argv
        number = (build.group(1) or build.group(2)) if build else ""
        words = f"itch.io {g['target']}: " + ("would go up" if check else "nothing changed since the last build" if same else "up" + (f", build {number}" if number else "") + ", processing on itch.io")
        out.append({"to": "itch", "target": g["target"], "ok": code == 0, "id": number,
                    "words": words if code == 0 else f"itch.io {g['target']}: didn't go up (butler said code {code})", "hints": [] if code == 0 else hints(text, ITCH_HINTS)})
    return out


def _push_steam(root, cfg, version, notes, exclude, check, say, user, stop) -> dict:
    steam = cfg.get("steam") or {}
    steamcmd = find_steamcmd(user)
    login = (user.get("steamLogins") or {}).get(str(steam.get("app")), "") or user.get("steamLogin", "")
    if not steamcmd:
        return {"to": "steam", "ok": False, "words": "Steam: steamcmd isn't here", "hints": ["Get it from the Ship sheet (Get steamcmd), or point it at your Steamworks SDK."]}
    if not login:
        return {"to": "steam", "ok": False, "words": "Steam: no account to upload with", "hints": ["Put the Steam account that uploads in the Ship sheet, and sign in."]}
    work = CACHE / f"steam-{steam['app']}"
    (work / "output").mkdir(parents=True, exist_ok=True)
    first = next((ln.strip("-• ").strip() for ln in notes.splitlines() if ln.strip()), "")
    script = work / f"app_build_{steam['app']}.vdf"
    script.write_text(app_build(str(steam["app"]), steam.get("depots") or [], root, f"{version}" + (f": {first}" if first else ""), work / "output",
                                steam.get("branch", ""), check, exclude), encoding="utf-8")
    note = " (only looked over: Preview)" if check else ""
    if (steam.get("branch") or "").lower() == "default":
        say("  The default branch is set live on Steamworks' site, not from here: this build goes up for you to set live there.")
    say(f"$ steamcmd +login {login} +run_app_build {script.name} +quit{note}")
    code, text = _stream([steamcmd, "+login", login, "+run_app_build", str(script), "+quit"], say, stop=stop)
    build = re.search(r"BuildID\s*(\d+)", text)
    failed = code != 0 or re.search(r"^ERROR!|FAILED|Login Failure", text, re.M)
    branch = steam.get("branch", "")
    if failed:
        return {"to": "steam", "ok": False, "words": f"Steam app {steam['app']}: didn't go up", "hints": hints(text, STEAM_HINTS) or ["See steamcmd's words above."]}
    words = f"Steam app {steam['app']}: " + ("would go up" if check else f"up as build {build.group(1) if build else '(see Steamworks)'}"
                                              + (f", live on {branch}" if branch and branch.lower() != "default" else ", not live anywhere yet (set it live in Steamworks)"))
    return {"to": "steam", "ok": True, "id": build.group(1) if build else "", "words": words}


def main(argv: list = None) -> int:
    import argparse
    import signal
    import threading
    ap = argparse.ArgumentParser(description="Ship a game's builds to itch.io and Steam.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("push")
    p.add_argument("root", nargs="?", default=".")
    p.add_argument("--to", choices=["itch", "steam", "all"], default="all")
    p.add_argument("--check", action="store_true")
    n = sub.add_parser("notes")
    n.add_argument("root", nargs="?", default=".")
    a = ap.parse_args(argv)
    if a.cmd == "notes":
        print(default_notes(a.root))
        return 0
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    entry = push(a.root, a.to, a.check, lambda s: print(s, flush=True), stop=stop)
    return 0 if entry["results"] and all(r["ok"] for r in entry["results"]) else 1


if __name__ == "__main__":
    sys.exit(main())
